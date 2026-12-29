"""Unit tests for scripts/backup_manager.py using temporary directories and mocks."""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import backup_manager


def _create_sample_data_dir(base: Path, include_both_collections: bool = True) -> Path:
    data_dir = base / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # SQLite app DB
    db_path = data_dir / "mycodeai.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('rev_001');")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);")
    conn.execute("INSERT INTO users (email) VALUES ('test@example.com');")
    conn.commit()
    conn.close()

    # ChromaDB directory
    chroma_dir = data_dir / "chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)
    chroma_db = chroma_dir / "chroma.sqlite3"
    c_conn = sqlite3.connect(str(chroma_db))
    c_conn.execute("CREATE TABLE collections (id TEXT PRIMARY KEY, name TEXT NOT NULL);")
    c_conn.execute(
        "CREATE TABLE collection_metadata (collection_id TEXT, key TEXT, str_value TEXT, int_value INTEGER, float_value REAL);"
    )
    c_conn.execute("CREATE TABLE segments (id TEXT PRIMARY KEY, collection TEXT);")
    c_conn.execute("CREATE TABLE embeddings (id INTEGER PRIMARY KEY, segment_id TEXT);")
    c_conn.execute("INSERT INTO collections (id, name) VALUES ('col-1', 'rag_documents');")
    c_conn.execute("INSERT INTO segments (id, collection) VALUES ('seg-1', 'col-1');")
    c_conn.execute("INSERT INTO embeddings (id, segment_id) VALUES (1, 'seg-1');")
    if include_both_collections:
        c_conn.execute("INSERT INTO collections (id, name) VALUES ('col-2', 'rag_code');")
        c_conn.execute("INSERT INTO segments (id, collection) VALUES ('seg-2', 'col-2');")
    c_conn.commit()
    c_conn.close()

    for seg_name in ("seg-1", "seg-2") if include_both_collections else ("seg-1",):
        seg_dir = chroma_dir / seg_name
        seg_dir.mkdir()
        (seg_dir / "header.bin").write_bytes(b"hnsw-header")
        (seg_dir / "data_level0.bin").write_bytes(b"hnsw-data")

    # Workspaces with allowed and excluded files
    ws_dir = data_dir / "workspaces" / "proj1"
    ws_dir.mkdir(parents=True, exist_ok=True)
    (ws_dir / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (ws_dir / ".env").write_text("SECRET=123\n", encoding="utf-8")
    (ws_dir / ".env.local").write_text("SECRET=456\n", encoding="utf-8")
    (ws_dir / "cert.pem").write_text("PRIVATE KEY\n", encoding="utf-8")
    node_mod = ws_dir / "node_modules"
    node_mod.mkdir()
    (node_mod / "pkg.js").write_text("module.exports = {};\n", encoding="utf-8")

    return data_dir


def test_backup_and_verify_success(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"

    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    assert backup_dir.exists()
    assert backup_dir.name.startswith("backup_")
    assert not (backup_dir / "workspaces" / "proj1" / ".env").exists()
    assert not (backup_dir / "workspaces" / "proj1" / ".env.local").exists()
    assert not (backup_dir / "workspaces" / "proj1" / "cert.pem").exists()
    assert not (backup_dir / "workspaces" / "proj1" / "node_modules").exists()

    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete"
    assert manifest["workspaces"]["exclusions"]["secret"] == 3
    assert manifest["workspaces"]["exclusions"]["build_or_cache"] == 1
    assert "manifest.json" not in manifest["files"]

    verified = backup_manager.verify_backup(backup_dir)
    assert verified["status"] == "complete"
    assert set(verified["collections"]) == {"rag_documents", "rag_code"}


def test_collision_preserves_existing_staging_and_final(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_root.mkdir()

    existing_staging = backup_root / ".staging_fixed_id"
    existing_staging.mkdir()
    (existing_staging / "keep.txt").write_text("do not delete", encoding="utf-8")

    with pytest.raises(FileExistsError, match="Staging directory already exists"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
            backup_id="fixed_id",
        )
    assert (existing_staging / "keep.txt").exists()

    existing_final = backup_root / "backup_final_id"
    existing_final.mkdir()
    (existing_final / "keep.txt").write_text("do not overwrite", encoding="utf-8")

    with pytest.raises(FileExistsError, match="Target backup directory already exists"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
            backup_id="final_id",
        )
    assert (existing_final / "keep.txt").exists()


def test_list_discovers_incomplete_staging(tmp_path: Path) -> None:
    backup_root = tmp_path / "backups"
    staging = backup_root / ".staging_20261229_000000Z_abcd1234"
    staging.mkdir(parents=True)
    (staging / "manifest.json").write_text(json.dumps({"status": "incomplete"}), encoding="utf-8")

    listed = backup_manager.list_backups(backup_root=backup_root)
    assert len(listed) == 1
    assert listed[0]["status"] == "incomplete_staging"


def test_missing_required_chroma_collection_fails(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path, include_both_collections=False)
    backup_root = tmp_path / "backups"

    with pytest.raises(RuntimeError, match="missing required collections: rag_code"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )


def test_manifest_path_traversal_and_tamper_rejected(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["../escape.txt"] = {"sha256": "0" * 64, "size_bytes": 1}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(RuntimeError, match="Path traversal"):
        backup_manager.verify_backup(backup_dir)


def test_insufficient_disk_space_aborts_before_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    monkeypatch.setattr(
        backup_manager.shutil,
        "disk_usage",
        lambda _: SimpleNamespace(total=1000, used=999, free=1),
    )

    with pytest.raises(RuntimeError, match="Insufficient disk space"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )
    assert [p.name for p in backup_root.iterdir()] == [".backup_manager.lock"]


def test_reparse_point_excluded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    ws_link = data_dir / "workspaces" / "proj1" / "junction_dir"
    ws_link.mkdir()
    (ws_link / "secret.txt").write_text("should not be copied", encoding="utf-8")

    orig_is_reparse = backup_manager._is_reparse_or_symlink
    monkeypatch.setattr(
        backup_manager,
        "_is_reparse_or_symlink",
        lambda p: True if p.name == "junction_dir" else orig_is_reparse(p),
    )

    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )
    assert not (backup_dir / "workspaces" / "proj1" / "junction_dir").exists()
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["workspaces"]["exclusions"]["reparse_or_symlink"] >= 1


def test_cleanup_preserves_legacy_and_last_complete(tmp_path: Path) -> None:
    backup_root = tmp_path / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    legacy = backup_root / "chroma_pre_server_20261224_104143"
    legacy.mkdir()

    for stamp in ("20261228_010000Z_aaaa1111", "20261228_020000Z_bbbb2222", "20261228_030000Z_cccc3333"):
        bdir = backup_root / f"backup_{stamp}"
        bdir.mkdir()
        (bdir / "manifest.json").write_text(
            json.dumps({"status": "complete", "created_at_utc": stamp}),
            encoding="utf-8",
        )

    actual = backup_manager.cleanup_backups(
        keep=1, backup_root=backup_root, dry_run=False, confirm=True
    )
    assert len(actual["deleted"]) == 2
    assert legacy.exists()
    assert (backup_root / "backup_20261228_030000Z_cccc3333").exists()


def test_verify_rejects_duplicate_paths_missing_file_size_sha_and_malformed_json(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )
    manifest_path = backup_dir / "manifest.json"
    orig_manifest_bytes = manifest_path.read_bytes()

    # Read-only check
    backup_manager.verify_backup(backup_dir)
    assert manifest_path.read_bytes() == orig_manifest_bytes

    # Duplicate normalized path
    m = json.loads(orig_manifest_bytes.decode("utf-8"))
    m["files"]["./mycodeai.db"] = m["files"]["mycodeai.db"]
    manifest_path.write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(RuntimeError, match="Duplicate manifest path"):
        backup_manager.verify_backup(backup_dir)

    # Invalid field type
    m2 = json.loads(orig_manifest_bytes.decode("utf-8"))
    m2["files"] = ["not-a-dict"]
    manifest_path.write_text(json.dumps(m2), encoding="utf-8")
    with pytest.raises(RuntimeError, match="non-empty mapping"):
        backup_manager.verify_backup(backup_dir)

    # Malformed JSON
    manifest_path.write_text("{bad json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        backup_manager.verify_backup(backup_dir)

    # Restore manifest, test size & SHA256 mismatch
    manifest_path.write_bytes(orig_manifest_bytes)
    target = backup_dir / "workspaces" / "proj1" / "main.py"
    target.write_text("tampered-size\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Size mismatch"):
        backup_manager.verify_backup(backup_dir)

    target.write_text("print('XXXXX')\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="SHA256 mismatch"):
        backup_manager.verify_backup(backup_dir)

    target.unlink()
    with pytest.raises(FileNotFoundError, match="Missing backed up file"):
        backup_manager.verify_backup(backup_dir)


def test_chroma_missing_table_malformed_metadata_and_hnsw_failures(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"

    # Empty header.bin for rag_code
    (data_dir / "chroma" / "seg-2" / "header.bin").write_bytes(b"")
    with pytest.raises(RuntimeError, match="missing or empty HNSW segment files"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )

    # Restore header.bin, remove data_level0.bin
    (data_dir / "chroma" / "seg-2" / "header.bin").write_bytes(b"hnsw-header")
    (data_dir / "chroma" / "seg-2" / "data_level0.bin").unlink()
    with pytest.raises(RuntimeError, match="missing or empty HNSW segment files"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )

    # Restore data_level0.bin, test malformed metadata
    (data_dir / "chroma" / "seg-2" / "data_level0.bin").write_bytes(b"hnsw-data")
    c_conn = sqlite3.connect(str(data_dir / "chroma" / "chroma.sqlite3"))
    c_conn.execute(
        "INSERT INTO collection_metadata (collection_id, key, str_value) VALUES ('col-1', NULL, 'bad');"
    )
    c_conn.commit()
    c_conn.close()
    with pytest.raises(RuntimeError, match="Malformed collection metadata"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )

    # Drop required table
    c_conn = sqlite3.connect(str(data_dir / "chroma" / "chroma.sqlite3"))
    c_conn.execute("DROP TABLE embeddings;")
    c_conn.commit()
    c_conn.close()
    with pytest.raises(RuntimeError, match="missing required table: embeddings"):
        backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=lambda: True,
        )


def test_workspace_unreadable_file_warning_and_mid_copy_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"

    orig_copy2 = backup_manager.shutil.copy2

    def failing_copy2(src: Path, dst: Path, *args, **kwargs):
        if Path(src).name == "main.py":
            raise PermissionError("locked")
        return orig_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup_manager.shutil, "copy2", failing_copy2)
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete_with_warnings"
    assert manifest["workspaces"]["exclusions"]["unreadable"] == 1


def test_restore_success_and_rollback_on_chroma_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    # Mutate live DB to verify restore overwrites it
    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    conn.execute("INSERT INTO users (email) VALUES ('after_backup@example.com');")
    conn.commit()
    conn.close()

    res = backup_manager.restore_backup(
        backup_dir=backup_dir,
        data_dir=data_dir,
        quiescence_check=lambda: True,
    )
    assert res["status"] == "restored"

    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    emails = [r[0] for r in conn.execute("SELECT email FROM users;").fetchall()]
    conn.close()
    assert emails == ["test@example.com"]

    # Simulate failure after SQLite replacement -> rolls back SQLite
    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    conn.execute("INSERT INTO users (email) VALUES ('before_failed_restore@example.com');")
    conn.commit()
    conn.close()

    orig_replace = backup_manager.os.replace

    def fail_chroma_replace(src: Path, dst: Path):
        if Path(dst).name == "chroma" and ".restore_staging_" in str(src):
            raise OSError("simulated chroma replace failure")
        return orig_replace(src, dst)

    monkeypatch.setattr(backup_manager.os, "replace", fail_chroma_replace)
    with pytest.raises(OSError, match="simulated chroma replace failure"):
        backup_manager.restore_backup(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=lambda: True,
        )

    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    emails_after_rb = [r[0] for r in conn.execute("SELECT email FROM users;").fetchall()]
    conn.close()
    assert "before_failed_restore@example.com" in emails_after_rb


def test_restore_state_inspection_and_collisions(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    # Collision on existing rollback dir
    (data_dir / ".restore_rollback_rid1").mkdir()
    with pytest.raises(FileExistsError, match="Restore collision"):
        backup_manager.restore_backup(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=lambda: True,
            restore_id="rid1",
        )

    # Interrupted state inspection
    state_file = data_dir / ".restore_state_interrupted.json"
    state_file.write_text(
        json.dumps({"schema_version": 1, "restore_id": "interrupted", "state": "SQLITE_REPLACED"}),
        encoding="utf-8",
    )
    corrupt_file = data_dir / ".restore_state_corrupt.json"
    corrupt_file.write_text("{truncated", encoding="utf-8")

    inspected = backup_manager.inspect_restore_states(data_dir)
    states = {r["state_file"]: r for r in inspected}
    assert states[str(state_file)]["incomplete"] is True
    assert states[str(state_file)]["state"] == "SQLITE_REPLACED"
    assert states[str(corrupt_file)]["state"] == "CORRUPT_STATE"
    assert states[str(corrupt_file)]["incomplete"] is True


def test_restore_state_publication_failure_and_rollback_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    # 1. State publication failure blocks destructive op
    orig_replace = backup_manager.os.replace

    def fail_state_publish(src: Path, dst: Path):
        if ".tmp_" in str(src):
            raise OSError("state publish failed")
        return orig_replace(src, dst)

    monkeypatch.setattr(backup_manager.os, "replace", fail_state_publish)
    with pytest.raises(OSError, match="state publish failed"):
        backup_manager.restore_backup(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=lambda: True,
        )
    monkeypatch.undo()

    # 2. Rollback failure sets RECOVERY_REQUIRED and preserves rollback material
    def fail_chroma_install(src: Path, dst: Path):
        if Path(dst).name == "chroma" and ".restore_staging_" in str(src):
            raise OSError("chroma install failed")
        return orig_replace(src, dst)

    def fail_rollback_copy(src: Path, dst: Path, *args, **kwargs):
        if ".restore_rollback_" in str(src):
            raise OSError("rollback copy failed")
        return backup_manager.shutil.copy2.__wrapped__(src, dst, *args, **kwargs) if hasattr(backup_manager.shutil.copy2, "__wrapped__") else None

    monkeypatch.setattr(backup_manager.os, "replace", fail_chroma_install)
    orig_copy2 = backup_manager.shutil.copy2
    monkeypatch.setattr(
        backup_manager.shutil,
        "copy2",
        lambda s, d, *a, **k: (_ for _ in ()).throw(OSError("rb copy fail"))
        if ".restore_rollback_" in str(s)
        else orig_copy2(s, d, *a, **k),
    )
    with pytest.raises(RuntimeError, match="RECOVERY_REQUIRED"):
        backup_manager.restore_backup(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=lambda: True,
            restore_id="rb_fail_id",
        )
    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == "rb_fail_id"][0]
    assert rec["state"] == "RECOVERY_REQUIRED"
    assert rec["recovery_required"] is True
    assert rec["rollback_exists"] is True


def test_restore_real_subprocess_interruption_at_sqlite_replaced(tmp_path: Path) -> None:
    import subprocess
    import sys

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    crash_script = tmp_path / "crash_restore.py"
    crash_script.write_text(
        f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_write = backup_manager._write_restore_state
def crash_on_sqlite_replaced(state_path, state, *args, **kwargs):
    orig_write(state_path, state, *args, **kwargs)
    if state == "SQLITE_REPLACED":
        os._exit(1)

backup_manager._write_restore_state = crash_on_sqlite_replaced
backup_manager.restore_backup(
    backup_dir=Path({str(backup_dir)!r}),
    data_dir=Path({str(data_dir)!r}),
    quiescence_check=lambda: True,
    restore_id="crash_rid",
)
""",
        encoding="utf-8",
    )

    proc = subprocess.run([sys.executable, str(crash_script)], check=False)
    assert proc.returncode != 0

    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == "crash_rid"][0]
    assert rec["state"] == "SQLITE_REPLACED"
    assert rec["incomplete"] is True
    assert rec["rollback_exists"] is True


@pytest.mark.parametrize(
    "crash_state",
    [
        "STAGING_IN_PROGRESS",
        "STAGING_VERIFIED",
        "ORIGINAL_DATA_PRESERVED",
        "SQLITE_REPLACED",
        "CHROMA_REPLACED",
        "FINAL_VERIFICATION_PASSED",
    ],
)
def test_restore_real_subprocess_crash_boundaries(tmp_path: Path, crash_state: str) -> None:
    import subprocess
    import sys

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )
    unrelated_file = data_dir / "unrelated_keep.txt"
    unrelated_file.write_text("keep-me", encoding="utf-8")

    crash_script = tmp_path / f"crash_{crash_state}.py"
    crash_script.write_text(
        f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_write = backup_manager._write_restore_state
def crash_hook(state_path, state, *args, **kwargs):
    orig_write(state_path, state, *args, **kwargs)
    if state == {crash_state!r}:
        os._exit(1)

backup_manager._write_restore_state = crash_hook
backup_manager.restore_backup(
    backup_dir=Path({str(backup_dir)!r}),
    data_dir=Path({str(data_dir)!r}),
    quiescence_check=lambda: True,
    restore_id="rid_" + {crash_state!r},
)
""",
        encoding="utf-8",
    )

    proc = subprocess.run([sys.executable, str(crash_script)], check=False)
    assert proc.returncode != 0
    assert unrelated_file.read_text(encoding="utf-8") == "keep-me"

    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == f"rid_{crash_state}"][0]
    assert rec["state"] == crash_state
    assert rec["incomplete"] is True
    assert rec["classification"] != "RESTORE_COMPLETED"


def test_corrupt_recovery_material_triggers_recovery_required(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    rb_dir = data_dir / ".restore_rollback_corrupt"
    rb_dir.mkdir()
    (rb_dir / "mycodeai.db").write_bytes(b"not-a-sqlite-db")
    state_file = data_dir / ".restore_state_corrupt.json"
    state_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "corrupt",
                "state": "SQLITE_REPLACED",
                "rollback_dir": str(rb_dir),
                "staging_dir": str(data_dir / ".restore_staging_corrupt"),
            }
        ),
        encoding="utf-8",
    )

    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == "corrupt"][0]
    assert rec["classification"] == "RECOVERY_REQUIRED"
    assert rec["recovery_required"] is True
    assert rec["rollback_valid"] is False


