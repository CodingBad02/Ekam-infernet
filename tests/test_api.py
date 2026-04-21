from __future__ import annotations

import json
from collections.abc import Iterator

import grpc
import pytest
from fastapi.testclient import TestClient

from infernet.api.app import create_app
from infernet.transport import infernet_pb2_grpc as pb_grpc
from infernet.transport.worker_service import WorkerServicer

from .conftest import FakeEngine

MODEL_ID = "test/fake-1b"


@pytest.fixture
def live_worker() -> Iterator[str]:
    """Synchronous fixture: runs a grpc.aio server on a thread so TestClient can drive it."""
    import asyncio
    import threading

    engine = FakeEngine(model_id=MODEL_ID)
    loop = asyncio.new_event_loop()
    server_holder: dict[str, object] = {}

    def run_loop():
        asyncio.set_event_loop(loop)
        loop.run_forever()

    thread = threading.Thread(target=run_loop, daemon=True)
    thread.start()

    async def _start():
        server = grpc.aio.server()
        pb_grpc.add_WorkerServicer_to_server(WorkerServicer(engine), server)  # type: ignore[arg-type]
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        return server, port

    future = asyncio.run_coroutine_threadsafe(_start(), loop)
    server, port = future.result(timeout=5)
    server_holder["server"] = server

    try:
        yield f"127.0.0.1:{port}"
    finally:

        async def _stop():
            await server.stop(grace=1.0)

        asyncio.run_coroutine_threadsafe(_stop(), loop).result(timeout=5)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)


@pytest.fixture
def client(live_worker: str) -> Iterator[TestClient]:
    app = create_app(
        static_workers=[("fake-worker", live_worker)],
        use_mdns=False,
    )
    with TestClient(app) as c:
        yield c


def test_list_models(client: TestClient) -> None:
    resp = client.get("/v1/models")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["object"] == "list"
    assert any(m["id"] == MODEL_ID for m in payload["data"])


def test_nodes_endpoint(client: TestClient) -> None:
    resp = client.get("/v1/nodes")
    assert resp.status_code == 200
    nodes = resp.json()["nodes"]
    assert len(nodes) == 1
    assert nodes[0]["node_id"] == "fake-worker"
    assert nodes[0]["status"]["loaded_model"] == MODEL_ID


def test_chat_non_streaming(client: TestClient) -> None:
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["choices"][0]["message"]["content"] == "Hi, world!"
    assert payload["choices"][0]["finish_reason"] == "stop"


def test_chat_streaming(client: TestClient) -> None:
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
    ) as resp:
        assert resp.status_code == 200
        events: list[str] = []
        for raw in resp.iter_lines():
            if raw.startswith("data: "):
                events.append(raw.removeprefix("data: "))

    assert events[-1] == "[DONE]"
    parsed = [json.loads(e) for e in events[:-1]]
    content = "".join(p["choices"][0]["delta"].get("content") or "" for p in parsed)
    assert content == "Hi, world!"
    assert parsed[-1]["choices"][0]["finish_reason"] == "stop"


def test_unknown_model_returns_404(client: TestClient) -> None:
    resp = client.post(
        "/v1/chat/completions",
        json={"model": "other/nope", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["type"] == "model_not_found"


def test_malformed_request_returns_422(client: TestClient) -> None:
    resp = client.post("/v1/chat/completions", json={"model": MODEL_ID})
    assert resp.status_code == 422


def test_health_ok(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert MODEL_ID in body["models"]


def test_no_nodes_returns_503() -> None:
    app = create_app(static_workers=[], use_mdns=False)
    with TestClient(app) as c:
        resp = c.get("/health")
        assert resp.status_code == 503
