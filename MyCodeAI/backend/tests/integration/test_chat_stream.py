import json
from typing import AsyncIterator

from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_llm_provider
from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User
from backend.app.llm.base import LLMProviderUnavailableError
from backend.app.main import app


def _auth_headers() -> dict:
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.user_id == "stream-u1").first():
            db.add(User(user_id="stream-u1", username="stream_u1", password_hash=hash_password("pass1234")))
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token('stream-u1', get_settings())}"}


class _FakeStreamingLLM:
    provider_name = "local"

    async def chat_stream(self, messages) -> AsyncIterator[str]:
        yield "Hello "
        yield "world!"


class _FailingStreamingLLM:
    provider_name = "local"

    async def chat_stream(self, messages) -> AsyncIterator[str]:
        yield "Partial "
        raise LLMProviderUnavailableError("Ollama unavailable")


def test_chat_stream_sse_events() -> None:
    app.dependency_overrides[get_llm_provider] = lambda: _FakeStreamingLLM()
    try:
        client = TestClient(app)
        res = client.post(
            "/api/chat/stream",
            json={"message": "Hi", "history": []},
            headers=_auth_headers(),
        )
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        events = [
            json.loads(line[6:])
            for line in res.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[0]["type"] == "meta"
        assert events[1] == {"type": "delta", "content": "Hello "}
        assert events[2] == {"type": "delta", "content": "world!"}
        assert events[3]["type"] == "done"
    finally:
        app.dependency_overrides.clear()


def test_chat_stream_error_event() -> None:
    app.dependency_overrides[get_llm_provider] = lambda: _FailingStreamingLLM()
    try:
        client = TestClient(app)
        res = client.post(
            "/api/chat/stream",
            json={"message": "Hi", "history": []},
            headers=_auth_headers(),
        )
        assert res.status_code == 200
        events = [
            json.loads(line[6:])
            for line in res.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[0]["type"] == "meta"
        assert events[1] == {"type": "delta", "content": "Partial "}
        assert events[2] == {"type": "error", "detail": "Ollama unavailable"}
        assert not any(e["type"] == "done" for e in events)
    finally:
        app.dependency_overrides.clear()
