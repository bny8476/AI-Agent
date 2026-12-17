from collections import deque
import logging
import os
from pathlib import Path
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from typing import List, Optional
from pydantic import BaseModel

from backend.app.api.dependencies import (
    get_llm_provider,
    get_project_manager,
    get_rag_retrieval_service,
)
from backend.app.api.routes.terminal import get_terminal_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import Settings, get_settings
from backend.app.database.models import User
from backend.app.harness import AgentHarness
from backend.app.llm.base import ChatMessage as LLMChatMessage
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.rag.retrieval import RAGRetrievalService
from backend.app.security.path_validator import PathValidationError, PathValidator
from backend.app.terminal.session_manager import TerminalNotFoundError, TerminalSessionManager
from backend.app.tools.edit.safe_editor import (
    ApplyChangeInput,
    ApplyResult,
    DiffProposalError,
    DiffProposalRecord,
    FileChangeInput,
    FileChangeProposal,
    HunkDiffManager,
    apply_file_changes,
    propose_file_changes,
)
from backend.app.tools.testing.test_runner import (
    TestDiscoveryResult,
    TestRunResult,
    discover_project_tests,
    run_project_tests,
)
from backend.app.llm.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.models.chat import ChatRequest, ChatResponse

logger = logging.getLogger("mycodeai.codex")
router = APIRouter(prefix="/api", tags=["codex"])

_EXCLUDED_DIRS = {".git", "node_modules", ".venv", ".venv313", "__pycache__", "dist", "build"}
_ALLOWED_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".json",
    ".yaml", ".yml", ".css", ".html", ".sql", ".txt",
}
_MAX_FILE_BYTES = 32 * 1024
_MAX_SCAN_BYTES = 2 * 1024 * 1024
_SCAN_CHUNK_BYTES = 8192
_MAX_LINE_CHARS = 500
_MAX_CANDIDATE_WINDOWS = 20
_STOP_WORDS = {
    "the", "and", "for", "with", "this", "that", "from", "how", "what", "where",
    "when", "does", "work", "find", "explain", "show", "def", "class", "function",
    "return", "import", "into", "about", "are", "is", "in", "on", "to", "of", "a", "an",
}


def _is_sensitive_file(path: Path) -> bool:
    name = path.name.lower()
    if name == ".env" or name.startswith(".env."):
        return True
    if name.endswith((".key", ".pem", ".db", ".sqlite", ".sqlite3")):
        return True
    if "credentials" in name or "secret" in name:
        return True
    return False


def _extract_query_terms(query: str) -> List[str]:
    tokens = re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
    seen = set()
    terms: List[str] = []
    for tok in tokens:
        if tok not in _STOP_WORDS and tok not in seen:
            seen.add(tok)
            terms.append(tok)
    return terms


def _extract_relevant_excerpt_streaming(
    fpath: Path,
    terms: List[str],
    max_excerpt_chars: int = 4000,
    context_lines: int = 15,
) -> tuple[Optional[str], bool, bool, bool]:
    """Stream an oversized file up to 2 MB.

    Returns (excerpt_or_none, used_relevant, scan_truncated, found_null_byte).
    """
    before_buf: deque[tuple[int, str]] = deque(maxlen=context_lines)
    fallback_lines: List[str] = []
    fallback_chars = 0
    windows: List[dict] = []
    active_win: Optional[dict] = None
    after_remaining = 0
    bytes_scanned = 0
    scan_truncated = False
    line_no = 0
    carry = b""
    term_groups = [(t, _expand_query_term_variants(t)) for t in terms if t]

    def _finish_active(win: dict) -> None:
        if len(windows) < _MAX_CANDIDATE_WINDOWS:
            windows.append(win)
        else:
            min_idx = min(range(len(windows)), key=lambda i: (windows[i]["score"], -windows[i]["start"]))
            if win["score"] > windows[min_idx]["score"]:
                windows[min_idx] = win

    def _process_line(raw_line: bytes) -> None:
        nonlocal line_no, active_win, after_remaining, fallback_chars
        line_no += 1
        text_line = raw_line.decode("utf-8", errors="ignore").rstrip("\r\n")
        if len(text_line) > _MAX_LINE_CHARS:
            text_line = text_line[:_MAX_LINE_CHARS] + "..."

        if fallback_chars < 2500:
            entry = f"{line_no}: {text_line}"
            if fallback_chars + len(entry) + 1 <= 2500 or not fallback_lines:
                fallback_lines.append(entry)
                fallback_chars += len(entry) + 1

        score = (
            sum(1 for _, variants in term_groups if any(_line_matches_variant(text_line, v) for v in variants))
            if term_groups
            else 0
        )

        if score > 0:
            if active_win is None:
                lines_map = {ln: txt for ln, txt in before_buf}
                lines_map[line_no] = text_line
                start_ln = before_buf[0][0] if before_buf else line_no
                active_win = {
                    "score": score,
                    "start": start_ln,
                    "end": line_no,
                    "lines": lines_map,
                }
            else:
                active_win["score"] = max(active_win["score"], score)
                active_win["end"] = line_no
                active_win["lines"][line_no] = text_line
            after_remaining = context_lines
        elif after_remaining > 0 and active_win is not None:
            active_win["end"] = line_no
            active_win["lines"][line_no] = text_line
            after_remaining -= 1
            if after_remaining == 0:
                _finish_active(active_win)
                active_win = None

        before_buf.append((line_no, text_line))

    with open(fpath, "rb") as f:
        while bytes_scanned < _MAX_SCAN_BYTES:
            to_read = min(_SCAN_CHUNK_BYTES, _MAX_SCAN_BYTES - bytes_scanned)
            chunk = f.read(to_read)
            if not chunk:
                break
            if b"\x00" in chunk:
                return None, False, scan_truncated, True
            bytes_scanned += len(chunk)
            if bytes_scanned >= _MAX_SCAN_BYTES:
                # Check if more bytes remain
                if f.read(1):
                    scan_truncated = True

            data = carry + chunk
            parts = data.split(b"\n")
            carry = parts.pop()
            if len(carry) > _MAX_LINE_CHARS * 4:
                # Prevent unbounded carry on giant single-line files
                carry = carry[: _MAX_LINE_CHARS * 4]
            for part in parts:
                _process_line(part)

        if carry:
            _process_line(carry)

    if active_win is not None:
        _finish_active(active_win)

    if not windows:
        if not fallback_lines:
            return "", False, scan_truncated, False
        fallback_lines.append("... [Fallback excerpt: file exceeded 32 KB limit]")
        return "\n".join(fallback_lines), False, scan_truncated, False

    # Prioritize strongest matches, then merge & format in ascending line order
    ranked = sorted(windows, key=lambda w: (-w["score"], w["start"]))
    selected: List[dict] = []
    est_chars = 0
    for w in ranked:
        w_chars = sum(len(f"{ln}: {txt}") + 1 for ln, txt in w["lines"].items())
        if est_chars + w_chars > max_excerpt_chars and selected:
            continue
        selected.append(w)
        est_chars += w_chars

    selected.sort(key=lambda w: w["start"])
    merged_lines: dict[int, str] = {}
    for w in selected:
        merged_lines.update(w["lines"])

    out_parts: List[str] = []
    chars = 0
    prev_ln: Optional[int] = None
    for ln in sorted(merged_lines):
        if prev_ln is not None and ln > prev_ln + 1:
            sep = "... [omitted] ..."
            if chars + len(sep) + 1 > max_excerpt_chars - 60:
                break
            out_parts.append(sep)
            chars += len(sep) + 1
        entry = f"{ln}: {merged_lines[ln]}"
        if chars + len(entry) + 1 > max_excerpt_chars - 60 and out_parts:
            out_parts.append("... [Truncated: excerpt reached 4,000-char limit]")
            return "\n".join(out_parts), True, scan_truncated, False
        out_parts.append(entry)
        chars += len(entry) + 1
        prev_ln = ln

    out_parts.append("... [Truncated: file exceeded 32 KB limit]")
    return "\n".join(out_parts), True, scan_truncated, False


def _expand_query_term_variants(term: str) -> List[str]:
    """Return original term plus safe, dependency-free normalized variants."""
    t = term.strip().lower()
    if not t:
        return []
    variants = [t]
    if len(t) >= 5:
        if t.endswith("ing"):
            stem = t[:-3]
            if len(stem) >= 3:
                variants.append(stem)
                if len(stem) >= 4 and stem[-1] == stem[-2] and stem[-1] not in "aeiouy":
                    variants.append(stem[:-1])
                if stem[-1] not in "aeiouy":
                    variants.append(stem + "e")
        elif t.endswith("ed"):
            stem = t[:-2]
            if len(stem) >= 3:
                variants.append(stem)
                variants.append(t[:-1])
        elif t.endswith("s") and not t.endswith("ss"):
            variants.append(t[:-1])
    return list(dict.fromkeys(variants))


def _line_matches_variant(line: str, variant: str) -> bool:
    """Match variant against camelCase/PascalCase/snake_case identifier components and text tokens."""
    norm_line = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", line)
    norm_line = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", norm_line).replace("_", " ").replace("-", " ").lower()
    tokens = set(re.findall(r"[a-z0-9]+", norm_line))
    if variant in tokens:
        return True
    if len(variant) >= 4 and f"{variant}s" in tokens:
        return True
    if len(variant) >= 8 and variant in line.lower():
        return True
    return False


