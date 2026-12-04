from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_llm_provider
from backend.app.llm.local import MockLLMProvider
from backend.app.main import app
from backend.tests.conftest import get_test_auth_headers


def test_health_endpoint() -> None:
    client = TestClient(app, headers=get_test_auth_headers())
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["app_name"] == "MyCodeAI"


def test_chat_endpoint_with_mock_provider() -> None:
    app.dependency_overrides[get_llm_provider] = lambda: MockLLMProvider(model="test-mock")
    try:
        client = TestClient(app, headers=get_test_auth_headers())
        res = client.post(
            "/api/chat",
            json={"message": "How do I write a Python dataclass?", "history": []},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "mock"
        assert data["model"] == "test-mock"
        assert "How do I write a Python dataclass?" in data["reply"]
        assert data["request_id"]
    finally:
        app.dependency_overrides.clear()


def test_chat_endpoint_rejects_empty_message() -> None:
    client = TestClient(app, headers=get_test_auth_headers())
    res = client.post("/api/chat", json={"message": "", "history": []})
    assert res.status_code == 422


def test_codex_endpoint_with_mock_provider() -> None:
    app.dependency_overrides[get_llm_provider] = lambda: MockLLMProvider(model="test-codex")
    try:
        client = TestClient(app, headers=get_test_auth_headers())
        res = client.post(
            "/api/codex",
            json={"message": "Explain this Python function", "history": [], "mode": "codex"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["provider"] == "mock"
        assert data["model"] == "test-codex"
        assert "Explain this Python function" in data["reply"]
    finally:
        app.dependency_overrides.clear()
