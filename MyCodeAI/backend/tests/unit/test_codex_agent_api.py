import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.agent.tool_registry import ToolNotFoundError, ToolRegistry
from backend.app.api.dependencies import get_llm_provider, get_project_manager
from backend.app.api.routes.codex import router as codex_router
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import get_settings
from backend.app.llm.base import LLMResponse
from backend.app.llm.queue import (
    InferenceDuplicateUserError,
    InferenceQueue,
    InferenceQueueFullError,
    InferenceQueueTimeoutError,
)
from backend.app.projects.manager import ProjectNotFoundError
from backend.app.security import command_runner
from backend.app.security.command_runner import CommandExecutionError, run_safe_command_async


def _make_app(user_id="user-1", llm=None, project_manager=None):
    app = FastAPI()
    app.include_router(codex_router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(user_id=user_id, email="u@example.com")
    app.dependency_overrides[get_settings] = lambda: get_settings()
    if llm is not None:
        app.dependency_overrides[get_llm_provider] = lambda: llm
    if project_manager is not None:
        app.dependency_overrides[get_project_manager] = lambda: project_manager
    return app


def test_codex_agent_requires_authentication():
    app = FastAPI()
    app.include_router(codex_router)
    client = TestClient(app)
    resp = client.post("/api/codex/agent", json={"message": "hello"})
    assert resp.status_code == 401


def test_codex_agent_rejects_missing_or_cross_user_project():
    pm = MagicMock()
    pm.get_project.side_effect = ProjectNotFoundError("Project not found.")
    llm = MagicMock()
    app = _make_app(llm=llm, project_manager=pm)
    client = TestClient(app)
    resp = client.post("/api/codex/agent", json={"message": "inspect", "project_id": "other-proj"})
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Project not found."


def test_codex_agent_validates_message_and_history_bounds():
    llm = MagicMock()
    pm = MagicMock()
    app = _make_app(llm=llm, project_manager=pm)
    client = TestClient(app)

    assert client.post("/api/codex/agent", json={"message": ""}).status_code == 422
    assert client.post("/api/codex/agent", json={"message": "x" * 16_001}).status_code == 422
    too_many = [{"role": "user", "content": "hi"} for _ in range(51)]
    assert client.post("/api/codex/agent", json={"message": "hi", "history": too_many}).status_code == 422


def test_codex_agent_success_and_queue_errors():
    llm = MagicMock()
    llm.chat = AsyncMock(return_value=LLMResponse(content="Done", model="qwen3:0.6b", provider="ollama"))
    pm = MagicMock()
    app = _make_app(llm=llm, project_manager=pm)
    client = TestClient(app)

    resp = client.post("/api/codex/agent", json={"message": "hello"})
    assert resp.status_code == 200
    assert resp.json() == {"content": "Done", "model": "qwen3:0.6b"}

    with patch("backend.app.api.routes.codex.inference_queue.slot", side_effect=InferenceDuplicateUserError("dup")):
        assert client.post("/api/codex/agent", json={"message": "hello"}).status_code == 429
    with patch("backend.app.api.routes.codex.inference_queue.slot", side_effect=InferenceQueueFullError("full")):
        assert client.post("/api/codex/agent", json={"message": "hello"}).status_code == 503
    with patch("backend.app.api.routes.codex.inference_queue.slot", side_effect=InferenceQueueTimeoutError("to")):
        assert client.post("/api/codex/agent", json={"message": "hello"}).status_code == 504


@pytest.mark.asyncio
async def test_tool_registry_sync_async_validation_parity(tmp_path):
    reg = ToolRegistry()
    with pytest.raises(ToolNotFoundError):
        reg.execute("nonexistent", tmp_path)
    with pytest.raises(ToolNotFoundError):
        await reg.execute_async("nonexistent", tmp_path)

    with pytest.raises(ValueError, match="Unexpected argument"):
        await reg.execute_async("search_files", tmp_path, bad_arg=1)


@pytest.mark.asyncio
async def test_run_safe_command_async_bounded_output(tmp_path):
    command_runner._uncertain_processes.clear()
    res = await run_safe_command_async(
        tmp_path,
        [sys.executable, "-c", "(__import__('sys').stdout.write('A' * 70000), __import__('sys').stderr.write('B' * 70000))"],
        timeout_seconds=10,
    )
    assert res.returncode == 0
    assert len(res.stdout) == 65_536
    assert len(res.stderr) == 65_536


@pytest.mark.asyncio
async def test_windows_taskkill_failure_records_uncertain_gate_and_recovers(tmp_path):
    command_runner._uncertain_processes.clear()
    fake_proc = MagicMock()
    fake_proc.pid = 99999
    fake_proc.returncode = None
    fake_proc.kill = MagicMock()
    fake_proc.wait = AsyncMock(side_effect=asyncio.TimeoutError())

    with patch.object(command_runner, "sys", SimpleNamespace(platform="win32")):
        with patch.object(command_runner.asyncio, "create_subprocess_exec", side_effect=[FileNotFoundError("no taskkill")]):
            outcome = await command_runner._terminate_windows_tree(fake_proc)
            assert outcome == "failed"

    # Simulate uncertain record blocking new command, then recovering when returncode becomes 0
    fake_proc.returncode = None
    command_runner._uncertain_processes[99999] = command_runner._UncertainProcessRecord(
        pid=99999, proc=fake_proc, pgid=None, recorded_at=0.0
    )
    with patch.object(command_runner, "_terminate_windows_tree", new=AsyncMock(return_value="failed")):
        with pytest.raises(CommandExecutionError, match="temporarily unavailable"):
            await run_safe_command_async(tmp_path, [sys.executable, "-c", "print(1)"])

    # Chat/RAG InferenceQueue remains completely independent and unblocked
    q = InferenceQueue(max_active=1, max_waiting=1, max_per_user=1)
    async with q.slot("chat-user"):
        assert q.active_count == 1

    # Recover when process tree termination is confirmed (with platform patched to Windows)
    with patch.object(command_runner, "sys", SimpleNamespace(platform="win32")):
        with patch.object(command_runner, "_terminate_windows_tree", new=AsyncMock(return_value="confirmed")):
            await command_runner._check_and_recover_codex_gate()
            assert not command_runner._uncertain_processes

    res = await run_safe_command_async(tmp_path, [sys.executable, "-c", "print('ok')"])
    assert res.returncode == 0


@pytest.mark.asyncio
async def test_posix_group_termination_never_targets_backend_pgrp():
    fake_proc = MagicMock()
    fake_proc.pid = 12345
    fake_proc.returncode = None
    fake_proc.wait = AsyncMock(return_value=0)
    with patch.object(command_runner.os, "getpgrp", return_value=12345, create=True):
        with patch.object(command_runner.os, "killpg", create=True) as mock_killpg:
            outcome = await command_runner._terminate_posix_group(fake_proc, 12345)
            mock_killpg.assert_not_called()
            assert outcome == "direct_only"
