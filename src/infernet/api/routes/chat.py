from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from infernet.api.schemas import (
    ChatCompletionChoice,
    ChatCompletionChunk,
    ChatCompletionChunkChoice,
    ChatCompletionDelta,
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    Usage,
)
from infernet.cluster.scheduler import Placement, Scheduler
from infernet.types import InferenceEngine

router = APIRouter()


def _completion_id() -> str:
    return f"chatcmpl-{uuid.uuid4().hex[:24]}"


def _finish_reason(chunk_finish: str | None, token_count: int, max_tokens: int | None) -> str:
    if chunk_finish:
        return chunk_finish
    if max_tokens is not None and token_count >= max_tokens:
        return "length"
    return "stop"


@router.post("/chat/completions")
async def chat_completions(request: Request, body: ChatCompletionRequest):
    scheduler: Scheduler = request.app.state.infernet.scheduler
    placement = scheduler.pick(body.model)  # raises NoCandidateError → 404 via handler
    messages_dicts = [m.model_dump(exclude_none=True) for m in body.messages]
    completion_id = _completion_id()
    created = int(time.time())

    if body.stream:
        return StreamingResponse(
            _stream_sse(
                scheduler,
                placement,
                messages_dicts,
                model_id=body.model,
                completion_id=completion_id,
                created=created,
                max_tokens=body.max_tokens,
                temperature=body.temperature,
                top_p=body.top_p,
            ),
            media_type="text/event-stream",
        )

    with scheduler.lease(placement) as entry:
        engine: InferenceEngine = entry.client
        pieces: list[str] = []
        token_count = 0
        final_finish: str | None = None
        async for chunk in engine.stream(
            messages_dicts,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            top_p=body.top_p,
        ):
            if chunk.finished:
                final_finish = chunk.finish_reason or None
                break
            pieces.append(chunk.text)
            token_count += 1

    finish = _finish_reason(final_finish, token_count, body.max_tokens)
    return ChatCompletionResponse(
        id=completion_id,
        created=created,
        model=body.model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChatMessage(role="assistant", content="".join(pieces)),
                finish_reason=finish,  # type: ignore[arg-type]
            )
        ],
        usage=Usage(completion_tokens=token_count, total_tokens=token_count),
    )


def _chunk_event(
    completion_id: str,
    created: int,
    model_id: str,
    *,
    delta: ChatCompletionDelta,
    finish_reason: str | None = None,
) -> str:
    payload = ChatCompletionChunk(
        id=completion_id,
        created=created,
        model=model_id,
        choices=[
            ChatCompletionChunkChoice(
                index=0,
                delta=delta,
                finish_reason=finish_reason,  # type: ignore[arg-type]
            )
        ],
    )
    return f"data: {payload.model_dump_json()}\n\n"


async def _stream_sse(
    scheduler: Scheduler,
    placement: Placement,
    messages: list[dict],
    *,
    model_id: str,
    completion_id: str,
    created: int,
    max_tokens: int | None,
    temperature: float | None,
    top_p: float | None,
) -> AsyncIterator[str]:
    yield _chunk_event(
        completion_id,
        created,
        model_id,
        delta=ChatCompletionDelta(role="assistant", content=""),
    )

    token_count = 0
    final_finish: str | None = None
    with scheduler.lease(placement) as entry:
        engine: InferenceEngine = entry.client
        async for chunk in engine.stream(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=top_p,
        ):
            if chunk.finished:
                final_finish = chunk.finish_reason or None
                break
            token_count += 1
            yield _chunk_event(
                completion_id,
                created,
                model_id,
                delta=ChatCompletionDelta(content=chunk.text),
            )

    yield _chunk_event(
        completion_id,
        created,
        model_id,
        delta=ChatCompletionDelta(),
        finish_reason=_finish_reason(final_finish, token_count, max_tokens),
    )
    yield "data: [DONE]\n\n"
