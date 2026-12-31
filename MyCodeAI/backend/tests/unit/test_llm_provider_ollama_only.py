"""Regression tests enforcing Ollama-only LLM provider architecture."""

from __future__ import annotations

import pytest

from backend.app.config.settings import Settings
from backend.app.llm.base import LLMConfigurationError
from backend.app.llm.local import LocalLLMProvider, MockLLMProvider
from backend.app.llm.provider import create_llm_provider


def test_create_llm_provider_selects_ollama_and_mock() -> None:
    ollama_settings = Settings(llm_provider="ollama", llm_model="qwen3:0.6b")
    provider = create_llm_provider(ollama_settings)
    assert isinstance(provider, LocalLLMProvider)

    mock_settings = Settings(llm_provider="mock", llm_model="mock")
    mock_provider = create_llm_provider(mock_settings)
    assert isinstance(mock_provider, MockLLMProvider)


@pytest.mark.parametrize("cloud_provider", ["openai", "anthropic", "gemini"])
def test_create_llm_provider_rejects_removed_cloud_providers(cloud_provider: str) -> None:
    settings = Settings(llm_provider=cloud_provider, llm_model="any")
    with pytest.raises(LLMConfigurationError, match="not supported"):
        create_llm_provider(settings)


def test_ollama_keep_alive_setting_and_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    default_settings = Settings()
    assert default_settings.llm_ollama_keep_alive == "10m"

    monkeypatch.setenv("LLM_OLLAMA_KEEP_ALIVE", "5m")
    env_settings = Settings(llm_provider="ollama", llm_model="qwen3:0.6b")
    assert env_settings.llm_ollama_keep_alive == "5m"

    provider = create_llm_provider(env_settings)
    assert isinstance(provider, LocalLLMProvider)

    from backend.app.llm.base import ChatMessage

    payload = provider._build_chat_payload(
        [ChatMessage(role="user", content="hello")], stream=True
    )
    assert payload["keep_alive"] == "5m"
    assert payload["think"] is False
    assert payload["messages"][0]["content"].endswith("/no_think")

    for bad_val in ["", "   ", "-1", "0", "10", "forever"]:
        with pytest.raises(ValueError, match="LLM_OLLAMA_KEEP_ALIVE"):
            Settings(llm_ollama_keep_alive=bad_val)


@pytest.mark.asyncio
async def test_injected_http_client_reused_and_not_closed() -> None:
    import httpx

    from backend.app.llm.base import ChatMessage
    from backend.app.rag.embeddings import OllamaEmbeddingClient

    class _MockTransport(httpx.AsyncBaseTransport):
        def __init__(self, payload: dict) -> None:
            self.payload = payload
            self.calls = 0

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return httpx.Response(200, json=self.payload)

    chat_transport = _MockTransport(
        {"model": "qwen3:0.6b", "message": {"content": "hi"}, "done": True}
    )
    chat_client = httpx.AsyncClient(transport=chat_transport)
    provider = LocalLLMProvider(model="qwen3:0.6b", http_client=chat_client)
    res = await provider.chat([ChatMessage(role="user", content="hello")])
    assert res.content == "hi"
    assert chat_transport.calls == 1
    assert not chat_client.is_closed
    await chat_client.aclose()

    embed_transport = _MockTransport({"embeddings": [[0.1, 0.2, 0.3]]})
    embed_client = httpx.AsyncClient(transport=embed_transport)
    embedder = OllamaEmbeddingClient(http_client=embed_client)
    vecs = await embedder.embed_texts(["hello"])
    assert vecs == [[0.1, 0.2, 0.3]]
    assert embed_transport.calls == 1
    assert not embed_client.is_closed
    await embed_client.aclose()


@pytest.mark.asyncio
async def test_lifespan_initializes_and_closes_ollama_clients() -> None:
    from backend.app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        assert app.state.ollama_chat_client is not None
        assert app.state.ollama_embed_client is not None
        chat_client = app.state.ollama_chat_client
        embed_client = app.state.ollama_embed_client
        assert not chat_client.is_closed
        assert not embed_client.is_closed

    assert chat_client.is_closed
    assert embed_client.is_closed
    assert app.state.ollama_chat_client is None
    assert app.state.ollama_embed_client is None


