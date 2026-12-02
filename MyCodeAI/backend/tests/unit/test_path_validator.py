from pathlib import Path

import pytest

from backend.app.security.path_validator import PathValidationError, PathValidator


def test_path_validator_allows_workspace_file(tmp_path: Path) -> None:
    sample = tmp_path / "main.py"
    sample.write_text("print('hi')", encoding="utf-8")

    validator = PathValidator(tmp_path)
    resolved = validator.resolve_safe_path("main.py")
    assert resolved == sample.resolve()


def test_path_validator_blocks_traversal(tmp_path: Path) -> None:
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.resolve_safe_path("../outside.txt")


def test_path_validator_blocks_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET=123", encoding="utf-8")

    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.resolve_safe_path(".env")