def _extract_relevant_excerpt(
    text: str,
    terms: List[str],
    max_excerpt_chars: int = 4000,
    context_lines: int = 15,
) -> tuple[str, bool]:
    """Return (excerpt, used_relevant_matches) with 1-based line numbers."""
    lines = text.splitlines()
    if not lines:
        return "", False

    term_groups = [(t, _expand_query_term_variants(t)) for t in terms if t]
    matched_indices = [
        idx for idx, line in enumerate(lines)
        if term_groups and any(_line_matches_variant(line, v) for _, variants in term_groups for v in variants)
    ]
    if not matched_indices:
        # Bounded fallback excerpt
        out: List[str] = []
        chars = 0
        for idx, line in enumerate(lines):
            entry = f"{idx + 1}: {line}"
            if chars + len(entry) + 1 > min(2500, max_excerpt_chars) and out:
                break
            out.append(entry)
            chars += len(entry) + 1
        out.append("... [Fallback excerpt: file exceeded 32 KB limit]")
        return "\n".join(out), False

    windows: List[List[int]] = []
    for idx in matched_indices:
        start = max(0, idx - context_lines)
        end = min(len(lines), idx + context_lines + 1)
        if windows and start <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], end)
        else:
            windows.append([start, end])

    _generic_terms = {"task", "tasks", "item", "items", "data", "code", "file", "list", "app"}

    def _window_sort_key(win: List[int]) -> tuple[int, int, int, int]:
        w_text = "\n".join(lines[win[0]:win[1]])
        matched = [orig for orig, variants in term_groups if any(_line_matches_variant(w_text, v) for v in variants)]
        specific_hits = sum(1 for t in matched if t not in _generic_terms)
        return (-specific_hits, -len(matched), -sum(len(t) for t in matched), win[0])

    windows.sort(key=_window_sort_key)

    out_parts: List[str] = []
    chars = 0
    for w_idx, (start, end) in enumerate(windows):
        if w_idx > 0:
            sep = "... [omitted] ..."
            if chars + len(sep) + 1 > max_excerpt_chars:
                break
            out_parts.append(sep)
            chars += len(sep) + 1
        for idx in range(start, end):
            entry = f"{idx + 1}: {lines[idx]}"
            if chars + len(entry) + 1 > max_excerpt_chars - 60 and out_parts:
                out_parts.append("... [Truncated: excerpt reached 4,000-char limit]")
                return "\n".join(out_parts), True
            out_parts.append(entry)
            chars += len(entry) + 1

    out_parts.append("... [Truncated: file exceeded 32 KB limit]")
    return "\n".join(out_parts), True


def read_workspace_context(
    workspace_root: str,
    query: str,
    max_files: int = 8,
    max_chars: int = 12000,
) -> str:
    root = Path(workspace_root).resolve()
    if not root.is_dir():
        return ""

    terms = _extract_query_terms(query)
    q_lower = query.lower()
    wants_arch = any(w in q_lower for w in ("architecture", "overview", "structure", "readme"))
    wants_test = any(w in q_lower for w in ("test", "tests", "pytest", "spec"))
    wants_repair = any(w in q_lower for w in ("fix", "error", "bug", "broken", "not working", "analyze", "debug"))

    candidates = []
    all_rel_paths: List[str] = []
    stats = {
        "discovered": 0,
        "eligible": 0,
        "read": 0,
        "included": 0,
        "truncated_large_file": 0,
        "relevant_excerpts": 0,
        "fallback_excerpts": 0,
        "scan_truncated": 0,
        "skipped_extension": 0,
        "skipped_size": 0,
        "skipped_sensitive": 0,
        "skipped_decode": 0,
        "skipped_symlink": 0,
        "skipped_null_byte": 0,
        "skipped_path": 0,
        "skipped_read_error": 0,
    }
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in _EXCLUDED_DIRS and not (Path(dirpath) / d).is_symlink()
        ]
        for fname in sorted(filenames):
            stats["discovered"] += 1
            fpath = Path(dirpath) / fname
            if fpath.is_symlink():
                stats["skipped_symlink"] += 1
                continue
            try:
                resolved = fpath.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                stats["skipped_path"] += 1
                continue
            if _is_sensitive_file(fpath):
                stats["skipped_sensitive"] += 1
                continue
            if fpath.suffix.lower() not in _ALLOWED_EXTS:
                stats["skipped_extension"] += 1
                continue
            try:
                size = fpath.stat().st_size
            except OSError:
                stats["skipped_read_error"] += 1
                continue
            if size == 0:
                stats["skipped_size"] += 1
                continue
            is_truncated = size > _MAX_FILE_BYTES
            if is_truncated:
                stats["truncated_large_file"] += 1
            stats["eligible"] += 1
            if is_truncated:
                try:
                    excerpt, used_relevant, scan_trunc, found_null = _extract_relevant_excerpt_streaming(
                        fpath, terms
                    )
                except OSError:
                    stats["skipped_read_error"] += 1
                    continue
                if found_null:
                    stats["skipped_null_byte"] += 1
                    continue
                if scan_trunc:
                    stats["scan_truncated"] += 1
                text = excerpt or ""
                if used_relevant:
                    stats["relevant_excerpts"] += 1
                else:
                    stats["fallback_excerpts"] += 1
            else:
                try:
                    raw = fpath.read_bytes()
                except OSError:
                    stats["skipped_read_error"] += 1
                    continue
                if b"\x00" in raw:
                    stats["skipped_null_byte"] += 1
                    continue
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    stats["skipped_decode"] += 1
                    continue
            stats["read"] += 1

            rel = fpath.relative_to(root).as_posix()
            all_rel_paths.append(rel)
            rel_lower = rel.lower()
            stem_lower = fpath.stem.lower()
            head_lower = text[:4096].lower()

            score = 0
            for term in terms:
                if term in rel_lower:
                    score += 10
                if term == stem_lower:
                    score += 8
                if term in head_lower:
                    score += 3
                if re.search(rf"\b(def|class|function)\s+{re.escape(term)}\b", head_lower):
                    score += 6
            if wants_arch and ("readme" in stem_lower or "main" in stem_lower):
                score += 12
            if wants_test and ("test" in rel_lower or "spec" in rel_lower):
                score += 12
            if wants_repair and fname.lower() in {"package.json", "index.html", "app.js", "app.ts", "app.tsx", "main.py", "style.css", "styles.css"}:
                score += 8

            candidates.append((score, rel, text))

    candidates.sort(key=lambda item: (-item[0], item[1]))

    parts: List[str] = []
    total_chars = 0
    for _, rel, text in candidates[:max_files]:
        block = f"[Workspace File: {rel}]\n{text.rstrip()}\n"
        if total_chars + len(block) > max_chars and parts:
            break
        if len(block) > max_chars:
            marker = "\n... [Truncated: file exceeded 32 KB limit]\n"
            block = block[: max_chars - len(marker)] + marker
        parts.append(block)
        total_chars += len(block)
        stats["included"] += 1

    if all_rel_paths and total_chars < max_chars:
        tree_preview = "\n".join(f"- {p}" for p in all_rel_paths[:40])
        parts.append(f"[Workspace Structure]\n{tree_preview}\n")

    stats_msg = " ".join(f"{k}={v}" for k, v in stats.items())
    if stats["included"] == 0:
        logger.warning("workspace_context_empty %s", stats_msg)
    else:
        logger.info("workspace_context_stats %s", stats_msg)

    return "\n".join(parts)


_GROUNDING_IGNORE_TOKENS = {
    "const", "let", "var", "function", "return", "if", "else", "for", "while",
    "true", "false", "null", "undefined", "this", "new", "class", "def", "import",
    "from", "async", "await", "try", "catch", "document", "window", "console",
    "div", "span", "input", "button", "script", "style", "html", "body", "head",
    "click", "change", "keydown", "keyup", "submit", "value", "length", "trim",
    "string", "number", "boolean", "object", "array", "void", "none", "self",
    "query", "event", "e", "err", "item", "idx", "i", "x", "y", "data", "val", "id", "name", "text",
}


