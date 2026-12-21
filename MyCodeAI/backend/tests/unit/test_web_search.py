import asyncio

import pytest

from backend.app.config.settings import Settings
from backend.app.services import web_search as ws_mod
from backend.app.services.web_search import (
    WebSearchService,
    WebSearchTimeoutError,
    WebSearchUnavailableError,
)


def _mock_ddgs(monkeypatch: pytest.MonkeyPatch, *, results=None, exc: Exception | None = None):
    class _FakeDDGS:
        def text(self, query: str, max_results: int = 5, backend: str = "auto"):
            if exc is not None:
                raise exc
            return results or []

    monkeypatch.setattr(ws_mod, "DDGS", _FakeDDGS)


@pytest.mark.asyncio
async def test_web_search_success_and_multiple_results(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(
        monkeypatch,
        results=[
            {
                "title": "Latest AI Developments",
                "href": "https://example.com/ai-news",
                "body": "Major advances in reasoning models.",
            },
            {
                "title": "Python 3.15 Released",
                "href": "https://docs.python.org/3/",
                "body": "Official Python documentation.",
            },
        ],
    )
    service = WebSearchService(Settings(web_search_max_results=5))
    results = await service.search("What are the latest AI developments?")
    assert len(results) == 2
    assert results[0].title == "Latest AI Developments"
    assert results[0].url == "https://example.com/ai-news"
    assert results[0].snippet == "Major advances in reasoning models."
    assert results[0].source == "example.com"
    assert results[1].source == "docs.python.org"


@pytest.mark.asyncio
async def test_web_search_empty_results(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(monkeypatch, results=[])
    service = WebSearchService(Settings())
    assert await service.search("nonexistent_xyz_query") == []


@pytest.mark.asyncio
async def test_web_search_filters_invalid_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(
        monkeypatch,
        results=[
            {"title": "Bad", "href": "javascript:alert(1)", "body": "XSS"},
            {"title": "FTP", "href": "ftp://files.example.com/a", "body": "FTP"},
            {"title": "Valid", "href": "https://valid.example.com/page", "body": "Good page"},
        ],
    )
    service = WebSearchService(Settings())
    results = await service.search("test")
    assert len(results) == 1
    assert results[0].url == "https://valid.example.com/page"


@pytest.mark.asyncio
async def test_web_search_enforces_result_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(
        monkeypatch,
        results=[
            {"title": f"Item {i}", "href": f"https://example.com/{i}", "body": f"Body {i}"}
            for i in range(10)
        ],
    )
    service = WebSearchService(Settings(web_search_max_results=3))
    results = await service.search("test", max_results=10)
    assert len(results) == 3


@pytest.mark.asyncio
async def test_web_search_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(monkeypatch, exc=asyncio.TimeoutError("timed out"))
    service = WebSearchService(Settings())
    with pytest.raises(WebSearchTimeoutError):
        await service.search("test")


@pytest.mark.asyncio
async def test_web_search_provider_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_ddgs(monkeypatch, exc=RuntimeError("network failure"))
    service = WebSearchService(Settings())
    with pytest.raises(WebSearchUnavailableError):
        await service.search("test")


@pytest.mark.asyncio
async def test_web_search_fallback_and_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FallbackDDGS:
        def text(self, query: str, max_results: int = 5, backend: str = "auto"):
            if backend == "bing":
                raise RuntimeError("bing temporarily failed")
            if backend == "yahoo":
                return [
                    {"title": "Result 1", "href": "https://example.com/1", "body": "Body 1"},
                    {"title": "Dup 1", "href": "https://example.com/1", "body": "Duplicate"},
                ]
            return [
                {"title": "Result 2", "href": "https://example.com/2", "body": "Body 2"},
            ]

    monkeypatch.setattr(ws_mod, "DDGS", _FallbackDDGS)
    service = WebSearchService(Settings(web_search_backends="bing,yahoo,duckduckgo", web_search_max_results=5))
    results = await service.search("What is LangChain?")
    assert [r.url for r in results] == ["https://example.com/1", "https://example.com/2"]
