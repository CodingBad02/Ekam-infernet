from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Callable
from dataclasses import dataclass

from zeroconf import InterfaceChoice, IPVersion, ServiceInfo, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

log = logging.getLogger("infernet.discovery")

MDNS_SERVICE_TYPE = "_infernet._tcp.local."


@dataclass(frozen=True, slots=True)
class Advertisement:
    """What a worker broadcasts on the LAN via mDNS.

    Per the exo pattern: advertise presence only. Capability data (chip, RAM,
    loaded_model) is fetched lazily over gRPC after the API connects — it's
    too verbose and stale-prone to keep in TXT records.
    """

    node_id: str
    host: str
    grpc_port: int

    @classmethod
    def from_address(cls, node_id: str, address: str) -> Advertisement:
        """Build from a 'host:port' string. IPv6 addresses would need bracket handling."""
        host, port_s = address.rsplit(":", 1)
        return cls(node_id=node_id, host=host, grpc_port=int(port_s))


def _local_host_ip() -> str:
    """Best-effort LAN IP for mDNS announce. Falls back to hostname lookup."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return socket.gethostbyname(socket.gethostname())


class DiscoveryService:
    """Async wrapper over zeroconf for announce + watch.

    Must be used inside an asyncio event loop — uses `AsyncZeroconf` so we don't
    deadlock the loop during `register_service`.

    A worker process calls `announce()`; an API process calls `watch()`. The
    same host can do both.
    """

    def __init__(self) -> None:
        # macOS + zeroconf default (InterfaceChoice.All, dual-stack) hits
        # "No route to host" on some loopback/virtual interfaces and silently
        # drops peer announces. Pin to the default interface + IPv4 only.
        self._azc = AsyncZeroconf(
            interfaces=InterfaceChoice.Default,
            ip_version=IPVersion.V4Only,
        )
        self._announced: ServiceInfo | None = None
        self._browser: AsyncServiceBrowser | None = None
        self._pending_tasks: set[asyncio.Task[None]] = set()

    async def announce(self, ad: Advertisement) -> None:
        if self._announced is not None:
            raise RuntimeError("already announced; close() before re-announcing")

        addr = socket.inet_aton(ad.host)
        info = ServiceInfo(
            type_=MDNS_SERVICE_TYPE,
            name=f"{ad.node_id}.{MDNS_SERVICE_TYPE}",
            addresses=[addr],
            port=ad.grpc_port,
            properties={b"node_id": ad.node_id.encode("utf-8")},
            server=f"{ad.node_id}.local.",
        )
        await self._azc.async_register_service(info)
        self._announced = info
        log.info("announced node_id=%s at %s:%d", ad.node_id, ad.host, ad.grpc_port)

    async def watch(
        self,
        on_add: Callable[[Advertisement], None],
        on_remove: Callable[[str], None],
    ) -> None:
        """Start watching for _infernet._tcp services.

        `on_add(advertisement)` fires when a node appears. `on_remove(node_id)`
        fires when a node's TTL expires or it unregisters. Callbacks run on
        zeroconf's internal thread — keep them fast and thread-safe; schedule any
        async work back onto your event loop with `run_coroutine_threadsafe`.
        """
        if self._browser is not None:
            raise RuntimeError("already watching; close() before re-watching")

        azc = self._azc
        name_to_node_id: dict[str, str] = {}

        async def _resolve_and_emit(service_type: str, name: str, is_update: bool) -> None:
            info = AsyncServiceInfo(service_type, name)
            resolved = await info.async_request(azc.zeroconf, 3000)
            if not resolved or info.port is None:
                log.warning("could not resolve %s", name)
                return
            addrs = info.parsed_addresses()
            if not addrs:
                return
            props = info.properties or {}
            raw_id = props.get(b"node_id")
            node_id = raw_id.decode("utf-8") if isinstance(raw_id, bytes) else name.split(".", 1)[0]
            if is_update and name in name_to_node_id:
                on_remove(name_to_node_id[name])
            name_to_node_id[name] = node_id
            on_add(Advertisement(node_id=node_id, host=addrs[0], grpc_port=info.port))

        def handler(
            zeroconf,
            service_type: str,
            name: str,
            state_change: ServiceStateChange,
        ) -> None:
            if state_change is ServiceStateChange.Removed:
                node_id = name_to_node_id.pop(name, name.split(".", 1)[0])
                on_remove(node_id)
                return
            # Called on the event loop thread but inside a synchronous signal
            # dispatch — schedule the async resolution so we don't re-enter and
            # deadlock the loop. Keep a strong reference so the task isn't GC'd.
            task = asyncio.create_task(
                _resolve_and_emit(service_type, name, state_change is ServiceStateChange.Updated)
            )
            self._pending_tasks.add(task)
            task.add_done_callback(self._pending_tasks.discard)

        self._browser = AsyncServiceBrowser(azc.zeroconf, MDNS_SERVICE_TYPE, handlers=[handler])
        log.info("watching mDNS for %s", MDNS_SERVICE_TYPE)

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.async_cancel()
            self._browser = None
        if self._announced is not None:
            try:
                await self._azc.async_unregister_service(self._announced)
            except Exception:
                log.exception("failed to unregister service")
            self._announced = None
        await self._azc.async_close()


def default_local_host() -> str:
    return _local_host_ip()


__all__ = [
    "MDNS_SERVICE_TYPE",
    "Advertisement",
    "DiscoveryService",
    "ServiceStateChange",
    "default_local_host",
]
