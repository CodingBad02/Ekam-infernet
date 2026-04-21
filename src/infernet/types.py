from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


class NodeUnavailableError(RuntimeError):
    """Raised when a worker node is unreachable, uninitialised, or drops mid-call."""


@dataclass(frozen=True, slots=True)
class WorkerStatus:
    chip: str
    ram_gb: float
    available_ram_gb: float
    macos_version: str
    mlx_version: str
    loaded_model: str


@dataclass(frozen=True, slots=True)
class TokenChunk:
    text: str
    token: int
    finished: bool
    finish_reason: str = ""


class InferenceEngine(Protocol):
    async def get_status(self) -> WorkerStatus: ...

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
    ) -> AsyncIterator[TokenChunk]: ...
