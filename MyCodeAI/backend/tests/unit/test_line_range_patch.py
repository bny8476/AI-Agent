from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.tools.edit.safe_editor import (
    MAX_PATCH_FILES_PER_PROPOSAL,
    MAX_PATCH_OPS_PER_FILE,
    MAX_PATCH_ORIGINAL_CHARS,
    MAX_PATCH_REPLACEMENT_CHARS,
    DiffProposalError,
    FileChangeInput,
    HunkDiffManager,
    LineRangePatch,
    _synthesize_patched_content,
)


def test_schema_validation() -> None:
    # Full-file and targeted-patch accepted
    assert FileChangeInput(path="a.py", proposed_content="x = 1\n").proposed_content == "x = 1\n"
    p = FileChangeInput(
        path="a.py",
        patches=[LineRangePatch(start_line=1, original_text="x = 1", replacement_text="x = 2")],
    )
    assert p.patches is not None and len(p.patches) == 1

    # Both or neither rejected
    with pytest.raises(ValidationError):
        FileChangeInput(
            path="a.py",
            proposed_content="x = 1",
            patches=[LineRangePatch(original_text="x = 1", replacement_text="x = 2")],
        )
    with pytest.raises(ValidationError):
        FileChangeInput(path="a.py")
    with pytest.raises(ValidationError):
        FileChangeInput(path="a.py", patches=[])

    # Invalid start_line / original_text / replacement_text
    with pytest.raises(ValidationError):
        LineRangePatch(start_line=0, original_text="a", replacement_text="b")
    with pytest.raises(ValidationError):
        LineRangePatch(start_line=True, original_text="a", replacement_text="b")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        LineRangePatch(original_text="   ", replacement_text="b")
    with pytest.raises(ValidationError):
        LineRangePatch(original_text="a", replacement_text=123)  # type: ignore[arg-type]


def test_matching_and_multi_patch_synthesis() -> None:
    src = "line1\nline2\nline3\nline4\nline2\n"
    # Exact match at start_line
    out = _synthesize_patched_content(
        src,
        [LineRangePatch(start_line=2, original_text="line2", replacement_text="LINE2")],
    )
    assert out == "line1\nLINE2\nline3\nline4\nline2\n"

    # Wrong start_line rejected (never relocated)
    with pytest.raises(DiffProposalError, match="start_line 3"):
        _synthesize_patched_content(
            src,
            [LineRangePatch(start_line=3, original_text="line2", replacement_text="X")],
        )

    # Ambiguous without start_line rejected
    with pytest.raises(DiffProposalError, match="multiple locations"):
        _synthesize_patched_content(
            src,
            [LineRangePatch(original_text="line2", replacement_text="X")],
        )

    # Unique without start_line accepted
    out_u = _synthesize_patched_content(
        src,
        [LineRangePatch(original_text="line3\nline4", replacement_text="L3\nL4")],
    )
    assert out_u == "line1\nline2\nL3\nL4\nline2\n"

    # Reverse-order non-overlapping patches
    out_m = _synthesize_patched_content(
        src,
        [
            LineRangePatch(start_line=5, original_text="line2", replacement_text="END2"),
            LineRangePatch(start_line=1, original_text="line1", replacement_text="START1"),
        ],
    )
    assert out_m == "START1\nline2\nline3\nline4\nEND2\n"

    # Overlapping / duplicate rejected
    with pytest.raises(DiffProposalError, match="Overlapping"):
        _synthesize_patched_content(
            src,
            [
                LineRangePatch(start_line=2, original_text="line2\nline3", replacement_text="A"),
                LineRangePatch(start_line=3, original_text="line3", replacement_text="B"),
            ],
        )


def test_formatting_preservation() -> None:
    # CRLF preserved
    crlf = "a = 1\r\nb = 2\r\nc = 3\r\n"
    assert _synthesize_patched_content(
        crlf, [LineRangePatch(start_line=2, original_text="b = 2", replacement_text="b = 20")]
    ) == "a = 1\r\nb = 20\r\nc = 3\r\n"

    # Mixed line endings outside target preserved
    mixed = "a = 1\r\nb = 2\nc = 3\r\n"
    assert _synthesize_patched_content(
        mixed, [LineRangePatch(start_line=2, original_text="b = 2", replacement_text="b = 20")]
    ) == "a = 1\r\nb = 20\nc = 3\r\n"

    # No final newline preserved
    no_nl = "a = 1\nb = 2"
    assert _synthesize_patched_content(
        no_nl, [LineRangePatch(start_line=2, original_text="b = 2", replacement_text="b = 20")]
    ) == "a = 1\nb = 20"

    # Empty file rejects non-empty match
    with pytest.raises(DiffProposalError):
        _synthesize_patched_content("", [LineRangePatch(original_text="a", replacement_text="b")])


def test_limits_and_hunk_diff_lifecycle(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        LineRangePatch(original_text="x" * (MAX_PATCH_ORIGINAL_CHARS + 1), replacement_text="y")
    with pytest.raises(ValidationError):
        LineRangePatch(original_text="x", replacement_text="y" * (MAX_PATCH_REPLACEMENT_CHARS + 1))
    with pytest.raises(ValidationError):
        FileChangeInput(
            path="a.py",
            patches=[LineRangePatch(original_text="x", replacement_text="y")] * (MAX_PATCH_OPS_PER_FILE + 1),
        )

    mgr = HunkDiffManager()
    # > MAX_PATCH_FILES_PER_PROPOSAL rejected
    too_many_files = [
        FileChangeInput(path=f"f{i}.py", patches=[LineRangePatch(original_text="a", replacement_text="b")])
        for i in range(MAX_PATCH_FILES_PER_PROPOSAL + 1)
    ]
    with pytest.raises(DiffProposalError, match="patched files"):
        mgr.create_proposal("u1", "tok", str(tmp_path), too_many_files)

    # Full lifecycle: propose -> does not modify disk -> apply(approved=True) -> rollback
    target = tmp_path / "app.py"
    target.write_text("x = 1\ny = 2\n", encoding="utf-8")
    prop = mgr.create_proposal(
        "u1",
        "tok",
        str(tmp_path),
        [FileChangeInput(path="app.py", patches=[LineRangePatch(start_line=1, original_text="x = 1", replacement_text="x = 10")])],
    )
    assert target.read_text(encoding="utf-8") == "x = 1\ny = 2\n"
    hunk_ids = [h.hunk_id for h in prop.files[0].hunks]
    _, snapshot_id = mgr.apply_proposal(prop.proposal_id, "u1", str(tmp_path), hunk_ids, approved=True)
    assert target.read_text(encoding="utf-8") == "x = 10\ny = 2\n"
    mgr.rollback_snapshot(snapshot_id, "u1", str(tmp_path))
    assert target.read_text(encoding="utf-8") == "x = 1\ny = 2\n"


def test_invalid_numeric_path_rejected(tmp_path: Path) -> None:
    (tmp_path / "test_calculator.py").write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    mgr = HunkDiffManager()
    with pytest.raises(Exception):
        mgr.create_proposal(
            "u1",
            "tok",
            str(tmp_path),
            [FileChangeInput(path="1", patches=[LineRangePatch(original_text="return price", replacement_text="return price * 2")])],
        )
