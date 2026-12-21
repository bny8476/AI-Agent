from pathlib import Path

import pytest

from backend.app.api.routes.codex import (
    _build_server_proposal_from_code_block,
    _inspect_codex_proposal_for_repair,
    read_workspace_context,
)
from backend.app.tools.edit.safe_editor import (
    DiffProposalError,
    FileChangeInput,
    HunkDiffManager,
    LineRangePatch,
)


def test_multifile_partial_hunk_apply_and_rollback(tmp_path: Path):
    f1 = tmp_path / "a.py"
    f2 = tmp_path / "b.py"
    f1.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    f2.write_text("def beta():\n    return 2\n", encoding="utf-8")

    mgr = HunkDiffManager()
    proposal = mgr.create_proposal(
        owner_id="user-1",
        workspace_token="ws-tok-1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(
                path="a.py",
                patches=[LineRangePatch(start_line=2, original_text="    return 1", replacement_text="    return 10")],
            ),
            FileChangeInput(
                path="b.py",
                patches=[LineRangePatch(start_line=2, original_text="    return 2", replacement_text="    return 20")],
            ),
        ],
    )

    # Keep only a.py's hunk, reject b.py's hunk
    a_hunk_id = next(h.hunk_id for fc in proposal.files for h in fc.hunks if fc.path == "a.py")
    applied, snapshot_id = mgr.apply_proposal(
        proposal.proposal_id,
        owner_id="user-1",
        workspace_root=str(tmp_path),
        kept_hunk_ids=[a_hunk_id],
        approved=True,
    )
    assert "a.py" in applied
    assert f1.read_text(encoding="utf-8") == "def alpha():\n    return 10\n"
    assert f2.read_text(encoding="utf-8") == "def beta():\n    return 2\n"

    restored = mgr.rollback_snapshot(snapshot_id, owner_id="user-1", workspace_root=str(tmp_path))
    assert "a.py" in restored
    assert f1.read_text(encoding="utf-8") == "def alpha():\n    return 1\n"
    assert f2.read_text(encoding="utf-8") == "def beta():\n    return 2\n"


def test_interrupted_backend_restart_and_stale_hash_leave_files_untouched(tmp_path: Path):
    target = tmp_path / "calc.py"
    target.write_text("def calc(x):\n    return x\n", encoding="utf-8")

    mgr1 = HunkDiffManager()
    proposal = mgr1.create_proposal(
        owner_id="user-1",
        workspace_token="ws-tok-1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(
                path="calc.py",
                patches=[LineRangePatch(start_line=2, original_text="    return x", replacement_text="    return x * 2")],
            )
        ],
    )

    # 1. Simulated backend restart (fresh in-memory HunkDiffManager)
    mgr2 = HunkDiffManager()
    with pytest.raises(DiffProposalError):
        mgr2.apply_proposal(
            proposal.proposal_id,
            owner_id="user-1",
            workspace_root=str(tmp_path),
            kept_hunk_ids=None,
            approved=True,
        )
    assert target.read_text(encoding="utf-8") == "def calc(x):\n    return x\n"

    # 2. File changed on disk after proposing (stale hash)
    target.write_text("def calc(x):\n    return x + 1\n", encoding="utf-8")
    with pytest.raises(DiffProposalError):
        mgr1.apply_proposal(
            proposal.proposal_id,
            owner_id="user-1",
            workspace_root=str(tmp_path),
            kept_hunk_ids=None,
            approved=True,
        )
    assert target.read_text(encoding="utf-8") == "def calc(x):\n    return x + 1\n"


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "```python\ndef f():\n    return 1\n```\n```python\ndef g():\n    return 2\n```",
        "```javascript\nfunction f() { return 1; }\n```",
    ],
)
def test_malformed_model_output_code_blocks_rejected(tmp_path: Path, reply: str):
    target = tmp_path / "app.py"
    target.write_text("def f():\n    return 0\n", encoding="utf-8")

    built = _build_server_proposal_from_code_block("Change f in app.py to return 1", reply, str(tmp_path))
    assert built is None
    assert target.read_text(encoding="utf-8") == "def f():\n    return 0\n"


def test_malformed_json_extra_keys_and_outside_workspace_path_rejected(tmp_path: Path):
    target = tmp_path / "app.py"
    target.write_text("def f():\n    return 0\n", encoding="utf-8")

    missing_fields_reply = (
        '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"app.py"}]}\n```'
    )
    err1, _ = _inspect_codex_proposal_for_repair(missing_fields_reply, str(tmp_path))
    assert err1 is not None

    outside_reply = (
        '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"../secret.py",'
        '"proposed_content":"x=1"}]}\n```'
    )
    err2, _ = _inspect_codex_proposal_for_repair(outside_reply, str(tmp_path))
    assert err2 is not None
    assert target.read_text(encoding="utf-8") == "def f():\n    return 0\n"


def test_retrieval_theme_toggle_missing_function_and_large_file(tmp_path: Path):
    js = tmp_path / "app.js"
    js.write_text(
        "themeToggle.addEventListener('click', () => document.body.classList.toggle('dark'));\n"
        + ("// filler\n" * 20)
        + "taskForm.addEventListener('submit', function createNewTask(e) { e.preventDefault(); });\n",
        encoding="utf-8",
    )
    large = tmp_path / "big.py"
    large.write_text("# filler\n" * 4500 + "def target_needle():\n    return 42\n", encoding="utf-8")

    ctx_theme = read_workspace_context(str(tmp_path), "Find the event handler responsible for creating a new task")
    assert "createNewTask" in ctx_theme

    ctx_missing = read_workspace_context(str(tmp_path), "Where is completely_nonexistent_fn?")
    assert "completely_nonexistent_fn" not in ctx_missing

    ctx_large = read_workspace_context(str(tmp_path), "Explain target_needle in big.py")
    assert "target_needle" in ctx_large


def test_non_python_js_supported_and_html_falls_back(tmp_path: Path):
    js = tmp_path / "util.js"
    js.write_text("function double(n) {\n  return n;\n}\n", encoding="utf-8")
    html = tmp_path / "index.html"
    html.write_text("<div>Hello</div>\n", encoding="utf-8")

    js_built = _build_server_proposal_from_code_block(
        "Change double in util.js to return n * 2",
        "```javascript\nfunction double(n) {\n  return n * 2;\n}\n```",
        str(tmp_path),
    )
    assert js_built is not None
    assert "util.js" in js_built

    html_built = _build_server_proposal_from_code_block(
        "Change index.html to say World",
        "```html\n<div>World</div>\n```",
        str(tmp_path),
    )
    assert html_built is None
