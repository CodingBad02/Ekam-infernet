from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field

from infernet.cluster.discovery import Advertisement
from infernet.transport.node_client import NodeClient
from infernet.types import NodeUnavailableError, WorkerStatus

log = logging.getLogger("infernet.registry")


@dataclass
class NodeEntry:
    node_id: str
    address: str
    client: NodeClient
    last_status: WorkerStatus | None = None
    last_seen: float = field(default_factory=time.time)
    active_requests: int = 0


class NodeRegistry:
    """In-memory cluster view owned by an API process.

    - Discovery feeds `add_from_ad` / `remove`.
    - A background heartbeat loop refreshes `last_status` every `heartbeat_sec`.
    - Entries drop after `stale_after_sec` without a successful heartbeat.
    """

    def __init__(
        self,
        heartbeat_sec: float = 5.0,
        stale_after_sec: float = 15.0,
    ) -> None:
        self._heartbeat_sec = heartbeat_sec
        self._stale_after_sec = stale_after_sec
        self._nodes: dict[str, NodeEntry] = {}
        self._lock = asyncio.Lock()
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def nodes(self) -> list[NodeEntry]:
        return list(self._nodes.values())

    def get(self, node_id: str) -> NodeEntry | None:
        return self._nodes.get(node_id)

    async def add_from_ad(self, ad: Advertisement) -> None:
        if self._closed:
            return
        async with self._lock:
            existing = self._nodes.get(ad.node_id)
            if existing is not None and existing.address == f"{ad.host}:{ad.grpc_port}":
                return
            if existing is not None:
                await existing.client.close()
            client = NodeClient(f"{ad.host}:{ad.grpc_port}")
            await client.connect()
            self._nodes[ad.node_id] = NodeEntry(
                node_id=ad.node_id,
                address=f"{ad.host}:{ad.grpc_port}",
                client=client,
            )
            log.info("registered node_id=%s at %s:%d", ad.node_id, ad.host, ad.grpc_port)
        await self._refresh_one(ad.node_id)

    async def remove(self, node_id: str) -> None:
        async with self._lock:
            entry = self._nodes.pop(node_id, None)
        if entry is not None:
            await entry.client.close()
            log.info("deregistered node_id=%s", node_id)

    async def _refresh_one(self, node_id: str) -> None:
        entry = self._nodes.get(node_id)
        if entry is None:
            return
        try:
            status = await entry.client.get_status()
        except NodeUnavailableError:
            log.debug("heartbeat failed for %s", node_id)
            return
        entry.last_status = status
        entry.last_seen = time.time()

    async def start(self) -> None:
        if self._heartbeat_task is not None:
            return
        self._heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(), name="registry-heartbeat"
        )

    async def _heartbeat_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(self._heartbeat_sec)
            for node_id in list(self._nodes):
                await self._refresh_one(node_id)
                entry = self._nodes.get(node_id)
                if entry is not None and time.time() - entry.last_seen > self._stale_after_sec:
                    log.info("evicting stale node_id=%s", node_id)
                    await self.remove(node_id)

    async def close(self) -> None:
        self._closed = True
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._heartbeat_task
            self._heartbeat_task = None
        for entry in list(self._nodes.values()):
            await entry.client.close()
        self._nodes.clear()
