import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.app.harness import AgentHarness
from backend.app.llm.base import LLMProviderUnavailableError
from backend.app.llm.provider import MockLLMProvider
from backend.app.models.chat import ChatRequest
from backend.app.projects.manager import ProjectNotFoundError


def _fake_user() -> SimpleNamespace:
    return SimpleNamespace(user_id="u-ctrl")


class _FakeManager:
    def get_project(self, project_id: str, owner_id: str):
        if project_id == "missing":
            raise ProjectNotFoundError("not found")
        return {"project_id": project_id, "owner_id": owner_id}


class _FakeRetrieval:
    async def retrieve_code_context(self, query: str, user_id: str, project_id: str):
        return "Code context"


@pytest.mark.asyncio
async def test_prepare_turn_and_run_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.config.settings import get_settings

    settings = get_settings()
    llm = MockLLMProvider()
    harness = AgentHarness()

    prepared = await harness.prepare_turn(
        request=ChatRequest(message="Where is app?", rag_mode="code", project_id="p1"),
        current_user=_fake_user(),
        settings=settings,
        llm=llm,
        retrieval=_FakeRetrieval(),
        manager=_FakeManager(),
        request_id="req-prep",
    )
    assert prepared.rag_used is True
    assert prepared.web_search_used is False
    assert prepared.retrieved_context == "Code context"
    assert any("<untrusted_context>" in m.content for m in prepared.messages)

    prep2, resp = await harness.run_turn(
        request=ChatRequest(message="Hello", rag_mode="off"),
        current_user=_fake_user(),
        settings=settings,
        llm=llm,
        retrieval=_FakeRetrieval(),
        manager=_FakeManager(),
        request_id="req-run",
    )
    assert prep2.rag_used is False
    assert resp.content


@pytest.mark.asyncio
async def test_controller_propagates_http_provider_and_cancel_errors() -> None:
    from backend.app.config.settings import get_settings

    settings = get_settings()
    harness = AgentHarness()

    with pytest.raises(HTTPException) as exc404:
        await harness.prepare_turn(
            request=ChatRequest(message="q", rag_mode="code", project_id="missing"),
            current_user=_fake_user(),
            settings=settings,
            llm=MockLLMProvider(),
            retrieval=_FakeRetrieval(),
            manager=_FakeManager(),
            request_id="req-404",
        )
    assert exc404.value.status_code == 404

    class _FailingLLM(MockLLMProvider):
        async def chat(self, messages, **kwargs):
            raise LLMProviderUnavailableError("down")

    with pytest.raises(LLMProviderUnavailableError):
        await harness.run_turn(
            request=ChatRequest(message="q"),
            current_user=_fake_user(),
            settings=settings,
            llm=_FailingLLM(),
            retrieval=_FakeRetrieval(),
            manager=_FakeManager(),
            request_id="req-fail",
        )

    class _CancelledLLM(MockLLMProvider):
        async def chat(self, messages, **kwargs):
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await harness.run_turn(
            request=ChatRequest(message="q"),
            current_user=_fake_user(),
            settings=settings,
            llm=_CancelledLLM(),
            retrieval=_FakeRetrieval(),
            manager=_FakeManager(),
            request_id="req-cancel",
        )
