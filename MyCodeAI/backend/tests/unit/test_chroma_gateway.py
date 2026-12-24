"""Security and route-restriction tests for scripts/chroma_gateway.py."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from scripts import chroma_gateway as cg

DOC_UUID = "0ac27c18-7e28-4388-a865-6a86f4690d98"
CODE_UUID = "2375c12d-52c1-4227-9cb4-38fbb77930f4"
TEST_TOKEN = "test-chroma-gateway-token-32-chars-min"


@pytest.fixture(autouse=True)
def _set_token_and_state(monkeypatch):
    monkeypatch.setenv("CHROMA_AUTH_TOKEN", TEST_TOKEN)
    cg.app.state.gate = cg._BoundedAdmissionGate()
    yield


def _install_mock_upstream(monkeypatch, captured: list[dict] | None = None, *, exc: Exception | None = None):
    class MockClient:
        async def request(self, *, method: str, url: str, params=None, content=None, headers=None):
            if captured is not None:
                captured.append(
                    {
                        "method": method,
                        "url": url,
                        "params": dict(params) if params else {},
                        "content": content,
                        "headers": dict(headers) if headers else {},
                    }
                )
            if exc is not None:
                raise exc
            return httpx.Response(200, json={"ok": True})

        async def aclose(self):
            pass

    cg.app.state.client = MockClient()


@pytest.mark.asyncio
async def test_auth_missing_invalid_malformed_and_valid(monkeypatch) -> None:
    captured: list[dict] = []
    _install_mock_upstream(monkeypatch, captured)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cg.app), base_url="http://test") as client:
        assert (await client.get("/api/v2/heartbeat")).status_code == 401
        assert (await client.get("/api/v2/heartbeat", headers={"Authorization": "Basic abc"})).status_code == 401
        assert (await client.get("/api/v2/heartbeat", headers={"Authorization": "Bearer wrong"})).status_code == 401
        assert captured == []

        ok = await client.get(
            "/api/v2/heartbeat",
            headers={"Authorization": f"Bearer {TEST_TOKEN}", "Host": "evil.example", "Connection": "keep-alive"},
        )
        assert ok.status_code == 200
        assert len(captured) == 1
        assert "authorization" not in {k.lower() for k in captured[0]["headers"]}
        assert "host" not in {k.lower() for k in captured[0]["headers"]}
        assert "connection" not in {k.lower() for k in captured[0]["headers"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v2/heartbeat"),
        ("GET", "/api/v2/version"),
        ("GET", "/api/v2/pre-flight-checks"),
        ("GET", "/api/v2/tenants/default_tenant"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/rag_documents"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/rag_code"),
        ("GET", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}/count"),
        ("POST", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}/get"),
        ("POST", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}/query"),
        ("POST", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{CODE_UUID}/upsert"),
        ("POST", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{CODE_UUID}/delete"),
    ],
)
async def test_allowed_routes(monkeypatch, method: str, path: str) -> None:
    _install_mock_upstream(monkeypatch)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cg.app), base_url="http://test") as client:
        r = await client.request(method, path, headers={"Authorization": f"Bearer {TEST_TOKEN}"}, json={})
        assert r.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v2/tenants/default_tenant/databases/default_database/collections"),
        ("PUT", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}"),
        ("DELETE", f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}"),
        ("POST", "/api/v2/tenants"),
        ("POST", "/api/v2/tenants/default_tenant/databases"),
        ("GET", "/api/v1/heartbeat"),
        ("GET", "/api/v2/unknown"),
        ("POST", "/api/v2/heartbeat"),
        ("GET", "/api/v2/tenants/other_tenant"),
        ("GET", "/api/v2/tenants/default_tenant/databases/other_db"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/00000000-0000-0000-0000-000000000000/count"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/rag_documents%2f..%2fother"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/rag_documents%5cother"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections//rag_documents"),
        ("GET", "/api/v2/tenants/default_tenant/databases/default_database/collections/rag_documents%ZZ"),
    ],
)
async def test_denied_routes_and_path_attacks(monkeypatch, method: str, path: str) -> None:
    captured: list[dict] = []
    _install_mock_upstream(monkeypatch, captured)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cg.app), base_url="http://test") as client:
        r = await client.request(method, path, headers={"Authorization": f"Bearer {TEST_TOKEN}"})
        assert r.status_code in {403, 404, 405}
        assert captured == []


@pytest.mark.asyncio
async def test_oversized_body_returns_413_and_timeout_releases_capacity(monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    _install_mock_upstream(monkeypatch, exc=httpx.TimeoutException("boom"))

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cg.app), base_url="http://test") as client:
        big = b"x" * (cg.MAX_BODY_BYTES + 1)
        r_big = await client.post(
            f"/api/v2/tenants/default_tenant/databases/default_database/collections/{DOC_UUID}/query",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            content=big,
        )
        assert r_big.status_code == 413

        r_to = await client.get("/api/v2/heartbeat", headers={"Authorization": f"Bearer {TEST_TOKEN}"})
        assert r_to.status_code == 504
        assert cg.app.state.gate.active == 0

    assert TEST_TOKEN not in caplog.text


@pytest.mark.asyncio
async def test_cancellation_releases_capacity(monkeypatch) -> None:
    gate = cg._BoundedAdmissionGate(max_active=1, max_waiting=1)
    cg.app.state.gate = gate

    class SlowClient:
        async def request(self, **kwargs):
            await asyncio.sleep(5)
            return httpx.Response(200, json={"ok": True})

    cg.app.state.client = SlowClient()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=cg.app), base_url="http://test") as client:
        task = asyncio.create_task(
            client.get("/api/v2/heartbeat", headers={"Authorization": f"Bearer {TEST_TOKEN}"})
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert gate.active == 0
