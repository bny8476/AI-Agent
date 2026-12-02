from pathlib import Path
from typing import List

from pydantic import BaseModel

from backend.app.tools.search.search_files import iter_workspace_files

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".svg",
    ".pdf", ".zip", ".tar", ".gz", ".exe", ".dll", ".so", ".pyc",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3",
}


class CodeMatch(BaseModel):
    file: str
    line: int
    content: str


def search_code(
    workspace_root: str | Path,
    query: str,
    case_sensitive: bool = False,
    max_results: int = 50,
) -> List[CodeMatch]:
    """Search for matching lines across source files in the workspace."""
    needle = query if case_sensitive else query.lower()
    if not needle.strip():
        return []

    matches: List[CodeMatch] = []
    for entry, rel in iter_workspace_files(workspace_root):
        if entry.suffix.lower() in BINARY_EXTENSIONS:
            continue
        try:
            text = entry.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for line_no, line in enumerate(text.splitlines(), start=1):
            haystack = line if case_sensitive else line.lower()
            if needle in haystack:
                matches.append(CodeMatch(file=rel, line=line_no, content=line.strip()[:200]))
                if len(matches) >= max_results:
                    return matches
    return matches
