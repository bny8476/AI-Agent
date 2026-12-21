import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import os
os.environ.setdefault("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver")

import backend.app.database.connection as db_conn
from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.models import User


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database(tmp_path_factory: pytest.TempPathFactory):
    """Redirect all SQLAlchemy engine/SessionLocal usage to an isolated temp SQLite DB."""
    db_file = tmp_path_factory.mktemp("test_db") / "test_mycodeai.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    db_conn.configure_sqlite_pragmas(test_engine)
    orig_engine = db_conn.engine
    db_conn.engine = test_engine
    db_conn.SessionLocal.configure(bind=test_engine)
    db_conn.init_db()

    yield

    test_engine.dispose()
    db_conn.engine = orig_engine
    db_conn.SessionLocal.configure(bind=orig_engine)


@pytest.fixture(autouse=True)
def block_live_llm_connections(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    """Fail any test attempting a real connection to the LLM host unless marked @pytest.mark.live_llm."""
    if request.node.get_closest_marker("live_llm"):
        pytest.skip("live_llm tests are skipped by default")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def get_test_auth_headers() -> dict[str, str]:
    db_conn.init_db()
    db = db_conn.SessionLocal()
    try:
        user = db.query(User).filter(User.username == "test-runner").first()
        if user is None:
            user = User(
                user_id="u-test-runner",
                username="test-runner",
                password_hash=hash_password("TestPass123!"),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        token = create_access_token(user.user_id, get_settings())
        return {"Authorization": f"Bearer {token}"}
    finally:
        db.close()
