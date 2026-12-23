import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Response
from pydantic import ValidationError
from starlette.requests import Request

from backend.app.auth.routes import _delete_auth_cookies, _set_auth_cookie, _set_csrf_cookie
from backend.app.config.settings import Settings
from backend.app.llm.local import ChatMessage, LocalLLMProvider
from backend.app.rag.embeddings import EmbeddingUnavailableError, OllamaEmbeddingClient


def _make_request(scheme: str = "http") -> Request:
    return Request({"type": "http", "scheme": scheme, "path": "/", "headers": []})


def test_cookie_creation_and_deletion_attributes() -> None:
    local_settings = Settings(deployment_mode="local")
    req_http = _make_request("http")
    resp_local = Response()
    _set_auth_cookie(resp_local, "tok", local_settings)
    _set_csrf_cookie(resp_local, req_http, "csrf", local_settings)
    set_headers = resp_local.headers.getlist("set-cookie")
    assert any("access_token=tok" in h and "HttpOnly" in h and "SameSite=lax" in h for h in set_headers)
    assert any("csrf_token=csrf" in h and "SameSite=lax" in h for h in set_headers)

    del_local = Response()
    _delete_auth_cookies(del_local, req_http, local_settings)
    del_headers = del_local.headers.getlist("set-cookie")
    assert any("access_token=\"\"" in h and "HttpOnly" in h and "SameSite=lax" in h for h in del_headers)
    assert any("csrf_token=\"\"" in h and "SameSite=lax" in h for h in del_headers)

    prod_settings = Settings(
        deployment_mode="local",
        cookie_samesite="none",
        cookie_secure=True,
        cookie_domain=".example.com",
    )
    req_https = _make_request("https")
    del_prod = Response()
    _delete_auth_cookies(del_prod, req_https, prod_settings)
    prod_headers = del_prod.headers.getlist("set-cookie")
    assert any(
        "access_token=\"\"" in h
        and "Domain=.example.com" in h
        and "HttpOnly" in h
        and "SameSite=none" in h
        and "Secure" in h
        for h in prod_headers
    )
    assert any(
        "csrf_token=\"\"" in h
        and "Domain=.example.com" in h
        and "SameSite=none" in h
        and "Secure" in h
        for h in prod_headers
    )


def test_cookie_settings_validation() -> None:
    local = Settings(deployment_mode="local")
    assert local.cookie_samesite == "lax"
    assert local.cookie_secure is None
    assert local.cookie_domain is None

    prod = Settings(
        deployment_mode="local",
        cookie_samesite="none",
        cookie_secure=True,
        cookie_domain=".example.com",
    )
    assert prod.cookie_samesite == "none"
    assert prod.cookie_secure is True
    assert prod.cookie_domain == ".example.com"

    with pytest.raises(ValidationError):
        Settings(deployment_mode="local", cookie_samesite="invalid")  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="COOKIE_SECURE=true"):
        Settings(deployment_mode="local", cookie_samesite="none", cookie_secure=False)

    with pytest.raises(ValidationError, match="CF_ACCESS_CLIENT_ID"):
        Settings(deployment_mode="local", cf_access_client_id="only-id", cf_access_client_secret="")


def test_local_llm_provider_cf_access_incomplete_raises() -> None:
    with pytest.raises(ValueError, match="CF_ACCESS_CLIENT_ID"):
        LocalLLMProvider(
            model="qwen3:0.6b",
            cf_access_client_id="id-only",
            cf_access_client_secret="",
        )


