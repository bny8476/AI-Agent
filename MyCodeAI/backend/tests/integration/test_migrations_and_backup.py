import sqlite3
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text

from backend.app.database.connection import Base, configure_sqlite_pragmas
from backend.app.database.migrate import ensure_migrated
from backend.app.database.models import Conversation, Message, MessageBranch, User
from backend.scripts.backup import run_backup
from backend.scripts.restore import run_restore


def test_fresh_db_upgrades_to_head_and_is_idempotent(tmp_path: Path):
    db_file = tmp_path / "fresh.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    configure_sqlite_pragmas(eng)

    ensure_migrated(eng, auto_migrate=True)
    ensure_migrated(eng, auto_migrate=True)  # idempotent

    with eng.connect() as conn:
        rev = MigrationContext.configure(conn).get_current_revision()
        assert rev == "0002_conversations_pinned_not_null"
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == []
        jm = conn.execute(text("PRAGMA journal_mode")).fetchone()[0]
        bt = conn.execute(text("PRAGMA busy_timeout")).fetchone()[0]
        sync = conn.execute(text("PRAGMA synchronous")).fetchone()[0]
        assert str(jm).lower() == "wal"
        assert bt == 5000
        assert sync == 1  # NORMAL
    eng.dispose()


def test_pre_alembic_db_stamps_and_missing_column_fails(tmp_path: Path):
    db_file = tmp_path / "pre_alembic.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    ensure_migrated(eng, auto_migrate=True)
    with eng.connect() as conn:
        assert MigrationContext.configure(conn).get_current_revision() == "0002_conversations_pinned_not_null"
    eng.dispose()

    bad_db = tmp_path / "missing_col.db"
    with sqlite3.connect(str(bad_db)) as conn:
        conn.execute("CREATE TABLE users (user_id VARCHAR(64) PRIMARY KEY, username VARCHAR(128))")
    bad_eng = create_engine(f"sqlite:///{bad_db.as_posix()}")
    with pytest.raises(RuntimeError, match="missing"):
        ensure_migrated(bad_eng, auto_migrate=True)
    with bad_eng.connect() as conn:
        tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "alembic_version" not in tables
    bad_eng.dispose()


def test_backup_restore_roundtrip_and_corrupt_refusal(tmp_path: Path):
    db_file = tmp_path / "live.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    ensure_migrated(eng, auto_migrate=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (user_id, username, password_hash, role, is_active, token_version, created_at) "
                "VALUES ('u-bkp', 'bkpuser', 'hash', 'user', 1, 1, '2026-12-21T00:00:00Z')"
            )
        )
    eng.dispose()

    bkp_dir = run_backup(db_path=db_file, output_dir=tmp_path / "backups")
    bkp_db = bkp_dir / "mycodeai.db"
    assert bkp_db.exists()

    # Mutate live DB, then restore
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("DELETE FROM users WHERE user_id = 'u-bkp'")
        conn.commit()

    replaced = run_restore(bkp_db, target_db=db_file, check_running=False)
    assert replaced is not None and replaced.exists()
    with sqlite3.connect(str(db_file)) as conn:
        row = conn.execute("SELECT username FROM users WHERE user_id = 'u-bkp'").fetchone()
        assert row == ("bkpuser",)

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a sqlite database")
    with pytest.raises(RuntimeError, match="Corrupt backup database"):
        run_restore(corrupt, target_db=db_file, check_running=False)


