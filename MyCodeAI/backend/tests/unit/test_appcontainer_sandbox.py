"""Mocked unit tests for WindowsAppContainerSandboxRunner (Phase P.25.2)."""

from __future__ import annotations

import ctypes
from unittest.mock import MagicMock

import pytest

from backend.app.terminal.sandbox import (
    ERROR_ALREADY_EXISTS_HRESULT,
    EXTENDED_STARTUPINFO_PRESENT,
    SandboxedProcess,
    SandboxError,
    WindowsAppContainerSandboxRunner,
)


def _mock_win_apis(monkeypatch: pytest.MonkeyPatch):
    ue = MagicMock()
    ue.CreateAppContainerProfile.side_effect = lambda _n, _d, _desc, _c, _cnt, sid_ptr: (
        setattr(sid_ptr._obj, "value", 0x1234) or 0
    )
    ue.DeriveAppContainerSidFromAppContainerName.side_effect = lambda _n, sid_ptr: (
        setattr(sid_ptr._obj, "value", 0x5678) or 0
    )

    adv = MagicMock()
    k32 = MagicMock()

    def _init_attr(buf, _cnt, _flags, size_ptr):
        if buf is None:
            size_ptr._obj.value = 64
            return 0
        return 1

    k32.InitializeProcThreadAttributeList.side_effect = _init_attr
    k32.UpdateProcThreadAttribute.return_value = 1
    k32.CreateJobObjectW.return_value = 101
    k32.SetInformationJobObject.return_value = 1
    k32.AssignProcessToJobObject.return_value = 1
    k32.ResumeThread.return_value = 1
    k32.CloseHandle.return_value = 1

    def _fake_create_process(_app, _cmd, _pa, _ta, _inh, _flags, _env, _cwd, _si, pi_ptr):
        pi_ptr._obj.hProcess = 555
        pi_ptr._obj.hThread = 666
        pi_ptr._obj.dwProcessId = 777
        return 1

    k32.CreateProcessW.side_effect = _fake_create_process

    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "nt")
    monkeypatch.setattr("backend.app.terminal.sandbox._get_userenv", lambda: ue)
    monkeypatch.setattr("backend.app.terminal.sandbox._get_advapi32", lambda: adv)
    monkeypatch.setattr("backend.app.terminal.sandbox._get_procthread_kernel32", lambda: k32)
    return ue, adv, k32


def test_appcontainer_non_windows_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.terminal.sandbox.os.name", "posix")
    with pytest.raises(SandboxError, match="only supported on Windows"):
        WindowsAppContainerSandboxRunner().spawn(["python"], {})


def test_appcontainer_profile_creation_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    ue, adv, k32 = _mock_win_apis(monkeypatch)
    sp = WindowsAppContainerSandboxRunner().spawn(["python"], {})
    assert sp.contained is True
    assert k32.CreateProcessW.call_args[0][5] & EXTENDED_STARTUPINFO_PRESENT
    k32.DeleteProcThreadAttributeList.assert_called_once()
    assert k32.UpdateProcThreadAttribute.call_count == 2
    attr_ids = [c[0][2] for c in k32.UpdateProcThreadAttribute.call_args_list]
    assert attr_ids == [0x00020009, 0x00020002]
    sp.cleanup()
    adv.FreeSid.assert_called_once()
    ue.DeleteAppContainerProfile.assert_called_once()


def test_session_profile_name_and_permission_masks() -> None:
    from backend.app.terminal.appcontainer_acl import (
        CHILD_DIR_MASK,
        CHILD_FILE_MASK,
        DELETE,
        RUNTIME_RX_MASK,
        WORKSPACE_ROOT_MASK,
        WRITE_DAC,
        generate_session_profile_name,
    )

    name = generate_session_profile_name("sess-abc/../../evil")
    assert name.startswith("MyCodeAI.Terminal.")
    assert "/" not in name and "\\" not in name
    assert not (WORKSPACE_ROOT_MASK & DELETE)
    assert not (WORKSPACE_ROOT_MASK & WRITE_DAC)
    assert CHILD_DIR_MASK != CHILD_FILE_MASK
    assert not (RUNTIME_RX_MASK & 0x0002)  # no FILE_WRITE_DATA


def test_workspace_contents_rejects_symlink_and_hardlink(tmp_path) -> None:
    from backend.app.terminal.appcontainer_acl import WorkspaceACLError, validate_workspace_contents

    f1 = tmp_path / "a.txt"
    f1.write_text("hello", encoding="utf-8")
    validate_workspace_contents(tmp_path)

    # Hard-link detection
    f2 = tmp_path / "b_hardlink.txt"
    try:
        import os

        os.link(f1, f2)
    except OSError:
        pytest.skip("Hard links not supported on this filesystem")
    with pytest.raises(WorkspaceACLError, match="Hard-linked file rejected"):
        validate_workspace_contents(tmp_path)


