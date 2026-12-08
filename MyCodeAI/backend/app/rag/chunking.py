from typing import Dict, List, Optional

from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

_LANGUAGE_MAP: Dict[str, Language] = {
    "python": Language.PYTHON,
    "javascript": Language.JS,
    "typescript": Language.TS,
    "java": Language.JAVA,
    "c": Language.C,
    "cpp": Language.CPP,
    "csharp": Language.CSHARP,
    "html": Language.HTML,
    "markdown": Language.MARKDOWN,
}


def _is_import_only_chunk(chunk: str, language: str) -> bool:
    """Return True when every non-empty, non-comment line is an import statement."""
    lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
    if not lines:
        return False

    in_multiline = False
    if language == "python":
        for ln in lines:
            if ln.startswith("#"):
                continue
            if in_multiline:
                if ")" in ln:
                    in_multiline = False
                continue
            if ln.startswith("import ") or ln.startswith("from "):
                if "(" in ln and ")" not in ln:
                    in_multiline = True
                continue
            return False
        return True

    if language in ("javascript", "typescript"):
        for ln in lines:
            if ln.startswith("//") or ln.startswith("/*") or ln.startswith("*"):
                continue
            if in_multiline:
                if "from " in ln or ";" in ln or "}" in ln:
                    in_multiline = False
                continue
            if ln.startswith("import ") or ln.startswith("import{") or ln.startswith("import\""):
                if "{" in ln and "}" not in ln:
                    in_multiline = True
                continue
            return False
        return True

    return False


def _merge_import_chunks(chunks: List[str], *, language: str, max_size: int) -> List[str]:
    """Merge leading/standalone import-only chunks into the following code chunk when it fits."""
    if len(chunks) <= 1 or language not in ("python", "javascript", "typescript"):
        return chunks

    merged: List[str] = []
    i = 0
    while i < len(chunks):
        curr = chunks[i]
        if i + 1 < len(chunks) and _is_import_only_chunk(curr, language):
            nxt = chunks[i + 1]
            combined = f"{curr}\n\n{nxt}"
            if len(combined) <= max_size:
                merged.append(combined)
                i += 2
                continue
        merged.append(curr)
        i += 1
    return merged


class TextChunker:
    """Shared text and code chunker using langchain-text-splitters."""

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 100) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be a positive integer.")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be >= 0 and less than chunk_size.")
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._default_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    def split_text(self, text: str, language: Optional[str] = None) -> List[str]:
        if not text or not text.strip():
            return []
        lang_key = (language or "").lower().strip()
        lang_enum = _LANGUAGE_MAP.get(lang_key)
        if lang_enum is not None:
            splitter = RecursiveCharacterTextSplitter.from_language(
                language=lang_enum,
                chunk_size=self._chunk_size,
                chunk_overlap=self._chunk_overlap,
            )
            raw_chunks = [c for c in splitter.split_text(text) if c.strip()]
            return _merge_import_chunks(raw_chunks, language=lang_key, max_size=self._chunk_size)
        return [c for c in self._default_splitter.split_text(text) if c.strip()]
