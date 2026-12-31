"""OS-level process containment using Windows Job Objects (Phase P.25)."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from backend.app.terminal.appcontainer_acl import (
    WorkspaceACLError,
    WorkspaceACLGrant,
    generate_session_profile_name,
    validate_workspace_contents,
)

logger = logging.getLogger(__name__)

# Windows Job Object constants
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

CREATE_SUSPENDED = 0x00000004
TH32CS_SNAPTHREAD = 0x00000004
THREAD_SUSPEND_RESUME = 0x0002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class SandboxError(RuntimeError):
    """Raised when OS-level process containment cannot be established."""


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", ctypes.c_long),
        ("tpDeltaPri", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
    ]


def _get_kernel32():
    """Return a typed kernel32 WinDLL instance with explicit 64-bit-safe signatures."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_THREADENTRY32)]
    k32.Thread32First.restype = wintypes.BOOL
    k32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_THREADENTRY32)]
    k32.Thread32Next.restype = wintypes.BOOL
    k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenThread.restype = wintypes.HANDLE
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


@dataclass
class SandboxedProcess:
    """Handle bundle for a process contained by an OS sandbox."""

    proc: subprocess.Popen[str]
    job_handle: Optional[int] = None
    contained: bool = False
    cleanup_callback: Optional[Callable[[], None]] = None

    def cleanup(self) -> None:
        """Close the owned Job Object handle first, then run sandbox cleanup."""
        handle = self.job_handle
        self.job_handle = None
        if handle and os.name == "nt":
            try:
                _get_kernel32().CloseHandle(wintypes.HANDLE(handle))
            except Exception:
                logger.warning("Failed to close Windows Job Object handle cleanly.")
        cb = self.cleanup_callback
        self.cleanup_callback = None
        if cb is not None:
            cb()


class SandboxRunner(Protocol):
    """Abstraction for OS-level process containment."""

    def spawn(self, args: list[str], popen_kwargs: dict[str, Any]) -> SandboxedProcess:
        """Spawn a process inside OS-level containment or raise SandboxError."""
        ...


class WindowsJobObjectSandboxRunner:
    """Windows Job Object process containment (no filesystem or network isolation)."""

    def __init__(
        self,
        *,
        active_process_limit: int = 8,
        job_memory_limit_bytes: int = 512 * 1024 * 1024,
    ) -> None:
        self._active_process_limit = active_process_limit
        self._job_memory_limit_bytes = job_memory_limit_bytes

    def _resume_process_threads(self, pid: int) -> None:
        k32 = _get_kernel32()
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
        if snap == INVALID_HANDLE_VALUE or not snap:
            err = ctypes.get_last_error()
            raise SandboxError(f"Failed to snapshot threads for process resume (winerr={err}).")
        try:
            entry = _THREADENTRY32()
            entry.dwSize = ctypes.sizeof(_THREADENTRY32)
            resumed = False
            if k32.Thread32First(snap, ctypes.byref(entry)):
                while True:
                    if entry.th32OwnerProcessID == pid:
                        th = k32.OpenThread(THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                        if th:
                            try:
                                if k32.ResumeThread(th) != 0xFFFFFFFF:
                                    resumed = True
                            finally:
                                k32.CloseHandle(th)
                    if not k32.Thread32Next(snap, ctypes.byref(entry)):
                        break
            if not resumed:
                raise SandboxError("Failed to resume suspended child process.")
        finally:
            k32.CloseHandle(snap)

    def spawn(self, args: list[str], popen_kwargs: dict[str, Any]) -> SandboxedProcess:
        if os.name != "nt":
            raise SandboxError("OS-level Job Object sandbox is only supported on Windows.")

        k32 = _get_kernel32()
        job_handle = k32.CreateJobObjectW(None, None)
        if not job_handle:
            err = ctypes.get_last_error()
            raise SandboxError(f"Failed to create Windows Job Object (winerr={err}).")

        proc: Optional[subprocess.Popen[str]] = None
        try:
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                | JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            info.BasicLimitInformation.ActiveProcessLimit = self._active_process_limit
            info.JobMemoryLimit = self._job_memory_limit_bytes

            ok = k32.SetInformationJobObject(
                job_handle,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                raise SandboxError("Failed to configure Windows Job Object limits.")

            launch_kwargs = dict(popen_kwargs)
            flags = int(launch_kwargs.get("creationflags", 0))
            launch_kwargs["creationflags"] = flags | CREATE_SUSPENDED

            proc = subprocess.Popen(args, **launch_kwargs)
            proc_handle = int(proc._handle)  # type: ignore[attr-defined]
            if not k32.AssignProcessToJobObject(job_handle, wintypes.HANDLE(proc_handle)):
                raise SandboxError("Failed to assign child process to Windows Job Object.")

            self._resume_process_threads(proc.pid)
            return SandboxedProcess(proc=proc, job_handle=int(job_handle), contained=True)
        except SandboxError:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                k32.CloseHandle(job_handle)
            except Exception:
                pass
            raise
        except Exception as exc:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                k32.CloseHandle(job_handle)
            except Exception:
                pass
            raise SandboxError("Failed to launch process inside Windows Job Object.") from exc


PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
ERROR_ALREADY_EXISTS_HRESULT = 0x800700B7
APPCONTAINER_PROFILE_NAME = "MyCodeAI.Terminal.Sandbox"


class _SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", wintypes.LPVOID),
        ("Capabilities", wintypes.LPVOID),
        ("CapabilityCount", wintypes.DWORD),
        ("Reserved", wintypes.DWORD),
    ]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", _STARTUPINFOW),
        ("lpAttributeList", wintypes.LPVOID),
    ]


