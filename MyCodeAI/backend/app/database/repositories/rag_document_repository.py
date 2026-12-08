from typing import List, Optional

from sqlalchemy.orm import Session

from backend.app.database.models import RAGDocument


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
