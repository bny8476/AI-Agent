import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Set

from backend.app.security.path_validator import PathValidator

ALLOWED_COMMANDS: Set[str] = {"pytest", "python", "git", "ls", "dir", "npm"}
BLOCKED_COMMANDS: Set[str] = {"rm", "del", "rmdir", "format", "shutdown", "mkfs", "dd"}
_DANGEROUS_ARG_TOKENS: tuple[str, ...] = (
    "&&",
    "||",
    "&",
    ";",
    "|",
    ">",
    ">>",
    "<",
    "$(",
    "`",
    "%",
    "^",
    "\n",
    "\r",
)
_MIN_TIMEOUT_SECONDS = 1
_MAX_TIMEOUT_SECONDS = 30


class CommandExecutionError(Exception):
    """Raised when a command is blocked, unapproved, or fails safety checks."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


def run_safe_command(
    workspace_root: str | Path,
    args: List[str],
    *,
    approved: bool = False,
    timeout_seconds: int = 15,
) -> CommandResult:
    """Execute a command inside a validated workspace with allowlist and timeout."""
    if not isinstance(args, list) or not args or any(not isinstance(a, str) or a == "" for a in args):
        raise CommandExecutionError("Command arguments must be a non-empty list of non-empty strings.")

    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or not (_MIN_TIMEOUT_SECONDS <= timeout_seconds <= _MAX_TIMEOUT_SECONDS)
    ):
        raise CommandExecutionError(
            f"timeout_seconds must be an integer between {_MIN_TIMEOUT_SECONDS} and {_MAX_TIMEOUT_SECONDS}."
        )

    for arg in args:
        for tok in _DANGEROUS_ARG_TOKENS:
            if tok in arg:
                raise CommandExecutionError(f"Disallowed shell operator '{tok}' in command argument.")

    validator = PathValidator(workspace_root)
    executable = Path(args[0]).name.lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if executable.endswith(suffix):
            executable = executable[: -len(suffix)]
            break

    if executable in BLOCKED_COMMANDS:
        raise CommandExecutionError(f"Destructive command '{executable}' is blocked.")

    if executable not in ALLOWED_COMMANDS and not approved:
        raise CommandExecutionError(
            f"Command '{executable}' is not in the allowlist and requires explicit approval."
        )

    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
    }

    proc = subprocess.run(
        args,
        cwd=str(validator.root),
        env=safe_env,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        shell=False,
    )
    return CommandResult(returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
