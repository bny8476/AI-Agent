"""Unit tests for CodexAgent TOOL_CALL parsing, loop boundaries, and ownership."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import List

import pytest

from backend.app.agent.codex_agent import CodexAgent, _parse_tool_call
from backend.app.agent.tool_registry import ToolRegistry
from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMResponse
from backend.app.projects.manager import ProjectNotFoundError


class _FakeLLM:
    def __init__(self, responses: List[str], raise_error: Exception | None = None) -> None:
        self._responses = list(responses)
        self._raise_error = raise_error
        self.calls: List[List[ChatMessage]] = []

    async def chat(self, messages: List[ChatMessage]) -> LLMResponse:
        self.calls.append(list(messages))
        if self._raise_error is not None:
            raise self._raise_error
        content = self._responses.pop(0) if self._responses else "done"
        return LLMResponse(content=content, model="fake-model", provider="fake")


class _FakeProjectManager:
    def __init__(self, workspace_path: str, owner_id: str = "owner-1") -> None:
        self._workspace_path = workspace_path
        self._owner_id = owner_id

    def get_project(self, project_id: str, owner_id: str | None = None):
        if project_id != "proj-1" or owner_id != self._owner_id:
            raise ProjectNotFoundError("Project not found")
        return SimpleNamespace(project_id=project_id, name="Test Project", workspace_path=self._workspace_path)


class _SpyToolRegistry(ToolRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.executed: List[tuple[str, dict]] = []

    def execute(self, name: str, workspace_root: str | Path, *, approved: bool = False, **kwargs):
        self.executed.append((name, dict(kwargs)))
        return super().execute(name, workspace_root, approved=approved, **kwargs)


@pytest.mark.parametrize(
    ("raw_json", "expected_msg"),
    [
        ("{bad json", "Invalid tool-call JSON."),
        ("", "Invalid tool-call JSON."),
        ("null", "Tool call payload must be a JSON object."),
        ("[]", "Tool call payload must be a JSON object."),
        ('"hello"', "Tool call payload must be a JSON object."),
        ("123", "Tool call payload must be a JSON object."),
        ('{"args": {}}', "Tool call name must be a non-empty string."),
        ('{"name": "", "args": {}}', "Tool call name must be a non-empty string."),
        ('{"name": 123, "args": {}}', "Tool call name must be a non-empty string."),
        ('{"name": "search_files", "args": null}', "Tool call arguments must be a JSON object."),
        ('{"name": "search_files", "args": []}', "Tool call arguments must be a JSON object."),
        ('{"name": "search_files", "args": "invalid"}', "Tool call arguments must be a JSON object."),
        ('{"name": "search_files", "args": 123}', "Tool call arguments must be a JSON object."),
    ],
)
def test_parse_tool_call_rejects_invalid_payloads(raw_json: str, expected_msg: str):
    with pytest.raises(ValueError, match=expected_msg):
        _parse_tool_call(raw_json)


def test_parse_tool_call_accepts_valid_and_omitted_args():
    assert _parse_tool_call('{"name": "search_files"}') == ("search_files", {})
    assert _parse_tool_call('{"name": "read_file", "args": {"relative_path": "a.py"}}') == (
        "read_file",
        {"relative_path": "a.py"},
    )


@pytest.mark.asyncio
async def test_codex_agent_executes_valid_tool_and_blocks_invalid_payload(tmp_path: Path):
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    llm = _FakeLLM(
        [
            'TOOL_CALL: {"name": "read_file", "args": {"relative_path": "app.py"}}',
            "TOOL_CALL: {malformed",
            "final answer",
        ]
    )
    registry = _SpyToolRegistry()
    agent = CodexAgent(
        settings=Settings(),
        llm=llm,
        context_builder=SimpleNamespace(build=lambda **kwargs: ""),
        tool_registry=registry,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )

    res = await agent.run("inspect", [], project_id="proj-1", owner_id="owner-1")
    assert res.content == "final answer"
    assert len(registry.executed) == 1
    assert registry.executed[0][0] == "read_file"
    assert any("TOOL_ERROR: Invalid tool-call JSON." in m.content for m in llm.calls[-1])


@pytest.mark.asyncio
async def test_codex_agent_handles_unknown_tool_unexpected_args_and_llm_exception(tmp_path: Path):
    llm = _FakeLLM(
        [
            'TOOL_CALL: {"name": "unknown_tool", "args": {}}',
            'TOOL_CALL: {"name": "search_files", "args": {"unexpected": true}}',
            "done",
        ]
    )
    agent = CodexAgent(
        settings=Settings(),
        llm=llm,
        tool_registry=_SpyToolRegistry(),
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    res = await agent.run("test", [], project_id="proj-1", owner_id="owner-1")
    assert res.content == "done"
    assert any("TOOL_ERROR:" in m.content for m in llm.calls[-1])

    failing_llm = _FakeLLM([], raise_error=RuntimeError("ollama down"))
    failing_agent = CodexAgent(
        settings=Settings(),
        llm=failing_llm,
        tool_registry=_SpyToolRegistry(),
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    with pytest.raises(RuntimeError, match="ollama down"):
        await failing_agent.run("test", [], project_id="proj-1", owner_id="owner-1")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_owner", ["attacker-2", None])
async def test_codex_agent_ownership_fails_closed(tmp_path: Path, bad_owner):
    (tmp_path / "secret.py").write_text("SECRET=1\n", encoding="utf-8")
    llm = _FakeLLM(['TOOL_CALL: {"name": "read_file", "args": {"relative_path": "secret.py"}}'])
    registry = _SpyToolRegistry()
    agent = CodexAgent(
        settings=Settings(),
        llm=llm,
        tool_registry=registry,
        project_manager=_FakeProjectManager(str(tmp_path), owner_id="owner-1"),
    )

    await agent.run("read", [], project_id="proj-1", owner_id=bad_owner)
    assert registry.executed == []


@pytest.mark.asyncio
async def test_codex_agent_unknown_project_fails_closed(tmp_path: Path):
    llm = _FakeLLM(['TOOL_CALL: {"name": "search_files", "args": {}}'])
    registry = _SpyToolRegistry()
    agent = CodexAgent(
        settings=Settings(),
        llm=llm,
        tool_registry=registry,
        project_manager=_FakeProjectManager(str(tmp_path), owner_id="owner-1"),
    )

    await agent.run("search", [], project_id="unknown-proj", owner_id="owner-1")
    assert registry.executed == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("max_tool_calls", "expected_tool_calls", "expected_llm_calls"),
    [(0, 1, 2), (1, 2, 3), (4, 5, 6)],
)
async def test_codex_agent_loop_termination_boundaries(
    tmp_path: Path, max_tool_calls: int, expected_tool_calls: int, expected_llm_calls: int
):
    responses = ['TOOL_CALL: {"name": "search_files", "args": {}}'] * (expected_tool_calls + 1)
    llm = _FakeLLM(responses)
    registry = _SpyToolRegistry()
    settings = Settings(codex_max_tool_calls=max_tool_calls)
    agent = CodexAgent(
        settings=settings,
        llm=llm,
        context_builder=SimpleNamespace(build=lambda **kwargs: ""),
        tool_registry=registry,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )

    await agent.run("loop", [], project_id="proj-1", owner_id="owner-1")
    assert len(registry.executed) == expected_tool_calls
    assert len(llm.calls) == expected_llm_calls
