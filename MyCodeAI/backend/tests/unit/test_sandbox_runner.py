"""Unit and Windows integration tests for WindowsJobObjectSandboxRunner (Phase P.25)."""

from __future__ import annotations

import os
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

from backend.app.terminal.sandbox import (
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS,
    JOB_OBJECT_LIMIT_JOB_MEMORY,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    SandboxedProcess,
    SandboxError,
    WindowsJobObjectSandboxRunner,
)


def _fake_kernel32(**overrides):
    k32 = MagicMock()
    k32.CreateJobObjectW.return_value = 1001
    k32.SetInformationJobObject.return_value = 1
    k32.AssignProcessToJobObject.return_value = 1
    k32.CreateToolhelp32Snapshot.return_value = 2002
    k32.Thread32First.return_value = 1
    k32.Thread32Next.return_value = 0
    k32.OpenThread.return_value = 3003
    k32.ResumeThread.return_value = 1
    k32.CloseHandle.return_value = 1
    for k, v in overrides.items():
        setattr(k32, k, v)
    return k32


def test_non_windows_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "posix")
    runner = WindowsJobObjectSandboxRunner()
    with pytest.raises(SandboxError, match="only supported on Windows"):
        runner.spawn(["python", "--version"], {})


@pytest.mark.skipif(os.name != "nt", reason="Windows-only Job Object test")
def test_job_creation_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "nt")
    k32 = _fake_kernel32()
    k32.CreateJobObjectW.return_value = 0
    monkeypatch.setattr("backend.app.terminal.sandbox._get_kernel32", lambda: k32)
    popen_mock = MagicMock()
    monkeypatch.setattr("backend.app.terminal.sandbox.subprocess.Popen", popen_mock)

    with pytest.raises(SandboxError, match="create Windows Job Object"):
        WindowsJobObjectSandboxRunner().spawn(["python"], {})
    popen_mock.assert_not_called()


def test_job_configuration_failure_closes_handle_and_skips_popen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "nt")
    k32 = _fake_kernel32()
    k32.SetInformationJobObject.return_value = 0
    monkeypatch.setattr("backend.app.terminal.sandbox._get_kernel32", lambda: k32)
    popen_mock = MagicMock()
    monkeypatch.setattr("backend.app.terminal.sandbox.subprocess.Popen", popen_mock)

    with pytest.raises(SandboxError, match="configure Windows Job Object"):
        WindowsJobObjectSandboxRunner().spawn(["python"], {})
    popen_mock.assert_not_called()
    k32.CloseHandle.assert_called_once_with(1001)


def test_assignment_failure_kills_suspended_child_and_closes_job(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "nt")
    k32 = _fake_kernel32()
    k32.AssignProcessToJobObject.return_value = 0
    monkeypatch.setattr("backend.app.terminal.sandbox._get_kernel32", lambda: k32)

    fake_proc = MagicMock()
    fake_proc._handle = 999
    fake_proc.pid = 4242
    monkeypatch.setattr("backend.app.terminal.sandbox.subprocess.Popen", MagicMock(return_value=fake_proc))

    with pytest.raises(SandboxError, match="assign child process"):
        WindowsJobObjectSandboxRunner().spawn(["python"], {})
    fake_proc.kill.assert_called_once()
    k32.CloseHandle.assert_called_with(1001)


def test_resume_failure_kills_child_and_closes_job(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "nt")
    k32 = _fake_kernel32()
    k32.Thread32First.return_value = 0
    monkeypatch.setattr("backend.app.terminal.sandbox._get_kernel32", lambda: k32)

    fake_proc = MagicMock()
    fake_proc._handle = 999
    fake_proc.pid = 4242
    monkeypatch.setattr("backend.app.terminal.sandbox.subprocess.Popen", MagicMock(return_value=fake_proc))

    with pytest.raises(SandboxError, match="resume suspended child"):
        WindowsJobObjectSandboxRunner().spawn(["python"], {})
    fake_proc.kill.assert_called_once()
    assert k32.CloseHandle.call_count >= 2


def test_limit_flags_and_cleanup() -> None:
    assert JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE == 0x00002000
    assert JOB_OBJECT_LIMIT_ACTIVE_PROCESS == 0x00000008
    assert JOB_OBJECT_LIMIT_JOB_MEMORY == 0x00000200
    sp = SandboxedProcess(proc=MagicMock(), job_handle=None, contained=True)
    sp.cleanup()  # safe no-op when handle is None


@pytest.mark.skipif(os.name != "nt", reason="Windows kernel32 type-safety check")
def test_kernel32_api_declarations_use_pointer_sized_handles() -> None:
    import ctypes
    from ctypes import wintypes

    from backend.app.terminal.sandbox import _get_kernel32

    k32 = _get_kernel32()
    assert k32.CreateJobObjectW.restype is wintypes.HANDLE
    assert k32.CreateToolhelp32Snapshot.restype is wintypes.HANDLE
    assert k32.OpenThread.restype is wintypes.HANDLE
    assert ctypes.sizeof(wintypes.HANDLE) == ctypes.sizeof(ctypes.c_void_p)
    assert k32.CloseHandle.argtypes == [wintypes.HANDLE]


@pytest.mark.skipif(os.name != "nt", reason="Real Windows Job Object integration test")
def test_real_windows_job_object_spawn_and_stdout_capture() -> None:
    runner = WindowsJobObjectSandboxRunner(active_process_limit=4, job_memory_limit_bytes=256 * 1024 * 1024)
    sp = runner.spawn(
        [sys.executable, "-c", "print('hello-job-object')"],
        {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        },
    )
    try:
        assert sp.contained is True
        assert sp.job_handle is not None
        out, err = sp.proc.communicate(timeout=10)
        assert "hello-job-object" in out
        assert err == ""
        assert sp.proc.returncode == 0
    finally:
        sp.cleanup()
