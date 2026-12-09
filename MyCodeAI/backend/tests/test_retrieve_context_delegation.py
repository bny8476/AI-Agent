import asyncio
from unittest.mock import AsyncMock

from backend.app.rag.retrieval import RAGRetrievalService


def test_code_only_retrieve_context_delegates_to_retrieve_code_context() -> None:
    svc = object.__new__(RAGRetrievalService)
    svc._validate_query = lambda q: q.strip()
    svc.retrieve_code_context = AsyncMock(return_value="decomposed-code-context")

    result = asyncio.run(
        svc.retrieve_context(
            "Explain CodeLoader and TextChunker",
            user_id="u-alice",
            project_id="ede17bc2",
            include_documents=False,
            include_code=True,
            top_k=5,
        )
    )

    assert result == "decomposed-code-context"
    svc.retrieve_code_context.assert_awaited_once_with(
        "Explain CodeLoader and TextChunker",
        user_id="u-alice",
        project_id="ede17bc2",
        top_k=5,
    )
