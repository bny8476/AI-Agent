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


def test_codex_routes_unique_and_openapi_valid():
    from backend.app.main import app
    from backend.app.api.routes.codex import router as codex_router

    expected = [
        ("GET", "/api/codex/discover-tests/{project_id}"),
        ("POST", "/api/codex/run-tests"),
        ("POST", "/api/codex/diff/propose"),
        ("GET", "/api/codex/diff/{proposal_id}"),
        ("POST", "/api/codex/diff/{proposal_id}/apply"),
        ("POST", "/api/codex/diff/{snapshot_id}/rollback"),
    ]
    for method, path in expected:
        matches = [
            r
            for r in codex_router.routes
            if getattr(r, "path", None) == path and method in getattr(r, "methods", set())
        ]
        assert len(matches) == 1, f"Expected 1 route for {method} {path}, found {len(matches)}"

    schema = app.openapi()
    for method, path in expected:
        assert path in schema["paths"]


def test_multi_file_atomic_apply_stale_and_compensation(tmp_path, monkeypatch):
    import os
    from backend.app.tools.edit.safe_editor import (
        DiffProposalError,
        FileChangeInput,
        HunkDiffManager,
    )

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    mgr = HunkDiffManager()

    # 1. Successful two-file modification, then rollback
    prop = mgr.create_proposal(
        owner_id="u1",
        workspace_token="t1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(path="a.py", proposed_content="x = 10\n"),
            FileChangeInput(path="b.py", proposed_content="y = 20\n"),
        ],
    )
    kept = [h.hunk_id for f in prop.files for h in f.hunks]
    applied, snap_id = mgr.apply_proposal(prop.proposal_id, "u1", str(tmp_path), kept, approved=True)
    assert set(applied) == {"a.py", "b.py"}
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 10\n"
    assert (tmp_path / "b.py").read_text(encoding="utf-8") == "y = 20\n"
    mgr.rollback_snapshot(snap_id, "u1", str(tmp_path))
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (tmp_path / "b.py").read_text(encoding="utf-8") == "y = 2\n"

    # 2. Stale second file detected BEFORE first file is modified
    prop2 = mgr.create_proposal(
        owner_id="u1",
        workspace_token="t1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(path="a.py", proposed_content="x = 20\n"),
            FileChangeInput(path="b.py", proposed_content="y = 20\n"),
        ],
    )
    (tmp_path / "b.py").write_text("y = 999\n", encoding="utf-8")
    kept2 = [h.hunk_id for f in prop2.files for h in f.hunks]
    try:
        mgr.apply_proposal(prop2.proposal_id, "u1", str(tmp_path), kept2, approved=True)
        assert False, "Expected DiffProposalError for stale b.py"
    except DiffProposalError:
        pass
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 1\n"

    # 3. Simulated second-file replacement failure restores first file & cleans temp files
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    prop3 = mgr.create_proposal(
        owner_id="u1",
        workspace_token="t1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(path="a.py", proposed_content="x = 30\n"),
            FileChangeInput(path="b.py", proposed_content="y = 30\n"),
        ],
    )
    kept3 = [h.hunk_id for f in prop3.files for h in f.hunks]
    real_replace = os.replace
    calls = {"n": 0}

    def _flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("Simulated disk error on second file")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _flaky_replace)
    try:
        mgr.apply_proposal(prop3.proposal_id, "u1", str(tmp_path), kept3, approved=True)
        assert False, "Expected DiffProposalError"
    except DiffProposalError as exc:
        assert "restored=['a.py']" in str(exc)
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (tmp_path / "b.py").read_text(encoding="utf-8") == "y = 2\n"
    assert not list(tmp_path.glob(".mycodeai_stage_*"))


