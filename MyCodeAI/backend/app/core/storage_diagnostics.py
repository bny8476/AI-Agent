"""Non-blocking, cross-platform local storage diagnostics (Phase C.2.15.2)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional


@dataclass(frozen=True)
class StorageThresholds:
    """Validated disk-space warning and critical thresholds."""

    warning_free_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GB
    warning_free_pct: float = 10.0
    critical_free_bytes: int = 512 * 1024 * 1024  # 512 MB
    critical_free_pct: float = 5.0

    def __post_init__(self) -> None:
        if self.warning_free_bytes < 0 or self.critical_free_bytes < 0:
            raise ValueError("Byte thresholds must be non-negative.")
        if not (0.0 <= self.critical_free_pct <= 100.0 and 0.0 <= self.warning_free_pct <= 100.0):
            raise ValueError("Percentage thresholds must be between 0.0 and 100.0.")
        if self.critical_free_bytes > self.warning_free_bytes:
            raise ValueError("critical_free_bytes must not exceed warning_free_bytes.")
        if self.critical_free_pct > self.warning_free_pct:
            raise ValueError("critical_free_pct must not exceed warning_free_pct.")


@dataclass(frozen=True)
class PathStorageStatus:
    """Sanitized storage status for a single logical storage location."""

    name: str
    status: str  # "normal" | "warning" | "critical" | "unknown"
    total_bytes: Optional[int] = None
    used_bytes: Optional[int] = None
    free_bytes: Optional[int] = None
    free_pct: Optional[float] = None
    error_category: Optional[str] = None


def check_path_storage(
    name: str,
    path: Path | str,
    thresholds: Optional[StorageThresholds] = None,
) -> PathStorageStatus:
    """Inspect disk usage for a single path without raising or leaking paths."""
    cfg = thresholds or StorageThresholds()
    try:
        usage = shutil.disk_usage(str(path))
    except FileNotFoundError:
        return PathStorageStatus(name=name, status="unknown", error_category="path_not_found")
    except PermissionError:
        return PathStorageStatus(name=name, status="unknown", error_category="permission_denied")
    except OSError:
        return PathStorageStatus(name=name, status="unknown", error_category="os_error")

    total = int(usage.total)
    used = int(usage.used)
    free = int(usage.free)
    free_pct = round((free / total) * 100.0, 2) if total > 0 else 0.0

    if free < cfg.critical_free_bytes or free_pct < cfg.critical_free_pct:
        status = "critical"
    elif free < cfg.warning_free_bytes or free_pct < cfg.warning_free_pct:
        status = "warning"
    else:
        status = "normal"

    return PathStorageStatus(
        name=name,
        status=status,
        total_bytes=total,
        used_bytes=used,
        free_bytes=free,
        free_pct=free_pct,
    )


def collect_storage_diagnostics(
    named_paths: Mapping[str, Path | str],
    thresholds: Optional[StorageThresholds] = None,
) -> list[PathStorageStatus]:
    """Collect independent, non-blocking storage diagnostics for configured logical paths."""
    cfg = thresholds or StorageThresholds()
    return [check_path_storage(name, path, cfg) for name, path in named_paths.items()]
