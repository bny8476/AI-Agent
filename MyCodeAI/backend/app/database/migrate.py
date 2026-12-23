"""Alembic migration runner and CLI (upgrade | stamp | current)."""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text

from backend.app.config.settings import PROJECT_ROOT, get_settings
from backend.app.database.connection import Base
from backend.app.database.connection import engine as default_engine

ALEMBIC_INI_PATH = PROJECT_ROOT / "backend" / "alembic.ini"


def _make_config(target_engine: Engine | None = None) -> Config:
    cfg = Config(str(ALEMBIC_INI_PATH))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    if target_engine is not None:
        cfg.set_main_option("sqlalchemy.url", str(target_engine.url).replace("%", "%%"))
    return cfg


def legacy_prepare(target_engine: Engine) -> None:
    """Idempotently add legacy columns to pre-Alembic tables before baseline verification."""
    with target_engine.begin() as conn:
        existing_tables = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
        if "users" in existing_tables:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
            if "email" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(255)"))
            if "password_hash" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN password_hash TEXT DEFAULT '' NOT NULL"))
            if "role" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(32) DEFAULT 'user' NOT NULL"))
            if "token_version" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN token_version INTEGER DEFAULT 1 NOT NULL"))
            if "deletion_requested_at" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN deletion_requested_at DATETIME"))
            if "is_active" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT 1 NOT NULL"))
            if "created_at" not in cols:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN created_at DATETIME DEFAULT '2026-01-01T00:00:00Z' NOT NULL")
                )

        if "conversations" in existing_tables:
            conv_cols = {
                row[1] for row in conn.execute(text("PRAGMA table_info(conversations)")).fetchall()
            }
            if "pinned" not in conv_cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN pinned BOOLEAN DEFAULT 0 NOT NULL"))

        if "messages" in existing_tables:
            msg_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(messages)")).fetchall()}
            if "sources_json" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN sources_json TEXT"))
            if "rag_used" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN rag_used BOOLEAN"))
            if "web_search_used" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN web_search_used BOOLEAN"))
            if "rag_mode" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN rag_mode VARCHAR(32)"))
            if "rating" not in msg_cols:
                conn.execute(text("ALTER TABLE messages ADD COLUMN rating VARCHAR(16)"))


def _verify_baseline_schema(target_engine: Engine) -> None:
    """Verify an un-stamped existing DB has all baseline tables and columns."""
    from backend.app.database import models  # noqa: F401

    with target_engine.connect() as conn:
        existing_tables = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                raise RuntimeError(
                    f"Cannot stamp pre-Alembic database: missing table '{table_name}'."
                )
            db_cols = {
                r[1]
                for r in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            }
            for col in table.columns.keys():
                if col not in db_cols:
                    raise RuntimeError(
                        f"Cannot stamp pre-Alembic database: missing column '{table_name}.{col}'."
                    )


def _backup_sqlite_before_migrate(db_path: Path, *, keep: int | None = None) -> Path:
    backups_dir = PROJECT_ROOT / "data" / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backups_dir / f"pre-migrate-{ts}.db"

    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
        dst.commit()
        check = dst.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"Pre-migration backup failed integrity_check: {check}")
    finally:
        dst.close()
        src.close()

    keep_count = keep if keep is not None else get_settings().pre_migrate_backup_keep
    if keep_count >= 0:
        existing = sorted(
            backups_dir.glob("pre-migrate-*.db"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in existing[keep_count:]:
            old.unlink(missing_ok=True)

    return backup_path


logger = logging.getLogger(__name__)
_PG_MIGRATION_LOCK_ID = 8476001


def ensure_migrated(target_engine: Engine, *, auto_migrate: bool = True) -> None:
    """Ensure target_engine is at Alembic head, or stamp verified pre-Alembic DBs."""
    dialect_name = target_engine.dialect.name
    if dialect_name not in {"sqlite", "postgresql"}:
        raise ValueError(f"Unsupported database dialect: {dialect_name!r}")

    cfg = _make_config(target_engine)
    script = ScriptDirectory.from_config(cfg)
    head_rev = script.get_current_head()

    if dialect_name == "postgresql":
        with target_engine.connect() as conn:
            current_rev = MigrationContext.configure(conn).get_current_revision()

        if current_rev == head_rev:
            return

        if not auto_migrate:
            raise RuntimeError(
                f"Database schema is at revision {current_rev!r}, expected {head_rev!r}, "
                "and AUTO_MIGRATE is disabled. Run: python -m backend.app.database.migrate upgrade"
            )

        logger.info("Skipping SQLite pre-migrate backup for dialect=%s", dialect_name)
        with target_engine.begin() as conn:
            conn.execute(text(f"SELECT pg_advisory_lock({_PG_MIGRATION_LOCK_ID})"))
            try:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
            finally:
                conn.execute(text(f"SELECT pg_advisory_unlock({_PG_MIGRATION_LOCK_ID})"))
        return

    with target_engine.connect() as conn:
        existing_tables = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
        has_alembic = "alembic_version" in existing_tables
        current_rev = MigrationContext.configure(conn).get_current_revision() if has_alembic else None

    if current_rev == head_rev:
        return

    if not auto_migrate:
        raise RuntimeError(
            f"Database schema is at revision {current_rev!r}, expected {head_rev!r}, "
            "and AUTO_MIGRATE is disabled. Run: python -m backend.app.database.migrate upgrade"
        )

    db_file = target_engine.url.database
    if db_file and db_file != ":memory:" and Path(db_file).exists():
        try:
            _backup_sqlite_before_migrate(Path(db_file))
        except Exception as exc:
            raise RuntimeError(f"Refusing to migrate: pre-migration backup failed: {exc}") from exc

    if not has_alembic and len(existing_tables) > 0:
        legacy_prepare(target_engine)
        _verify_baseline_schema(target_engine)
        with target_engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.stamp(cfg, "0001_baseline")
        current_rev = "0001_baseline"

    if current_rev != head_rev:
        with target_engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MyCodeAI database migration CLI")
    parser.add_argument("action", choices=["upgrade", "stamp", "current"])
    parser.add_argument("--revision", default="head")
    args = parser.parse_args(argv)

    cfg = _make_config(default_engine)
    if args.action == "upgrade":
        ensure_migrated(default_engine, auto_migrate=True)
    elif args.action == "stamp":
        _verify_baseline_schema(default_engine)
        with default_engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.stamp(cfg, args.revision if args.revision != "head" else "0001_baseline")
    elif args.action == "current":
        with default_engine.connect() as conn:
            rev = MigrationContext.configure(conn).get_current_revision()
            print(rev or "<none>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
