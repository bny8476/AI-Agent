"""SQLite restore utility (checks app not running, exclusive lock, verifies integrity, keeps replaced copy)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import socket
import sqlite3
import sys

from alembic.config import Config
from alembic.script import ScriptDirectory

from backend.app.config.settings import PROJECT_ROOT, get_settings
from backend.app.database.connection import DEFAULT_DB_PATH


def _is_app_running(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _ensure_db_not_locked(target_db: Path) -> None:
    if not target_db.exists():
        return
    conn = sqlite3.connect(str(target_db), timeout=0.2)
    try:
        conn.execute("BEGIN EXCLUSIVE")
        conn.rollback()
    except sqlite3.OperationalError as exc:
        raise RuntimeError(f"Refusing to restore: target database is locked ({exc}).") from exc
    finally:
        conn.close()


def verify_sqlite_integrity(db_path: Path) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found: {db_path}")
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            raise RuntimeError(f"Corrupt backup database: {row}")
    except sqlite3.DatabaseError as exc:
        raise RuntimeError(f"Corrupt backup database: {exc}") from exc
    finally:
        conn.close()


def _verify_backup_revision_compatible(backup_db: Path) -> None:
    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    known_revs = {rev.revision for rev in ScriptDirectory.from_config(cfg).walk_revisions()}

    conn = sqlite3.connect(str(backup_db))
    try:
        has_alembic = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        ).fetchone()
        if not has_alembic:
            return
        rows = [r[0] for r in conn.execute("SELECT version_num FROM alembic_version").fetchall()]
        for rev in rows:
            if rev not in known_revs:
                raise RuntimeError(
                    f"Backup alembic revision {rev!r} is newer than this build's head."
                )
    finally:
        conn.close()


def run_restore(
    backup_db: Path,
    *,
    target_db: Path = DEFAULT_DB_PATH,
    check_running: bool = True,
) -> Path | None:
    if check_running:
        settings = get_settings()
        if _is_app_running(settings.backend_host, settings.backend_port):
            raise RuntimeError(
                f"Refusing to restore while app is running on {settings.backend_host}:{settings.backend_port}."
            )

    _ensure_db_not_locked(target_db)
    verify_sqlite_integrity(backup_db)
    _verify_backup_revision_compatible(backup_db)

    replaced_copy: Path | None = None
    if target_db.exists():
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        replaced_copy = target_db.with_name(f"{target_db.name}.pre-restore-{ts}")
        src_live = sqlite3.connect(str(target_db))
        dst_copy = sqlite3.connect(str(replaced_copy))
        try:
            src_live.backup(dst_copy)
            dst_copy.commit()
        finally:
            dst_copy.close()
            src_live.close()
        verify_sqlite_integrity(replaced_copy)

        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{target_db}{suffix}")
            if sidecar.exists():
                sidecar.unlink()

    target_db.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(backup_db))
    dst = sqlite3.connect(str(target_db))
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()

    verify_sqlite_integrity(target_db)
    return replaced_copy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MyCodeAI SQLite restore")
    parser.add_argument("backup_db", type=Path)
    parser.add_argument("--no-running-check", action="store_true")
    args = parser.parse_args(argv)

    replaced = run_restore(args.backup_db, check_running=not args.no_running_check)
    print(f"Restore completed. Previous DB copy: {replaced}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
