from fastapi.testclient import TestClient
import pytest

from backend.app.api.dependencies import get_llm_provider
from backend.app.llm.provider import MockLLMProvider
from backend.app.main import app
from backend.app.services.web_search import (
    WebSearchResult,
    WebSearchService,
    WebSearchTimeoutError,
    WebSearchUnavailableError,
)
from backend.tests.conftest import get_test_auth_headers


@pytest.fixture(autouse=True)
def _override_llm():
    app.dependency_overrides[get_llm_provider] = lambda: MockLLMProvider(model="mock-test")
    yield
    app.dependency_overrides.pop(get_llm_provider, None)


def test_chat_with_web_search_false_does_not_call_search(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    async def _fail_if_called(self, query: str, max_results=None):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(WebSearchService, "search", _fail_if_called)
    client = TestClient(app)
    res = client.post(
        "/api/chat",
        json={"message": "Hello", "history": [], "mode": "chat", "web_search": False},
        headers=get_test_auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert called is False
    assert data["web_search_used"] is False
    assert data["sources"] == []
    assert data["web_search_error"] is None


def test_chat_with_web_search_true_returns_sources_and_uses_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_search(self, query: str, max_results=None):
        return [
            WebSearchResult(
                title="FastAPI",
                url="https://fastapi.tiangolo.com/",
                snippet="FastAPI is a modern web framework.",
                source="fastapi.tiangolo.com",
            )
        ]

    monkeypatch.setattr(WebSearchService, "search", _fake_search)
    client = TestClient(app)
    res = client.post(
        "/api/chat",
        json={
            "message": "What is FastAPI?",
            "history": [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}],
            "mode": "chat",
            "web_search": True,
        },
        headers=get_test_auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert data["web_search_used"] is True
    assert len(data["sources"]) == 1
    assert data["sources"][0]["title"] == "FastAPI"
    assert data["sources"][0]["url"] == "https://fastapi.tiangolo.com/"
    assert data["web_search_error"] is None


def test_chat_with_web_search_empty_results(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _empty_search(self, query: str, max_results=None):
        return []

    monkeypatch.setattr(WebSearchService, "search", _empty_search)
    client = TestClient(app)
    res = client.post(
        "/api/chat",
        json={"message": "Obscure query", "history": [], "mode": "chat", "web_search": True},
        headers=get_test_auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert data["web_search_used"] is False
    assert data["sources"] == []
    assert data["web_search_error"] == "No web search results found for this query."


@pytest.mark.parametrize(
    "exc",
    [
        WebSearchTimeoutError("Web search request timed out."),
        WebSearchUnavailableError("Web search provider is unavailable."),
    ],
)
def test_chat_with_web_search_failure_degrades_gracefully(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    async def _failing_search(self, query: str, max_results=None):
        raise exc

    monkeypatch.setattr(WebSearchService, "search", _failing_search)
    client = TestClient(app)
    res = client.post(
        "/api/chat",
        json={"message": "Latest news", "history": [], "mode": "chat", "web_search": True},
        headers=get_test_auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert data["web_search_used"] is False
    assert data["sources"] == []
    assert data["web_search_error"] == str(exc)


def test_chat_with_oversized_web_search_context_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_context: dict = {}

    async def _big_search(self, query: str, max_results=None):
        return [
            WebSearchResult(
                title=f"Source {i}",
                url=f"https://example.com/{i}",
                snippet="X" * 1000,
                source="example.com",
            )
            for i in range(5)
        ]

    from backend.app.agent.chat_agent import ChatAgent

    orig_build = ChatAgent.build_messages

    def _spy_build(self, message, history, retrieved_context=None):
        captured_context["ctx"] = retrieved_context
        return orig_build(self, message, history, retrieved_context=retrieved_context)

    monkeypatch.setattr(WebSearchService, "search", _big_search)
    monkeypatch.setattr(ChatAgent, "build_messages", _spy_build)
    client = TestClient(app)
    res = client.post(
        "/api/chat",
        json={"message": "What is LangChain?", "history": [], "mode": "chat", "web_search": True},
        headers=get_test_auth_headers(),
    )
    assert res.status_code == 200
    data = res.json()
    assert len(data["sources"]) == 5
    assert captured_context["ctx"] is not None
    assert len(captured_context["ctx"]) <= 900