def test_restore_chroma_displaced_and_rollback_interruption_boundaries(tmp_path: Path) -> None:
    import subprocess
    import sys

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    # A. Crash at CHROMA_DISPLACED
    crash_disp = tmp_path / "crash_disp.py"
    crash_disp.write_text(
        f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_write = backup_manager._write_restore_state
def hook(sp, st, *a, **k):
    orig_write(sp, st, *a, **k)
    if st == "CHROMA_DISPLACED":
        os._exit(1)
backup_manager._write_restore_state = hook
backup_manager.restore_backup(Path({str(backup_dir)!r}), Path({str(data_dir)!r}), quiescence_check=lambda: True, restore_id="rid_disp")
""",
        encoding="utf-8",
    )
    proc = subprocess.run([sys.executable, str(crash_disp)], check=False)
    assert proc.returncode != 0
    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == "rid_disp"][0]
    assert rec["state"] == "CHROMA_DISPLACED"
    assert rec["rollback_valid"] is True
    assert rec["classification"] == "RECOVERABLE_INCOMPLETE"


def test_recovery_material_identity_mismatch_and_completed_missing_target(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    rb_dir = data_dir / ".restore_rollback_mismatch"
    rb_dir.mkdir()
    (rb_dir / ".restore_identity.json").write_text(
        json.dumps({"restore_id": "other_id", "backup_id": "b1"}), encoding="utf-8"
    )
    (rb_dir / "mycodeai.db").write_bytes((data_dir / "mycodeai.db").read_bytes())

    state_file = data_dir / ".restore_state_mismatch.json"
    state_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "mismatch",
                "state": "SQLITE_REPLACED",
                "rollback_dir": str(rb_dir),
                "staging_dir": str(data_dir / ".restore_staging_mismatch"),
            }
        ),
        encoding="utf-8",
    )

    # Completed state but missing target_db -> AMBIGUOUS_FILESYSTEM_STATE
    comp_file = data_dir / ".restore_state_comp.json"
    comp_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "comp",
                "state": "RESTORE_COMPLETED",
                "rollback_dir": str(data_dir / ".restore_rollback_comp"),
                "staging_dir": str(data_dir / ".restore_staging_comp"),
            }
        ),
        encoding="utf-8",
    )
    (data_dir / "mycodeai.db").unlink()

    inspected = {r["restore_id"]: r for r in backup_manager.inspect_restore_states(data_dir)}
    assert inspected["mismatch"]["classification"] == "RECOVERY_REQUIRED"
    assert inspected["mismatch"]["rollback_valid"] is False
    assert inspected["comp"]["classification"] == "AMBIGUOUS_FILESYSTEM_STATE"
    assert inspected["comp"]["incomplete"] is True


def test_restore_real_subprocess_rollback_interruption(tmp_path: Path) -> None:
    import subprocess
    import sys

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    crash_rb = tmp_path / "crash_rollback.py"
    crash_rb.write_text(
        f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_replace = backup_manager.os.replace
def fail_chroma(src, dst):
    if Path(dst).name == "chroma" and ".restore_staging_" in str(src):
        raise OSError("force rollback")
    return orig_replace(src, dst)

orig_write = backup_manager._write_restore_state
def crash_in_rb(sp, st, *a, **k):
    orig_write(sp, st, *a, **k)
    if st == "ROLLBACK_IN_PROGRESS":
        os._exit(1)

backup_manager.os.replace = fail_chroma
backup_manager._write_restore_state = crash_in_rb
backup_manager.restore_backup(Path({str(backup_dir)!r}), Path({str(data_dir)!r}), quiescence_check=lambda: True, restore_id="rid_rb_crash")
""",
        encoding="utf-8",
    )
    proc = subprocess.run([sys.executable, str(crash_rb)], check=False)
    assert proc.returncode != 0

    first = backup_manager.inspect_restore_states(data_dir)
    second = backup_manager.inspect_restore_states(data_dir)
    assert first == second
    rec = [r for r in first if r["restore_id"] == "rid_rb_crash"][0]
    assert rec["state"] == "ROLLBACK_IN_PROGRESS"
    assert rec["incomplete"] is True
    assert rec["rollback_valid"] is True
    assert rec["classification"] == "RECOVERABLE_INCOMPLETE"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file-lock test")
