"""Deterministic release packaging script (excludes secrets, DBs, backups, and runtime data)."""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

from backend.app.config.settings import PROJECT_ROOT

EXCLUDED_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "data",
    "MyCodeAI_backups",
}

EXCLUDED_FILE_SUFFIXES = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".bak",
    ".log",
)

DETERMINISTIC_ZIP_DATE = (2026, 1, 1, 0, 0, 0)


def _is_excluded(rel_path: Path) -> bool:
    parts = rel_path.parts
    for part in parts[:-1]:
        if part in EXCLUDED_DIR_NAMES or part.startswith(".venv"):
            return True
    name = rel_path.name
    if name in EXCLUDED_DIR_NAMES or name.startswith(".venv"):
        return True
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith(EXCLUDED_FILE_SUFFIXES):
        return True
    return False


def build_release_archive(
    output_zip: Path,
    *,
    project_root: Path = PROJECT_ROOT,
    overwrite: bool = False,
) -> tuple[Path, int]:
    root = project_root.resolve()
    out = output_zip.resolve()
    if out.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing archive: {out}")

    out.parent.mkdir(parents=True, exist_ok=True)
    files_to_pack: list[tuple[Path, str]] = []

    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            try:
                resolved = path.resolve()
                resolved.relative_to(root)
            except Exception:
                continue
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_excluded(rel):
            continue
        files_to_pack.append((path, rel.as_posix()))

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in files_to_pack:
            info = zipfile.ZipInfo(arcname, date_time=DETERMINISTIC_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, src.read_bytes())

    return out, len(files_to_pack)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build deterministic MyCodeAI release archive")
    parser.add_argument("output_zip", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)

    out, count = build_release_archive(args.output_zip, overwrite=args.overwrite)
    print(f"Release archive created: {out} ({count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