def _get_userenv():
    ue = ctypes.WinDLL("userenv", use_last_error=True)
    ue.CreateAppContainerProfile.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
    ]
    ue.CreateAppContainerProfile.restype = ctypes.c_long
    ue.DeriveAppContainerSidFromAppContainerName.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.LPVOID),
    ]
    ue.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
    ue.DeleteAppContainerProfile.argtypes = [wintypes.LPCWSTR]
    ue.DeleteAppContainerProfile.restype = ctypes.c_long
    return ue


def _get_advapi32():
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.FreeSid.argtypes = [wintypes.LPVOID]
    adv.FreeSid.restype = wintypes.LPVOID
    return adv


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class _WinProcessWrapper:
    """Minimal Popen-compatible wrapper around a CreateProcessW handle."""

    def __init__(self, h_process: int, pid: int, stdout, stderr) -> None:
        self._h_process = h_process
        self.pid = pid
        self.stdout = stdout
        self.stderr = stderr
        self.returncode: Optional[int] = None

    def poll(self) -> Optional[int]:
        if self.returncode is not None:
            return self.returncode
        k32 = _get_procthread_kernel32()
        code = wintypes.DWORD(0)
        if k32.GetExitCodeProcess(wintypes.HANDLE(self._h_process), ctypes.byref(code)):
            if code.value != 259:  # STILL_ACTIVE
                self.returncode = int(code.value)
        return self.returncode

    def wait(self, timeout: Optional[float] = None) -> int:
        k32 = _get_procthread_kernel32()
        ms = 0xFFFFFFFF if timeout is None else max(0, int(timeout * 1000))
        res = k32.WaitForSingleObject(wintypes.HANDLE(self._h_process), ms)
        if res == 0x00000102:  # WAIT_TIMEOUT
            raise subprocess.TimeoutExpired(cmd="appcontainer", timeout=timeout or 0)
        self.poll()
        return self.returncode if self.returncode is not None else 0

    def communicate(self, timeout: Optional[float] = None) -> tuple[str, str]:
        self.wait(timeout=timeout)
        out = self.stdout.read() if self.stdout is not None else ""
        err = self.stderr.read() if self.stderr is not None else ""
        if self.stdout is not None:
            self.stdout.close()
        if self.stderr is not None:
            self.stderr.close()
        return out, err

    def kill(self) -> None:
        k32 = _get_procthread_kernel32()
        k32.TerminateProcess(wintypes.HANDLE(self._h_process), 1)


def _get_procthread_kernel32():
    k32 = _get_kernel32()
    k32.InitializeProcThreadAttributeList.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    k32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    k32.UpdateProcThreadAttribute.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.c_size_t,
        wintypes.LPVOID,
        ctypes.c_size_t,
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]
    k32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    k32.DeleteProcThreadAttributeList.argtypes = [wintypes.LPVOID]
    k32.DeleteProcThreadAttributeList.restype = None
    k32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOEXW),
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    k32.CreateProcessW.restype = wintypes.BOOL
    k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    k32.SetHandleInformation.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    return k32