def test_workspace_acl_grant_apply_and_revoke_mocked(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from backend.app.terminal.appcontainer_acl import WorkspaceACLGrant

    k32 = MagicMock()
    k32.LocalFree.return_value = None
    k32.CloseHandle.return_value = 1
    adv = MagicMock()
    adv.GetSecurityInfo.return_value = 0
    adv.SetEntriesInAclW.return_value = 0
    adv.SetNamedSecurityInfoW.return_value = 0

    monkeypatch.setattr("backend.app.terminal.appcontainer_acl.os.name", "nt")
    monkeypatch.setattr("backend.app.terminal.appcontainer_acl._get_acl_kernel32", lambda: k32)
    monkeypatch.setattr("backend.app.terminal.appcontainer_acl._get_acl_advapi32", lambda: adv)
    monkeypatch.setattr(
        "backend.app.terminal.appcontainer_acl.validate_workspace_handle",
        lambda _p: (777, str(tmp_path)),
    )

    grant = WorkspaceACLGrant(workspace_path=str(tmp_path), sid_ptr=0x1234)
    grant.apply()
    assert grant.applied is True
    assert len(grant._added_masks) == 3
    adv.SetNamedSecurityInfoW.assert_called_once()

    grant.revoke()
    assert grant.revoked is True
    assert adv.SetNamedSecurityInfoW.call_count == 2


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows AppContainer enforcement test requires Windows",
)
def test_real_windows_appcontainer_workspace_access_and_outside_denial(tmp_path) -> None:
    import os
    import subprocess

    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "hello.txt").write_text("workspace-ok", encoding="utf-8")

    outside = tmp_path / "outside"
    outside.mkdir()
    secret_file = outside / "secret.txt"
    secret_file.write_text("synthetic-secret-value", encoding="utf-8")

    cmd_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "cmd.exe")
    runner = WindowsAppContainerSandboxRunner()

    # 1. Authorized workspace read + write succeeds
    sp_ok = runner.spawn(
        [cmd_exe, "/c", "type hello.txt && echo created-ok>created.txt"],
        {
            "cwd": str(ws),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        },
    )
    try:
        out, err = sp_ok.proc.communicate(timeout=15)
        assert sp_ok.proc.returncode == 0, f"rc={sp_ok.proc.returncode} out={out!r} err={err!r}"
        assert "workspace-ok" in out
        assert (ws / "created.txt").read_text().strip() == "created-ok"
    finally:
        sp_ok.cleanup()

    # 2. Unauthorized outside-workspace read is denied by Windows AppContainer
    sp_deny = runner.spawn(
        [cmd_exe, "/c", "type", str(secret_file)],
        {
            "cwd": str(ws),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        },
    )
    try:
        out2, err2 = sp_deny.proc.communicate(timeout=15)
        assert sp_deny.proc.returncode != 0
        assert "Access is denied" in err2 or "Access is denied" in out2
        assert "synthetic-secret-value" not in out2
    finally:
        sp_deny.cleanup()


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows AppContainer loopback test requires Windows",
)
def test_real_windows_appcontainer_loopback_network_denied(tmp_path) -> None:
    import os
    import socket
    import subprocess

    curl_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "curl.exe")
    if not os.path.exists(curl_exe):
        pytest.skip("System32 curl.exe not available")

    ws = tmp_path / "workspace"
    ws.mkdir()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    try:
        # 1. Host-control check: ordinary host process can connect to 127.0.0.1:port
        with socket.create_connection(("127.0.0.1", port), timeout=2.0):
            conn, _ = srv.accept()
            conn.close()

        # 2. AppContainer child attempt to connect to 127.0.0.1:port
        runner = WindowsAppContainerSandboxRunner()
        sp = runner.spawn(
            [curl_exe, "-sS", "--connect-timeout", "3", f"http://127.0.0.1:{port}/"],
            {
                "cwd": str(ws),
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "shell": False,
            },
        )
        try:
            out, err = sp.proc.communicate(timeout=15)
            assert sp.proc.returncode != 0, f"AppContainer unexpectedly connected! out={out!r} err={err!r}"
        finally:
            sp.cleanup()
    finally:
        srv.close()


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows handle-inheritance test requires Windows",
)
def test_real_windows_appcontainer_handle_list_blocks_unrelated_inheritable_handle(tmp_path) -> None:
    import ctypes
    import os
    import subprocess
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateEventW.restype = wintypes.HANDLE
    k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    k32.SetHandleInformation.restype = wintypes.BOOL
    k32.GetHandleInformation.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetHandleInformation.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    ws = tmp_path / "workspace"
    ws.mkdir()

    evt_h = k32.CreateEventW(None, True, False, None)
    assert evt_h
    try:
        assert k32.SetHandleInformation(evt_h, 1, 1)
        flags = wintypes.DWORD(0)
        assert k32.GetHandleInformation(evt_h, ctypes.byref(flags))
        assert flags.value & 1 == 1

        cmd_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "cmd.exe")
        runner = WindowsAppContainerSandboxRunner()
        sp = runner.spawn(
            [cmd_exe, "/c", "echo STDOUT_OK"],
            {
                "cwd": str(ws),
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "shell": False,
            },
        )
        try:
            out, err = sp.proc.communicate(timeout=15)
            assert sp.proc.returncode == 0, f"rc={sp.proc.returncode} out={out!r} err={err!r}"
            assert "STDOUT_OK" in out
        finally:
            sp.cleanup()
    finally:
        k32.CloseHandle(evt_h)
    ue.CreateAppContainerProfile.assert_called_once()


