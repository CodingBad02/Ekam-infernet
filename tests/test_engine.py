from __future__ import annotations

import pytest

from infernet.engine import EngineConfig, MLXEngine

TINY_MODEL = "mlx-community/Llama-3.2-1B-Instruct-4bit"


@pytest.mark.slow
def test_engine_streams_tokens() -> None:
    engine = MLXEngine(EngineConfig(model_id=TINY_MODEL, max_tokens=5))
    chunks = list(engine.stream([{"role": "user", "content": "Say hi."}], max_tokens=5))
    assert chunks, "engine produced no chunks"
    body = "".join(c.text for c in chunks if not c.finished)
    assert body.strip(), "engine produced empty output"


def test_engine_config_defaults() -> None:
    config = EngineConfig(model_id="foo")
    assert config.max_tokens == 256
    assert config.temperature == 0.7
    assert config.top_p == 1.0


def test_engine_not_loaded_by_default() -> None:
    engine = MLXEngine(EngineConfig(model_id="foo"))
    assert engine.is_loaded is False
