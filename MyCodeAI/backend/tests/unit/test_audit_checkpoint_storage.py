"""Unit tests for secure atomic checkpoint storage and file locking (Phase P.28.3)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.app.security.audit_checkpoint import create_audit_checkpoint_payload
from backend.app.security.audit_checkpoint_storage import (
    CheckpointConflictError,
    CheckpointFileLock,
    CheckpointLockTimeoutError,
    CheckpointPathError,
    CheckpointStorageError,
    StaleCheckpointError,
    read_audit_checkpoint,
    resolve_checkpoint_path,
    write_audit_checkpoint,
)

H1 = "a" * 64
H2 = "b" * 64
TS = "2027-01-02T11:55:00+00:00"


def test_path_validation(tmp_path):
    with pytest.raises(CheckpointPathError):
        resolve_checkpoint_path(tmp_path / ".." / "escape.json")
    p = resolve_checkpoint_path(tmp_path / "cp.json")
    assert p == (tmp_path / "cp.json").resolve()


def test_atomic_write_read_and_consistency(tmp_path):
    cp_path = tmp_path / "cp.json"
    cp10 = create_audit_checkpoint_payload(checkpoint_id="cp-10", chain_seq=10, record_hash=H1, created_at=TS)
    write_audit_checkpoint(cp10, checkpoint_path=cp_path)
    assert read_audit_checkpoint(cp_path) == cp10

    # Idempotent equal seq + equal hash
    write_audit_checkpoint(cp10, checkpoint_path=cp_path)

    # Stale write rejected
    cp9 = create_audit_checkpoint_payload(checkpoint_id="cp-9", chain_seq=9, record_hash=H1, created_at=TS)
    with pytest.raises(StaleCheckpointError):
        write_audit_checkpoint(cp9, checkpoint_path=cp_path)

    # Equal seq + different hash rejected
    cp10_bad = create_audit_checkpoint_payload(checkpoint_id="cp-10b", chain_seq=10, record_hash=H2, created_at=TS)
    with pytest.raises(CheckpointConflictError):
        write_audit_checkpoint(cp10_bad, checkpoint_path=cp_path)

    # Higher seq accepted
    cp11 = create_audit_checkpoint_payload(checkpoint_id="cp-11", chain_seq=11, record_hash=H2, created_at=TS)
    write_audit_checkpoint(cp11, checkpoint_path=cp_path)
    assert read_audit_checkpoint(cp_path) == cp11


def test_failure_before_replace_preserves_old_checkpoint(tmp_path, monkeypatch):
    cp_path = tmp_path / "cp.json"
    cp10 = create_audit_checkpoint_payload(checkpoint_id="cp-10", chain_seq=10, record_hash=H1, created_at=TS)
    write_audit_checkpoint(cp10, checkpoint_path=cp_path)
    before_bytes = cp_path.read_bytes()

    monkeypatch.setattr("os.replace", lambda src, dst: (_ for _ in ()).throw(OSError("replace failed")))
    cp11 = create_audit_checkpoint_payload(checkpoint_id="cp-11", chain_seq=11, record_hash=H2, created_at=TS)
    with pytest.raises(CheckpointStorageError):
        write_audit_checkpoint(cp11, checkpoint_path=cp_path)

    assert cp_path.read_bytes() == before_bytes
    assert list(tmp_path.glob("*.tmp")) == []


def test_lock_timeout_and_concurrent_writers(tmp_path):
    cp_path = tmp_path / "cp.json"
    lock_path = tmp_path / "cp.json.lock"
    with CheckpointFileLock(lock_path, timeout_s=1.0):
        cp10 = create_audit_checkpoint_payload(checkpoint_id="cp-10", chain_seq=10, record_hash=H1, created_at=TS)
        with pytest.raises(CheckpointLockTimeoutError):
            write_audit_checkpoint(cp10, checkpoint_path=cp_path, timeout_s=0.1)

    cp_hi = create_audit_checkpoint_payload(checkpoint_id="cp-20", chain_seq=20, record_hash=H2, created_at=TS)
    cp_lo = create_audit_checkpoint_payload(checkpoint_id="cp-15", chain_seq=15, record_hash=H1, created_at=TS)
    barrier = Barrier(2)

    def _run(cp):
        barrier.wait(timeout=5.0)
        try:
            write_audit_checkpoint(cp, checkpoint_path=cp_path, timeout_s=5.0)
            return "ok"
        except StaleCheckpointError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run, cp_hi)
        f2 = pool.submit(_run, cp_lo)
        results = {f1.result(timeout=10.0), f2.result(timeout=10.0)}
    assert "ok" in results
    assert read_audit_checkpoint(cp_path).chain_seq == 20
