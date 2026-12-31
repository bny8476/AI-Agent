"""Windows AppContainer workspace validation and least-privilege ACL lifecycle (Phase P.25.4)."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import uuid
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Windows File & Security Constants
SE_FILE_OBJECT = 1
DACL_SECURITY_INFORMATION = 0x00000004

READ_CONTROL = 0x00020000
WRITE_DAC = 0x00040000
SYNCHRONIZE = 0x00100000
DELETE = 0x00010000

FILE_LIST_DIRECTORY = 0x0001
FILE_READ_DATA = 0x0001
FILE_ADD_FILE = 0x0002
FILE_WRITE_DATA = 0x0002
FILE_ADD_SUBDIRECTORY = 0x0004
FILE_APPEND_DATA = 0x0004
FILE_READ_EA = 0x0008
FILE_WRITE_EA = 0x0010
FILE_TRAVERSE = 0x0020
FILE_EXECUTE = 0x0020
FILE_DELETE_CHILD = 0x0040
FILE_READ_ATTRIBUTES = 0x0080
FILE_WRITE_ATTRIBUTES = 0x0100

FILE_GENERIC_READ = READ_CONTROL | FILE_READ_DATA | FILE_READ_ATTRIBUTES | FILE_READ_EA | SYNCHRONIZE
FILE_GENERIC_EXECUTE = READ_CONTROL | FILE_READ_ATTRIBUTES | FILE_EXECUTE | SYNCHRONIZE

WORKSPACE_ROOT_MASK = (
    FILE_LIST_DIRECTORY
    | FILE_TRAVERSE
    | FILE_ADD_FILE
    | FILE_ADD_SUBDIRECTORY
    | FILE_READ_ATTRIBUTES
    | READ_CONTROL
    | SYNCHRONIZE
)

CHILD_DIR_MASK = (
    FILE_LIST_DIRECTORY
    | FILE_TRAVERSE
    | FILE_ADD_FILE
    | FILE_ADD_SUBDIRECTORY
    | FILE_DELETE_CHILD
    | FILE_READ_ATTRIBUTES
    | DELETE
    | READ_CONTROL
    | SYNCHRONIZE
)

CHILD_FILE_MASK = (
    FILE_READ_DATA
    | FILE_WRITE_DATA
    | FILE_APPEND_DATA
    | FILE_READ_EA
    | FILE_WRITE_EA
    | FILE_READ_ATTRIBUTES
    | FILE_WRITE_ATTRIBUTES
    | DELETE
    | READ_CONTROL
    | SYNCHRONIZE
)

RUNTIME_RX_MASK = FILE_GENERIC_READ | FILE_GENERIC_EXECUTE

OBJECT_INHERIT_ACE = 0x1
CONTAINER_INHERIT_ACE = 0x2
INHERIT_ONLY_ACE = 0x8

FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
GRANT_ACCESS = 1
REVOKE_ACCESS = 4
TRUSTEE_IS_SID = 0
TRUSTEE_IS_UNKNOWN = 0


class WorkspaceACLError(RuntimeError):
    """Raised when workspace validation or AppContainer ACL management fails."""


class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


class _TRUSTEE_W(ctypes.Structure):
    _fields_ = [
        ("pMultipleTrustee", wintypes.LPVOID),
        ("MultipleTrusteeOperation", ctypes.c_int),
        ("TrusteeForm", ctypes.c_int),
        ("TrusteeType", ctypes.c_int),
        ("ptstrName", wintypes.LPVOID),
    ]


class _EXPLICIT_ACCESS_W(ctypes.Structure):
    _fields_ = [
        ("grfAccessPermissions", wintypes.DWORD),
        ("grfAccessMode", ctypes.c_int),
        ("grfInheritance", wintypes.DWORD),
        ("Trustee", _TRUSTEE_W),
    ]


def generate_session_profile_name(session_id: Optional[str] = None) -> str:
    """Generate a validated, unique per-session AppContainer profile name."""
    raw = session_id or uuid.uuid4().hex[:16]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "", raw)[:32]
    if not cleaned:
        cleaned = uuid.uuid4().hex[:16]
    return f"MyCodeAI.Terminal.{cleaned}"


def _get_acl_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.GetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION),
    ]
    k32.GetFileInformationByHandle.restype = wintypes.BOOL
    k32.GetFinalPathNameByHandleW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [wintypes.HLOCAL]
    k32.LocalFree.restype = wintypes.HLOCAL
    return k32


def _get_acl_advapi32():
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.GetSecurityInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
    ]
    adv.GetSecurityInfo.restype = wintypes.DWORD
    adv.SetEntriesInAclW.argtypes = [
        wintypes.ULONG,
        ctypes.POINTER(_EXPLICIT_ACCESS_W),
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.LPVOID),
    ]
    adv.SetEntriesInAclW.restype = wintypes.DWORD
    adv.SetSecurityInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]
    adv.SetSecurityInfo.restype = wintypes.DWORD
    adv.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]
    adv.SetNamedSecurityInfoW.restype = wintypes.DWORD
    return adv


def validate_workspace_handle(workspace_path: str) -> tuple[int, str]:
    """Open and validate workspace root handle (no reparse points, must be directory)."""
    if os.name != "nt":
        raise WorkspaceACLError("Windows workspace handle validation requires Windows.")
    k32 = _get_acl_kernel32()
    handle = k32.CreateFileW(
        workspace_path,
        READ_CONTROL | WRITE_DAC | FILE_LIST_DIRECTORY,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or not handle:
        err = ctypes.get_last_error()
        raise WorkspaceACLError(f"Failed to open workspace root handle (winerr={err}).")

    try:
        info = _BY_HANDLE_FILE_INFORMATION()
        if not k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise WorkspaceACLError("Failed to inspect workspace root handle.")
        if info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
            raise WorkspaceACLError("Workspace root must not be a reparse point.")
        if not (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
            raise WorkspaceACLError("Workspace root must be a directory.")

        buf = ctypes.create_unicode_buffer(32768)
        n = k32.GetFinalPathNameByHandleW(handle, buf, 32768, 0)
        if n == 0 or n >= 32768:
            raise WorkspaceACLError("Failed to resolve final workspace path.")
        return int(handle), buf.value
    except Exception:
        k32.CloseHandle(handle)
        raise


def validate_workspace_contents(workspace_root: Path) -> None:
    """Inspect existing workspace contents for reparse points and hard links."""
    for root, dirs, files in os.walk(workspace_root, followlinks=False):
        root_path = Path(root)
        for name in dirs + files:
            p = root_path / name
            if p.is_symlink():
                raise WorkspaceACLError(f"Reparse point/symlink rejected in workspace: {p.name}")
            if os.name == "nt" and p.is_file():
                try:
                    st = os.lstat(p)
                    if st.st_nlink > 1:
                        raise WorkspaceACLError(f"Hard-linked file rejected in workspace: {p.name}")
                except OSError as exc:
                    raise WorkspaceACLError(f"Failed to inspect workspace file: {p.name}") from exc


@dataclass
class WorkspaceACLGrant:
    """Tracks session-scoped AppContainer ACEs for deterministic revocation."""

    workspace_path: str
    sid_ptr: int
    applied: bool = False
    revoked: bool = False
    _added_masks: list[tuple[int, int]] = field(default_factory=list)

    def apply(self) -> None:
        if os.name != "nt":
            raise WorkspaceACLError("Workspace ACLs require Windows.")
        k32 = _get_acl_kernel32()
        adv = _get_acl_advapi32()
        handle, _final_path = validate_workspace_handle(self.workspace_path)
        sd_ptr = wintypes.LPVOID()
        old_dacl = wintypes.LPVOID()
        new_dacl = wintypes.LPVOID()
        try:
            rc = adv.GetSecurityInfo(
                wintypes.HANDLE(handle),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                ctypes.byref(old_dacl),
                None,
                ctypes.byref(sd_ptr),
            )
            if rc != 0:
                raise WorkspaceACLError(f"GetSecurityInfo failed (winerr={rc}).")

            entries = (_EXPLICIT_ACCESS_W * 3)()
            specs = [
                (WORKSPACE_ROOT_MASK, 0),
                (CHILD_DIR_MASK, CONTAINER_INHERIT_ACE | INHERIT_ONLY_ACE),
                (CHILD_FILE_MASK, OBJECT_INHERIT_ACE | INHERIT_ONLY_ACE),
            ]
            for idx, (mask, inh) in enumerate(specs):
                entries[idx].grfAccessPermissions = mask
                entries[idx].grfAccessMode = GRANT_ACCESS
                entries[idx].grfInheritance = inh
                entries[idx].Trustee.pMultipleTrustee = None
                entries[idx].Trustee.MultipleTrusteeOperation = 0
                entries[idx].Trustee.TrusteeForm = TRUSTEE_IS_SID
                entries[idx].Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN
                entries[idx].Trustee.ptstrName = self.sid_ptr
                self._added_masks.append((mask, inh))

            rc2 = adv.SetEntriesInAclW(3, entries, old_dacl, ctypes.byref(new_dacl))
            if rc2 != 0:
                raise WorkspaceACLError(f"SetEntriesInAclW failed (winerr={rc2}).")

            rc3 = adv.SetNamedSecurityInfoW(
                self.workspace_path,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            if rc3 != 0:
                raise WorkspaceACLError(f"SetNamedSecurityInfoW failed (winerr={rc3}).")
            self.applied = True
            logger.debug(
                "Granted workspace ACLs: path=%s sid=%s masks=%s",
                self.workspace_path,
                self.sid_ptr,
                [(hex(m), hex(i)) for m, i in self._added_masks],
            )
        finally:
            if new_dacl.value:
                k32.LocalFree(new_dacl)
            if sd_ptr.value:
                k32.LocalFree(sd_ptr)
            k32.CloseHandle(wintypes.HANDLE(handle))
    def revoke(self) -> None:
        if not self.applied or self.revoked or os.name != "nt":
            return
        k32 = _get_acl_kernel32()
        adv = _get_acl_advapi32()
        handle, _final_path = validate_workspace_handle(self.workspace_path)
        sd_ptr = wintypes.LPVOID()
        old_dacl = wintypes.LPVOID()
        new_dacl = wintypes.LPVOID()
        try:
            rc = adv.GetSecurityInfo(
                wintypes.HANDLE(handle),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                ctypes.byref(old_dacl),
                None,
                ctypes.byref(sd_ptr),
            )
            if rc != 0:
                raise WorkspaceACLError(f"GetSecurityInfo during revoke failed (winerr={rc}).")

            entry = _EXPLICIT_ACCESS_W()
            entry.grfAccessPermissions = 0
            entry.grfAccessMode = REVOKE_ACCESS
            entry.grfInheritance = 0
            entry.Trustee.pMultipleTrustee = None
            entry.Trustee.MultipleTrusteeOperation = 0
            entry.Trustee.TrusteeForm = TRUSTEE_IS_SID
            entry.Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN
            entry.Trustee.ptstrName = self.sid_ptr

            rc2 = adv.SetEntriesInAclW(1, ctypes.byref(entry), old_dacl, ctypes.byref(new_dacl))
            if rc2 != 0:
                raise WorkspaceACLError(f"SetEntriesInAclW during revoke failed (winerr={rc2}).")

            rc3 = adv.SetNamedSecurityInfoW(
                self.workspace_path,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            if rc3 != 0:
                raise WorkspaceACLError(f"SetNamedSecurityInfoW during revoke failed (winerr={rc3}).")
            self.revoked = True
            logger.debug(
                "Revoked workspace ACLs: path=%s sid=%s",
                self.workspace_path,
                self.sid_ptr,
            )
        finally:
            if new_dacl.value:
                k32.LocalFree(new_dacl)
            if sd_ptr.value:
                k32.LocalFree(sd_ptr)
            k32.CloseHandle(wintypes.HANDLE(handle))


def get_interpreter_runtime_dirs(executable: Optional[str] = None) -> list[str]:
    """Return deduplicated existing directories needed for the Python interpreter."""
    import sys

    candidates: list[str] = []
    exe = executable or sys.executable
    if exe:
        exe_dir = os.path.dirname(os.path.abspath(exe))
        candidates.append(exe_dir)
    for prefix in (sys.base_prefix, sys.prefix):
        if prefix:
            candidates.append(os.path.abspath(prefix))
    seen: set[str] = set()
    result: list[str] = []
    for cand in candidates:
        norm = os.path.normcase(os.path.normpath(cand))
        if norm not in seen and os.path.isdir(cand):
            seen.add(norm)
            result.append(cand)
    return result


@dataclass
class RuntimeRXGrant:
    """Grants and revokes read-and-execute-only ACLs on an interpreter runtime folder."""

    runtime_dir: str
    sid_ptr: int
    applied: bool = False
    revoked: bool = False

    def apply(self) -> None:
        if os.name != "nt":
            raise WorkspaceACLError("Runtime ACLs require Windows.")
        k32 = _get_acl_kernel32()
        adv = _get_acl_advapi32()
        handle, _final_path = validate_workspace_handle(self.runtime_dir)
        sd_ptr = wintypes.LPVOID()
        old_dacl = wintypes.LPVOID()
        new_dacl = wintypes.LPVOID()
        try:
            rc = adv.GetSecurityInfo(
                wintypes.HANDLE(handle),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                ctypes.byref(old_dacl),
                None,
                ctypes.byref(sd_ptr),
            )
            if rc != 0:
                raise WorkspaceACLError(f"GetSecurityInfo failed for runtime dir (winerr={rc}).")

            entry = _EXPLICIT_ACCESS_W()
            entry.grfAccessPermissions = RUNTIME_RX_MASK
            entry.grfAccessMode = GRANT_ACCESS
            entry.grfInheritance = OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE
            entry.Trustee.pMultipleTrustee = None
            entry.Trustee.MultipleTrusteeOperation = 0
            entry.Trustee.TrusteeForm = TRUSTEE_IS_SID
            entry.Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN
            entry.Trustee.ptstrName = self.sid_ptr

            rc2 = adv.SetEntriesInAclW(1, ctypes.byref(entry), old_dacl, ctypes.byref(new_dacl))
            if rc2 != 0:
                raise WorkspaceACLError(f"SetEntriesInAclW failed for runtime dir (winerr={rc2}).")

            rc3 = adv.SetNamedSecurityInfoW(
                self.runtime_dir,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            if rc3 != 0:
                raise WorkspaceACLError(f"SetNamedSecurityInfoW failed for runtime dir (winerr={rc3}).")
            self.applied = True
            logger.debug(
                "Granted runtime RX ACL: path=%s sid=%s mask=%s",
                self.runtime_dir,
                self.sid_ptr,
                hex(RUNTIME_RX_MASK),
            )
        finally:
            if new_dacl.value:
                k32.LocalFree(new_dacl)
            if sd_ptr.value:
                k32.LocalFree(sd_ptr)
            k32.CloseHandle(wintypes.HANDLE(handle))

    def revoke(self) -> None:
        if not self.applied or self.revoked or os.name != "nt":
            return
        k32 = _get_acl_kernel32()
        adv = _get_acl_advapi32()
        handle, _final_path = validate_workspace_handle(self.runtime_dir)
        sd_ptr = wintypes.LPVOID()
        old_dacl = wintypes.LPVOID()
        new_dacl = wintypes.LPVOID()
        try:
            rc = adv.GetSecurityInfo(
                wintypes.HANDLE(handle),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                ctypes.byref(old_dacl),
                None,
                ctypes.byref(sd_ptr),
            )
            if rc != 0:
                raise WorkspaceACLError(f"GetSecurityInfo during runtime revoke failed (winerr={rc}).")

            entry = _EXPLICIT_ACCESS_W()
            entry.grfAccessPermissions = 0
            entry.grfAccessMode = REVOKE_ACCESS
            entry.grfInheritance = 0
            entry.Trustee.pMultipleTrustee = None
            entry.Trustee.MultipleTrusteeOperation = 0
            entry.Trustee.TrusteeForm = TRUSTEE_IS_SID
            entry.Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN
            entry.Trustee.ptstrName = self.sid_ptr

            rc2 = adv.SetEntriesInAclW(1, ctypes.byref(entry), old_dacl, ctypes.byref(new_dacl))
            if rc2 != 0:
                raise WorkspaceACLError(f"SetEntriesInAclW during runtime revoke failed (winerr={rc2}).")

            rc3 = adv.SetNamedSecurityInfoW(
                self.runtime_dir,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            if rc3 != 0:
                raise WorkspaceACLError(f"SetNamedSecurityInfoW during runtime revoke failed (winerr={rc3}).")
            self.revoked = True
            logger.debug(
                "Revoked runtime RX ACL: path=%s sid=%s",
                self.runtime_dir,
                self.sid_ptr,
            )
        finally:
            if new_dacl.value:
                k32.LocalFree(new_dacl)
            if sd_ptr.value:
                k32.LocalFree(sd_ptr)
            k32.CloseHandle(wintypes.HANDLE(handle))
