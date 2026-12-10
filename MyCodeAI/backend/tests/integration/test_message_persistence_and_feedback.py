from fastapi.testclient import TestClient

from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User
from backend.app.main import app


def _ensure_user(user_id: str, username: str) -> dict:
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.user_id == user_id).first():
            db.add(User(user_id=user_id, username=username, password_hash=hash_password("pass1234")))
            db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {create_access_token(user_id, get_settings())}"}


def test_metadata_persistence_web_search_rag_and_legacy_null() -> None:
    client = TestClient(app)
    headers = _ensure_user("phase12-meta-u1", "phase12_meta_u1")

    c_res = client.post("/api/conversations", json={"title": "Meta Test", "mode": "chat"}, headers=headers)
    assert c_res.status_code == 201
    cid = c_res.json()["conversation_id"]

    sample_sources = [
        {"title": "Python 3.13", "url": "https://docs.python.org/3.13/", "snippet": "Release notes"}
    ]

    # 1. Web Search only
    m1 = client.post(
        f"/api/conversations/{cid}/messages",
        json={
            "role": "assistant",
            "content": "Web search answer",
            "sources": sample_sources,
            "web_search_used": True,
            "rag_used": False,
        },
        headers=headers,
    )
    assert m1.status_code == 201
    d1 = m1.json()
    assert d1["sources"] == sample_sources
    assert d1["web_search_used"] is True
    assert d1["rag_used"] is False
    assert d1["rag_mode"] is None

    # 2. Code RAG only
    m2 = client.post(
        f"/api/conversations/{cid}/messages",
        json={
            "role": "assistant",
            "content": "Code RAG answer",
            "rag_used": True,
            "rag_mode": "code",
            "web_search_used": False,
        },
        headers=headers,
    )
    assert m2.status_code == 201
    d2 = m2.json()
    assert d2["rag_used"] is True
    assert d2["rag_mode"] == "code"
    assert d2["web_search_used"] is False
    assert d2["sources"] is None

    # 3. Combined Web Search + Code RAG
    m3 = client.post(
        f"/api/conversations/{cid}/messages",
        json={
            "role": "assistant",
            "content": "Combined answer",
            "sources": sample_sources,
            "web_search_used": True,
            "rag_used": True,
            "rag_mode": "code",
        },
        headers=headers,
    )
    assert m3.status_code == 201

    # 4. Legacy message without metadata (NULLs)
    m4 = client.post(
        f"/api/conversations/{cid}/messages",
        json={"role": "assistant", "content": "Legacy answer"},
        headers=headers,
    )
    assert m4.status_code == 201

    # Verify list_messages returns all 4 with exact associated metadata
    listed = client.get(f"/api/conversations/{cid}/messages", headers=headers)
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 4
    assert items[0]["sources"] == sample_sources and items[0]["web_search_used"] is True
    assert items[1]["rag_used"] is True and items[1]["rag_mode"] == "code" and items[1]["sources"] is None
    assert items[2]["sources"] == sample_sources and items[2]["rag_used"] is True and items[2]["rag_mode"] == "code"
    assert items[3]["sources"] is None and items[3]["rag_used"] is None and items[3]["web_search_used"] is None


