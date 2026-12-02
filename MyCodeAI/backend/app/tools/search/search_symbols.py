from pathlib import Path
from typing import List

from pydantic import BaseModel

from backend.app.codebase.languages import get_language_registry
from backend.app.tools.search.search_files import iter_workspace_files


class SymbolMatch(BaseModel):
    file: str
    line: int
    symbol: str
    kind: str


def search_symbols(
    workspace_root: str | Path,
    query: str,
    max_results: int = 50,
) -> List[SymbolMatch]:
    """Search for symbols across the workspace using registered LanguageAdapters."""
    needle = query.strip().lower()
    if not needle:
        return []

    registry = get_language_registry()
    matches: List[SymbolMatch] = []

    for entry, rel in iter_workspace_files(workspace_root):
        try:
            text = entry.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        first_line = text.splitlines()[0] if text else ""
        adapter = registry.detect_file(entry, first_line)
        if not adapter:
            continue

        for sym in adapter.extract_symbols(text, rel):
            if needle in sym.name.lower():
                matches.append(
                    SymbolMatch(
                        file=rel,
                        line=sym.line,
                        symbol=sym.name,
                        kind=sym.kind,
                    )
                )
                if len(matches) >= max_results:
                    return matches

    return matches