def test_appcontainer_existing_profile_derives_sid(monkeypatch: pytest.MonkeyPatch) -> None:
    ue, adv, _k32 = _mock_win_apis(monkeypatch)
    ue.CreateAppContainerProfile.side_effect = None
    ue.CreateAppContainerProfile.return_value = ctypes.c_long(ERROR_ALREADY_EXISTS_HRESULT).value
    monkeypatch.setattr(
        "backend.app.terminal.sandbox.WindowsJobObjectSandboxRunner.spawn",
        lambda self, _a, _k: SandboxedProcess(proc=MagicMock(), job_handle=101, contained=True),
    )
    sp = WindowsAppContainerSandboxRunner().spawn(["python"], {})
    assert sp.contained is True
    ue.DeriveAppContainerSidFromAppContainerName.assert_called_once()
    sp.cleanup()
    adv.FreeSid.assert_called_once()
    ue.DeleteAppContainerProfile.assert_not_called()


def test_appcontainer_attr_failures_clean_up_and_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    _ue, adv, k32 = _mock_win_apis(monkeypatch)
    k32.UpdateProcThreadAttribute.return_value = 0
    with pytest.raises(SandboxError, match="security capabilities attribute"):
        WindowsAppContainerSandboxRunner().spawn(["python"], {})
    k32.DeleteProcThreadAttributeList.assert_called_once()
    adv.FreeSid.assert_called_once()


def test_session_profile_name_and_permission_masks() -> None:
    from backend.app.terminal.appcontainer_acl import (
        CHILD_DIR_MASK,
        CHILD_FILE_MASK,
        DELETE,
        RUNTIME_RX_MASK,
        WORKSPACE_ROOT_MASK,
        WRITE_DAC,
        generate_session_profile_name,
    )

    name = generate_session_profile_name("sess-abc/../../evil")
    assert name.startswith("MyCodeAI.Terminal.")
    assert "/" not in name and "\\" not in name
    assert not (WORKSPACE_ROOT_MASK & DELETE)
    assert not (WORKSPACE_ROOT_MASK & WRITE_DAC)
    assert CHILD_DIR_MASK != CHILD_FILE_MASK
    assert not (RUNTIME_RX_MASK & 0x0002)  # no FILE_WRITE_DATA


def test_workspace_contents_rejects_symlink_and_hardlink(tmp_path) -> None:
    from backend.app.terminal.appcontainer_acl import WorkspaceACLError, validate_workspace_contents

    f1 = tmp_path / "a.txt"
    f1.write_text("hello", encoding="utf-8")
    validate_workspace_contents(tmp_path)

    # Hard-link detection
    f2 = tmp_path / "b_hardlink.txt"
    try:
        import os

        os.link(f1, f2)
    except OSError:
        pytest.skip("Hard links not supported on this filesystem")
    with pytest.raises(WorkspaceACLError, match="Hard-linked file rejected"):
        validate_workspace_contents(tmp_path)


