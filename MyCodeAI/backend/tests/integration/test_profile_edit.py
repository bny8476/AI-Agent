from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import Base, get_db
from backend.app.database.models import User
from backend.app.main import create_app


def _make_client(tmp_path: Path):
    db_path = tmp_path / "profile_edit.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        jwt_secret="test-secret-key-for-profile-edit-tests-32chars",
        allowed_hosts="localhost,127.0.0.1,testserver",
    )
    app = create_app()
    engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = _override_db
    return TestClient(app), session_factory, settings


def _seed_user(session_factory, user_id: str, username: str) -> None:
    with session_factory() as db:
        db.add(
            User(
                user_id=user_id,
                username=username,
                email=f"{username}@example.com",
                password_hash=hash_password("StrongPass123!"),
                role="user",
                is_active=True,
            )
        )
        db.commit()


def test_patch_me_authenticated_persists_and_hides_sensitive_fields(tmp_path: Path) -> None:
    client, sf, settings = _make_client(tmp_path)
    _seed_user(sf, "u-1", "alice")
    token = create_access_token("u-1", settings)

    res = client.patch(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"username": "  Alice Updated  "},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["username"] == "Alice Updated"
    assert body["user_id"] == "u-1"
    assert "password_hash" not in body
    assert "access_token" not in body

    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "Alice Updated"


def test_patch_me_unauthenticated_returns_401(tmp_path: Path) -> None:
    client, _, _ = _make_client(tmp_path)
    res = client.patch("/api/auth/me", json={"username": "bob"})
    assert res.status_code == 401


def test_patch_me_rejects_empty_whitespace_and_too_long(tmp_path: Path) -> None:
    client, sf, settings = _make_client(tmp_path)
    _seed_user(sf, "u-1", "alice")
    token = create_access_token("u-1", settings)

    for bad in ["", "   ", "a" * 129]:
        res = client.patch(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            json={"username": bad},
        )
        assert res.status_code == 422


def test_patch_me_rejects_unsupported_and_privileged_fields(tmp_path: Path) -> None:
    client, sf, settings = _make_client(tmp_path)
    _seed_user(sf, "u-1", "alice")
    token = create_access_token("u-1", settings)

    res = client.patch(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"username": "alice2", "role": "admin", "is_active": False},
    )
    assert res.status_code == 422


def test_patch_me_cannot_steal_another_users_username(tmp_path: Path) -> None:
    client, sf, settings = _make_client(tmp_path)
    _seed_user(sf, "u-1", "alice")
    _seed_user(sf, "u-2", "bob")
    token_a = create_access_token("u-1", settings)

    res = client.patch(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"username": "bob"},
    )
    assert res.status_code == 409
