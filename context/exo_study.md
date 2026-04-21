# exo Study — Lessons for Infernet

**Source:** https://github.com/exo-explore/exo (cloned locally at `~/code-reference/exo`)
**Studied:** 2026-04-20, before starting Infernet M3 (discovery + multi-Mac)
**Status at read-time:** exo is in active development, post-rewrite to Rust+Python hybrid, day-0 support for RDMA-over-Thunderbolt-5.

This doc is **not a summary of exo**. It is a targeted extraction of mechanisms, decisions, and anti-patterns that directly inform Infernet's design choices. Read this before starting M3.

---

## 1. Architecture at a glance

| Layer | Language | Purpose |
|---|---|---|
| Discovery | Rust | mDNS via libp2p, private networks via preshared key |
| Swarm / pubsub | Rust | libp2p gossipsub for control messages |
| Election / state | Python | Bully-style coordinator election with Lamport clocks + seniority |
| Placement | Python | Layer allocation (pipeline) + sharding constraints (tensor) |
| API | Python | FastAPI with three dialect adapters: OpenAI, Ollama, Claude |
| Inference backend | Python | MLX + mlx-distributed (ring + JACCL/RDMA) |
| Dashboard | Node/TS | Separate SPA bundled in |

**Key shape:** elected master + workers. Master does placement + task scheduling; workers run shards + peer-to-peer activation flow. No per-request routing intelligence on workers.

---

## 2. Discovery — lean, lazy, layered

**File:** `rust/networking/src/discovery.rs` (≈lines 32–389)

- Primary: libp2p `mdns::tokio::Behaviour` on LAN.
- TTL 2500s, query interval 1500s.
- **Minimal announce payload:** presence + PeerId only. No chip/RAM/models in the mDNS record. Capability exchange happens after connection.
- Fallback: bootstrap peer list for environments without mDNS.

**Why this matters:** exo deliberately does NOT broadcast capabilities in the announce. Lesson: don't try to cram device profile into mDNS TXT records — it's verbose, stale quickly, and breaks when clusters grow. Advertise **presence**, pull **capabilities** lazily over the control channel.

---

## 3. Coordinator election — weakly consistent "max wins"

**File:** `src/exo/shared/election.py` (lines 18, 159–181; full `Election.run()`)

```python
class ElectionMessage(CamelCaseModel):
    clock: int            # Lamport clock
    seniority: int        # how many elections I've won before
    proposed_session: SessionId
    commands_seen: int    # implicit state vector
```

- On new node join/disconnect, every node broadcasts its proposal.
- 3-second election timeout (configurable).
- Nodes locally pick the max of (clock, seniority, commands_seen, peer_id) they heard during the window.
- Non-candidates can set `seniority = -1` to participate without winning (good for read-only joiners).

**Why this matters:** no leader-election complexity (no Raft, no Paxos). Trust the network to converge because everyone is computing the same deterministic max. Handles churn gracefully. **This is the pattern for Infernet's M3 coordinator problem** — if we even need one, which we might not at two nodes.

**Open question for us:** we haven't committed to electing a coordinator at all. If our model is "every API node maintains its own registry and requests hit whichever API node you curl'd," we might skip election entirely for Phase 1–2.

---

## 4. Device profiling — macOS-native, Thunderbolt-aware

**Files:** `src/exo/utils/info_gatherer/system_info.py`, `src/exo/shared/types/profiling.py`

Approach: profiling happens **after** peers connect, not during discovery.

- Chip / OS version: `sw_vers`, `system_profiler`, `scutil --get ComputerName`.
- Memory: `psutil`.
- **Thunderbolt:** parses `system_profiler SPThunderboltDataType -json` (thunderbolt.py:76–85) to get domain UUIDs, receptacle speeds, RDMA interface names. This is the **single most Apple-Silicon-specific piece of code in the repo**.
- Network interface classification: `wifi | ethernet | maybe_ethernet | thunderbolt | unknown` (placement_utils.py:354–378).
- **No actual bandwidth benchmarking.** TODO comment in placement.py admits it. Interfaces are ranked by type alone.

