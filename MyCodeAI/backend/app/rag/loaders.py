from dataclasses import dataclass, field
import io
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import docx
import pypdf

from backend.app.projects.manager import ProjectManager
from backend.app.rag.chunking import TextChunker
from backend.app.security.path_validator import PathValidator

DOCUMENT_EXTENSIONS: Set[str] = {".pdf", ".docx", ".txt", ".md"}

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
}

CODE_EXTENSION_LANGUAGE: Dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
    ".cs": "csharp",
    ".html": "html",
    ".css": "css",
    ".json": "json",
    ".sql": "sql",
    ".md": "markdown",
    ".yml": "yaml",
    ".yaml": "yaml",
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
        except Exception as exc:
            raise LoaderValidationError("Malformed or unreadable DOCX file.") from exc

        full_text = "\n\n".join(paragraphs).strip()
        if not full_text:
            raise LoaderValidationError("DOCX contains no extractable text.")

        chunks = self._chunker.split_text(full_text)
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
        excluded_dirs = {".git", "node_modules", ".venv", ".venv313", "__pycache__", "dist", "build"}
        for root_dir, dirnames, filenames in os.walk(validator.root, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in excluded_dirs and not (Path(root_dir) / d).is_symlink()
            )
            for fname in sorted(filenames):
                full_path = Path(root_dir) / fname
                if full_path.is_symlink() or fname in IGNORED_LOCKFILES:
                    continue
                rel_path = full_path.relative_to(validator.root).as_posix()
                ext = full_path.suffix.lower()
                language = CODE_EXTENSION_LANGUAGE.get(ext)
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
