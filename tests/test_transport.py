from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field

import grpc
import pytest

from infernet.transport import infernet_pb2_grpc as pb_grpc
from infernet.transport.node_client import NodeClient
from infernet.transport.worker_service import WorkerServicer
from infernet.types import NodeUnavailableError, TokenChunk


@dataclass
class FakeEngineConfig:
    model_id: str


@dataclass
class FakeEngine:
    """Duck-typed MLXEngine stand-in; avoids loading real MLX models in tests."""

    model_id: str = "test/fake-1b"
    tokens: list[str] = field(default_factory=lambda: ["Hi", ", ", "there", "!"])
    _loaded: bool = True

    @property
    def config(self) -> FakeEngineConfig:
        return FakeEngineConfig(model_id=self.model_id)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
    ) -> Iterator[TokenChunk]:
        for i, t in enumerate(self.tokens):
            yield TokenChunk(text=t, token=i, finished=False)
        yield TokenChunk(text="", token=-1, finished=True, finish_reason="stop")


@pytest.fixture
async def worker_address() -> AsyncIterator[str]:
    engine = FakeEngine()
    server = grpc.aio.server()
    pb_grpc.add_WorkerServicer_to_server(WorkerServicer(engine), server)  # type: ignore[arg-type]
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        yield f"127.0.0.1:{port}"
    finally:
        await server.stop(grace=1.0)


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
        assert body == "Hi, there!"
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
    # Do not call close(); nothing was opened.
    _ = asyncio.current_task  # silence unused import if future edits add one
