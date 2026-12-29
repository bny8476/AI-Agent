import asyncio
import json
from typing import Any, Dict, List, Optional, Tuple

from backend.app.agent.context_builder import ContextBuilder
from backend.app.agent.tool_registry import ToolRegistry
from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.models.chat import ChatMessageSchema
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError


def _parse_tool_call(raw_json: str) -> Tuple[str, Dict[str, Any]]:
    """Parse and validate a TOOL_CALL JSON payload into (tool_name, args_dict)."""
    try:
        call = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid tool-call JSON.") from exc

    if not isinstance(call, dict):
        raise ValueError("Tool call payload must be a JSON object.")

    name = call.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Tool call name must be a non-empty string.")

    if "args" not in call:
        args: Dict[str, Any] = {}
    else:
        raw_args = call["args"]
        if not isinstance(raw_args, dict):
            raise ValueError("Tool call arguments must be a JSON object.")
        args = raw_args

    return name.strip(), args


class CodexAgent:
    """Specialized software engineering AI agent (Codex mode)."""

    def __init__(
        self,
        settings: Settings,
        llm: LLMProvider,
        context_builder: Optional[ContextBuilder] = None,
        tool_registry: Optional[ToolRegistry] = None,
        project_manager: Optional[ProjectManager] = None,
    ) -> None:
        self._settings = settings
        self._llm = llm
        self._projects = project_manager or ProjectManager()
        self._tools = tool_registry or ToolRegistry()
        self._context_builder = context_builder or ContextBuilder(
            project_manager=self._projects, tool_registry=self._tools
        )

    def _system_prompt(self) -> str:
        prompt_path = self._settings.prompts_dir / "system" / "coding_assistant.txt"
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8").strip()
        return "You are MyAI Codex, a specialized software engineering assistant."

    async def run(
        self,
        message: str,
        history: List[ChatMessageSchema],
        project_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> LLMResponse:
        messages: List[ChatMessage] = [ChatMessage(role="system", content=self._system_prompt())]
        workspace_path: Optional[str] = None
        if project_id:
            try:
                proj = self._projects.get_project(project_id, owner_id=owner_id)
                workspace_path = proj.workspace_path
            except ProjectNotFoundError:
                workspace_path = None
            project_context = await asyncio.to_thread(
                self._context_builder.build,
                project_id=project_id,
                query=message,
                owner_id=owner_id,
                max_files=self._settings.codex_max_files,
                max_chars_per_file=self._settings.codex_max_chars_per_file,
                max_total_chars=self._settings.codex_max_context_chars,
            )
            if project_context:
                messages.append(ChatMessage(role="system", content=project_context))
        for item in history:
            messages.append(ChatMessage(role=item.role, content=item.content))
        messages.append(ChatMessage(role="user", content=message))

        max_calls = max(0, self._settings.codex_max_tool_calls)
        max_out = self._settings.codex_max_tool_output_chars

        for _ in range(max_calls + 1):
            response = await self._llm.chat(messages)
            text = response.content.strip()
            if not text.startswith("TOOL_CALL:") or not workspace_path:
                return response

            raw_json = text[len("TOOL_CALL:") :].strip()
            try:
                tool_name, tool_args = _parse_tool_call(raw_json)
                if hasattr(self._tools, "execute_async"):
                    result = await self._tools.execute_async(tool_name, workspace_path, **tool_args)
                else:
                    result = await asyncio.to_thread(self._tools.execute, tool_name, workspace_path, **tool_args)
                result_str = str(result)[:max_out]
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                result_str = f"TOOL_ERROR: {exc}"

            messages.append(ChatMessage(role="assistant", content=text))
            messages.append(ChatMessage(role="user", content=f"TOOL_RESULT: {result_str}"))

        return await self._llm.chat(messages)