@pytest.mark.asyncio
async def test_local_llm_provider_sends_cf_access_headers_on_chat_and_stream() -> None:
    provider = LocalLLMProvider(
        model="qwen3:0.6b",
        base_url="https://ollama.example.com",
        cf_access_client_id="test-client-id",
        cf_access_client_secret="test-client-secret",
        gateway_token="",
    )

    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "message": {"content": "Hello"},
        "prompt_eval_count": 5,
        "eval_count": 2,
    }
    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=mock_client):
        res = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert res.content == "Hello"
    assert mock_client.post.call_args.kwargs["headers"] == {
        "CF-Access-Client-Id": "test-client-id",
        "CF-Access-Client-Secret": "test-client-secret",
    }

    # Streaming
    async def _aiter_lines():
        yield json.dumps({"message": {"content": "Hi"}, "done": True})

    mock_stream_resp = MagicMock()
    mock_stream_resp.raise_for_status = MagicMock()
    mock_stream_resp.aiter_lines = _aiter_lines
    mock_stream_cm = MagicMock()
    mock_stream_cm.__aenter__ = AsyncMock(return_value=mock_stream_resp)
    mock_stream_cm.__aexit__ = AsyncMock(return_value=False)
    mock_client.stream = MagicMock(return_value=mock_stream_cm)

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=mock_client):
        chunks = [c async for c in provider.chat_stream([ChatMessage(role="user", content="Hi")])]
    assert chunks == ["Hi"]
    assert mock_client.stream.call_args.kwargs["headers"] == {
        "CF-Access-Client-Id": "test-client-id",
        "CF-Access-Client-Secret": "test-client-secret",
    }


def test_ollama_embedding_client_cf_access_incomplete_raises() -> None:
    with pytest.raises(ValueError, match="CF_ACCESS_CLIENT_ID"):
        OllamaEmbeddingClient(
            cf_access_client_id="only-id",
            cf_access_client_secret="",
        )


