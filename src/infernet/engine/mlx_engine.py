from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_sampler

from infernet.types import TokenChunk


@dataclass(frozen=True, slots=True)
class EngineConfig:
    model_id: str
    max_tokens: int = 256
    temperature: float = 0.7
    top_p: float = 1.0


class MLXEngine:
    """Synchronous, in-process MLX inference engine. Lives in the worker process."""

    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        self._model: Any | None = None
        self._tokenizer: Any | None = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self.is_loaded:
            return
        # mlx_lm.load returns (model, tokenizer) by default; (model, tokenizer, config)
        # only when return_config=True, which we do not pass.
        result = load(self.config.model_id)
        self._model, self._tokenizer = result[0], result[1]

    def _render_prompt(self, messages: list[dict[str, str]]) -> str:
        assert self._tokenizer is not None
        if hasattr(self._tokenizer, "apply_chat_template"):
            return self._tokenizer.apply_chat_template(
                messages, add_generation_prompt=True, tokenize=False
            )
        return "\n".join(f"{m['role']}: {m['content']}" for m in messages) + "\nassistant:"

    def stream(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
    ) -> Iterator[TokenChunk]:
        if not self.is_loaded:
            self.load()
        assert self._model is not None and self._tokenizer is not None

        prompt = self._render_prompt(messages)
        sampler = make_sampler(
            temp=temperature if temperature is not None else self.config.temperature,
            top_p=top_p if top_p is not None else self.config.top_p,
        )
        limit = max_tokens if max_tokens is not None else self.config.max_tokens

        for response in stream_generate(
            self._model,
            self._tokenizer,
            prompt,
            max_tokens=limit,
            sampler=sampler,
        ):
            finished = response.finish_reason is not None
            yield TokenChunk(
                text=response.text,
                token=response.token,
                finished=finished,
                finish_reason=response.finish_reason or "",
            )
