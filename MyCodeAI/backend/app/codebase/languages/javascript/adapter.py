import json
import re
from pathlib import Path
from typing import List, Optional

from backend.app.codebase.languages.base import (
    ImportInfo,
    LanguageAdapter,
    ParsedFile,
    SymbolInfo,
)

JS_SYMBOL_PATTERNS = [
    ("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)")),
    ("function", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)")),
    ("function", re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\(")),
]
JS_IMPORT_PATTERN = re.compile(r"""^\s*import\s+.*?\s+from\s+['"]([^'"]+)['"]""")


class JavaScriptAdapter(LanguageAdapter):
    """Language adapter for JavaScript / JSX."""

    @property
    def language_id(self) -> str:
        return "javascript"

    @property
    def display_name(self) -> str:
        return "JavaScript"

    @property
    def file_extensions(self) -> List[str]:
        return [".js", ".jsx", ".mjs", ".cjs"]

    def parse(self, source_code: str, file_path: str = "") -> ParsedFile:
        symbols: List[SymbolInfo] = []
        imports: List[ImportInfo] = []

        for line_no, line in enumerate(source_code.splitlines(), start=1):
            imp = JS_IMPORT_PATTERN.match(line)
            if imp:
                imports.append(ImportInfo(module=imp.group(1), line=line_no))
                continue
            for kind, pattern in JS_SYMBOL_PATTERNS:
                m = pattern.match(line)
                if m:
                    symbols.append(SymbolInfo(name=m.group(1), kind=kind, line=line_no))
                    break

        return ParsedFile(
            language=self.language_id,
            file_path=file_path,
            symbols=symbols,
            imports=imports,
        )

    def _read_package_json(self, project_path: Path) -> dict:
        pkg = project_path / "package.json"
        if not pkg.exists():
            return {}
        try:
            return json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def extract_dependencies(self, project_path: Path) -> List[str]:
        data = self._read_package_json(project_path)
        deps = list(data.get("dependencies", {}).keys())
        dev_deps = list(data.get("devDependencies", {}).keys())
        return deps + dev_deps

    def get_test_command(self, project_path: Path) -> Optional[str]:
        scripts = self._read_package_json(project_path).get("scripts", {})
        return "npm test" if "test" in scripts else None

    def get_build_command(self, project_path: Path) -> Optional[str]:
        scripts = self._read_package_json(project_path).get("scripts", {})
        return "npm run build" if "build" in scripts else None

    def get_lint_command(self, project_path: Path) -> Optional[str]:
        scripts = self._read_package_json(project_path).get("scripts", {})
        return "npm run lint" if "lint" in scripts else None
