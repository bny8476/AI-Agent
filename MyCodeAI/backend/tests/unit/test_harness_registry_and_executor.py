import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.app.harness import ToolExecutor, ToolRegistry, ToolSpec, build_default_registry
from backend.app.models.chat import ChatRequest
from backend.app.projects.manager import ProjectNotFoundError
from backend.app.rag.retrieval import RetrievalError
from backend.app.services.web_search import WebSearchError, WebSearchService


def _fake_user() -> SimpleNamespace:
    return SimpleNamespace(user_id="u-test")


def _fake_settings() -> SimpleNamespace:
    return SimpleNamespace(
        rag_max_context_chars=4000,
        web_search_provider="duckduckgo",
        web_search_backends="auto",
        web_search_max_results=5,
        web_search_timeout_seconds=10,
    )


class _FakeManager:
    def __init__(self, missing: bool = False) -> None:
        self._missing = missing

    def get_project(self, project_id: str, owner_id: str):
        if self._missing:
            raise ProjectNotFoundError("not found")
        return {"project_id": project_id, "owner_id": owner_id}


class _FakeRetrieval:
    def __init__(self, fail: bool = False) -> None:
        self._fail = fail

    async def retrieve_documents(self, query: str, user_id: str, document_id=None):
        if self._fail:
            raise RetrievalError("doc err")
        return [SimpleNamespace(metadata={"filename": "doc.txt", "chunk_index": 0}, text="Doc chunk")]

    async def retrieve_code_context(self, query: str, user_id: str, project_id: str):
        if self._fail:
            raise RetrievalError("code err")
        return "Code chunk"

    async def retrieve_context(self, query: str, user_id: str, document_id=None, project_id=None):
        if self._fail:
            raise RetrievalError("all err")
        return "Combined chunk"


def test_registry_register_duplicate_and_unknown() -> None:
    reg = build_default_registry()
    assert reg.list_names() == ["web_search", "rag"]

    with pytest.raises(ValueError):
        reg.register(ToolSpec(name="web_search", description="dup", handler=reg.get("web_search").handler))

    with pytest.raises(KeyError):
        reg.get("unknown_tool")


def test_registry_deterministic_selection() -> None:
    assert ToolRegistry.select_tools(ChatRequest(message="hi")) == []
    assert ToolRegistry.select_tools(ChatRequest(message="hi", web_search=True)) == ["web_search"]
    assert ToolRegistry.select_tools(ChatRequest(message="hi", rag_mode="documents")) == ["rag"]
    assert ToolRegistry.select_tools(
        ChatRequest(message="hi", web_search=True, rag_mode="code", project_id="p1")
    ) == ["web_search", "rag"]


@pytest.mark.asyncio
async def test_executor_web_search_only_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _ok_search(self, q: str):
        return [SimpleNamespace(title="T1", url="https://example.com", snippet="S1", source="ddg")]

    monkeypatch.setattr(WebSearchService, "search", _ok_search)
    ex = ToolExecutor()
    ctx, sources, ws_used, ws_err, rag_used, rag_err = await ex.execute(
        ChatRequest(message="q", web_search=True),
        _fake_user(),
        _fake_settings(),
        _FakeRetrieval(),
        _FakeManager(),
        "req-1",
    )
    assert ws_used is True and ws_err is None and len(sources) == 1
    assert rag_used is False and rag_err is None and "T1" in (ctx or "")

    async def _empty_search(self, q: str):
        return []

    monkeypatch.setattr(WebSearchService, "search", _empty_search)
    _, sources2, ws_used2, ws_err2, _, _ = await ex.execute(
        ChatRequest(message="q", web_search=True),
        _fake_user(),
        _fake_settings(),
        _fake_Retrieval := _FakeRetrieval(),
        _FakeManager(),
        "req-2",
    )
    assert ws_used2 is False and sources2 == [] and ws_err2 == "No web search results found for this query."

    async def _fail_search(self, q: str):
        raise WebSearchError("search down")

    monkeypatch.setattr(WebSearchService, "search", _fail_search)
    _, _, ws_used3, ws_err3, _, _ = await ex.execute(
        ChatRequest(message="q", web_search=True),
        _fake_user(),
        _fake_settings(),
        _fake_Retrieval,
        _FakeManager(),
        "req-3",
    )
    assert ws_used3 is False and ws_err3 == "search down"


