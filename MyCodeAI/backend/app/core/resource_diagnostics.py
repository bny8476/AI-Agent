"""Non-blocking, standard-library process and system memory diagnostics (Phase C.2.16.2)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class ResourceDiagnostics:
    """Sanitized, on-demand memory diagnostics."""

    process_memory_mb: Optional[float]
    system_available_memory_mb: Optional[float]
    status: str  # "normal" | "warning" | "unknown"
    error_category: Optional[str] = None


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def _windows_process_rss_mb() -> Optional[float]:
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = _PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return None
        return round(counters.WorkingSetSize / (1024 * 1024), 2)
    except Exception:
        return None


def _windows_system_avail_mb() -> Optional[float]:
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
        k32.GlobalMemoryStatusEx.restype = wintypes.BOOL
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not k32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return None
        return round(stat.ullAvailPhys / (1024 * 1024), 2)
    except Exception:
        return None


def _parse_proc_kb(content: str, key: str) -> Optional[float]:
    for line in content.splitlines():
        if line.startswith(key):
            parts = line.split(":", 1)[1].strip().split()
            if parts and parts[0].isdigit():
                return round(int(parts[0]) / 1024.0, 2)
    return None


def collect_resource_diagnostics(*, process_warning_mb: float = 1024.0) -> ResourceDiagnostics:
    """Collect best-effort process RSS and system available memory without blocking."""
    plat = sys.platform
    if plat.startswith("win"):
        proc_mb = _windows_process_rss_mb()
        sys_mb = _windows_system_avail_mb()
    elif plat.startswith("linux"):
        try:
            proc_mb = _parse_proc_kb(Path("/proc/self/status").read_text(encoding="utf-8"), "VmRSS:")
        except OSError:
            proc_mb = None
        try:
            sys_mb = _parse_proc_kb(Path("/proc/meminfo").read_text(encoding="utf-8"), "MemAvailable:")
        except OSError:
            sys_mb = None
    else:
        return ResourceDiagnostics(
            process_memory_mb=None,
            system_available_memory_mb=None,
            status="unknown",
            error_category="unsupported_platform",
        )

    if proc_mb is None and sys_mb is None:
        return ResourceDiagnostics(
            process_memory_mb=None,
            system_available_memory_mb=None,
            status="unknown",
            error_category="metrics_unavailable",
        )

    if proc_mb is not None and proc_mb >= process_warning_mb:
        status = "warning"
    elif proc_mb is None:
        status = "unknown"
    else:
        status = "normal"

    return ResourceDiagnostics(
        process_memory_mb=proc_mb,
        system_available_memory_mb=sys_mb,
        status=status,
    )
