from pathlib import Path
from typing import Iterator, List

from pydantic import BaseModel

from backend.app.security.path_validator import PathValidationError, PathValidator


class FileMatch(BaseModel):
    path: str
    name: str


def iter_workspace_files(
    workspace_root: str | Path,
    max_depth: int = 12,
) -> Iterator[tuple[Path, str]]:
    """Yield (absolute_path, relative_posix_path) for safe, non-ignored files."""
    validator = PathValidator(workspace_root)
    root = validator.root
    visited_dirs: set[Path] = {root}

    def _walk(directory: Path, depth: int) -> Iterator[tuple[Path, str]]:
        if depth > max_depth:
            return
        try:
            entries = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            return
        for entry in entries:
            if entry.is_dir():
                if validator.is_ignored_dir(entry.name) or not validator.validate_directory(entry):
                    continue
                resolved_dir = entry.resolve()
                if resolved_dir in visited_dirs:
                    continue
                visited_dirs.add(resolved_dir)
                yield from _walk(entry, depth + 1)
            else:
                rel = entry.relative_to(root).as_posix()
                try:
                    validator.resolve_safe_path(rel)
                except PathValidationError:
                    continue
                yield entry, rel

    yield from _walk(root, 0)


def search_files(workspace_root: str | Path, query: str, max_results: int = 50) -> List[FileMatch]:
    """Search for files whose relative path or name matches the query."""
    needle = query.strip().lower()
    if not needle:
        return []

    matches: List[FileMatch] = []
    for entry, rel in iter_workspace_files(workspace_root):
        if needle in rel.lower():
            matches.append(FileMatch(path=rel, name=entry.name))
            if len(matches) >= max_results:
                break
    return matches