def validate_codex_grounding(reply: str, workspace_context: str) -> str:
    """Validate explicit citations and backticked identifiers against supplied workspace excerpts."""
    if not reply or not workspace_context:
        return reply

    # Parse per-file evidence from workspace_context
    file_evidence: dict[str, dict[str, set]] = {}
    current_file: Optional[str] = None
    in_structure = False
    for raw_line in workspace_context.splitlines():
        if raw_line.startswith("[Workspace File: ") and raw_line.endswith("]"):
            current_file = raw_line[len("[Workspace File: "):-1].strip()
            in_structure = False
            file_evidence.setdefault(current_file, {"lines": set(), "tokens": set()})
            continue
        if raw_line.startswith("[Workspace Structure]"):
            current_file = None
            in_structure = True
            continue
        if in_structure or current_file is None:
            continue
        if raw_line.startswith("... [Truncated:") or raw_line.startswith("... [Fallback excerpt:") or raw_line.strip() == "... [omitted] ...":
            continue

        code_part = raw_line
        m_ln = re.match(r"^\s*(\d+):\s?(.*)$", raw_line)
        if m_ln:
            file_evidence[current_file]["lines"].add(int(m_ln.group(1)))
            code_part = m_ln.group(2)

        for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", code_part):
            file_evidence[current_file]["tokens"].add(tok)

    if not file_evidence:
        return reply

    all_tokens: set[str] = set()
    for ev in file_evidence.values():
        all_tokens.update(ev["tokens"])

    # Strip fenced codex-diff / codex-command blocks and structurally valid JSON proposals before scanning
    scan_text = re.sub(
        r"```(?:codex-diff|codex-command)\b[\s\S]*?```",
        "",
        reply,
    )

    def _strip_valid_json_proposal(m: re.Match) -> str:
        import json as _json
        raw = m.group(1).strip()
        try:
            obj = _json.loads(raw)
        except Exception:
            return m.group(0)
        if not isinstance(obj, dict):
            return m.group(0)
        if "codex-diff" in obj and len(obj) == 1 and isinstance(obj["codex-diff"], dict):
            obj = obj["codex-diff"]
        p_type = "codex_diff_proposal" if obj.get("type") == "codex-diff_proposal" else obj.get("type")
        if p_type == "codex_diff_proposal" and isinstance(obj.get("changes"), list) and len(obj["changes"]) > 0:
            return ""
        if p_type == "codex_command_proposal" and isinstance(obj.get("command"), str) and obj["command"].strip():
            return ""
        return m.group(0)

    scan_text = re.sub(r"```json\s*\n([\s\S]*?)```", _strip_valid_json_proposal, scan_text)

    unsupported: List[str] = []
    ambiguous = False

    _svg_css_allowlist = {"currentColor", "round", "butt", "square", "none", "evenodd", "nonzero"}

    def _add_unsupported(item: str) -> None:
        cleaned = item.strip("`'\"")
        if cleaned in _svg_css_allowlist:
            return
        if item not in unsupported:
            unsupported.append(item)

    # 1. File-specific line citations: e.g. todo.html:58 or todo.html, lines 510-515
    file_cite_re = re.compile(
        r"([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)(?::(\d+)(?:-(\d+))?|,\s*lines?\s+(\d+)(?:\s*[-–]\s*(\d+))?)"
    )
    for m in file_cite_re.finditer(scan_text):
        fname = m.group(1)
        start_s = m.group(2) or m.group(4)
        end_s = m.group(3) or m.group(5) or start_s
        if not start_s:
            continue
        start_ln, end_ln = int(start_s), int(end_s)
        matched_key = next((k for k in file_evidence if k == fname or k.endswith("/" + fname)), None)
        if matched_key is None:
            _add_unsupported(m.group(0))
            continue
        ev_lines = file_evidence[matched_key]["lines"]
        if ev_lines and not any(ln in ev_lines for ln in range(start_ln, min(end_ln, start_ln + 500) + 1)):
            _add_unsupported(m.group(0))

    # Remove file-specific citations before checking unqualified line citations
    scan_no_file_cites = file_cite_re.sub("", scan_text)
    for m in re.finditer(r"(?:\blines?\s+(\d+)(?:\s*[-–]\s*(\d+))?|\bL(\d+)\b)", scan_no_file_cites):
        start_s = m.group(1) or m.group(3)
        end_s = m.group(2) or start_s
        if not start_s:
            continue
        start_ln, end_ln = int(start_s), int(end_s)
        if len(file_evidence) > 1:
            ambiguous = True
        else:
            only_ev = next(iter(file_evidence.values()))["lines"]
            if only_ev and not any(ln in only_ev for ln in range(start_ln, min(end_ln, start_ln + 500) + 1)):
                _add_unsupported(m.group(0))

    def _check_code_expr(raw_expr: str, display_label: str) -> None:
        expr = raw_expr.strip()
        call_m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_-]*)\(([^()]{0,60})\)", expr)
        if call_m:
            fn_name = call_m.group(1)
            args_str = call_m.group(2).strip()
            if fn_name.lower() not in _GROUNDING_IGNORE_TOKENS and fn_name not in all_tokens:
                _add_unsupported(display_label)
                return
            if args_str:
                for arg_tok in re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", args_str):
                    if arg_tok.lower() not in _GROUNDING_IGNORE_TOKENS and arg_tok not in all_tokens:
                        _add_unsupported(display_label)
                        return
            return

        ident_m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_-]*)", expr)
        if ident_m:
            ident = ident_m.group(1)
            if ident.lower() not in _GROUNDING_IGNORE_TOKENS and ident not in all_tokens:
                _add_unsupported(display_label)

    # 2. Backticked code identifiers / function calls (with or without args)
    for m in re.finditer(r"`([^`\n]{1,80})`", scan_text):
        raw_code = m.group(1).strip()
        _check_code_expr(raw_code, f"`{raw_code}`")

    # 3. Quoted identifiers / function calls ("..." or '...')
    for m in re.finditer(r"""(["'])([A-Za-z_][A-Za-z0-9_-]*(?:\([^()\n]{0,60}\))?)\1""", scan_text):
        quote = m.group(1)
        raw_code = m.group(2).strip()
        _check_code_expr(raw_code, f"{quote}{raw_code}{quote}")

    if not unsupported and not ambiguous:
        return reply

    notes: List[str] = []
    if unsupported:
        notes.append(
            "**Source-grounding warning:** The following details could not be verified in the supplied workspace excerpts: "
            + ", ".join(unsupported)
            + "."
        )
    if ambiguous:
        notes.append(
            "**Source-grounding note:** The supplied excerpts do not establish which file or source range supports this citation."
        )
    return reply.rstrip() + "\n\n" + "\n".join(notes)


def _parse_workspace_excerpts(workspace_context: str) -> Optional[List[dict]]:
    if not workspace_context:
        return None
    items: List[dict] = []
    current_path: Optional[str] = None
    current_lines: List[str] = []
    in_structure = False

    def _flush() -> None:
        nonlocal current_path, current_lines
        if current_path is not None:
            excerpt = "\n".join(current_lines).strip()
            if excerpt:
                truncated = (
                    "[Truncated:" in excerpt
                    or "[Fallback excerpt:" in excerpt
                    or "... [omitted] ..." in excerpt
                )
                items.append({
                    "path": current_path,
                    "excerpt": excerpt,
                    "truncated": truncated,
                })
        current_path = None
        current_lines = []

    for line in workspace_context.splitlines():
        if line.startswith("[Workspace File: ") and line.endswith("]"):
            _flush()
            in_structure = False
            current_path = line[len("[Workspace File: "):-1].strip()
        elif line.startswith("[Workspace Structure]"):
            _flush()
            in_structure = True
        elif not in_structure and current_path is not None:
            current_lines.append(line)

    _flush()
    return items or None


_ALLOWED_CODEX_TOOLS = {"search_files", "search_code", "search_symbols", "read_file"}
_MAX_TOOL_ROUNDS = 2
_MAX_TOOL_OUTPUT_CHARS = 4000


def _parse_codex_tool_request(text: str) -> Optional[dict]:
    """Parse a single valid ```codex-tool JSON block, or return None."""
    import json

    matches = re.findall(r"```codex-tool\s*\n([\s\S]*?)```", text)
    if len(matches) != 1:
        return None
    try:
        obj = json.loads(matches[0].strip())
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    tool = obj.get("tool")
    if tool not in _ALLOWED_CODEX_TOOLS:
        return None
    if tool == "read_file":
        if set(obj.keys()) != {"tool", "path"} or not isinstance(obj.get("path"), str) or not obj["path"].strip():
            return None
        return {"tool": tool, "path": obj["path"].strip()}
    if set(obj.keys()) != {"tool", "query"} or not isinstance(obj.get("query"), str) or not obj["query"].strip():
        return None
    return {"tool": tool, "query": obj["query"].strip()}


def _execute_codex_tool(workspace_root: str, req: dict) -> str:
    """Execute a read-only workspace tool strictly within workspace_root."""
    root = Path(workspace_root).resolve()
    tool = req["tool"]

    if tool == "read_file":
        rel_path = req["path"]
        if _is_sensitive_file(Path(rel_path)):
            return "Error: Sensitive file access is not allowed."
        validator = PathValidator(str(root))
        try:
            target = validator.validate_file(rel_path)
        except PathValidationError as exc:
            return f"Error: {exc}"
        if target.is_symlink() or not target.is_file():
            return "Error: File not found or inaccessible."
        try:
            raw = target.read_bytes()
        except OSError:
            return "Error: Unable to read file."
        if b"\x00" in raw:
            return "Error: Binary file cannot be read."
        text = raw.decode("utf-8", errors="ignore")
        query_terms = req.get("terms")
        if isinstance(query_terms, list) and query_terms:
            excerpt, used_relevant = _extract_relevant_excerpt(
                text,
                [str(t) for t in query_terms if isinstance(t, str) and t.strip()],
                max_excerpt_chars=_MAX_TOOL_OUTPUT_CHARS,
            )
            if used_relevant and excerpt:
                return excerpt
        lines = [f"{i + 1}: {ln}" for i, ln in enumerate(text.splitlines())]
        out = "\n".join(lines)
        if len(out) > _MAX_TOOL_OUTPUT_CHARS:
            out = out[: _MAX_TOOL_OUTPUT_CHARS - 40] + "\n... [Truncated to 4,000 chars]"
        return out

    query_lower = req["query"].lower()
    results: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in _EXCLUDED_DIRS and not (Path(dirpath) / d).is_symlink()
        ]
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.is_symlink() or _is_sensitive_file(fpath) or fpath.suffix.lower() not in _ALLOWED_EXTS:
                continue
            try:
                fpath.resolve().relative_to(root)
            except (OSError, ValueError):
                continue
            rel = fpath.relative_to(root).as_posix()
            if tool == "search_files":
                if query_lower in rel.lower():
                    results.append(rel)
            else:
                try:
                    raw = fpath.read_bytes()
                except OSError:
                    continue
                if b"\x00" in raw:
                    continue
                text = raw.decode("utf-8", errors="ignore")
                for idx, line in enumerate(text.splitlines(), start=1):
                    low = line.lower()
                    if tool == "search_code" and query_lower in low:
                        results.append(f"{rel}:{idx}: {line.strip()[:160]}")
                    elif tool == "search_symbols" and query_lower in low and re.search(
                        r"\b(def|class|function|const|let|var)\b", low
                    ):
                        results.append(f"{rel}:{idx}: {line.strip()[:160]}")
            if len(results) >= 30:
                break
        if len(results) >= 30:
            break

    if not results:
        return "No matches found."
    out = "\n".join(results)
    if len(out) > _MAX_TOOL_OUTPUT_CHARS:
        out = out[: _MAX_TOOL_OUTPUT_CHARS - 40] + "\n... [Truncated to 4,000 chars]"
    return out


_PRE_RETRIEVAL_STOP_WORDS = {
    "adds", "add", "adding", "creates", "create", "creating", "created",
    "containing", "contains", "responsible", "implements", "implementing",
    "defined", "find", "search", "inspect", "read", "locate", "show",
    "improve", "fix", "update", "modify",
    "file", "function", "code", "source", "handler", "component",
    "item", "items", "currently", "opened", "workspace", "project",
}