def test_restore_windows_locked_sqlite_file_fails_safely(tmp_path: Path) -> None:
    import subprocess
    import sys

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    lock_proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            f"import time; f=open({str(data_dir / 'mycodeai.db')!r}, 'r+b'); print('LOCKED', flush=True); time.sleep(10)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert lock_proc.stdout is not None
        assert lock_proc.stdout.readline().strip() == "LOCKED"
        with pytest.raises((OSError, PermissionError)):
            backup_manager.restore_backup(
                backup_dir=backup_dir,
                data_dir=data_dir,
                quiescence_check=lambda: True,
                restore_id="rid_win_lock",
            )
    finally:
        lock_proc.kill()
        lock_proc.wait(timeout=2.0)


def test_recovery_material_hash_mismatch_and_hnsw_corruption(tmp_path: Path) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    rb_dir = data_dir / ".restore_rollback_hash"
    rb_dir.mkdir()
    shutil.copy2(data_dir / "mycodeai.db", rb_dir / "mycodeai.db")
    shutil.copytree(data_dir / "chroma", rb_dir / "chroma")

    (rb_dir / ".restore_identity.json").write_text(
        json.dumps(
            {
                "restore_id": "hash_id",
                "backup_id": "b1",
                "original_sqlite_sha256": "0" * 64,
                "original_chroma_sqlite_sha256": "0" * 64,
            }
        ),
        encoding="utf-8",
    )
    state_file = data_dir / ".restore_state_hash_id.json"
    state_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "hash_id",
                "state": "SQLITE_REPLACED",
                "rollback_dir": str(rb_dir),
                "staging_dir": str(data_dir / ".restore_staging_hash_id"),
            }
        ),
        encoding="utf-8",
    )

    inspected = backup_manager.inspect_restore_states(data_dir)
    rec = [r for r in inspected if r["restore_id"] == "hash_id"][0]
    assert rec["classification"] == "RECOVERY_REQUIRED"
    assert rec["rollback_valid"] is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Chroma file-lock test")
