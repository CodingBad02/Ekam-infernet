from __future__ import annotations

import pytest

from infernet.transport.node_client import NodeClient
from infernet.types import NodeUnavailableError


async def test_get_status_returns_loaded_model(worker_address: str) -> None:
    client = NodeClient(worker_address)
    await client.connect()
    try:
        status = await client.get_status()
        assert status.loaded_model == "test/fake-1b"
        assert status.chip  # device profile populated
    finally:
        await client.close()


async def test_stream_yields_tokens_and_terminates(worker_address: str) -> None:
    client = NodeClient(worker_address)
    await client.connect()
    try:
        chunks = [c async for c in client.stream([{"role": "user", "content": "hi"}])]
        body = "".join(c.text for c in chunks if not c.finished)
        assert body == "Hi, world!"
        assert chunks[-1].finished
        assert chunks[-1].finish_reason == "stop"
    finally:
        await client.close()


async def test_dead_worker_raises_node_unavailable() -> None:
    # 127.0.0.1:1 is almost certainly unreachable — use it as a "dead" target.
    client = NodeClient("127.0.0.1:1")
    await client.connect()
    try:
        with pytest.raises(NodeUnavailableError):
            await client.get_status()
    finally:
        await client.close()


async def test_unconnected_client_raises() -> None:
    client = NodeClient("127.0.0.1:65535")
    with pytest.raises(NodeUnavailableError):
        await client.get_status()
