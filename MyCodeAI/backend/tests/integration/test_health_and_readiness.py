from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.api.routes.health import reset_readiness_cache
from backend.app.main import app


def test_liveness_returns_200_without_auth_or_external_calls():
    client = TestClient(app, base_url="http://localhost")
    with patch("backend.app.api.routes.health._check_db_sync", side_effect=AssertionError("should not call DB")):
        res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_readiness_healthy_and_degraded_and_cached():
    reset_readiness_cache()
    client = TestClient(app, base_url="http://localhost")

    mock_resp = MagicMock(status_code=200)
    mock_http = MagicMock()
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=False)
    mock_http.get = AsyncMock(return_value=mock_resp)

    with (
        patch("backend.app.api.routes.health._check_chroma_sync", return_value=True),
        patch("backend.app.api.routes.health.httpx.AsyncClient", return_value=mock_http) as client_cls,
    ):
        r1 = client.get("/api/ready")
        r2 = client.get("/api/ready")
    assert r1.status_code == 200
    assert r1.json() == {"status": "ready", "degraded": False}
    assert r2.status_code == 200
    assert r2.json() == {"status": "ready", "degraded": False}
    assert client_cls.call_count == 1  # cached for TTL

    # Ollama unreachable -> 200 with degraded=True
    reset_readiness_cache()
    with (
        patch("backend.app.api.routes.health._check_chroma_sync", return_value=True),
        patch("backend.app.api.routes.health.httpx.AsyncClient", side_effect=OSError("connection refused")),
    ):
        r_deg = client.get("/api/ready")
    assert r_deg.status_code == 200
    assert r_deg.json() == {"status": "ready", "degraded": True}


def test_readiness_returns_503_on_db_or_chroma_failure():
    reset_readiness_cache()
    client = TestClient(app, base_url="http://localhost")

    with patch("backend.app.api.routes.health._check_db_sync", side_effect=RuntimeError("db down")):
        r_db = client.get("/api/ready")
    assert r_db.status_code == 503
    assert r_db.json() == {"status": "not_ready"}

    with (
        patch("backend.app.api.routes.health._check_db_sync", return_value=True),
        patch("backend.app.api.routes.health._check_chroma_sync", side_effect=RuntimeError("chroma down")),
    ):
        r_chroma = client.get("/api/ready")
    assert r_chroma.status_code == 503
    assert r_chroma.json() == {"status": "not_ready"}
