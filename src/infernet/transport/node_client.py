from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import grpc

from infernet.transport import infernet_pb2 as pb
from infernet.transport import infernet_pb2_grpc as pb_grpc
from infernet.types import NodeUnavailableError, TokenChunk, WorkerStatus

log = logging.getLogger("infernet.node_client")

# gRPC error codes that mean "worker isn't answering" rather than "bad request".
_UNAVAILABLE_CODES = frozenset(
    {
        grpc.StatusCode.UNAVAILABLE,
        grpc.StatusCode.DEADLINE_EXCEEDED,
        grpc.StatusCode.CANCELLED,
        grpc.StatusCode.UNKNOWN,
    }
)


class NodeClient:
    """Async gRPC client for a single worker node.

    Implements the InferenceEngine protocol used by the API process. Maps gRPC
    availability errors into NodeUnavailableError so the FastAPI layer can return
    a clean 503 regardless of the underlying transport failure.
    """

    def __init__(self, target: str) -> None:
        self._target = target
        self._channel: grpc.aio.Channel | None = None
        self._stub: pb_grpc.WorkerStub | None = None

    @property
    def target(self) -> str:
        return self._target

    async def connect(self) -> None:
        if self._channel is not None:
            return
        self._channel = grpc.aio.insecure_channel(self._target)
        self._stub = pb_grpc.WorkerStub(self._channel)

    async def close(self) -> None:
        if self._channel is not None:
            await self._channel.close()
            self._channel = None
            self._stub = None

    def _stub_or_raise(self) -> pb_grpc.WorkerStub:
        if self._stub is None:
            raise NodeUnavailableError(f"node client for {self._target} is not connected")
        return self._stub

    def _unavailable_from(self, exc: grpc.aio.AioRpcError) -> NodeUnavailableError:
        return NodeUnavailableError(
            f"worker at {self._target} unavailable: {exc.details() or exc.code().name}"
        )

    async def get_status(self) -> WorkerStatus:
        stub = self._stub_or_raise()
        try:
            resp = await stub.GetStatus(pb.GetStatusRequest(), timeout=5.0)
        except grpc.aio.AioRpcError as exc:
            if exc.code() in _UNAVAILABLE_CODES:
                raise self._unavailable_from(exc) from exc
            raise
        return WorkerStatus(
            chip=resp.chip,
            ram_gb=resp.ram_gb,
            available_ram_gb=resp.available_ram_gb,
            macos_version=resp.macos_version,
            mlx_version=resp.mlx_version,
            loaded_model=resp.loaded_model,
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
    ) -> AsyncIterator[TokenChunk]:
        stub = self._stub_or_raise()
        req = pb.GenerateRequest(
            model="",  # model routing happens in the API layer; worker serves whatever it has
            messages=[pb.Message(role=m["role"], content=m["content"]) for m in messages],
        )
        if max_tokens is not None:
            req.max_tokens = max_tokens
        if temperature is not None:
            req.temperature = temperature
        if top_p is not None:
            req.top_p = top_p

        call = stub.Generate(req)
        try:
            async for chunk in call:
                yield TokenChunk(
                    text=chunk.text,
                    token=chunk.token,
                    finished=chunk.finished,
                    finish_reason=chunk.finish_reason,
                )
        except grpc.aio.AioRpcError as exc:
            if exc.code() in _UNAVAILABLE_CODES:
                raise self._unavailable_from(exc) from exc
            raise
