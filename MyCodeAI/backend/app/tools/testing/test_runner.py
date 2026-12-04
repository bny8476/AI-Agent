import json
from pathlib import Path
import subprocess
import time
from typing import List, Optional

from pydantic import BaseModel

from backend.app.projects.manager import ProjectManager
from backend.app.security.command_runner import CommandExecutionError, run_safe_command


class TestDiscoveryResult(BaseModel):
    project_id: str
    framework: str
    command: List[str]
    test_files: List[str]


class TestRunResult(BaseModel):
    project_id: str
    command: List[str]
    working_dir: str = "."
    exit_code: int
    duration_seconds: float
    status: str  # passed | failed | timeout | error
    output: str
    error: Optional[str] = None


def discover_project_tests(
    project_id: str,
    owner_id: str,
    manager: ProjectManager | None = None,
) -> TestDiscoveryResult:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)
    root = Path(project.workspace_path)

    py_tests = [p.relative_to(root).as_posix() for p in root.rglob("test_*.py")]
    js_tests = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*.test.*")
        if "node_modules" not in p.parts
    ]

    if (root / "pytest.ini").exists() or (root / "pyproject.toml").exists() or py_tests:
        return TestDiscoveryResult(
            project_id=project_id,
            framework="pytest",
            command=["pytest", "-q"],
            test_files=py_tests[:20],
        )

    pkg_json = root / "package.json"
    if pkg_json.exists():
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
            scripts = pkg.get("scripts", {})
            if "test" in scripts:
                return TestDiscoveryResult(
                    project_id=project_id,
                    framework="npm",
                    command=["npm", "test"],
                    test_files=js_tests[:20],
                )
        except Exception:
            pass

    if (root / "pom.xml").exists():
        return TestDiscoveryResult(
            project_id=project_id,
            framework="maven",
            command=["mvn", "test"],
            test_files=[],
        )

    return TestDiscoveryResult(
        project_id=project_id,
        framework="unknown",
        command=[],
        test_files=[],
    )


def run_project_tests(
    project_id: str,
    owner_id: str,
    command: Optional[List[str]] = None,
    timeout_seconds: int = 30,
    max_output_chars: int = 4000,
    manager: ProjectManager | None = None,
) -> TestRunResult:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)

    cmd = command
    if not cmd:
        disc = discover_project_tests(project_id, owner_id=owner_id, manager=pm)
        cmd = disc.command

    if not cmd:
        return TestRunResult(
            project_id=project_id,
            command=[],
            exit_code=-1,
            duration_seconds=0.0,
            status="error",
            output="",
            error="No supported test framework detected.",
        )

    t0 = time.perf_counter()
    try:
        res = run_safe_command(
            project.workspace_path,
            cmd,
            approved=False,
            timeout_seconds=timeout_seconds,
        )
        duration = round(time.perf_counter() - t0, 3)
        combined = (res.stdout + "\n" + res.stderr).strip()[:max_output_chars]
        return TestRunResult(
            project_id=project_id,
            command=cmd,
            exit_code=res.returncode,
            duration_seconds=duration,
            status="passed" if res.returncode == 0 else "failed",
            output=combined,
        )
    except subprocess.TimeoutExpired:
        return TestRunResult(
            project_id=project_id,
            command=cmd,
            exit_code=-1,
            duration_seconds=round(time.perf_counter() - t0, 3),
            status="timeout",
            output="",
            error=f"Test execution timed out after {timeout_seconds}s.",
        )
    except (CommandExecutionError, FileNotFoundError, OSError) as exc:
        return TestRunResult(
            project_id=project_id,
            command=cmd,
            exit_code=-1,
            duration_seconds=round(time.perf_counter() - t0, 3),
            status="error",
            output="",
            error=str(exc),
        )