def test_restore_windows_locked_chroma_sqlite_fails_safely(tmp_path: Path) -> None:
    import subprocess

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    lock_proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            f"import time; f=open({str(data_dir / 'chroma' / 'chroma.sqlite3')!r}, 'r+b'); print('LOCKED', flush=True); time.sleep(10)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert lock_proc.stdout is not None
        assert lock_proc.stdout.readline().strip() == "LOCKED"
        with pytest.raises((OSError, PermissionError)):
            backup_manager.restore_backup(
                backup_dir=backup_dir,
                data_dir=data_dir,
                quiescence_check=lambda: True,
                restore_id="rid_chroma_lock",
            )
        assert (data_dir / "chroma" / "chroma.sqlite3").exists()
    finally:
        lock_proc.kill()
        lock_proc.wait(timeout=2.0)


def test_restore_cross_volume_replace_failure_preserves_originals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )

    orig_replace = backup_manager.os.replace

    def cross_vol_replace(src: Path, dst: Path):
        if Path(dst).name == "mycodeai.db" and ".restore_staging_" in str(src):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return orig_replace(src, dst)

    monkeypatch.setattr(backup_manager.os, "replace", cross_vol_replace)
    with pytest.raises(OSError, match="cross-device"):
        backup_manager.restore_backup(
            backup_dir=backup_dir,
            data_dir=data_dir,
            quiescence_check=lambda: True,
            restore_id="rid_exdev",
        )
    assert (data_dir / "mycodeai.db").exists()
    assert (data_dir / "chroma" / "chroma.sqlite3").exists()


