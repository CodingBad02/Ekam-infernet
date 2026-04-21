# Infernet - Apple Silicon Inference Fabric

## Project Vision

**Turn your Macs into one AI cluster.**

Infernet is a distributed LLM inference fabric purpose-built for Apple Silicon. It lets individuals, teams, and organizations pool idle Macs (MacBook, Mac mini, Mac Studio, Mac Pro) into a single inference cluster with an OpenAI-compatible API.

## Positioning

**Primary:** "Shared Apple Silicon inference for your own devices and trusted teams."

Three target segments, in order of go-to-market priority:

1. **Personal inference fabric** — Solo devs/creators using multiple personal Macs as one bigger AI computer
2. **Team/org cluster** — Startups and teams turning idle office Macs into a shared private inference service
3. **Proximity compute** — Trusted nearby nodes (same LAN, same office, same coworking space) that can be borrowed for heavier workloads

We explicitly stay in "trusted fleet" territory for v1. No public marketplace, no strangers' Macs, no decentralized compute claims. This keeps the trust model sane and the product shippable.

## Key Differentiators

- **Apple Silicon native** — MLX-first execution, unified memory exploitation, Thunderbolt-aware scheduling
- **Bigger-than-one-device models** — Pool unified memory across machines to run models that don't fit on a single Mac
- **Zero-config discovery** — Macs find each other on the same LAN automatically
- **OpenAI-compatible API** — Drop-in replacement for existing LLM integrations
- **Trusted fleet model** — No adversarial trust assumptions, just your own devices or your org's devices

## Architecture Decisions

### Upstream References (study order)

| Repo | What we learn | What we borrow |
|------|---------------|----------------|
| **mlx-lm** (Apple) | Single-node inference baseline, distributed primitives (`mx.distributed`), model zoo | Inference engine, model loading, quantization |
| **exo** (43k stars) | Cluster UX, multi-API compatibility, placement engine | API adapter patterns (OpenAI + Ollama), discovery via libp2p |
| **dnet** (FirstBatch) | Apple-cluster-specific scheduling, Thunderbolt detection, MILP-based heterogeneous placement | Topology-aware solver concepts, device profiling approach |
| **ring_inference_v2** | Real mechanics of 2-Mac tensor parallelism, Thunderbolt Bridge networking | Broadcast patterns, launch script operational patterns |
| **d-inference/Darkbloom** (Eigen Labs) | Security ceiling — 4-layer attestation, Secure Enclave, Hypervisor.framework RDMA isolation | Future Phase 4 security roadmap only; not MVP |

### Stack

- **Runtime:** Python 3.12+
- **Inference engine:** mlx-lm (MLX native, Apple's official library)
- **Distributed backend:** MLX `mx.distributed` (ring/jaccl backends)
- **API server:** FastAPI + Hypercorn (HTTP/2, SSE streaming)
- **API format:** OpenAI-compatible (`/v1/chat/completions`, `/v1/models`)
- **Discovery:** mDNS (Bonjour) for LAN, manual registration as fallback
- **Transport:** gRPC for control plane, MLX native for tensor transport
- **Node agent:** Lightweight daemon per Mac (Python, single binary distribution via PyInstaller later)
- **Dashboard:** Simple web UI (models loaded, nodes online, tokens/sec, memory usage)
- **Package manager:** uv

### Key Technical Constraints

- Consumer Macs sleep, thermal throttle, and get used by their owners — nodes are flaky by default
- Heterogeneous hardware (RAM, bandwidth, chip generation) requires profiling and smart scheduling
- Multi-node only wins when: model doesn't fit on one machine, long context matters, or high-bandwidth interconnect exists
- Network latency is the bottleneck — Thunderbolt >> WiFi; topology-aware placement is essential
- KV cache warmth and model preloading matter hugely for real-world latency

## Project Structure (Target)

```
infernet/
  src/
    infernet/
      api/           # FastAPI server, OpenAI-compatible endpoints
      cluster/       # Discovery, device profiling, topology solver
      node/          # Node agent (shard), runtime, model management
      engine/        # MLX inference engine wrapper
      transport/     # gRPC + MLX distributed transport
      dashboard/     # Simple web dashboard
  tests/
  scripts/           # Launch scripts, dev tooling
  CLAUDE.md
  README.md
  pyproject.toml
```

## Development Commands

```bash
# Setup (once)
uv sync

# Run API node
uv run python -m infernet.api

# Run worker node
uv run python -m infernet.node

# Run tests
uv run pytest

# Lint
uv run ruff check src/ tests/
uv run ruff format src/ tests/

# Type check
uv run pyright src/
```

## Phased Roadmap

### Phase 1: "My Macs" (MVP — target: 4 weeks)
- Single client + 1-2 worker Macs
- OpenAI-compatible `/v1/chat/completions` endpoint with streaming
- Model routing to best available node (memory fit + load)
- Device profiling (RAM, chip, thermal state)
- LAN discovery via mDNS
- Simple terminal dashboard (rich TUI)
- Support for pipeline parallelism (model layers split across nodes)

### Phase 2: "Team Cluster" (target: +3 weeks)
- Multi-client support with basic auth tokens
- Web dashboard (nodes, models, usage stats)
- Model warm-cache awareness and preloading
- Thunderbolt-aware topology optimization
- Tensor parallelism support
- Node health monitoring and graceful degradation
- Usage accounting per user

### Phase 3: "Trusted Nearby Nodes" (target: +4 weeks)
- Trust lists and node approval workflows
- Tailscale integration for cross-network clusters
- Reputation scoring within closed network
- Model pools (shared model catalog across org)
- Credit/billing system for shared compute
- Admin dashboard with access control

### Phase 4: "Hardened Network" (future)
- Secure Enclave attestation (borrow from Darkbloom)
- E2E encryption for prompts/responses
- Signed inference responses
- Hypervisor.framework RDMA isolation
- Open node marketplace (if validated)

## Code Style

- Type hints on all public functions
- Pydantic v2 for all API models
- Dataclasses for internal config
- ruff for formatting and linting
- pyright for type checking
- pytest for tests
- Minimal dependencies — don't add what we don't need yet

## Important Notes

- Always benchmark single-node mlx-lm first before testing distributed — multi-node adds coordination cost that may not be worth it for small models
- Thunderbolt Bridge requires static IPs on a /24 subnet — document this in setup guides
- MLX distributed `all_sum` requires equal RAM across ranks for tensor parallelism — heterogeneous setups must use pipeline parallelism
- `hosts.json` must use `"127.0.0.1"` not `"localhost"` — MLX does strict string matching
- Models must be pre-downloaded on each node or served from a shared NFS mount
