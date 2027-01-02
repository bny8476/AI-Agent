from types import SimpleNamespace
from typing import List

import pytest

from backend.app.rag.embeddings import EmbeddingClient, EmbeddingUnavailableError
from backend.app.rag.ingestion import IngestionError, RAGIngestionService
from backend.app.rag.loaders import CodeLoader
from backend.app.rag.retrieval import RAGRetrievalService, RetrievalError
from backend.app.rag.vector_store import (
    DOCUMENTS_COLLECTION,
    ChromaVectorStore,
    VectorStoreError,
)
from backend.app.rag.version_registry import RAGVersionRegistry, VersionRegistryError


class _SemanticFakeEmbeddings(EmbeddingClient):
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def embed_text(self, text: str) -> List[float]:
        return (await self.embed_texts([text]))[0]

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        if self.fail:
            raise EmbeddingUnavailableError("Ollama offline")
        out = []
        for t in texts:
            low = t.lower()
            if "python" in low or "def " in low:
                out.append([1.0, 0.0, 0.0])
            elif "chroma" in low or "vector" in low:
                out.append([0.0, 1.0, 0.0])
            else:
                out.append([0.0, 0.0, 1.0])
        return out


@pytest.mark.asyncio
async def test_registry_persistence_and_active_version_after_cleanup_failure(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    emb = _SemanticFakeEmbeddings()
    reg = RAGVersionRegistry()
    svc = RAGIngestionService(embedding_client=emb, vector_store=store, version_registry=reg)

    r1 = await svc.ingest_document(b"Python v1", filename="notes.txt", document_id="doc-1", user_id="u1")
    assert reg.get_active_version(user_id="u1", collection=DOCUMENTS_COLLECTION, target_id="doc-1") == r1.version_id

    # Simulate stale cleanup failure on v2
    orig_del = store.delete_by_ids
    store.delete_by_ids = lambda *a, **kw: (_ for _ in ()).throw(VectorStoreError("locked"))  # type: ignore[method-assign]
    r2 = await svc.ingest_document(b"Python v2", filename="notes.txt", document_id="doc-1", user_id="u1")
    store.delete_by_ids = orig_del  # type: ignore[method-assign]

    assert r2.stale_cleanup_failed is True
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 2

    # Retrieval with a fresh registry instance (simulating restart) must only return v2
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base, RAGDocument

    engine = create_engine(f"sqlite:///{(tmp_path / 'ret1.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        db.add(
            RAGDocument(
                document_id="doc-1",
                user_id="u1",
                filename="notes.txt",
                file_ext=".txt",
                size_bytes=10,
                version_id=r2.version_id,
                chunks_indexed=1,
            )
        )
        db.commit()
    finally:
        db.close()

    ret = RAGRetrievalService(
        embedding_client=emb,
        vector_store=store,
        version_registry=RAGVersionRegistry(),
        session_factory=SessionLocal,
    )
    hits = await ret.retrieve_documents("Python", user_id="u1", document_id="doc-1")
    assert len(hits) == 1
    assert hits[0].text == "Python v2"


@pytest.mark.asyncio
async def test_registry_failure_preserves_previous_active_version(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    emb = _SemanticFakeEmbeddings()
    reg = RAGVersionRegistry()
    svc = RAGIngestionService(embedding_client=emb, vector_store=store, version_registry=reg)

    r1 = await svc.ingest_document(b"Python v1", filename="notes.txt", document_id="doc-1", user_id="u1")
    reg.set_active_version = lambda **kw: (_ for _ in ()).throw(VersionRegistryError("db error"))  # type: ignore[method-assign]

    with pytest.raises(IngestionError):
        await svc.ingest_document(b"Python v2", filename="notes.txt", document_id="doc-1", user_id="u1")

    assert RAGVersionRegistry().get_active_version(
        user_id="u1", collection=DOCUMENTS_COLLECTION, target_id="doc-1"
    ) == r1.version_id


@pytest.mark.asyncio
async def test_combined_retrieval_multi_doc_threshold_and_isolation(tmp_path) -> None:
    (tmp_path / "app.py").write_text("def python_fn():\n    return 1\n", encoding="utf-8")

    class _FakePM:
        def get_project(self, project_id: str, owner_id: str):
            return SimpleNamespace(project_id=project_id, owner_id=owner_id, workspace_path=str(tmp_path))

    store = ChromaVectorStore(tmp_path / "chroma")
    emb = _SemanticFakeEmbeddings()
    svc = RAGIngestionService(
        embedding_client=emb,
        vector_store=store,
        code_loader=CodeLoader(project_manager=_FakePM()),
    )

    r_d1 = await svc.ingest_document(b"Python guide", filename="guide.txt", document_id="d1", user_id="u1")
    r_d2 = await svc.ingest_document(b"Unrelated cooking", filename="cook.txt", document_id="d2", user_id="u1")
    await svc.ingest_project("proj-1", user_id="u1")

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base, RAGDocument

    # Wait until a probe query succeeds (10s cap) before assertions
    import time as _time

    _deadline = _time.monotonic() + 10.0
    while True:
        try:
            store.query_similar("rag_documents", [0.1, 0.2, 0.3], user_id="u1", top_k=1)
            break
        except Exception:
            if _time.monotonic() >= _deadline:
                raise
            _time.sleep(0.1)

    engine = create_engine(f"sqlite:///{(tmp_path / 'ret2.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        db.add(
            RAGDocument(
                document_id="d1",
                user_id="u1",
                filename="guide.txt",
                file_ext=".txt",
                size_bytes=12,
                version_id=r_d1.version_id,
                chunks_indexed=1,
            )
        )
        db.add(
            RAGDocument(
                document_id="d2",
                user_id="u1",
                filename="cook.txt",
                file_ext=".txt",
                size_bytes=17,
                version_id=r_d2.version_id,
                chunks_indexed=1,
            )
        )
        db.commit()
    finally:
        db.close()

    ret = RAGRetrievalService(
        embedding_client=emb,
        vector_store=store,
        top_k=2,
        max_distance=0.5,
        max_context_chars=300,
        session_factory=SessionLocal,
    )

    # Combined retrieval returns both Python doc and Python code, excludes unrelated cooking (distance > 0.5)
    ctx = await ret.retrieve_context("Python", user_id="u1", project_id="proj-1")
    assert "Untrusted retrieved reference" in ctx
    assert "[Document: guide.txt | Chunk: 0]" in ctx
    assert "[Code: proj-1 | File: app.py | Language: python | Chunk: 0]" in ctx
    assert "cooking" not in ctx
    assert len(ctx) <= 300

    # Cross-user isolation
    assert await ret.retrieve_documents("Python", user_id="u2") == []
    assert await ret.retrieve_code("Python", user_id="u2", project_id="proj-1") == []

    # Invalid query & embedding failure
    with pytest.raises(RetrievalError):
        await ret.retrieve_documents("   ", user_id="u1")

    emb.fail = True
    with pytest.raises(RetrievalError):
        await ret.retrieve_documents("Python", user_id="u1")


@pytest.mark.asyncio
async def test_default_max_distance_threshold_accepts_0_70_and_rejects_above_0_72():
    from unittest.mock import AsyncMock, MagicMock

    from backend.app.config.settings import Settings
    from backend.app.rag.vector_store import VectorSearchHit

    settings = Settings()
    assert settings.rag_max_distance == 0.72

    mock_emb = MagicMock()
    mock_emb.embed_text = AsyncMock(return_value=[1.0, 0.0, 0.0])
    mock_store = MagicMock()
    mock_store.query_similar.return_value = [
        VectorSearchHit(id="u1:p1:v1:0", text="keep me", metadata={"file_path": "a.py"}, distance=0.70),
        VectorSearchHit(id="u1:p1:v1:1", text="drop me", metadata={"file_path": "b.py"}, distance=0.75),
    ]
    mock_reg = MagicMock()
    mock_reg.get_active_version.return_value = "v1"

    ret = RAGRetrievalService(
        embedding_client=mock_emb,
        vector_store=mock_store,
        version_registry=mock_reg,
        top_k=settings.rag_top_k,
        max_distance=settings.rag_max_distance,
        max_context_chars=settings.rag_max_context_chars,
    )
    hits = await ret.retrieve_code("Python", user_id="u1", project_id="p1")
    assert [h.id for h in hits] == ["u1:p1:v1:0"]


@pytest.mark.asyncio
async def test_retrieve_code_demotes_import_only_chunks_and_preserves_order():
    from unittest.mock import AsyncMock, MagicMock

    from backend.app.rag.vector_store import VectorSearchHit

    mock_emb = MagicMock()
    mock_emb.embed_text = AsyncMock(return_value=[1.0, 0.0, 0.0])
    mock_store = MagicMock()
    mock_store.query_similar.return_value = [
        VectorSearchHit(
            id="u1:p1:v1:imp1",
            text="from fastapi import APIRouter, Depends, HTTPException",
            metadata={"file_path": "backend/app/api/routes/search.py", "language": "python", "chunk_index": 0},
            distance=0.40,
        ),
        VectorSearchHit(
            id="u1:p1:v1:imp2",
            text="import logging\nfrom fastapi import FastAPI",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 0},
            distance=0.45,
        ),
        VectorSearchHit(
            id="u1:p1:v1:app1",
            text="app = FastAPI(title='MyCodeAI')",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 5},
            distance=0.55,
        ),
        VectorSearchHit(
            id="u1:p1:v1:app2",
            text="def create_app() -> FastAPI:\n    init_db()",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 4},
            distance=0.58,
        ),
        VectorSearchHit(
            id="u1:p1:v1:app3",
            text="app.include_router(auth_router)\napp.include_router(chat_router)",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 7},
            distance=0.62,
        ),
        VectorSearchHit(
            id="u1:p1:v1:too_far",
            text="def ignored(): pass",
            metadata={"file_path": "backend/app/other.py", "language": "python", "chunk_index": 0},
            distance=0.80,
        ),
    ]
    mock_reg = MagicMock()
    mock_reg.get_active_version.return_value = "v1"

    ret = RAGRetrievalService(
        embedding_client=mock_emb,
        vector_store=mock_store,
        version_registry=mock_reg,
        top_k=5,
        max_distance=0.72,
        max_context_chars=4000,
    )
    hits = await ret.retrieve_code("Where is FastAPI initialized?", user_id="u1", project_id="p1")
    mock_store.query_similar.assert_called_once()
    assert mock_store.query_similar.call_args.kwargs["top_k"] == 20
    assert len(hits) == 5
    # Implementation chunks rank ahead of import-only chunks, preserving distance order within each group
    assert [h.id for h in hits] == [
        "u1:p1:v1:app1",
        "u1:p1:v1:app2",
        "u1:p1:v1:app3",
        "u1:p1:v1:imp1",
        "u1:p1:v1:imp2",
    ]


