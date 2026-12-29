"""Isolated Windows integration tests for scripts/service_lifecycle.py using disposable child processes."""

from __future__ import annotations

import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts.service_lifecycle import ManagedService, graceful_stop_service, verify_process_identity

_CHILD_GRACEFUL = """
import signal, sys, time
running = True
def _handler(signum, frame):
    global running
    running = False
signal.signal(signal.SIGBREAK, _handler)
print("READY", flush=True)
while running:
    time.sleep(0.05)
sys.exit(0)
"""

_CHILD_IGNORE_BREAK = """
import signal, time
signal.signal(signal.SIGBREAK, signal.SIG_IGN)
print("READY", flush=True)
while True:
    time.sleep(0.1)
"""


def _spawn_disposable(script_path: Path, code: str, creationflags: int) -> subprocess.Popen[str]:
    script_path.write_text(code, encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(script_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=creationflags,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    assert line == "READY", f"Child did not become ready: {line!r}"
    return proc


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only CTRL_BREAK_EVENT test")
def test_windows_real_graceful_shutdown_ctrl_break(tmp_path: Path) -> None:
    proc = _spawn_disposable(
        tmp_path / "graceful.py",
        _CHILD_GRACEFUL,
        subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        svc = ManagedService(
            name="disposable_graceful",
            host="127.0.0.1",
            port=0,
            start_cmd=[sys.executable],
            process=proc,
            expected_pid=proc.pid,
        )
        graceful_stop_service(svc, timeout=5.0)
        assert proc.poll() == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only CTRL_BREAK_EVENT timeout test")
def test_windows_graceful_shutdown_timeout_leaves_child_alive_until_harness_cleanup(tmp_path: Path) -> None:
    proc = _spawn_disposable(
        tmp_path / "ignore_break.py",
        _CHILD_IGNORE_BREAK,
        subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        svc = ManagedService(
            name="disposable_ignore",
            host="127.0.0.1",
            port=0,
            start_cmd=[sys.executable],
            process=proc,
            expected_pid=proc.pid,
        )
        with pytest.raises(RuntimeError, match="graceful shutdown timed out"):
            graceful_stop_service(svc, timeout=0.5)
        # Verify graceful_stop_service did NOT kill the process
        assert proc.poll() is None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


def test_signal_delivery_failure_and_identity_validation(tmp_path: Path) -> None:
    # 1. Missing process handle
    svc_no_proc = ManagedService("missing", "127.0.0.1", 0, [sys.executable], process=None, expected_pid=123)
    with pytest.raises(RuntimeError, match="no managed process handle"):
        verify_process_identity(svc_no_proc)

    # 2. Mismatched expected PID
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        svc_wrong_pid = ManagedService(
            "wrong_pid",
            "127.0.0.1",
            0,
            [sys.executable],
            process=proc,
            expected_pid=proc.pid + 99999,
        )
        with pytest.raises(RuntimeError, match="identity mismatch"):
            graceful_stop_service(svc_wrong_pid, timeout=1.0)
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait(timeout=2.0)

    # 3. Already exited process returns cleanly
    exited_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    exited_proc.wait(timeout=5.0)
    svc_exited = ManagedService(
        "already_exited",
        "127.0.0.1",
        0,
        [sys.executable],
        process=exited_proc,
        expected_pid=exited_proc.pid,
    )
    graceful_stop_service(svc_exited, timeout=1.0)
