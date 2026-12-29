"""Coordinated Windows service lifecycle manager for MyCodeAI / Agentra backups.

Orchestrates:
1. FastAPI write quiescence & active-request drain.
2. Chroma gateway drain & graceful shutdown.
3. ChromaDB graceful shutdown & confirmed process termination.
4. Snapshot execution (via ``scripts.backup_manager.run_backup``).
5. Dependency-ordered restart (ChromaDB -> Chroma gateway -> FastAPI) and
   health/readiness verification.
"""

from __future__ import annotations

import json
import signal
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from scripts import backup_manager


class ProcessHandle(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def wait(self, timeout: float | None = None) -> int: ...
    def send_signal(self, sig: int) -> None: ...
    def terminate(self) -> None: ...


@dataclass
class ManagedService:
    name: str
    host: str
    port: int
    start_cmd: list[str]
    cwd: Path | None = None
    creationflags: int = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process: ProcessHandle | None = None
    expected_pid: int | None = None


@dataclass
class LifecycleResult:
    snapshot_ok: bool = False
    recovery_ok: bool = False
    overall_status: str = "incomplete"
    backup_dir: Path | None = None
    failed_stage: str | None = None
    errors: list[str] = field(default_factory=list)


def verify_process_identity(service: ManagedService) -> None:
    if service.process is None:
        raise RuntimeError(f"{service.name}: no managed process handle")
    if service.expected_pid is not None and service.process.pid != service.expected_pid:
        raise RuntimeError(
            f"{service.name}: process identity mismatch "
            f"(expected pid={service.expected_pid}, actual pid={service.process.pid})"
        )


def graceful_stop_service(service: ManagedService, timeout: float = 15.0) -> None:
    """Request graceful shutdown and confirm actual process termination."""
    verify_process_identity(service)
    proc = service.process
    assert proc is not None

    if proc.poll() is not None:
        return

    sig = getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM)
    try:
        proc.send_signal(sig)
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"{service.name}: failed to deliver graceful shutdown signal (pid={proc.pid}): {exc}"
        ) from exc

    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"{service.name}: graceful shutdown timed out after {timeout}s (pid={proc.pid})"
        ) from exc

    if proc.poll() is None:
        raise RuntimeError(
            f"{service.name}: process still alive after termination request (pid={proc.pid})"
        )


def _post_loopback_control(url: str, token: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=b"",
        method="POST",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout + 2.0) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Control endpoint {url} returned HTTP {resp.status}")
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Control endpoint {url} failed: {exc}") from exc


def quiesce_fastapi_http(host: str, port: int, token: str, timeout: float = 10.0) -> bool:
    payload = _post_loopback_control(
        f"http://{host}:{port}/_internal/quiesce?timeout={timeout}",
        token=token,
        timeout=timeout,
    )
    return payload.get("status") == "drained"


def drain_gateway_http(host: str, port: int, token: str, timeout: float = 10.0) -> bool:
    payload = _post_loopback_control(
        f"http://{host}:{port}/_internal/drain?timeout={timeout}",
        token=token,
        timeout=timeout,
    )
    return payload.get("status") == "drained"


def wait_until(predicate: Callable[[], bool], timeout: float, label: str, interval: float = 0.05) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() <= deadline:
        if predicate():
            return
        time.sleep(interval)
    raise RuntimeError(f"Timed out waiting for {label} after {timeout}s")


def start_managed_service(
    service: ManagedService,
    spawner: Callable[..., ProcessHandle] | None = None,
    port_check: Callable[[str, int], bool] | None = None,
    startup_timeout: float = 15.0,
) -> None:
    spawn = spawner or subprocess.Popen
    check_port = port_check or backup_manager.is_port_listening

    proc = spawn(
        service.start_cmd,
        cwd=str(service.cwd) if service.cwd else None,
        creationflags=service.creationflags,
    )
    service.process = proc
    service.expected_pid = proc.pid

    def _ready() -> bool:
        if proc.poll() is not None:
            raise RuntimeError(f"{service.name}: exited prematurely during startup (rc={proc.poll()})")
        return check_port(service.host, service.port)

    wait_until(_ready, timeout=startup_timeout, label=f"{service.name} port {service.port}")


def coordinated_backup(
    data_dir: Path,
    backup_root: Path,
    fastapi_service: ManagedService,
    gateway_service: ManagedService,
    chroma_service: ManagedService,
    *,
    quiesce_fastapi_fn: Callable[[float], bool],
    drain_gateway_fn: Callable[[float], bool],
    check_chroma_heartbeat_fn: Callable[[], bool],
    check_api_health_fn: Callable[[], bool],
    check_api_ready_fn: Callable[[], bool],
    spawner: Callable[..., ProcessHandle] | None = None,
    port_check: Callable[[str, int], bool] | None = None,
    drain_timeout: float = 10.0,
    stop_timeout: float = 15.0,
    start_timeout: float = 15.0,
) -> LifecycleResult:
    result = LifecycleResult()
    fastapi_quiesced = False
    gateway_stopped = False
    chroma_stopped = False

    try:
        # 1. Quiesce FastAPI writes & drain active requests
        if not quiesce_fastapi_fn(drain_timeout):
            raise RuntimeError(f"FastAPI quiescence/drain timed out after {drain_timeout}s")
        fastapi_quiesced = True

        # 2. Drain & stop Chroma gateway
        if not drain_gateway_fn(drain_timeout):
            raise RuntimeError(f"Chroma gateway drain timed out after {drain_timeout}s")
        graceful_stop_service(gateway_service, timeout=stop_timeout)
        gateway_stopped = True

        # 3. Gracefully stop ChromaDB and confirm termination
        graceful_stop_service(chroma_service, timeout=stop_timeout)
        chroma_stopped = True

        # 4. Snapshot gated on confirmed quiescence & termination
        def _strict_quiescence() -> bool:
            return (
                fastapi_quiesced
                and gateway_stopped
                and chroma_stopped
                and chroma_service.process is not None
                and chroma_service.process.poll() is not None
            )

        result.backup_dir = backup_manager.run_backup(
            data_dir=data_dir,
            backup_root=backup_root,
            quiescence_check=_strict_quiescence,
        )
        result.snapshot_ok = True
    except Exception as exc:
        result.failed_stage = result.failed_stage or "snapshot_or_quiescence"
        result.errors.append(str(exc))
    finally:
        # 5. Restart in dependency order: ChromaDB -> Chroma gateway -> FastAPI
        try:
            if chroma_stopped:
                start_managed_service(
                    chroma_service, spawner=spawner, port_check=port_check, startup_timeout=start_timeout
                )
                wait_until(check_chroma_heartbeat_fn, timeout=start_timeout, label="ChromaDB heartbeat")

            if gateway_stopped:
                start_managed_service(
                    gateway_service, spawner=spawner, port_check=port_check, startup_timeout=start_timeout
                )

            if fastapi_quiesced:
                start_managed_service(
                    fastapi_service, spawner=spawner, port_check=port_check, startup_timeout=start_timeout
                )
                wait_until(check_api_health_fn, timeout=start_timeout, label="/api/health")
                wait_until(check_api_ready_fn, timeout=start_timeout, label="/api/ready")

            result.recovery_ok = True
        except Exception as rec_exc:
            result.recovery_ok = False
            if result.failed_stage is None:
                result.failed_stage = "restart_or_health"
            result.errors.append(f"Recovery failed: {rec_exc}")

    if result.snapshot_ok and result.recovery_ok:
        result.overall_status = "complete"
    else:
        result.overall_status = "incomplete"

    return result
