# Two-Mac Setup — M3 demo checklist

Goal: prove Infernet's hero demo — **one OpenAI-compatible endpoint routing requests to two different Macs based on which model each Mac has loaded**.

Reference hardware for this checklist:

- **M5 (primary, 24 GB):** `192.168.1.4` — will serve `mlx-community/Llama-3.2-1B-Instruct-4bit` plus run the API.
- **MacBook Pro M2 (8 GB):** `192.168.1.13` — will serve `mlx-community/Qwen2.5-0.5B-Instruct-4bit` (the M2's 8 GB leaves very little headroom; prefer the 0.5B model over the 1B).

Both Macs must be on the same LAN and able to ping each other.

---

## 0. macOS 15+ Local Network permission — READ THIS FIRST

On macOS Sequoia (15) and later (including Tahoe 26), **third-party apps must be granted "Local Network" access before they can connect to LAN peers**. Without it, `socket.connect()` to any `192.168.x.x` / `10.x.x.x` peer fails silently with `OSError: [Errno 65] No route to host`. `ping` and `nc` still work (they're Apple-signed), which makes this *extremely* confusing to diagnose.

**Symptom:** the API registers no mDNS peers and `curl` to a worker's IP from within Python returns "No route to host", but `ping` succeeds.

### Fix

1. From the terminal you'll run `infernet` in, trigger a LAN connection attempt:
   ```bash
   uv run python -c "import socket; s=socket.socket(); s.settimeout(3); s.connect(('<peer-ip>', 50051))"
   ```
2. macOS should show a prompt: **"iTerm (or Terminal) would like to find and connect to devices on your local network."** Click **Allow**.
3. If no prompt appears (sometimes it was dismissed previously, silently denied), try:
   ```bash
   sudo tccutil reset All com.googlecode.iterm2   # for iTerm
   sudo tccutil reset All com.apple.Terminal      # for Terminal.app
   ```
   Then quit the terminal completely (Cmd+Q), reopen, and repeat step 1.
4. Alternative: open **System Settings → Privacy & Security → Local Network**, find your terminal app in the list, and toggle it **on**. The app only appears after at least one LAN attempt has been made, so run step 1 first.
5. Known bug: `sudo tccutil reset LocalNetwork` (the scoped form) sometimes fails on macOS 26 with `tccutil: Failed to reset LocalNetwork`. Use `reset All <bundle-id>` instead.

**Once fixed**, Python sockets can reach LAN peers, mDNS discovery works, and the rest of this runbook is business as usual.

---

## 1. Network sanity check

From each Mac, ping the other:

```bash
# On M5:
ping -c 3 192.168.1.13

# On M2:
ping -c 3 192.168.1.4
```

Confirm mDNS is reachable:

```bash
dns-sd -B _services._dns-sd._udp local.
```

You should see familiar services (airplay, raop, ssh, etc). If you see nothing, mDNS is blocked — check macOS Firewall or router mDNS settings.

---

## 2. Optional: Thunderbolt Bridge (massive latency win)

If both Macs have Thunderbolt and a cable between them:

1. System Settings → Network → **Thunderbolt Bridge** → Configure IPv4: Manually
2. Mac A: `10.0.0.1 / 255.255.255.0`
3. Mac B: `10.0.0.2 / 255.255.255.0`
4. `ping 10.0.0.2` from Mac A. Should be <1 ms.

When TB Bridge is up, pass `--announce-host 10.0.0.1` (or `.2`) to the worker on each Mac so mDNS advertises the fast path.

We haven't wired bandwidth-aware placement yet, so this only helps latency on the gRPC control plane for M3. The real payoff comes in M4 pipeline parallelism.

---

## 3. Install on the MacBook Pro M2

From scratch on the M2:

```bash
# One-time: clone and sync
git clone <your git remote of infernet>   # or rsync the repo over
cd infernet
uv sync

# Quick solo sanity check before joining the cluster:
uv run python scripts/benchmark.py \
  --model mlx-community/Qwen2.5-0.5B-Instruct-4bit \
  --max-tokens 32
```

Confirm tokens/sec, TTFT, peak RSS. **If the M2 OOMs or swaps hard, drop to an even smaller model or skip it and do the demo in single-node mode.**

---

## 4. Start the cluster

### On M2 (worker only — no API)

```bash
uv run python -m infernet.node \
  --model mlx-community/Qwen2.5-0.5B-Instruct-4bit \
  --port 50051 \
  --node-id macbook-m2
```

Wait for `infernet worker node_id=macbook-m2 listening on 0.0.0.0:50051`.

### On M5 (worker + API, same machine)

In two separate terminals:

```bash
# Terminal 1 — worker
uv run python -m infernet.node \
  --model mlx-community/Llama-3.2-1B-Instruct-4bit \
  --port 50051 \
  --node-id mac-studio-m5

# Terminal 2 — api
uv run python -m infernet.api --port 8080
```

The API auto-discovers both workers over mDNS within a few seconds.

---

## 5. Verify the cluster

From any machine on the LAN (or from the M5 itself):

```bash
# Both nodes registered?
curl -s http://192.168.1.4:8080/v1/nodes | python3 -m json.tool

# Both models visible?
curl -s http://192.168.1.4:8080/v1/models | python3 -m json.tool

# Health?
curl -s http://192.168.1.4:8080/health | python3 -m json.tool
```

Expected: two nodes, two distinct `loaded_model` values, `"ok": true`.

---

## 6. Run the demo

```bash
# Route to the M5 (Llama-1B) — single request, non-streaming
curl http://192.168.1.4:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "mlx-community/Llama-3.2-1B-Instruct-4bit",
    "messages": [{"role": "user", "content": "Explain Infernet in one sentence."}],
    "max_tokens": 60
  }'

# Route to the M2 (Qwen-0.5B) — streaming SSE
curl -N http://192.168.1.4:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "mlx-community/Qwen2.5-0.5B-Instruct-4bit",
    "messages": [{"role": "user", "content": "Count to five."}],
    "stream": true,
    "max_tokens": 40
  }'
```

Expected: the first request is served by the M5, the second by the M2 — visible in each worker's stdout log.

### OpenAI SDK drop-in (bonus)

```python
from openai import OpenAI
client = OpenAI(base_url="http://192.168.1.4:8080/v1", api_key="any-string")

for model in ["mlx-community/Llama-3.2-1B-Instruct-4bit",
              "mlx-community/Qwen2.5-0.5B-Instruct-4bit"]:
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": f"Which Mac are you on?"}],
        max_tokens=30,
    )
    print(model, "→", r.choices[0].message.content)
```

---

## 7. Failure-mode verification

These prove the system degrades gracefully — the "reliable" part of the winning criteria.

```bash
# From M5: kill the M2 worker (or ctrl-c it on the M2 itself).
# Wait ~15s for the registry to evict.
curl http://192.168.1.4:8080/v1/nodes | python3 -m json.tool
# → should show only the M5 worker now.

# Call the Qwen model — should 404 cleanly:
curl http://192.168.1.4:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"mlx-community/Qwen2.5-0.5B-Instruct-4bit","messages":[{"role":"user","content":"hi"}]}'

# Llama still works on the surviving M5 worker.
```

---

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| `/v1/nodes` stays empty, `No route to host` in logs | **macOS Local Network permission denied for your terminal.** See section 0 above. |
| `/v1/nodes` stays empty with no socket errors | macOS Firewall is blocking mDNS. System Settings → Network → Firewall → Options → allow `python`. |
| "No route to host" spam in worker log | mDNS socket retry, usually benign once announce succeeds. If services never show up in `dns-sd -B _infernet._tcp`, check firewall. |
| M2 OOMs on model load | 8 GB is tight. Use `Llama-3.2-1B-Instruct-4bit` instead, close other apps, or skip the M2 and run in M5-only single-node mode. |
| Workers register but requests 404 | Check each worker's `loaded_model` in `/v1/nodes`. The request's `model` field must match exactly (full HF path like `mlx-community/...`). |
| Can't curl M5 from M2 | Verify both on same Wi-Fi SSID. Some guest networks isolate clients — switch to the main SSID. |

---

## 9. What this demo proves

- **One endpoint, many machines.** A client only knows `http://192.168.1.4:8080/v1`. The cluster topology is invisible.
- **Heterogeneous fleet.** A 24 GB M5 and an 8 GB M2 each host the model that fits them; the scheduler routes by capability.
- **Drop-in.** Unmodified OpenAI SDK works against the endpoint.
- **Graceful degradation.** Kill a node; surviving models keep serving. Bring it back; routing resumes without API restart.

This is the ICP-aligned demo: what a 2-5-Mac startup team would plausibly care about on day one.

## 10. What this demo does NOT prove (yet)

- Memory expansion across nodes (pipeline parallelism) — needs a bigger second node than the 8 GB M2.
- Auto-loading a model on demand — M3 is static placement only.
- Throughput under parallel load — no benchmarking harness yet.

These are M4 / Phase 2 territory.
