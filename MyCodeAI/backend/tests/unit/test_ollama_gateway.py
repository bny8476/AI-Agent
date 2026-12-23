import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts.ollama_gateway import MAX_BODY_BYTES, create_gateway_app


def test_missing_token_prevents_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLLAMA_GATEWAY_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="OLLAMA_GATEWAY_TOKEN"):
        create_gateway_app()


def test_auth_allowlist_validation_and_body_limits(caplog: pytest.LogCaptureFixture) -> None:
    app = create_gateway_app(token="super-secret-gw-token")
    client = TestClient(app)

    # Missing / wrong token
    assert client.post("/api/chat", json={"model": "qwen3:0.6b", "stream": False}).status_code == 401
    r_bad = client.post(
        "/api/chat",
        headers={"Authorization": "Bearer wrong-token"},
        json={"model": "qwen3:0.6b", "stream": False},
    )
    assert r_bad.status_code == 401
    assert "super-secret-gw-token" not in r_bad.text
    assert "wrong-token" not in caplog.text

    # Unsupported path & method
    assert client.post("/api/tags", headers={"Authorization": "Bearer super-secret-gw-token"}).status_code == 404
    assert client.get("/api/chat", headers={"Authorization": "Bearer super-secret-gw-token"}).status_code == 405

    # stream=true or missing stream rejected
    assert (
        client.post(
            "/api/chat",
            headers={"Authorization": "Bearer super-secret-gw-token"},
            json={"model": "qwen3:0.6b", "stream": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat",
            headers={"Authorization": "Bearer super-secret-gw-token"},
            json={"model": "qwen3:0.6b"},
        ).status_code
        == 422
    )

    # Invalid JSON & invalid embed payload
    assert (
        client.post(
            "/api/chat",
            headers={"Authorization": "Bearer super-secret-gw-token", "Content-Type": "application/json"},
            content=b"{bad",
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/embed",
            headers={"Authorization": "Bearer super-secret-gw-token"},
            json={"model": "", "input": 123},
        ).status_code
        == 422
    )

    # Oversized body (> 1 MB)
    oversized = b"{" + b"a" * (MAX_BODY_BYTES + 10) + b"}"
    assert (
        client.post(
            "/api/chat",
            headers={"Authorization": "Bearer super-secret-gw-token"},
            content=oversized,
        ).status_code
        == 413
    )


def test_forwarding_and_upstream_errors() -> None:
    app = create_gateway_app(token="gw-tok")
    client = TestClient(app)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"message": {"content": "hi"}}
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        res = client.post(
            "/api/chat",
            headers={"Authorization": "Bearer gw-tok"},
            json={"model": "qwen3:0.6b", "stream": False, "messages": []},
        )
    assert res.status_code == 200
    assert res.json() == {"message": {"content": "hi"}}
    assert "Authorization" not in mock_http.post.call_args.kwargs["headers"]

    mock_resp.json.return_value = {"embeddings": [[0.1, 0.2]]}
    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        res_e = client.post(
            "/api/embed",
            headers={"Authorization": "Bearer gw-tok"},
            json={"model": "all-minilm", "input": ["hello"]},
        )
    assert res_e.status_code == 200
    assert res_e.json() == {"embeddings": [[0.1, 0.2]]}

    mock_http.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        assert (
            client.post(
                "/api/chat",
                headers={"Authorization": "Bearer gw-tok"},
                json={"model": "qwen3:0.6b", "stream": False},
            ).status_code
            == 504
        )

    mock_http.post = AsyncMock(side_effect=httpx.ConnectError("refused"))
    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        assert (
            client.post(
                "/api/embed",
                headers={"Authorization": "Bearer gw-tok"},
                json={"model": "all-minilm", "input": "hi"},
            ).status_code
            == 503
        )


@pytest.mark.asyncio
async def test_bounded_admission_1_active_2_waiting() -> None:
    app = create_gateway_app(token="gw-tok")
    gate = app.state.gate
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold() -> None:
        async with gate.slot():
            entered.set()
            await release.wait()

    t1 = asyncio.create_task(hold())
    await entered.wait()
    assert gate.active_count == 1

    w1 = asyncio.create_task(hold())
    await asyncio.sleep(0)
    w2 = asyncio.create_task(hold())
    await asyncio.sleep(0)
    assert gate.waiting_count == 2

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        async with gate.slot():
            pass
    assert exc.value.status_code == 503

    release.set()
    await asyncio.gather(t1, w1, w2)
    assert gate.active_count == 0
    assert gate.waiting_count == 0


@pytest.mark.asyncio
async def test_chunked_oversized_body_without_content_length_returns_413() -> None:
    app = create_gateway_app(token="gw-tok")

    async def chunked_body():
        yield b'{"model":"qwen3:0.6b","stream":false,"data":"'
        yield b"x" * (MAX_BODY_BYTES + 64)
        yield b'"}'

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post(
            "/api/chat",
            headers={"Authorization": "Bearer gw-tok"},
            content=chunked_body(),
        )
    assert res.status_code == 413


def test_capacity_released_after_upstream_timeout() -> None:
    app = create_gateway_app(token="gw-tok")
    client = TestClient(app)

    mock_http = MagicMock()
    mock_http.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        r1 = client.post(
            "/api/chat",
            headers={"Authorization": "Bearer gw-tok"},
            json={"model": "qwen3:0.6b", "stream": False},
        )
    assert r1.status_code == 504
    assert app.state.gate.active_count == 0

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"message": {"content": "recovered"}}
    mock_http.post = AsyncMock(return_value=mock_resp)

    with patch("scripts.ollama_gateway.httpx.AsyncClient", return_value=mock_http):
        r2 = client.post(
            "/api/chat",
            headers={"Authorization": "Bearer gw-tok"},
            json={"model": "qwen3:0.6b", "stream": False},
        )
    assert r2.status_code == 200
    assert r2.json() == {"message": {"content": "recovered"}}
    assert app.state.gate.active_count == 0


@pytest.mark.asyncio
async def test_capacity_released_after_cancellation_and_exception() -> None:
    app = create_gateway_app(token="gw-tok")
    gate = app.state.gate
    active_entered = asyncio.Event()
    waiter_entered = asyncio.Event()

    async def active_task() -> None:
        async with gate.slot():
            active_entered.set()
            await asyncio.Future()

    async def waiting_task() -> None:
        async with gate.slot():
            waiter_entered.set()

    t1 = asyncio.create_task(active_task())
    await active_entered.wait()
    t2 = asyncio.create_task(waiting_task())
    await asyncio.sleep(0)
    assert gate.waiting_count == 1

    t1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t1

    await waiter_entered.wait()
    await t2
    assert gate.active_count == 0
    assert gate.waiting_count == 0

    # Ordinary exception releases capacity
    with pytest.raises(RuntimeError, match="boom"):
        async with gate.slot():
            raise RuntimeError("boom")
    assert gate.active_count == 0

    async with gate.slot():
        assert gate.active_count == 1
    assert gate.active_count == 0
