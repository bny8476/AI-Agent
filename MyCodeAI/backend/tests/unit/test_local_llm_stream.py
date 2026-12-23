import asyncio
import json
from typing import AsyncIterator, List

import httpx
import pytest

from backend.app.llm.local import ChatMessage, LLMProviderUnavailableError, LocalLLMProvider


class _MockStreamResponse:
    def __init__(self, lines: List[str], status_code: int = 200) -> None:
        self._lines = lines
        self.status_code = status_code
        self.closed = False

    async def __aenter__(self) -> "_MockStreamResponse":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.closed = True

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            req = httpx.Request("POST", "http://localhost:11434/api/chat")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("HTTP error", request=req, response=resp)

    async def aiter_lines(self) -> AsyncIterator[str]:
        for line in self._lines:
            await asyncio.sleep(0)
            yield line


class _MockAsyncClient:
    def __init__(self, response: _MockStreamResponse | None = None, exc: Exception | None = None) -> None:
        self._response = response
        self._exc = exc
        self.closed = False

    async def __aenter__(self) -> "_MockAsyncClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.closed = True

    def stream(self, method: str, url: str, json=None, headers=None, **kwargs):
        if self._exc is not None:
            raise self._exc
        assert self._response is not None
        return self._response


@pytest.mark.asyncio
async def test_chat_stream_chunks_and_done(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        json.dumps({"message": {"content": "Hello "}, "done": False}),
        json.dumps({"message": {"content": ""}, "done": False}),
        json.dumps({"message": {"content": "world!"}, "done": False}),
        json.dumps({"message": {"content": ""}, "done": True}),
    ]
    mock_resp = _MockStreamResponse(lines)
    mock_client = _MockAsyncClient(mock_resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: mock_client)

    provider = LocalLLMProvider(model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M", think=False)
    chunks = [c async for c in provider.chat_stream([ChatMessage(role="user", content="Hi")])]
    assert "".join(chunks) == "Hello world!"
    assert mock_resp.closed and mock_client.closed


@pytest.mark.asyncio
async def test_chat_stream_malformed_ndjson(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_resp = _MockStreamResponse(["{bad json"])
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _MockAsyncClient(mock_resp))

    provider = LocalLLMProvider()
    with pytest.raises(LLMProviderUnavailableError):
        async for _ in provider.chat_stream([ChatMessage(role="user", content="Hi")]):
            pass


@pytest.mark.asyncio
async def test_chat_stream_incomplete_termination(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_resp = _MockStreamResponse([json.dumps({"message": {"content": "partial"}, "done": False})])
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _MockAsyncClient(mock_resp))

    provider = LocalLLMProvider()
    with pytest.raises(LLMProviderUnavailableError):
        async for _ in provider.chat_stream([ChatMessage(role="user", content="Hi")]):
            pass


@pytest.mark.asyncio
async def test_chat_stream_http_and_connection_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_resp = _MockStreamResponse([], status_code=500)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _MockAsyncClient(mock_resp))

    provider = LocalLLMProvider()
    with pytest.raises(LLMProviderUnavailableError):
        async for _ in provider.chat_stream([ChatMessage(role="user", content="Hi")]):
            pass

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _MockAsyncClient(exc=httpx.ConnectError("refused")),
    )
    with pytest.raises(LLMProviderUnavailableError):
        async for _ in provider.chat_stream([ChatMessage(role="user", content="Hi")]):
            pass


@pytest.mark.asyncio
async def test_chat_stream_cancellation_closes_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        json.dumps({"message": {"content": "one"}, "done": False}),
        json.dumps({"message": {"content": "two"}, "done": True}),
    ]
    mock_resp = _MockStreamResponse(lines)
    mock_client = _MockAsyncClient(mock_resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: mock_client)

    provider = LocalLLMProvider()
    gen = provider.chat_stream([ChatMessage(role="user", content="Hi")])
    first = await gen.__anext__()
    assert first == "one"
    await gen.aclose()
    assert mock_resp.closed and mock_client.closed


@pytest.mark.asyncio
async def test_chat_stream_think_tag_filtering(monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [
        # 1. Stray </think> in one chunk
        (["</think>\n\nHi!"], "Hi!"),
        # 2. Split </think> across chunks
        (["</th", "ink>\n\nHello!"], "Hello!"),
        # 3. Complete <think>...</think> block split across chunks
        (["<thi", "nk>secret", " plan</th", "ink>\nFinal answer."], "Final answer."),
        # 4. Multiple think blocks + partial tag-like text
        (["A < B ", "<think>skip</think>", " and C"], "A < B and C"),
        # 5. Incomplete think block at stream end does not leak
        (["Visible ", "<think>unclosed"], "Visible "),
    ]
    provider = LocalLLMProvider()
    for raw_deltas, expected in cases:
        lines = [json.dumps({"message": {"content": d}, "done": False}) for d in raw_deltas]
        lines.append(json.dumps({"message": {"content": ""}, "done": True}))
        mock_resp = _MockStreamResponse(lines)
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: _MockAsyncClient(mock_resp))
        out = "".join([c async for c in provider.chat_stream([ChatMessage(role="user", content="Hi")])])
        assert out == expected


@pytest.mark.asyncio
async def test_chat_stream_yields_first_chunk_before_stream_finishes(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    allow_second = asyncio.Event()

    class _IncrementalStreamResponse:
        def __init__(self) -> None:
            self.closed = False

        async def __aenter__(self) -> "_IncrementalStreamResponse":
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            self.closed = True

        def raise_for_status(self) -> None:
            return None

        async def aiter_lines(self):
            yield json.dumps({"message": {"content": "first "}, "done": False})
            await allow_second.wait()
            yield json.dumps({"message": {"content": "second"}, "done": True})

    mock_resp = _IncrementalStreamResponse()
    mock_client = _MockAsyncClient(mock_resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: mock_client)

    provider = LocalLLMProvider()
    gen = provider.chat_stream([ChatMessage(role="user", content="Hi")])

    first = await asyncio.wait_for(gen.__anext__(), timeout=1.0)
    assert first == "first "

    allow_second.set()
    rest = [c async for c in gen]
    assert "".join(rest) == "second"
    assert mock_resp.closed and mock_client.closed