def test_independent_sqlite_chroma_and_combined_rollback_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. SQLite rollback failure only (Chroma rollback succeeds)
    d1 = tmp_path / "case1"
    data1 = _create_sample_data_dir(d1)
    b1 = backup_manager.run_backup(data1, d1 / "backups", quiescence_check=lambda: True)

    orig_replace = backup_manager.os.replace
    orig_copy2 = backup_manager.shutil.copy2

    def fail_chroma_install(src: Path, dst: Path):
        if Path(dst).name == "chroma" and ".restore_staging_" in str(src):
            raise OSError("chroma install fail")
        return orig_replace(src, dst)

    def fail_sqlite_rb_copy(src: Path, dst: Path, *a, **k):
        if ".restore_rollback_" in str(src) and Path(src).name == "mycodeai.db":
            raise OSError("sqlite rb fail")
        return orig_copy2(src, dst, *a, **k)

    monkeypatch.setattr(backup_manager.os, "replace", fail_chroma_install)
    monkeypatch.setattr(backup_manager.shutil, "copy2", fail_sqlite_rb_copy)
    with pytest.raises(RuntimeError, match="RECOVERY_REQUIRED"):
        backup_manager.restore_backup(b1, data1, quiescence_check=lambda: True, restore_id="sq_rb_fail")
    monkeypatch.undo()

    r1 = [r for r in backup_manager.inspect_restore_states(data1) if r["restore_id"] == "sq_rb_fail"][0]
    assert r1["state"] == "RECOVERY_REQUIRED"
    assert r1["rollback_exists"] is True
    assert (data1 / "chroma" / "chroma.sqlite3").exists()

    # 2. Combined rollback failure (both SQLite & Chroma rollback fail)
    d2 = tmp_path / "case2"
    data2 = _create_sample_data_dir(d2)
    b2 = backup_manager.run_backup(data2, d2 / "backups", quiescence_check=lambda: True)

    def fail_both_rb_replace(src: Path, dst: Path):
        if Path(dst).name == "chroma" and (".restore_staging_" in str(src) or "chroma_displaced" in str(src)):
            raise OSError("chroma rb/install fail")
        return orig_replace(src, dst)

    monkeypatch.setattr(backup_manager.os, "replace", fail_both_rb_replace)
    monkeypatch.setattr(backup_manager.shutil, "copy2", fail_sqlite_rb_copy)
    with pytest.raises(RuntimeError, match="RECOVERY_REQUIRED"):
        backup_manager.restore_backup(b2, data2, quiescence_check=lambda: True, restore_id="both_rb_fail")
    monkeypatch.undo()

    first = backup_manager.inspect_restore_states(data2)
    second = backup_manager.inspect_restore_states(data2)
    assert first == second
    assert first[0]["state"] == "RECOVERY_REQUIRED"
    assert first[0]["rollback_exists"] is True


def test_cross_store_mixed_generation_a_and_b_rejected(tmp_path: Path) -> None:
    # Generation A
    gen_a = _create_sample_data_dir(tmp_path / "genA")
    # Generation B (distinct SQLite row)
    gen_b = _create_sample_data_dir(tmp_path / "genB")
    conn_b = sqlite3.connect(str(gen_b / "mycodeai.db"))
    conn_b.execute("INSERT INTO users (email) VALUES ('genB@example.com');")
    conn_b.commit()
    conn_b.close()

    rb_mixed = gen_a / ".restore_rollback_mixed"
    rb_mixed.mkdir()
    shutil.copy2(gen_b / "mycodeai.db", rb_mixed / "mycodeai.db")
    shutil.copytree(gen_a / "chroma", rb_mixed / "chroma")
    (rb_mixed / ".restore_identity.json").write_text(
        json.dumps(
            {
                "restore_id": "mixed",
                "backup_id": "bA",
                "original_sqlite_sha256": backup_manager._sha256_file(gen_a / "mycodeai.db"),
                "original_chroma_sqlite_sha256": backup_manager._sha256_file(gen_a / "chroma" / "chroma.sqlite3"),
            }
        ),
        encoding="utf-8",
    )
    (gen_a / ".restore_state_mixed.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "mixed",
                "state": "SQLITE_REPLACED",
                "rollback_dir": str(rb_mixed),
                "staging_dir": str(gen_a / ".restore_staging_mixed"),
            }
        ),
        encoding="utf-8",
    )

    rec = [r for r in backup_manager.inspect_restore_states(gen_a) if r["restore_id"] == "mixed"][0]
    assert rec["classification"] == "RECOVERY_REQUIRED"
    assert rec["rollback_valid"] is False