def _detect_workspace_pre_retrieval(
    message: str,
    workspace_excerpts: Optional[List[dict]] = None,
    history: Optional[List[object]] = None,
) -> Optional[dict]:
    """Detect explicit workspace-inspection intent and return a safe tool request."""
    msg = message.strip()
    if not msg:
        return None
    low = msg.lower()

    file_m = re.search(
        r"([A-Za-z0-9_./\\-][A-Za-z0-9_./\\()-]*\.(?:py|tsx|ts|jsx|js|html|css|json|md))\b",
        msg,
    )
    ident_m = re.search(r"\b([a-z]+[A-Z][A-Za-z0-9]*|[a-z]+_[a-z0-9_]+)\b", msg)
    kebab_m = re.search(r"\b([a-z][a-z0-9]*(?:-[a-z0-9]+)+)\b", msg)
    expr_m = re.search(r"\b([a-zA-Z_$][A-Za-z0-9_$]*\.[a-zA-Z_$][A-Za-z0-9_$]*)\b", msg)
    _kebab_english = {
        "read-only", "end-to-end", "real-time", "up-to-date", "non-empty",
        "in-memory", "two-phase", "multi-file", "single-file", "event-handler",
        "click-event", "source-code", "low-spec", "cpu-only", "event-driven",
    }
    has_kebab = bool(kebab_m and kebab_m.group(1) not in _kebab_english)

    # Do not trigger on general programming questions without concrete code cues
    if re.match(r"^(explain|what\s+is|what\s+are|write\s+a|how\s+do\s+i)\b", low) and not (
        ident_m or has_kebab or expr_m or file_m
    ) and not any(
        w in low for w in ("workspace", "this project", "source code", "in the file", "todo")
    ):
        return None

    if expr_m and not file_m:
        return {"tool": "search_code", "query": expr_m.group(1)}

    has_action = any(
        v in low
        for v in (
            "find", "search", "where is", "inspect", "read", "locate",
            "which", "show", "what does", "how does", "explain", "why does",
            "improve", "fix", "update", "modify",
        )
    )
    has_target = any(
        t in low
        for t in (
            "file", "component", "function", "class", "handler", "callback",
            "listener", "implementation", "element", "source", "code", "theme",
            "defined", "implements", "containing", "responsible", "created",
            "logic", "handling",
        )
    )
    if not (has_action and has_target) and not (ident_m or has_kebab or file_m):
        return None

    if any(w in low for w in ("filename", "file path", "which file", "find the file")):
        q = file_m.group(1) if file_m else (" ".join(_extract_query_terms(msg)[:2]) or msg[:40])
        return {"tool": "search_files", "query": q}

    if file_m:
        return {"tool": "read_file", "path": file_m.group(1)}

    if ("read" in low or "show me" in low) and "file" in low:
        if workspace_excerpts and len(workspace_excerpts) == 1:
            rel_p = workspace_excerpts[0].get("path")
            if isinstance(rel_p, str) and rel_p.strip():
                return {"tool": "read_file", "path": rel_p.strip()}

    if ident_m:
        query = ident_m.group(1)
    elif has_kebab:
        return {"tool": "search_code", "query": kebab_m.group(1)}
    elif any(
        w in low for w in ("callback", "that function", "this function", "that element", "previous", "this code", "the listener")
    ):
        intent_cues = ("callback", "listener", "click", "handler", "function", "element", "theme", "submit", "todo")
        cur_cues = {c for c in intent_cues if c in low}
        candidates: List[tuple[int, int, str]] = []
        for idx, h in enumerate(reversed((history or [])[-8:])):
            if getattr(h, "role", None) != "user":
                continue
            h_msg = getattr(h, "content", "") or ""
            h_low = h_msg.lower()
            h_kebab = re.search(r"\b([a-z][a-z0-9]*(?:-[a-z0-9]+)+)\b", h_msg)
            q_cand: Optional[str] = None
            if h_kebab and h_kebab.group(1) not in _kebab_english:
                q_cand = h_kebab.group(1)
            else:
                h_ident = re.search(r"\b([a-z]+[A-Z][A-Za-z0-9]*|[a-z]+_[a-z0-9_]+)\b", h_msg)
                if h_ident:
                    q_cand = h_ident.group(1)
            if not q_cand:
                continue
            overlap = sum(1 for c in cur_cues if c in h_low)
            candidates.append((overlap, -idx, q_cand))

        if candidates:
            best_overlap = max(c[0] for c in candidates)
            if best_overlap > 0:
                top = [c for c in candidates if c[0] == best_overlap]
                return {"tool": "search_code", "query": top[0][2]}
            # No intent overlap: only allow immediate follow-up when unambiguous
            if len(candidates) == 1 and candidates[0][1] > -4:
                return {"tool": "search_code", "query": candidates[0][2]}
        # Fall through to normal topic terms if the message names an explicit topic
        topic_stops = _PRE_RETRIEVAL_STOP_WORDS | {
            "which", "show", "explain", "code", "changes",
            "callback", "listener", "complete", "full", "exact", "actual",
            "do", "does", "did", "work", "works",
        }
        topic_terms = [t for t in _extract_query_terms(msg) if t not in topic_stops]
        if not topic_terms:
            return None
        query = topic_terms[0]
    else:
        extra_stops = _PRE_RETRIEVAL_STOP_WORDS | {"which", "show", "explain", "code", "changes"}
        terms = [t for t in _extract_query_terms(msg) if t not in extra_stops]
        if not terms:
            return None
        query = terms[0]

    if any(w in low for w in ("function", "class", "symbol", "defined")):
        return {"tool": "search_symbols", "query": query}
    return {"tool": "search_code", "query": query}


_ACTION_FALLBACK_CATEGORIES: List[tuple[tuple[str, ...], List[str]]] = [
    (
        ("add", "adds", "adding", "create", "creates", "creating", "created", "submit", "new"),
        ["addEventListener('submit'", 'addEventListener("submit"', "unshift(", ".push("],
    ),
    (
        ("delete", "deletes", "deleting", "remove", "removes", "removing", "clear", "clears"),
        ["addEventListener('click'", "deleteTask", "remove(", ".filter("],
    ),
    (
        ("complete", "completes", "completing", "toggle", "toggles", "toggling", "check", "done"),
        ["toggleTask", "completed", "addEventListener('click'"],
    ),
    (
        ("save", "saves", "saving", "persist", "persists", "store", "stores", "localstorage"),
        ["saveTasks", "localStorage.setItem", "addEventListener('submit'"],
    ),
]


def _action_fallback_patterns(message: str) -> List[str]:
    """Return ordered search_code patterns for action-oriented queries, or []."""
    tokens = set(re.findall(r"[a-z]+", message.lower()))
    for keywords, patterns in _ACTION_FALLBACK_CATEGORIES:
        if tokens.intersection(keywords):
            return patterns
    return []


def _filter_irrelevant_history_messages(
    messages: List[LLMChatMessage],
    current_message: str,
    ws_lang: str,
) -> List[LLMChatMessage]:
    """Exclude unrelated assistant code blocks in another language when ws_lang is active."""
    if not ws_lang or ws_lang not in ("JavaScript", "TypeScript"):
        return messages
    low = current_message.lower()
    if any(
        cue in low
        for cue in (
            "python", "previous", "you just wrote", "that function",
            "that callback", "this callback", "this function", "this code",
            "the code", "you gave me", "to it", "earlier", "above",
            "modify", "continue", "compare",
        )
    ):
        return messages

    filtered: List[LLMChatMessage] = []
    for i, m in enumerate(messages):
        # Always preserve system messages and the final (current) user message
        if m.role != "assistant" or i == len(messages) - 1:
            filtered.append(m)
            continue
        c_low = (m.content or "").lower()
        has_py = "```python" in c_low or "```py\n" in c_low or ("\ndef " in c_low and "```" in c_low)
        has_js = "```js" in c_low or "```javascript" in c_low or "```ts" in c_low or "```typescript" in c_low
        if has_py and not has_js:
            continue
        filtered.append(m)
    return filtered


def _is_verbatim_source_request(message: str) -> bool:
    """Return True only when the user explicitly asks to display actual workspace source."""
    low = message.strip().lower()
    if not low:
        return False
    if re.match(r"^(explain|what\s+does|how\s+does|why\s+does|write|create|generate|compare|improve|fix|update|modify)\b", low):
        return False
    if any(p in low for p in ("write a new", "explain how", "compare ")):
        return False
    if re.match(
        r"^(?:read|show(?:\s+me)?|display(?:\s+the\s+contents\s+of)?)\s+[a-z0-9_./\\-][a-z0-9_./\\()-]*\.(?:py|tsx|ts|jsx|js|html|htm|css|json|md)\b",
        low,
    ):
        return True
    has_display = bool(re.search(r"\b(show|display|provide|print|give)\b", low))
    has_complete = bool(re.search(r"\b(complete|full|exact|actual)\b", low))
    has_target = bool(re.search(r"\b(callback|function|event\s+handler|handler|source\s+code|source)\b", low))
    return has_display and has_complete and has_target


def _extract_handler_window(
    workspace_root: str,
    match_line: str,
    max_lines: int = 40,
    max_chars: int = 1850,
) -> Optional[str]:
    """Safely extract a bounded handler-body window for an event-handler match."""
    m = re.match(r"^([^:\n]+):(\d+):\s*(.*)$", match_line.strip())
    if not m:
        return None
    rel_path, line_str, snippet = m.group(1).strip(), m.group(2), m.group(3)
    is_handler = "addEventListener" in snippet or "=>" in snippet or "function" in snippet
    is_inner_stmt = any(
        k in snippet
        for k in ("unshift(", "push(", "newTask", "saveTasks", "deleteTask", "toggleTask", "const ", "let ", "var ")
    )
    if not is_handler and not is_inner_stmt:
        return None

    try:
        start_line = int(line_str)
    except ValueError:
        return None
    if start_line < 1:
        return None

    rel_p = Path(rel_path)
    if any(p in _EXCLUDED_DIRS for p in rel_p.parts) or _is_sensitive_file(rel_p):
        return None

    try:
        target = PathValidator(workspace_root).validate_file(rel_path)
    except Exception:
        return None
    if not target.is_file() or target.is_symlink():
        return None

    header = f"[Workspace File: {rel_path}]"
    lines_out: List[str] = [header]
    total_chars = len(header)
    brace_depth = 0
    saw_open_brace = False

    try:
        with open(target, "rb") as f:
            all_raw = f.readlines()
    except OSError:
        return None

    if not is_handler and is_inner_stmt:
        lookback_start = max(1, start_line - 25)
        for back_idx in range(start_line, lookback_start - 1, -1):
            if back_idx <= len(all_raw):
                line_txt = all_raw[back_idx - 1].decode("utf-8", errors="replace")
                if "addEventListener(" in line_txt or re.search(r"\bfunction\s+[A-Za-z_$]", line_txt):
                    start_line = back_idx
                    break

    for idx, raw_line in enumerate(all_raw, start=1):
        if idx < start_line:
            continue
        if idx >= start_line + max_lines:
            break
        if b"\x00" in raw_line:
            return None
        text = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
        if len(text) > 500:
            text = text[:500] + " ... [Line truncated]"
        formatted = f"{idx}: {text}"
        if total_chars + 1 + len(formatted) > max_chars:
            lines_out.append("... [Truncated]")
            break
        lines_out.append(formatted)
        total_chars += 1 + len(formatted)

        brace_depth += text.count("{") - text.count("}")
        if "{" in text:
            saw_open_brace = True
        if saw_open_brace and brace_depth <= 0:
            break

    return "\n".join(lines_out) if len(lines_out) > 1 else None


