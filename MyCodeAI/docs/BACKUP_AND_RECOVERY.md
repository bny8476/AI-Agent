# MyCodeAI Local Backup & Recovery Guide

This guide documents the lightweight, ₹0-cost local backup manager in `scripts/backup_manager.py`.

## Backup Destination

Backups are stored in `%LOCALAPPDATA%\MyCodeAI_backups\` by default:
- `backup_<YYYYMMDD_HHMMSSZ>\`: Verified complete snapshots.
- `chroma_pre_server_*`: Legacy pre-server snapshots (always preserved by retention cleanup).

## Commands

Run from `MyCodeAI\` using the project Python environment:

```powershell
# 1. Create a backup (stop ChromaDB first so port 8000 is not listening)
backend\.venv313\Scripts\python.exe scripts\backup_manager.py backup

# 2. List backups
backend\.venv313\Scripts\python.exe scripts\backup_manager.py list

# 3. Verify a backup offline
backend\.venv313\Scripts\python.exe scripts\backup_manager.py verify "$env:LOCALAPPDATA\MyCodeAI_backups\backup_<STAMP>"

# 4. Preview retention cleanup (keep newest 3 complete backups)
backend\.venv313\Scripts\python.exe scripts\backup_manager.py cleanup --keep 3 --dry-run

# 5. Execute retention cleanup
backend\.venv313\Scripts\python.exe scripts\backup_manager.py cleanup --keep 3 --confirm
```

## Safety Guarantees

- **Atomic staging:** Backups are staged in `.staging_<STAMP>` and renamed to `backup_<STAMP>` only after all integrity checks pass.
- **SQLite integrity:** Uses `sqlite3.Connection.backup()` from a read-only URI and verifies `PRAGMA quick_check == "ok"`.
- **ChromaDB quiescence:** Refuses to copy `data/chroma/` if `127.0.0.1:8000` is still listening.
- **Workspace exclusions:** Excludes `.env*`, `*.key`, `*.pem`, `node_modules`, `.venv*`, `__pycache__`, `.pytest_cache`, `dist`, `.git`, and symlinks/Windows junctions.

## Restore & Rollback

`scripts/backup_manager.py` provides `restore_backup(backup_dir, data_dir)` with:
- Pre-restore `verify_backup()` and quiescence check.
- Disk-space pre-check for staging + rollback preservation.
- Persistent `.restore_state_<id>.json` state tracking (`STAGING_IN_PROGRESS` -> `ORIGINAL_DATA_PRESERVED` -> `SQLITE_REPLACED` -> `CHROMA_REPLACED` -> `RESTORE_COMPLETED`).
- Automatic rollback from `.restore_rollback_<id>/` if replacement or final verification fails; if rollback itself fails, state is marked `RECOVERY_REQUIRED` and rollback material is preserved.
- **Windows limitation:** SQLite and ChromaDB cannot share a single atomic filesystem transaction; same-volume `os.replace()` is used per store.

## State-to-Filesystem Consistency Matrix

| Persisted State | Active SQLite | Active ChromaDB | Rollback Material | Classification |
|---|---|---|---|---|
| `NOT_STARTED` / `STAGING_IN_PROGRESS` / `STAGING_VERIFIED` | Original | Original | Not yet created | `RECOVERABLE_INCOMPLETE` |
| `ORIGINAL_DATA_PRESERVED` | Original | Original | Present | `RECOVERABLE_INCOMPLETE` |
| `SQLITE_REPLACED` | Restored | Original | Present (validated) | `RECOVERABLE_INCOMPLETE` (or `RECOVERY_REQUIRED` if invalid) |
| `CHROMA_REPLACED` | Restored | Restored | Present (validated) | `RECOVERABLE_INCOMPLETE` (or `RECOVERY_REQUIRED` if invalid) |
| `ROLLBACK_IN_PROGRESS` | Transitional | Transitional | Present (validated) | `RECOVERABLE_INCOMPLETE` (or `RECOVERY_REQUIRED` if invalid) |
| `RECOVERY_REQUIRED` | Uncertain | Uncertain | Preserved | `RECOVERY_REQUIRED` (operator intervention) |
| `RESTORE_COMPLETED` | Restored | Restored | Cleaned up | `RESTORE_COMPLETED` |

## Advisory Cross-Process Locking

`scripts/backup_manager.py` uses an advisory cross-process lock (`<backup_root>\.backup_manager.lock`) via `msvcrt.locking` on Windows (`fcntl.flock` on POSIX) to coordinate cooperating `run_backup()`, `verify_backup()`, `restore_backup()`, and `cleanup_backups()` calls.
- Same-thread re-entrancy prevents deadlocks when `restore_backup()` invokes `verify_backup()`.
- If another cooperating process holds the lock beyond `timeout`, `TimeoutError` is raised before any destructive operation.
- OS-held locks are automatically released on process crash; an existing unlocked `.backup_manager.lock` file does not block acquisition.
- Advisory locking coordinates cooperating MyCodeAI processes only and does not prevent external programs from modifying backup files.
