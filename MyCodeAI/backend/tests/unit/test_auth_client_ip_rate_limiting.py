"""Regression tests for client-IP extraction and rate-limit key identity in auth routes."""

from __future__ import annotations

import types
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException, Response
from starlette.requests import Request

from backend.app.auth.routes import (
    ChangePasswordRequest,
    LoginRequest,
    change_password,
    login,
)
from backend.app.config.settings import Settings


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, int] = {}
        self.keys_seen: list[str] = []

    async def get(self, key: str) -> str | None:
        self.keys_seen.append(key)
        val = self.store.get(key)
        return str(val) if val is not None else None

    async def eval(
        self, script: str, numkeys: int, key: str, limit: int, window: int
    ) -> int:
        self.keys_seen.append(key)
        current = self.store.get(key, 0)
        if current >= int(limit):
            return 0
        self.store[key] = current + 1
        return 1

    async def delete(self, key: str) -> int:
        self.keys_seen.append(key)
        return 1 if self.store.pop(key, None) is not None else 0


def _make_settings() -> Settings:
    return Settings(
        deployment_mode="local",
        allow_insecure_dev_jwt=True,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
    )


def _make_request(
    client: tuple[str, int] | None,
    redis_client: _FakeRedis,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> Request:
    app = FastAPI()
    app.state.redis = redis_client
    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": headers or [],
        "client": client,
        "app": app,
    }
    return Request(scope)


@pytest.mark.asyncio
async def test_login_missing_client_uses_unknown_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    settings = _make_settings()
    monkeypatch.setattr(
        "backend.app.auth.routes.run_in_threadpool",
        AsyncMock(return_value=None),
    )

    for _ in range(5):
        req = _make_request(None, fake_redis)
        with pytest.raises(HTTPException) as exc_info:
            await login(
                LoginRequest(username="alice", password="wrong"),
                req,
                Response(),
                settings,
            )
        assert exc_info.value.status_code == 401

    req = _make_request(None, fake_redis)
    with pytest.raises(HTTPException) as exc_info:
        await login(
            LoginRequest(username="alice", password="wrong"),
            req,
            Response(),
            settings,
        )
    assert exc_info.value.status_code == 429
    assert "mycodeai:rl:login:unknown" in fake_redis.store


@pytest.mark.asyncio
async def test_password_change_missing_client_isolates_by_user_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    settings = _make_settings()
    monkeypatch.setattr(
        "backend.app.auth.routes.run_in_threadpool",
        AsyncMock(return_value=types.SimpleNamespace(status="invalid_current")),
    )

    for user_id in ("user-1", "user-2"):
        req = _make_request(None, fake_redis)
        with pytest.raises(HTTPException) as exc_info:
            await change_password(
                ChangePasswordRequest(current_password="old", new_password="new-password-123"),
                req,
                Response(),
                current_user=types.SimpleNamespace(user_id=user_id),
                settings=settings,
            )
        assert exc_info.value.status_code == 401

    assert fake_redis.store["mycodeai:rl:pwchange:unknown:user-1"] == 1
    assert fake_redis.store["mycodeai:rl:pwchange:unknown:user-2"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("host", "expected_login_key", "expected_pw_key"),
    [
        ("", "mycodeai:rl:login:", "mycodeai:rl:pwchange::user-1"),
        ("unknown", "mycodeai:rl:login:unknown", "mycodeai:rl:pwchange:unknown:user-1"),
        ("not-an-ip", "mycodeai:rl:login:not-an-ip", "mycodeai:rl:pwchange:not-an-ip:user-1"),
        ("127.0.0.999", "mycodeai:rl:login:127.0.0.999", "mycodeai:rl:pwchange:127.0.0.999:user-1"),
        ("invalid:address", "mycodeai:rl:login:invalid:address", "mycodeai:rl:pwchange:invalid:address:user-1"),
        ("192.0.2.10", "mycodeai:rl:login:192.0.2.10", "mycodeai:rl:pwchange:192.0.2.10:user-1"),
        ("2001:db8::10", "mycodeai:rl:login:2001:db8::10", "mycodeai:rl:pwchange:2001:db8::10:user-1"),
        ("::ffff:192.0.2.10", "mycodeai:rl:login:::ffff:192.0.2.10", "mycodeai:rl:pwchange:::ffff:192.0.2.10:user-1"),
    ],
)
async def test_auth_rate_limit_key_formats_for_client_hosts(
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    expected_login_key: str,
    expected_pw_key: str,
) -> None:
    fake_redis = _FakeRedis()
    settings = _make_settings()

    monkeypatch.setattr(
        "backend.app.auth.routes.run_in_threadpool",
        AsyncMock(return_value=None),
    )
    with pytest.raises(HTTPException):
        await login(
            LoginRequest(username="alice", password="wrong"),
            _make_request((host, 12345), fake_redis),
            Response(),
            settings,
        )
    assert expected_login_key in fake_redis.store

    monkeypatch.setattr(
        "backend.app.auth.routes.run_in_threadpool",
        AsyncMock(return_value=types.SimpleNamespace(status="invalid_current")),
    )
    with pytest.raises(HTTPException):
        await change_password(
            ChangePasswordRequest(current_password="old", new_password="new-password-123"),
            _make_request((host, 12345), fake_redis),
            Response(),
            current_user=types.SimpleNamespace(user_id="user-1"),
            settings=settings,
        )
    assert expected_pw_key in fake_redis.store


@pytest.mark.asyncio
async def test_forged_forwarded_headers_do_not_alter_rate_limit_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeRedis()
    settings = _make_settings()
    monkeypatch.setattr(
        "backend.app.auth.routes.run_in_threadpool",
        AsyncMock(return_value=None),
    )

    header_sets = [
        [(b"x-forwarded-for", b"1.2.3.4")],
        [(b"forwarded", b"for=1.2.3.4")],
        [(b"x-forwarded-for", b"1.2.3.4"), (b"forwarded", b"for=1.2.3.4")],
    ]
    for headers in header_sets:
        req = _make_request(("198.51.100.7", 44321), fake_redis, headers=headers)
        with pytest.raises(HTTPException) as exc_info:
            await login(
                LoginRequest(username="alice", password="wrong"),
                req,
                Response(),
                settings,
            )
        assert exc_info.value.status_code == 401

    assert "mycodeai:rl:login:198.51.100.7" in fake_redis.store
    assert "mycodeai:rl:login:1.2.3.4" not in fake_redis.store
