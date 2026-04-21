from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import uuid

from infernet.cluster.discovery import Advertisement, DiscoveryService, default_local_host
from infernet.engine import EngineConfig, MLXEngine
from infernet.transport.worker_service import serve_worker

DEFAULT_MODEL = "mlx-community/Llama-3.2-1B-Instruct-4bit"
log = logging.getLogger("infernet.node")


async def _run(
    *,
    host: str,
    port: int,
    model: str,
    eager_load: bool,
    announce_host: str,
    node_id: str,
    announce: bool,
) -> None:
    engine = MLXEngine(EngineConfig(model_id=model))
    if eager_load:
        log.info("loading model: %s", model)
        engine.load()
        log.info("model loaded")

    server = await serve_worker(engine, host=host, port=port)

    discovery: DiscoveryService | None = None
    if announce:
        discovery = DiscoveryService()
        await discovery.announce(Advertisement(node_id=node_id, host=announce_host, grpc_port=port))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _handle_signal() -> None:
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _handle_signal)

    print(
        f"infernet worker node_id={node_id} listening on {host}:{port} "
        f"(announce_host={announce_host}, announce={announce})",
        flush=True,
    )
    try:
        await stop.wait()
    finally:
        print("shutting down worker", flush=True)
        if discovery is not None:
            await discovery.close()
        await server.stop(grace=2.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Infernet worker node (gRPC + mDNS).")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--host", default="0.0.0.0", help="bind interface for gRPC")
    parser.add_argument("--port", type=int, default=50051)
    parser.add_argument(
        "--announce-host",
        default=None,
        help="IP advertised in mDNS (defaults to LAN-detected address)",
    )
    parser.add_argument(
        "--node-id",
        default=None,
        help="stable identifier for this worker (defaults to uuid4 or INFERNET_NODE_ID env)",
    )
    parser.add_argument(
        "--eager-load",
        action="store_true",
        default=True,
        help="Load the model at startup (default True).",
    )
    parser.add_argument("--lazy-load", dest="eager_load", action="store_false")
    parser.add_argument(
        "--no-announce",
        dest="announce",
        action="store_false",
        default=True,
        help="Disable mDNS announce (for localhost-only dev).",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    announce_host = args.announce_host or default_local_host()
    node_id = args.node_id or os.environ.get("INFERNET_NODE_ID") or f"node-{uuid.uuid4().hex[:8]}"

    asyncio.run(
        _run(
            host=args.host,
            port=args.port,
            model=args.model,
            eager_load=args.eager_load,
            announce_host=announce_host,
            node_id=node_id,
            announce=args.announce,
        )
    )


if __name__ == "__main__":
    main()
