"""Unit tests for Phase 2.3.1 RAG orphan reconciliation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.connection import Base
from backend.app.database.models import RAGDocument, User
from backend.app.rag import reconcile
from backend.app.rag.vector_store import (
    CODE_COLLECTION,
    DOCUMENTS_COLLECTION,
    ChromaVectorStore,
    VectorRecord,
)


def _setup_isolated(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    vs = ChromaVectorStore(persist_dir=tmp_path / "chroma")

    db = Session()
    try:
        db.add(User(user_id="u1", username="u1", password_hash="x", role="user", is_active=True))
        db.add(User(user_id="u2", username="u2", password_hash="x", role="user", is_active=True))
        db.commit()
    finally:
        db.close()
    return Session, vs


def test_reconcile_cases_abcd_pagination_dry_run_and_apply(tmp_path: Path) -> None:
    Session, vs = _setup_isolated(tmp_path)

    # DB has: doc_ok (2 chunks), doc_missing (1 chunk), doc_incomplete (2 expected, 1 actual)
    db = Session()
    try:
        db.add(RAGDocument(document_id="doc_ok", user_id="u1", filename="ok.pdf", file_ext=".pdf", size_bytes=10, version_id="v1", chunks_indexed=2))
        db.add(RAGDocument(document_id="doc_missing", user_id="u1", filename="m.pdf", file_ext=".pdf", size_bytes=10, version_id="v1", chunks_indexed=1))
        db.add(RAGDocument(document_id="doc_inc", user_id="u2", filename="i.pdf", file_ext=".pdf", size_bytes=10, version_id="v1", chunks_indexed=2))
        db.commit()
    finally:
        db.close()

    # Chroma has: doc_ok (2), doc_inc (1), doc_orphan_u1 (1), doc_code (untouched)
    vs.upsert_records(
        DOCUMENTS_COLLECTION,
        [
            VectorRecord(id="c1", text="a", embedding=[0.1, 0.2], metadata={"document_id": "doc_ok"}),
            VectorRecord(id="c2", text="b", embedding=[0.1, 0.2], metadata={"document_id": "doc_ok"}),
            VectorRecord(id="o1", text="orphan", embedding=[0.1, 0.2], metadata={"document_id": "doc_orphan"}),
        ],
        user_id="u1",
    )
    vs.upsert_records(
        DOCUMENTS_COLLECTION,
        [VectorRecord(id="i1", text="inc", embedding=[0.1, 0.2], metadata={"document_id": "doc_inc"})],
        user_id="u2",
    )
    vs.upsert_records(
        CODE_COLLECTION,
        [VectorRecord(id="code1", text="code", embedding=[0.1, 0.2], metadata={"project_id": "p1"})],
        user_id="u1",
    )

    # Ambiguous metadata record (no document_id)
    vs._collections[DOCUMENTS_COLLECTION].upsert(
        ids=["amb1"],
        embeddings=[[0.1, 0.2]],
        documents=["ambiguous"],
        metadatas=[{"user_id": "u1"}],
    )

    # Dry-run with small batch_size=2 to exercise pagination
    dry = reconcile.reconcile_rag_documents(
        session_factory=Session, vector_store=vs, apply=False, batch_size=2
    )
    assert dry["dry_run"] is True
    assert len(dry["orphan_vectors"]) == 1
    assert dry["orphan_vectors"][0]["document_id"] == "doc_orphan"
    assert len(dry["missing_vectors"]) == 1
    assert dry["missing_vectors"][0]["document_id"] == "doc_missing"
    assert len(dry["incomplete_indexing"]) == 1
    assert dry["incomplete_indexing"][0]["document_id"] == "doc_inc"
    assert dry["ambiguous_records"] == 1
    assert dry["deleted_documents"] == 0

    # Apply deletes only Case A orphan; preserves doc_ok, doc_inc, amb1, and rag_code
    applied = reconcile.reconcile_rag_documents(
        session_factory=Session, vector_store=vs, apply=True, batch_size=2, min_age_minutes=0
    )
    assert applied["dry_run"] is False
    assert applied["deleted_documents"] == 1

    # Idempotent second apply
    applied2 = reconcile.reconcile_rag_documents(
        session_factory=Session, vector_store=vs, apply=True, batch_size=2
    )
    assert applied2["orphan_vectors"] == []
    assert applied2["deleted_documents"] == 0
    assert vs._collections[CODE_COLLECTION].get(where={"user_id": "u1"})["ids"] == ["code1"]


def test_reconcile_concurrent_upload_protection(tmp_path: Path) -> None:
    Session, vs = _setup_isolated(tmp_path)
    vs.upsert_records(
        DOCUMENTS_COLLECTION,
        [VectorRecord(id="o1", text="x", embedding=[0.1, 0.2], metadata={"document_id": "doc_race"})],
        user_id="u1",
    )

    call_count = 0

    def racing_session_factory():
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            # Simulate concurrent upload committing doc_race before delete
            db = Session()
            try:
                db.add(RAGDocument(document_id="doc_race", user_id="u1", filename="r.pdf", file_ext=".pdf", size_bytes=10, version_id="v1", chunks_indexed=1))
                db.commit()
            finally:
                db.close()
        return Session()

    res = reconcile.reconcile_rag_documents(
        session_factory=racing_session_factory, vector_store=vs, apply=True, min_age_minutes=0
    )
    assert res["deleted_documents"] == 0
    assert res["skipped_concurrent"] == 1
    assert vs._collections[DOCUMENTS_COLLECTION].get(where={"user_id": "u1"})["ids"] == ["o1"]


def test_reconcile_failure_paths_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Session, vs = _setup_isolated(tmp_path)

    # Incomplete scan (ids/metadatas mismatch) prevents deletion
    bad_col = MagicMock()
    bad_col.get.return_value = {"ids": ["1", "2"], "metadatas": [{}]}
    vs_bad = MagicMock()
    vs_bad._collections = {DOCUMENTS_COLLECTION: bad_col}
    with pytest.raises(RuntimeError, match="Incomplete ChromaDB scan"):
        reconcile.reconcile_rag_documents(session_factory=Session, vector_store=vs_bad, apply=True)

    # DB unavailable -> CLI returns 1
    def broken_session():
        raise RuntimeError("db down")

    monkeypatch.setattr(reconcile, "SessionLocal", broken_session)
    assert reconcile.main([]) == 1
