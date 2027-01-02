import logging
import math
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import chromadb

from backend.app.config.settings import get_settings

DOCUMENTS_COLLECTION = "rag_documents"
CODE_COLLECTION = "rag_code"
ALLOWED_COLLECTIONS = {DOCUMENTS_COLLECTION, CODE_COLLECTION}


logger = logging.getLogger(__name__)

_CHROMA_TRANSIENT_HNSW_ERRORS = ("nothing found on disk", "hnsw segment reader")


def _is_transient_hnsw_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in _CHROMA_TRANSIENT_HNSW_ERRORS)


class VectorStoreError(Exception):
    """Base error for vector store operations."""


class VectorStoreValidationError(VectorStoreError):
    """Raised when vector store inputs or ownership identifiers are invalid."""


@dataclass(frozen=True)
class VectorRecord:
    id: str
    text: str
    embedding: List[float]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorSearchHit:
    id: str
    text: str
    metadata: Dict[str, Any]
    distance: float


def _validate_non_empty_str(value: Optional[str], field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VectorStoreValidationError(f"'{field_name}' must be a non-empty string.")
    return value.strip()


def _validate_vector(vec: List[float], expected_dim: Optional[int] = None) -> List[float]:
    if not isinstance(vec, list) or len(vec) == 0:
        raise VectorStoreValidationError("Embedding vector must be a non-empty list.")
    cleaned: List[float] = []
    for val in vec:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise VectorStoreValidationError("Embedding vector must contain only numeric values.")
        fval = float(val)
        if not math.isfinite(fval):
            raise VectorStoreValidationError("Embedding vector must contain only finite values.")
        cleaned.append(fval)
    if expected_dim is not None and len(cleaned) != expected_dim:
        raise VectorStoreValidationError(
            f"Inconsistent embedding dimensions: expected {expected_dim}, got {len(cleaned)}."
        )
    return cleaned


class VectorStore(ABC):
    """Provider-independent vector store interface."""

    @abstractmethod
    def upsert_records(
        self,
        collection_name: str,
        records: List[VectorRecord],
        *,
        user_id: str,
    ) -> int:
        """Upsert records into a collection scoped to user_id."""

    @abstractmethod
    def query_similar(
        self,
        collection_name: str,
        query_embedding: List[float],
        *,
        user_id: str,
        top_k: int = 3,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
        version_id: Optional[str] = None,
    ) -> List[VectorSearchHit]:
        """Query similar vectors strictly filtered by user_id."""

    @abstractmethod
    def delete_by_document(self, user_id: str, document_id: str) -> None:
        """Delete all chunks for a user's document."""

    @abstractmethod
    def delete_by_project(self, user_id: str, project_id: str) -> None:
        """Delete all chunks for a user's project."""

    @abstractmethod
    def count_records(self, collection_name: str, *, user_id: str) -> int:
        """Count records belonging to user_id in a collection."""

    @abstractmethod
    def list_ids(
        self,
        collection_name: str,
        *,
        user_id: str,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
    ) -> List[str]:
        """List record IDs scoped to user_id and optional document_id/project_id."""

    @abstractmethod
    def delete_by_ids(
        self,
        collection_name: str,
        ids: List[str],
        *,
        user_id: str,
    ) -> None:
        """Delete specific record IDs owned by user_id."""


class ChromaVectorStore(VectorStore):
    """Persistent ChromaDB vector store with strict user/project isolation."""

    def __init__(self, persist_dir: str | Path | None = None) -> None:
        try:
            is_server_mode = False
            if persist_dir is not None:
                self._persist_dir = Path(persist_dir)
                self._persist_dir.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(path=str(self._persist_dir))
            else:
                settings = get_settings()
                if settings.chroma_mode == "server":
                    is_server_mode = True
                    token = settings.chroma_auth_token.strip()
                    headers = {"Authorization": f"Bearer {token}"} if token else None
                    self._client = chromadb.HttpClient(
                        host=settings.chroma_host,
                        port=settings.chroma_port,
                        ssl=settings.chroma_ssl,
                        headers=headers,
                    )
                else:
                    self._persist_dir = Path(settings.rag_chroma_dir)
                    self._persist_dir.mkdir(parents=True, exist_ok=True)
                    self._client = chromadb.PersistentClient(path=str(self._persist_dir))

            if is_server_mode:
                try:
                    self._collections = {
                        name: self._client.get_collection(name=name)
                        for name in ALLOWED_COLLECTIONS
                    }
                except Exception as exc:
                    raise VectorStoreError(
                        "Failed to initialize vector store: collection missing: run init_chroma"
                    ) from exc
            else:
                self._collections = {
                    name: self._client.get_or_create_collection(
                        name=name,
                        metadata={"hnsw:space": "cosine"},
                    )
                    for name in ALLOWED_COLLECTIONS
                }
        except VectorStoreError:
            raise
        except Exception as exc:
            raise VectorStoreError("Failed to initialize vector store.") from exc

    def _get_collection(self, collection_name: str):
        if collection_name not in ALLOWED_COLLECTIONS:
            raise VectorStoreValidationError(f"Unsupported collection: '{collection_name}'.")
        return self._collections[collection_name]

    def upsert_records(
        self,
        collection_name: str,
        records: List[VectorRecord],
        *,
        user_id: str,
    ) -> int:
        uid = _validate_non_empty_str(user_id, "user_id")
        col = self._get_collection(collection_name)
        if not records:
            return 0

        ids: List[str] = []
        texts: List[str] = []
        embeddings: List[List[float]] = []
        metadatas: List[Dict[str, Any]] = []
        expected_dim: Optional[int] = None

        for rec in records:
            rid = _validate_non_empty_str(rec.id, "id")
            text = _validate_non_empty_str(rec.text, "text")
            vec = _validate_vector(rec.embedding, expected_dim=expected_dim)
            expected_dim = len(vec)

            meta = dict(rec.metadata or {})
            meta["user_id"] = uid
            if collection_name == DOCUMENTS_COLLECTION:
                meta["document_id"] = _validate_non_empty_str(
                    meta.get("document_id"), "document_id"
                )
            elif collection_name == CODE_COLLECTION:
                meta["project_id"] = _validate_non_empty_str(
                    meta.get("project_id"), "project_id"
                )

            ids.append(rid)
            texts.append(text)
            embeddings.append(vec)
            metadatas.append(meta)

        try:
            col.upsert(ids=ids, documents=texts, embeddings=embeddings, metadatas=metadatas)
        except Exception as exc:
            raise VectorStoreError("Failed to upsert records into vector store.") from exc
        return len(ids)

    def query_similar(
        self,
        collection_name: str,
        query_embedding: List[float],
        *,
        user_id: str,
        top_k: int = 3,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
        version_id: Optional[str] = None,
    ) -> List[VectorSearchHit]:
        uid = _validate_non_empty_str(user_id, "user_id")
        col = self._get_collection(collection_name)
        if top_k <= 0:
            raise VectorStoreValidationError("'top_k' must be a positive integer.")
        q_vec = _validate_vector(query_embedding)

        filters: List[Dict[str, Any]] = [{"user_id": uid}]
        if collection_name == CODE_COLLECTION:
            pid = _validate_non_empty_str(project_id, "project_id")
            filters.append({"project_id": pid})
        elif document_id is not None:
            did = _validate_non_empty_str(document_id, "document_id")
            filters.append({"document_id": did})
        if version_id is not None:
            vid = _validate_non_empty_str(version_id, "version_id")
            filters.append({"version_id": vid})

        where: Dict[str, Any] = filters[0] if len(filters) == 1 else {"$and": filters}

        try:
            user_count = self.count_records(collection_name, user_id=uid)
            if user_count == 0:
                return []
            res = None
            max_attempts = max(1, int(os.getenv("CHROMA_QUERY_RETRIES", "5")))
            for attempt in range(max_attempts):
                try:
                    res = col.query(
                        query_embeddings=[q_vec],
                        n_results=min(top_k, user_count),
                        where=where,
                    )
                    break
                except Exception as exc:
                    if attempt < max_attempts - 1 and _is_transient_hnsw_error(exc):
                        delay = 0.15 * (2**attempt)
                        logger.warning(
                            "Transient ChromaDB HNSW query error on '%s' (attempt %d/%d, retry in %.2fs): %s",
                            collection_name,
                            attempt + 1,
                            max_attempts,
                            delay,
                            exc,
                        )
                        time.sleep(delay)
                        continue
                    if _is_transient_hnsw_error(exc):
                        pdir = getattr(self, "_persist_dir", None)
                        files_info = []
                        if pdir and os.path.isdir(str(pdir)):
                            for root, _dirs, fnames in os.walk(str(pdir)):
                                for fn in fnames:
                                    fp = os.path.join(root, fn)
                                    try:
                                        files_info.append(f"{os.path.relpath(fp, str(pdir))}:{os.path.getsize(fp)}")
                                    except OSError:
                                        pass
                        logger.warning(
                            "Final ChromaDB HNSW query failure on '%s' after %d attempts; persist_files=%s",
                            collection_name,
                            max_attempts,
                            files_info,
                        )
                    raise
        except VectorStoreError:
            raise
        except Exception as exc:
            raise VectorStoreError("Failed to query vector store.") from exc

        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        hits: List[VectorSearchHit] = []
        for rid, doc, meta, dist in zip(ids, docs, metas, dists):
            hits.append(
                VectorSearchHit(
                    id=str(rid),
                    text=str(doc or ""),
                    metadata=dict(meta or {}),
                    distance=float(dist),
                )
            )
        return hits

    def delete_by_document(self, user_id: str, document_id: str) -> None:
        uid = _validate_non_empty_str(user_id, "user_id")
        did = _validate_non_empty_str(document_id, "document_id")
        col = self._get_collection(DOCUMENTS_COLLECTION)
        try:
            col.delete(where={"$and": [{"user_id": uid}, {"document_id": did}]})
        except Exception as exc:
            raise VectorStoreError("Failed to delete document vectors.") from exc

    def delete_by_project(self, user_id: str, project_id: str) -> None:
        uid = _validate_non_empty_str(user_id, "user_id")
        pid = _validate_non_empty_str(project_id, "project_id")
        col = self._get_collection(CODE_COLLECTION)
        try:
            col.delete(where={"$and": [{"user_id": uid}, {"project_id": pid}]})
        except Exception as exc:
            raise VectorStoreError("Failed to delete project vectors.") from exc

    def count_records(self, collection_name: str, *, user_id: str) -> int:
        uid = _validate_non_empty_str(user_id, "user_id")
        col = self._get_collection(collection_name)
        try:
            res = col.get(where={"user_id": uid}, include=[])
            return len(res.get("ids") or [])
        except Exception as exc:
            raise VectorStoreError("Failed to count records in vector store.") from exc

    def list_ids(
        self,
        collection_name: str,
        *,
        user_id: str,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
    ) -> List[str]:
        uid = _validate_non_empty_str(user_id, "user_id")
        col = self._get_collection(collection_name)
        filters: List[Dict[str, Any]] = [{"user_id": uid}]
        if project_id is not None:
            filters.append({"project_id": _validate_non_empty_str(project_id, "project_id")})
        if document_id is not None:
            filters.append({"document_id": _validate_non_empty_str(document_id, "document_id")})
        where: Dict[str, Any] = filters[0] if len(filters) == 1 else {"$and": filters}
        try:
            res = col.get(where=where, include=[])
            return [str(i) for i in (res.get("ids") or [])]
        except Exception as exc:
            raise VectorStoreError("Failed to list record IDs in vector store.") from exc

    def delete_by_ids(
        self,
        collection_name: str,
        ids: List[str],
        *,
        user_id: str,
    ) -> None:
        uid = _validate_non_empty_str(user_id, "user_id")
        col = self._get_collection(collection_name)
        if not ids:
            return
        cleaned_ids = [_validate_non_empty_str(i, "id") for i in ids]
        try:
            col.delete(ids=cleaned_ids, where={"user_id": uid})
        except Exception as exc:
            raise VectorStoreError("Failed to delete records by ID.") from exc
