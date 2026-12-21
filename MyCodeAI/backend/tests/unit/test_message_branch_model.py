import tempfile
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base, Conversation, Message, MessageBranch, User


def test_message_branch_table_and_constraints():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "branch_test.db"
        engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)

        inspector = inspect(engine)
        assert "message_branches" in inspector.get_table_names()

        Session = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
        with Session() as db:
            u = User(user_id="u1", email="u1@example.com", username="u1", password_hash="x")
            c = Conversation(conversation_id="c1", user_id="u1", title="Test", mode="codex")
            m = Message(message_id="m1", conversation_id="c1", role="assistant", content="v0")
            db.add_all([u, c, m])
            db.commit()

            b0 = MessageBranch(
                branch_id=str(uuid.uuid4()),
                message_id="m1",
                branch_index=0,
                content="v0",
                model="qwen3:0.6b",
                is_active=True,
            )
            db.add(b0)
            db.commit()

            # Unique (message_id, branch_index) enforced
            b_dup = MessageBranch(
                branch_id=str(uuid.uuid4()),
                message_id="m1",
                branch_index=0,
                content="dup",
                is_active=False,
            )
            db.add(b_dup)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            assert db.query(Message).filter(Message.message_id == "m1").one().content == "v0"

        engine.dispose()


def test_regenerate_endpoint_creates_branches_and_enforces_security():
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import get_current_user
    from backend.app.database.connection import get_db
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "regen_branch_test.db"
        engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        Session = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")
        with Session() as db:
            db.add(alice)
            db.add(Conversation(conversation_id="c-codex", user_id="u-alice", title="Codex", mode="codex"))
            db.add(Conversation(conversation_id="c-chat", user_id="u-alice", title="Chat", mode="chat"))
            db.add(Message(message_id="m-user", conversation_id="c-codex", role="user", content="hi"))
            db.add(Message(message_id="m-ast", conversation_id="c-codex", role="assistant", content="v0", model="qwen3:0.6b"))
            db.add(Message(message_id="m-chat-ast", conversation_id="c-chat", role="assistant", content="chat-v0"))
            db.commit()

        def override_db():
            with Session() as db:
                yield db

        app.dependency_overrides[get_current_user] = lambda: alice
        app.dependency_overrides[get_db] = override_db
        client = TestClient(app)
        try:
            # 1st regenerate -> Branch 0 (v0, inactive) + Branch 1 (v1, active)
            r1 = client.post(
                "/api/conversations/c-codex/messages/m-ast/regenerate",
                json={"content": "v1", "model": "qwen3:0.6b", "workspace_excerpts": [{"path": "a.py", "excerpt": "1: x", "truncated": False}]},
            )
            assert r1.status_code == 200
            assert r1.json()["content"] == "v1"

            # 2nd regenerate -> Branch 2 (v2, active)
            r2 = client.post(
                "/api/conversations/c-codex/messages/m-ast/regenerate",
                json={"content": "v2"},
            )
            assert r2.status_code == 200
            assert r2.json()["content"] == "v2"

            with Session() as db:
                branches = (
                    db.query(MessageBranch)
                    .filter(MessageBranch.message_id == "m-ast")
                    .order_by(MessageBranch.branch_index.asc())
                    .all()
                )
                assert [b.branch_index for b in branches] == [0, 1, 2]
                assert [b.content for b in branches] == ["v0", "v1", "v2"]
                assert [b.is_active for b in branches] == [False, False, True]
                assert db.query(Message).filter(Message.message_id == "m-ast").one().content == "v2"

            # Security checks: user message rejected, ChatGPT mode rejected
            assert client.post("/api/conversations/c-codex/messages/m-user/regenerate", json={"content": "x"}).status_code == 400
            assert client.post("/api/conversations/c-chat/messages/m-chat-ast/regenerate", json={"content": "x"}).status_code == 400

            # GET /messages returns branches in ascending order for Codex assistant only
            list_res = client.get("/api/conversations/c-codex/messages")
            assert list_res.status_code == 200
            items = list_res.json()
            assert items[0]["branches"] is None
            assert items[1]["branch_index"] == 2
            assert items[1]["branch_count"] == 3
            assert [b["branch_index"] for b in items[1]["branches"]] == [0, 1, 2]
            assert items[1]["branches"][1]["workspace_excerpts"][0]["path"] == "a.py"

            chat_res = client.get("/api/conversations/c-chat/messages")
            assert chat_res.status_code == 200
            assert chat_res.json()[0]["branches"] is None

            # Select Branch 0, then Branch 1, then invalid Branch 99
            s0 = client.post("/api/conversations/c-codex/messages/m-ast/branches/0/select")
            assert s0.status_code == 200
            assert s0.json()["content"] == "v0"
            assert s0.json()["branch_index"] == 0

            s1 = client.post("/api/conversations/c-codex/messages/m-ast/branches/1/select")
            assert s1.status_code == 200
            assert s1.json()["content"] == "v1"
            assert s1.json()["branch_index"] == 1

            assert client.post("/api/conversations/c-codex/messages/m-ast/branches/99/select").status_code == 404
            assert client.post("/api/conversations/c-codex/messages/m-user/branches/0/select").status_code == 400
            assert client.post("/api/conversations/c-chat/messages/m-chat-ast/branches/0/select").status_code == 400

            # Idempotent re-selection of already-active branch
            s1_again = client.post("/api/conversations/c-codex/messages/m-ast/branches/1/select")
            assert s1_again.status_code == 200
            assert s1_again.json()["branch_index"] == 1

            # Malformed workspace_excerpts_json does not crash GET /messages
            with Session() as db:
                b0 = (
                    db.query(MessageBranch)
                    .filter(MessageBranch.message_id == "m-ast", MessageBranch.branch_index == 0)
                    .one()
                )
                b0.workspace_excerpts_json = "{not-valid-json"
                db.commit()
            safe_list = client.get("/api/conversations/c-codex/messages")
            assert safe_list.status_code == 200
            assert safe_list.json()[1]["branches"][0]["workspace_excerpts"] is None

            # Cross-user access denied for retrieval, regeneration, and selection
            bob = User(user_id="u-bob", email="bob@example.com", username="bob", password_hash="x")
            app.dependency_overrides[get_current_user] = lambda: bob
            assert client.get("/api/conversations/c-codex/messages").status_code == 404
            assert client.post("/api/conversations/c-codex/messages/m-ast/regenerate", json={"content": "hack"}).status_code == 404
            assert client.post("/api/conversations/c-codex/messages/m-ast/branches/0/select").status_code == 404
        finally:
            app.dependency_overrides.clear()
            engine.dispose()