def test_dependencies_wire_lifespan_clients_and_preserve_fallback() -> None:
    import types

    import httpx

    from backend.app.api.dependencies import get_embedding_client, get_llm_provider
    from backend.app.rag.embeddings import OllamaEmbeddingClient

    chat_client = httpx.AsyncClient()
    embed_client = httpx.AsyncClient()
    fake_request = types.SimpleNamespace(
        app=types.SimpleNamespace(
            state=types.SimpleNamespace(
                ollama_chat_client=chat_client,
                ollama_embed_client=embed_client,
            )
        )
    )

    llm = get_llm_provider(
        fake_request,  # type: ignore[arg-type]
        Settings(llm_provider="ollama", llm_model="qwen3:0.6b"),
    )
    assert isinstance(llm, LocalLLMProvider)
    assert llm._http_client is chat_client

    embedder = get_embedding_client(fake_request)  # type: ignore[arg-type]
    assert isinstance(embedder, OllamaEmbeddingClient)
    assert embedder._http_client is embed_client

    fallback_embedder = get_embedding_client()
    assert isinstance(fallback_embedder, OllamaEmbeddingClient)
    assert fallback_embedder._http_client is None


@pytest.mark.asyncio
async def test_embedding_concurrency_limiter_bounds_active_waiting_and_releases() -> None:
    import asyncio

    import httpx

    from backend.app.rag.embeddings import (
        EmbeddingConcurrencyLimiter,
        EmbeddingError,
        OllamaEmbeddingClient,
    )

    entered = asyncio.Event()
    release = asyncio.Event()

    class _BlockingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})

    limiter = EmbeddingConcurrencyLimiter(max_active=1, max_waiting=1, wait_timeout_seconds=1.0)
    client = httpx.AsyncClient(transport=_BlockingTransport())
    embedder = OllamaEmbeddingClient(http_client=client, limiter=limiter)

    t1 = asyncio.create_task(embedder.embed_texts(["a"]))
    await entered.wait()
    assert limiter.active_count == 1

    t2 = asyncio.create_task(embedder.embed_texts(["b"]))
    await asyncio.sleep(0.02)
    assert limiter.waiting_count == 1

    with pytest.raises(EmbeddingError, match="busy"):
        await embedder.embed_texts(["c"])

    release.set()
    r1, r2 = await asyncio.gather(t1, t2)
    assert r1 == [[0.1, 0.2]]
    assert r2 == [[0.1, 0.2]]
    assert limiter.active_count == 0
    assert limiter.waiting_count == 0
    await client.aclose()


@pytest.mark.asyncio
async def test_embedding_limiter_cancellation_timeout_and_http_failures() -> None:
    import asyncio

    import httpx

    from backend.app.rag.embeddings import (
        EmbeddingConcurrencyLimiter,
        EmbeddingError,
        OllamaEmbeddingClient,
    )

    entered = asyncio.Event()
    release = asyncio.Event()
    mode = "block"

    class _ControlledTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if mode == "block":
                entered.set()
                await release.wait()
                return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})
            if mode == "http_500":
                return httpx.Response(500, json={"error": "server error"})
            if mode == "connect_error":
                raise httpx.ConnectError("connection refused", request=request)
            if mode == "read_timeout":
                raise httpx.ReadTimeout("read timed out", request=request)
            return httpx.Response(200, json={"embeddings": [[0.3, 0.4]]})

    limiter = EmbeddingConcurrencyLimiter(max_active=1, max_waiting=2, wait_timeout_seconds=0.05)
    client = httpx.AsyncClient(transport=_ControlledTransport())
    embedder = OllamaEmbeddingClient(http_client=client, limiter=limiter)

    # 1. Cancellation while waiting
    t_active = asyncio.create_task(embedder.embed_texts(["a"]))
    await entered.wait()
    t_waiter = asyncio.create_task(embedder.embed_texts(["b"]))
    await asyncio.sleep(0.01)
    assert limiter.waiting_count == 1
    t_waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_waiter
    assert limiter.waiting_count == 0
    assert limiter.active_count == 1

    # 2. Admission timeout while active is held
    with pytest.raises(EmbeddingError, match="timed out waiting for capacity"):
        await embedder.embed_texts(["c"])
    assert limiter.waiting_count == 0
    assert limiter.active_count == 1

    # 3. Cancellation while active
    t_active.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t_active
    assert limiter.active_count == 0
    assert not client.is_closed

    # 4. HTTP 500, ConnectError, and ReadTimeout release capacity
    for err_mode in ("http_500", "connect_error", "read_timeout"):
        mode = err_mode
        with pytest.raises(EmbeddingError):
            await embedder.embed_texts(["d"])
        assert limiter.active_count == 0
        assert limiter.waiting_count == 0
        assert not client.is_closed

    # 5. Subsequent request succeeds
    mode = "ok"
    res = await embedder.embed_texts(["e"])
    assert res == [[0.3, 0.4]]
    assert limiter.active_count == 0
    assert not client.is_closed
    await client.aclose()