class WindowsAppContainerSandboxRunner(WindowsJobObjectSandboxRunner):
    """Windows AppContainer + Job Object process containment (empty capability list)."""

    def __init__(
        self,
        *,
        profile_name: str = APPCONTAINER_PROFILE_NAME,
        active_process_limit: int = 8,
        job_memory_limit_bytes: int = 512 * 1024 * 1024,
    ) -> None:
        super().__init__(
            active_process_limit=active_process_limit,
            job_memory_limit_bytes=job_memory_limit_bytes,
        )
        self._profile_name = profile_name

    def _get_or_create_appcontainer_sid(self) -> tuple[wintypes.LPVOID, bool]:
        ue = _get_userenv()
        sid = wintypes.LPVOID()
        hr = ue.CreateAppContainerProfile(
            self._profile_name,
            self._profile_name,
            "MyCodeAI Terminal Sandbox",
            None,
            0,
            ctypes.byref(sid),
        )
        created_by_session = False
        if (hr & 0xFFFFFFFF) == ERROR_ALREADY_EXISTS_HRESULT:
            hr2 = ue.DeriveAppContainerSidFromAppContainerName(self._profile_name, ctypes.byref(sid))
            if hr2 != 0:
                raise SandboxError("Failed to derive existing AppContainer SID.")
        elif hr != 0:
            raise SandboxError("Failed to create AppContainer profile.")
        else:
            created_by_session = True
        if not sid.value:
            raise SandboxError("AppContainer SID pointer is null.")
        return sid, created_by_session

    def spawn(self, args: list[str], popen_kwargs: dict[str, Any]) -> SandboxedProcess:
        if os.name != "nt":
            raise SandboxError("OS-level AppContainer sandbox is only supported on Windows.")

        k32 = _get_procthread_kernel32()
        adv = _get_advapi32()
        if self._profile_name == APPCONTAINER_PROFILE_NAME:
            self._profile_name = generate_session_profile_name()
        profile_name = self._profile_name
        sid, created_by_session = self._get_or_create_appcontainer_sid()
        grant: Optional[WorkspaceACLGrant] = None
        attr_buf = None
        attr_initialized = False
        handed_off = False
        try:
            workspace_path = popen_kwargs.get("cwd")
            if isinstance(workspace_path, str) and workspace_path:
                validate_workspace_contents(Path(workspace_path))
                grant = WorkspaceACLGrant(workspace_path=workspace_path, sid_ptr=int(sid.value))
                grant.apply()

            import msvcrt

            out_r, out_w = os.pipe()
            err_r, err_w = os.pipe()
            out_w_h = msvcrt.get_osfhandle(out_w)
            err_w_h = msvcrt.get_osfhandle(err_w)
            k32.SetHandleInformation(wintypes.HANDLE(out_w_h), 1, 1)
            k32.SetHandleInformation(wintypes.HANDLE(err_w_h), 1, 1)

            sec_caps = _SECURITY_CAPABILITIES()
            sec_caps.AppContainerSid = sid
            sec_caps.Capabilities = None
            sec_caps.CapabilityCount = 0
            sec_caps.Reserved = 0

            handle_list = (wintypes.HANDLE * 2)(
                wintypes.HANDLE(out_w_h),
                wintypes.HANDLE(err_w_h),
            )

            size = ctypes.c_size_t(0)
            k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            if size.value == 0:
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to query ProcThreadAttributeList size.")
            attr_buf = ctypes.create_string_buffer(size.value)
            if not k32.InitializeProcThreadAttributeList(attr_buf, 2, 0, ctypes.byref(size)):
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to initialize ProcThreadAttributeList.")
            attr_initialized = True

            if not k32.UpdateProcThreadAttribute(
                attr_buf,
                0,
                PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                ctypes.byref(sec_caps),
                ctypes.sizeof(sec_caps),
                None,
                None,
            ):
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to set AppContainer security capabilities attribute.")

            if not k32.UpdateProcThreadAttribute(
                attr_buf,
                0,
                PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                ctypes.byref(handle_list),
                ctypes.sizeof(handle_list),
                None,
                None,
            ):
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to set AppContainer handle-list attribute.")

            launch_kwargs = dict(popen_kwargs)
            flags = int(launch_kwargs.get("creationflags", 0))
            cmdline = subprocess.list2cmdline(args)
            cmdline_buf = ctypes.create_unicode_buffer(cmdline)

            job_handle = k32.CreateJobObjectW(None, None)
            if not job_handle:
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to create Windows Job Object for AppContainer.")

            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                | JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            info.BasicLimitInformation.ActiveProcessLimit = self._active_process_limit
            info.JobMemoryLimit = self._job_memory_limit_bytes
            if not k32.SetInformationJobObject(
                job_handle,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                k32.CloseHandle(job_handle)
                os.close(out_r)
                os.close(out_w)
                os.close(err_r)
                os.close(err_w)
                raise SandboxError("Failed to configure Windows Job Object for AppContainer.")

            si = _STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
            si.StartupInfo.dwFlags = 0x00000100  # STARTF_USESTDHANDLES
            si.StartupInfo.hStdOutput = wintypes.HANDLE(out_w_h)
            si.StartupInfo.hStdError = wintypes.HANDLE(err_w_h)
            si.lpAttributeList = ctypes.cast(attr_buf, wintypes.LPVOID)

            pi = _PROCESS_INFORMATION()
            ok = k32.CreateProcessW(
                None,
                cmdline_buf,
                None,
                None,
                True,
                flags | EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED,
                None,
                workspace_path if isinstance(workspace_path, str) else None,
                ctypes.byref(si),
                ctypes.byref(pi),
            )
            os.close(out_w)
            os.close(err_w)
            if not ok:
                err_code = ctypes.get_last_error()
                k32.CloseHandle(job_handle)
                os.close(out_r)
                os.close(err_r)
                raise SandboxError(f"CreateProcessW failed for AppContainer (winerr={err_code}).")

            if not k32.AssignProcessToJobObject(job_handle, pi.hProcess):
                k32.TerminateProcess(pi.hProcess, 1)
                k32.CloseHandle(pi.hThread)
                k32.CloseHandle(pi.hProcess)
                k32.CloseHandle(job_handle)
                os.close(out_r)
                os.close(err_r)
                raise SandboxError("Failed to assign AppContainer process to Job Object.")

            if k32.ResumeThread(pi.hThread) == 0xFFFFFFFF:
                k32.TerminateProcess(pi.hProcess, 1)
                k32.CloseHandle(pi.hThread)
                k32.CloseHandle(pi.hProcess)
                k32.CloseHandle(job_handle)
                os.close(out_r)
                os.close(err_r)
                raise SandboxError("Failed to resume AppContainer primary thread.")

            k32.CloseHandle(pi.hThread)
            stdout_f = os.fdopen(out_r, "r", encoding="utf-8", errors="replace")
            stderr_f = os.fdopen(err_r, "r", encoding="utf-8", errors="replace")
            proc_wrap = _WinProcessWrapper(int(pi.hProcess), int(pi.dwProcessId), stdout_f, stderr_f)
            sandboxed = SandboxedProcess(proc=proc_wrap, job_handle=int(job_handle), contained=True)  # type: ignore[arg-type]

            def _cleanup_acl_and_sid() -> None:
                if grant is not None:
                    try:
                        grant.revoke()
                    except Exception:
                        logger.warning("Failed to revoke AppContainer workspace ACL cleanly.")
                try:
                    adv.FreeSid(sid)
                except Exception:
                    pass
                if created_by_session:
                    try:
                        hr_del = _get_userenv().DeleteAppContainerProfile(profile_name)
                        if hr_del != 0:
                            logger.warning("DeleteAppContainerProfile returned non-zero HRESULT.")
                    except Exception:
                        logger.warning("Failed to delete owned AppContainer profile.")

            sandboxed.cleanup_callback = _cleanup_acl_and_sid
            handed_off = True
            return sandboxed
        except WorkspaceACLError as exc:
            raise SandboxError(str(exc)) from exc
        finally:
            if attr_initialized and attr_buf is not None:
                try:
                    k32.DeleteProcThreadAttributeList(attr_buf)
                except Exception:
                    pass
            if not handed_off:
                if grant is not None:
                    try:
                        grant.revoke()
                    except Exception:
                        logger.warning("Failed to revoke AppContainer workspace ACL on startup failure.")
                try:
                    adv.FreeSid(sid)
                except Exception:
                    pass
                if created_by_session:
                    try:
                        _get_userenv().DeleteAppContainerProfile(profile_name)
                    except Exception:
                        logger.warning("Failed to delete owned AppContainer profile on startup failure.")
