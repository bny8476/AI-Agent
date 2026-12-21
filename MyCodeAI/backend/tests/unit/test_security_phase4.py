from pathlib import Path

import pytest

from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager
from backend.app.security.command_runner import CommandExecutionError, run_safe_command
from backend.app.security.path_validator import PathValidationError, PathValidator


def test_read_normal_project_file_allowed(tmp_path: Path) -> None:
    sample = tmp_path / "app.py"
    sample.write_text("print('hello')", encoding="utf-8")
    validator = PathValidator(tmp_path)
    resolved = validator.validate_file("app.py")
    assert resolved == sample.resolve()


def test_read_traversal_blocked(tmp_path: Path) -> None:
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.resolve_safe_path("../secret.txt")


def test_read_env_blocked(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=123", encoding="utf-8")
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.resolve_safe_path(".env")


def test_register_unauthorized_workspace_blocked(tmp_path: Path) -> None:
    approved_root = tmp_path / "approved"
    approved_root.mkdir()
    unauthorized = tmp_path / "other"
    unauthorized.mkdir()

    manager = ProjectManager(
        storage_path=tmp_path / "projects.json",
        allowed_roots=[approved_root],
    )
    with pytest.raises(PathValidationError):
        manager.create_project(ProjectCreate(name="Bad", workspace_path=str(unauthorized)))


def test_unapproved_destructive_command_rejected(tmp_path: Path) -> None:
    with pytest.raises(CommandExecutionError):
        run_safe_command(tmp_path, ["rm", "-rf", "."])
