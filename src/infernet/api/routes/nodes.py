from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/nodes")
async def list_nodes(request: Request):
    state = request.app.state.infernet
    return {
        "nodes": [
            {
                "node_id": n.node_id,
                "address": n.address,
                "active_requests": n.active_requests,
                "last_seen": n.last_seen,
                "status": (
                    None
                    if n.last_status is None
                    else {
                        "chip": n.last_status.chip,
                        "ram_gb": n.last_status.ram_gb,
                        "available_ram_gb": n.last_status.available_ram_gb,
                        "macos_version": n.last_status.macos_version,
                        "mlx_version": n.last_status.mlx_version,
                        "loaded_model": n.last_status.loaded_model,
                    }
                ),
            }
            for n in state.registry.nodes
        ]
    }
