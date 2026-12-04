from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

from backend.app.agent.tool_registry import ToolRegistry
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError

_STOP_WORDS: Set[str] = {
    "the", "and", "for", "with", "this", "that", "how", "what", "where",
    "when", "why", "does", "work", "works", "explain", "show", "find",
    "project", "code", "file", "files", "in", "of", "to", "a", "an", "is", "are",
}

_SOURCE_EXTENSIONS: Set[str] = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".sql",
}


@dataclass
class RankedFile:
    path: str
    score: int
    reasons: List[str] = field(default_factory=list)


@dataclass
class RetrievalMetadata:
    candidate_count: int
    selected_count: int
    selected_paths: List[str]
    scores: Dict[str, int]
    reasons: Dict[str, List[str]]
    truncated_count: int


def _extract_keywords(query: str, max_keywords: int = 6) -> List[str]:
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", query.lower())
    seen: Set[str] = set()
    keywords: List[str] = []
    for tok in tokens:
        if tok not in _STOP_WORDS and tok not in seen:
            seen.add(tok)
            keywords.append(tok)
            if len(keywords) >= max_keywords:
                break
    return keywords


class ContextBuilder:
    """Retrieves and ranks codebase context for a registered project."""

    def __init__(
        self,
        project_manager: Optional[ProjectManager] = None,
        tool_registry: Optional[ToolRegistry] = None,
    ) -> None:
        self._projects = project_manager or ProjectManager()
        self._tools = tool_registry or ToolRegistry()

    def build_with_metadata(
        self,
        project_id: Optional[str],
        query: str,
        owner_id: Optional[str] = None,
        max_files: int = 5,
        max_chars_per_file: int = 4000,
        max_total_chars: int = 16000,
    ) -> Tuple[str, Optional[RetrievalMetadata]]:
        if not project_id:
            return "", None

        try:
            project = self._projects.get_project(project_id, owner_id=owner_id)
        except ProjectNotFoundError:
            return f"[Project '{project_id}' was not found in the workspace registry.]", None

        workspace_root = project.workspace_path
        keywords = _extract_keywords(query)

        all_files: List[str] = self._tools.execute(
            "search_files", workspace_root, query="", max_results=60
        )

        scores: Dict[str, int] = {}
        reasons: Dict[str, List[str]] = {}
        symbol_lines: List[str] = []
        code_lines: List[str] = []

        def _add_score(path: str, pts: int, reason: str) -> None:
            scores[path] = scores.get(path, 0) + pts
            reasons.setdefault(path, [])
            if reason not in reasons[path]:
                reasons[path].append(reason)

        for kw in keywords:
            for f in self._tools.execute("search_files", workspace_root, query=kw, max_results=15):
                stem = Path(f).stem.lower()
                if stem == kw:
                    _add_score(f, 10, f"exact_filename:{kw}")
                else:
                    _add_score(f, 4, f"path_match:{kw}")

            for sym in self._tools.execute("search_symbols", workspace_root, query=kw, max_results=15):
                symbol_lines.append(f"- {sym.kind} `{sym.symbol}` in `{sym.file}:{sym.line}`")
                if sym.symbol.lower() == kw:
                    _add_score(sym.file, 12, f"exact_symbol:{kw}")
                else:
                    _add_score(sym.file, 6, f"symbol_match:{kw}")

            for match in self._tools.execute("search_code", workspace_root, query=kw, max_results=15):
                code_lines.append(f"- `{match.file}:{match.line}`: {match.content.strip()}")
                _add_score(match.file, 8, f"code_match:{kw}")

        for f in list(scores.keys()):
            if Path(f).suffix.lower() in _SOURCE_EXTENSIONS:
                _add_score(f, 2, "source_language")

        ranked = sorted(
            (RankedFile(path=p, score=s, reasons=reasons[p]) for p, s in scores.items()),
            key=lambda r: (-r.score, r.path),
        )

        sections: List[str] = [
            f"## Project Context: {project.name} (id: {project.project_id})",
        ]
        if all_files:
            sections.append("### Project Files (sample)\n" + "\n".join(f"- `{f}`" for f in all_files[:20]))
        if symbol_lines:
            sections.append("### Matching Symbols\n" + "\n".join(symbol_lines[:15]))
        if code_lines:
            sections.append("### Matching Code Lines\n" + "\n".join(code_lines[:15]))

        snippets: List[str] = []
        selected_paths: List[str] = []
        truncated_count = 0
        used_chars = sum(len(s) for s in sections)

        for rf in ranked[:max_files]:
            if used_chars >= max_total_chars:
                break
            try:
                content = self._tools.execute(
                    "read_file", workspace_root, relative_path=rf.path
                )
            except Exception:
                continue

            remaining = max_total_chars - used_chars
            limit = min(max_chars_per_file, remaining)
            if limit <= 0:
                break
            if len(content) > limit:
                truncated_count += 1
            snippet = f"#### `{rf.path}` (score: {rf.score})\n```\n{content[:limit]}\n```"
            snippets.append(snippet)
            selected_paths.append(rf.path)
            used_chars += len(snippet)

        if snippets:
            sections.append("### Relevant Source Files\n" + "\n\n".join(snippets))

        meta = RetrievalMetadata(
            candidate_count=len(ranked),
            selected_count=len(selected_paths),
            selected_paths=selected_paths,
            scores={r.path: r.score for r in ranked},
            reasons={r.path: r.reasons for r in ranked},
            truncated_count=truncated_count,
        )
        return "\n\n".join(sections), meta

    def build(
        self,
        project_id: Optional[str],
        query: str,
        owner_id: Optional[str] = None,
        max_files: int = 5,
        max_chars_per_file: int = 4000,
        max_total_chars: int = 16000,
    ) -> str:
        context, _ = self.build_with_metadata(
            project_id=project_id,
            query=query,
            owner_id=owner_id,
            max_files=max_files,
            max_chars_per_file=max_chars_per_file,
            max_total_chars=max_total_chars,
        )
        return context
