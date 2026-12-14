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
from backend.app.security.path_validator import PathValidationError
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

        lower_line = text_line.lower()
        score = sum(1 for t in terms if t in lower_line) if terms else 0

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

    matched_indices = [
        idx for idx, line in enumerate(lines)
        if terms and any(t in line.lower() for t in terms)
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

    # Strip fenced codex-diff / codex-command blocks before scanning
    scan_text = re.sub(
        r"```(?:codex-diff|codex-command)\b[\s\S]*?```",
        "",
        reply,
    )

    unsupported: List[str] = []
    ambiguous = False

    def _add_unsupported(item: str) -> None:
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
        "When proposing file edits, emit a fenced block:\n"
        "```codex-diff\n"
        "{\"type\":\"codex_diff_proposal\",\"changes\":[{\"path\":\"relative/path\",\"proposed_content\":\"full updated file content\"}]}\n"
        "```\n"
        "When proposing a terminal command, emit:\n"
        "```codex-command\n"
        "{\"type\":\"codex_command_proposal\",\"command\":\"exact command\"}\n"
        "```\n"
    )
    if workspace_context:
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
            f"Read-only workspace context from the user's opened folder:\n\n{workspace_context}"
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

    validated_reply = (
        validate_codex_grounding(result.content, workspace_context)
        if workspace_context
        else result.content
    )

    return ChatResponse(
        reply=validated_reply,
        model=result.model,
        provider=result.provider,
        usage=result.usage,
        request_id=request_id,
        workspace_excerpts=_parse_workspace_excerpts(workspace_context) if workspace_context else None,
    )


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
        return _hunk_diff_manager.apply_proposal(
            proposal_id=proposal_id,
            owner_id=current_user.user_id,
            approved=payload.approved,
            selected_hunk_ids=payload.selected_hunk_ids,
        )
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/codex/diff/{snapshot_id}/rollback")
def rollback_codex_diff(
    snapshot_id: str,
    current_user: User = Depends(get_current_user),
) -> dict:
    try:
        return _hunk_diff_manager.rollback(snapshot_id, current_user.user_id)
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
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
        return _hunk_diff_manager.apply_proposal(
            proposal_id=proposal_id,
            owner_id=current_user.user_id,
            approved=payload.approved,
            selected_hunk_ids=payload.selected_hunk_ids,
        )
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/codex/diff/{snapshot_id}/rollback")
def rollback_codex_diff(
    snapshot_id: str,
    current_user: User = Depends(get_current_user),
) -> dict:
    try:
        return _hunk_diff_manager.rollback(snapshot_id, current_user.user_id)
    except (DiffProposalError, PathValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
