from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from backend.app.codebase.languages.base import LanguageAdapter, LanguageStats
from backend.app.tools.search.search_files import iter_workspace_files


class LanguageRegistry:
    """Central registry for language adapters."""

    def __init__(self) -> None:
        self._adapters: Dict[str, LanguageAdapter] = {}

    def register(self, adapter: LanguageAdapter) -> None:
        self._adapters[adapter.language_id] = adapter

    def get(self, language_id: str) -> Optional[LanguageAdapter]:
        return self._adapters.get(language_id)

    def list_languages(self) -> List[str]:
        return list(self._adapters.keys())

    def detect_file(self, file_path: Path, first_line: str = "") -> Optional[LanguageAdapter]:
        for adapter in self._adapters.values():
            if adapter.detect(file_path, first_line):
                return adapter
        return None

    def analyze_project(self, project_path: Path) -> tuple[int, List[LanguageStats]]:
        counts: Counter[str] = Counter()
        total = 0

        for entry, _ in iter_workspace_files(project_path):
            first_line = ""
            try:
                with entry.open("r", encoding="utf-8", errors="ignore") as f:
                    first_line = f.readline()
            except OSError:
                pass
            adapter = self.detect_file(entry, first_line)
            if adapter:
                counts[adapter.language_id] += 1
                total += 1

        stats: List[LanguageStats] = []
        for lang_id, count in counts.most_common():
            adapter = self._adapters[lang_id]
            pct = round((count / total) * 100, 1) if total > 0 else 0.0
            stats.append(
                LanguageStats(
                    language_id=adapter.language_id,
                    display_name=adapter.display_name,
                    file_count=count,
                    percentage=pct,
                    test_command=adapter.get_test_command(project_path),
                    build_command=adapter.get_build_command(project_path),
                    lint_command=adapter.get_lint_command(project_path),
                )
            )
        return total, stats
