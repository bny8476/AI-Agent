from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.app.api.routes import rag as rag_routes
from backend.app.database.models import User
from backend.app.database.repositories.rag_document_repository import (
    AmbiguousCommitError,
    ConfirmedRollbackError,
    QuotaExceededError,
    RAGDocumentRepository,
)


def _make_upload(name: str = "doc.txt", content: bytes = b"hello world") -> UploadFile:
    up = MagicMock(spec=UploadFile)
    up.filename = name
    up.read = AsyncMock(side_effect=[content, b""])
    return up


def test_create_with_quota_classifies_precommit_and_integrity_as_confirmed_rollback() -> None:
    db = MagicMock()
    db.bind.dialect.name = "postgresql"
    repo = RAGDocumentRepository(db)

    db.query.side_effect = RuntimeError("pre-commit error")
    with pytest.raises(ConfirmedRollbackError):
        repo.create_with_quota(
            document_id="d1",
            user_id="u1",
            filename="a.txt",
            file_ext=".txt",
            size_bytes=10,
            version_id="v1",
            chunks_indexed=1,
            max_documents=5,
            max_total_bytes=100,
        )
    db.rollback.assert_called()

    db2 = MagicMock()
    db2.bind.dialect.name = "postgresql"
    repo2 = RAGDocumentRepository(db2)
    repo2.get_user_usage = MagicMock(return_value=(0, 0))
    db2.commit.side_effect = IntegrityError("stmt", {}, Exception("dup"))
    with pytest.raises(ConfirmedRollbackError):
        repo2.create_with_quota(
            document_id="d1",
            user_id="u1",
            filename="a.txt",
            file_ext=".txt",
            size_bytes=10,
            version_id="v1",
            chunks_indexed=1,
            max_documents=5,
            max_total_bytes=100,
        )
    db2.rollback.assert_called()


def test_create_with_quota_classifies_commit_operational_error_as_ambiguous() -> None:
    db = MagicMock()
    db.bind.dialect.name = "postgresql"
    repo = RAGDocumentRepository(db)
    repo.get_user_usage = MagicMock(return_value=(0, 0))
    db.commit.side_effect = OperationalError("stmt", {}, Exception("conn lost"))

    with pytest.raises(AmbiguousCommitError):
        repo.create_with_quota(
            document_id="d1",
            user_id="u1",
            filename="a.txt",
            file_ext=".txt",
            size_bytes=10,
            version_id="v1",
            chunks_indexed=1,
            max_documents=5,
            max_total_bytes=100,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("fresh_result", [("doc-1",), None, RuntimeError("db down")])
async def test_upload_document_preserves_vectors_on_ambiguous_commit(
    monkeypatch: pytest.MonkeyPatch, fresh_result
) -> None:
    user = User(user_id="u1", username="alice", password_hash="x", is_active=True)
    ingestion = MagicMock()
    ingestion.ingest_document = AsyncMock(return_value=MagicMock(version_id="v1", chunks_indexed=1))
    ingestion.delete_document = MagicMock()

    monkeypatch.setattr(RAGDocumentRepository, "get_user_usage", MagicMock(return_value=(0, 0)))
    monkeypatch.setattr(
        RAGDocumentRepository,
        "create_with_quota",
        MagicMock(side_effect=AmbiguousCommitError("uncertain")),
    )

    fresh_db = MagicMock()
    if isinstance(fresh_result, Exception):
        fresh_db.query.side_effect = fresh_result
    else:
        fresh_db.query.return_value.filter.return_value.first.return_value = fresh_result
    monkeypatch.setattr(rag_routes, "SessionLocal", MagicMock(return_value=fresh_db))

    with pytest.raises(HTTPException) as exc_info:
        await rag_routes.upload_document(
            file=_make_upload(),
            current_user=user,
            db=MagicMock(),
            ingestion=ingestion,
        )
    assert exc_info.value.status_code == 500
    ingestion.delete_document.assert_not_called()
    fresh_db.close.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc,expected_status",
    [
        (QuotaExceededError("quota"), 429),
        (ConfirmedRollbackError("rollback"), 500),
    ],
)
async def test_upload_document_compensates_on_confirmed_rollback_or_quota(
    monkeypatch: pytest.MonkeyPatch, exc: Exception, expected_status: int
) -> None:
    user = User(user_id="u1", username="alice", password_hash="x", is_active=True)
    ingestion = MagicMock()
    ingestion.ingest_document = AsyncMock(return_value=MagicMock(version_id="v1", chunks_indexed=1))
    ingestion.delete_document = MagicMock()

    monkeypatch.setattr(RAGDocumentRepository, "get_user_usage", MagicMock(return_value=(0, 0)))
    monkeypatch.setattr(RAGDocumentRepository, "create_with_quota", MagicMock(side_effect=exc))

    with pytest.raises(HTTPException) as exc_info:
        await rag_routes.upload_document(
            file=_make_upload(),
            current_user=user,
            db=MagicMock(),
            ingestion=ingestion,
        )
    assert exc_info.value.status_code == expected_status
    ingestion.delete_document.assert_called_once()