def test_compensation_cleans_up_restore_temp_files_on_failure(tmp_path, monkeypatch):
    import os
    from backend.app.tools.edit.safe_editor import (
        DiffProposalError,
        FileChangeInput,
        HunkDiffManager,
    )

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    mgr = HunkDiffManager()

    prop = mgr.create_proposal(
        owner_id="u1",
        workspace_token="t1",
        workspace_root=str(tmp_path),
        changes=[
            FileChangeInput(path="a.py", proposed_content="x = 10\n"),
            FileChangeInput(path="b.py", proposed_content="y = 20\n"),
        ],
    )
    kept = [h.hunk_id for f in prop.files for h in f.hunks]
    real_replace = os.replace
    calls = {"n": 0}

    def _fail_commit_and_restore(src, dst):
        calls["n"] += 1
        if calls["n"] in (2, 3):  # 2nd commit fails, 1st restore fails
            raise OSError("Simulated os.replace failure")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _fail_commit_and_restore)
    try:
        mgr.apply_proposal(prop.proposal_id, "u1", str(tmp_path), kept, approved=True)
        assert False, "Expected DiffProposalError"
    except DiffProposalError as exc:
        assert "incomplete recovery" in str(exc)
        assert "failed=['a.py']" in str(exc)

    assert not list(tmp_path.glob(".mycodeai_restore_*"))
    assert not list(tmp_path.glob(".mycodeai_stage_*"))


def test_http_codex_diff_apply_and_rollback_endpoints(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import get_current_user
    from backend.app.terminal.session_manager import TerminalSessionManager

    target = tmp_path / "calc.py"
    target.write_text("def calc(x):\n    return x\n", encoding="utf-8")

    user_a = MagicMock(user_id="user-a", id="user-a", username="a")
    user_b = MagicMock(user_id="user-b", id="user-b", username="b")
    app.dependency_overrides[get_current_user] = lambda: user_a

    try:
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)

            # 1. Propose
            r_prop = client.post(
                "/api/codex/diff/propose",
                json={
                    "workspace_token": "tok",
                    "changes": [{"path": "calc.py", "patches": [{"start_line": 2, "original_text": "    return x", "replacement_text": "    return x * 2"}]}],
                },
            )
            assert r_prop.status_code == 200
            prop = r_prop.json()
            pid = prop["proposal_id"]
            hunk_id = prop["files"][0]["hunks"][0]["hunk_id"]

            # 2. Apply with approved=false -> 400, file unchanged
            r_unapproved = client.post(f"/api/codex/diff/{pid}/apply", json={"approved": False, "selected_hunk_ids": [hunk_id]})
            assert r_unapproved.status_code == 400
            assert target.read_text(encoding="utf-8") == "def calc(x):\n    return x\n"

            # 3. Apply unknown proposal -> 400
            assert client.post("/api/codex/diff/nonexistent/apply", json={"approved": True, "selected_hunk_ids": [hunk_id]}).status_code == 400

            # 4. Apply invalid hunk id -> 400
            assert client.post(f"/api/codex/diff/{pid}/apply", json={"approved": True, "selected_hunk_ids": ["bad::h99"]}).status_code == 400

            # 5. Apply by different user -> 400, file unchanged
            app.dependency_overrides[get_current_user] = lambda: user_b
            assert client.post(f"/api/codex/diff/{pid}/apply", json={"approved": True, "selected_hunk_ids": [hunk_id]}).status_code == 400
            app.dependency_overrides[get_current_user] = lambda: user_a

            # 6. Apply with approved=true -> 200, exact 4 fields, file updated
            r_apply = client.post(f"/api/codex/diff/{pid}/apply", json={"approved": True, "selected_hunk_ids": [hunk_id]})
            assert r_apply.status_code == 200
            body = r_apply.json()
            assert set(body.keys()) == {"proposal_id", "snapshot_id", "applied_files", "applied_hunk_ids"}
            assert body["applied_files"] == ["calc.py"]
            assert body["applied_hunk_ids"] == [hunk_id]
            assert target.read_text(encoding="utf-8") == "def calc(x):\n    return x * 2\n"
            assert str(tmp_path) not in str(body)

            # 7. Rollback -> 200, exact 2 fields, original content restored
            snap_id = body["snapshot_id"]
            r_rb = client.post(f"/api/codex/diff/{snap_id}/rollback")
            assert r_rb.status_code == 200
            rb_body = r_rb.json()
            assert set(rb_body.keys()) == {"snapshot_id", "restored_files"}
            assert rb_body["restored_files"] == ["calc.py"]
            assert target.read_text(encoding="utf-8") == "def calc(x):\n    return x\n"
    finally:
        app.dependency_overrides.clear()
