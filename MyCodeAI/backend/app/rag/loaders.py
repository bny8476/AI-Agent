import csv
import html
import io
import json
import os
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import docx
import pypdf

from backend.app.projects.manager import ProjectManager
from backend.app.rag.chunking import TextChunker
from backend.app.security.path_validator import PathValidator

DOCUMENT_EXTENSIONS: Set[str] = {
    ".pdf",
    ".docx",
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".html",
    ".htm",
}

MAX_EXTRACTED_CHARS = 500_000
MAX_CSV_ROWS = 10_000
MAX_CSV_COLS = 100
MAX_JSON_DEPTH = 20
MAX_JSON_ITEMS = 10_000
MAX_DOCX_TABLES = 50
MAX_DOCX_TABLE_ROWS = 500

IGNORED_LOCKFILES: Set[str] = {
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
    "Cargo.lock",
    "composer.lock",
    "Gemfile.lock",
    "bun.lock",
    "bun.lockb",
    "go.sum",
}

CODE_EXTENSION_LANGUAGE: Dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".hh": "cpp",
    ".cs": "csharp",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".rb": "ruby",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".dart": "dart",
    ".scala": "scala",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".sass": "scss",
    ".vue": "vue",
    ".svelte": "svelte",
    ".astro": "astro",
    ".json": "json",
    ".sql": "sql",
    ".md": "markdown",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".sh": "shell",
    ".bash": "shell",
    ".ps1": "powershell",
    ".bat": "batch",
    ".cmd": "batch",
    ".gradle": "groovy",
    ".csproj": "xml",
    ".sln": "xml",
    ".xml": "xml",
}

CODE_FILENAME_LANGUAGE: Dict[str, str] = {
    "Dockerfile": "dockerfile",
    "Makefile": "makefile",
    "GNUmakefile": "makefile",
    "Justfile": "justfile",
    "Jenkinsfile": "groovy",
    "CMakeLists.txt": "cmake",
    "requirements.txt": "text",
    "go.mod": "go",
    "Cargo.toml": "toml",
    "pyproject.toml": "toml",
    ".env.example": "dotenv",
    "nginx.conf": "nginx",
}


@dataclass(frozen=True)
class CodeLoadDiagnostics:
    eligible_files: int
    files_indexed: int
    chunks_indexed: int
    files_skipped_limit: int
    chunks_skipped_limit: int
    by_priority: Dict[int, int] = field(default_factory=dict)


def _classify_priority(rel_path: str) -> int:
    """Classify a relative workspace path into Priority 1 (app), 2 (config/docs), or 3 (tests)."""
    lower = rel_path.lower()
    parts = lower.split("/")
    name = parts[-1]
    if (
        "tests" in parts
        or "__tests__" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or ".test." in name
        or ".spec." in name
    ):
        return 3
    if (
        lower.startswith("backend/app/")
        or lower.startswith("frontend/src/")
        or (Path(name).suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".c", ".cpp", ".h", ".cs", ".sql"} and "docs" not in parts)
    ):
        return 1
    return 2


class LoaderError(Exception):
    """Base error for RAG document and code loaders."""


class LoaderValidationError(LoaderError):
    """Raised when a file or project fails validation."""