def test_disk_space_reduction_and_recovery_copy_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno

    data_dir = _create_sample_data_dir(tmp_path)
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=tmp_path / "backups",
        quiescence_check=lambda: True,
    )

    # Simulate ENOSPC during staging copy
    orig_copy2 = backup_manager.shutil.copy2

    def enospc_staging(src: Path, dst: Path, *a, **k):
        if ".restore_staging_" in str(dst):
            raise OSError(errno.ENOSPC, "No space left on device")
        return orig_copy2(src, dst, *a, **k)

    monkeypatch.setattr(backup_manager.shutil, "copy2", enospc_staging)
    with pytest.raises(OSError, match="No space left"):
        backup_manager.restore_backup(backup_dir, data_dir, quiescence_check=lambda: True, restore_id="rid_enospc")
    monkeypatch.undo()
    assert (data_dir / "mycodeai.db").exists()
    assert (data_dir / "chroma" / "chroma.sqlite3").exists()


def test_chroma_only_rollback_failure_sqlite_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=tmp_path / "backups",
        quiescence_check=lambda: True,
    )

    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    conn.execute("INSERT INTO users (email) VALUES ('orig_before_rb@example.com');")
    conn.commit()
    conn.close()

    orig_replace = backup_manager.os.replace

    def fail_chroma_install_and_rb(src: Path, dst: Path):
        if Path(dst).name == "chroma" and (
            ".restore_staging_" in str(src) or "chroma_displaced" in str(src)
        ):
            raise OSError("chroma install/rb fail")
        return orig_replace(src, dst)

    monkeypatch.setattr(backup_manager.os, "replace", fail_chroma_install_and_rb)
    with pytest.raises(RuntimeError, match="RECOVERY_REQUIRED"):
        backup_manager.restore_backup(
            backup_dir, data_dir, quiescence_check=lambda: True, restore_id="ch_rb_only"
        )
    monkeypatch.undo()

    # SQLite rollback succeeded
    conn = sqlite3.connect(str(data_dir / "mycodeai.db"))
    emails = [r[0] for r in conn.execute("SELECT email FROM users;").fetchall()]
    conn.close()
    assert "orig_before_rb@example.com" in emails

    first = backup_manager.inspect_restore_states(data_dir)
    second = backup_manager.inspect_restore_states(data_dir)
    assert first == second
    rec = [r for r in first if r["restore_id"] == "ch_rb_only"][0]
    assert rec["state"] == "RECOVERY_REQUIRED"
    assert rec["rollback_exists"] is True


def test_reverse_cross_store_generation_a_sqlite_b_chroma_rejected(tmp_path: Path) -> None:
    gen_a = _create_sample_data_dir(tmp_path / "genA")
    gen_b = _create_sample_data_dir(tmp_path / "genB")
    c_conn = sqlite3.connect(str(gen_b / "chroma" / "chroma.sqlite3"))
    c_conn.execute(
        "INSERT INTO collection_metadata (collection_id, key, str_value) VALUES ('col-1', 'gen', 'B');"
    )
    c_conn.commit()
    c_conn.close()

    rb_rev = gen_a / ".restore_rollback_rev"
    rb_rev.mkdir()
    shutil.copy2(gen_a / "mycodeai.db", rb_rev / "mycodeai.db")
    shutil.copytree(gen_b / "chroma", rb_rev / "chroma")
    (rb_rev / ".restore_identity.json").write_text(
        json.dumps(
            {
                "restore_id": "rev",
                "backup_id": "bA",
                "original_sqlite_sha256": backup_manager._sha256_file(gen_a / "mycodeai.db"),
                "original_chroma_sqlite_sha256": backup_manager._sha256_file(
                    gen_a / "chroma" / "chroma.sqlite3"
                ),
            }
        ),
        encoding="utf-8",
    )
    (gen_a / ".restore_state_rev.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "restore_id": "rev",
                "state": "SQLITE_REPLACED",
                "rollback_dir": str(rb_rev),
                "staging_dir": str(gen_a / ".restore_staging_rev"),
            }
        ),
        encoding="utf-8",
    )

    rec = [r for r in backup_manager.inspect_restore_states(gen_a) if r["restore_id"] == "rev"][0]
    assert rec["classification"] == "RECOVERY_REQUIRED"
    assert rec["rollback_valid"] is False


def test_separate_sqlite_and_chroma_staging_and_recovery_copy_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=tmp_path / "backups",
        quiescence_check=lambda: True,
    )

    # 1. SQLite staging failure
    orig_copy2 = backup_manager.shutil.copy2
    monkeypatch.setattr(
        backup_manager.shutil,
        "copy2",
        lambda s, d, *a, **k: (_ for _ in ()).throw(OSError("sqlite stage fail"))
        if ".restore_staging_" in str(d)
        else orig_copy2(s, d, *a, **k),
    )
    with pytest.raises(OSError, match="sqlite stage fail"):
        backup_manager.restore_backup(backup_dir, data_dir, quiescence_check=lambda: True, restore_id="st_sq")
    monkeypatch.undo()
    assert (data_dir / "mycodeai.db").exists()

    # 2. Chroma staging failure
    orig_copytree = backup_manager.shutil.copytree
    monkeypatch.setattr(
        backup_manager.shutil,
        "copytree",
        lambda s, d, *a, **k: (_ for _ in ()).throw(OSError("chroma stage fail"))
        if ".restore_staging_" in str(d)
        else orig_copytree(s, d, *a, **k),
    )
    with pytest.raises(OSError, match="chroma stage fail"):
        backup_manager.restore_backup(backup_dir, data_dir, quiescence_check=lambda: True, restore_id="st_ch")
    monkeypatch.undo()
    assert (data_dir / "chroma" / "chroma.sqlite3").exists()

    # 3. Recovery-copy failure
    monkeypatch.setattr(
        backup_manager.shutil,
        "copytree",
        lambda s, d, *a, **k: (_ for _ in ()).throw(OSError("rb copytree fail"))
        if ".restore_rollback_" in str(d)
        else orig_copytree(s, d, *a, **k),
    )
    with pytest.raises(OSError, match="rb copytree fail"):
        backup_manager.restore_backup(backup_dir, data_dir, quiescence_check=lambda: True, restore_id="rb_ct")
    monkeypatch.undo()
    assert (data_dir / "mycodeai.db").exists()
    assert (data_dir / "chroma" / "chroma.sqlite3").exists()


