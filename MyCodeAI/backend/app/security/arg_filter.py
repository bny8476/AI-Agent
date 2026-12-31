"""Shared command-argument shell metacharacter filter."""

from __future__ import annotations

import sys
from typing import Iterable, Optional

_ALWAYS_DANGEROUS_TOKENS: tuple[str, ...] = (
    "&&",
    "||",
    ";",
    "|",
    ">",
    ">>",
    "<",
    "$(",
    "`",
    "\n",
    "\r",
)

_CMD_BATCH_DANGEROUS_TOKENS: tuple[str, ...] = ("&", "%", "^", "!")


def validate_command_args(
    args: Iterable[str],
    *,
    platform: Optional[str] = None,
    resolved_executable: Optional[str] = None,
) -> None:
    """Reject dangerous shell metacharacters in command arguments.

    `&`, `%`, `^`, and `!` are blocked only on Windows when the resolved
    executable ends in `.cmd` or `.bat`, so formatting flags like
    `git log --pretty=%h` remain allowed.
    """
    arg_list = list(args)
    active_platform = sys.platform if platform is None else platform
    is_win_batch = active_platform == "win32" and (
        resolved_executable is None
        or resolved_executable.lower().endswith((".cmd", ".bat"))
    )

    for arg in arg_list:
        for tok in _ALWAYS_DANGEROUS_TOKENS:
            if tok in arg:
                raise ValueError(f"Disallowed shell operator {tok!r} in command argument.")
        if is_win_batch:
            for tok in _CMD_BATCH_DANGEROUS_TOKENS:
                if tok in arg:
                    raise ValueError(f"Disallowed shell operator {tok!r} in Windows batch argument.")