_ERR_EXT = r"(?:py|tsx|ts|jsx|js|html|css|json)\b"
_ERR_PATH = r"[A-Za-z0-9_./\\-][A-Za-z0-9_./\\()-]*"
_ERR_PATTERNS = [
    re.compile(r'File\s+"([^"\n]+)",\s*line\s+(\d+)', re.IGNORECASE),
    re.compile(rf"({_ERR_PATH}\.{_ERR_EXT})\((\d+)(?:,\d+)?\)"),
    re.compile(rf"({_ERR_PATH}\.{_ERR_EXT}):(\d+)(?::\d+)?"),
    re.compile(rf"ERROR\s+in\s+({_ERR_PATH}\.{_ERR_EXT})", re.IGNORECASE),
]


def _extract_error_locations(message: str) -> List[tuple[str, Optional[int]]]:
    """Extract bounded, deduplicated (rel_path, line_or_none) references from error text."""
    seen: set[tuple[str, Optional[int]]] = set()
    refs: List[tuple[str, Optional[int]]] = []
    for pat in _ERR_PATTERNS:
        for m in pat.finditer(message):
            raw_path = m.group(1).strip().replace("\\", "/")
            line_num = int(m.group(2)) if m.lastindex and m.lastindex >= 2 else None
            key = (raw_path, line_num)
            if key not in seen:
                seen.add(key)
                refs.append(key)
                if len(refs) >= 3:
                    return refs
    return refs


def _retrieve_error_context(
    workspace_root: str,
    message: str,
    max_chars: int = 1800,
) -> tuple[str, dict]:
    """Safely retrieve bounded source windows for error/traceback file references."""
    refs = _extract_error_locations(message)
    stats = {"detected": len(refs), "verified": 0, "rejected": 0, "ranges": [], "chars": 0}
    if not refs:
        return "", stats

    blocks: List[str] = []
    total_chars = 0
    for rel_path, line_num in refs:
        rel_p = Path(rel_path)
        if any(p in _EXCLUDED_DIRS for p in rel_p.parts) or _is_sensitive_file(rel_p):
            stats["rejected"] += 1
            continue
        try:
            target = PathValidator(workspace_root).validate_file(rel_path)
        except Exception:
            stats["rejected"] += 1
            continue
        if not target.is_file() or target.is_symlink():
            stats["rejected"] += 1
            continue

        start_l = max(1, (line_num - 10) if line_num else 1)
        end_l = (line_num + 10) if line_num else 25
        lines_out: List[str] = [f"[Workspace File: {rel_path}]"]
        try:
            with open(target, "rb") as f:
                for idx, raw_line in enumerate(f, start=1):
                    if idx < start_l:
                        continue
                    if idx > end_l:
                        break
                    if b"\x00" in raw_line:
                        lines_out = []
                        break
                    text = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if len(text) > 500:
                        text = text[:500] + " ... [Line truncated]"
                    lines_out.append(f"{idx}: {text}")
        except OSError:
            stats["rejected"] += 1
            continue

        if len(lines_out) <= 1:
            stats["rejected"] += 1
            continue

        block = "\n".join(lines_out)
        if total_chars + len(block) > max_chars:
            remaining = max_chars - total_chars
            if remaining <= 40:
                break
            block = block[: remaining - 18] + "\n... [Truncated]"
        blocks.append(block)
        total_chars += len(block) + 2
        stats["verified"] += 1
        stats["ranges"].append(f"{rel_path}:{start_l}-{end_l}")

    out = "\n\n".join(blocks)
    stats["chars"] = len(out)
    return out, stats


