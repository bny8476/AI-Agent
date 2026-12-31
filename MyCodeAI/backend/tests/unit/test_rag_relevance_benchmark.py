from typing import Sequence
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.app.rag.retrieval import RAGRetrievalService
from backend.app.rag.vector_store import VectorSearchHit


def recall_at_k(retrieved_ids: Sequence[str], expected_ids: set[str], k: int) -> float:
    if not expected_ids or k <= 0:
        return 0.0
    top = set(retrieved_ids[:k])
    return len(top & expected_ids) / len(expected_ids)


def reciprocal_rank(retrieved_ids: Sequence[str], expected_ids: set[str]) -> float:
    for rank, item_id in enumerate(retrieved_ids, start=1):
        if item_id in expected_ids:
            return 1.0 / rank
    return 0.0


def _make_service(
    doc_hits_by_query: dict[str, list[VectorSearchHit]],
    code_hits_by_query: dict[str, list[VectorSearchHit]],
    *,
    session_factory=None,
) -> RAGRetrievalService:
    embeddings = MagicMock()
    embeddings.embed_text = AsyncMock(side_effect=lambda q: [float(len(q)), 0.1, 0.2])

    store = MagicMock()

    def _query_similar(collection_name, query_embedding, **kwargs):
        q_len = int(query_embedding[0])
        if collection_name == "rag_documents":
            for q, hits in doc_hits_by_query.items():
                if len(q) == q_len:
                    return hits[: kwargs.get("top_k", 5)]
            return []
        for q, hits in code_hits_by_query.items():
            if len(q) == q_len:
                return hits[: kwargs.get("top_k", 5)]
        return []

    store.query_similar = MagicMock(side_effect=_query_similar)

    registry = MagicMock()
    registry.get_active_versions_for_collection = MagicMock(return_value={"doc-1": "v1"})
    registry.get_active_version = MagicMock(return_value="v1")

    if session_factory is None:
        fake_db = MagicMock()
        row = MagicMock(document_id="doc-1", version_id="v1")
        fake_db.query.return_value.filter.return_value.all.return_value = [row]
        fake_db.query.return_value.filter.return_value.filter.return_value.all.return_value = [row]
        session_factory = lambda: fake_db  # noqa: E731

    return RAGRetrievalService(
        embedding_client=embeddings,
        vector_store=store,
        version_registry=registry,
        top_k=5,
        max_distance=0.72,
        max_context_chars=4000,
        session_factory=session_factory,
    )