**Why this matters:** Thunderbolt parsing is the one part worth borrowing verbatim. Also: **we should do bandwidth measurement** — it's a differentiator exo doesn't have. A 10-second `iperf3` handshake on join is cheap and gives topology real signal for free. That's a concrete axis to beat exo on.

---

## 5. Partitioning — two strategies + cycle selection

**File:** `src/exo/master/placement_utils.py`, with shard types in `src/exo/shared/types/worker/shards.py`.

### Pipeline (default, handles heterogeneous)

- **Largest-remainder layer allocation** (lines 47–75): layers proportional to RAM, remainders assigned to nodes with largest fractional parts.
- Per-node validation: enough RAM for the assigned slice.
- Example: 32-layer model across 8GB + 192GB → 2 + 30 layers.

### Tensor (homogeneous only)

- All nodes load all layers; split hidden dimension.
- Hard constraint: `hidden_size % world_size == 0`, same for `num_key_value_heads` if present.
- Not weighted by RAM — assumes uniform hardware.

### Cycle selection (the clever bit, lines 192–203)

Instead of picking "best N nodes," exo:
1. Enumerates cycles (cliques of reachable peers) in the topology graph.
2. Filters by: `min_nodes`, aggregate memory fit, sharding constraints.
3. Picks the **smallest cycle with the highest model-download progress**.

**Why this matters:** small cycles = lower network fan-out = better real-world throughput. Also naturally avoids over-subscribing fat nodes to small models. **Steal this for Infernet's Phase 2 placement controller.**

### Cruft to avoid

- Hardcoded per-model exceptions in placement (lines 150–155 force DeepSeek V3.1 → pipeline, Gemma 4 → tensor-single-node). This is a smell — belongs in model metadata, not code.

---

## 6. API — three dialects over one task model

**Files:** `src/exo/api/main.py`, `src/exo/api/adapters/{chat_completions,ollama,claude}.py`

- `/v1/chat/completions` (OpenAI)
- `/api/chat`, `/api/generate`, `/api/tags` (Ollama)
- `/messages` (Anthropic/Claude)

All three are thin adapters over a single shared `TextGeneration` task. Streaming via SSE, with internal `TokenChunk / ToolCallChunk / ErrorChunk` types translated per dialect.

**Direct implication for Infernet:** Phase 2 should probably add Ollama-compat. It's a tiny adapter over the same schemas, and Ollama has big mindshare for local inference — many clients target only Ollama's API, not OpenAI's. Claude/Anthropic compat can wait.

---

## 7. Transport — libp2p gossipsub, JSON over the wire

**Files:** `rust/networking/src/swarm.rs` (lines 161–194), `src/exo/routing/topics.py`

- Transport: TCP + noise encryption + yamux multiplexing.
- **Network privacy via preshared key** derived from NETWORK_VERSION (Keccak-SHA3). Cross-version clusters can't talk.
- Control messages serialized with Pydantic `model_dump_json()` → UTF-8 bytes (topics.py:33–37).
- **No gRPC, no protobuf.**

**Important caveat:** this is for *control-plane* messages (election, commands, events). The *inference data path* (activations between shards) goes through MLX distributed backends (ring, JACCL/RDMA), which is direct TCP/RDMA, not gossipsub. Gossipsub JSON is not used for hot-path tensors.

**What this means for our gRPC choice:** exo's Rust+libp2p stack is impressive but heavy. We chose gRPC for M2 which is simpler and more standard. Valid choice for a small trusted fleet; would become a liability only at very large scale or if we needed cross-cluster gossip. **Not a reason to switch.**

---

## 8. Worth borrowing (direct, concrete)

1. **mDNS + bootstrap peers, presence-only.** Don't put capabilities in TXT records.
2. **Lazy device profiling over the control channel.** Announce "I'm here," pull `GetStatus` on connect.
3. **Thunderbolt interface detection** via `system_profiler SPThunderboltDataType -json`. Lift their parser code; this is non-trivial.
4. **Largest-remainder layer allocation.** The right algorithm for heterogeneous Macs. ~30 lines of Python.
5. **Cycle-based placement** (for Phase 2). Smallest-cycle-that-fits beats best-N-nodes.
6. **Single `TextGeneration` task with dialect adapters.** Ollama compat is an easy win.
7. **Private-network preshared key idea** for Phase 3 trust boundaries.

