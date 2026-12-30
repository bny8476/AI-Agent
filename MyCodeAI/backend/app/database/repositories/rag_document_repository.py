from typing import List, Optional, Tuple

from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.database.models import RAGDocument, User


class QuotaExceededError(Exception):
    """Raised when a user's RAG document count or total storage quota is exceeded."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class ConfirmedRollbackError(Exception):
    """Raised when metadata persistence fails before commit or with confirmed rollback."""


class AmbiguousCommitError(Exception):
    """Raised when database commit fails with an uncertain transaction outcome."""


class RAGDocumentRepository:
    """Repository for persistent user-scoped RAG document metadata."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        document_id: str,
        user_id: str,
        filename: str,
        file_ext: str,
        size_bytes: int,
        version_id: Optional[str],
        chunks_indexed: int,
    ) -> RAGDocument:
        doc = RAGDocument(
            document_id=document_id,
            user_id=user_id,
            filename=filename,
            file_ext=file_ext,
            size_bytes=size_bytes,
            version_id=version_id,
            chunks_indexed=chunks_indexed,
        )
        self._db.add(doc)
        self._db.commit()
        self._db.refresh(doc)
        return doc

    def update(
        self,
        *,
        document_id: str,
        user_id: str,
        filename: Optional[str] = None,
        file_ext: Optional[str] = None,
        size_bytes: Optional[int] = None,
        version_id: Optional[str] = None,
        chunks_indexed: Optional[int] = None,
    ) -> Optional[RAGDocument]:
        doc = self.get_by_id(document_id, user_id=user_id)
        if doc is None:
            return None
        if filename is not None:
            doc.filename = filename
        if file_ext is not None:
            doc.file_ext = file_ext
        if size_bytes is not None:
            doc.size_bytes = size_bytes
        if version_id is not None:
            doc.version_id = version_id
        if chunks_indexed is not None:
            doc.chunks_indexed = chunks_indexed
        self._db.commit()
        self._db.refresh(doc)
        return doc

    def get_by_id(self, document_id: str, *, user_id: str) -> Optional[RAGDocument]:
        return (
            self._db.query(RAGDocument)
            .filter(RAGDocument.document_id == document_id, RAGDocument.user_id == user_id)
            .first()
        )

    def list_by_user(self, user_id: str) -> List[RAGDocument]:
        return (
            self._db.query(RAGDocument)
            .filter(RAGDocument.user_id == user_id)
            .order_by(RAGDocument.created_at.desc())
            .all()
        )

    def delete(self, document_id: str, *, user_id: str) -> bool:
        doc = self.get_by_id(document_id, user_id=user_id)
        if doc is None:
            return False
        self._db.delete(doc)
        self._db.commit()
        return True

    def get_user_usage(self, user_id: str) -> Tuple[int, int]:
        """Return (document_count, total_bytes) for a user using SQL aggregation."""
        count, total_bytes = (
            self._db.query(
                func.count(RAGDocument.document_id),
                func.coalesce(func.sum(RAGDocument.size_bytes), 0),
            )
            .filter(RAGDocument.user_id == user_id)
            .one()
        )
        return int(count or 0), int(total_bytes or 0)

    def create_with_quota(
        self,
        *,
        document_id: str,
        user_id: str,
        filename: str,
        file_ext: str,
        size_bytes: int,
        version_id: Optional[str],
        chunks_indexed: int,
        max_documents: int,
        max_total_bytes: int,
    ) -> RAGDocument:
        """Atomically verify per-user quotas under a dialect-appropriate lock and insert metadata."""
        try:
            dialect = self._db.bind.dialect.name if self._db.bind is not None else ""
            if dialect == "sqlite":
                if self._db.in_transaction():
                    self._db.rollback()
                self._db.execute(text("BEGIN IMMEDIATE"))
            else:
                self._db.query(User.user_id).filter(User.user_id == user_id).with_for_update().first()

            count, total_bytes = self.get_user_usage(user_id)
            if count + 1 > max_documents:
                self._db.rollback()
                raise QuotaExceededError(
                    f"Document quota exceeded (maximum {max_documents} documents per user)."
                )
            if total_bytes + size_bytes > max_total_bytes:
                self._db.rollback()
                raise QuotaExceededError(
                    f"Storage quota exceeded (maximum {max_total_bytes} bytes per user)."
                )

            doc = RAGDocument(
                document_id=document_id,
                user_id=user_id,
                filename=filename,
                file_ext=file_ext,
                size_bytes=size_bytes,
                version_id=version_id,
                chunks_indexed=chunks_indexed,
            )
            self._db.add(doc)
        except QuotaExceededError:
            raise
        except Exception as exc:
            self._db.rollback()
            raise ConfirmedRollbackError("Database error before commit.") from exc

        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise ConfirmedRollbackError("Database integrity error during commit.") from exc
        except Exception as exc:
            raise AmbiguousCommitError("Database commit outcome is uncertain.") from exc

        self._db.refresh(doc)
        return doc