@dataclass(frozen=True)
class LoadedSegment:
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class DocumentLoader:
    """Extracts and chunks supported document formats (.pdf, .docx, .txt, .md)."""

    def __init__(
        self,
        *,
        max_file_size_bytes: int = 5 * 1024 * 1024,
        max_pages: int = 200,
        max_paragraphs: int = 5000,
        chunker: Optional[TextChunker] = None,
    ) -> None:
        self._max_size = max_file_size_bytes
        self._max_pages = max_pages
        self._max_paragraphs = max_paragraphs
        self._chunker = chunker or TextChunker()

    def load_bytes(
        self,
        data: bytes,
        *,
        filename: str,
        document_id: str,
    ) -> List[LoadedSegment]:
        if not filename or not document_id:
            raise LoaderValidationError("filename and document_id are required.")
        ext = Path(filename).suffix.lower()
        if ext not in DOCUMENT_EXTENSIONS:
            raise LoaderValidationError(f"Unsupported document type: '{ext or 'none'}'.")
        if len(data) == 0:
            raise LoaderValidationError("Document is empty.")
        if len(data) > self._max_size:
            raise LoaderValidationError("Document exceeds maximum allowed file size.")

        if ext == ".pdf":
            return self._load_pdf(data, filename=Path(filename).name, document_id=document_id)
        if ext == ".docx":
            return self._load_docx(data, filename=Path(filename).name, document_id=document_id)
        if ext == ".csv":
            return self._load_csv(data, filename=Path(filename).name, document_id=document_id)
        if ext == ".json":
            return self._load_json(data, filename=Path(filename).name, document_id=document_id)
        if ext in {".html", ".htm"}:
            return self._load_html(data, filename=Path(filename).name, document_id=document_id)
        return self._load_text(data, filename=Path(filename).name, document_id=document_id)

    def _load_text(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        text = data.decode("utf-8", errors="replace").strip()
        if not text:
            raise LoaderValidationError("Document contains no readable text.")
        chunks = self._chunker.split_text(text)
        return [
            LoadedSegment(
                text=chunk,
                metadata={
                    "document_id": document_id,
                    "filename": filename,
                    "chunk_index": idx,
                },
            )
            for idx, chunk in enumerate(chunks)
        ]

    def _load_pdf(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        if not data.startswith(b"%PDF-"):
            raise LoaderValidationError("Invalid PDF file signature.")
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            pages = reader.pages[: self._max_pages]
        except Exception as exc:
            raise LoaderValidationError("Malformed or unreadable PDF file.") from exc

        segments: List[LoadedSegment] = []
        chunk_idx = 0
        for page_num, page in enumerate(pages, start=1):
            try:
                page_text = (page.extract_text() or "").strip()
            except Exception:
                continue
            if not page_text:
                continue
            for chunk in self._chunker.split_text(page_text):
                segments.append(
                    LoadedSegment(
                        text=chunk,
                        metadata={
                            "document_id": document_id,
                            "filename": filename,
                            "page": page_num,
                            "chunk_index": chunk_idx,
                        },
                    )
                )
                chunk_idx += 1

        if not segments:
            raise LoaderValidationError("PDF contains no extractable text.")
        return segments

    def _load_docx(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        if not data.startswith(b"PK\x03\x04"):
            raise LoaderValidationError("Invalid DOCX file signature.")
        try:
            doc = docx.Document(io.BytesIO(data))
            paragraphs = [
                p.text.strip()
                for p in doc.paragraphs[: self._max_paragraphs]
                if p.text and p.text.strip()
            ]
            if len(doc.tables) > MAX_DOCX_TABLES:
                raise LoaderValidationError("DOCX exceeds maximum allowed table count.")
        except LoaderValidationError:
            raise
        except Exception as exc:
            raise LoaderValidationError("Malformed or unreadable DOCX file.") from exc

        sections: List[str] = []
        total_chars = 0

        def _append_section(text: str) -> None:
            nonlocal total_chars
            total_chars += len(text) + 2
            if total_chars > MAX_EXTRACTED_CHARS:
                raise LoaderValidationError("DOCX extracted text exceeds maximum allowed length.")
            sections.append(text)

        for p in paragraphs:
            _append_section(p)

        for table_idx, table in enumerate(doc.tables, start=1):
            if len(table.rows) > MAX_DOCX_TABLE_ROWS:
                raise LoaderValidationError("DOCX table exceeds maximum allowed row count.")
            raw_rows: List[List[str]] = []
            for row in table.rows:
                cells = [" ".join((cell.text or "").split()) for cell in row.cells]
                if any(cells):
                    raw_rows.append(cells)
            if not raw_rows:
                continue

            first_row = raw_rows[0]
            if all(c.replace(".", "", 1).lstrip("-").isdigit() for c in first_row if c):
                headers = [f"Column {i + 1}" for i in range(len(first_row))]
                data_rows = raw_rows
            else:
                headers = [c or f"Column {i + 1}" for i, c in enumerate(first_row)]
                data_rows = raw_rows[1:]

            table_lines = [f"Table {table_idx}"]
            for r_idx, r_cells in enumerate(data_rows, start=1):
                pairs = []
                for c_idx, val in enumerate(r_cells):
                    if not val:
                        continue
                    col_name = headers[c_idx] if c_idx < len(headers) else f"Column {c_idx + 1}"
                    pairs.append(f"{col_name}: {val}")
                if pairs:
                    table_lines.append(f"Row {r_idx}: " + " | ".join(pairs))
            if len(table_lines) > 1:
                _append_section("\n".join(table_lines))

        full_text = "\n\n".join(sections).strip()
        if not full_text:
            raise LoaderValidationError("DOCX contains no extractable text.")

        return self._segment_text(full_text, filename=filename, document_id=document_id)

    def _segment_text(self, text: str, *, filename: str, document_id: str) -> List[LoadedSegment]:
        chunks = self._chunker.split_text(text)
        return [
            LoadedSegment(
                text=chunk,
                metadata={
                    "document_id": document_id,
                    "filename": filename,
                    "chunk_index": idx,
                },
            )
            for idx, chunk in enumerate(chunks)
        ]

    def _load_csv(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        try:
            decoded = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise LoaderValidationError("CSV file must be valid UTF-8.") from exc

        if not decoded.strip():
            raise LoaderValidationError("CSV document contains no readable text.")

        lines: List[str] = []
        total_chars = 0
        try:
            reader = csv.reader(io.StringIO(decoded))
            headers: Optional[List[str]] = None
            data_rows = 0
            for raw_row in reader:
                if not any(cell.strip() for cell in raw_row):
                    continue
                if len(raw_row) > MAX_CSV_COLS:
                    raise LoaderValidationError("CSV exceeds maximum allowed column count.")
                if headers is None:
                    # Treat first non-empty row as header if any cell looks non-numeric; otherwise generic headers
                    if all(c.strip().replace(".", "", 1).lstrip("-").isdigit() for c in raw_row if c.strip()):
                        headers = [f"Column {i + 1}" for i in range(len(raw_row))]
                    else:
                        headers = [c.strip() or f"Column {i + 1}" for i, c in enumerate(raw_row)]
                        continue
                data_rows += 1
                if data_rows > MAX_CSV_ROWS:
                    raise LoaderValidationError("CSV exceeds maximum allowed row count.")
                pairs = []
                for idx, val in enumerate(raw_row):
                    col_name = headers[idx] if idx < len(headers) else f"Column {idx + 1}"
                    cleaned_val = val.strip()
                    if cleaned_val:
                        pairs.append(f"{col_name}: {cleaned_val}")
                if not pairs:
                    continue
                line = f"Row {data_rows}: " + "; ".join(pairs)
                total_chars += len(line) + 1
                if total_chars > MAX_EXTRACTED_CHARS:
                    raise LoaderValidationError("CSV extracted text exceeds maximum allowed length.")
                lines.append(line)
        except csv.Error as exc:
            raise LoaderValidationError("Malformed CSV file.") from exc

        if not lines:
            raise LoaderValidationError("CSV document contains no readable rows.")
        return self._segment_text("\n".join(lines), filename=filename, document_id=document_id)

    def _load_json(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        try:
            decoded = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise LoaderValidationError("JSON file must be valid UTF-8.") from exc

        try:
            parsed = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise LoaderValidationError("Malformed JSON file.") from exc

        lines: List[str] = []
        state = {"items": 0, "chars": 0}

        def _append_line(line: str) -> None:
            state["chars"] += len(line) + 1
            if state["chars"] > MAX_EXTRACTED_CHARS:
                raise LoaderValidationError("JSON extracted text exceeds maximum allowed length.")
            lines.append(line)

        def _walk(node: Any, prefix: str, depth: int) -> None:
            if depth > MAX_JSON_DEPTH:
                raise LoaderValidationError("JSON exceeds maximum allowed nesting depth.")
            state["items"] += 1
            if state["items"] > MAX_JSON_ITEMS:
                raise LoaderValidationError("JSON exceeds maximum allowed item count.")

            if isinstance(node, dict):
                if not node:
                    _append_line(f"{prefix}: {{}}" if prefix else "{}")
                    return
                for k, v in node.items():
                    key_str = str(k)
                    next_prefix = f"{prefix}.{key_str}" if prefix else key_str
                    _walk(v, next_prefix, depth + 1)
            elif isinstance(node, list):
                if not node:
                    _append_line(f"{prefix}: []" if prefix else "[]")
                    return
                for idx, item in enumerate(node):
                    next_prefix = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
                    _walk(item, next_prefix, depth + 1)
            else:
                if node is None:
                    val_str = "null"
                elif isinstance(node, bool):
                    val_str = "true" if node else "false"
                else:
                    val_str = str(node)
                _append_line(f"{prefix}: {val_str}" if prefix else f"Value: {val_str}")

        _walk(parsed, "", 0)
        if not lines:
            raise LoaderValidationError("JSON document contains no readable content.")
        return self._segment_text("\n".join(lines), filename=filename, document_id=document_id)

    def _load_html(self, data: bytes, *, filename: str, document_id: str) -> List[LoadedSegment]:
        try:
            decoded = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise LoaderValidationError("HTML file must be valid UTF-8.") from exc

        class _TextExtractor(HTMLParser):
            _SKIP_TAGS = {"script", "style", "noscript", "svg"}
            _BLOCK_TAGS = {
                "p", "div", "h1", "h2", "h3", "h4", "h5", "h6",
                "li", "tr", "td", "th", "br", "section", "article",
            }

            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self._skip_depth = 0
                self.parts: List[str] = []
                self.chars = 0

            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                t = tag.lower()
                if t in self._SKIP_TAGS:
                    self._skip_depth += 1
                elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
                    self._add("\n")

            def handle_endtag(self, tag: str) -> None:
                t = tag.lower()
                if t in self._SKIP_TAGS and self._skip_depth > 0:
                    self._skip_depth -= 1
                elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
                    self._add("\n")

            def handle_data(self, content: str) -> None:
                if self._skip_depth > 0 or not content:
                    return
                cleaned = " ".join(html.unescape(content).split())
                if cleaned:
                    self._add(cleaned + " ")

            def _add(self, s: str) -> None:
                self.chars += len(s)
                if self.chars > MAX_EXTRACTED_CHARS:
                    raise LoaderValidationError("HTML extracted text exceeds maximum allowed length.")
                self.parts.append(s)

        extractor = _TextExtractor()
        try:
            extractor.feed(decoded)
            extractor.close()
        except LoaderValidationError:
            raise
        except Exception as exc:
            raise LoaderValidationError("Malformed HTML file.") from exc

        raw_text = "".join(extractor.parts)
        normalized_lines = [" ".join(line.split()) for line in raw_text.splitlines()]
        full_text = "\n".join(line for line in normalized_lines if line).strip()
        if not full_text:
            raise LoaderValidationError("HTML document contains no readable text.")
        return self._segment_text(full_text, filename=filename, document_id=document_id)


class CodeLoader:
    """Safely enumerates and chunks source-code files inside an owned project workspace."""

    def __init__(
        self,
        *,
        project_manager: Optional[ProjectManager] = None,
        chunker: Optional[TextChunker] = None,
        max_files: int = 200,
        max_chunks: int = 2000,
    ) -> None:
        self._projects = project_manager or ProjectManager()
        self._chunker = chunker or TextChunker()
        self._max_files = max_files
        self._max_chunks = max_chunks
        self.last_diagnostics: Optional[CodeLoadDiagnostics] = None

    def load_project(self, project_id: str, *, owner_id: str) -> List[LoadedSegment]:
        project = self._projects.get_project(project_id, owner_id=owner_id)
        validator = PathValidator(project.workspace_path)

        candidates: List[tuple[int, str, str, str]] = []
        excluded_dirs = {
            ".git",
            "node_modules",
            ".venv",
            ".venv313",
            "venv",
            "__pycache__",
            "dist",
            "build",
            ".next",
            "coverage",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".tox",
            ".turbo",
            ".nuxt",
            ".svelte-kit",
            "target",
            "vendor",
        }
        for root_dir, dirnames, filenames in os.walk(validator.root, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in excluded_dirs and not (Path(root_dir) / d).is_symlink()
            )
            for fname in sorted(filenames):
                full_path = Path(root_dir) / fname
                if full_path.is_symlink() or fname in IGNORED_LOCKFILES:
                    continue
                if fname == ".env" or (fname.startswith(".env.") and fname != ".env.example"):
                    continue
                rel_path = full_path.relative_to(validator.root).as_posix()
                ext = full_path.suffix.lower()
                language = CODE_FILENAME_LANGUAGE.get(fname) or CODE_EXTENSION_LANGUAGE.get(ext)
                if language is None:
                    continue
                candidates.append((_classify_priority(rel_path), rel_path, ext, language))

        candidates.sort(key=lambda item: (item[0], item[1]))

        segments: List[LoadedSegment] = []
        files_indexed = 0
        files_skipped_limit = 0
        chunks_skipped_limit = 0
        by_priority: Dict[int, int] = {1: 0, 2: 0, 3: 0}

        for priority, rel_path, ext, language in candidates:
            if files_indexed >= self._max_files or len(segments) >= self._max_chunks:
                files_skipped_limit += 1
                continue
            try:
                safe_path = validator.validate_file(rel_path)
                content = safe_path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            if not content.strip():
                continue

            chunks = self._chunker.split_text(content, language=language)
            remaining = self._max_chunks - len(segments)
            if remaining <= 0:
                files_skipped_limit += 1
                chunks_skipped_limit += len(chunks)
                continue

            taken = chunks[:remaining]
            if len(taken) < len(chunks):
                chunks_skipped_limit += len(chunks) - len(taken)

            files_indexed += 1
            by_priority[priority] = by_priority.get(priority, 0) + len(taken)
            for idx, chunk in enumerate(taken):
                segments.append(
                    LoadedSegment(
                        text=chunk,
                        metadata={
                            "project_id": project_id,
                            "file_path": rel_path,
                            "extension": ext,
                            "language": language,
                            "chunk_index": idx,
                            "priority": priority,
                        },
                    )
                )

        self.last_diagnostics = CodeLoadDiagnostics(
            eligible_files=len(candidates),
            files_indexed=files_indexed,
            chunks_indexed=len(segments),
            files_skipped_limit=files_skipped_limit,
            chunks_skipped_limit=chunks_skipped_limit,
            by_priority=by_priority,
        )
        return segments
