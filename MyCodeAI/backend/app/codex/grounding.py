import re
from typing import List, Optional

_GROUNDING_IGNORE_TOKENS = {
    "true", "false", "null", "undefined", "return", "const", "let", "var", "function",
    "def", "class", "import", "from", "export", "default", "async", "await", "if", "else",
    "for", "while", "try", "catch", "throw", "new", "this", "super", "extends", "implements",
    "interface", "type", "enum", "public", "private", "protected", "static", "readonly",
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
