"""Secure atomic checkpoint storage and cross-platform file locking (Phase P.28.3)."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Optional

from backend.app.security.audit_checkpoint import (
    AuditCheckpoint,
    CheckpointError,
    deserialize_audit_checkpoint,
    serialize_audit_checkpoint,
    validate_audit_checkpoint,
)

DEFAULT_CHECKPOINT_RELATIVE = Path("checkpoints") / "audit_checkpoint.json"


class CheckpointStorageError(CheckpointError):
    """Base error for checkpoint storage and locking."""


class CheckpointPathError(CheckpointStorageError):
    """Raised when the configured checkpoint path is invalid or unsafe."""


class CheckpointLockTimeoutError(CheckpointStorageError):
    """Raised when acquiring the exclusive checkpoint lock times out."""


class StaleCheckpointError(CheckpointStorageError):
    """Raised when an incoming checkpoint has a lower chain_seq than the stored one."""


class CheckpointConflictError(CheckpointStorageError):
    """Raised when an incoming checkpoint has equal chain_seq but a different record_hash."""


class CheckpointDurabilityError(CheckpointStorageError):
    """Raised when post-replacement durability synchronization fails."""


def resolve_checkpoint_path(configured_path: Optional[str | Path] = None) -> Path:
    """Resolve and validate the independent checkpoint file path."""
    raw = configured_path if configured_path is not None else os.getenv("MYCODEAI_AUDIT_CHECKPOINT_PATH")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        target = Path(__file__).resolve().parents[3] / DEFAULT_CHECKPOINT_RELATIVE
    else:
        p = Path(raw) if isinstance(raw, str) else raw
        if ".." in p.parts:
            raise CheckpointPathError("Checkpoint path must not contain '..' traversal segments.")
        target = p.resolve()

    if target.exists() and target.is_symlink():
        raise CheckpointPathError("Checkpoint path must not be a symlink.")
    if target.parent.exists() and target.parent.is_symlink():
        raise CheckpointPathError("Checkpoint parent directory must not be a symlink.")
    return target


def _apply_restrictive_permissions(path: Path, *, is_dir: bool = False) -> None:
    if os.name != "nt":
        try:
            os.chmod(path, 0o700 if is_dir else 0o600)
        except OSError:
            pass


class CheckpointFileLock:
    """Cross-platform exclusive file lock (msvcrt.locking on Windows, fcntl.flock on POSIX)."""

    def __init__(self, lock_path: Path, *, timeout_s: float = 10.0) -> None:
        self._lock_path = lock_path
        self._timeout_s = max(0.05, float(timeout_s))
        self._fd: Optional[int] = None

    def __enter__(self) -> "CheckpointFileLock":
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        _apply_restrictive_permissions(self._lock_path.parent, is_dir=True)
        fd = os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        _apply_restrictive_permissions(self._lock_path, is_dir=False)
        deadline = time.monotonic() + self._timeout_s
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                return self
            except OSError as exc:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise CheckpointLockTimeoutError("Timed out waiting for checkpoint lock.") from exc
                time.sleep(0.02)

    def __exit__(self, exc_type, exc, tb) -> None:
        fd = self._fd
        self._fd = None
        if fd is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                os.close(fd)


def read_audit_checkpoint(checkpoint_path: Optional[str | Path] = None) -> Optional[AuditCheckpoint]:
    """Read and validate the stored checkpoint, or return None if absent."""
    target = resolve_checkpoint_path(checkpoint_path)
    if not target.exists():
        return None
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise CheckpointStorageError("Failed to read checkpoint file.") from exc
    return deserialize_audit_checkpoint(raw)


def _fsync_dir_if_supported(directory: Path) -> None:
    if os.name == "nt":
        return
    try:
        dir_fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError as exc:
        raise CheckpointDurabilityError("Directory fsync failed after checkpoint replacement.") from exc


def write_audit_checkpoint(
    checkpoint: AuditCheckpoint,
    *,
    checkpoint_path: Optional[str | Path] = None,
    timeout_s: float = 10.0,
) -> Path:
    """Atomically persist a validated checkpoint with exclusive locking and stale-writer protection."""
    cp = validate_audit_checkpoint(checkpoint)
    target = resolve_checkpoint_path(checkpoint_path)
    lock_path = target.parent / f"{target.name}.lock"

    with CheckpointFileLock(lock_path, timeout_s=timeout_s):
        existing = read_audit_checkpoint(target)
        if existing is not None:
            if cp.chain_seq < existing.chain_seq:
                raise StaleCheckpointError("Incoming checkpoint chain_seq is older than stored checkpoint.")
            if cp.chain_seq == existing.chain_seq:
                if cp.record_hash != existing.record_hash:
                    raise CheckpointConflictError("Incoming checkpoint conflicts with stored hash at same chain_seq.")
                return target

        raw_bytes = serialize_audit_checkpoint(cp)
        tmp_path: Optional[Path] = None
        replaced = False
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(target.parent),
                prefix=".audit_cp_",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                _apply_restrictive_permissions(tmp_path, is_dir=False)
                tmp.write(raw_bytes)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(str(tmp_path), str(target))
            replaced = True
            _apply_restrictive_permissions(target, is_dir=False)
            _fsync_dir_if_supported(target.parent)
            return target
        except CheckpointDurabilityError:
            raise
        except OSError as exc:
            raise CheckpointStorageError("Failed to write or replace checkpoint file.") from exc
        finally:
            if not replaced and tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
