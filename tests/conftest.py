from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field

import grpc
import pytest

from infernet.transport import infernet_pb2_grpc as pb_grpc
from infernet.transport.worker_service import WorkerServicer
from infernet.types import TokenChunk


@dataclass
class FakeEngineConfig:
    model_id: str


@dataclass
class FakeEngine:
    """Duck-typed MLXEngine stand-in. Used by in-process gRPC worker tests."""

    model_id: str = "test/fake-1b"
    tokens: list[str] = field(default_factory=lambda: ["Hi", ", ", "world", "!"])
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


async def spawn_test_worker(engine: FakeEngine) -> tuple[grpc.aio.Server, str]:
    """Start an in-process grpc.aio Worker server bound to a free loopback port.

    Caller is responsible for calling `await server.stop(grace=...)` when done.
    """
    server = grpc.aio.server()
    pb_grpc.add_WorkerServicer_to_server(WorkerServicer(engine), server)  # type: ignore[arg-type]
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    return server, f"127.0.0.1:{port}"


@pytest.fixture
async def fake_engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
async def worker_address(fake_engine: FakeEngine) -> AsyncIterator[str]:
    server, addr = await spawn_test_worker(fake_engine)
    try:
        yield addr
    finally:
        await server.stop(grace=1.0)