def test_auto_migrate_false_and_backup_failure_refuse_migration(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "pending.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    with pytest.raises(RuntimeError, match="AUTO_MIGRATE is disabled"):
        ensure_migrated(eng, auto_migrate=False)

    monkeypatch.setattr(
        "backend.app.database.migrate._backup_sqlite_before_migrate",
        lambda _p: (_ for _ in ()).throw(OSError("disk full")),
    )
    with pytest.raises(RuntimeError, match="pre-migration backup failed"):
        ensure_migrated(eng, auto_migrate=True)
    eng.dispose()


def test_account_deletion_cleans_message_branches_manually(tmp_path: Path):
    from unittest.mock import MagicMock, patch

    from backend.app.auth.routes import cleanup_user_account
    from backend.app.database.connection import SessionLocal

    mock_vs = MagicMock()
    mock_vs.list_record_ids.return_value = []
    db = SessionLocal()
    try:
        u = User(user_id="u-mb", username="mbuser", password_hash="h", role="user", is_active=True, token_version=1)
        c = Conversation(conversation_id="c-mb", user_id="u-mb", title="t")
        m = Message(message_id="m-mb", conversation_id="c-mb", role="user", content="hi")
        mb = MessageBranch(branch_id="b-mb", message_id="m-mb", branch_index=0, content="alt")
        db.add_all([u, c, m, mb])
        db.commit()

        with patch("backend.app.rag.vector_store.VectorStore", return_value=mock_vs):
            ok, reason = cleanup_user_account("u-mb", db)
        assert ok is True and reason == "account_deleted"
        assert db.query(MessageBranch).filter(MessageBranch.branch_id == "b-mb").first() is None
        assert db.query(Message).filter(Message.message_id == "m-mb").first() is None
        assert db.query(Conversation).filter(Conversation.conversation_id == "c-mb").first() is None
    finally:
        db.close()


def test_restore_refuses_while_db_locked(tmp_path: Path):
    db_file = tmp_path / "locked.db"
    bkp_file = tmp_path / "bkp.db"
    for p in (db_file, bkp_file):
        with sqlite3.connect(str(p)) as c:
            c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
            c.commit()

    lock_conn = sqlite3.connect(str(db_file))
    lock_conn.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(RuntimeError, match="locked"):
            run_restore(bkp_file, target_db=db_file, check_running=False)
    finally:
        lock_conn.rollback()
        lock_conn.close()


def test_restore_onto_wal_db_removes_stale_wal_shm(tmp_path: Path):
    db_file = tmp_path / "wal_target.db"
    bkp_file = tmp_path / "wal_bkp.db"
    with sqlite3.connect(str(bkp_file)) as c:
        c.execute("CREATE TABLE t (v TEXT)")
        c.execute("INSERT INTO t VALUES ('restored')")
        c.commit()
    c_wal = sqlite3.connect(str(db_file))
    c_wal.execute("PRAGMA journal_mode=WAL")
    c_wal.execute("CREATE TABLE t (v TEXT)")
    c_wal.commit()
    c_wal.close()

    wal_sidecar = Path(f"{db_file}-wal")
    shm_sidecar = Path(f"{db_file}-shm")
    wal_sidecar.write_bytes(b"stale-wal")
    shm_sidecar.write_bytes(b"stale-shm")

    run_restore(bkp_file, target_db=db_file, check_running=False)
    assert not wal_sidecar.exists()
    assert not shm_sidecar.exists()
    with sqlite3.connect(str(db_file)) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c.execute("SELECT v FROM t").fetchone() == ("restored",)


def test_backup_works_on_wal_mode_db(tmp_path: Path):
    db_file = tmp_path / "wal_live.db"
    with sqlite3.connect(str(db_file)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (v TEXT)")
        c.execute("INSERT INTO t VALUES ('live')")
        c.commit()
    out_dir = run_backup(db_path=db_file, output_dir=tmp_path / "backups")
    with sqlite3.connect(str(out_dir / "mycodeai.db")) as c:
        assert c.execute("SELECT v FROM t").fetchone() == ("live",)


def test_orphan_report_makes_no_writes(tmp_path: Path):
    from backend.scripts.orphan_report import get_orphan_counts

    db_file = tmp_path / "orphan_ro.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    ensure_migrated(eng, auto_migrate=True)
    eng.dispose()
    before_bytes = db_file.read_bytes()
    counts = get_orphan_counts(db_file)
    assert counts["projects"] == 0
    assert db_file.read_bytes() == before_bytes


def test_pre_migrate_backup_pruning_keeps_newest_five(tmp_path: Path, monkeypatch):
    from backend.app.database.migrate import _backup_sqlite_before_migrate

    monkeypatch.setattr("backend.app.database.migrate.PROJECT_ROOT", tmp_path)
    db_file = tmp_path / "prune.db"
    with sqlite3.connect(str(db_file)) as c:
        c.execute("CREATE TABLE t (id INTEGER)")
        c.commit()
    for _ in range(7):
        _backup_sqlite_before_migrate(db_file, keep=5)
    remaining = list((tmp_path / "data" / "backups").glob("pre-migrate-*.db"))
    assert len(remaining) == 5


def test_restore_wal_safety_copy_preserves_uncheckpointed_data(tmp_path: Path):
    db_file = tmp_path / "wal_unckpt.db"
    bkp_file = tmp_path / "wal_bkp2.db"
    with sqlite3.connect(str(bkp_file)) as c:
        c.execute("CREATE TABLE t (v TEXT)")
        c.execute("INSERT INTO t VALUES ('from_backup')")
        c.commit()

    c = sqlite3.connect(str(db_file))
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("CREATE TABLE t (v TEXT)")
    c.execute("INSERT INTO t VALUES ('uncheckpointed_wal')")
    c.commit()
    c.close()

    replaced = run_restore(bkp_file, target_db=db_file, check_running=False)
    assert replaced is not None
    with sqlite3.connect(str(replaced)) as c_rep:
        assert c_rep.execute("SELECT v FROM t").fetchone() == ("uncheckpointed_wal",)


def test_restore_refuses_too_new_alembic_revision(tmp_path: Path):
    db_file = tmp_path / "target.db"
    bkp_file = tmp_path / "future_bkp.db"
    with sqlite3.connect(str(bkp_file)) as c:
        c.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        c.execute("INSERT INTO alembic_version VALUES ('9999_future_rev')")
        c.commit()

    with pytest.raises(RuntimeError, match="newer than this build's head"):
        run_restore(bkp_file, target_db=db_file, check_running=False)


def test_delete_conversation_and_truncate_clean_message_branches():
    from backend.app.database.connection import SessionLocal
    from backend.app.database.repositories.chat_repository import ChatRepository

    db = SessionLocal()
    try:
        u = User(user_id="u-cr", username="cruser", password_hash="h", role="user", is_active=True, token_version=1)
        db.add(u)
        db.commit()

        repo = ChatRepository(db)
        conv = repo.create_conversation(user_id="u-cr", title="c1")
        m1 = repo.add_message(conv.conversation_id, "user", "q1", user_id="u-cr")
        m2 = repo.add_message(conv.conversation_id, "assistant", "a1", user_id="u-cr")
        assert m1 is not None and m2 is not None
        db.add(MessageBranch(branch_id="br-1", message_id=m2.message_id, branch_index=0, content="alt"))
        db.commit()

        # Truncate from m1 should remove m2's branch
        _, status = repo.edit_user_message_and_truncate(conv.conversation_id, m1.message_id, "q1-edited", user_id="u-cr")
        assert status == "ok"
        assert db.query(MessageBranch).filter(MessageBranch.branch_id == "br-1").first() is None

        # Delete conversation should remove remaining branches
        m3 = repo.add_message(conv.conversation_id, "assistant", "a2", user_id="u-cr")
        assert m3 is not None
        db.add(MessageBranch(branch_id="br-2", message_id=m3.message_id, branch_index=0, content="alt2"))
        db.commit()
        assert repo.delete_conversation(conv.conversation_id, user_id="u-cr") is True
        assert db.query(MessageBranch).filter(MessageBranch.branch_id == "br-2").first() is None
    finally:
        db.close()