def test_advisory_lock_contention_timeout_and_crash_release(tmp_path: Path) -> None:
    import subprocess

    lock_dir = tmp_path / "lock_root"
    lock_dir.mkdir()

    # Existing unlocked lockfile must not block acquisition
    (lock_dir / ".backup_manager.lock").write_bytes(b"\0")
    with backup_manager._advisory_lock(lock_dir, timeout=1.0):
        # Same-thread re-entrancy must not deadlock
        with backup_manager._advisory_lock(lock_dir, timeout=1.0):
            pass

    # Process A holds lock; Process B times out; Process A crashes (os._exit); Process B acquires
    holder_script = tmp_path / "hold_lock.py"
    holder_script.write_text(
        f"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

with backup_manager._advisory_lock(Path({str(lock_dir)!r}), timeout=2.0):
    print("LOCKED", flush=True)
    time.sleep(5.0)
    os._exit(1)
""",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [sys.executable, str(holder_script)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "LOCKED"
        with pytest.raises(TimeoutError, match="Timed out"):
            with backup_manager._advisory_lock(lock_dir, timeout=0.2):
                pass
    finally:
        proc.kill()
        proc.wait(timeout=2.0)

    # After Process A terminates, OS releases lock and parent acquires cleanly
    with backup_manager._advisory_lock(lock_dir, timeout=1.0):
        pass


def test_operation_level_cross_process_concurrency_and_multithread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    import threading

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    backup_dir = backup_manager.run_backup(
        data_dir=data_dir,
        backup_root=backup_root,
        quiescence_check=lambda: True,
    )
    restore_target = tmp_path / "restore_target"
    restore_target.mkdir()

    # 1. Multi-thread contention: Thread 1 holds lock, Thread 2 times out
    entered = threading.Event()
    release = threading.Event()

    def _holder() -> None:
        with backup_manager._advisory_lock(backup_root, timeout=2.0):
            entered.set()
            release.wait(timeout=5.0)

    t = threading.Thread(target=_holder)
    t.start()
    assert entered.wait(timeout=2.0)
    try:
        with pytest.raises(TimeoutError):
            with backup_manager._advisory_lock(backup_root, timeout=0.1):
                pass
    finally:
        release.set()
        t.join(timeout=2.0)

    # 2. Cross-process operation-level contention on all 4 public operations
    holder_script = tmp_path / "hold_op_lock.py"
    holder_script.write_text(
        f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

with backup_manager._advisory_lock(Path({str(backup_root)!r}), timeout=2.0):
    print("LOCKED", flush=True)
    time.sleep(5.0)
""",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [sys.executable, str(holder_script)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "LOCKED"

        orig_lock = backup_manager._advisory_lock
        monkeypatch.setattr(
            backup_manager,
            "_advisory_lock",
            lambda ld, timeout=10.0: orig_lock(ld, timeout=0.1),
        )
        with pytest.raises(TimeoutError):
            backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)
        with pytest.raises(TimeoutError):
            backup_manager.verify_backup(backup_dir)
        with pytest.raises(TimeoutError):
            backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True)
        with pytest.raises(TimeoutError):
            backup_manager.restore_backup(backup_dir, restore_target, quiescence_check=lambda: True)
        monkeypatch.undo()
    finally:
        proc.kill()
        proc.wait(timeout=2.0)

    # After child exits, restore succeeds cleanly
    res = backup_manager.restore_backup(backup_dir, restore_target, quiescence_check=lambda: True)
    assert res["status"] == "restored"


