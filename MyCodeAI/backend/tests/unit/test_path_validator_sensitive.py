"""Regression tests for sensitive-file exclusions in PathValidator."""

from __future__ import annotations

import pytest

from backend.app.security.path_validator import PathValidationError, PathValidator


@pytest.mark.parametrize(
    "filename",
    [
        ".npmrc",
        ".NPMRC",
        ".pypirc",
        "data.db",
        "DATA.DB",
        "app.sqlite",
        "app.sqlite3",
        "app.db-wal",
        "app.sqlite-shm",
    ],
)
def test_sensitive_files_are_blocked(tmp_path, filename: str) -> None:
    (tmp_path / filename).write_text("secret", encoding="utf-8")
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError, match="protected secret file"):
        validator.validate_file(filename)


def test_normal_files_remain_accessible(tmp_path) -> None:
    (tmp_path / "main.py").write_text("print('ok')\n", encoding="utf-8")
    validator = PathValidator(tmp_path)
    resolved = validator.validate_file("main.py")
    assert resolved == (tmp_path / "main.py").resolve()



@pytest.mark.parametrize(
    "ads_path",
    [
        "file.txt:stream",
        "file.txt::$DATA",
        "sub/file.txt:hidden",
    ],
)
def test_ntfs_ads_paths_are_rejected(tmp_path, ads_path: str) -> None:
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError, match="alternate data stream"):
        validator.validate_file(ads_path)


@pytest.mark.parametrize(
    "reserved",
    [
        "CON",
        "con.txt",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "LPT9",
        "sub/NUL.log",
        "CON .",
    ],
)
def test_windows_reserved_device_names_are_rejected(tmp_path, reserved: str) -> None:
    validator = PathValidator(tmp_path)
    with pytest.raises(PathValidationError, match="reserved Windows device name"):
        validator.validate_file(reserved)


@pytest.mark.parametrize("valid_name", ["console.txt", "printer.txt", "com10.txt"])
def test_similar_valid_filenames_and_drive_paths_allowed(tmp_path, valid_name: str) -> None:
    f = tmp_path / valid_name
    f.write_text("ok\n", encoding="utf-8")
    validator = PathValidator(tmp_path)
    assert validator.validate_file(valid_name) == f.resolve()
    assert validator.validate_file(str(f)) == f.resolve()
