"""Online SQLite backup utility (excludes .env, verifies integrity)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
import sys

from backend.app.config.settings import PROJECT_ROOT
from backend.app.database.connection import DEFAULT_DB_PATH


def run_backup(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    output_dir: Path | None = None,
    include_chroma: bool = False,
    include_projects: bool = False,
) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target_dir = (output_dir or (PROJECT_ROOT / "data" / "backups")) / f"backup-{ts}"
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_db = target_dir / "mycodeai.db"
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(dst_db))
    try:
        src.backup(dst)
        dst.commit()
        check = dst.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"Backup integrity_check failed: {check}")
    finally:
        dst.close()
        src.close()

    if include_chroma:
        chroma_src = PROJECT_ROOT / "data" / "chroma"
        if chroma_src.exists():
            shutil.copytree(chroma_src, target_dir / "chroma", dirs_exist_ok=True)

    if include_projects:
        proj_src = PROJECT_ROOT / "data" / "projects"
        if proj_src.exists():
            shutil.copytree(proj_src, target_dir / "projects", dirs_exist_ok=True)

    return target_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MyCodeAI online backup")
    parser.add_argument("--include-chroma", action="store_true")
    parser.add_argument("--include-projects", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    out = run_backup(
        output_dir=args.output_dir,
        include_chroma=args.include_chroma,
        include_projects=args.include_projects,
    )
    print(f"Backup completed: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