@pytest.mark.asyncio
async def test_two_app_instances_have_independent_limiters_and_clients() -> None:
    import asyncio

    import httpx

    from backend.app.main import create_app

    app_a = create_app()
    app_b = create_app()
    assert app_a is not app_b

    async with app_a.router.lifespan_context(app_a), app_b.router.lifespan_context(app_b):
        assert app_a.state.ollama_embed_limiter is not app_b.state.ollama_embed_limiter
        assert app_a.state.ollama_embed_client is not app_b.state.ollama_embed_client
        assert isinstance(app_a.state.ollama_chat_client, httpx.AsyncClient)
        assert isinstance(app_b.state.ollama_chat_client, httpx.AsyncClient)
        assert app_a.state.ollama_chat_client is not app_b.state.ollama_chat_client

        async with app_a.state.ollama_embed_limiter.acquire():
            assert app_a.state.ollama_embed_limiter.active_count == 1
            assert app_b.state.ollama_embed_limiter.active_count == 0
            async with app_b.state.ollama_embed_limiter.acquire():
                assert app_b.state.ollama_embed_limiter.active_count == 1

        assert app_a.state.ollama_embed_limiter.active_count == 0
        assert app_b.state.ollama_embed_limiter.active_count == 0
        await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_attr", ["ollama_chat_client", "ollama_embed_client", "redis"])
async def test_lifespan_attempts_all_resource_closures_on_failure(failing_attr: str) -> None:
    from backend.app.main import create_app

    app = create_app()
    closed_calls: list[str] = []

    class _FakeResource:
        def __init__(self, name: str, should_fail: bool) -> None:
            self.name = name
            self.should_fail = should_fail

        async def aclose(self) -> None:
            closed_calls.append(self.name)
            if self.should_fail:
                raise RuntimeError(f"{self.name} close failed")

    with pytest.raises(RuntimeError, match=f"{failing_attr} close failed"):
        async with app.router.lifespan_context(app):
            await app.state.ollama_chat_client.aclose()
            await app.state.ollama_embed_client.aclose()
            app.state.ollama_chat_client = _FakeResource(
                "ollama_chat_client", failing_attr == "ollama_chat_client"
            )
            app.state.ollama_embed_client = _FakeResource(
                "ollama_embed_client", failing_attr == "ollama_embed_client"
            )
            app.state.redis = _FakeResource("redis", failing_attr == "redis")

    assert closed_calls == ["ollama_chat_client", "ollama_embed_client", "redis"]
    assert app.state.ollama_chat_client is None
    assert app.state.ollama_embed_client is None
    assert app.state.redis is None


