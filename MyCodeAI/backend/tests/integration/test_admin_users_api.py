from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes.admin import router as admin_router
from backend.app.auth.security import create_access_token
from backend.app.config.settings import get_settings
from backend.app.database.connection import Base, configure_sqlite_pragmas, get_db
from backend.app.database.models import User


def _make_sqlite_app(db_path):
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    configure_sqlite_pragmas(eng)
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    app = FastAPI()
    app.include_router(admin_router)

    def _override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return app, Session, eng


def test_admin_users_auth_and_permissions(tmp_path):
    app, Session, eng = _make_sqlite_app(tmp_path / "admin_auth.db")
    with Session() as db:
        db.add(User(user_id="admin-1", username="admin1", email="admin@example.com", role="admin", is_active=True, token_version=1))
        db.add(User(user_id="user-1", username="user1", email="user@example.com", role="user", is_active=True, token_version=1))
        db.commit()

    settings = get_settings()
    client = TestClient(app)
    assert client.get("/api/admin/users").status_code == 401

    user_token = create_access_token("user-1", settings, token_version=1)
    assert client.get("/api/admin/users", cookies={"access_token": user_token}).status_code == 403

    admin_token = create_access_token("admin-1", settings, token_version=1)
    resp = client.get("/api/admin/users", cookies={"access_token": admin_token})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert set(data[0].keys()) == {"user_id", "email", "role", "is_active"}
    eng.dispose()


def test_admin_suspend_reactivate_session_invalidation_and_guards(tmp_path):
    app, Session, eng = _make_sqlite_app(tmp_path / "admin_ops.db")
    with Session() as db:
        db.add(User(user_id="admin-1", username="admin1", email="admin@example.com", role="admin", is_active=True, token_version=1))
        db.add(User(user_id="user-1", username="user1", email="user@example.com", role="user", is_active=True, token_version=1))
        db.commit()

    settings = get_settings()
    client = TestClient(app)
    admin_token = create_access_token("admin-1", settings, token_version=1)
    user_token = create_access_token("user-1", settings, token_version=1)

    # Unknown user -> 404
    assert (
        client.post(
            "/api/admin/users/missing-user/status",
            json={"is_active": False},
            cookies={"access_token": admin_token},
        ).status_code
        == 404
    )

    # Self-suspension -> 400
    assert (
        client.post(
            "/api/admin/users/admin-1/status",
            json={"is_active": False},
            cookies={"access_token": admin_token},
        ).status_code
        == 400
    )

    # Suspend user-1 -> 200, increments token_version, invalidates existing session
    resp = client.post(
        "/api/admin/users/user-1/status",
        json={"is_active": False},
        cookies={"access_token": admin_token},
    )
    assert resp.status_code == 200
    assert resp.json()["is_active"] is False

    with Session() as db:
        u = db.query(User).filter(User.user_id == "user-1").first()
        assert u.token_version == 2
        assert u.is_active is False

    # Existing user_token (tv=1) is rejected even if reactivated
    assert (
        client.post(
            "/api/admin/users/user-1/status",
            json={"is_active": True},
            cookies={"access_token": admin_token},
        ).status_code
        == 200
    )
    assert client.get("/api/admin/users", cookies={"access_token": user_token}).status_code == 401
    eng.dispose()


def test_concurrent_sqlite_last_admin_protection(tmp_path):
    app, Session, eng = _make_sqlite_app(tmp_path / "admin_concurrent.db")
    with Session() as db:
        db.add(User(user_id="admin-1", username="admin1", email="a1@example.com", role="admin", is_active=True, token_version=1))
        db.add(User(user_id="admin-2", username="admin2", email="a2@example.com", role="admin", is_active=True, token_version=1))
        db.commit()

    settings = get_settings()
    token_1 = create_access_token("admin-1", settings, token_version=1)
    token_2 = create_access_token("admin-2", settings, token_version=1)
    barrier = Barrier(2)

    def _suspend(target_id: str, token: str) -> int:
        c = TestClient(app)
        barrier.wait(timeout=5)
        r = c.post(
            f"/api/admin/users/{target_id}/status",
            json={"is_active": False},
            cookies={"access_token": token},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_suspend, "admin-2", token_1)
        f2 = pool.submit(_suspend, "admin-1", token_2)
        codes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

    assert codes in ([200, 400], [200, 401])
    with Session() as db:
        active_admins = db.query(User).filter(User.role == "admin", User.is_active.is_(True)).count()
        assert active_admins == 1
    eng.dispose()
