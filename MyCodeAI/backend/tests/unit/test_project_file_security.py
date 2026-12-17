import os
from pathlib import Path

import pytest

from backend.app.projects.manager import ProjectCreate, ProjectManager
from backend.app.security.path_validator import MAX_FILE_SIZE_BYTES, PathValidationError


def _can_create_symlink(tmp_path: Path) -> bool:
    target = tmp_path / "sym_target.txt"
    target.write_text("ok", encoding="utf-8")
    link = tmp_path / "sym_link.txt"
    try:
        os.symlink(target, link)
        return True
    except (OSError, NotImplementedError):
        return False
    finally:
        if link.exists() or link.is_symlink():
            link.unlink()
        if target.exists():
            target.unlink()


def test_project_manager_read_file_validation(tmp_path: Path) -> None:
    ws = tmp_path / "proj"
    ws.mkdir()
    (ws / "nested").mkdir()
    (ws / "nested" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (ws / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    oversized = ws / "big.txt"
    oversized.write_bytes(b"a" * (MAX_FILE_SIZE_BYTES + 1))

    manager = ProjectManager()
    proj = manager.create_project(ProjectCreate(name="demo", workspace_path=str(ws)), owner_id="u1")

    # 1. Normal supported text-file read succeeds
    content, size = manager.read_file(proj.project_id, "nested/app.py")
    assert "print('ok')" in content
    assert size > 0

    # 2. Oversized file read is rejected
    with pytest.raises(PathValidationError, match="max file size"):
        manager.read_file(proj.project_id, "big.txt")

    # 3. Binary-file read is rejected
    with pytest.raises(PathValidationError, match="binary file"):
        manager.read_file(proj.project_id, "image.png")

    # 4. Path traversal is rejected
    with pytest.raises(PathValidationError):
        manager.read_file(proj.project_id, "../outside.txt")

    # 5. Missing file retains FileNotFoundError
    with pytest.raises(FileNotFoundError):
        manager.read_file(proj.project_id, "missing.txt")


def test_project_manager_explorer_nested_and_symlinks(tmp_path: Path) -> None:
    ws = tmp_path / "proj"
    ws.mkdir()
    (ws / "src").mkdir()
    (ws / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")

    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "secret.txt").write_text("topsecret", encoding="utf-8")
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("outside", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(ProjectCreate(name="demo", workspace_path=str(ws)), owner_id="u1")

    # Normal nested directories remain visible
    tree = manager.list_files(proj.project_id)
    dir_names = [n.name for n in tree if n.type == "directory"]
    assert "src" in dir_names
    src_node = next(n for n in tree if n.name == "src")
    assert any(c.name == "main.py" for c in (src_node.children or []))

    if not _can_create_symlink(tmp_path):
        pytest.skip("OS/environment does not permit creating symlinks")

    os.symlink(outside_dir, ws / "ext_dir", target_is_directory=True)
    os.symlink(outside_file, ws / "ext_file.txt", target_is_directory=False)

    tree_after = manager.list_files(proj.project_id)
    names_after = [n.name for n in tree_after]
    assert "ext_dir" not in names_after
    assert "ext_file.txt" not in names_after

    with pytest.raises(PathValidationError):
        manager.read_file(proj.project_id, "ext_file.txt")
