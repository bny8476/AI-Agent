from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.connection import configure_sqlite_pragmas
from backend.app.database.models import Base
from backend.app.database.repositories.rag_document_repository import (
    QuotaExceededError,
    RAGDocumentRepository,
)


@pytest.fixture
def file_db_session_factory(tmp_path: Path):
    db_path = tmp_path / "quota_test.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    configure_sqlite_pragmas(engine)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    try:
        yield SessionLocal
    finally:
        engine.dispose()


def test_create_with_quota_exact_boundaries_and_rejection(file_db_session_factory) -> None:
    db = file_db_session_factory()
    try:
        repo = RAGDocumentRepository(db)
        # Exact document-count and byte-limit boundary (max_documents=2, max_total_bytes=100)
        repo.create_with_quota(
            document_id="d1",
            user_id="u1",
            filename="a.txt",
            file_ext=".txt",
            size_bytes=60,
            version_id="v1",
            chunks_indexed=1,
            max_documents=2,
            max_total_bytes=100,
        )
        repo.create_with_quota(
            document_id="d2",
            user_id="u1",
            filename="b.txt",
            file_ext=".txt",
            size_bytes=40,
            version_id="v1",
            chunks_indexed=1,
            max_documents=2,
            max_total_bytes=100,
        )
        assert repo.get_user_usage("u1") == (2, 100)

        # Next document rejected (document count)
        with pytest.raises(QuotaExceededError, match="Document quota exceeded"):
            repo.create_with_quota(
                document_id="d3",
                user_id="u1",
                filename="c.txt",
                file_ext=".txt",
                size_bytes=1,
                version_id="v1",
                chunks_indexed=1,
                max_documents=2,
                max_total_bytes=100,
            )

        # User B is unaffected
        repo.create_with_quota(
            document_id="d4",
            user_id="u2",
            filename="d.txt",
            file_ext=".txt",
            size_bytes=100,
            version_id="v1",
            chunks_indexed=1,
            max_documents=2,
            max_total_bytes=100,
        )
        assert repo.get_user_usage("u2") == (1, 100)

        # Deletion frees quota for User A
        assert repo.delete("d2", user_id="u1") is True
        assert repo.get_user_usage("u1") == (1, 60)

        # 1 byte over aggregate limit rejected
        with pytest.raises(QuotaExceededError, match="Storage quota exceeded"):
            repo.create_with_quota(
                document_id="d5",
                user_id="u1",
                filename="e.txt",
                file_ext=".txt",
                size_bytes=41,
                version_id="v1",
                chunks_indexed=1,
                max_documents=2,
                max_total_bytes=100,
            )
    finally:
        db.close()


def test_concurrent_create_with_quota_only_one_succeeds(file_db_session_factory) -> None:
    def _attempt(doc_id: str) -> str:
        db = file_db_session_factory()
        try:
            repo = RAGDocumentRepository(db)
            repo.create_with_quota(
                document_id=doc_id,
                user_id="race-user",
                filename=f"{doc_id}.txt",
                file_ext=".txt",
                size_bytes=60,
                version_id="v1",
                chunks_indexed=1,
                max_documents=1,
                max_total_bytes=100,
            )
            return "ok"
        except QuotaExceededError:
            return "quota"
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_attempt, ["race-1", "race-2"]))

    assert sorted(results) == ["ok", "quota"]
    db = file_db_session_factory()
    try:
        assert RAGDocumentRepository(db).get_user_usage("race-user") == (1, 60)
    finally:
        db.close()


def test_existing_over_quota_user_cannot_add_new_document(file_db_session_factory) -> None:
    db = file_db_session_factory()
    try:
        repo = RAGDocumentRepository(db)
        repo.create(
            document_id="legacy-1",
            user_id="legacy-user",
            filename="big.txt",
            file_ext=".txt",
            size_bytes=500,
            version_id="v1",
            chunks_indexed=5,
        )
        with pytest.raises(QuotaExceededError):
            repo.create_with_quota(
                document_id="legacy-2",
                user_id="legacy-user",
                filename="small.txt",
                file_ext=".txt",
                size_bytes=10,
                version_id="v1",
                chunks_indexed=1,
                max_documents=5,
                max_total_bytes=100,
            )
    finally:
        db.close()
