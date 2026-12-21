from pathlib import Path

import pytest

from backend.app.security.path_validator import PathValidationError, PathValidator
from backend.app.tools.search.search_files import iter_workspace_files


def test_binary_file_blocked(tmp_path: Path) -> None:
    img = tmp_path / "logo.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.validate_file("logo.png")


def test_oversized_file_blocked(tmp_path: Path) -> None:
    big = tmp_path / "big.txt"
    big.write_bytes(b"a" * 2048)
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError):
        validator.validate_file("big.txt", max_bytes=1024)


def test_credential_files_blocked(tmp_path: Path) -> None:
    for name in [".git-credentials", "credentials.json", "id_rsa", "server.pem"]:
        (tmp_path / name).write_text("secret", encoding="utf-8")
    validator = PathValidator(tmp_path)
    for name in [".git-credentials", "credentials.json", "id_rsa", "server.pem"]:
        with pytest.raises(PathValidationError):
            validator.resolve_safe_path(name)


def test_scan_respects_max_depth(tmp_path: Path) -> None:
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (tmp_path / "root.py").write_text("x = 1", encoding="utf-8")
    (deep / "deep.py").write_text("y = 2", encoding="utf-8")

    found = [rel for _, rel in iter_workspace_files(tmp_path, max_depth=1)]
    assert "root.py" in found
    assert "a/b/c/deep.py" not in found
