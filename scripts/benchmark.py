from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict

import psutil

from infernet.device import profile_device
from infernet.engine import EngineConfig, MLXEngine

DEFAULT_MODEL = "mlx-community/Llama-3.2-1B-Instruct-4bit"
DEFAULT_PROMPT = "Write a three-sentence explanation of unified memory architecture."


def main() -> int:
    parser = argparse.ArgumentParser(description="Infernet M0 single-node benchmark.")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON only.")
    args = parser.parse_args()

    device = profile_device()
    if not args.json:
        print(f"device: {device.chip}, {device.ram_gb} GB RAM, macOS {device.macos_version}")
        print(f"mlx   : {device.mlx_version}")
        print(f"model : {args.model}")
        print(f"prompt: {args.prompt!r}")
        print("---")

    engine = MLXEngine(EngineConfig(model_id=args.model, max_tokens=args.max_tokens))

    t_load_start = time.perf_counter()
    engine.load()
    load_seconds = time.perf_counter() - t_load_start

    process = psutil.Process()
    peak_rss_mb = process.memory_info().rss / (1024**2)

    messages = [{"role": "user", "content": args.prompt}]
    pieces: list[str] = []
    token_count = 0
    ttft_seconds: float | None = None
    t_gen_start = time.perf_counter()

    for chunk in engine.stream(messages, max_tokens=args.max_tokens):
        if ttft_seconds is None:
            ttft_seconds = time.perf_counter() - t_gen_start
        if chunk.finished:
            break
        pieces.append(chunk.text)
        token_count += 1
        peak_rss_mb = max(peak_rss_mb, process.memory_info().rss / (1024**2))

    gen_seconds = time.perf_counter() - t_gen_start
    tokens_per_sec = token_count / gen_seconds if gen_seconds > 0 else 0.0

    result = {
        "device": asdict(device),
        "model": args.model,
        "prompt": args.prompt,
        "load_seconds": round(load_seconds, 3),
        "ttft_seconds": round(ttft_seconds or 0.0, 3),
        "tokens_generated": token_count,
        "gen_seconds": round(gen_seconds, 3),
        "tokens_per_sec": round(tokens_per_sec, 2),
        "peak_rss_mb": round(peak_rss_mb, 1),
        "output": "".join(pieces),
    }

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("".join(pieces))
        print("---")
        print(f"load       : {result['load_seconds']} s")
        print(f"ttft       : {result['ttft_seconds']} s")
        print(f"tokens     : {result['tokens_generated']}")
        print(f"gen time   : {result['gen_seconds']} s")
        print(f"tokens/sec : {result['tokens_per_sec']}")
        print(f"peak rss   : {result['peak_rss_mb']} MB")

    return 0


if __name__ == "__main__":
    sys.exit(main())
