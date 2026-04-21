from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from infernet.api.routes import chat, models, nodes
from infernet.cluster.discovery import Advertisement, DiscoveryService
from infernet.cluster.registry import NodeRegistry
from infernet.cluster.scheduler import NoCandidateError, Scheduler
from infernet.transport.node_client import NodeClient
from infernet.types import NodeUnavailableError


@dataclass
class AppState:
    registry: NodeRegistry
    scheduler: Scheduler
    discovery: DiscoveryService | None


def create_app(
    *,
    static_workers: list[tuple[str, str]] | None = None,
    use_mdns: bool = True,
) -> FastAPI:
    """Build the API FastAPI app.

    `static_workers` is a list of (node_id, host:port) tuples registered at startup
    without going through mDNS — useful for dev, tests, and environments without
    mDNS. `use_mdns=True` additionally watches _infernet._tcp.local. for live peers.
    """
    registry = NodeRegistry()
    scheduler = Scheduler(registry)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await registry.start()

        for node_id, addr in static_workers or []:
            host, port_s = addr.rsplit(":", 1)
            ad = Advertisement(node_id=node_id, host=host, grpc_port=int(port_s))
            await registry.add_from_ad(ad)

        discovery: DiscoveryService | None = None
        if use_mdns:
            discovery = DiscoveryService()
            loop = asyncio.get_running_loop()

            def _on_add(ad: Advertisement) -> None:
                asyncio.run_coroutine_threadsafe(registry.add_from_ad(ad), loop)

            def _on_remove(node_id: str) -> None:
                asyncio.run_coroutine_threadsafe(registry.remove(node_id), loop)

            await discovery.watch(_on_add, _on_remove)

        app.state.infernet = AppState(registry=registry, scheduler=scheduler, discovery=discovery)
        try:
            yield
        finally:
            if discovery is not None:
                await discovery.close()
            await registry.close()

    app = FastAPI(title="Infernet", version="0.1.0", lifespan=lifespan)
    app.include_router(models.router, prefix="/v1")
    app.include_router(chat.router, prefix="/v1")
    app.include_router(nodes.router, prefix="/v1")

    @app.exception_handler(NodeUnavailableError)
    async def _unavailable(_request: Request, exc: NodeUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"error": {"type": "worker_unavailable", "message": str(exc)}},
        )

    @app.exception_handler(NoCandidateError)
    async def _no_candidate(_request: Request, exc: NoCandidateError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "model_not_found", "message": str(exc)}},
        )

    @app.get("/health")
    async def health(request: Request):
        state: AppState = request.app.state.infernet
        nodes_view = state.registry.nodes
        if not nodes_view:
            raise HTTPException(status_code=503, detail="no nodes registered")
        return {
            "ok": True,
            "nodes": len(nodes_view),
            "models": state.scheduler.available_models(),
        }

    # Re-exports so callers don't need to know the implementation module.
    app.state.NodeClient = NodeClient  # type: ignore[attr-defined]
    return app
