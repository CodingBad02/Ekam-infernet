from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from infernet.cluster.discovery import Advertisement
from infernet.cluster.registry import NodeRegistry
from infernet.cluster.scheduler import NoCandidateError, Scheduler

from .conftest import FakeEngine, spawn_test_worker


@pytest.fixture
async def two_workers() -> AsyncIterator[tuple[str, str]]:
    a_server, a_addr = await spawn_test_worker(FakeEngine(model_id="m/1B", tokens=["A", "B"]))
    b_server, b_addr = await spawn_test_worker(FakeEngine(model_id="m/3B", tokens=["C", "D"]))
    try:
        yield a_addr, b_addr
    finally:
        await a_server.stop(grace=1.0)
        await b_server.stop(grace=1.0)


async def test_registry_and_scheduler_routing(two_workers: tuple[str, str]) -> None:
    a_addr, b_addr = two_workers
    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement.from_address("A", a_addr))
        await registry.add_from_ad(Advertisement.from_address("B", b_addr))

        scheduler = Scheduler(registry)
        assert set(scheduler.available_models()) == {"m/1B", "m/3B"}
        assert scheduler.pick("m/1B").entry.node_id == "A"
        assert scheduler.pick("m/3B").entry.node_id == "B"

        with pytest.raises(NoCandidateError):
            scheduler.pick("m/missing")
    finally:
        await registry.close()


async def test_lease_tracks_active_requests(two_workers: tuple[str, str]) -> None:
    a_addr, _ = two_workers
    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement.from_address("A", a_addr))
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
    registry = NodeRegistry(heartbeat_sec=1000, stale_after_sec=1000)
    await registry.start()
    try:
        await registry.add_from_ad(Advertisement.from_address("A", a_addr))
        assert len(registry.nodes) == 1
        await registry.remove("A")
        assert registry.nodes == []
    finally:
        await registry.close()
