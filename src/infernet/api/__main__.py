from __future__ import annotations

import argparse
import asyncio
import logging
import uuid

from hypercorn.asyncio import serve
from hypercorn.config import Config

from infernet.api.app import create_app


async def _run(
    host: str,
    port: int,
    static_workers: list[tuple[str, str]],
    use_mdns: bool,
) -> None:
    app = create_app(static_workers=static_workers, use_mdns=use_mdns)
    config = Config()
    config.bind = [f"{host}:{port}"]
    config.accesslog = "-"
    workers_descr = ", ".join(f"{n}={a}" for n, a in static_workers) or "(none)"
    print(
        f"infernet api listening on http://{host}:{port} | "
        f"mdns={use_mdns} | static_workers={workers_descr}",
        flush=True,
    )
    await serve(app, config)  # type: ignore[arg-type]


def _parse_static_worker(raw: str) -> tuple[str, str]:
    """Parse `node_id=host:port` or `host:port` into (node_id, host:port)."""
    if "=" in raw:
        node_id, addr = raw.split("=", 1)
    else:
        node_id, addr = f"static-{uuid.uuid4().hex[:6]}", raw
    return node_id, addr


def main() -> None:
    parser = argparse.ArgumentParser(description="Infernet API (OpenAI-compatible).")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--static-worker",
        action="append",
        default=[],
        help=(
            "Pre-register a worker (repeatable). Format: 'node_id=host:port' or 'host:port'. "
            "Use alongside or instead of mDNS discovery."
        ),
    )
    parser.add_argument(
        "--no-mdns",
        dest="mdns",
        action="store_false",
        default=True,
        help="Disable mDNS peer discovery (use only --static-worker entries).",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    static_workers = [_parse_static_worker(w) for w in args.static_worker]

    asyncio.run(
        _run(
            host=args.host,
            port=args.port,
            static_workers=static_workers,
            use_mdns=args.mdns,
        )
    )


if __name__ == "__main__":
    main()
