"""Lightweight, Windows-compatible local backup manager for MyCodeAI / Agentra.

Supports:
- ``backup``: Coordinated local snapshot of SQLite, ChromaDB, and workspaces.
- ``verify <backup_dir>``: Offline integrity verification against ``manifest.json``.
- ``list``: List existing backups (including incomplete staging directories).
- ``cleanup --keep N [--dry-run | --confirm]``: Retention cleanup (never deletes
  ``chroma_pre_server_*``, ``.staging_*``, or the last complete backup).

Uses Python 3.13+ standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import stat
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator

# Ensure repo root is importable when invoked as a script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.security.path_validator import PathValidator  # noqa: E402

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
REQUIRED_CHROMA_COLLECTIONS = ("rag_documents", "rag_code")

SECRET_PATTERNS = (".env", ".env.*", "*.key", "*.pem")
BUILD_CACHE_PATTERNS = (
    "node_modules",
    ".venv",
    ".venv*",
    "__pycache__",
    ".pytest_cache",
    "dist",
    ".git",
)


def default_backup_root() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "MyCodeAI_backups"
    return Path.home() / "MyCodeAI_backups"


_LOCK_STATE = threading.local()


@contextmanager
def _advisory_lock(lock_dir: Path, timeout: float = 10.0) -> Iterator[Path]:
    """Cross-process advisory lock using msvcrt (Windows) or fcntl (POSIX), with same-thread re-entrancy."""
    if _is_reparse_or_symlink(lock_dir):
        raise RuntimeError(f"Lock directory cannot be a symlink/reparse point: {lock_dir}")
    resolved_dir = lock_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    raw_lock_path = resolved_dir / ".backup_manager.lock"
    if raw_lock_path.exists() and _is_reparse_or_symlink(raw_lock_path):
        raise RuntimeError(f"Lockfile cannot be a symlink/reparse point: {raw_lock_path}")
    lock_path = raw_lock_path.resolve()

    held: dict[str, int] = getattr(_LOCK_STATE, "held", {})
    key = str(lock_path)
    if held.get(key, 0) > 0:
        held[key] += 1
        try:
            yield lock_path
        finally:
            held[key] -= 1
        return

    fh = lock_path.open("a+b")
    try:
        fh.seek(0)
        if lock_path.stat().st_size == 0:
            fh.write(b"\0")
            fh.flush()

        deadline = time.monotonic() + timeout
        acquired = False
        while True:
            try:
                fh.seek(0)
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Timed out after {timeout}s waiting for advisory lock: {lock_path}"
                    ) from exc
                time.sleep(0.05)

        held[key] = 1
        _LOCK_STATE.held = held
        try:
            yield lock_path
        finally:
            held[key] -= 1
            if held[key] <= 0:
                held.pop(key, None)
            if acquired:
                try:
                    fh.seek(0)
                    if sys.platform == "win32":
                        import msvcrt

                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
    finally:
        fh.close()


def generate_backup_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    suffix = uuid.uuid4().hex[:8]
    return f"{stamp}_{suffix}"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _classify_exclusion(name: str) -> str | None:
    for pattern in SECRET_PATTERNS:
        if fnmatch.fnmatch(name, pattern):
            return "secret"
    for pattern in BUILD_CACHE_PATTERNS:
        if fnmatch.fnmatch(name, pattern):
            return "build_or_cache"
    return None


def is_port_listening(host: str = "127.0.0.1", port: int = 8000, timeout: float = 0.5) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def default_quiescence_check(host: str = "127.0.0.1", port: int = 8000) -> bool:
    """Return True when ChromaDB is quiesced (not listening on the local port)."""
    return not is_port_listening(host=host, port=port)


def _sqlite_quick_check(db_path: Path) -> str:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        row = conn.execute("PRAGMA quick_check;").fetchone()
        return str(row[0]) if row else "unknown"
    finally:
        conn.close()


def _read_alembic_version(db_path: Path) -> str | None:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version';"
        ).fetchone()
        if not exists:
            return None
        row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1;").fetchone()
        return str(row[0]) if row else None
    finally:
        conn.close()


def _backup_sqlite(src_db: Path, dst_db: Path) -> dict[str, Any]:
    if not src_db.exists():
        raise FileNotFoundError(f"SQLite database not found: {src_db}")
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=5.0)
    dst_conn = sqlite3.connect(str(dst_db))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    quick_check = _sqlite_quick_check(dst_db)
    if quick_check.lower() != "ok":
        raise RuntimeError(f"SQLite quick_check failed: {quick_check}")

    return {
        "path": str(dst_db.name),
        "size_bytes": dst_db.stat().st_size,
        "sha256": _sha256_file(dst_db),
        "quick_check": quick_check,
        "alembic_version": _read_alembic_version(dst_db),
    }


def _inspect_chroma_sqlite(chroma_db: Path) -> tuple[list[dict[str, Any]], str]:
    quick_check = _sqlite_quick_check(chroma_db)
    if quick_check.lower() != "ok":
        raise RuntimeError(f"ChromaDB chroma.sqlite3 quick_check failed: {quick_check}")

    collections: list[dict[str, Any]] = []
    conn = sqlite3.connect(f"file:{chroma_db}?mode=ro", uri=True, timeout=5.0)
    try:
        required_tables = ("collections", "collection_metadata", "segments", "embeddings")
        for tbl in required_tables:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?;", (tbl,)
            ).fetchone()
            if not exists:
                raise RuntimeError(f"ChromaDB chroma.sqlite3 missing required table: {tbl}")

        for cid, cname in conn.execute("SELECT id, name FROM collections;"):
            if not cid or not isinstance(cid, str):
                raise RuntimeError(f"Malformed collection id in ChromaDB: {cid!r}")

            meta: dict[str, Any] = {}
            for k, s_val, i_val, f_val in conn.execute(
                "SELECT key, str_value, int_value, float_value "
                "FROM collection_metadata WHERE collection_id = ?;",
                (cid,),
            ):
                if k is None or not isinstance(k, str) or not k.strip():
                    raise RuntimeError(f"Malformed collection metadata key for collection {cname}")
                meta[k] = s_val if s_val is not None else (i_val if i_val is not None else f_val)

            seg_rows = conn.execute(
                "SELECT id FROM segments WHERE collection = ?;", (cid,)
            ).fetchall()
            segment_ids = [str(r[0]) for r in seg_rows if r and r[0]]

            row = conn.execute(
                "SELECT COUNT(*) FROM embeddings e "
                "JOIN segments s ON e.segment_id = s.id "
                "WHERE s.collection = ?;",
                (cid,),
            ).fetchone()
            count = int(row[0]) if row else 0

            collections.append(
                {
                    "id": str(cid),
                    "name": str(cname),
                    "count": count,
                    "metadata": meta,
                    "segment_ids": segment_ids,
                }
            )
    finally:
        conn.close()

    by_name = {c["name"]: c for c in collections}
    missing = [req for req in REQUIRED_CHROMA_COLLECTIONS if req not in by_name]
    if missing:
        raise RuntimeError(f"ChromaDB missing required collections: {', '.join(missing)}")

    for req in REQUIRED_CHROMA_COLLECTIONS:
        if not by_name[req]["segment_ids"]:
            raise RuntimeError(f"ChromaDB required collection '{req}' has no associated segments")

    return collections, quick_check


def _copy_chroma(
    src_chroma: Path,
    dst_chroma: Path,
    quiescence_check: Callable[[], bool],
) -> dict[str, Any]:
    if not src_chroma.exists():
        raise FileNotFoundError(f"ChromaDB directory not found: {src_chroma}")
    if not quiescence_check():
        raise RuntimeError(
            "ChromaDB appears to be running/unquiesced. Stop ChromaDB before backing up."
        )

    dst_chroma.mkdir(parents=True, exist_ok=True)
    copied_files: dict[str, dict[str, Any]] = {}
    for root, dirs, files in os.walk(src_chroma, followlinks=False):
        root_path = Path(root)
        dirs[:] = [d for d in dirs if not _is_reparse_or_symlink(root_path / d)]
        rel_root = root_path.relative_to(src_chroma)
        (dst_chroma / rel_root).mkdir(parents=True, exist_ok=True)
        for fname in files:
            src_file = root_path / fname
            if _is_reparse_or_symlink(src_file):
                continue
            dst_file = dst_chroma / rel_root / fname
            shutil.copy2(src_file, dst_file)
            rel_key = str((Path("chroma") / rel_root / fname).as_posix())
            copied_files[rel_key] = {
                "sha256": _sha256_file(dst_file),
                "size_bytes": dst_file.stat().st_size,
            }

    chroma_db = dst_chroma / "chroma.sqlite3"
    if not chroma_db.exists():
        raise RuntimeError("ChromaDB backup missing chroma.sqlite3")

    collections, quick_check = _inspect_chroma_sqlite(chroma_db)

    hnsw_validated_files = 0
    by_name = {c["name"]: c for c in collections}
    for req in REQUIRED_CHROMA_COLLECTIONS:
        col = by_name[req]
        matched_seg = False
        for seg_id in col["segment_ids"]:
            seg_dir = dst_chroma / seg_id
            header_file = seg_dir / "header.bin"
            level_file = seg_dir / "data_level0.bin"
            if (
                header_file.is_file()
                and level_file.is_file()
                and header_file.stat().st_size > 0
                and level_file.stat().st_size > 0
            ):
                matched_seg = True
                hnsw_validated_files += 2
                break
        if not matched_seg:
            raise RuntimeError(
                f"ChromaDB backup missing or empty HNSW segment files (header.bin / data_level0.bin) "
                f"for required collection '{req}'"
            )

    return {
        "file_count": len(copied_files),
        "files": copied_files,
        "chroma_sqlite_quick_check": quick_check,
        "collections": collections,
        "hnsw_segment_files": hnsw_validated_files,
    }


def _copy_workspaces(src_workspaces: Path, dst_workspaces: Path) -> dict[str, Any]:
    exclusions = {
        "secret": 0,
        "build_or_cache": 0,
        "reparse_or_symlink": 0,
        "unreadable": 0,
    }
    if not src_workspaces.exists():
        return {
            "present": False,
            "file_count": 0,
            "files": {},
            "exclusions": exclusions,
            "warnings": [],
        }

    validator = PathValidator(src_workspaces)
    dst_workspaces.mkdir(parents=True, exist_ok=True)
    copied_files: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    for root, dirs, files in os.walk(src_workspaces, followlinks=False):
        root_path = Path(root)
        kept_dirs: list[str] = []
        for d in dirs:
            d_path = root_path / d
            if _is_reparse_or_symlink(d_path):
                exclusions["reparse_or_symlink"] += 1
                continue
            reason = _classify_exclusion(d)
            if reason:
                exclusions[reason] += 1
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        rel_root = root_path.relative_to(src_workspaces)
        (dst_workspaces / rel_root).mkdir(parents=True, exist_ok=True)

        for fname in files:
            src_file = root_path / fname
            if _is_reparse_or_symlink(src_file):
                exclusions["reparse_or_symlink"] += 1
                continue
            reason = _classify_exclusion(fname)
            if reason:
                exclusions[reason] += 1
                continue

            rel_posix = (rel_root / fname).as_posix()
            validator.validate_file(rel_posix)
            dst_file = dst_workspaces / rel_root / fname

            try:
                pre_stat = src_file.stat()
                shutil.copy2(src_file, dst_file)
                post_stat = src_file.stat()
            except OSError as exc:
                exclusions["unreadable"] += 1
                warnings.append(f"Unreadable workspace file skipped: {rel_posix} ({exc.__class__.__name__})")
                if dst_file.exists():
                    dst_file.unlink(missing_ok=True)
                continue

            if (pre_stat.st_size, pre_stat.st_mtime_ns) != (post_stat.st_size, post_stat.st_mtime_ns):
                raise RuntimeError(f"Workspace file changed during backup: {rel_posix}")

            rel_key = str((Path("workspaces") / rel_root / fname).as_posix())
            copied_files[rel_key] = {
                "sha256": _sha256_file(dst_file),
                "size_bytes": dst_file.stat().st_size,
            }

    return {
        "present": True,
        "file_count": len(copied_files),
        "files": copied_files,
        "exclusions": exclusions,
        "warnings": warnings,
    }


def _estimate_dir_size(path: Path, exclude_workspaces: bool = False) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        root_path = Path(root)
        kept_dirs: list[str] = []
        for d in dirs:
            if _is_reparse_or_symlink(root_path / d):
                continue
            if exclude_workspaces and _classify_exclusion(d) is not None:
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for fname in files:
            fpath = root_path / fname
            if _is_reparse_or_symlink(fpath):
                continue
            if exclude_workspaces and _classify_exclusion(fname) is not None:
                continue
            try:
                total += fpath.stat().st_size
            except OSError:
                pass
    return total


def estimate_required_bytes(data_dir: Path) -> int:
    sqlite_bytes = _estimate_dir_size(data_dir / "mycodeai.db")
    chroma_bytes = _estimate_dir_size(data_dir / "chroma")
    workspace_bytes = _estimate_dir_size(data_dir / "workspaces", exclude_workspaces=True)
    payload_bytes = sqlite_bytes + chroma_bytes + workspace_bytes
    overhead_and_reserve = max(64 * 1024 * 1024, int(payload_bytes * 0.25))
    return payload_bytes + overhead_and_reserve


def run_backup(
    data_dir: Path,
    backup_root: Path | None = None,
    quiescence_check: Callable[[], bool] | None = None,
    backup_id: str | None = None,
) -> Path:
    backup_root = backup_root or default_backup_root()
    backup_root.mkdir(parents=True, exist_ok=True)
    quiescence_check = quiescence_check or default_quiescence_check

    with _advisory_lock(backup_root):
        return _run_backup_locked(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=quiescence_check,
            backup_id=backup_id,
        )


def _run_backup_locked(
    data_dir: Path,
    backup_root: Path,
    quiescence_check: Callable[[], bool],
    backup_id: str | None = None,
) -> Path:

    required_bytes = estimate_required_bytes(data_dir)
    free_bytes = shutil.disk_usage(backup_root).free
    if free_bytes < required_bytes:
        raise RuntimeError(
            f"Insufficient disk space in {backup_root}: "
            f"free={free_bytes}, required>={required_bytes}"
        )

    bid = backup_id or generate_backup_id()
    staging_dir = backup_root / f".staging_{bid}"
    final_dir = backup_root / f"backup_{bid}"

    if staging_dir.exists():
        raise FileExistsError(f"Staging directory already exists: {staging_dir}")
    if final_dir.exists():
        raise FileExistsError(f"Target backup directory already exists: {final_dir}")

    staging_dir.mkdir(parents=True, exist_ok=False)

    manifest: dict[str, Any] = {
        "schema_version": 2,
        "backup_id": bid,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "incomplete",
        "files": {},
    }
    manifest_path = staging_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    try:
        sqlite_info = _backup_sqlite(data_dir / "mycodeai.db", staging_dir / "mycodeai.db")
        chroma_info = _copy_chroma(data_dir / "chroma", staging_dir / "chroma", quiescence_check)
        workspaces_info = _copy_workspaces(data_dir / "workspaces", staging_dir / "workspaces")

        all_files: dict[str, dict[str, Any]] = {
            "mycodeai.db": {
                "sha256": sqlite_info["sha256"],
                "size_bytes": sqlite_info["size_bytes"],
            }
        }
        all_files.update(chroma_info["files"])
        all_files.update(workspaces_info["files"])

        warnings = workspaces_info["warnings"]
        manifest["status"] = "complete_with_warnings" if warnings else "complete"
        manifest["warnings"] = warnings
        manifest["sqlite"] = sqlite_info
        manifest["chroma"] = {
            "file_count": chroma_info["file_count"],
            "chroma_sqlite_quick_check": chroma_info["chroma_sqlite_quick_check"],
            "collections": chroma_info["collections"],
            "hnsw_segment_files": chroma_info["hnsw_segment_files"],
        }
        manifest["workspaces"] = {
            "present": workspaces_info["present"],
            "file_count": workspaces_info["file_count"],
            "exclusions": workspaces_info["exclusions"],
        }
        manifest["files"] = all_files

        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if final_dir.exists():
            raise FileExistsError(f"Target backup directory already exists: {final_dir}")
        os.replace(staging_dir, final_dir)
        return final_dir
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def _validate_manifest_relpath(rel_path: str) -> PurePosixPath:
    if not rel_path or "\\" in rel_path or rel_path.startswith("/") or ":" in rel_path:
        raise RuntimeError(f"Invalid or unsafe manifest path: {rel_path}")
    pure = PurePosixPath(rel_path)
    if pure.is_absolute() or ".." in pure.parts:
        raise RuntimeError(f"Path traversal detected in manifest: {rel_path}")
    return pure


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    with _advisory_lock(backup_dir.parent):
        return _verify_backup_locked(backup_dir)


def _verify_backup_locked(backup_dir: Path) -> dict[str, Any]:
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json not found in {backup_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("backup_id"):
        raise RuntimeError("Manifest missing backup_id")

    status = manifest.get("status")
    if status not in {"complete", "complete_with_warnings"}:
        raise RuntimeError(f"Backup status is not complete: {status}")

    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise RuntimeError("Manifest 'files' must be a non-empty mapping")
    if "manifest.json" in files:
        raise RuntimeError("manifest.json must not be listed in its own files map")

    seen_normalized: set[str] = set()
    verified_count = 0
    for rel_path, meta in files.items():
        pure = _validate_manifest_relpath(rel_path)
        norm = str(pure)
        if norm in seen_normalized:
            raise RuntimeError(f"Duplicate manifest path: {rel_path}")
        seen_normalized.add(norm)

        if not isinstance(meta, dict) or "sha256" not in meta or "size_bytes" not in meta:
            raise RuntimeError(f"Malformed file entry in manifest: {rel_path}")

        target = (backup_dir / norm).resolve()
        if not target.is_relative_to(backup_dir.resolve()):
            raise RuntimeError(f"Manifest path escapes backup directory: {rel_path}")
        if not target.exists():
            raise FileNotFoundError(f"Missing backed up file: {rel_path}")
        if target.stat().st_size != meta["size_bytes"]:
            raise RuntimeError(f"Size mismatch for {rel_path}")
        if _sha256_file(target) != meta["sha256"]:
            raise RuntimeError(f"SHA256 mismatch for {rel_path}")
        verified_count += 1

    if "mycodeai.db" not in seen_normalized or "chroma/chroma.sqlite3" not in seen_normalized:
        raise RuntimeError("Manifest missing required SQLite or ChromaDB entries")

    sqlite_check = _sqlite_quick_check(backup_dir / "mycodeai.db")
    if sqlite_check.lower() != "ok":
        raise RuntimeError(f"SQLite quick_check failed: {sqlite_check}")

    collections, chroma_check = _inspect_chroma_sqlite(backup_dir / "chroma" / "chroma.sqlite3")

    return {
        "backup_dir": str(backup_dir),
        "backup_id": manifest["backup_id"],
        "status": status,
        "verified_files": verified_count,
        "sqlite_quick_check": sqlite_check,
        "chroma_quick_check": chroma_check,
        "collections": [c["name"] for c in collections],
    }


def list_backups(backup_root: Path | None = None) -> list[dict[str, Any]]:
    backup_root = backup_root or default_backup_root()
    if not backup_root.exists():
        return []

    results: list[dict[str, Any]] = []
    for entry in sorted(backup_root.iterdir()):
        if not entry.is_dir():
            continue
        manifest_path = entry / "manifest.json"
        is_staging = entry.name.startswith(".staging_")
        status = "incomplete_staging" if is_staging else "unknown"
        created_at = None
        if manifest_path.exists():
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                raw_status = data.get("status", "unknown")
                status = "incomplete_staging" if is_staging else raw_status
                created_at = data.get("created_at_utc")
            except (OSError, json.JSONDecodeError):
                status = "corrupt_manifest"
        elif entry.name.startswith("chroma_pre_server_"):
            status = "legacy_preserved"
        results.append(
            {
                "name": entry.name,
                "path": str(entry),
                "status": status,
                "created_at_utc": created_at,
            }
        )
    return results


def cleanup_backups(
    keep: int,
    backup_root: Path | None = None,
    dry_run: bool = True,
    confirm: bool = False,
) -> dict[str, Any]:
    if keep < 1:
        raise ValueError("keep must be >= 1 to preserve at least one complete backup")
    backup_root = backup_root or default_backup_root()
    if not backup_root.exists():
        return {"deleted": [], "kept": [], "dry_run": dry_run}
    with _advisory_lock(backup_root):
        return _cleanup_backups_locked(
            keep=keep, backup_root=backup_root, dry_run=dry_run, confirm=confirm
        )


def _cleanup_backups_locked(
    keep: int,
    backup_root: Path,
    dry_run: bool = True,
    confirm: bool = False,
) -> dict[str, Any]:

    complete_backups: list[Path] = []
    for entry in sorted(backup_root.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith("chroma_pre_server_") or entry.name.startswith(".staging_"):
            continue
        manifest_path = entry / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("status") in {"complete", "complete_with_warnings"}:
            complete_backups.append(entry)

    to_keep = complete_backups[-keep:]
    to_delete = complete_backups[:-keep] if len(complete_backups) > keep else []

    deleted: list[str] = []
    if not dry_run:
        if not confirm:
            raise RuntimeError("Actual deletion requires --confirm")
        for target in to_delete:
            shutil.rmtree(target)
            deleted.append(str(target))
    else:
        deleted = [str(p) for p in to_delete]

    return {
        "dry_run": dry_run,
        "kept": [str(p) for p in to_keep],
        "deleted": deleted,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MyCodeAI Local Backup Manager")
    parser.add_argument(
        "--backup-root",
        type=Path,
        default=None,
        help="Override backup root directory (defaults to %%LOCALAPPDATA%%\\MyCodeAI_backups)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Create a new coordinated backup")
    p_backup.add_argument(
        "--data-dir",
        type=Path,
        default=_REPO_ROOT / "data",
        help="Path to MyCodeAI data directory",
    )

    p_verify = sub.add_parser("verify", help="Verify an existing backup directory")
    p_verify.add_argument("backup_dir", type=Path, help="Backup directory to verify")

    sub.add_parser("list", help="List available backups")

    p_cleanup = sub.add_parser("cleanup", help="Prune old complete backups")
    p_cleanup.add_argument("--keep", type=int, required=True, help="Number of complete backups to keep (>=1)")
    p_cleanup.add_argument("--dry-run", action="store_true", help="Show what would be deleted without deleting")
    p_cleanup.add_argument("--confirm", action="store_true", help="Confirm actual deletion")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "backup":
        result = run_backup(data_dir=args.data_dir, backup_root=args.backup_root)
        print(json.dumps({"status": "ok", "backup_dir": str(result)}, indent=2))
        return 0
    if args.command == "verify":
        result = verify_backup(args.backup_dir)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "list":
        print(json.dumps(list_backups(backup_root=args.backup_root), indent=2))
        return 0
    if args.command == "cleanup":
        dry_run = args.dry_run or not args.confirm
        result = cleanup_backups(
            keep=args.keep,
            backup_root=args.backup_root,
            dry_run=dry_run,
            confirm=args.confirm,
        )
        print(json.dumps(result, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())


RESTORE_STATES = (
    "NOT_STARTED",
    "STAGING_IN_PROGRESS",
    "STAGING_VERIFIED",
    "ORIGINAL_DATA_PRESERVED",
    "SQLITE_REPLACED",
    "CHROMA_DISPLACED",
    "CHROMA_REPLACED",
    "FINAL_VERIFICATION_PASSED",
    "ROLLBACK_IN_PROGRESS",
    "ROLLED_BACK",
    "RESTORE_COMPLETED",
    "RECOVERY_REQUIRED",
)


def _write_restore_state(
    state_path: Path,
    state: str,
    restore_id: str,
    backup_dir: Path,
    staging_dir: Path,
    rollback_dir: Path,
    detail: str = "",
) -> None:
    payload = {
        "schema_version": 1,
        "restore_id": restore_id,
        "state": state,
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "backup_dir": str(backup_dir),
        "staging_dir": str(staging_dir),
        "rollback_dir": str(rollback_dir),
        "detail": detail,
    }
    tmp_path = state_path.with_suffix(f".tmp_{uuid.uuid4().hex[:8]}")
    with tmp_path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, indent=2))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, state_path)


def _verify_recovery_material(rb_path: Path, expected_restore_id: str | None = None) -> bool:
    """Read-only integrity and identity check of SQLite and ChromaDB recovery material."""
    id_file = rb_path / ".restore_identity.json"
    if expected_restore_id is not None:
        if not id_file.is_file():
            return False
        try:
            id_data = json.loads(id_file.read_text(encoding="utf-8"))
            if id_data.get("restore_id") != expected_restore_id:
                return False
        except (OSError, json.JSONDecodeError):
            return False

    rb_db = rb_path / "mycodeai.db"
    if not rb_db.is_file() or rb_db.stat().st_size == 0:
        return False
    if expected_restore_id is not None and "original_sqlite_sha256" in id_data:
        if _sha256_file(rb_db) != id_data["original_sqlite_sha256"]:
            return False
    try:
        if _sqlite_quick_check(rb_db).lower() != "ok":
            return False
    except Exception:
        return False

    rb_chroma = rb_path / "chroma_displaced" if (rb_path / "chroma_displaced").is_dir() else rb_path / "chroma"
    rb_chroma_db = rb_chroma / "chroma.sqlite3"
    if not rb_chroma.is_dir() or not rb_chroma_db.is_file():
        return False
    if expected_restore_id is not None and "original_chroma_sqlite_sha256" in id_data:
        if _sha256_file(rb_chroma_db) != id_data["original_chroma_sqlite_sha256"]:
            return False
    try:
        collections, _ = _inspect_chroma_sqlite(rb_chroma_db)
        by_name = {c["name"]: c for c in collections}
        for req in REQUIRED_CHROMA_COLLECTIONS:
            if not any(
                (rb_chroma / sid / "header.bin").is_file()
                and (rb_chroma / sid / "header.bin").stat().st_size > 0
                and (rb_chroma / sid / "data_level0.bin").is_file()
                and (rb_chroma / sid / "data_level0.bin").stat().st_size > 0
                for sid in by_name[req]["segment_ids"]
            ):
                return False
    except Exception:
        return False
    return True


def inspect_restore_states(data_dir: Path) -> list[dict[str, Any]]:
    """Inspect persisted restore state files without modifying or deleting recovery material."""
    if not data_dir.exists():
        return []
    resolved_root = data_dir.resolve()
    results: list[dict[str, Any]] = []
    for entry in sorted(data_dir.glob(".restore_state_*.json")):
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
            if data.get("schema_version") != 1 or not data.get("restore_id"):
                raise ValueError("Invalid restore state schema")
            state = data.get("state", "UNKNOWN")
            if state not in RESTORE_STATES:
                raise ValueError(f"Unknown restore state: {state}")

            rb_raw = data.get("rollback_dir", "")
            st_raw = data.get("staging_dir", "")
            rb_path = Path(rb_raw).resolve() if rb_raw else None
            st_path = Path(st_raw).resolve() if st_raw else None
            if rb_path and not rb_path.is_relative_to(resolved_root):
                raise ValueError("Rollback path escapes data_dir")
            if st_path and not st_path.is_relative_to(resolved_root):
                raise ValueError("Staging path escapes data_dir")

            incomplete = state != "RESTORE_COMPLETED"
            rb_exists = rb_path.exists() if rb_path else False
            rb_valid = (
                _verify_recovery_material(rb_path, expected_restore_id=data.get("restore_id"))
                if (rb_exists and rb_path)
                else False
            )

            if state == "RESTORE_COMPLETED":
                if (data_dir / "mycodeai.db").is_file() and (data_dir / "chroma").is_dir():
                    classification = "RESTORE_COMPLETED"
                    recovery_required = False
                else:
                    classification = "AMBIGUOUS_FILESYSTEM_STATE"
                    recovery_required = True
                    incomplete = True
            elif state == "RECOVERY_REQUIRED":
                classification = "RECOVERY_REQUIRED"
                recovery_required = True
            elif state in {"SQLITE_REPLACED", "CHROMA_DISPLACED", "CHROMA_REPLACED", "ROLLBACK_IN_PROGRESS"}:
                if rb_valid:
                    classification = "RECOVERABLE_INCOMPLETE"
                    recovery_required = False
                else:
                    classification = "RECOVERY_REQUIRED"
                    recovery_required = True
            elif state in {"NOT_STARTED", "STAGING_IN_PROGRESS", "STAGING_VERIFIED", "ORIGINAL_DATA_PRESERVED", "FINAL_VERIFICATION_PASSED", "ROLLED_BACK"}:
                classification = "RECOVERABLE_INCOMPLETE"
                recovery_required = False
            else:
                classification = "AMBIGUOUS_FILESYSTEM_STATE"
                recovery_required = True

            results.append(
                {
                    "state_file": str(entry),
                    "restore_id": data.get("restore_id"),
                    "state": state,
                    "classification": classification,
                    "incomplete": incomplete,
                    "recovery_required": recovery_required,
                    "rollback_exists": rb_exists,
                    "rollback_valid": rb_valid,
                    "staging_exists": st_path.exists() if st_path else False,
                }
            )
        except (OSError, json.JSONDecodeError, KeyError, ValueError):
            results.append(
                {
                    "state_file": str(entry),
                    "restore_id": None,
                    "state": "CORRUPT_STATE",
                    "classification": "CORRUPT_STATE",
                    "incomplete": True,
                    "recovery_required": True,
                    "rollback_exists": False,
                    "rollback_valid": False,
                    "staging_exists": False,
                }
            )
    return results


def restore_backup(
    backup_dir: Path,
    data_dir: Path,
    quiescence_check: Callable[[], bool] | None = None,
    restore_id: str | None = None,
) -> dict[str, Any]:
    """Safely restore SQLite and ChromaDB from a verified backup with rollback."""
    with _advisory_lock(backup_dir.resolve().parent):
        return _restore_backup_locked(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=quiescence_check,
            restore_id=restore_id,
        )


def _restore_backup_locked(
    backup_dir: Path,
    data_dir: Path,
    quiescence_check: Callable[[], bool] | None = None,
    restore_id: str | None = None,
) -> dict[str, Any]:
    quiescence_check = quiescence_check or default_quiescence_check
    if not quiescence_check():
        raise RuntimeError("Services must be quiesced/stopped before restoring.")

    # 1. Strict pre-restore verification
    verified = verify_backup(backup_dir)
    if _is_reparse_or_symlink(data_dir):
        raise RuntimeError(f"Destination data_dir cannot be a symlink/reparse point: {data_dir}")
    data_dir.mkdir(parents=True, exist_ok=True)

    rid = restore_id or generate_backup_id()
    staging_dir = data_dir / f".restore_staging_{rid}"
    rollback_dir = data_dir / f".restore_rollback_{rid}"
    state_path = data_dir / f".restore_state_{rid}.json"

    for p in (staging_dir, rollback_dir, state_path):
        if p.exists():
            raise FileExistsError(f"Restore collision: {p} already exists")

    # 2. Disk-space check (staging + rollback + safety margin)
    backup_payload = _estimate_dir_size(backup_dir / "mycodeai.db") + _estimate_dir_size(
        backup_dir / "chroma"
    )
    existing_payload = _estimate_dir_size(data_dir / "mycodeai.db") + _estimate_dir_size(
        data_dir / "chroma"
    )
    required = (2 * backup_payload) + existing_payload + (64 * 1024 * 1024)
    free_bytes = shutil.disk_usage(data_dir).free
    if free_bytes < required:
        raise RuntimeError(
            f"Insufficient disk space in {data_dir}: free={free_bytes}, required>={required}"
        )

    _write_restore_state(state_path, "NOT_STARTED", rid, backup_dir, staging_dir, rollback_dir)
    sqlite_replaced = False
    chroma_replaced = False
    target_db = data_dir / "mycodeai.db"
    target_chroma = data_dir / "chroma"
    displaced_chroma = rollback_dir / "chroma_displaced"

    try:
        # 3. Stage & verify
        _write_restore_state(state_path, "STAGING_IN_PROGRESS", rid, backup_dir, staging_dir, rollback_dir)
        staging_dir.mkdir(parents=True, exist_ok=False)
        shutil.copy2(backup_dir / "mycodeai.db", staging_dir / "mycodeai.db")
        shutil.copytree(backup_dir / "chroma", staging_dir / "chroma")

        if _sqlite_quick_check(staging_dir / "mycodeai.db").lower() != "ok":
            raise RuntimeError("Staged SQLite failed PRAGMA quick_check")
        _inspect_chroma_sqlite(staging_dir / "chroma" / "chroma.sqlite3")
        _write_restore_state(state_path, "STAGING_VERIFIED", rid, backup_dir, staging_dir, rollback_dir)

        # 4. Preserve original data for rollback
        rollback_dir.mkdir(parents=True, exist_ok=False)
        orig_db_sha = None
        orig_chroma_sha = None
        if target_db.exists():
            shutil.copy2(target_db, rollback_dir / "mycodeai.db")
            orig_db_sha = _sha256_file(rollback_dir / "mycodeai.db")
        if target_chroma.exists():
            shutil.copytree(target_chroma, rollback_dir / "chroma")
            if (rollback_dir / "chroma" / "chroma.sqlite3").is_file():
                orig_chroma_sha = _sha256_file(rollback_dir / "chroma" / "chroma.sqlite3")
        (rollback_dir / ".restore_identity.json").write_text(
            json.dumps(
                {
                    "restore_id": rid,
                    "backup_id": verified["backup_id"],
                    "original_sqlite_sha256": orig_db_sha,
                    "original_chroma_sqlite_sha256": orig_chroma_sha,
                }
            ),
            encoding="utf-8",
        )
        _write_restore_state(state_path, "ORIGINAL_DATA_PRESERVED", rid, backup_dir, staging_dir, rollback_dir)

        # 5. Two-store replacement (move original Chroma out, never rmtree before install)
        os.replace(staging_dir / "mycodeai.db", target_db)
        sqlite_replaced = True
        _write_restore_state(state_path, "SQLITE_REPLACED", rid, backup_dir, staging_dir, rollback_dir)

        if target_chroma.exists():
            os.replace(target_chroma, displaced_chroma)
            _write_restore_state(state_path, "CHROMA_DISPLACED", rid, backup_dir, staging_dir, rollback_dir)
        os.replace(staging_dir / "chroma", target_chroma)
        chroma_replaced = True
        _write_restore_state(state_path, "CHROMA_REPLACED", rid, backup_dir, staging_dir, rollback_dir)

        # 6. Final destination verification
        if _sqlite_quick_check(target_db).lower() != "ok":
            raise RuntimeError("Restored SQLite failed PRAGMA quick_check")
        _inspect_chroma_sqlite(target_chroma / "chroma.sqlite3")
        _write_restore_state(state_path, "FINAL_VERIFICATION_PASSED", rid, backup_dir, staging_dir, rollback_dir)

        _write_restore_state(state_path, "RESTORE_COMPLETED", rid, backup_dir, staging_dir, rollback_dir)
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(rollback_dir, ignore_errors=True)
        return {
            "status": "restored",
            "restore_id": rid,
            "backup_id": verified["backup_id"],
            "data_dir": str(data_dir),
        }
    except Exception as exc:
        if sqlite_replaced or chroma_replaced or displaced_chroma.exists():
            _write_restore_state(state_path, "ROLLBACK_IN_PROGRESS", rid, backup_dir, staging_dir, rollback_dir, str(exc))
            rb_errors: list[str] = []
            if sqlite_replaced and (rollback_dir / "mycodeai.db").exists():
                try:
                    shutil.copy2(rollback_dir / "mycodeai.db", target_db)
                except Exception as rb_exc:
                    rb_errors.append(f"SQLite rollback failed: {rb_exc}")
            try:
                if displaced_chroma.exists() and not target_chroma.exists():
                    os.replace(displaced_chroma, target_chroma)
                elif chroma_replaced and (rollback_dir / "chroma").exists():
                    if target_chroma.exists():
                        shutil.rmtree(target_chroma)
                    shutil.copytree(rollback_dir / "chroma", target_chroma)
            except Exception as rb_exc:
                rb_errors.append(f"Chroma rollback failed: {rb_exc}")

            if rb_errors:
                combined_err = "; ".join(rb_errors)
                _write_restore_state(
                    state_path,
                    "RECOVERY_REQUIRED",
                    rid,
                    backup_dir,
                    staging_dir,
                    rollback_dir,
                    f"Restore failed ({exc}); {combined_err}",
                )
                raise RuntimeError(f"RECOVERY_REQUIRED: {combined_err}") from exc
            _write_restore_state(state_path, "ROLLED_BACK", rid, backup_dir, staging_dir, rollback_dir, str(exc))
        raise
