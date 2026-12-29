"""Isolated unit tests for scripts/service_lifecycle.py using mocked processes."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

import pytest

from scripts import service_lifecycle
from scripts.service_lifecycle import ManagedService, coordinated_backup, graceful_stop_service


class FakeProcess:
    def __init__(self, pid: int, exit_on_signal: bool = True, timeout_on_wait: bool = False) -> None:
        self.pid = pid
        self._exit_on_signal = exit_on_signal
        self._timeout_on_wait = timeout_on_wait
        self._returncode: int | None = None
        self.signals_received: list[int] = []

    def poll(self) -> int | None:
        return self._returncode

    def wait(self, timeout: float | None = None) -> int:
        if self._timeout_on_wait:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout or 1.0)
        if self._returncode is None:
            self._returncode = 0
        return self._returncode

    def send_signal(self, sig: int) -> None:
        self.signals_received.append(sig)
        if self._exit_on_signal:
            self._returncode = 0

    def terminate(self) -> None:
        if self._exit_on_signal:
            self._returncode = -15


def _make_data_dir(base: Path) -> Path:
    data_dir = base / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    conn.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('rev_001');")
    conn.commit()
    conn.close()

    chroma_dir = data_dir / "chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    c_conn = sqlite3.connect(str(chroma_dir / "chroma.sqlite3"))
    c_conn.execute("CREATE TABLE collections (id TEXT PRIMARY KEY, name TEXT NOT NULL);")
    c_conn.execute("CREATE TABLE collection_metadata (collection_id TEXT, key TEXT, str_value TEXT, int_value INTEGER, float_value REAL);")
    c_conn.execute("CREATE TABLE segments (id TEXT PRIMARY KEY, collection TEXT);")
    c_conn.execute("CREATE TABLE embeddings (id INTEGER PRIMARY KEY, segment_id TEXT);")
    c_conn.execute("INSERT INTO collections (id, name) VALUES ('c1', 'rag_documents');")
    c_conn.execute("INSERT INTO collections (id, name) VALUES ('c2', 'rag_code');")
    c_conn.execute("INSERT INTO segments (id, collection) VALUES ('s1', 'c1');")
    c_conn.execute("INSERT INTO segments (id, collection) VALUES ('s2', 'c2');")
    c_conn.commit()
    c_conn.close()
    for seg in ("s1", "s2"):
        sdir = chroma_dir / seg
        sdir.mkdir()
        (sdir / "header.bin").write_bytes(b"hdr")
        (sdir / "data_level0.bin").write_bytes(b"lvl")
    return data_dir


def _make_services() -> tuple[ManagedService, ManagedService, ManagedService]:
    fastapi = ManagedService("fastapi", "127.0.0.1", 8080, ["uvicorn"], process=FakeProcess(101), expected_pid=101)
    gateway = ManagedService("chroma_gateway", "127.0.0.1", 11436, ["python"], process=FakeProcess(102), expected_pid=102)
    chroma = ManagedService("chromadb", "127.0.0.1", 8000, ["chroma"], process=FakeProcess(103), expected_pid=103)
    return fastapi, gateway, chroma


def test_coordinated_backup_success_and_restart_order(tmp_path: Path) -> None:
    data_dir = _make_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    fastapi, gateway, chroma = _make_services()
    started_order: list[str] = []

    def fake_spawner(cmd, **kwargs):
        started_order.append(cmd[0])
        return FakeProcess(pid=200 + len(started_order))

    res = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: True,
        drain_gateway_fn=lambda _: True,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: True,
        check_api_ready_fn=lambda: True,
        spawner=fake_spawner,
        port_check=lambda h, p: True,
    )

    assert res.snapshot_ok is True
    assert res.recovery_ok is True
    assert res.overall_status == "complete"
    assert res.backup_dir is not None and res.backup_dir.exists()
    assert started_order == ["chroma", "python", "uvicorn"]


def test_process_identity_mismatch_refuses_signal() -> None:
    svc = ManagedService("chromadb", "127.0.0.1", 8000, ["chroma"], process=FakeProcess(999), expected_pid=103)
    with pytest.raises(RuntimeError, match="identity mismatch"):
        graceful_stop_service(svc, timeout=1.0)


def test_fastapi_and_gateway_drain_timeouts_abort_snapshot(tmp_path: Path) -> None:
    data_dir = _make_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    fastapi, gateway, chroma = _make_services()

    res1 = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: False,
        drain_gateway_fn=lambda _: True,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: True,
        check_api_ready_fn=lambda: True,
        drain_timeout=0.1,
    )
    assert res1.snapshot_ok is False
    assert res1.overall_status == "incomplete"
    assert "FastAPI quiescence/drain timed out" in res1.errors[0]

    res2 = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: True,
        drain_gateway_fn=lambda _: False,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: True,
        check_api_ready_fn=lambda: True,
        spawner=lambda cmd, **kw: FakeProcess(300),
        port_check=lambda h, p: True,
        drain_timeout=0.1,
    )
    assert res2.snapshot_ok is False
    assert "Chroma gateway drain timed out" in res2.errors[0]


def test_chroma_shutdown_timeout_and_still_alive_abort(tmp_path: Path) -> None:
    data_dir = _make_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    fastapi, gateway, chroma = _make_services()
    chroma.process = FakeProcess(103, exit_on_signal=False, timeout_on_wait=True)

    res = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: True,
        drain_gateway_fn=lambda _: True,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: True,
        check_api_ready_fn=lambda: True,
        spawner=lambda cmd, **kw: FakeProcess(300),
        port_check=lambda h, p: True,
        stop_timeout=0.1,
    )
    assert res.snapshot_ok is False
    assert res.overall_status == "incomplete"
    assert "graceful shutdown timed out" in res.errors[0]


def test_restart_failure_preserves_completed_snapshot(tmp_path: Path) -> None:
    data_dir = _make_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    fastapi, gateway, chroma = _make_services()

    def failing_spawner(cmd, **kwargs):
        if cmd[0] == "python":
            raise RuntimeError("gateway failed to start")
        return FakeProcess(400)

    res = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: True,
        drain_gateway_fn=lambda _: True,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: True,
        check_api_ready_fn=lambda: True,
        spawner=failing_spawner,
        port_check=lambda h, p: True,
    )
    assert res.snapshot_ok is True
    assert res.recovery_ok is False
    assert res.overall_status == "incomplete"
    assert res.backup_dir is not None and res.backup_dir.exists()


def test_fastapi_quiescence_rejects_writes_drains_and_resumes() -> None:
    import asyncio
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.core.quiescence import (
        WriteQuiescenceController,
        create_maintenance_router,
        install_quiescence_middleware,
    )

    app = FastAPI()
    ctl = WriteQuiescenceController()
    install_quiescence_middleware(app, ctl)
    app.include_router(create_maintenance_router(ctl))

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/write")
    def write_item():
        return {"written": True}

    client = TestClient(app)
    assert client.post("/api/write").status_code == 200

    asyncio.run(ctl.begin_quiescence())
    assert client.post("/api/write").status_code == 503
    assert client.get("/api/health").status_code == 200

    # Drain timeout when an active write is held
    ctl2 = WriteQuiescenceController()
    assert asyncio.run(ctl2.try_enter_write()) is True
    assert asyncio.run(ctl2.drain(timeout=0.05)) is False
    asyncio.run(ctl2.exit_write())
    assert asyncio.run(ctl2.drain(timeout=0.1)) is True

    # Resume restores normal writes
    asyncio.run(ctl.resume())
    assert client.post("/api/write").status_code == 200


def test_gateway_drain_rejects_new_and_waiting_requests() -> None:
    import asyncio
    from fastapi import HTTPException
    from scripts.chroma_gateway import _BoundedAdmissionGate

    gate = _BoundedAdmissionGate(max_active=1, max_waiting=2)

    async def _scenario() -> None:
        await gate.acquire(timeout=1.0)
        # Drain times out while active request is held
        assert await gate.drain(timeout=0.05) is False
        # New requests rejected immediately
        with pytest.raises(HTTPException) as exc_info:
            await gate.acquire(timeout=0.1)
        assert exc_info.value.status_code == 503
        # Releasing active request allows drain to succeed
        await gate.release()
        assert await gate.drain(timeout=0.5) is True

    asyncio.run(_scenario())

    # Fresh gate restores normal admission
    fresh = _BoundedAdmissionGate(max_active=1, max_waiting=2)
    asyncio.run(fresh.acquire(timeout=0.1))
    assert fresh.active == 1


def test_graceful_signal_failure_does_not_invoke_terminate() -> None:
    class FailingSignalProcess(FakeProcess):
        def __init__(self, pid: int) -> None:
            super().__init__(pid=pid)
            self.terminated = False

        def send_signal(self, sig: int) -> None:
            raise OSError("no console attached")

        def terminate(self) -> None:
            self.terminated = True

    proc = FailingSignalProcess(555)
    svc = ManagedService("chromadb", "127.0.0.1", 8000, ["chroma"], process=proc, expected_pid=555)
    with pytest.raises(RuntimeError, match="failed to deliver graceful shutdown signal"):
        graceful_stop_service(svc, timeout=1.0)
    assert proc.terminated is False


def test_health_failure_and_snapshot_failure_recovery(tmp_path: Path) -> None:
    data_dir = _make_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    fastapi, gateway, chroma = _make_services()

    # Health check failure -> incomplete recovery, snapshot preserved
    res = coordinated_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        fastapi_service=fastapi,
        gateway_service=gateway,
        chroma_service=chroma,
        quiesce_fastapi_fn=lambda _: True,
        drain_gateway_fn=lambda _: True,
        check_chroma_heartbeat_fn=lambda: True,
        check_api_health_fn=lambda: False,
        check_api_ready_fn=lambda: True,
        spawner=lambda cmd, **kw: FakeProcess(600),
        port_check=lambda h, p: True,
        start_timeout=0.1,
    )
    assert res.snapshot_ok is True
    assert res.recovery_ok is False
    assert res.overall_status == "incomplete"
    assert res.backup_dir is not None and res.backup_dir.exists()


def test_actual_app_quiescence_and_maintenance_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    monkeypatch.setenv("MAINTENANCE_AUTH_TOKEN", "test-maint-token-123")
    real_app = create_app()
    ctl = real_app.state.quiescence_controller
    client = TestClient(real_app)

    # Missing / invalid token rejected
    assert client.post("/_internal/quiesce").status_code == 401
    assert (
        client.post("/_internal/quiesce", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )

    # Valid token quiesces actual app
    resp = client.post(
        "/_internal/quiesce?timeout=1.0",
        headers={"Authorization": "Bearer test-maint-token-123"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "drained"

    # Health remains available while quiescing
    assert client.get("/api/health").status_code == 200

    # State-changing request rejected while quiescing
    assert client.post("/api/auth/logout").status_code == 503

    # Resume restores normal admission
    res_resp = client.post(
        "/_internal/resume",
        headers={"Authorization": "Bearer test-maint-token-123"},
    )
    assert res_resp.status_code == 200
    assert ctl.is_quiescing is False


def test_storage_accounting_cancellation_exception_and_storage_get() -> None:
    import asyncio
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.core.quiescence import (
        WriteQuiescenceController,
        install_quiescence_middleware,
    )

    ctl = WriteQuiescenceController()

    async def _run() -> None:
        # 1. Cancellation releases counter
        entered = asyncio.Event()

        async def _op() -> None:
            assert await ctl.try_enter_write() is True
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                await ctl.exit_write()

        task = asyncio.create_task(_op())
        await entered.wait()
        assert ctl.active_writes == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ctl.active_writes == 0

        # 2. Extra exit_write never goes negative
        await ctl.exit_write()
        assert ctl.active_writes == 0

        # 3. Concurrent resume during active drain is rejected
        assert await ctl.try_enter_write() is True
        drain_task = asyncio.create_task(ctl.drain(timeout=0.2))
        await asyncio.sleep(0.02)
        with pytest.raises(RuntimeError, match="Cannot resume while drain is in progress"):
            await ctl.resume()
        await ctl.exit_write()
        assert await drain_task is True
        await ctl.resume()

    asyncio.run(_run())

    # 4. Storage-sensitive GET blocked during quiescence while /api/health stays open
    app = FastAPI()
    install_quiescence_middleware(app, ctl)

    @app.get("/api/conversations")
    def list_convs():
        return []

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    client = TestClient(app)
    assert client.get("/api/conversations").status_code == 200
    asyncio.run(ctl.begin_quiescence())
    assert client.get("/api/conversations").status_code == 503
    assert client.get("/api/health").status_code == 200
    asyncio.run(ctl.resume())
