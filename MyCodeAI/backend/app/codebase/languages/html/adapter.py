import re
from typing import List

from backend.app.codebase.languages.base import (
    ImportInfo,
    LanguageAdapter,
    ParsedFile,
    SymbolInfo,
)
from backend.app.codebase.languages.javascript.adapter import JavaScriptAdapter

_SCRIPT_BLOCK_RE = re.compile(
    r"<script\b([^>]*)>([\s\S]*?)</script\s*>",
    re.IGNORECASE,
)
_SRC_ATTR_RE = re.compile(r"\bsrc\s*=", re.IGNORECASE)
_TYPE_ATTR_RE = re.compile(r"""\btype\s*=\s*(['"]?)([^'"\s>]+)\1""", re.IGNORECASE)
_JS_MIME_TYPES = {"text/javascript", "application/javascript", "module"}


class HtmlAdapter(LanguageAdapter):
    """Language adapter for HTML files with inline JavaScript symbol extraction."""

    def __init__(self) -> None:
        self._js = JavaScriptAdapter()

    @property
    def language_id(self) -> str:
        return "html"

    @property
    def display_name(self) -> str:
        return "HTML"

    @property
    def file_extensions(self) -> List[str]:
        return [".html", ".htm"]

    def extract_symbols(self, content: str, file_path: str) -> List[SymbolInfo]:
        symbols: List[SymbolInfo] = []
        for match in _SCRIPT_BLOCK_RE.finditer(content):
            attrs = match.group(1) or ""
            if _SRC_ATTR_RE.search(attrs):
                continue
            type_m = _TYPE_ATTR_RE.search(attrs)
            if type_m and type_m.group(2).lower() not in _JS_MIME_TYPES:
                continue

            script_body = match.group(2)
            if not script_body.strip():
                continue

            body_start_line = content[: match.start(2)].count("\n") + 1
            for sym in self._js.extract_symbols(script_body, file_path):
                symbols.append(
                    SymbolInfo(
                        name=sym.name,
                        kind=sym.kind,
                        line=sym.line + body_start_line - 1,
                        end_line=(
                            sym.end_line + body_start_line - 1
                            if sym.end_line is not None
                            else None
                        ),
                    )
                )
        return symbols

    def extract_imports(self, content: str, file_path: str) -> List[ImportInfo]:
        return []

    def parse(self, content: str, file_path: str) -> ParsedFile:
        return ParsedFile(
            path=file_path,
            language=self.language_id,
            symbols=self.extract_symbols(content, file_path),
            imports=[],
        )