def test_feedback_lifecycle_and_ownership_security() -> None:
    client = TestClient(app)
    owner_headers = _ensure_user("phase12-fb-u1", "phase12_fb_u1")
    other_headers = _ensure_user("phase12-fb-u2", "phase12_fb_u2")

    c_res = client.post("/api/conversations", json={"title": "Feedback Test", "mode": "chat"}, headers=owner_headers)
    assert c_res.status_code == 201
    cid = c_res.json()["conversation_id"]

    m_res = client.post(
        f"/api/conversations/{cid}/messages",
        json={"role": "assistant", "content": "Rate me"},
        headers=owner_headers,
    )
    assert m_res.status_code == 201
    mid = m_res.json()["message_id"]

    # Set rating to "up"
    r_up = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": "up"},
        headers=owner_headers,
    )
    assert r_up.status_code == 200
    assert r_up.json()["rating"] == "up"

    # Change rating to "down"
    r_down = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": "down"},
        headers=owner_headers,
    )
    assert r_down.status_code == 200
    assert r_down.json()["rating"] == "down"

    # Verify list_messages returns "down"
    listed = client.get(f"/api/conversations/{cid}/messages", headers=owner_headers)
    assert listed.status_code == 200
    assert listed.json()[0]["rating"] == "down"

    # Clear rating with null
    r_clear = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": None},
        headers=owner_headers,
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["rating"] is None

    # Unauthenticated request rejected
    r_unauth = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": "up"},
    )
    assert r_unauth.status_code == 401

    # Another user cannot update owner's message
    r_other = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": "up"},
        headers=other_headers,
    )
    assert r_other.status_code == 404

    # Invalid rating value rejected
    r_invalid = client.patch(
        f"/api/conversations/{cid}/messages/{mid}/feedback",
        json={"rating": "invalid"},
        headers=owner_headers,
    )
    assert r_invalid.status_code == 422

    # Invalid conversation / message IDs handled safely
    assert client.patch(
        f"/api/conversations/nonexistent/messages/{mid}/feedback",
        json={"rating": "up"},
        headers=owner_headers,
    ).status_code == 404
    assert client.patch(
        f"/api/conversations/{cid}/messages/nonexistent/feedback",
        json={"rating": "up"},
        headers=owner_headers,
    ).status_code == 404


def test_edit_user_message_and_truncate_security() -> None:
    client = TestClient(app)
    owner_headers = _ensure_user("phase13-edit-u1", "phase13_edit_u1")
    other_headers = _ensure_user("phase13-edit-u2", "phase13_edit_u2")

    c_res = client.post("/api/conversations", json={"title": "Edit Test", "mode": "chat"}, headers=owner_headers)
    assert c_res.status_code == 201
    cid = c_res.json()["conversation_id"]

    u1 = client.post(f"/api/conversations/{cid}/messages", json={"role": "user", "content": "First Q"}, headers=owner_headers).json()
    a1 = client.post(f"/api/conversations/{cid}/messages", json={"role": "assistant", "content": "First A"}, headers=owner_headers).json()
    u2 = client.post(f"/api/conversations/{cid}/messages", json={"role": "user", "content": "Second Q"}, headers=owner_headers).json()
    client.post(f"/api/conversations/{cid}/messages", json={"role": "assistant", "content": "Second A"}, headers=owner_headers)

    # Unauthenticated rejected
    assert client.patch(f"/api/conversations/{cid}/messages/{u2['message_id']}", json={"content": "X"}).status_code == 401
    # Cross-user rejected
    assert client.patch(f"/api/conversations/{cid}/messages/{u2['message_id']}", json={"content": "X"}, headers=other_headers).status_code == 404
    # Editing assistant message rejected
    assert client.patch(f"/api/conversations/{cid}/messages/{a1['message_id']}", json={"content": "X"}, headers=owner_headers).status_code == 400
    # Empty/whitespace rejected
    assert client.patch(f"/api/conversations/{cid}/messages/{u2['message_id']}", json={"content": "   "}, headers=owner_headers).status_code == 422
    # Missing IDs
    assert client.patch(f"/api/conversations/missing/messages/{u2['message_id']}", json={"content": "X"}, headers=owner_headers).status_code == 404
    assert client.patch(f"/api/conversations/{cid}/messages/missing", json={"content": "X"}, headers=owner_headers).status_code == 404

    # Edit middle user message (u2): updates u2, deletes Second A, preserves u1 & a1
    r_mid = client.patch(
        f"/api/conversations/{cid}/messages/{u2['message_id']}",
        json={"content": "Second Q edited"},
        headers=owner_headers,
    )
    assert r_mid.status_code == 200
    assert r_mid.json()["content"] == "Second Q edited"

    listed = client.get(f"/api/conversations/{cid}/messages", headers=owner_headers).json()
    assert [m["message_id"] for m in listed] == [u1["message_id"], a1["message_id"], u2["message_id"]]
    assert listed[2]["content"] == "Second Q edited"

    # Edit first user message (u1): updates u1, deletes a1 & u2
    r_first = client.patch(
        f"/api/conversations/{cid}/messages/{u1['message_id']}",
        json={"content": "First Q edited"},
        headers=owner_headers,
    )
    assert r_first.status_code == 200
    listed_after_first = client.get(f"/api/conversations/{cid}/messages", headers=owner_headers).json()
    assert len(listed_after_first) == 1
    assert listed_after_first[0]["content"] == "First Q edited"

