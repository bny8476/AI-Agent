import pytest

from backend.app.security.arg_filter import validate_command_args
from backend.app.security.command_runner import CommandExecutionError, run_safe_command


@pytest.mark.parametrize("bad_arg", ["a&b", "%PATH%", "foo^bar", "hello!world"])
def test_arg_filter_rejects_batch_metacharacters_on_windows_cmd(bad_arg: str) -> None:
    with pytest.raises(ValueError, match="Disallowed shell operator"):
        validate_command_args(
            ["npm", "run", bad_arg],
            platform="win32",
            resolved_executable=r"C:\Program Files\nodejs\npm.cmd",
        )


def test_git_log_pretty_percent_h_allowed_on_any_platform() -> None:
    validate_command_args(["git", "log", "--pretty=%h"], platform="win32", resolved_executable=r"C:\Git\cmd\git.exe")
    validate_command_args(["git", "log", "--pretty=%h"], platform="linux", resolved_executable="/usr/bin/git")


def test_unresolved_executable_on_win32_is_strict() -> None:
    with pytest.raises(ValueError, match="Disallowed shell operator"):
        validate_command_args(["npm", "run", "a&b"], platform="win32", resolved_executable=None)


def test_command_runner_timeout_raises_command_execution_error(tmp_path) -> None:
    with pytest.raises(CommandExecutionError):
        run_safe_command(
            tmp_path,
            ["python", "-c", "import time; time.sleep(5)"],
            timeout_seconds=1,
        )
