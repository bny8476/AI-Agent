import asyncio
from unittest.mock import AsyncMock, MagicMock

from backend.app.rag.retrieval import (
    RAGRetrievalService,
    _implementation_and_scope_adjustment,
)
from backend.app.rag.vector_store import VectorSearchHit


def test_implementation_chunk_ranks_ahead_of_class_header_chunk() -> None:
    mock_emb = MagicMock()
    mock_emb.embed_text = AsyncMock(return_value=[1.0, 0.0, 0.0])
    mock_store = MagicMock()
    mock_store.query_similar.return_value = [
        VectorSearchHit(
            id="header-only",
            text='class TextChunker:\n    """Shared text and code chunker."""',
            metadata={"file_path": "backend/app/rag/chunking.py", "language": "python", "chunk_index": 8},
            distance=0.38,
        ),
        VectorSearchHit(
            id="impl-method",
            text="def split_code(self, text: str) -> list[str]:\n    splitter = self._get_splitter()\n    chunks = splitter.split_text(text)\n    return chunks",
            metadata={"file_path": "backend/app/rag/chunking.py", "language": "python", "chunk_index": 11},
            distance=0.42,
        ),
    ]
    mock_reg = MagicMock()
    mock_reg.get_active_version.return_value = "v1"

    svc = RAGRetrievalService(
        embedding_client=mock_emb,
        vector_store=mock_store,
        version_registry=mock_reg,
        top_k=5,
        max_distance=0.72,
        max_context_chars=4000,
    )
    hits = asyncio.run(svc.retrieve_code("How does TextChunker split code?", user_id="u1", project_id="p1"))
    assert hits[0].metadata["chunk_index"] == 11


def test_backend_rag_query_prefers_backend_rag_over_frontend() -> None:
    q = "Explain CodeLoader and ChromaDB ingestion"
    backend_adj = _implementation_and_scope_adjustment(q, "def load(self):\n    a = 1\n    b = 2\n    return a", "backend/app/rag/loaders.py")
    frontend_adj = _implementation_and_scope_adjustment(q, "export function CodeEditor() {}", "frontend/src/components/CodeEditor/CodeEditor.tsx")
    assert backend_adj < frontend_adj


def test_frontend_query_does_not_penalize_frontend_files() -> None:
    q = "How does CodeEditor render TypeScript?"
    adj = _implementation_and_scope_adjustment(q, "export function CodeEditor() {}", "frontend/src/components/CodeEditor/CodeEditor.tsx")
    assert adj == 0.0
