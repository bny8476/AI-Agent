from pathlib import Path

import pytest

from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.security.path_validator import PathValidationError
from backend.app.tools.edit.safe_editor import (
    ApplyChangeInput,
    FileChangeInput,
    apply_file_changes,
    propose_file_changes,
)


def test_propose_diff_and_apply_multi_file(tmp_path: Path) -> None:
    ws = tmp_path / "edit_repo"
    ws.mkdir()
    (ws / "a.py").write_text("x = 1\n", encoding="utf-8")
    (ws / "b.py").write_text("y = 2\n", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Edit Repo", workspace_path=str(ws)),
        owner_id="edit-user",
    )

    proposals = propose_file_changes(
        proj.project_id,
        [
            FileChangeInput(path="a.py", proposed_content="x = 10\n", summary="Update x"),
            FileChangeInput(path="b.py", proposed_content="y = 20\n", summary="Update y"),
        ],
        owner_id="edit-user",
        manager=manager,
    )
    assert len(proposals) == 2
    assert "-x = 1" in proposals[0].diff and "+x = 10" in proposals[0].diff
    # Proposal alone does not modify disk
    assert (ws / "a.py").read_text(encoding="utf-8") == "x = 1\n"

    res = apply_file_changes(
        proj.project_id,
        [
            ApplyChangeInput(
                path=p.path,
                original_hash=p.original_hash,
                proposed_content=p.proposed_content,
            )
            for p in proposals
        ],
        owner_id="edit-user",
        manager=manager,
    )
    assert res.applied == ["a.py", "b.py"]
    assert res.failed == []
    assert (ws / "a.py").read_text(encoding="utf-8") == "x = 10\n"
    assert (ws / "b.py").read_text(encoding="utf-8") == "y = 20\n"


def test_stale_hash_and_security_rejections(tmp_path: Path) -> None:
    ws = tmp_path / "stale_repo"
    ws.mkdir()
    (ws / "a.py").write_text("x = 1\n", encoding="utf-8")
    (ws / ".env").write_text("SECRET=1\n", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Stale Repo", workspace_path=str(ws)),
        owner_id="edit-user",
    )

    # Sensitive file & traversal blocked
    with pytest.raises(PathValidationError):
        propose_file_changes(
            proj.project_id,
            [FileChangeInput(path=".env", proposed_content="HACKED=1")],
            owner_id="edit-user",
            manager=manager,
        )
    with pytest.raises(PathValidationError):
        propose_file_changes(
            proj.project_id,
            [FileChangeInput(path="../outside.py", proposed_content="x=1")],
            owner_id="edit-user",
            manager=manager,
        )

    # Wrong owner blocked
    with pytest.raises(ProjectNotFoundError):
        propose_file_changes(
            proj.project_id,
            [FileChangeInput(path="a.py", proposed_content="x=2\n")],
            owner_id="other-user",
            manager=manager,
        )

    # Stale hash rejected
    proposals = propose_file_changes(
        proj.project_id,
        [FileChangeInput(path="a.py", proposed_content="x = 2\n")],
        owner_id="edit-user",
        manager=manager,
    )
    (ws / "a.py").write_text("x = 999\n", encoding="utf-8")
    res = apply_file_changes(
        proj.project_id,
        [
            ApplyChangeInput(
                path="a.py",
                original_hash=proposals[0].original_hash,
                proposed_content="x = 2\n",
            )
        ],
        owner_id="edit-user",
        manager=manager,
    )
    assert res.applied == []
    assert res.failed == ["a.py"]
    assert (ws / "a.py").read_text(encoding="utf-8") == "x = 999\n"
