"""Unit tests for run_safe_command and ToolRegistry hardening."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.app.agent.tool_registry import ToolNotFoundError, ToolRegistry
from backend.app.security.command_runner import CommandExecutionError, run_safe_command


@pytest.mark.parametrize(
    "bad_arg",
    ["a&&b", "a||b", "a;b", "a|b", "a>b", "a>>b", "a<b", "$(id)", "`id`", "a\nb", "a\rb"],
)
def test_run_safe_command_rejects_dangerous_tokens(tmp_path: Path, bad_arg: str):
    with pytest.raises(CommandExecutionError, match="Disallowed shell operator"):
        run_safe_command(tmp_path, ["pytest", bad_arg])


@pytest.mark.parametrize("bad_arg", ["a&b", "%PATH%", "a^b", "a!b"])
def test_run_safe_command_rejects_batch_tokens_on_cmd_and_allows_on_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_arg: str
) -> None:
    monkeypatch.setattr("backend.app.security.arg_filter.sys.platform", "win32")
    monkeypatch.setattr("backend.app.security.command_runner.shutil.which", lambda _cmd: r"C:\tools\npm.CMD")
    with pytest.raises(CommandExecutionError, match="Disallowed shell operator"):
        run_safe_command(tmp_path, ["npm", bad_arg])


@pytest.mark.parametrize(
    "bad_args",
    [[], "pytest", ["pytest", ""], ["pytest", 123], [["pytest"]]],
)
def test_run_safe_command_rejects_invalid_arg_structures(tmp_path: Path, bad_args):
    with pytest.raises(CommandExecutionError):
        run_safe_command(tmp_path, bad_args)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_timeout", [0, -1, 31, 999, True, False, "15", 1.5])
def test_run_safe_command_rejects_invalid_timeouts(tmp_path: Path, bad_timeout):
    with pytest.raises(CommandExecutionError, match="timeout_seconds"):
        run_safe_command(tmp_path, ["pytest"], timeout_seconds=bad_timeout)  # type: ignore[arg-type]


def test_run_safe_command_normalizes_windows_suffixes_and_uses_shell_false(tmp_path: Path):
    fake_proc = SimpleNamespace(returncode=0, stdout="ok", stderr="")
    with patch("backend.app.security.command_runner.subprocess.run", return_value=fake_proc) as mock_run:
        res = run_safe_command(tmp_path, ["npm.cmd", "test"])
        assert res.returncode == 0
        _, kwargs = mock_run.call_args
        assert kwargs["shell"] is False
        assert kwargs["timeout"] == 15

    with pytest.raises(CommandExecutionError, match="not in the allowlist"):
        run_safe_command(tmp_path, ["evil.bat", "arg"])

    with patch("backend.app.security.command_runner.subprocess.run", return_value=fake_proc):
        res = run_safe_command(tmp_path, ["custom.bat", "arg"], approved=True, timeout_seconds=30)
        assert res.returncode == 0


def test_tool_registry_rejects_unknown_tool_and_unexpected_args(tmp_path: Path):
    registry = ToolRegistry()
    with pytest.raises(ToolNotFoundError):
        registry.execute("nonexistent_tool", tmp_path)

    with pytest.raises(ValueError, match="Unexpected argument"):
        registry.execute("read_file", tmp_path, relative_path="a.py", extra="nope")


def test_tool_registry_validates_required_types_and_bounds(tmp_path: Path):
    (tmp_path / "a.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
    registry = ToolRegistry()

    with pytest.raises(ValueError, match="Missing required argument"):
        registry.execute("read_file", tmp_path)

    with pytest.raises(TypeError, match="must be an integer"):
        registry.execute("read_file", tmp_path, relative_path="a.py", max_bytes=True)

    with pytest.raises(ValueError, match="between 1 and 65536"):
        registry.execute("read_file", tmp_path, relative_path="a.py", max_bytes=100_000)

    with pytest.raises(ValueError, match="between 1 and 200"):
        registry.execute("search_files", tmp_path, max_results=201)

    with pytest.raises(ValueError, match="between 1 and 30"):
        registry.execute("run_command", tmp_path, args=["pytest"], timeout_seconds=31)

    assert "def hello" in registry.execute("read_file", tmp_path, relative_path="a.py", max_bytes=64)


def test_tool_registry_llm_approved_true_cannot_authorize_non_allowlisted_command(tmp_path: Path):
    registry = ToolRegistry()
    # Even if an LLM-generated TOOL_CALL passes approved=True to execute(),
    # ToolRegistry does not forward approved to run_safe_command.
    with pytest.raises(CommandExecutionError, match="not in the allowlist"):
        registry.execute("run_command", tmp_path, approved=True, args=["whoami"])