## 9. Worth NOT borrowing

1. **Election protocol** — we might not even need a coordinator role in Phase 1–2. Revisit before adopting.
2. **libp2p stack** — too heavy for our M2/M3 scope; gRPC is fine.
3. **Hardcoded per-model policy in placement code** — belongs in model metadata.
4. **No bandwidth measurement** — this is a *gap we can turn into a feature*.
5. **JSON control plane** — sufficient, but protobuf + gRPC gives us schema evolution for free. Stick with our choice.

---

## 10. Gaps in exo we could turn into Infernet's edge

These are axes where exo's current implementation is thin or absent, and where Infernet could legitimately be "the better choice for trusted Apple fleets":

1. **Real bandwidth profiling** on join (iperf3-style handshake). Feeds placement quality.
2. **Adaptive sharding** — auto-select pipeline vs tensor based on measured topology, instead of hardcoded whitelists.
3. **Model metadata–driven placement** — parameterize pipeline/tensor decision on `model.properties`, not code.
4. **Lightweight install.** exo requires Xcode + Rust nightly + macmon-from-fork + Node (for dashboard) — see §11 below. Infernet currently needs only `uv sync`. **This is a real UX differentiator** for "works on any office Mac" positioning.
5. **Per-tenant quotas / usage accounting** — Phase 3 territory. exo doesn't have it.
6. **KV cache snapshot migration** (already in our memory; borrow from the Driftwood read we did earlier). exo doesn't attempt this.

---

## 11. Reproducibility note — why we didn't run exo's demo

**Install prerequisites per exo's README:**

- Xcode (Metal ToolChain) — not present locally, ~20 GB install.
- `rust` with `nightly` toolchain — not present.
- `cargo` — not present.
- `macmon` from a **specific GitHub fork revision** (`vladkens/macmon @ a1cd06b`) because Homebrew's `macmon 0.6.1` crashes on Apple M5 — this was called out explicitly in their README.
- `node` — present.
- `uv` — present.
- Dashboard build step (`npm install && npm run build`).

**Estimated total install + build time:** 30–60 min on a fresh M5, dominated by Xcode.

**Why we skipped the actual run:**
1. On a single M5, exo would use single-node MLX underneath and produce a number very close to our baseline 61.8 tok/s. The comparison is not informative without a second Mac.
2. The **install overhead itself is a data point.** Infernet's "install story" at M2 is `uv sync`; exo's is hours of Xcode + Rust toolchain setup. For our target ICP (office Macs, solo dev fleets), that's a real differentiator.
3. When we have a second Mac available, we should redo this and run both on the same 2-node cluster for a direct apples-to-apples benchmark. That's a Phase-1.5 task.

---

## 12. Concrete action items for Infernet M3

When starting M3 (mDNS discovery + multi-Mac):

- [ ] **Read** `rust/networking/src/discovery.rs` (300 lines) before writing our discovery module. Same pattern: presence-only mDNS.
- [ ] **Lift** Thunderbolt parsing from `src/exo/utils/info_gatherer/thunderbolt.py`. Port to our Python `device.py`.
- [ ] **Decide: do we elect a coordinator?** Probably not for 2–5 node clusters. Each API node can maintain its own registry.
- [ ] **Decide: bandwidth benchmarking on join — yes or no?** My recommendation: yes, it's 20 lines of code and gives us a real placement axis exo doesn't have.
- [ ] **Defer** the election protocol, cycle-based placement, and MoE-specific handling to Phase 2.
- [ ] **Keep** gRPC. Not revisiting transport choice.

---

## 13. Things to study before Phase 2

Not urgent for M3 but keep this list warm:

- `src/exo/master/placement_utils.py` full re-read — the cycle algorithm deserves a day of study.
- `src/exo/shared/types/profiling.py` — full device profile schema. Superset of what we'll need, probably a good starting schema.
- `dnet` (FirstBatch) for MILP placement — listed in CLAUDE.md but not studied yet.
- `ring_inference_v2` for actual 2-Mac tensor parallelism mechanics — must read before M4.