@pytest.mark.asyncio
async def test_executor_rag_modes_and_http_exceptions() -> None:
    ex = ToolExecutor()

    # documents
    ctx, _, _, _, rag_used, rag_err = await ex.execute(
        ChatRequest(message="q", rag_mode="documents"),
        _fake_user(),
        _fake_settings(),
        _FakeRetrieval(),
        _FakeManager(),
        "req-d",
    )
    assert rag_used is True and rag_err is None and "Doc chunk" in (ctx or "")

    # code
    ctx_c, _, _, _, rag_used_c, _ = await ex.execute(
        ChatRequest(message="q", rag_mode="code", project_id="p1"),
        _fake_user(),
        _fake_settings(),
        _FakeRetrieval(),
        _FakeManager(),
        "req-c",
    )
    assert rag_used_c is True and ctx_c == "Code chunk"

    # all
    ctx_a, _, _, _, rag_used_a, _ = await ex.execute(
        ChatRequest(message="q", rag_mode="all", project_id="p1"),
        _fake_user(),
        _fake_settings(),
        _FakeRetrieval(),
        _FakeManager(),
        "req-a",
    )
    assert rag_used_a is True and ctx_a == "Combined chunk"

    # missing project_id -> 400
    with pytest.raises(HTTPException) as exc400:
        await ex.execute(
            ChatRequest(message="q", rag_mode="code"),
            _fake_user(),
            _fake_settings(),
            _FakeRetrieval(),
            _FakeManager(),
            "req-400",
        )
    assert exc400.value.status_code == 400

    # missing project -> 404
    with pytest.raises(HTTPException) as exc404:
        await ex.execute(
            ChatRequest(message="q", rag_mode="code", project_id="missing"),
            _fake_user(),
            _fake_settings(),
            _FakeRetrieval(),
            _FakeManager(missing=True),
            "req-404",
        )
    assert exc404.value.status_code == 404


@pytest.mark.asyncio
async def test_executor_combined_order_limit_and_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _ok_search(self, q: str):
        return [SimpleNamespace(title="T1", url="https://example.com", snippet="S" * 200, source="ddg")]

    monkeypatch.setattr(WebSearchService, "search", _ok_search)
    ex = ToolExecutor()
    ctx, sources, ws_used, _, rag_used, _ = await ex.execute(
        ChatRequest(message="q", web_search=True, rag_mode="code", project_id="p1"),
        _fake_user(),
        _fake_settings(),
        _FakeRetrieval(),
        _FakeManager(),
        "req-comb",
    )
    assert ws_used is True and rag_used is True and len(sources) == 1
    assert ctx is not None and len(ctx) <= 3000 and "Code chunk" in ctx

    # Verify structured blocks preserve header-like content inside chunks without regex splitting
    from backend.app.harness.executor import _pack_combined_context

    ws_small = "WS" * 100  # 200 chars
    py_chunk = (
        "[Code: app.py]\ndef foo():\n    '''Example: [Code: x | File: y.py]'''\n\n    return 1\n"
        + ("# pad\n" * 100)
    )
    doc_chunk = (
        "[Document: guide.md | Chunk: 1]\nIntro\n\n[Document: example.pdf | Chunk: 2]\n"
        + ("B" * 2500)
    )
    packed = _pack_combined_context(
        ws_small,
        f"{py_chunk}\n\n{doc_chunk}",
        rag_blocks=[py_chunk, doc_chunk],
        max_chars=3000,
    )
    assert len(packed) <= 3000
    assert "[Code: x | File: y.py]" in packed and "    return 1" in packed
    assert "[Document: guide.md | Chunk: 1]" not in packed

    # Oversized first block is omitted while smaller subsequent block still packs in order
    oversized = "[Code: big.py]\n" + ("X" * 2900)
    small_doc = "[Document: small.md | Chunk: 0]\nShort doc"
    packed2 = _pack_combined_context(
        ws_small,
        f"{oversized}\n\n{small_doc}",
        rag_blocks=[oversized, small_doc],
        max_chars=3000,
    )
    assert len(packed2) <= 3000
    assert "[Code: big.py]" not in packed2
    assert "[Document: small.md | Chunk: 0]" in packed2

    async def _cancelled_search(self, q: str):
        raise asyncio.CancelledError()

    monkeypatch.setattr(WebSearchService, "search", _cancelled_search)
    with pytest.raises(asyncio.CancelledError):
        await ex.execute(
            ChatRequest(message="q", web_search=True),
            _fake_user(),
            _fake_settings(),
            _FakeRetrieval(),
            _FakeManager(),
            "req-cancel",
        )