@router.post("/codex", response_model=ChatResponse)
async def codex(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
    manager: ProjectManager = Depends(get_project_manager),
    rag_service: RAGRetrievalService = Depends(get_rag_retrieval_service),
    terminal_manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> ChatResponse:
    request_id = str(uuid.uuid4())
    workspace_context = ""
    ws_resolved = False
    workspace_root: Optional[str] = None
    if request.workspace_token:
        try:
            workspace_root = terminal_manager.resolve_workspace(
                owner_id=current_user.user_id,
                workspace_token=request.workspace_token,
            )
            ws_resolved = True
        except TerminalNotFoundError as exc:
            logger.warning("codex_ws_resolve_failed request_id=%s error=%s", request_id, str(exc))
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        workspace_context = read_workspace_context(workspace_root, request.message)
    else:
        logger.warning("codex_missing_workspace_token request_id=%s", request_id)

    harness = AgentHarness()
    turn_ctx = await harness.prepare_turn(
        request=request,
        current_user=current_user,
        settings=settings,
        llm=llm,
        retrieval=rag_service,
        manager=manager,
        request_id=request_id,
    )

    messages: List[LLMChatMessage] = list(turn_ctx.messages)
    codex_instructions = (
        "You are Codex, a project-aware coding agent. "
        "Never claim a file was edited until the user applies a proposal.\n"
        "When proposing file edits, emit a valid JSON ```codex-diff fenced block using exactly one format per file:\n"
        "1. Targeted patches (preferred for small edits to existing files):\n"
        "```codex-diff\n"
        "{\"type\":\"codex_diff_proposal\",\"changes\":[{\"path\":\"relative/path\",\"patches\":[{\"original_text\":\"exact existing lines\",\"replacement_text\":\"new lines\"}],\"summary\":\"Brief change summary\"}]}\n"
        "```\n"
        "2. Full-file replacement (fallback for new files or whole-file rewrites):\n"
        "```codex-diff\n"
        "{\"type\":\"codex_diff_proposal\",\"changes\":[{\"path\":\"relative/path\",\"proposed_content\":\"complete replacement file content\",\"summary\":\"Brief change summary\"}]}\n"
        "```\n"
        "EDIT-INTENT ROUTING (HIGHEST PRIORITY):\n"
        "- When the user asks to modify, fix, refactor, or change an existing workspace file (or explicitly requests a diff proposal), you MUST emit a ```codex-diff JSON block (`codex_diff_proposal`) and NEVER substitute an ordinary ```python, ```typescript, ```javascript, or other language code block.\n"
        "- When the user asks for new code that does not modify an existing workspace file, or asks for explanations/debugging guidance, respond normally with language code blocks without forcing a diff proposal.\n\n"
        "PATCH RULES: `start_line` is optional; when provided, `start_line` is an integer containing the actual 1-based line number of the first line of `original_text` from workspace evidence—never guess or copy a demonstration value; copy `original_text` verbatim from the source file preserving every leading space, tab, trailing space, and line break—never remove indentation or guess `original_text` (use file-reading tools first if uncertain); keep within 5 files, 5 patches/file, 2000 chars/op, 8000 total patch chars; generating a proposal never modifies files until the user explicitly accepts it.\n"
        "When proposing a terminal command, emit:\n"
        "```codex-command\n"
        "{\"type\":\"codex_command_proposal\",\"command\":\"exact command\"}\n"
        "```\n"
    )
    excerpts = _parse_workspace_excerpts(workspace_context) if workspace_context else None
    extra_evidence: List[str] = []
    if workspace_context:
        pre_block = ""
        if workspace_root is not None:
            pre_req = _detect_workspace_pre_retrieval(
                request.message, excerpts, history=request.history
            )
            logger.info(
                "codex_pre_retrieval_detect request_id=%s detected=%s tool=%s query=%r",
                request_id,
                pre_req is not None,
                pre_req.get("tool") if pre_req else None,
                (pre_req.get("query") or pre_req.get("path")) if pre_req else None,
            )
            if pre_req is not None:
                exec_req = pre_req
                if pre_req.get("tool") == "read_file" and not _is_verbatim_source_request(request.message):
                    file_parts = set(re.findall(r"[a-z0-9]+", str(pre_req.get("path", "")).lower()))
                    topic_terms = [
                        t for t in _extract_query_terms(request.message)
                        if t not in _PRE_RETRIEVAL_STOP_WORDS
                        and t not in {"logic", "handling"}
                        and t not in file_parts
                    ]
                    if topic_terms:
                        exec_req = {**pre_req, "terms": topic_terms}
                pre_out = _execute_codex_tool(workspace_root, exec_req)
                pre_tool_label = pre_req["tool"]
                if (
                    (pre_req["tool"] == "search_symbols" and (
                        pre_out == "No matches found."
                        or (
                            _action_fallback_patterns(request.message)
                            and "addEventListener" not in pre_out
                            and "function " not in pre_out
                        )
                    ))
                    or (
                        pre_req["tool"] == "search_code"
                        and pre_out == "No matches found."
                        and bool(_action_fallback_patterns(request.message))
                    )
                ):
                    for pat in _action_fallback_patterns(request.message):
                        fb_out = _execute_codex_tool(
                            workspace_root, {"tool": "search_code", "query": pat}
                        )
                        if (
                            fb_out
                            and fb_out != "No matches found."
                            and not fb_out.startswith("Error:")
                        ):
                            first_match = fb_out.splitlines()[0]
                            expanded = _extract_handler_window(workspace_root, first_match)
                            pre_out = expanded if expanded else "\n".join(fb_out.splitlines()[:10])
                            pre_tool_label = "search_code_fallback"
                            break
                elif (
                    pre_req["tool"] == "search_code"
                    and pre_out
                    and pre_out != "No matches found."
                    and not pre_out.startswith("Error:")
                ):
                    lines = pre_out.splitlines()
                    handler_line = next(
                        (ln for ln in lines if "addEventListener" in ln or "=>" in ln),
                        None,
                    )
                    if handler_line:
                        expanded = _extract_handler_window(workspace_root, handler_line)
                        if expanded:
                            pre_out = expanded
                    else:
                        expanded_dom = False
                        for ln in lines:
                            vm = re.search(
                                r"(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*document\.(?:getElementById|querySelector)\(",
                                ln,
                            )
                            if vm:
                                var_name = vm.group(1)
                                ev_out = _execute_codex_tool(
                                    workspace_root,
                                    {"tool": "search_code", "query": f"{var_name}.addEventListener"},
                                )
                                if ev_out and ev_out != "No matches found." and not ev_out.startswith("Error:"):
                                    expanded = _extract_handler_window(workspace_root, ev_out.splitlines()[0])
                                    if expanded:
                                        pre_out = expanded
                                        expanded_dom = True
                                        break
                        if not expanded_dom and lines:
                            expanded = _extract_handler_window(workspace_root, lines[0])
                            if expanded:
                                pre_out = expanded
                raw_chars = len(pre_out)
                has_add_todo_raw = "addTodoItem" in pre_out
                pre_success = bool(pre_out) and not pre_out.startswith("Error:")
                pre_matches = (
                    0
                    if (not pre_out or pre_out == "No matches found." or pre_out.startswith("Error:"))
                    else len([ln for ln in pre_out.splitlines() if ln.strip()])
                )
                raw_pre_out = pre_out
                if (
                    pre_out
                    and pre_out != "No matches found."
                    and not pre_out.startswith("Error:")
                ):
                    if len(pre_out) > 2000:
                        pre_out = pre_out[:1960] + "\n... [Truncated]"
                    extra_evidence.append(f"[Workspace File: pre_retrieval]\n{pre_out}")
                    if pre_out[:80] not in workspace_context:
                        pre_block = (
                            f"\n\nPre-retrieval result (untrusted workspace data for {pre_tool_label}):\n"
                            f"{pre_out}"
                        )
                if (
                    _is_verbatim_source_request(request.message)
                    and raw_pre_out
                    and raw_pre_out != "No matches found."
                    and not raw_pre_out.startswith("Error:")
                    and raw_pre_out.count("[Workspace File: ") <= 1
                ):
                    hdr_m = re.match(
                        r"^(?:\[Workspace File:\s*([^\]]+)\]|File:\s*([^\n]+))\n([\s\S]+)$",
                        raw_pre_out,
                    )
                    if hdr_m:
                        rel_p = (hdr_m.group(1) or hdr_m.group(2)).strip()
                        body_lines = hdr_m.group(3).splitlines()
                    elif pre_req.get("tool") == "read_file" and pre_req.get("path"):
                        rel_p = str(pre_req["path"]).strip()
                        body_lines = raw_pre_out.splitlines()
                    else:
                        rel_p = ""
                        body_lines = []
                    if rel_p and len(body_lines) >= 2:
                            ext = Path(rel_p).suffix.lstrip(".").lower()
                            lang = {"py": "python", "js": "javascript", "ts": "typescript", "tsx": "tsx", "jsx": "jsx", "html": "html", "htm": "html"}.get(ext, "")
                            raw_code = "\n".join(
                                re.sub(r"^\d+:\s?", "", ln, count=1) for ln in body_lines
                            )
                            logger.info(
                                "codex_verbatim_source_delivery request_id=%s path=%s chars=%d",
                                request_id,
                                rel_p,
                                len(raw_code),
                            )
                            return ChatResponse(
                                request_id=request_id,
                                reply=f"Retrieved verbatim source from `{rel_p}`:\n```{lang}\n{raw_code}\n```",
                                model="deterministic-source",
                                provider="workspace",
                                usage={},
                                workspace_excerpts=excerpts,
                            )
                logger.info(
                    "codex_pre_retrieval_exec request_id=%s tool=%s success=%s matches=%d raw_chars=%d pre_block_chars=%d has_addTodoItem_raw=%s has_addTodoItem_capped=%s",
                    request_id,
                    pre_req.get("tool"),
                    pre_success,
                    pre_matches,
                    raw_chars,
                    len(pre_block),
                    has_add_todo_raw,
                    "addTodoItem" in pre_block,
                )
            err_out, err_stats = _retrieve_error_context(workspace_root, request.message)
            err_injected = False
            if err_out and err_out[:80] not in workspace_context and err_out[:80] not in pre_block:
                err_section = f"\n\nError-context result (untrusted workspace data):\n{err_out}"
                if len(pre_block) + len(err_section) <= 2000:
                    pre_block += err_section
                    extra_evidence.append(f"[Workspace File: error_context]\n{err_out}")
                    err_injected = True
            if err_stats["detected"] > 0:
                logger.info(
                    "codex_error_context request_id=%s detected=%d verified=%d rejected=%d ranges=%s chars=%d injected=%s",
                    request_id,
                    err_stats["detected"],
                    err_stats["verified"],
                    err_stats["rejected"],
                    ",".join(err_stats["ranges"]),
                    err_stats["chars"],
                    err_injected,
                )
        codex_instructions += (
            "\nInspect the workspace files below to diagnose issues directly instead of asking "
            "the user for file paths or code snippets.\n\n"
            "STRICT WORKSPACE SOURCE GROUNDING:\n"
            "1. Use only the supplied workspace source excerpts when describing implementation details.\n"
            "2. Use exact function names, variable names, DOM IDs, event handlers, and identifiers found in the supplied source.\n"
            "3. Cite 1-based source line numbers only when those lines are explicitly present in the supplied excerpts.\n"
            "4. Never invent function names, variable names, element IDs, event handlers, source code, or line numbers.\n"
            "5. If a requested detail cannot be established from the supplied excerpts, explicitly state: Not verified in the supplied source.\n"
            "6. Clearly distinguish DOM element references, JavaScript state variables, event listeners/callbacks, and filtering/rendering functions.\n"
            "7. Never treat a plausible implementation pattern as evidence that the implementation exists.\n"
            "8. When evidence is incomplete, explain what is verified and what remains unverified rather than guessing.\n"
            "9. If prior conversation messages conflict with the supplied source, trust the supplied source and correct earlier claims.\n"
            "10. Do not repeat unsupported identifiers or line numbers from previous assistant messages as verified facts.\n\n"
            "CODE EXPLANATION ACCURACY:\n"
            "1. Execution order: Explain multi-step callbacks in exact source execution order (input validation, object creation, array/state mutation, persistence, form reset, and UI rendering when present).\n"
            "2. Exact semantics: Explain operations using their actual language semantics (for JavaScript arrays, unshift() inserts at the beginning, while push() appends at the end).\n"
            "3. Separate operations: Never describe object initialization and array insertion as the same operation; explain each statement independently.\n"
            "4. Source accuracy: Describe only operations supported by supplied workspace evidence; do not invent functions, storage operations, or execution steps.\n\n"
            "5. Verbatim source reproduction: When asked to show, display, or provide an actual callback, function, or code from the workspace, reproduce the retrieved source faithfully and preserve its original statements and execution order; do not replace it with illustrative code or invented statements, and state if complete source is unavailable.\n\n"
            "DIRECT CODE GENERATION:\n"
            "For explicit requests to write, create, implement, or generate new code that does not modify an existing workspace file: answer directly, put requested code first in a complete concise code block without lengthy preambles or repeated reasoning, keep explanations brief, build on relevant previous code for follow-ups, make reasonable assumptions when clear, and do not claim to have modified workspace files.\n\n"
        )
        ws_lang = ""
        if excerpts:
            first_ext = Path(str(excerpts[0].get("path", ""))).suffix.lower()
            ws_lang = {
                ".html": "JavaScript", ".htm": "JavaScript", ".js": "JavaScript", ".jsx": "JavaScript",
                ".ts": "TypeScript", ".tsx": "TypeScript", ".py": "Python",
            }.get(first_ext, "")
        if ws_lang:
            messages = _filter_irrelevant_history_messages(messages, request.message, ws_lang)
            codex_instructions += (
                f"WORKSPACE LANGUAGE: The active workspace primarily uses {ws_lang}. "
                f"When generating new code without an explicit language in the user's request, use {ws_lang}; "
                "if the user explicitly requests another language, use the requested language.\n\n"
            )
        codex_instructions += (
            "You may optionally request a read-only workspace tool using a single fenced block:\n"
            "```codex-tool\n"
            "{\"tool\":\"search_files|search_code|search_symbols\",\"query\":\"term\"}\n"
            "```\n"
            "or `{\"tool\":\"read_file\",\"path\":\"relative/path\"}`.\n\n"
            f"Read-only workspace context from the user's opened folder:\n\n{workspace_context}"
            f"{pre_block}\n\n"
            "FINAL EDIT-PROPOSAL REMINDER: When the user asks to modify an existing workspace file, respond with a structured `codex_diff_proposal` (`codex-diff` JSON block using targeted `patches` for small edits or `proposed_content` for full-file rewrites). Do not return ordinary Python/JS/TS code blocks or lengthy explanations instead of the proposal. Copy exact source text and every leading space/indentation, use the actual 1-based integer `start_line` from workspace evidence, and if evidence is insufficient, request the missing context instead of fabricating a proposal."
        )
    else:
        codex_instructions += (
            "\nNo workspace folder is currently attached. Do not invent file contents or claim "
            "you inspected project files; explain that a workspace folder must be opened first."
        )

    messages.insert(
        1 if messages and messages[0].role == "system" else 0,
        LLMChatMessage(role="system", content=codex_instructions),
    )

    ws_file_count = workspace_context.count("[Workspace File:")
    logger.info(
        "codex_request request_id=%s provider=%s project_id=%s has_ws=%s ws_resolved=%s ws_files=%d ws_chars=%d has_proposal_instructions=True history_len=%d",
        request_id,
        llm.provider_name,
        request.project_id,
        bool(request.workspace_token),
        ws_resolved,
        ws_file_count,
        len(workspace_context),
        len(request.history),
    )

    try:
        result = await llm.chat(messages)
        if workspace_root is not None:
            for _ in range(_MAX_TOOL_ROUNDS):
                tool_req = _parse_codex_tool_request(result.content)
                if tool_req is None:
                    break
                tool_out = _execute_codex_tool(workspace_root, tool_req)
                if tool_out and tool_out != "No matches found." and not tool_out.startswith("Error:"):
                    ev_label = tool_req.get("path") or tool_req["tool"]
                    extra_evidence.append(f"[Workspace File: {ev_label}]\n{tool_out}")
                messages.append(LLMChatMessage(role="assistant", content=result.content))
                messages.append(
                    LLMChatMessage(
                        role="system",
                        content=(
                            f"Tool result (untrusted workspace data for {tool_req['tool']}):\n\n"
                            f"{tool_out}\n\n"
                            "Continue answering the user's request using this evidence."
                        ),
                    )
                )
                result = await llm.chat(messages)
            if _parse_codex_tool_request(result.content) is not None:
                result.content = (
                    "Tool execution limit reached (maximum 2 tool rounds). "
                    "Please narrow your question or specify a file."
                )
        try:
            u = result.usage or {}
            logger.info(
                "codex_generation request_id=%s provider=%s prompt_tokens=%s completion_tokens=%s done=%s done_reason=%s total_duration=%s",
                request_id,
                result.provider,
                u.get("prompt_tokens"),
                u.get("completion_tokens"),
                u.get("done"),
                u.get("done_reason"),
                u.get("total_duration"),
            )
        except Exception:
            pass
    except LLMConfigurationError as exc:
        logger.warning("llm_config_error request_id=%s error=%s", request_id, str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except LLMTimeoutError as exc:
        logger.warning("llm_timeout request_id=%s", request_id)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except LLMProviderUnavailableError as exc:
        logger.error("llm_unavailable request_id=%s error=%s", request_id, str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    grounding_evidence = "\n\n".join(
        p for p in [workspace_context, *extra_evidence] if p
    )
    low_msg = request.message.lower()
    if (
        not extra_evidence
        and request.history
        and any(
            cue in low_msg
            for cue in (
                "this function", "that function", "this callback", "that callback",
                "to it", "you gave me", "you just wrote", "the code",
            )
        )
    ):
        hist_code = "\n\n".join(
            getattr(h, "content", "") or ""
            for h in request.history[-4:]
            if getattr(h, "role", None) == "assistant" and "```" in (getattr(h, "content", "") or "")
        )
        if hist_code:
            grounding_evidence = "\n\n".join(
                p for p in [grounding_evidence, f"[Workspace File: conversation_history]\n{hist_code}"] if p
            )
    if workspace_root is not None:
        repair_err, verified_path = _inspect_codex_proposal_for_repair(result.content, workspace_root)
        if repair_err is None:
            server_proposal = _build_server_proposal_from_code_block(
                request.message, result.content, workspace_root
            )
            if server_proposal is not None:
                result.content = server_proposal
            else:
                repair_err, verified_path = _detect_ordinary_code_edit_repair(
                    request.message, result.content, workspace_root
                )
        if repair_err is not None:
            if verified_path is not None:
                import json as _json
                file_excerpt = _execute_codex_tool(workspace_root, {"tool": "read_file", "path": verified_path})
                clean_excerpt = re.sub(r"\n?\.\.\.\s*\[Truncated[^\]]*\]", "", file_excerpt).strip()
                clean_excerpt = "\n".join(re.sub(r"^\d+:\s?", "", ln, count=1) for ln in clean_excerpt.splitlines())
                skeleton = _json.dumps(
                    {
                        "type": "codex_diff_proposal",
                        "changes": [
                            {
                                "path": verified_path,
                                "patches": [
                                    {
                                        "original_text": "<EXACT_LINE_FROM_EXACT_SOURCE>",
                                        "replacement_text": "<NEW_LINE>",
                                    }
                                ],
                                "summary": "<BRIEF_SUMMARY>",
                            }
                        ],
                    }
                )
                repair_prompt = (
                    "Your previous Codex diff proposal failed validation.\n"
                    f"Validation error: {repair_err}\n"
                    f"Verified workspace path: {verified_path}\n\n"
                    f"EXACT SOURCE (copy original_text only from here):\n{clean_excerpt}\n\n"
                    "Return ONLY a ```codex-diff JSON block matching this exact schema "
                    "(never copy original_text from PREVIOUS ANSWER, preserve exact leading spaces, "
                    "and never invent paths or lines):\n"
                    f"```codex-diff\n{skeleton}\n```"
                )
                repair_msgs = [
                    LLMChatMessage(role="system", content=repair_prompt),
                    LLMChatMessage(role="user", content=f"PREVIOUS ANSWER (do not copy original_text from here):\n{result.content}"),
                ]
                repaired_res = await llm.chat(repair_msgs)
                second_err, _ = _inspect_codex_proposal_for_repair(repaired_res.content, workspace_root)
                if second_err is None:
                    second_err, _ = _detect_ordinary_code_edit_repair(
                        request.message, repaired_res.content, workspace_root
                    )
                if second_err is None:
                    result = repaired_res
                else:
                    result.content = f"{result.content}\n\n**Proposal validation error:** {second_err}"
            else:
                result.content = f"{result.content}\n\n**Proposal validation error:** {repair_err}"

    validated_reply = (
        validate_codex_grounding(result.content, grounding_evidence)
        if grounding_evidence
        else result.content
    )

    return ChatResponse(
        reply=validated_reply,
        model=result.model,
        provider=result.provider,
        usage=result.usage,
        request_id=request_id,
        workspace_excerpts=excerpts,
    )


def _inspect_codex_proposal_for_repair(
    reply: str,
    workspace_root: str,
) -> tuple[Optional[str], Optional[str]]:
    """Return (error_message, verified_rel_path) if reply has a broken proposal, else (None, None)."""
    import json as _json
    from backend.app.tools.edit.safe_editor import _synthesize_patched_content

    fence_re = re.compile(r"```(?:codex-diff|json)\s*\n([\s\S]*?)```")
    matches = list(fence_re.finditer(reply or ""))
    if not matches:
        return None, None

    validator = PathValidator(workspace_root)
    for m in matches:
        raw = m.group(1).strip()
        if "codex_diff_proposal" not in raw and "codex-diff_proposal" not in raw:
            continue
        try:
            obj = _json.loads(raw)
        except Exception:
            return "The proposal JSON was malformed.", None
        if not isinstance(obj, dict):
            return "The proposal structure was invalid.", None
        if "codex-diff" in obj and len(obj) == 1 and isinstance(obj["codex-diff"], dict):
            obj = obj["codex-diff"]
        p_type = "codex_diff_proposal" if obj.get("type") == "codex-diff_proposal" else obj.get("type")
        if p_type != "codex_diff_proposal":
            continue
        changes = obj.get("changes")
        if not isinstance(changes, list) or not changes:
            return "The proposal changes list was empty or invalid.", None

        for ch in changes:
            if not isinstance(ch, dict):
                return "A proposal change entry was invalid.", None
            rel_path = str(ch.get("path", "")).strip()
            if not rel_path or _is_sensitive_file(Path(rel_path)):
                return "The proposed file path could not be verified.", None
            try:
                target = validator.validate_file(rel_path)
            except PathValidationError:
                return "The proposed file path could not be verified.", None

            # Normalize flattened patch if present
            norm_ch = dict(ch)
            if any(k in norm_ch for k in ("original_text", "replacement_text", "start_line")) and "patches" not in norm_ch and "proposed_content" not in norm_ch:
                patch_obj = {k: norm_ch.pop(k) for k in ("start_line", "original_text", "replacement_text") if k in norm_ch}
                norm_ch["patches"] = [patch_obj]

            try:
                fc = FileChangeInput(**norm_ch)
            except Exception:
                return "The proposal patch schema was invalid.", rel_path

            if fc.patches is not None:
                orig_text = target.read_text(encoding="utf-8") if target.exists() else ""
                try:
                    _synthesize_patched_content(orig_text, fc.patches)
                except DiffProposalError as exc:
                    return str(exc), rel_path
    return None, None


def _find_js_ts_definition_span(text: str, target_name: str) -> Optional[tuple[int, int]]:
    """Lexical state-machine extractor returning (1-based start_line, end_line) for a unique JS/TS definition."""
    n = len(text)
    if not n or not target_name:
        return None

    # Precompute line start offsets (0-based index -> 1-based line number)
    line_starts = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            line_starts.append(idx + 1)

    def _line_of(pos: int) -> int:
        import bisect
        return bisect.bisect_right(line_starts, pos)

    # Scan lexical states to build a mask of "normal code" positions and matching brace pairs
    normal_mask = bytearray(n)
    brace_pairs: dict[int, int] = {}
    brace_stack: List[tuple[int, bool]] = []  # (pos, is_template_interp)
    state = "normal"
    in_regex_class = False
    i = 0
    last_non_ws = ""

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if state == "line_comment":
            if ch == "\n":
                state = "normal"
            i += 1
            continue
        if state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "normal"
                i += 2
            else:
                i += 1
            continue
        if state == "single_quote":
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                state = "normal"
                last_non_ws = "'"
            i += 1
            continue
        if state == "double_quote":
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                state = "normal"
                last_non_ws = '"'
            i += 1
            continue
        if state == "template":
            if ch == "\\":
                i += 2
                continue
            if ch == "`":
                state = "normal"
                last_non_ws = "`"
                i += 1
                continue
            if ch == "$" and nxt == "{":
                brace_stack.append((i + 1, True))
                state = "normal"
                last_non_ws = "{"
                i += 2
                continue
            i += 1
            continue
        if state == "regex":
            if ch == "\\":
                i += 2
                continue
            if ch == "[":
                in_regex_class = True
            elif ch == "]":
                in_regex_class = False
            elif ch == "/" and not in_regex_class:
                state = "normal"
                last_non_ws = "/"
            elif ch == "\n":
                state = "normal"
            i += 1
            continue

        # state == "normal"
        if ch == "/" and nxt == "/":
            state = "line_comment"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            state = "block_comment"
            i += 2
            continue
        if ch == "'":
            state = "single_quote"
            i += 1
            continue
        if ch == '"':
            state = "double_quote"
            i += 1
            continue
        if ch == "`":
            state = "template"
            i += 1
            continue
        if ch == "/" and last_non_ws in ("", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "~", "^", "+", "-", "*", "%", "<", ">", "\n"):
            state = "regex"
            in_regex_class = False
            i += 1
            continue

        normal_mask[i] = 1
        if ch == "{":
            brace_stack.append((i, False))
        elif ch == "}":
            if not brace_stack:
                return None
            open_pos, is_tpl = brace_stack.pop()
            if is_tpl:
                state = "template"
            else:
                brace_pairs[open_pos] = i
        if not ch.isspace():
            last_non_ws = ch
        i += 1

    if brace_stack:
        return None

    esc = re.escape(target_name)
    def_re = re.compile(
        rf"(?:^|\n)[ \t]*(?:"
        rf"(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+{esc}\s*\([^)]*\)\s*(?::\s*[^{{]+)?\{{"
        rf"|(?:export\s+)?class\s+{esc}\b[^{{]*\{{"
        rf"|(?:export\s+)?(?:const|let|var)\s+{esc}\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*(?::\s*[^=]+)?=>\s*\{{"
        rf"|(?:public\s+|private\s+|protected\s+|static\s+|async\s+)*{esc}\s*\([^)]*\)\s*(?::\s*[^{{]+)?\{{"
        rf")"
    )

    spans: List[tuple[int, int]] = []
    for m in def_re.finditer(text):
        start_pos = m.start() + (1 if text[m.start()] == "\n" else 0)
        if not normal_mask[start_pos]:
            continue
        open_brace = m.end() - 1
        if open_brace not in brace_pairs:
            continue
        close_brace = brace_pairs[open_brace]
        spans.append((_line_of(start_pos), _line_of(close_brace)))

    if len(spans) != 1:
        return None
    return spans[0]


def _build_server_proposal_from_code_block(
    message: str,
    reply: str,
    workspace_root: str,
) -> Optional[str]:
    """Build a validated codex-diff proposal from a single Python code block under strict conditions."""
    import ast as _ast
    import json as _json
    from backend.app.tools.edit.safe_editor import LineRangePatch, _synthesize_patched_content

    low = (message or "").strip().lower()
    if not low or re.match(r"^(explain|what\s+does|how\s+does|why\s+does|write\s+a\s+new|create\s+a\s+new)\b", low):
        return None
    if not re.search(r"\b(change|modify|update|fix|refactor|replace|edit)\b", low):
        return None
    if "codex_diff_proposal" in reply or "codex-diff_proposal" in reply:
        return None

    files = list(dict.fromkeys(re.findall(r"([A-Za-z0-9_./\\-]+\.(?:py|js|ts))\b", message)))
    if len(files) != 1:
        return None
    rel_path = files[0].strip()
    if _is_sensitive_file(Path(rel_path)):
        return None
    try:
        target = PathValidator(workspace_root).validate_file(rel_path)
    except PathValidationError:
        return None

    ext = target.suffix.lower()
    if ext == ".py":
        blocks = re.findall(r"```(?:python|py)\s*\n([\s\S]*?)```", reply)
    else:
        blocks = re.findall(r"```(?:javascript|js|typescript|ts)\s*\n([\s\S]*?)```", reply)
    if len(blocks) != 1:
        return None
    code_block = blocks[0].rstrip("\r\n")
    if not code_block.strip() or len(code_block) > 8000 or len(code_block.splitlines()) > 200:
        return None

    try:
        file_text = target.read_text(encoding="utf-8")
    except Exception:
        return None

    if ext == ".py":
        try:
            block_tree = _ast.parse(code_block)
            file_tree = _ast.parse(file_text)
        except Exception:
            return None

        block_defs = [
            n for n in block_tree.body
            if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef))
        ]
        if len(block_defs) != 1:
            return None
        target_name = block_defs[0].name
        if not re.search(rf"\b{re.escape(target_name)}\b", message):
            return None

        file_matches = [
            n for n in _ast.walk(file_tree)
            if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)) and n.name == target_name
        ]
        if len(file_matches) != 1:
            return None
        node = file_matches[0]
        if not node.lineno or not node.end_lineno:
            return None
        start_line, end_line = node.lineno, node.end_lineno
    else:
        # JS / TS: find candidate identifier from message that uniquely defines a span in both block and file
        msg_idents = list(dict.fromkeys(re.findall(r"\b([A-Za-z_$][A-Za-z0-9_$]*)\b", message)))
        matched_span: Optional[tuple[str, tuple[int, int]]] = None
        for ident in msg_idents:
            if ident in {"function", "class", "const", "let", "var", "async", "change", "modify", "update", "fix", "refactor", "replace", "edit", "in", "to", "the"}:
                continue
            b_span = _find_js_ts_definition_span(code_block, ident)
            if b_span is None:
                continue
            f_span = _find_js_ts_definition_span(file_text, ident)
            if f_span is None:
                continue
            if matched_span is not None:
                return None
            matched_span = (ident, f_span)
        if matched_span is None:
            return None
        target_name, (start_line, end_line) = matched_span

    orig_lines = file_text.splitlines()
    original_text = "\n".join(orig_lines[start_line - 1 : end_line])
    if code_block == original_text:
        return None

    patch = LineRangePatch(
        start_line=start_line,
        original_text=original_text,
        replacement_text=code_block,
    )
    try:
        _synthesize_patched_content(file_text, [patch])
    except DiffProposalError:
        return None

    proposal_json = _json.dumps(
        {
            "type": "codex_diff_proposal",
            "changes": [
                {
                    "path": rel_path,
                    "patches": [
                        {
                            "start_line": start_line,
                            "original_text": original_text,
                            "replacement_text": code_block,
                        }
                    ],
                    "summary": f"Update {target_name} in {rel_path}",
                }
            ],
        }
    )
    return f"```codex-diff\n{proposal_json}\n```"


