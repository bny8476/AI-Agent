import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from backend.app.rag.embeddings import EmbeddingClient, EmbeddingError
from backend.app.rag.loaders import CodeLoader, DocumentLoader, LoadedSegment, LoaderError
from backend.app.rag.vector_store import (
    CODE_COLLECTION,
    DOCUMENTS_COLLECTION,
    VectorRecord,
    VectorStore,
    VectorStoreError,
)
from backend.app.rag.version_registry import RAGVersionRegistry, VersionRegistryError


class IngestionError(Exception):
    """Raised when document or code ingestion fails."""


@dataclass(frozen=True)
class IngestionResult:
    collection: str
    target_id: str
    version_id: str
    chunks_indexed: int
    chunks_deleted: int
    stale_cleanup_failed: bool = False
    cleanup_error: Optional[str] = None


class RAGIngestionService:
    """Shared RAG ingestion pipeline for documents and project source code."""

    def __init__(
        self,
        *,
        embedding_client: EmbeddingClient,
        vector_store: VectorStore,
        document_loader: Optional[DocumentLoader] = None,
        code_loader: Optional[CodeLoader] = None,
        version_registry: Optional[RAGVersionRegistry] = None,
    ) -> None:
        self._embeddings = embedding_client
        self._store = vector_store
        self._doc_loader = document_loader or DocumentLoader()
        self._code_loader = code_loader or CodeLoader()
        self._registry = version_registry or RAGVersionRegistry()

    async def _stage_and_replace(
        self,
        *,
        collection: str,
        target_id: str,
        user_id: str,
        segments: List[LoadedSegment],
        old_ids: List[str],
    ) -> IngestionResult:
        version_id = uuid.uuid4().hex[:12]
        if not segments:
            raise IngestionError("No indexable content found.")

        texts = [seg.text for seg in segments]
        try:
            vectors = await self._embeddings.embed_texts(texts)
        except EmbeddingError as exc:
            raise IngestionError(f"Embedding generation failed: {exc}") from exc

        new_ids: List[str] = []
        records: List[VectorRecord] = []
        for idx, (seg, vec) in enumerate(zip(segments, vectors)):
            chunk_id = f"{user_id}:{target_id}:{version_id}:{idx}"
            meta = dict(seg.metadata)
            meta["version_id"] = version_id
            meta.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            new_ids.append(chunk_id)
            records.append(VectorRecord(id=chunk_id, text=seg.text, embedding=vec, metadata=meta))

        try:
            indexed = self._store.upsert_records(collection, records, user_id=user_id)
        except VectorStoreError as exc:
            try:
                self._store.delete_by_ids(collection, new_ids, user_id=user_id)
            except VectorStoreError:
                pass
            raise IngestionError(f"Vector storage failed: {exc}") from exc

        try:
            self._registry.set_active_version(
                user_id=user_id,
                collection=collection,
                target_id=target_id,
                version_id=version_id,
            )
        except VersionRegistryError as exc:
            try:
                self._store.delete_by_ids(collection, new_ids, user_id=user_id)
            except VectorStoreError:
                pass
            raise IngestionError(f"Active-version registry update failed: {exc}") from exc

        chunks_deleted = 0
        stale_cleanup_failed = False
        cleanup_error: Optional[str] = None
        if old_ids:
            try:
                self._store.delete_by_ids(collection, old_ids, user_id=user_id)
                chunks_deleted = len(old_ids)
            except VectorStoreError as exc:
                stale_cleanup_failed = True
                cleanup_error = str(exc)

        return IngestionResult(
            collection=collection,
            target_id=target_id,
            version_id=version_id,
            chunks_indexed=indexed,
            chunks_deleted=chunks_deleted,
            stale_cleanup_failed=stale_cleanup_failed,
            cleanup_error=cleanup_error,
        )

    async def ingest_document(
        self,
        data: bytes,
        *,
        filename: str,
        document_id: str,
        user_id: str,
    ) -> IngestionResult:
        try:
            segments = self._doc_loader.load_bytes(data, filename=filename, document_id=document_id)
        except LoaderError as exc:
            raise IngestionError(str(exc)) from exc

        old_ids = self._store.list_ids(
            DOCUMENTS_COLLECTION, user_id=user_id, document_id=document_id
        )
        return await self._stage_and_replace(
            collection=DOCUMENTS_COLLECTION,
            target_id=document_id,
            user_id=user_id,
            segments=segments,
            old_ids=old_ids,
        )

    async def ingest_project(
        self,
        project_id: str,
        *,
        user_id: str,
    ) -> IngestionResult:
        segments = self._code_loader.load_project(project_id, owner_id=user_id)
        old_ids = self._store.list_ids(
            CODE_COLLECTION, user_id=user_id, project_id=project_id
        )
        return await self._stage_and_replace(
            collection=CODE_COLLECTION,
            target_id=project_id,
            user_id=user_id,
            segments=segments,
            old_ids=old_ids,
        )

    def delete_document(self, *, user_id: str, document_id: str) -> int:
        ids = self._store.list_ids(
            DOCUMENTS_COLLECTION, user_id=user_id, document_id=document_id
        )
        self._store.delete_by_document(user_id=user_id, document_id=document_id)
        self._registry.delete_active_version(
            user_id=user_id, collection=DOCUMENTS_COLLECTION, target_id=document_id
        )
        return len(ids)

    def delete_project(self, *, user_id: str, project_id: str) -> int:
        ids = self._store.list_ids(
            CODE_COLLECTION, user_id=user_id, project_id=project_id
        )
        self._store.delete_by_project(user_id=user_id, project_id=project_id)
        self._registry.delete_active_version(
            user_id=user_id, collection=CODE_COLLECTION, target_id=project_id
        )
        return len(ids)
