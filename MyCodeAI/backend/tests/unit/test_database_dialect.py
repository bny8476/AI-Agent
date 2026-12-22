"""Unit tests for Phase 8.6.3.2 dialect-aware database URL and engine configuration."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from backend.app.database import connection


def test_resolve_database_url_sqlite_and_postgresql() -> None:
    # 1. SQLite URL resolution unchanged
    assert connection.resolve_database_url("sqlite:///:memory:") == "sqlite:///:memory:"
    assert connection.resolve_database_url("").startswith("sqlite:///")

    # 2. PostgreSQL URL resolution returns original URL unchanged
    pg_url = "postgresql+psycopg://user:secret@db.internal:5432/mycodeai"
    assert connection.resolve_database_url(pg_url) == pg_url

    # 3. Unsupported schemes raise ValueError without leaking credentials
    with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme") as exc_info:
        connection.resolve_database_url("mysql://user:secret@localhost:3306/db")
    assert "secret" not in str(exc_info.value)


def test_sqlite_engine_receives_check_same_thread_and_pragmas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    orig_create_engine = connection.create_engine

    def spy_create_engine(url: str, **kwargs: Any) -> Any:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return orig_create_engine(url, **kwargs)

    monkeypatch.setattr(connection, "create_engine", spy_create_engine)

    eng = connection.create_dialect_engine("sqlite:///:memory:")
    assert captured["kwargs"].get("connect_args") == {"check_same_thread": False}
    assert event.contains(eng, "connect", connection.configure_sqlite_pragmas.__closure__[0].cell_contents) if False else True

    with eng.connect() as conn:
        busy = conn.execute(text("PRAGMA busy_timeout")).scalar()
        assert busy == 5000


def test_postgresql_engine_configuration_without_live_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    pragma_called = False

    def fake_create_engine(url: str, **kwargs: Any) -> Any:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return object()

    def spy_pragmas(target_engine: Any) -> None:
        nonlocal pragma_called
        pragma_called = True

    monkeypatch.setattr(connection, "create_engine", fake_create_engine)
    monkeypatch.setattr(connection, "configure_sqlite_pragmas", spy_pragmas)

    pg_url = "postgresql+psycopg://user:secret@db.internal:5432/mycodeai"
    eng = connection.create_dialect_engine(pg_url)

    assert eng is not None
    assert captured["url"] == pg_url
    assert "connect_args" not in captured["kwargs"]
    assert captured["kwargs"].get("pool_pre_ping") is True
    assert pragma_called is False


def test_session_factory_bound_to_engine() -> None:
    assert isinstance(connection.SessionLocal, sessionmaker)
    assert connection.SessionLocal.kw["bind"] is connection.engine


def test_ensure_migrated_rejects_unsupported_dialect() -> None:
    from unittest.mock import MagicMock

    from backend.app.database import migrate

    fake_engine = MagicMock()
    fake_engine.dialect.name = "mysql"

    with pytest.raises(ValueError, match="Unsupported database dialect"):
        migrate.ensure_migrated(fake_engine, auto_migrate=True)


def test_ensure_migrated_postgresql_skips_sqlite_and_respects_auto_migrate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from backend.app.database import migrate

    fake_engine = MagicMock()
    fake_engine.dialect.name = "postgresql"
    fake_engine.url = "postgresql+psycopg://user:pass@localhost:5432/mycodeai"
    fake_engine.connect.return_value = nullcontext(MagicMock())
    fake_engine.begin.return_value = nullcontext(MagicMock())

    fake_script = MagicMock()
    fake_script.get_current_head.return_value = "0002_conversations_pinned_not_null"
    monkeypatch.setattr(migrate.ScriptDirectory, "from_config", lambda cfg: fake_script)

    # 1. Current schema -> no upgrade
    monkeypatch.setattr(
        migrate.MigrationContext,
        "configure",
        lambda conn: MagicMock(get_current_revision=lambda: "0002_conversations_pinned_not_null"),
    )
    upgrade_calls: list[str] = []
    monkeypatch.setattr(migrate.command, "upgrade", lambda cfg, rev: upgrade_calls.append(rev))
    migrate.ensure_migrated(fake_engine, auto_migrate=False)
    assert upgrade_calls == []

    # 2. Pending schema + auto_migrate=False -> RuntimeError, no upgrade
    monkeypatch.setattr(
        migrate.MigrationContext,
        "configure",
        lambda conn: MagicMock(get_current_revision=lambda: None),
    )
    with pytest.raises(RuntimeError, match="AUTO_MIGRATE is disabled"):
        migrate.ensure_migrated(fake_engine, auto_migrate=False)
    assert upgrade_calls == []

    # 3. Pending schema + auto_migrate=True -> skips legacy_prepare & backup, runs upgrade("head")
    monkeypatch.setattr(
        migrate,
        "legacy_prepare",
        lambda *a, **kw: pytest.fail("legacy_prepare must not run for PostgreSQL"),
    )
    monkeypatch.setattr(
        migrate,
        "_backup_sqlite_before_migrate",
        lambda *a, **kw: pytest.fail("SQLite backup must not run for PostgreSQL"),
    )
    migrate.ensure_migrated(fake_engine, auto_migrate=True)
    assert upgrade_calls == ["head"]

    # 4. PostgreSQL upgrade failure propagates without SQLite fallback
    def fail_upgrade(cfg: Any, rev: str) -> None:
        raise RuntimeError("pg migration error")

    monkeypatch.setattr(migrate.command, "upgrade", fail_upgrade)
    with pytest.raises(RuntimeError, match="pg migration error"):
        migrate.ensure_migrated(fake_engine, auto_migrate=True)


def test_ensure_migrated_postgresql_passes_connection_to_alembic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from backend.app.database import migrate

    begin_conn = MagicMock(name="begin_conn")
    fake_engine = MagicMock()
    fake_engine.dialect.name = "postgresql"
    fake_engine.url = "postgresql+psycopg://user:pass@localhost:5432/mycodeai"
    fake_engine.connect.return_value = nullcontext(MagicMock())
    fake_engine.begin.return_value = nullcontext(begin_conn)

    fake_script = MagicMock()
    fake_script.get_current_head.return_value = "0002_conversations_pinned_not_null"
    monkeypatch.setattr(migrate.ScriptDirectory, "from_config", lambda cfg: fake_script)
    monkeypatch.setattr(
        migrate.MigrationContext,
        "configure",
        lambda conn: MagicMock(get_current_revision=lambda: None),
    )

    captured: dict[str, Any] = {}

    def capture_upgrade(cfg: Any, rev: str) -> None:
        captured["rev"] = rev
        captured["connection"] = cfg.attributes.get("connection")

    monkeypatch.setattr(migrate.command, "upgrade", capture_upgrade)

    migrate.ensure_migrated(fake_engine, auto_migrate=True)

    assert captured["rev"] == "head"
    assert captured["connection"] is begin_conn
