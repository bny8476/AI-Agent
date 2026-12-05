import asyncio

from fastapi.testclient import TestClient

from backend.app.agent.chat_agent import ChatAgent, MAX_CHAT_HISTORY_MESSAGES
from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User
from backend.app.llm.provider import MockLLMProvider
from backend.app.main import app
from backend.app.models.chat import ChatMessageSchema


def _ensure_user(user_id: str, username: str) -> dict:
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.user_id == user_id).first():
            db.add(User(user_id=user_id, username=username, password_hash=hash_password("pass1234")))
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(user_id, get_settings())}"}


def test_chat_conversation_persistence_and_ownership() -> None:
    client = TestClient(app)
    auth_headers = _ensure_user("chat-persist-u1", "chat_u1")
    second_user_headers = _ensure_user("chat-persist-u2", "chat_u2")

    # Create a chat-mode conversation
    c_res = client.post(
        "/api/conversations",
        json={"title": "New Chat", "mode": "chat"},
        headers=auth_headers,
    )
    assert c_res.status_code == 201
    conv = c_res.json()
    cid = conv["conversation_id"]
    assert conv["mode"] == "chat"

    # Save user message and assistant reply
    u_msg = client.post(
        f"/api/conversations/{cid}/messages",
        json={"role": "user", "content": "Hello AI"},
        headers=auth_headers,
    )
    assert u_msg.status_code == 201

    a_msg = client.post(
        f"/api/conversations/{cid}/messages",
        json={"role": "assistant", "content": "Hello human!", "model": "mock-model"},
        headers=auth_headers,
    )
    assert a_msg.status_code == 201

    # Update title from first user message and pin conversation
    t_res = client.patch(
        f"/api/conversations/{cid}",
        json={"title": "Hello AI", "pinned": True},
        headers=auth_headers,
    )
    assert t_res.status_code == 200
    assert t_res.json()["title"] == "Hello AI"
    assert t_res.json()["pinned"] is True

    # List messages in order
    m_res = client.get(f"/api/conversations/{cid}/messages", headers=auth_headers)
    assert m_res.status_code == 200
    msgs = m_res.json()
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert [m["content"] for m in msgs] == ["Hello AI", "Hello human!"]

    # Cross-user access denied
    assert client.get(f"/api/conversations/{cid}/messages", headers=second_user_headers).status_code == 404
    assert client.delete(f"/api/conversations/{cid}", headers=second_user_headers).status_code == 404

    # Delete by owner
    assert client.delete(f"/api/conversations/{cid}", headers=auth_headers).status_code == 204


def test_chat_agent_bounds_history_and_deduplicates_last_user_message() -> None:
    agent = ChatAgent(settings=Settings(), llm=MockLLMProvider())
    history = [
        ChatMessageSchema(role="user" if i % 2 == 0 else "assistant", content=f"msg-{i}")
        for i in range(MAX_CHAT_HISTORY_MESSAGES + 6)
    ]
    history.append(ChatMessageSchema(role="user", content="final question"))

    built = agent.build_messages("final question", history)
    # 1 system + (MAX_CHAT_HISTORY_MESSAGES - 1) prior + 1 final user = MAX_CHAT_HISTORY_MESSAGES + 1
    assert built[0].role == "system"
    assert built[-1].role == "user"
    assert built[-1].content == "final question"
    assert sum(1 for m in built if m.content == "final question") == 1
    assert len(built) <= MAX_CHAT_HISTORY_MESSAGES + 2

    res = asyncio.run(agent.run("final question", history))
    assert res.provider == "mock"
