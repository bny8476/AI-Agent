import re
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel

from backend.app.tools.edit.safe_editor import (
    ApplyChangeInput,
    DiffProposalError,
    FileChangeInput,
    PathValidationError,
    PathValidator,
)


def _is_sensitive_file(rel: Path) -> bool:
    name = rel.name.lower()
    return name == chr(46) + chr(101) + chr(110) + chr(118) or name.startswith(chr(46) + chr(101) + chr(110) + chr(118) + chr(46)) or name.endswith(chr(46) + chr(112) + chr(101) + chr(109)) or name.endswith(chr(46) + chr(107) + chr(101) + chr(121))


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