def _detect_ordinary_code_edit_repair(
    message: str,
    reply: str,
    workspace_root: str,
) -> tuple[Optional[str], Optional[str]]:
    """Return (error_message, verified_rel_path) when an explicit existing-file edit got a plain code block."""
    low = (message or "").strip().lower()
    if not low or re.match(r"^(explain|what\s+does|how\s+does|why\s+does|write\s+a\s+new|create\s+a\s+new)\b", low):
        return None, None
    if not re.search(r"\b(change|modify|update|fix|refactor|replace|edit)\b", low):
        return None, None
    files = re.findall(
        r"([A-Za-z0-9_./\\-]+\.(?:py|tsx|ts|jsx|js|html|htm|css|json|md))\b",
        message,
    )
    if len(set(files)) != 1:
        return None, None
    rel_path = files[0].strip()
    if _is_sensitive_file(Path(rel_path)):
        return None, None
    try:
        PathValidator(workspace_root).validate_file(rel_path)
    except PathValidationError:
        return None, None
    if "codex_diff_proposal" in reply or "codex-diff_proposal" in reply:
        return None, None
    if not re.search(r"```(?:python|py|typescript|ts|tsx|javascript|js|jsx|html|css)\b[\s\S]*?```", reply):
        return None, None
    return "Response contained an ordinary code block instead of a structured codex-diff proposal.", rel_path


