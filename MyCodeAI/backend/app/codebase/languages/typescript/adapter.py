import re
from typing import List

from backend.app.codebase.languages.base import ImportInfo, ParsedFile, SymbolInfo
from backend.app.codebase.languages.javascript.adapter import (
    JS_IMPORT_PATTERN,
    JS_SYMBOL_PATTERNS,
    JavaScriptAdapter,
)

TS_EXTRA_PATTERNS = [
    ("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][A-Za-z0-9_$]*)")),
    ("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=")),
    ("enum", re.compile(r"^\s*(?:export\s+)?enum\s+([A-Za-z_$][A-Za-z0-9_$]*)")),
]


class TypeScriptAdapter(JavaScriptAdapter):
    """Language adapter for TypeScript / TSX."""

    @property
    def language_id(self) -> str:
        return "typescript"

    @property
    def display_name(self) -> str:
        return "TypeScript"

    @property
    def file_extensions(self) -> List[str]:
        return [".ts", ".tsx"]

    def parse(self, source_code: str, file_path: str = "") -> ParsedFile:
        symbols: List[SymbolInfo] = []
        imports: List[ImportInfo] = []
        patterns = TS_EXTRA_PATTERNS + JS_SYMBOL_PATTERNS

        for line_no, line in enumerate(source_code.splitlines(), start=1):
            imp = JS_IMPORT_PATTERN.match(line)
            if imp:
                imports.append(ImportInfo(module=imp.group(1), line=line_no))
                continue
            for kind, pattern in patterns:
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
