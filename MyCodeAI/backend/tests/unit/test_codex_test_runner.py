import sys
from pathlib import Path

import pytest

from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.tools.testing.test_runner import discover_project_tests, run_project_tests


def test_discover_python_and_js_and_unknown(tmp_path: Path) -> None:
    manager = ProjectManager()

    py_ws = tmp_path / "py_proj"
    py_ws.mkdir()
    (py_ws / "test_sample.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    py_proj = manager.create_project(ProjectCreate(name="Py", workspace_path=str(py_ws)), owner_id="u1")
    py_disc = discover_project_tests(py_proj.project_id, owner_id="u1", manager=manager)
    assert py_disc.framework == "pytest"
    assert py_disc.command == ["pytest", "-q"]
    assert "test_sample.py" in py_disc.test_files

    js_ws = tmp_path / "js_proj"
    js_ws.mkdir()
    (js_ws / "package.json").write_text('{"scripts": {"test": "vitest"}}', encoding="utf-8")
    js_proj = manager.create_project(ProjectCreate(name="JS", workspace_path=str(js_ws)), owner_id="u1")
    js_disc = discover_project_tests(js_proj.project_id, owner_id="u1", manager=manager)
    assert js_disc.framework == "npm"
    assert js_disc.command == ["npm", "test"]

    unk_ws = tmp_path / "unk_proj"
    unk_ws.mkdir()
    unk_proj = manager.create_project(ProjectCreate(name="Unk", workspace_path=str(unk_ws)), owner_id="u1")
    unk_disc = discover_project_tests(unk_proj.project_id, owner_id="u1", manager=manager)
    assert unk_disc.framework == "unknown"
    assert unk_disc.command == []


def test_run_project_tests_pass_fail_and_security(tmp_path: Path) -> None:
    manager = ProjectManager()
    ws = tmp_path / "run_proj"
    ws.mkdir()
    proj = manager.create_project(ProjectCreate(name="Run", workspace_path=str(ws)), owner_id="u1")

    ok = run_project_tests(
        proj.project_id,
        owner_id="u1",
        command=[sys.executable, "-c", "print('all good')"],
        manager=manager,
    )
    assert ok.status == "passed"
    assert ok.exit_code == 0
    assert "all good" in ok.output

    fail = run_project_tests(
        proj.project_id,
        owner_id="u1",
        command=[sys.executable, "-c", "import sys; sys.exit(2)"],
        manager=manager,
    )
    assert fail.status == "failed"
    assert fail.exit_code == 2

    blocked = run_project_tests(
        proj.project_id,
        owner_id="u1",
        command=["rm", "-rf", "."],
        manager=manager,
    )
    assert blocked.status == "error"
    assert blocked.error is not None

    with pytest.raises(ProjectNotFoundError):
        run_project_tests(proj.project_id, owner_id="other-user", manager=manager)
