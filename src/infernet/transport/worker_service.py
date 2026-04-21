from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import grpc

from infernet.device import profile_device
from infernet.engine import EngineConfig, MLXEngine
from infernet.transport import infernet_pb2 as pb
from infernet.transport import infernet_pb2_grpc as pb_grpc

log = logging.getLogger("infernet.worker")


class WorkerServicer(pb_grpc.WorkerServicer):
    """gRPC-facing wrapper around an in-process MLXEngine.

    Runs in the worker process. The API node's NodeClient is the sole caller.
    """

    def __init__(self, engine: MLXEngine) -> None:
        self._engine = engine

    async def GetStatus(
        self,
        request: pb.GetStatusRequest,
        context: grpc.aio.ServicerContext,
    ) -> pb.GetStatusResponse:
        device = profile_device()
        return pb.GetStatusResponse(
            chip=device.chip,
            ram_gb=device.ram_gb,
            available_ram_gb=device.available_ram_gb,
            macos_version=device.macos_version,
            mlx_version=device.mlx_version,
            loaded_model=self._engine.config.model_id if self._engine.is_loaded else "",
        )

    async def Generate(
        self,
        request: pb.GenerateRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[pb.GenerateChunk]:
        messages = [{"role": m.role, "content": m.content} for m in request.messages]
        kwargs: dict[str, object] = {}
        if request.HasField("max_tokens"):
            kwargs["max_tokens"] = request.max_tokens
        if request.HasField("temperature"):
            kwargs["temperature"] = request.temperature
        if request.HasField("top_p"):
            kwargs["top_p"] = request.top_p

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[pb.GenerateChunk | None] = asyncio.Queue(maxsize=64)

        def produce() -> None:
            try:
                for chunk in self._engine.stream(messages, **kwargs):  # type: ignore[arg-type]
                    msg = pb.GenerateChunk(
                        text=chunk.text,
                        token=chunk.token,
                        finished=chunk.finished,
                        finish_reason=chunk.finish_reason,
                    )
                    asyncio.run_coroutine_threadsafe(queue.put(msg), loop).result()
                    if chunk.finished:
                        break
            finally:
                asyncio.run_coroutine_threadsafe(queue.put(None), loop).result()

        producer_task = loop.run_in_executor(None, produce)
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
            await producer_task  # surface any producer exception
        except asyncio.CancelledError:
            producer_task.cancel()
            raise


async def serve_worker(engine: MLXEngine, host: str, port: int) -> grpc.aio.Server:
    server = grpc.aio.server()
    pb_grpc.add_WorkerServicer_to_server(WorkerServicer(engine), server)
    server.add_insecure_port(f"{host}:{port}")
    await server.start()
    log.info("worker listening on %s:%d", host, port)
    return server


__all__ = ["EngineConfig", "MLXEngine", "WorkerServicer", "serve_worker"]
