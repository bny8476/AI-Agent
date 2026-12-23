import httpx
import pytest

from backend.app.rag.embeddings import (
    EmbeddingError,
    EmbeddingTimeoutError,
    EmbeddingUnavailableError,
    OllamaEmbeddingClient,
)


def _mock_httpx(monkeypatch: pytest.MonkeyPatch, handler):
    class _FakeResponse:
        def __init__(self, data):
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self):
            return self._data

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url: str, json: dict, headers=None, **kwargs):
            res = handler(url, json)
            if isinstance(res, Exception):
                raise res
            return _FakeResponse(res)

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)


@pytest.mark.asyncio
async def test_embed_single_text(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_httpx(monkeypatch, lambda url, payload: {"embeddings": [[1, 2.5, 3]]})
    client = OllamaEmbeddingClient()
    vec = await client.embed_text("hello")
    assert vec == [1.0, 2.5, 3.0]
    assert all(isinstance(v, float) for v in vec)


@pytest.mark.asyncio
async def test_embed_multiple_texts_and_batches_preserve_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def _handler(url, payload):
        calls.append(payload["input"])
        return {"embeddings": [[float(i), 0.0] for i, _ in enumerate(payload["input"], start=len(calls) * 10)]}

    _mock_httpx(monkeypatch, _handler)
    client = OllamaEmbeddingClient(batch_size=2)
    vecs = await client.embed_texts(["a", "b", "c", "d", "e"])
    assert len(calls) == 3
    assert calls == [["a", "b"], ["c", "d"], ["e"]]
    assert vecs == [[10.0, 0.0], [11.0, 0.0], [20.0, 0.0], [21.0, 0.0], [30.0, 0.0]]


@pytest.mark.asyncio
async def test_embed_empty_list_returns_empty_list() -> None:
    client = OllamaEmbeddingClient()
    assert await client.embed_texts([]) == []


@pytest.mark.asyncio
async def test_embed_whitespace_rejected() -> None:
    client = OllamaEmbeddingClient()
    with pytest.raises(EmbeddingError):
        await client.embed_texts(["valid", "   "])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_payload",
    [
        {"not_embeddings": []},
        {"embeddings": [[0.1, 0.2]]},  # count mismatch for 2 inputs
        {"embeddings": [[], [0.1]]},  # empty vector
        {"embeddings": [[0.1, 0.2], [0.1, 0.2, 0.3]]},  # inconsistent dimensions
        {"embeddings": [[0.1, float("nan")], [0.1, 0.2]]},  # non-finite value
    ],
)
async def test_embed_invalid_responses_rejected(
    monkeypatch: pytest.MonkeyPatch, bad_payload: dict
) -> None:
    _mock_httpx(monkeypatch, lambda url, payload: bad_payload)
    client = OllamaEmbeddingClient()
    with pytest.raises(EmbeddingError):
        await client.embed_texts(["one", "two"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (httpx.ReadTimeout("timeout"), EmbeddingTimeoutError),
        (httpx.ConnectError("refused"), EmbeddingUnavailableError),
        (
            httpx.HTTPStatusError(
                "500",
                request=httpx.Request("POST", "http://localhost:11434/api/embed"),
                response=httpx.Response(500),
            ),
            EmbeddingUnavailableError,
        ),
    ],
)
async def test_embed_http_and_timeout_errors(
    monkeypatch: pytest.MonkeyPatch, exc: Exception, expected: type[Exception]
) -> None:
    _mock_httpx(monkeypatch, lambda url, payload: exc)
    client = OllamaEmbeddingClient()
    with pytest.raises(expected):
        await client.embed_text("hello")