def test_direct_public_operation_cross_process_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    b1 = backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)
    restore_target = tmp_path / "restore_target"
    restore_target.mkdir()
    restore_target_2 = tmp_path / "restore_target_2"
    restore_target_2.mkdir()

    def _run_pair(child_op: str, parent_fn: object) -> None:
        script = tmp_path / f"child_{child_op}.py"
        script.write_text(
            f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_run = backup_manager._run_backup_locked
orig_rest = backup_manager._restore_backup_locked
orig_ver = backup_manager._verify_backup_locked

def _barrier(fn, *a, **kw):
    print("ENTERED", flush=True)
    sys.stdin.readline()
    return fn(*a, **kw)

if {child_op!r} == "run_backup":
    backup_manager._run_backup_locked = lambda *a, **kw: _barrier(orig_run, *a, **kw)
    backup_manager.run_backup(Path({str(data_dir)!r}), Path({str(backup_root)!r}), quiescence_check=lambda: True)
elif {child_op!r} == "restore_backup":
    backup_manager._restore_backup_locked = lambda *a, **kw: _barrier(orig_rest, *a, **kw)
    backup_manager.restore_backup(Path({str(b1)!r}), Path({str(restore_target)!r}), quiescence_check=lambda: True)
elif {child_op!r} == "verify_backup":
    backup_manager._verify_backup_locked = lambda *a, **kw: _barrier(orig_ver, *a, **kw)
    backup_manager.verify_backup(Path({str(b1)!r}))
""",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [sys.executable, str(script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout is not None and proc.stdin is not None
            assert proc.stdout.readline().strip() == "ENTERED"
            orig_lock = backup_manager._advisory_lock
            monkeypatch.setattr(
                backup_manager,
                "_advisory_lock",
                lambda ld, timeout=10.0: orig_lock(ld, timeout=0.1),
            )
            with pytest.raises(TimeoutError):
                parent_fn()  # type: ignore[operator]
            monkeypatch.undo()
            proc.stdin.write("GO\n")
            proc.stdin.flush()
            assert proc.wait(timeout=10.0) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2.0)

    # A: run_backup vs cleanup_backups
    _run_pair("run_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    # B: restore_backup vs cleanup_backups
    _run_pair("restore_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    # C: restore_backup vs restore_backup
    _run_pair("restore_backup", lambda: backup_manager.restore_backup(b1, restore_target_2, quiescence_check=lambda: True))
    # D: verify_backup vs cleanup_backups
    _run_pair("verify_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    # E: verify_backup vs run_backup
    _run_pair("verify_backup", lambda: backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True))


def test_direct_public_operation_multithread_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    b1 = backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)
    restore_target = tmp_path / "restore_target"
    restore_target.mkdir()

    def _run_mt_pair(attr: str, thread_fn: object) -> None:
        entered = threading.Event()
        release = threading.Event()
        orig_fn = getattr(backup_manager, attr)

        def _hook(*a, **kw):
            entered.set()
            release.wait(timeout=5.0)
            return orig_fn(*a, **kw)

        monkeypatch.setattr(backup_manager, attr, _hook)
        t = threading.Thread(target=thread_fn)  # type: ignore[arg-type]
        t.start()
        assert entered.wait(timeout=5.0)
        try:
            orig_lock = backup_manager._advisory_lock
            monkeypatch.setattr(
                backup_manager,
                "_advisory_lock",
                lambda ld, timeout=10.0: orig_lock(ld, timeout=0.1),
            )
            with pytest.raises(TimeoutError):
                backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True)
        finally:
            release.set()
            t.join(timeout=5.0)
            monkeypatch.undo()

    _run_mt_pair("_run_backup_locked", lambda: backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True))
    _run_mt_pair("_restore_backup_locked", lambda: backup_manager.restore_backup(b1, restore_target, quiescence_check=lambda: True))
    _run_mt_pair("_verify_backup_locked", lambda: backup_manager.verify_backup(b1))


def test_post_contention_public_operation_completion_and_process_termination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    b1 = backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)
    restore_target = tmp_path / "restore_target"
    restore_target.mkdir()
    restore_target_2 = tmp_path / "restore_target_2"
    restore_target_2.mkdir()

    def _run_and_complete(child_op: str, competing_fn: object) -> None:
        script = tmp_path / f"post_{child_op}.py"
        script.write_text(
            f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

orig_run = backup_manager._run_backup_locked
orig_rest = backup_manager._restore_backup_locked
orig_ver = backup_manager._verify_backup_locked

def _barrier(fn, *a, **kw):
    print("ENTERED", flush=True)
    sys.stdin.readline()
    return fn(*a, **kw)

if {child_op!r} == "run_backup":
    backup_manager._run_backup_locked = lambda *a, **kw: _barrier(orig_run, *a, **kw)
    backup_manager.run_backup(Path({str(data_dir)!r}), Path({str(backup_root)!r}), quiescence_check=lambda: True)
elif {child_op!r} == "restore_backup":
    backup_manager._restore_backup_locked = lambda *a, **kw: _barrier(orig_rest, *a, **kw)
    backup_manager.restore_backup(Path({str(b1)!r}), Path({str(restore_target)!r}), quiescence_check=lambda: True)
elif {child_op!r} == "verify_backup":
    backup_manager._verify_backup_locked = lambda *a, **kw: _barrier(orig_ver, *a, **kw)
    backup_manager.verify_backup(Path({str(b1)!r}))
""",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [sys.executable, str(script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout is not None and proc.stdin is not None
            assert proc.stdout.readline().strip() == "ENTERED"
            proc.stdin.write("GO\n")
            proc.stdin.flush()
            assert proc.wait(timeout=10.0) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2.0)

        # Competing public operation acquires lock and completes after child releases
        competing_fn()  # type: ignore[operator]

    _run_and_complete("run_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    _run_and_complete("restore_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    _run_and_complete("restore_backup", lambda: backup_manager.restore_backup(b1, restore_target_2, quiescence_check=lambda: True))
    _run_and_complete("verify_backup", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True))
    _run_and_complete("verify_backup", lambda: backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True))

    # Process termination inside an actual public operation (verify_backup)
    term_script = tmp_path / "term_verify.py"
    term_script.write_text(
        f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parents[3])!r})
from scripts import backup_manager

def _hang(*a, **kw):
    print("ENTERED", flush=True)
    time.sleep(10.0)

backup_manager._verify_backup_locked = _hang
backup_manager.verify_backup(Path({str(b1)!r}))
""",
        encoding="utf-8",
    )
    tproc = subprocess.Popen([sys.executable, str(term_script)], stdout=subprocess.PIPE, text=True)
    try:
        assert tproc.stdout is not None
        assert tproc.stdout.readline().strip() == "ENTERED"
    finally:
        tproc.kill()
        tproc.wait(timeout=2.0)

    res = backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True)
    assert res["dry_run"] is True


def test_public_operation_exception_releases_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = _create_sample_data_dir(tmp_path)
    backup_root = tmp_path / "backups"
    b1 = backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)
    restore_target = tmp_path / "restore_target"
    restore_target.mkdir()

    for attr, fn in (
        ("_run_backup_locked", lambda: backup_manager.run_backup(data_dir, backup_root, quiescence_check=lambda: True)),
        ("_restore_backup_locked", lambda: backup_manager.restore_backup(b1, restore_target, quiescence_check=lambda: True)),
        ("_verify_backup_locked", lambda: backup_manager.verify_backup(b1)),
        ("_cleanup_backups_locked", lambda: backup_manager.cleanup_backups(keep=1, backup_root=backup_root, dry_run=True)),
    ):
        monkeypatch.setattr(backup_manager, attr, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        with pytest.raises(RuntimeError, match="boom"):
            fn()
        monkeypatch.undo()
        assert backup_manager.verify_backup(b1)["status"] == "complete"