@pytest.mark.asyncio
async def test_retrieve_code_query_aware_prioritizes_router_registration():
    from unittest.mock import AsyncMock, MagicMock

    from backend.app.rag.vector_store import VectorSearchHit

    mock_emb = MagicMock()
    mock_emb.embed_text = AsyncMock(return_value=[1.0, 0.0, 0.0])
    mock_store = MagicMock()
    mock_store.query_similar.return_value = [
        VectorSearchHit(
            id="test-0",
            text="def test_python():\n    assert True",
            metadata={"file_path": "backend/tests/test_lang.py", "language": "python", "chunk_index": 0},
            distance=0.54,
        ),
        VectorSearchHit(
            id="router-def-1",
            text="router = APIRouter(prefix='/api/rag')",
            metadata={"file_path": "backend/app/api/routes/rag.py", "language": "python", "chunk_index": 4},
            distance=0.58,
        ),
        VectorSearchHit(
            id="app-init",
            text="app = FastAPI(title='MyCodeAI')",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 5},
            distance=0.58,
        ),
        VectorSearchHit(
            id="router-reg",
            text="app.include_router(auth_router)\napp.include_router(chat_router)",
            metadata={"file_path": "backend/app/main.py", "language": "python", "chunk_index": 7},
            distance=0.63,
        ),
    ]
    mock_reg = MagicMock()
    mock_reg.get_active_version.return_value = "v1"

    ret = RAGRetrievalService(
        embedding_client=mock_emb,
        vector_store=mock_store,
        version_registry=mock_reg,
        top_k=3,
        max_distance=0.72,
        max_context_chars=4000,
    )
    hits = await ret.retrieve_code(
        "Where is the FastAPI application initialized and how are routers registered?",
        user_id="u1",
        project_id="p1",
    )
    assert [h.id for h in hits] == ["app-init", "router-reg", "test-0"]
    # Original cosine distances are preserved
    assert hits[0].distance == 0.58
    assert hits[1].distance == 0.63


