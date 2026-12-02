import ast
from pathlib import Path
from typing import List, Optional

from backend.app.codebase.languages.base import (
    ImportInfo,
    LanguageAdapter,
    ParsedFile,
    SymbolInfo,
)


class PythonAdapter(LanguageAdapter):
    """Language adapter for Python using stdlib ast."""

    @property
    def language_id(self) -> str:
        return "python"

    @property
    def display_name(self) -> str:
        return "Python"

    @property
    def file_extensions(self) -> List[str]:
        return [".py", ".pyi"]

    def detect(self, file_path: Path, first_line: str = "") -> bool:
        if super().detect(file_path, first_line):
            return True
        return first_line.startswith("#!") and "python" in first_line.lower()

    def parse(self, source_code: str, file_path: str = "") -> ParsedFile:
        symbols: List[SymbolInfo] = []
        imports: List[ImportInfo] = []

        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            return ParsedFile(language=self.language_id, file_path=file_path)

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(
                    SymbolInfo(
                        name=node.name,
                        kind="function",
                        line=node.lineno,
                        end_line=getattr(node, "end_lineno", None),
                    )
                )
            elif isinstance(node, ast.ClassDef):
                symbols.append(
                    SymbolInfo(
                        name=node.name,
                        kind="class",
                        line=node.lineno,
                        end_line=getattr(node, "end_lineno", None),
                    )
                )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(ImportInfo(module=alias.name, line=node.lineno))
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(ImportInfo(module=node.module, line=node.lineno))

        return ParsedFile(
            language=self.language_id,
            file_path=file_path,
            symbols=symbols,
            imports=imports,
        )

    def extract_dependencies(self, project_path: Path) -> List[str]:
        req = project_path / "requirements.txt"
        if req.exists():
            return [
                line.strip().split("==")[0].split(">=")[0]
                for line in req.read_text(encoding="utf-8", errors="ignore").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
        return []

    def get_test_command(self, project_path: Path) -> Optional[str]:
        if (project_path / "pytest.ini").exists() or (project_path / "pyproject.toml").exists():
            return "pytest"
        if (project_path / "tests").exists() or (project_path / "backend" / "tests").exists():
            return "pytest"
        return None

    def get_lint_command(self, project_path: Path) -> Optional[str]:
        return "ruff check ."
