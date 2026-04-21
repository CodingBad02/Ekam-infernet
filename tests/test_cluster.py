from __future__ import annotations

from collections.abc import AsyncIterator

import grpc
import pytest

from infernet.cluster.discovery import Advertisement
from infernet.cluster.registry import NodeRegistry
from infernet.cluster.scheduler import NoCandidateError, Scheduler
from infernet.transport import infernet_pb2_grpc as pb_grpc
from infernet.transport.worker_service import WorkerServicer

from .conftest import FakeEngine


async def _spawn(engine: FakeEngine) -> tuple[grpc.aio.Server, str]:
    server = grpc.aio.server()
    pb_grpc.add_WorkerServicer_to_server(WorkerServicer(engine), server)  # type: ignore[arg-type]
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    return server, f"127.0.0.1:{port}"


@pytest.fixture
async def two_workers() -> AsyncIterator[tuple[str, str]]:
    a_engine = FakeEngine(model_id="m/1B", tokens=["A", "B"])
    b_engine = FakeEngine(model_id="m/3B", tokens=["C", "D"])
    a_server, a_addr = await _spawn(a_engine)
    b_server, b_addr = await _spawn(b_engine)
    try:
        yield a_addr, b_addr
    finally:
        await a_server.stop(grace=1.0)
        await b_server.stop(grace=1.0)


async def test_registry_and_scheduler_routing(two_workers: tuple[str, str]) -> None:
    a_addr, b_addr = two_workers
    a_host, a_port = a_addr.rsplit(":", 1)
    b_host, b_port = b_addr.rsplit(":", 1)

    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement(node_id="A", host=a_host, grpc_port=int(a_port)))
        await registry.add_from_ad(Advertisement(node_id="B", host=b_host, grpc_port=int(b_port)))

        scheduler = Scheduler(registry)
        assert set(scheduler.available_models()) == {"m/1B", "m/3B"}

        p1 = scheduler.pick("m/1B")
        assert p1.entry.node_id == "A"

        p2 = scheduler.pick("m/3B")
        assert p2.entry.node_id == "B"

        with pytest.raises(NoCandidateError):
            scheduler.pick("m/missing")
    finally:
        await registry.close()


async def test_lease_tracks_active_requests(two_workers: tuple[str, str]) -> None:
    a_addr, _ = two_workers
    a_host, a_port = a_addr.rsplit(":", 1)

    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement(node_id="A", host=a_host, grpc_port=int(a_port)))
        scheduler = Scheduler(registry)
        placement = scheduler.pick("m/1B")

        assert placement.entry.active_requests == 0
        with scheduler.lease(placement) as entry:
            assert entry.active_requests == 1
        assert placement.entry.active_requests == 0
    finally:
        await registry.close()


async def test_remove_drops_node(two_workers: tuple[str, str]) -> None:
    a_addr, _ = two_workers
    a_host, a_port = a_addr.rsplit(":", 1)

    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement(node_id="A", host=a_host, grpc_port=int(a_port)))
        assert len(registry.nodes) == 1
        await registry.remove("A")
        assert registry.nodes == []
    finally:
        await registry.close()