@pytest.mark.asyncio
async def test_lifespan_multiple_cleanup_failures_and_app_exception_preservation() -> None:
    from backend.app.main import create_app

    class _FakeResource:
        def __init__(self, name: str, exc: BaseException | None) -> None:
            self.name = name
            self.exc = exc

        async def aclose(self) -> None:
            if self.exc is not None:
                raise self.exc

    # Multiple cleanup failures -> ExceptionGroup
    app1 = create_app()
    with pytest.raises(ExceptionGroup) as eg_info:
        async with app1.router.lifespan_context(app1):
            await app1.state.ollama_chat_client.aclose()
            await app1.state.ollama_embed_client.aclose()
            app1.state.ollama_chat_client = _FakeResource("chat", RuntimeError("chat err"))
            app1.state.ollama_embed_client = _FakeResource("embed", ValueError("embed err"))
            app1.state.redis = _FakeResource("redis", None)
    assert len(eg_info.value.exceptions) == 2

    # Original app exception preserved with cleanup notes
    app2 = create_app()
    with pytest.raises(KeyError, match="app-boom") as app_exc_info:
        async with app2.router.lifespan_context(app2):
            await app2.state.ollama_chat_client.aclose()
            await app2.state.ollama_embed_client.aclose()
            app2.state.ollama_chat_client = _FakeResource("chat", RuntimeError("chat err"))
            app2.state.ollama_embed_client = _FakeResource("embed", ValueError("embed err"))
            raise KeyError("app-boom")
    notes = getattr(app_exc_info.value, "__notes__", [])
    assert any("RuntimeError" in n for n in notes)
    assert any("ValueError" in n for n in notes)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_attr", ["ollama_chat_client", "ollama_embed_client", "redis"])
async def test_lifespan_cancellation_resilient_cleanup(cancel_attr: str) -> None:
    import asyncio

    from backend.app.main import create_app

    app = create_app()
    closed_calls: list[str] = []

    class _FakeResource:
        def __init__(self, name: str, exc: BaseException | None) -> None:
            self.name = name
            self.exc = exc

        async def aclose(self) -> None:
            closed_calls.append(self.name)
            if self.exc is not None:
                raise self.exc

    with pytest.raises(asyncio.CancelledError):
        async with app.router.lifespan_context(app):
            await app.state.ollama_chat_client.aclose()
            await app.state.ollama_embed_client.aclose()
            app.state.ollama_chat_client = _FakeResource(
                "ollama_chat_client",
                asyncio.CancelledError() if cancel_attr == "ollama_chat_client" else RuntimeError("err"),
            )
            app.state.ollama_embed_client = _FakeResource(
                "ollama_embed_client",
                asyncio.CancelledError() if cancel_attr == "ollama_embed_client" else None,
            )
            app.state.redis = _FakeResource(
                "redis",
                asyncio.CancelledError() if cancel_attr == "redis" else None,
            )

    assert closed_calls == ["ollama_chat_client", "ollama_embed_client", "redis"]
    assert app.state.ollama_chat_client is None
    assert app.state.ollama_embed_client is None
    assert app.state.redis is None


@pytest.mark.asyncio
@pytest.mark.parametrize("target_attr", ["ollama_chat_client", "ollama_embed_client", "redis"])
async def test_lifespan_repeated_external_cancellation_completes_all_closures(
    target_attr: str,
) -> None:
    import asyncio

    from backend.app.main import create_app

    app = create_app()
    closed_calls: list[str] = []
    close_started = asyncio.Event()
    release_close = asyncio.Event()

    class _FakeResource:
        def __init__(self, name: str, block: bool) -> None:
            self.name = name
            self.block = block

        async def aclose(self) -> None:
            closed_calls.append(self.name)
            if self.block:
                close_started.set()
                await release_close.wait()

    entered = asyncio.Event()
    proceed_exit = asyncio.Event()

    async def _run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            await app.state.ollama_chat_client.aclose()
            await app.state.ollama_embed_client.aclose()
            app.state.ollama_chat_client = _FakeResource(
                "ollama_chat_client", target_attr == "ollama_chat_client"
            )
            app.state.ollama_embed_client = _FakeResource(
                "ollama_embed_client", target_attr == "ollama_embed_client"
            )
            app.state.redis = _FakeResource("redis", target_attr == "redis")
            entered.set()
            await proceed_exit.wait()

    lifespan_task = asyncio.create_task(_run_lifespan())
    await asyncio.wait_for(entered.wait(), timeout=2.0)
    proceed_exit.set()
    await asyncio.wait_for(close_started.wait(), timeout=2.0)

    lifespan_task.cancel()
    await asyncio.sleep(0)
    lifespan_task.cancel()
    await asyncio.sleep(0)
    release_close.set()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(lifespan_task, timeout=2.0)

    assert closed_calls == ["ollama_chat_client", "ollama_embed_client", "redis"]
    assert app.state.ollama_chat_client is None
    assert app.state.ollama_embed_client is None
    assert app.state.redis is None
