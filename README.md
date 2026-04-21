# Infernet

**Turn your Macs into one AI cluster.**

Infernet is a distributed LLM inference fabric for Apple Silicon. Pool your MacBooks, Mac minis, and Mac Studios into a single cluster and run open-source models through an OpenAI-compatible API.

## Why Infernet

- Your Macs already have powerful unified-memory GPUs sitting idle
- Models too large for one machine can be split across two or three
- Teams want private, local inference without GPU cloud complexity
- Apple Silicon's unified memory gives a real cost advantage for MoE models (6-32x vs cloud GPUs)

## How It Works

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│  Your App   │     │  Your App   │     │  Your App   │
│ (OpenAI SDK)│     │   (curl)    │     │  (Ollama)   │
└──────┬──────┘     └──────┬──────┘     └──────┬──────┘
       │                   │                   │
       └───────────────────┼───────────────────┘
                           │
                    ┌──────▼──────┐
                    │  Infernet   │
                    │  API Node   │
                    │  (router)   │
                    └──────┬──────┘
                           │
              ┌────────────┼────────────┐
              │            │            │
       ┌──────▼──────┐ ┌──▼───────┐ ┌──▼───────┐
       │ Mac Studio  │ │ Mac mini │ │ MacBook  │
       │ M2 Ultra    │ │ M4 Pro   │ │ M4 Max   │
       │ 192GB       │ │ 48GB     │ │ 64GB     │
       │ (layers 0-30)│ │(layers   │ │(layers   │
       │             │ │ 31-45)   │ │ 46-60)   │
       └─────────────┘ └──────────┘ └──────────┘
```

1. **Start worker nodes** on each Mac — they announce themselves on the local network
2. **Start the API node** — it discovers workers, profiles their hardware, and computes optimal model placement
3. **Send requests** to the OpenAI-compatible endpoint — Infernet routes to the best node or splits across nodes

## Features

- **Apple Silicon native** — MLX-first inference, optimized for unified memory
- **Automatic discovery** — Macs find each other on the same LAN via mDNS
- **OpenAI-compatible API** — Drop-in replacement for `/v1/chat/completions`
- **Smart scheduling** — Routes to the best node based on memory, load, and interconnect topology
- **Pipeline parallelism** — Split large models across multiple devices
- **Tensor parallelism** — Split individual layers for faster inference (Thunderbolt recommended)
- **Heterogeneous clusters** — Mix different Mac models and memory sizes

## Quick Start

```bash
# Install
pip install infernet
# or
uv add infernet

# On each worker Mac:
infernet node

# On the API Mac (can also be a worker):
infernet api

# Use it:
curl http://localhost:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "mlx-community/Qwen3-30B-A3B-4bit",
    "messages": [{"role": "user", "content": "Hello!"}],
    "stream": true
  }'
```

## Supported Models

Any model supported by [mlx-lm](https://github.com/ml-explore/mlx-lm), including thousands of pre-quantized models from the [mlx-community](https://huggingface.co/mlx-community) on Hugging Face:

- Llama 3/4, Qwen 3, Gemma 4, DeepSeek V3, Mistral, Phi-4
- MoE models (Qwen3-30B-A3B, DeepSeek-V3, Mixtral) — especially efficient on unified memory
- 4-bit, 8-bit, and full-precision variants

## Use Cases

### Personal: "My Macs"
Use your MacBook + Mac mini + Mac Studio as one bigger AI computer. Run models that don't fit on a single device.

### Team: "Our Cluster"
Turn idle office Macs into a shared inference service. Private, local, no cloud bills.

### Organization: "Inference Fabric"
Deploy across the org's Apple fleet. Idle Macs register as nodes. Employees get fast local inference without GPU cloud.

## Requirements

- macOS 14+ (Sonoma or later)
- Apple Silicon (M1 or later)
- Python 3.12+
- For tensor parallelism: Thunderbolt connection between nodes recommended

## Development

```bash
git clone https://github.com/your-org/infernet.git
cd infernet
uv sync
uv run pytest
```

See [CLAUDE.md](CLAUDE.md) for architecture decisions, roadmap, and development guidelines.

## Acknowledgments

Built on the shoulders of:
- [MLX](https://github.com/ml-explore/mlx) and [mlx-lm](https://github.com/ml-explore/mlx-lm) by Apple
- Inspired by [exo](https://github.com/exo-explore/exo), [dnet](https://github.com/firstbatchxyz/dnet), [Darkbloom](https://github.com/Layr-Labs/d-inference)

## License

Apache 2.0
