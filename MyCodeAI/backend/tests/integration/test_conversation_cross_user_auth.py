"""Integration tests for cross-user conversation PATCH, branch selection, and regeneration."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import Message, MessageBranch, User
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


def test_cross_user_conversation_patch_rejected_and_preserves_state() -> None:
    client = TestClient(app)
    headers_a = _ensure_user("conv-auth-a1", "conv_a1")
    headers_b = _ensure_user("conv-auth-b1", "conv_b1")

    create_res = client.post(
        "/api/conversations",
        json={"title": "User B Original", "mode": "codex"},
        headers=headers_b,
    )
    assert create_res.status_code == 201
    cid = create_res.json()["conversation_id"]

    # User A cannot PATCH User B's conversation
    patch_a = client.patch(
        f"/api/conversations/{cid}",
        json={"title": "Hacked Title"},
        headers=headers_a,
    )
    assert patch_a.status_code == 404

    # User B's conversation remains unchanged
    get_b = client.get(f"/api/conversations/{cid}", headers=headers_b)
    assert get_b.status_code == 200
    assert get_b.json()["title"] == "User B Original"

    # Owner can PATCH their own conversation
    patch_b = client.patch(
        f"/api/conversations/{cid}",
        json={"title": "User B Updated"},
        headers=headers_b,
    )
    assert patch_b.status_code == 200
    assert patch_b.json()["title"] == "User B Updated"


def test_cross_user_branch_selection_and_message_id_substitution_rejected() -> None:
    client = TestClient(app)
    headers_a = _ensure_user("conv-auth-a2", "conv_a2")
    headers_b = _ensure_user("conv-auth-b2", "conv_b2")

    cid_a = client.post(
        "/api/conversations", json={"title": "A Codex", "mode": "codex"}, headers=headers_a
    ).json()["conversation_id"]
    cid_b = client.post(
        "/api/conversations", json={"title": "B Codex", "mode": "codex"}, headers=headers_b
    ).json()["conversation_id"]

    msg_b = client.post(
        f"/api/conversations/{cid_b}/messages",
        json={"role": "assistant", "content": "branch 0"},
        headers=headers_b,
    ).json()
    mid_b = msg_b["message_id"]

    db = SessionLocal()
    try:
        db.add(
            MessageBranch(
                branch_id=str(uuid.uuid4()),
                message_id=mid_b,
                branch_index=0,
                content="branch 0",
            )
        )
        db.add(
            MessageBranch(
                branch_id=str(uuid.uuid4()),
                message_id=mid_b,
                branch_index=1,
                content="branch 1",
            )
        )
        db.commit()
    finally:
        db.close()

    # User A cannot select User B's branch
    r1 = client.post(f"/api/conversations/{cid_b}/messages/{mid_b}/branches/1/select", headers=headers_a)
    assert r1.status_code == 404

    # User A cannot substitute User B's message_id under User A's conversation_id
    r2 = client.post(f"/api/conversations/{cid_a}/messages/{mid_b}/branches/1/select", headers=headers_a)
    assert r2.status_code == 404

    # User B's message remains on branch 0
    msgs_b = client.get(f"/api/conversations/{cid_b}/messages", headers=headers_b).json()
    assert msgs_b[0]["content"] == "branch 0"

    # Owner can select branch 1
    ok = client.post(f"/api/conversations/{cid_b}/messages/{mid_b}/branches/1/select", headers=headers_b)
    assert ok.status_code == 200
    assert ok.json()["content"] == "branch 1"


def test_cross_user_regenerate_and_message_id_substitution_rejected() -> None:
    client = TestClient(app)
    headers_a = _ensure_user("conv-auth-a3", "conv_a3")
    headers_b = _ensure_user("conv-auth-b3", "conv_b3")

    cid_a = client.post(
        "/api/conversations", json={"title": "A Regen", "mode": "codex"}, headers=headers_a
    ).json()["conversation_id"]
    cid_b = client.post(
        "/api/conversations", json={"title": "B Regen", "mode": "codex"}, headers=headers_b
    ).json()["conversation_id"]

    mid_b = client.post(
        f"/api/conversations/{cid_b}/messages",
        json={"role": "assistant", "content": "original assistant"},
        headers=headers_b,
    ).json()["message_id"]

    # User A cannot regenerate User B's message
    r1 = client.post(
        f"/api/conversations/{cid_b}/messages/{mid_b}/regenerate",
        json={"content": "hijacked"},
        headers=headers_a,
    )
    assert r1.status_code == 404

    # User A cannot substitute User B's message_id under User A's conversation_id
    r2 = client.post(
        f"/api/conversations/{cid_a}/messages/{mid_b}/regenerate",
        json={"content": "hijacked"},
        headers=headers_a,
    )
    assert r2.status_code == 404

    # Verify User B's message is unchanged and no extra message was created
    db = SessionLocal()
    try:
        rows = db.query(Message).filter(Message.conversation_id == cid_b).all()
        assert len(rows) == 1
        assert rows[0].content == "original assistant"
    finally:
        db.close()

    # Owner can regenerate their own assistant message
    ok = client.post(
        f"/api/conversations/{cid_b}/messages/{mid_b}/regenerate",
        json={"content": "regenerated"},
        headers=headers_b,
    )
    assert ok.status_code == 200
    assert ok.json()["content"] == "regenerated"
