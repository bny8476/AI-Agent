import tempfile
import time
from pathlib import Path

import pytest

from backend.app.tools.edit.safe_editor import (
    DiffProposalError,
    FileChangeInput,
    HunkDiffManager,
)


def test_hunk_diff_keep_discard_apply_and_rollback():
    mgr = HunkDiffManager(ttl_seconds=60)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / "app.py"
        target.write_text(
            "line1\nline2\nline3\nline4\nline5\nline6\nline7\nline8\nline9\nline10\n",
            encoding="utf-8",
        )
        new_content = (
            "line1_edited\nline2\nline3\nline4\nline5\n"
            "line6\nline7\nline8\nline9\nline10_edited\n"
        )
        rec = mgr.create_proposal(
            owner_id="u-alice",
            workspace_token="tok-1",
            workspace_root=str(root),
            changes=[FileChangeInput(path="app.py", proposed_content=new_content)],
        )
        assert len(rec.files) == 1
        assert len(rec.files[0].hunks) == 2

        # Keep only the first hunk
        kept = [rec.files[0].hunks[0].hunk_id]
        applied, snap_id = mgr.apply_proposal(
            rec.proposal_id, "u-alice", str(root), kept, approved=True
        )
        assert applied == ["app.py"]
        after_apply = target.read_text(encoding="utf-8")
        assert "line1_edited" in after_apply
        assert "line10_edited" not in after_apply

        # Duplicate apply rejected
        with pytest.raises(DiffProposalError):
            mgr.apply_proposal(rec.proposal_id, "u-alice", str(root), kept, approved=True)

        # Rollback succeeds
        restored = mgr.rollback_snapshot(snap_id, "u-alice", str(root))
        assert restored == ["app.py"]
        assert target.read_text(encoding="utf-8").startswith("line1\n")


def test_hunk_diff_security_and_conflict_checks():
    mgr = HunkDiffManager(ttl_seconds=60)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.py").write_text("x = 1\n", encoding="utf-8")

        # Sensitive file rejected
        with pytest.raises(DiffProposalError):
            mgr.create_proposal(
                "u-alice", "tok", str(root), [FileChangeInput(path=".env", proposed_content="X=1\n")]
            )

        rec = mgr.create_proposal(
            "u-alice", "tok", str(root), [FileChangeInput(path="a.py", proposed_content="x = 2\n")]
        )
        hunk_id = rec.files[0].hunks[0].hunk_id

        # Unapproved rejected
        with pytest.raises(DiffProposalError):
            mgr.apply_proposal(rec.proposal_id, "u-alice", str(root), [hunk_id], approved=False)

        # No hunks rejected
        with pytest.raises(DiffProposalError):
            mgr.apply_proposal(rec.proposal_id, "u-alice", str(root), [], approved=True)

        # Cross-user rejected
        with pytest.raises(DiffProposalError):
            mgr.apply_proposal(rec.proposal_id, "u-bob", str(root), [hunk_id], approved=True)

        # Stale source hash rejected
        (root / "a.py").write_text("x = 99\n", encoding="utf-8")
        with pytest.raises(DiffProposalError):
            mgr.apply_proposal(rec.proposal_id, "u-alice", str(root), [hunk_id], approved=True)
