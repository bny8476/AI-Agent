"""Integration tests for /api/admin/diagnostics/* endpoints."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.main import app


def _assert_no_sensitive_data(payload: dict) -> None:
    text = json.dumps(payload)
    # No Windows or POSIX absolute paths
    assert not re.search(r"[A-Za-z]:\\", text), f"Absolute Windows path leaked: {text}"
    assert not re.search(r'"/(?:home|Users|tmp|var|etc|app|opt)/', text), f"Absolute POSIX path leaked: {text}"
    # No tokens, secrets, or user content markers
    for forbidden in ("Bearer ", "eyJ", "sk-", "secret", "password", "token"):
        assert forbidden.lower() not in text.lower(), f"Sensitive keyword {forbidden!r} leaked: {text}"


def test_admin_diagnostics_auth_and_sanitization(tmp_path: Path):
    client = TestClient(app)
    endpoints = (
        "/api/admin/diagnostics/overview",
        "/api/admin/diagnostics/resources",
        "/api/admin/diagnostics/storage",
    )

    # 1. Unauthenticated -> 401
    app.dependency_overrides.pop(get_current_user, None)
    for ep in endpoints:
        resp = client.get(ep)
        assert resp.status_code == 401, f"{ep} returned {resp.status_code}"

    # 2. Authenticated non-admin -> 403
    non_admin = User(
        user_id="diag-user-1",
        username="diaguser",
        email="diaguser@example.com",
        password_hash="x",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: non_admin
    try:
        for ep in endpoints:
            resp = client.get(ep)
            assert resp.status_code == 403, f"{ep} returned {resp.status_code}"

        # 3. Authenticated admin -> 200 + no absolute paths, tokens, secrets, or user content
        admin_user = User(
            user_id="diag-admin-1",
            username="diagadmin",
            email="diagadmin@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        app.dependency_overrides[get_current_user] = lambda: admin_user
        for ep in endpoints:
            resp = client.get(ep)
            assert resp.status_code == 200, f"{ep} returned {resp.status_code}"
            _assert_no_sensitive_data(resp.json())
    finally:
        app.dependency_overrides.pop(get_current_user, None)