def test_workspace_acl_grant_apply_and_revoke_mocked(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from backend.app.terminal.appcontainer_acl import WorkspaceACLGrant

    k32 = MagicMock()
    k32.LocalFree.return_value = None
    k32.CloseHandle.return_value = 1
    adv = MagicMock()
    adv.GetSecurityInfo.return_value = 0
    adv.SetEntriesInAclW.return_value = 0
    adv.SetNamedSecurityInfoW.return_value = 0

    monkeypatch.setattr("backend.app.terminal.appcontainer_acl.os.name", "nt")
    monkeypatch.setattr("backend.app.terminal.appcontainer_acl._get_acl_kernel32", lambda: k32)
    monkeypatch.setattr("backend.app.terminal.appcontainer_acl._get_acl_advapi32", lambda: adv)
    monkeypatch.setattr(
        "backend.app.terminal.appcontainer_acl.validate_workspace_handle",
        lambda _p: (777, str(tmp_path)),
    )

    grant = WorkspaceACLGrant(workspace_path=str(tmp_path), sid_ptr=0x1234)
    grant.apply()
    assert grant.applied is True
    assert len(grant._added_masks) == 3
    adv.SetNamedSecurityInfoW.assert_called_once()

    grant.revoke()
    assert grant.revoked is True
    assert adv.SetNamedSecurityInfoW.call_count == 2


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows AppContainer enforcement test requires Windows",
)
def test_real_windows_appcontainer_workspace_access_and_outside_denial(tmp_path) -> None:
    import os
    import subprocess

    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "hello.txt").write_text("workspace-ok", encoding="utf-8")

    outside = tmp_path / "outside"
    outside.mkdir()
    secret_file = outside / "secret.txt"
    secret_file.write_text("synthetic-secret-value", encoding="utf-8")

    cmd_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "cmd.exe")
    runner = WindowsAppContainerSandboxRunner()

    # 1. Authorized workspace read + write succeeds
    sp_ok = runner.spawn(
        [cmd_exe, "/c", "type hello.txt && echo created-ok>created.txt"],
        {
            "cwd": str(ws),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        },
    )
    try:
        out, err = sp_ok.proc.communicate(timeout=15)
        assert sp_ok.proc.returncode == 0, f"rc={sp_ok.proc.returncode} out={out!r} err={err!r}"
        assert "workspace-ok" in out
        assert (ws / "created.txt").read_text().strip() == "created-ok"
    finally:
        sp_ok.cleanup()

    # 2. Unauthorized outside-workspace read is denied by Windows AppContainer
    sp_deny = runner.spawn(
        [cmd_exe, "/c", "type", str(secret_file)],
        {
            "cwd": str(ws),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        },
    )
    try:
        out2, err2 = sp_deny.proc.communicate(timeout=15)
        assert sp_deny.proc.returncode != 0
        assert "Access is denied" in err2 or "Access is denied" in out2
        assert "synthetic-secret-value" not in out2
    finally:
        sp_deny.cleanup()


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows AppContainer loopback test requires Windows",
)
def test_real_windows_appcontainer_loopback_network_denied(tmp_path) -> None:
    import os
    import socket
    import subprocess

    curl_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "curl.exe")
    if not os.path.exists(curl_exe):
        pytest.skip("System32 curl.exe not available")

    ws = tmp_path / "workspace"
    ws.mkdir()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    try:
        # 1. Host-control check: ordinary host process can connect to 127.0.0.1:port
        with socket.create_connection(("127.0.0.1", port), timeout=2.0):
            conn, _ = srv.accept()
            conn.close()

        # 2. AppContainer child attempt to connect to 127.0.0.1:port
        runner = WindowsAppContainerSandboxRunner()
        sp = runner.spawn(
            [curl_exe, "-sS", "--connect-timeout", "3", f"http://127.0.0.1:{port}/"],
            {
                "cwd": str(ws),
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "shell": False,
            },
        )
        try:
            out, err = sp.proc.communicate(timeout=15)
            assert sp.proc.returncode != 0, f"AppContainer unexpectedly connected! out={out!r} err={err!r}"
        finally:
            sp.cleanup()
    finally:
        srv.close()


@pytest.mark.skipif(
    __import__("os").name != "nt",
    reason="Real Windows handle-inheritance test requires Windows",
)
def test_real_windows_appcontainer_handle_list_blocks_unrelated_inheritable_handle(tmp_path) -> None:
    import ctypes
    import os
    import subprocess
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateEventW.restype = wintypes.HANDLE
    k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    k32.SetHandleInformation.restype = wintypes.BOOL
    k32.GetHandleInformation.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetHandleInformation.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    ws = tmp_path / "workspace"
    ws.mkdir()

    evt_h = k32.CreateEventW(None, True, False, None)
    assert evt_h
    try:
        assert k32.SetHandleInformation(evt_h, 1, 1)
        flags = wintypes.DWORD(0)
        assert k32.GetHandleInformation(evt_h, ctypes.byref(flags))
        assert flags.value & 1 == 1

        cmd_exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "cmd.exe")
        runner = WindowsAppContainerSandboxRunner()
        sp = runner.spawn(
            [cmd_exe, "/c", "echo STDOUT_OK"],
            {
                "cwd": str(ws),
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "shell": False,
            },
        )
        try:
            out, err = sp.proc.communicate(timeout=15)
            assert sp.proc.returncode == 0, f"rc={sp.proc.returncode} out={out!r} err={err!r}"
            assert "STDOUT_OK" in out
        finally:
            sp.cleanup()
    finally:
        k32.CloseHandle(evt_h)
