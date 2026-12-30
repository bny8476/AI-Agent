"""Integration and unit tests for Phase 8.5.2 Redis-backed distributed rate limiting."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import types
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.auth.rate_limiter import RATE_LIMIT_LUA_SCRIPT, RedisRateLimiter
from backend.app.auth.routes import _password_change_limiter, _rate_limiter
from backend.app.auth.security import hash_password
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User
from backend.app.main import create_app


class FakeAsyncRedis:
    """Deterministic in-memory fake async Redis supporting GET, DEL, EVAL, PING, and aclose."""

    def __init__(self) -> None:
        self.store: dict[str, int] = {}
        self.ttls: dict[str, int] = {}
        self.expire_calls: list[tuple[str, int]] = []
        self.eval_calls: list[tuple[str, int, str, int, int]] = []
        self.closed = False
        self.ping_called = False
        self.fail_on_ping = False
        self.fail_on_get = False
        self.fail_on_eval = False
        self.fail_on_delete = False
        self._lock = asyncio.Lock()

    async def ping(self) -> bool:
        self.ping_called = True
        if self.fail_on_ping:
            raise ConnectionError("Redis ping failed")
        return True

    async def aclose(self) -> None:
        self.closed = True

    async def get(self, key: str) -> str | None:
        if self.fail_on_get:
            raise ConnectionError("Redis get failed")
        val = self.store.get(key)
        return str(val) if val is not None else None

    async def delete(self, key: str) -> int:
        if self.fail_on_delete:
            raise ConnectionError("Redis delete failed")
        existed = 1 if key in self.store else 0
        self.store.pop(key, None)
        self.ttls.pop(key, None)
        return existed

    async def eval(
        self, script: str, numkeys: int, key: str, limit: int, window: int
    ) -> int:
        if self.fail_on_eval:
            raise RuntimeError("Redis eval failed")
        self.eval_calls.append((script, numkeys, key, int(limit), int(window)))
        async with self._lock:
            current = self.store.get(key, 0)
            if current >= int(limit):
                return 0
            next_val = current + 1
            self.store[key] = next_val
            if next_val == 1:
                self.ttls[key] = int(window)
                self.expire_calls.append((key, int(window)))
            return 1


def _clear_limiters() -> None:
    _rate_limiter._attempts.clear()
    _password_change_limiter._attempts.clear()


def _ensure_user(username: str, password: str) -> None:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(
                user_id=f"uid-{username}",
                username=username,
                password_hash=hash_password(password),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
    finally:
        db.close()


def _make_settings(**overrides: Any) -> Settings:
    mode = overrides.get("deployment_mode", "local")
    base: dict[str, Any] = {
        "deployment_mode": "local",
        "allow_insecure_dev_jwt": True,
        "redis_enabled": False,
        "redis_url": "",
    }
    if mode in {"production_single", "production_multi"}:
        base["database_url"] = "postgresql+psycopg://user:pass@localhost:5432/mycodeai"
        base["chroma_mode"] = "server"
    base.update(overrides)
    return Settings(**base)


def test_local_and_production_single_without_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_limiters()
    for mode in ("local", "production_single"):
        _clear_limiters()
        s = _make_settings(
            deployment_mode=mode,
            allow_insecure_dev_jwt=(mode == "local"),
            jwt_secret="a" * 32,
            redis_enabled=False,
        )
        monkeypatch.setattr("backend.app.main.settings", s)
        app = create_app()
        app.dependency_overrides[get_settings] = lambda s=s: s
        with TestClient(app) as client:
            assert client.app.state.redis is None
            _ensure_user(f"user_{mode}", "Password123!")
            for _ in range(5):
                r = client.post(
                    "/api/auth/login",
                    json={"username": f"user_{mode}", "password": "wrong"},
                )
                assert r.status_code == 401
            r6 = client.post(
                "/api/auth/login",
                json={"username": f"user_{mode}", "password": "wrong"},
            )
            assert r6.status_code == 429
            assert r6.json()["detail"] == "Too many login attempts. Please try again later."

            _clear_limiters()
            ok = client.post(
                "/api/auth/login",
                json={"username": f"user_{mode}", "password": "Password123!"},
            )
            assert ok.status_code == 200
            token = ok.json()["access_token"]
            client.cookies.clear()
            for _ in range(5):
                r_pw = client.post(
                    "/api/auth/change-password",
                    json={"current_password": "wrong", "new_password": "NewPassword123!"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert r_pw.status_code == 401
            r_pw6 = client.post(
                "/api/auth/change-password",
                json={"current_password": "wrong", "new_password": "NewPassword123!"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_pw6.status_code == 429
            assert (
                r_pw6.json()["detail"]
                == "Too many password change attempts. Please try again later."
            )


@pytest.mark.asyncio
async def test_redis_rate_limiter_lua_and_concurrency() -> None:
    fake = FakeAsyncRedis()
    limiter = RedisRateLimiter(fake, max_attempts=5, window_seconds=60)
    key = "mycodeai:rl:login:127.0.0.1"

    results = await asyncio.gather(*(limiter.record_failure(key) for _ in range(10)))
    assert sum(1 for r in results if r) == 5
    assert sum(1 for r in results if not r) == 5
    assert fake.store[key] == 5
    assert fake.expire_calls == [(key, 60)]
    assert fake.eval_calls[0][0] == RATE_LIMIT_LUA_SCRIPT
    assert await limiter.is_limited(key) is True

    await limiter.reset(key)
    assert key not in fake.store
    assert await limiter.is_limited(key) is False


def test_redis_backed_login_and_password_change_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_limiters()
    fake = FakeAsyncRedis()
    s = _make_settings(
        deployment_mode="production_multi",
        allow_insecure_dev_jwt=False,
        jwt_secret="b" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
    )
    monkeypatch.setattr("backend.app.main.settings", s)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: s
    app.state.redis = fake

    client = TestClient(app)
    _ensure_user("redis_user", "Password123!")

    for _ in range(5):
        r = client.post(
            "/api/auth/login",
            json={"username": "redis_user", "password": "wrong"},
        )
        assert r.status_code == 401
    assert fake.store.get("mycodeai:rl:login:testclient") == 5

    r6 = client.post(
        "/api/auth/login",
        json={"username": "redis_user", "password": "wrong"},
    )
    assert r6.status_code == 429
    assert fake.store.get("mycodeai:rl:login:testclient") == 5

    fake.store.clear()
    ok = client.post(
        "/api/auth/login",
        json={"username": "redis_user", "password": "Password123!"},
    )
    assert ok.status_code == 200
    assert "mycodeai:rl:login:testclient" not in fake.store

    user_id = ok.json()["user"]["user_id"]
    token = ok.json()["access_token"]
    client.cookies.clear()
    pw_key = f"mycodeai:rl:pwchange:testclient:{user_id}"

    for _ in range(5):
        r_pw = client.post(
            "/api/auth/change-password",
            json={"current_password": "wrong", "new_password": "NewPassword123!"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_pw.status_code == 401
    assert fake.store.get(pw_key) == 5

    r_pw6 = client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "NewPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_pw6.status_code == 429

    fake.store.clear()
    ok_pw = client.post(
        "/api/auth/change-password",
        json={"current_password": "Password123!", "new_password": "NewPassword456!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ok_pw.status_code == 200
    assert pw_key not in fake.store


def test_redis_failure_policy_fail_closed_503() -> None:
    _clear_limiters()
    for mode in ("production_multi", "production_single"):
        fake = FakeAsyncRedis()
        app = create_app()
        s = _make_settings(
            deployment_mode=mode,
            allow_insecure_dev_jwt=False,
            jwt_secret="c" * 32,
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
        )
        app.dependency_overrides[get_settings] = lambda s=s: s
        app.state.redis = fake
        client = TestClient(app)

        fake.fail_on_get = True
        r_get_err = client.post(
            "/api/auth/login",
            json={"username": "someone", "password": "wrong"},
        )
        assert r_get_err.status_code == 503
        assert r_get_err.json()["detail"] == "Authentication rate-limiting service unavailable."

        fake.fail_on_get = False
        fake.fail_on_eval = True
        r_eval_err = client.post(
            "/api/auth/login",
            json={"username": "someone", "password": "wrong"},
        )
        assert r_eval_err.status_code == 503
        assert r_eval_err.json()["detail"] == "Authentication rate-limiting service unavailable."

        app.state.redis = None
        r_missing = client.post(
            "/api/auth/login",
            json={"username": "someone", "password": "wrong"},
        )
        assert r_missing.status_code == 503
        assert r_missing.json()["detail"] == "Authentication rate-limiting service unavailable."


def test_redis_lifespan_startup_and_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeAsyncRedis()

    fake_redis_asyncio = types.ModuleType("redis.asyncio")
    fake_redis_asyncio.from_url = lambda *args, **kwargs: fake  # type: ignore[attr-defined]
    fake_redis_pkg = types.ModuleType("redis")
    fake_redis_pkg.asyncio = fake_redis_asyncio  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "redis", fake_redis_pkg)
    monkeypatch.setitem(sys.modules, "redis.asyncio", fake_redis_asyncio)

    s = _make_settings(
        deployment_mode="production_multi",
        allow_insecure_dev_jwt=False,
        jwt_secret="d" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
    )
    monkeypatch.setattr("backend.app.main.get_settings", lambda: s)

    app = create_app()
    with TestClient(app) as client:
        assert fake.ping_called is True
        assert client.app.state.redis is fake
    assert fake.closed is True

    fake_fail = FakeAsyncRedis()
    fake_fail.fail_on_ping = True
    fake_redis_asyncio.from_url = lambda *args, **kwargs: fake_fail  # type: ignore[attr-defined]
    app_fail = create_app()
    with pytest.raises(RuntimeError, match="Failed to connect to Redis during startup"):
        with TestClient(app_fail):
            pass
    assert fake_fail.closed is True


@pytest.mark.asyncio
async def test_auth_sync_helpers_run_in_worker_thread_not_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_limiters()
    event_loop_tid = threading.get_ident()
    worker_tids: list[int] = []
    redis_tids: list[int] = []

    fake = FakeAsyncRedis()
    orig_get = fake.get

    async def tracked_get(key: str) -> str | None:
        redis_tids.append(threading.get_ident())
        return await orig_get(key)

    fake.get = tracked_get  # type: ignore[method-assign]

    import backend.app.auth.routes as auth_routes

    orig_verify = auth_routes.verify_password
    orig_hash = auth_routes.hash_password

    def tracked_verify(plain: str, hashed: str) -> bool:
        worker_tids.append(threading.get_ident())
        return orig_verify(plain, hashed)

    def tracked_hash(plain: str) -> str:
        worker_tids.append(threading.get_ident())
        return orig_hash(plain)

    monkeypatch.setattr(auth_routes, "verify_password", tracked_verify)
    monkeypatch.setattr(auth_routes, "hash_password", tracked_hash)

    s = _make_settings(
        deployment_mode="production_multi",
        allow_insecure_dev_jwt=False,
        jwt_secret="e" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
    )
    monkeypatch.setattr("backend.app.main.settings", s)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: s
    app.state.redis = fake

    _ensure_user("thread_user", "Password123!")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        login_resp = await client.post(
            "/api/auth/login",
            json={"username": "thread_user", "password": "Password123!"},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["access_token"]
        client.cookies.clear()

        pw_resp = await client.post(
            "/api/auth/change-password",
            json={"current_password": "Password123!", "new_password": "NewPassword789!"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert pw_resp.status_code == 200

    assert len(worker_tids) >= 3
    assert all(tid != event_loop_tid for tid in worker_tids)
    assert len(redis_tids) >= 2
    assert all(tid == event_loop_tid for tid in redis_tids)


@pytest.mark.asyncio
async def test_concurrent_auth_does_not_block_event_loop_or_share_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_limiters()
    entered = threading.Event()
    release = threading.Event()
    seen_session_ids: list[int] = []

    import backend.app.auth.routes as auth_routes

    orig_auth = auth_routes._authenticate_user_sync
    orig_session_local = auth_routes.SessionLocal

    def tracked_session_local() -> Any:
        sess = orig_session_local()
        seen_session_ids.append(id(sess))
        return sess

    def gated_auth(username: str, password: str) -> Any:
        if username == "slow_user":
            entered.set()
            release.wait(timeout=5.0)
        return orig_auth(username, password)

    monkeypatch.setattr(auth_routes, "SessionLocal", tracked_session_local)
    monkeypatch.setattr(auth_routes, "_authenticate_user_sync", gated_auth)

    s = _make_settings(
        deployment_mode="local",
        allow_insecure_dev_jwt=True,
        redis_enabled=False,
    )
    monkeypatch.setattr("backend.app.main.settings", s)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: s

    _ensure_user("slow_user", "Password123!")
    _ensure_user("fast_user", "Password123!")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        slow_task = asyncio.create_task(
            client.post(
                "/api/auth/login",
                json={"username": "slow_user", "password": "Password123!"},
            )
        )
        while not entered.is_set():
            await asyncio.sleep(0.01)

        health_resp = await client.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "ok"

        fast_resp = await client.post(
            "/api/auth/login",
            json={"username": "fast_user", "password": "Password123!"},
        )
        assert fast_resp.status_code == 200

        release.set()
        slow_resp = await slow_task
        assert slow_resp.status_code == 200

    assert len(seen_session_ids) == 2
    assert seen_session_ids[0] != seen_session_ids[1]


@pytest.mark.asyncio
async def test_strict_session_same_thread_and_dto_return(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_limiters()
    event_loop_tid = threading.get_ident()
    session_events: list[tuple[int, int, str]] = []

    import backend.app.auth.routes as auth_routes

    orig_session_local = auth_routes.SessionLocal

    def tracked_session_local() -> Any:
        sess = orig_session_local()
        sid = id(sess)
        session_events.append((sid, threading.get_ident(), "create"))
        orig_close = sess.close

        def tracked_close() -> None:
            session_events.append((sid, threading.get_ident(), "close"))
            orig_close()

        sess.close = tracked_close  # type: ignore[method-assign]
        return sess

    monkeypatch.setattr(auth_routes, "SessionLocal", tracked_session_local)
    _ensure_user("dto_user", "Password123!")

    from starlette.concurrency import run_in_threadpool

    auth_dto = await run_in_threadpool(
        auth_routes._authenticate_user_sync, "dto_user", "Password123!"
    )
    assert isinstance(auth_dto, auth_routes.AuthenticatedUserDTO)
    assert auth_dto.username == "dto_user"

    pw_dto = await run_in_threadpool(
        auth_routes._change_password_sync,
        auth_dto.user_id,
        "Password123!",
        "NewPassword123!",
    )
    assert isinstance(pw_dto, auth_routes.PasswordChangeResultDTO)
    assert pw_dto.status == "ok"

    assert len(session_events) == 4
    # Session 1 (login): create and close on same worker thread != event loop
    assert session_events[0][0] == session_events[1][0]
    assert session_events[0][1] == session_events[1][1]
    assert session_events[0][1] != event_loop_tid
    # Session 2 (change_password): create and close on same worker thread != event loop
    assert session_events[2][0] == session_events[3][0]
    assert session_events[2][1] == session_events[3][1]
    assert session_events[2][1] != event_loop_tid


def test_change_password_redis_outage_fail_closed_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_limiters()
    fake = FakeAsyncRedis()
    s = _make_settings(
        deployment_mode="production_multi",
        allow_insecure_dev_jwt=False,
        jwt_secret="f" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
    )
    monkeypatch.setattr("backend.app.main.settings", s)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: s
    app.state.redis = fake

    _ensure_user("pw_outage_user", "Password123!")

    def _snapshot_user() -> tuple[str, int]:
        db = SessionLocal()
        try:
            u = db.query(User).filter(User.username == "pw_outage_user").first()
            assert u is not None
            return u.password_hash, u.token_version
        finally:
            db.close()

    orig_hash, orig_tv = _snapshot_user()

    client = TestClient(app)
    login_resp = client.post(
        "/api/auth/login",
        json={"username": "pw_outage_user", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    client.cookies.clear()

    # A. Redis is_limited() failure (fail_on_get=True)
    _clear_limiters()
    fake.fail_on_get = True
    r_get_err = client.post(
        "/api/auth/change-password",
        json={"current_password": "Password123!", "new_password": "NewPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_get_err.status_code == 503
    assert r_get_err.json()["detail"] == "Authentication rate-limiting service unavailable."
    assert len(_password_change_limiter._attempts) == 0
    assert _snapshot_user() == (orig_hash, orig_tv)

    # B. Redis record_failure() failure (fail_on_eval=True)
    fake.fail_on_get = False
    fake.fail_on_eval = True
    r_eval_err = client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong_password", "new_password": "NewPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_eval_err.status_code == 503
    assert r_eval_err.json()["detail"] == "Authentication rate-limiting service unavailable."
    assert len(_password_change_limiter._attempts) == 0
    assert _snapshot_user() == (orig_hash, orig_tv)

    # C. Missing Redis client (app.state.redis = None)
    fake.fail_on_eval = False
    app.state.redis = None
    r_missing = client.post(
        "/api/auth/change-password",
        json={"current_password": "Password123!", "new_password": "NewPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_missing.status_code == 503
    assert r_missing.json()["detail"] == "Authentication rate-limiting service unavailable."
    assert len(_password_change_limiter._attempts) == 0
    assert _snapshot_user() == (orig_hash, orig_tv)


_LOCAL_REDIS_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _validate_test_redis_url(url: str, allow_remote: str | None = None) -> str:
    """Validate that TEST_REDIS_URL is a safe local/disposable Redis target.

    Never includes the URL, username, password, query, or fragment in error messages.
    """
    cleaned = url.strip()
    try:
        parsed = urlparse(cleaned)
    except ValueError as exc:
        raise ValueError("TEST_REDIS_URL is malformed.") from exc

    if parsed.scheme not in {"redis", "rediss"}:
        raise ValueError("TEST_REDIS_URL must use the redis:// or rediss:// scheme.")

    if parsed.query:
        raise ValueError("TEST_REDIS_URL must not include query parameters.")

    if parsed.fragment:
        raise ValueError("TEST_REDIS_URL must not include fragments.")

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("TEST_REDIS_URL must include a valid hostname.")

    if not hostname.isascii() or any(ch.isspace() for ch in hostname):
        raise ValueError("TEST_REDIS_URL hostname must be a valid ASCII host.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("TEST_REDIS_URL must include a valid port between 1 and 65535.") from exc

    if port is None or not (1 <= port <= 65535):
        raise ValueError("TEST_REDIS_URL must include a valid port between 1 and 65535.")

    if hostname in _LOCAL_REDIS_HOSTS:
        return cleaned

    if allow_remote is None:
        raise ValueError(
            f"Remote TEST_REDIS_URL host '{hostname}' is rejected by default. "
            "Set TEST_REDIS_ALLOW_REMOTE=1 to explicitly allow a remote disposable Redis."
        )
    if allow_remote != "1":
        raise ValueError(
            f"Invalid TEST_REDIS_ALLOW_REMOTE value for remote host '{hostname}'. "
            "Must be exactly '1'."
        )
    return cleaned


@pytest.mark.parametrize(
    "url",
    [
        "redis://localhost:6379/0",
        "redis://LOCALHOST:6379/0",
        "redis://localhost:1/0",
        "redis://localhost:65535/0",
        "redis://127.0.0.1:6379/0",
        "redis://[::1]:6379/0",
        "rediss://localhost:6380/0",
    ],
)
def test_validate_test_redis_url_local_targets(url: str) -> None:
    assert _validate_test_redis_url(url) == url


@pytest.mark.parametrize(
    ("url", "match"),
    [
        ("redis://:6379/0", "valid hostname"),
        ("redis://localhost/0", "valid port"),
        ("redis://localhost:0/0", "valid port"),
        ("redis://localhost:65536/0", "valid port"),
        ("redis://localhost:abc/0", "valid port"),
        ("redis://localhost:/0", "valid port"),
        ("http://localhost:6379/0", "redis:// or rediss://"),
        ("redis://[::1", "malformed"),
        ("redis://::1:6379/0", "malformed|valid port|valid hostname"),
        ("redis://localhost:6379/0?ssl=true", "query parameters"),
        ("redis://localhost:6379/0#frag", "fragments"),
        ("redis://loc\u0430lhost:6379/0", "ASCII host"),
        ("redis://localhost.:6379/0", "TEST_REDIS_ALLOW_REMOTE=1"),
        ("redis://localhost.evil.example:6379/0", "TEST_REDIS_ALLOW_REMOTE=1"),
        ("redis://redis.example.com:6379/0", "TEST_REDIS_ALLOW_REMOTE=1"),
    ],
)
def test_validate_test_redis_url_rejects_invalid_and_remote_by_default(
    url: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        _validate_test_redis_url(url)


@pytest.mark.parametrize("bad_opt_in", ["true", "yes", "TRUE", "01", " 1 ", ""])
def test_validate_test_redis_url_rejects_non_exact_remote_opt_in(bad_opt_in: str) -> None:
    with pytest.raises(ValueError, match="Must be exactly '1'"):
        _validate_test_redis_url("redis://redis.example.com:6379/0", allow_remote=bad_opt_in)


def test_validate_test_redis_url_remote_opt_in_and_no_credential_leak() -> None:
    remote_url = "rediss://secretuser:supersecretpass@redis.example.com:6380/0"
    assert _validate_test_redis_url(remote_url, allow_remote="1") == remote_url

    sensitive_cases = [
        remote_url,
        "redis://secretuser:supersecretpass@localhost:99999/0",
        "redis://secretuser:supersecretpass@localhost:6379/0?token=secretquery",
        "redis://secretuser:supersecretpass@localhost:6379/0#secretfrag",
    ]
    for bad_url in sensitive_cases:
        with pytest.raises(ValueError) as exc_info:
            _validate_test_redis_url(bad_url)
        msg = str(exc_info.value)
        assert "secretuser" not in msg
        assert "supersecretpass" not in msg
        assert "secretquery" not in msg
        assert "secretfrag" not in msg
        assert bad_url not in msg


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set")
@pytest.mark.asyncio
async def test_live_redis_rate_limiter_and_independent_keys() -> None:
    safe_url = _validate_test_redis_url(
        os.environ["TEST_REDIS_URL"],
        os.getenv("TEST_REDIS_ALLOW_REMOTE"),
    )
    import redis.asyncio as aioredis

    client = aioredis.from_url(
        safe_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
    )
    prefix = f"mycodeai:rl:test:{uuid.uuid4().hex}"
    key_a = f"{prefix}:a"
    key_b = f"{prefix}:b"
    key_c = f"{prefix}:c"
    limiter = RedisRateLimiter(client, max_attempts=5, window_seconds=60)
    try:
        for _ in range(5):
            assert await limiter.record_failure(key_a) is True
        assert await limiter.record_failure(key_a) is False
        assert await limiter.is_limited(key_a) is True

        assert await limiter.is_limited(key_b) is False
        assert await limiter.record_failure(key_b) is True

        await limiter.reset(key_a)
        assert await limiter.is_limited(key_a) is False
        assert await client.get(key_b) == "1"

        results = await asyncio.gather(*(limiter.record_failure(key_c) for _ in range(10)))
        assert sum(1 for r in results if r) == 5
        assert sum(1 for r in results if not r) == 5
    finally:
        await client.delete(key_a, key_b, key_c)
        await client.aclose()


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set")
@pytest.mark.asyncio
async def test_live_redis_ttl_expiration() -> None:
    safe_url = _validate_test_redis_url(
        os.environ["TEST_REDIS_URL"],
        os.getenv("TEST_REDIS_ALLOW_REMOTE"),
    )
    import redis.asyncio as aioredis

    client = aioredis.from_url(
        safe_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
    )
    key_ttl = f"mycodeai:rl:test:{uuid.uuid4().hex}:ttl"
    limiter = RedisRateLimiter(client, max_attempts=2, window_seconds=2)
    try:
        assert await limiter.record_failure(key_ttl) is True
        ttl = await client.ttl(key_ttl)
        assert 0 < ttl <= 2

        assert await limiter.record_failure(key_ttl) is True
        assert await limiter.is_limited(key_ttl) is True

        expired = False
        for _ in range(25):
            if await client.get(key_ttl) is None:
                expired = True
                break
            await asyncio.sleep(0.2)

        assert expired is True
        assert await limiter.is_limited(key_ttl) is False
        assert await limiter.record_failure(key_ttl) is True
    finally:
        await client.delete(key_ttl)
        await client.aclose()