class ProposeEditRequest(BaseModel):
    project_id: str
    changes: List[FileChangeInput]


class ApplyEditRequest(BaseModel):
    project_id: str
    changes: List[ApplyChangeInput]


@router.post("/codex/propose-edit", response_model=List[FileChangeProposal])
def propose_edit(
    payload: ProposeEditRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> List[FileChangeProposal]:
    try:
        return propose_file_changes(
            project_id=payload.project_id,
            changes=payload.changes,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PathValidationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/codex/apply-edit", response_model=ApplyResult)
def apply_edit(
    payload: ApplyEditRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> ApplyResult:
    try:
        return apply_file_changes(
            project_id=payload.project_id,
            changes=payload.changes,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


class RunTestsRequest(BaseModel):
    project_id: str
    command: Optional[List[str]] = None


@router.get("/codex/discover-tests/{project_id}", response_model=TestDiscoveryResult)
def discover_tests(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestDiscoveryResult:
    try:
        return discover_project_tests(
            project_id=project_id,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/codex/run-tests", response_model=TestRunResult)
def run_tests(
    payload: RunTestsRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestRunResult:
    try:
        return run_project_tests(
            project_id=payload.project_id,
            owner_id=current_user.user_id,
            command=payload.command,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


_hunk_diff_manager = HunkDiffManager()


class DiffProposeRequest(BaseModel):
    workspace_token: str
    changes: List[FileChangeInput]


class DiffApplyRequest(BaseModel):
    approved: bool = False
    selected_hunk_ids: Optional[List[str]] = None


@router.post("/codex/diff/propose", response_model=DiffProposalRecord)
def propose_codex_diff(
    payload: DiffProposeRequest,
    current_user: User = Depends(get_current_user),
    terminal_manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> DiffProposalRecord:
    try:
        workspace_root = terminal_manager.resolve_workspace(
            owner_id=current_user.user_id,
            workspace_token=payload.workspace_token,
        )
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        return _hunk_diff_manager.create_proposal(
            owner_id=current_user.user_id,
            workspace_token=payload.workspace_token,
            workspace_root=workspace_root,
            changes=payload.changes,
        )
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/codex/diff/{proposal_id}", response_model=DiffProposalRecord)
def get_codex_diff(
    proposal_id: str,
    current_user: User = Depends(get_current_user),
) -> DiffProposalRecord:
    try:
        return _hunk_diff_manager.get_proposal(proposal_id, current_user.user_id)
    except DiffProposalError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/codex/diff/{proposal_id}/apply")
def apply_codex_diff(
    proposal_id: str,
    payload: DiffApplyRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    try:
        rec = _hunk_diff_manager.get_proposal(proposal_id, current_user.user_id)
        kept_ids = (
            payload.selected_hunk_ids
            if payload.selected_hunk_ids is not None
            else [h.hunk_id for f in rec.files for h in f.hunks]
        )
        applied_files, snapshot_id = _hunk_diff_manager.apply_proposal(
            proposal_id=proposal_id,
            owner_id=current_user.user_id,
            workspace_root=rec.workspace_root,
            kept_hunk_ids=kept_ids,
            approved=payload.approved,
        )
        return {
            "proposal_id": proposal_id,
            "snapshot_id": snapshot_id,
            "applied_files": applied_files,
            "applied_hunk_ids": kept_ids,
        }
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/codex/diff/{snapshot_id}/rollback")
def rollback_codex_diff(
    snapshot_id: str,
    current_user: User = Depends(get_current_user),
) -> dict:
    try:
        with _hunk_diff_manager._lock:
            snap = _hunk_diff_manager._snapshots.get(snapshot_id)
        if not snap or snap.owner_id != current_user.user_id:
            raise DiffProposalError("Rollback snapshot not found or expired.")
        restored_files = _hunk_diff_manager.rollback_snapshot(
            snapshot_id=snapshot_id,
            owner_id=current_user.user_id,
            workspace_root=snap.workspace_root,
        )
        return {
            "snapshot_id": snapshot_id,
            "restored_files": restored_files,
        }
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
