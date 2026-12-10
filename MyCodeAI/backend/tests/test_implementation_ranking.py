import asyncio
from unittest.mock import AsyncMock, MagicMock

from backend.app.rag.retrieval import (
    RAGRetrievalService,
    RetrievedChunk,
    _classify_subquery_candidate,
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


def test_implementation_method_ranks_above_dependency_wiring() -> None:
    q = "Explain OllamaEmbeddingClient embedding generation and ChromaVectorStore"
    impl_adj = _implementation_and_scope_adjustment(
        q,
        "async def embed_texts(self, texts: list[str]):\n    resp = await client.post('/api/embed')\n    return resp.json()",
        "backend/app/rag/embeddings.py",
    )
    dep_adj = _implementation_and_scope_adjustment(
        q,
        "def get_rag_ingestion_service():\n    return RAGIngestionService()",
        "backend/app/api/dependencies.py",
    )
    assert impl_adj < dep_adj


def test_dependency_wiring_not_penalized_for_explicit_wiring_query() -> None:
    q = "How is RAGIngestionService dependency wiring registered?"
    dep_adj = _implementation_and_scope_adjustment(
        q,
        "def get_rag_ingestion_service():\n    return RAGIngestionService()",
        "backend/app/api/dependencies.py",
    )
    assert dep_adj <= 0.0


def test_operational_method_ranks_above_init_only_chunk() -> None:
    q = "Explain RAGIngestionService ingestion lifecycle"
    op_adj = _implementation_and_scope_adjustment(
        q,
        "async def _stage_and_replace(self, project_id: str):\n    await self._store.upsert()\n    return True\n    # done",
        "backend/app/rag/ingestion.py",
    )
    init_adj = _implementation_and_scope_adjustment(
        q,
        "def __init__(self, store, loader):\n    self._store = store\n    self._loader = loader\n    self._ready = True",
        "backend/app/rag/ingestion.py",
    )
    assert op_adj < init_adj


def test_classify_subquery_candidate_tiers() -> None:
    impl_chunk = RetrievedChunk(
        id="c1",
        source_type="code",
        text="def set_active_version(self, scope: str):\n    self._db.commit()\n    return True\n    # done",
        metadata={"file_path": "backend/app/rag/version_registry.py", "chunk_index": 6},
        distance=0.55,
    )
    dep_chunk = RetrievedChunk(
        id="c2",
        source_type="code",
        text="def get_rag_ingestion_service():\n    return RAGIngestionService()",
        metadata={"file_path": "backend/app/api/dependencies.py", "chunk_index": 4},
        distance=0.45,
    )
    assert _classify_subquery_candidate("RAGVersionRegistry active version", impl_chunk) == 0
    assert _classify_subquery_candidate("RAGVersionRegistry active version", dep_chunk) == 2
    assert _classify_subquery_candidate("How is dependency wiring registered?", dep_chunk) == 0