@pytest.mark.asyncio
async def test_ollama_embedding_client_headers_single_batch_and_errors() -> None:
    # 1. No credentials -> headers=None
    local_client = OllamaEmbeddingClient(
        cf_access_client_id="",
        cf_access_client_secret="",
        gateway_token="",
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {"embeddings": [[0.1, 0.2]]}
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("backend.app.rag.embeddings.httpx.AsyncClient", return_value=mock_http):
        vec = await local_client.embed_text("hello")
    assert vec == [0.1, 0.2]
    assert mock_http.post.call_args.kwargs["headers"] is None
    assert mock_http.post.call_args.kwargs["json"] == {"model": "all-minilm", "input": ["hello"]}

    # 2. Both credentials -> CF-Access-* headers on batch embedding
    prod_client = OllamaEmbeddingClient(
        base_url="https://ollama.example.com",
        batch_size=2,
        cf_access_client_id="embed-id",
        cf_access_client_secret="embed-secret-xyz",
        gateway_token="",
    )
    mock_resp.json.return_value = {"embeddings": [[0.1], [0.2]]}
    with patch("backend.app.rag.embeddings.httpx.AsyncClient", return_value=mock_http):
        vecs = await prod_client.embed_texts(["a", "b"])
    assert vecs == [[0.1], [0.2]]
    assert mock_http.post.call_args.kwargs["headers"] == {
        "CF-Access-Client-Id": "embed-id",
        "CF-Access-Client-Secret": "embed-secret-xyz",
    }

    # 3. HTTP error does not leak credentials
    import httpx

    mock_http.post = AsyncMock(side_effect=httpx.HTTPError("403 Forbidden"))
    with patch("backend.app.rag.embeddings.httpx.AsyncClient", return_value=mock_http):
        with pytest.raises(EmbeddingUnavailableError) as exc_info:
            await prod_client.embed_text("hello")
    assert "embed-secret-xyz" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_gateway_bearer_token_coexists_with_cf_access_and_omits_when_empty() -> None:
    provider = LocalLLMProvider(
        model="qwen3:0.6b",
        base_url="https://gw.trycloudflare.com",
        cf_access_client_id="cf-id",
        cf_access_client_secret="cf-sec",
        gateway_token="gw-secret-token",
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {"message": {"content": "ok"}}
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=mock_http):
        await provider.chat([ChatMessage(role="user", content="Hi")])
    assert mock_http.post.call_args.kwargs["headers"] == {
        "CF-Access-Client-Id": "cf-id",
        "CF-Access-Client-Secret": "cf-sec",
        "Authorization": "Bearer gw-secret-token",
    }

    embed_client = OllamaEmbeddingClient(
        base_url="https://gw.trycloudflare.com",
        cf_access_client_id="",
        cf_access_client_secret="",
        gateway_token="gw-secret-token",
    )
    mock_resp.json.return_value = {"embeddings": [[0.5]]}
    with patch("backend.app.rag.embeddings.httpx.AsyncClient", return_value=mock_http):
        await embed_client.embed_text("hello")
    assert mock_http.post.call_args.kwargs["headers"] == {
        "Authorization": "Bearer gw-secret-token",
    }


def test_enable_terminal_defaults_by_deployment_mode() -> None:
    local = Settings(deployment_mode="local")
    assert local.effective_enable_terminal is True

    prod = Settings(
        deployment_mode="production_single",
        allow_insecure_dev_jwt=False,
        jwt_secret="x" * 32,
        database_url="postgresql+psycopg://u:p@h:5432/db",
        chroma_mode="server",
        chroma_host="chroma.example.com",
        chroma_allow_public=True,
    )
    assert prod.effective_enable_terminal is False
    prod_override = Settings(
        deployment_mode="production_single",
        allow_insecure_dev_jwt=False,
        jwt_secret="x" * 32,
        database_url="postgresql+psycopg://u:p@h:5432/db",
        chroma_mode="server",
        chroma_host="chroma.example.com",
        chroma_allow_public=True,
        enable_terminal=True,
    )
    assert prod_override.effective_enable_terminal is True


def test_setup_token_setting_defaults_empty() -> None:
    s = Settings(deployment_mode="local")
    assert s.setup_token == ""
    s_prod = Settings(deployment_mode="local", setup_token="setup-secret-123")
    assert s_prod.setup_token == "setup-secret-123"


@pytest.mark.asyncio
async def test_gateway_token_absent_from_logs_and_diagnostics(caplog: pytest.LogCaptureFixture) -> None:
    provider = LocalLLMProvider(
        model="qwen3:0.6b",
        base_url="https://gw.trycloudflare.com",
        cf_access_client_id="",
        cf_access_client_secret="",
        gateway_token="super-secret-gw-999",
        diagnostics_enabled=True,
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {"message": {"content": "hello"}}
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=mock_http):
        await provider.chat([ChatMessage(role="user", content="Hi")])

    assert "super-secret-gw-999" not in caplog.text
    assert "super-secret-gw-999" not in str(provider.get_diagnostics())


@pytest.mark.asyncio
async def test_gateway_returns_422_for_stream_true_and_provider_chat_sends_stream_false() -> None:
    provider = LocalLLMProvider(
        model="qwen3:0.6b",
        base_url="https://gw.trycloudflare.com",
        cf_access_client_id="",
        cf_access_client_secret="",
        gateway_token="gw-tok",
    )
    captured_payloads: list[dict] = []

    async def fake_post(url: str, json: dict, headers=None, **kwargs):
        captured_payloads.append(json)
        resp = MagicMock()
        if json.get("stream") is True:
            resp.status_code = 422
            resp.raise_for_status.side_effect = Exception("422 stream=true rejected")
        else:
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {"message": {"content": "non-stream ok"}}
        return resp

    mock_http = MagicMock()
    mock_http.post = AsyncMock(side_effect=fake_post)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=mock_http):
        res = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert res.content == "non-stream ok"
    assert captured_payloads[-1]["stream"] is False


def test_read_timeout_chroma_allow_public_and_length_cutoff() -> None:
    s = Settings(deployment_mode="local")
    assert s.llm_read_timeout_seconds >= 170.0

    with pytest.raises(ValidationError, match="CHROMA_ALLOW_PUBLIC"):
        Settings(
            deployment_mode="production_single",
            allow_insecure_dev_jwt=False,
            jwt_secret="x" * 32,
            database_url="postgresql+psycopg://u:p@h:5432/db",
            chroma_mode="server",
            chroma_host="chroma.example.com",
            chroma_allow_public=False,
        )

    s_ok = Settings(
        deployment_mode="production_single",
        allow_insecure_dev_jwt=False,
        jwt_secret="x" * 32,
        database_url="postgresql+psycopg://u:p@h:5432/db",
        chroma_mode="server",
        chroma_host="chroma.example.com",
        chroma_allow_public=True,
    )
    assert s_ok.chroma_allow_public is True
