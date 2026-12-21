from pathlib import Path

import pytest

from backend.app.agent.codex_agent import CodexAgent
from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager


class _ScriptedToolLLM(LLMProvider):
    provider_name = "scripted-test"

    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls = 0
        self.last_messages: list[ChatMessage] = []

    async def generate(self, prompt: str) -> LLMResponse:
        return LLMResponse(content="", model="test", provider=self.provider_name)

    async def chat(self, messages: list[ChatMessage]) -> LLMResponse:
        self.last_messages = messages
        idx = min(self.calls, len(self._replies) - 1)
        self.calls += 1
        return LLMResponse(content=self._replies[idx], model="test", provider=self.provider_name)

    async def health_check(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_codex_executes_tool_and_uses_result(tmp_path: Path) -> None:
    ws = tmp_path / "tool_repo"
    ws.mkdir()
    (ws / "calc.py").write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Tool Repo", workspace_path=str(ws)),
        owner_id="tool-user",
    )

    llm = _ScriptedToolLLM([
        'TOOL_CALL: {"name": "read_file", "args": {"relative_path": "calc.py"}}',
        "The function mul multiplies a and b.",
    ])
    agent = CodexAgent(settings=Settings(), llm=llm, project_manager=manager)
    res = await agent.run("What does mul do?", [], project_id=proj.project_id, owner_id="tool-user")
    assert "multiplies" in res.content
    assert any("return a * b" in m.content for m in llm.last_messages)


@pytest.mark.asyncio
async def test_codex_blocks_sensitive_file_and_destructive_command(tmp_path: Path) -> None:
    ws = tmp_path / "sec_tool_repo"
    ws.mkdir()
    (ws / ".env").write_text("SECRET=xyz", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Sec Tool Repo", workspace_path=str(ws)),
        owner_id="tool-user",
    )

    llm = _ScriptedToolLLM([
        'TOOL_CALL: {"name": "read_file", "args": {"relative_path": ".env"}}',
        'TOOL_CALL: {"name": "run_command", "args": {"args": ["rm", "-rf", "."]}}',
        "Blocked as expected.",
    ])
    agent = CodexAgent(settings=Settings(), llm=llm, project_manager=manager)
    res = await agent.run("Read .env and run rm", [], project_id=proj.project_id, owner_id="tool-user")
    assert res.content == "Blocked as expected."
    tool_results = [m.content for m in llm.last_messages if m.content.startswith("TOOL_RESULT:")]
    assert all("TOOL_ERROR:" in r for r in tool_results)


@pytest.mark.asyncio
async def test_codex_respects_max_tool_calls_limit(tmp_path: Path) -> None:
    ws = tmp_path / "loop_repo"
    ws.mkdir()
    (ws / "a.py").write_text("x = 1", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Loop Repo", workspace_path=str(ws)),
        owner_id="tool-user",
    )

    llm = _ScriptedToolLLM([
        'TOOL_CALL: {"name": "read_file", "args": {"relative_path": "a.py"}}',
    ])
    settings = Settings(codex_max_tool_calls=2)
    agent = CodexAgent(settings=settings, llm=llm, project_manager=manager)
    await agent.run("Loop", [], project_id=proj.project_id, owner_id="tool-user")
    assert llm.calls == 4  # initial + 2 tool loops + final forced call