@pytest.mark.asyncio
async def test_retrieve_code_context_single_vs_multi_topic_packing():
    from unittest.mock import AsyncMock, MagicMock

    from backend.app.rag.retrieval import RetrievedChunk

    ret = RAGRetrievalService(
        embedding_client=MagicMock(),
        vector_store=MagicMock(),
        version_registry=MagicMock(),
        top_k=5,
        max_distance=0.72,
        max_context_chars=4000,
    )

    # Single-topic -> 1 call
    ret.retrieve_code = AsyncMock(
        return_value=[
            RetrievedChunk(
                id="1",
                text="chroma code",
                metadata={"file_path": "vector_store.py", "language": "python", "chunk_index": 0, "version_id": "v1"},
                distance=0.3,
                source_type="code",
            )
        ]
    )
    single_ctx = await ret.retrieve_code_context("How does ChromaVectorStore work?", user_id="u1", project_id="p1")
    assert ret.retrieve_code.await_count == 1
    assert "chroma code" in single_ctx

    # Multi-topic -> <= 3 calls, deduplicated, whole chunks <= 4000
    c_dup = RetrievedChunk(
        id="dup",
        text="shared chunk",
        metadata={"file_path": "a.py", "language": "python", "chunk_index": 0, "version_id": "v1"},
        distance=0.4,
        source_type="code",
    )
    c_b = RetrievedChunk(
        id="b",
        text="embeddings chunk",
        metadata={"file_path": "embeddings.py", "language": "python", "chunk_index": 1, "version_id": "v1"},
        distance=0.42,
        source_type="code",
    )
    ret.retrieve_code = AsyncMock(side_effect=[[c_dup], [c_dup, c_b], []])
    multi_ctx = await ret.retrieve_code_context(
        "Explain ingestion, embeddings, and retrieval.",
        user_id="u1",
        project_id="p1",
    )
    assert ret.retrieve_code.await_count == 3
    assert multi_ctx.count("shared chunk") == 1
    assert "embeddings chunk" in multi_ctx
    assert len(multi_ctx) <= 4000


def test_query_intent_bonus_chunking_and_version_registry():
    from backend.app.rag.retrieval import _query_intent_bonus

    assert _query_intent_bonus("How does chunking work?", "class TextChunker:") == -0.08
    assert _query_intent_bonus("Explain the splitter", "RecursiveCharacterTextSplitter.from_language") == -0.08
    assert _query_intent_bonus("How does active-version work?", "class RAGVersionRegistry:") == -0.08
    assert _query_intent_bonus("Explain version registry", "def get_active_version(): pass\ndef set_active_version(): pass") == -0.08
    assert _query_intent_bonus("What is the weather?", "class TextChunker: pass") == 0.0
    assert _query_intent_bonus("chunking and version registry", "TextChunker RAGVersionRegistry") == -0.15