@pytest.mark.asyncio
async def test_rag_relevance_benchmark_six_queries_and_metrics() -> None:
    doc_queries = {
        "Find authentication and authorization documentation.": (
            {"doc-auth"},
            [
                VectorSearchHit(id="doc-auth", text="JWT auth and require_admin.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "auth.md", "chunk_index": 0}, distance=0.18),
                VectorSearchHit(id="doc-far", text="Unrelated notes.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "other.md", "chunk_index": 0}, distance=0.91),
            ],
        ),
        "Find API router registration documentation.": (
            {"doc-routing"},
            [
                VectorSearchHit(id="doc-routing", text="Routers are mounted in main.py.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "routing.md", "chunk_index": 0}, distance=0.22),
            ],
        ),
        "Find configuration settings documentation.": (
            {"doc-config"},
            [
                VectorSearchHit(id="doc-config", text="Settings are loaded via Pydantic.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "config.md", "chunk_index": 0}, distance=0.25),
            ],
        ),
    }
    code_queries = {
        "Find the substantive authentication implementation.": (
            {"code-auth"},
            [
                VectorSearchHit(id="code-init-stub", text="def __init__(self): pass", metadata={"file_path": "auth.py", "chunk_index": 0}, distance=0.28),
                VectorSearchHit(id="code-auth", text="def verify_jwt(token):\n    payload = decode(token)\n    return payload\n", metadata={"file_path": "auth.py", "chunk_index": 1}, distance=0.29),
            ],
        ),
        "Find where an API router is registered.": (
            {"code-routing"},
            [
                VectorSearchHit(id="code-routing", text="app.include_router(admin_router)", metadata={"file_path": "main.py", "chunk_index": 0}, distance=0.20),
                VectorSearchHit(id="code-def", text="def admin_router_helper(): pass", metadata={"file_path": "admin.py", "chunk_index": 0}, distance=0.21),
            ],
        ),
        "Find the configuration implementation or declaration.": (
            {"code-config"},
            [
                VectorSearchHit(id="code-config", text="class Settings(BaseSettings):\n    rag_top_k: int = 5\n    rag_max_distance: float = 0.72\n", metadata={"file_path": "settings.py", "chunk_index": 0}, distance=0.24),
            ],
        ),
    }

    svc = _make_service(
        {q: v[1] for q, v in doc_queries.items()},
        {q: v[1] for q, v in code_queries.items()},
    )

    doc_rrs: list[float] = []
    for q, (expected, _) in doc_queries.items():
        chunks = await svc.retrieve_documents(q, user_id="u1", top_k=5)
        ids = [c.id for c in chunks]
        assert "doc-far" not in ids
        assert recall_at_k(ids, expected, 5) == 1.0
        doc_rrs.append(reciprocal_rank(ids, expected))

    code_rrs: list[float] = []
    for q, (expected, _) in code_queries.items():
        chunks = await svc.retrieve_code(q, user_id="u1", project_id="p1", top_k=5)
        ids = [c.id for c in chunks]
        assert recall_at_k(ids, expected, 5) == 1.0
        code_rrs.append(reciprocal_rank(ids, expected))

    assert sum(doc_rrs) / len(doc_rrs) == 1.0
    assert sum(code_rrs) / len(code_rrs) >= 0.5


@pytest.mark.asyncio
async def test_rag_relevance_empty_and_duplicate_metrics() -> None:
    svc = _make_service({}, {})
    empty_chunks = await svc.retrieve_documents("nonexistent query", user_id="u1", top_k=5)
    assert empty_chunks == []
    assert recall_at_k([], {"doc-auth"}, 5) == 0.0
    assert reciprocal_rank([], {"doc-auth"}) == 0.0


@pytest.mark.asyncio
async def test_rag_deduplication_documents_and_code_preserves_top_k_diversity() -> None:
    doc_q = "Find duplicate document handling."
    code_q = "Find duplicate code handling."
    svc = _make_service(
        {
            doc_q: [
                VectorSearchHit(id="dup-1", text="Same   text\r\nhere.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "a.md", "chunk_index": 0}, distance=0.10),
                VectorSearchHit(id="dup-2", text="Same text\nhere.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "b.md", "chunk_index": 0}, distance=0.15),
                VectorSearchHit(id="uniq-1", text="Unique relevant fact.", metadata={"document_id": "doc-1", "version_id": "v1", "filename": "c.md", "chunk_index": 0}, distance=0.20),
            ],
        },
        {
            code_q: [
                VectorSearchHit(id="c-dup-1", text="def f():\r\n    return 1", metadata={"file_path": "a.py", "chunk_index": 0}, distance=0.10),
                VectorSearchHit(id="c-dup-2", text="def f():\n    return 1", metadata={"file_path": "b.py", "chunk_index": 0}, distance=0.12),
                VectorSearchHit(id="c-case", text="def F():\n    return 1", metadata={"file_path": "c.py", "chunk_index": 0}, distance=0.14),
                VectorSearchHit(id="c-indent", text="def f():\n        return 1", metadata={"file_path": "d.py", "chunk_index": 0}, distance=0.16),
                VectorSearchHit(id="c-comment", text="def f():\n    return 1  # note", metadata={"file_path": "e.py", "chunk_index": 0}, distance=0.18),
            ],
        },
    )

    doc_res = await svc.retrieve_documents(doc_q, user_id="u1", top_k=2)
    assert [c.id for c in doc_res] == ["dup-1", "uniq-1"]

    code_res = await svc.retrieve_code(code_q, user_id="u1", project_id="p1", top_k=5)
    assert [c.id for c in code_res] == ["c-dup-1", "c-case", "c-indent", "c-comment"]


def test_deduplicate_chunks_all_duplicate_empty_whitespace_and_mixed() -> None:
    from backend.app.rag.retrieval import RetrievedChunk, _deduplicate_chunks

    # All-duplicate documents -> 1 representative with original text & metadata
    doc_dups = [
        RetrievedChunk(id="d1", text="Hello   world\r\n", metadata={"src": "1"}, distance=0.1, source_type="document"),
        RetrievedChunk(id="d2", text="Hello world\n", metadata={"src": "2"}, distance=0.2, source_type="document"),
    ]
    res_doc = _deduplicate_chunks(doc_dups)
    assert [c.id for c in res_doc] == ["d1"]
    assert res_doc[0].text == "Hello   world\r\n"
    assert res_doc[0].metadata == {"src": "1"}

    # All-duplicate code -> 1 representative with original text & metadata
    code_dups = [
        RetrievedChunk(id="c1", text="x = 1\r\n", metadata={"file": "a.py"}, distance=0.1, source_type="code"),
        RetrievedChunk(id="c2", text="x = 1\n", metadata={"file": "b.py"}, distance=0.2, source_type="code"),
    ]
    res_code = _deduplicate_chunks(code_dups)
    assert [c.id for c in res_code] == ["c1"]
    assert res_code[0].text == "x = 1\r\n"
    assert res_code[0].metadata == {"file": "a.py"}

    # Empty & whitespace-only: document collapses to "", code preserves spaces/tabs
    doc_ws = [
        RetrievedChunk(id="e1", text="", metadata={}, distance=0.1, source_type="document"),
        RetrievedChunk(id="e2", text="   \t\r\n  ", metadata={}, distance=0.2, source_type="document"),
        RetrievedChunk(id="u1", text="fact", metadata={}, distance=0.3, source_type="document"),
    ]
    assert [c.id for c in _deduplicate_chunks(doc_ws)][:2] == ["e1", "u1"]
    assert [c.id for c in _deduplicate_chunks(doc_ws)][:1] == ["e1"]

    code_ws = [
        RetrievedChunk(id="ce1", text="", metadata={}, distance=0.1, source_type="code"),
        RetrievedChunk(id="ce2", text="  ", metadata={}, distance=0.2, source_type="code"),
        RetrievedChunk(id="ce3", text="\t", metadata={}, distance=0.3, source_type="code"),
    ]
    assert [c.id for c in _deduplicate_chunks(code_ws)] == ["ce1", "ce2", "ce3"]


@pytest.mark.asyncio
async def test_retrieve_documents_rejects_registry_only_orphans_and_db_errors(tmp_path) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base, RAGDocument
    from backend.app.rag.retrieval import RetrievalError

    engine = create_engine(f"sqlite:///{(tmp_path / 'ret_db.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = SessionLocal()
    try:
        db.add(
            RAGDocument(
                document_id="doc-valid",
                user_id="u1",
                filename="valid.md",
                file_ext=".md",
                size_bytes=10,
                version_id="v1",
                chunks_indexed=1,
            )
        )
        db.commit()
    finally:
        db.close()

    q = "Find valid and orphan docs."
    svc = _make_service(
        {
            q: [
                VectorSearchHit(id="c-valid", text="Valid fact", metadata={"document_id": "doc-valid", "version_id": "v1"}, distance=0.1),
                VectorSearchHit(id="c-orphan", text="Orphan fact", metadata={"document_id": "doc-orphan", "version_id": "v1"}, distance=0.1),
            ]
        },
        {},
        session_factory=SessionLocal,
    )
    svc._registry.get_active_versions_for_collection = MagicMock(
        return_value={"doc-valid": "v1", "doc-orphan": "v1"}
    )

    # Implicit retrieval excludes doc-orphan and keeps doc-valid
    res_imp = await svc.retrieve_documents(q, user_id="u1", top_k=5)
    assert [c.id for c in res_imp] == ["c-valid"]

    # Explicit retrieval rejects doc-orphan (missing DB row)
    res_exp_orphan = await svc.retrieve_documents(q, user_id="u1", document_id="doc-orphan", top_k=5)
    assert res_exp_orphan == []

    # Explicit retrieval rejects wrong user
    res_wrong_user = await svc.retrieve_documents(q, user_id="u2", document_id="doc-valid", top_k=5)
    assert res_wrong_user == []

    # Explicit retrieval rejects version mismatch
    svc._registry.get_active_version = MagicMock(return_value="v2")
    res_ver_mismatch = await svc.retrieve_documents(q, user_id="u1", document_id="doc-valid", top_k=5)
    assert res_ver_mismatch == []

    # DB failure fails closed with RetrievalError
    failing_db = MagicMock()
    failing_db.query.side_effect = RuntimeError("db down")
    svc._session_factory = lambda: failing_db
    with pytest.raises(RetrievalError):
        await svc.retrieve_documents(q, user_id="u1", top_k=5)

    engine.dispose()
