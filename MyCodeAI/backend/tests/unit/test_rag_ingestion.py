from types import SimpleNamespace
from typing import List

import pytest

from backend.app.projects.manager import ProjectNotFoundError
from backend.app.rag.chunking import TextChunker
from backend.app.rag.embeddings import EmbeddingClient, EmbeddingUnavailableError
from backend.app.rag.ingestion import IngestionError, RAGIngestionService
from backend.app.rag.loaders import CodeLoader, DocumentLoader
from backend.app.rag.vector_store import (
    CODE_COLLECTION,
    DOCUMENTS_COLLECTION,
    ChromaVectorStore,
    VectorStoreError,
)


class _FakeEmbeddingClient(EmbeddingClient):
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def embed_text(self, text: str) -> List[float]:
        return (await self.embed_texts([text]))[0]

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        if self.fail:
            raise EmbeddingUnavailableError("Ollama offline")
        return [[float(len(t)), 1.0, 0.5] for t in texts]


@pytest.mark.asyncio
async def test_ingest_document_replaces_old_version_safely(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    svc = RAGIngestionService(
        embedding_client=_FakeEmbeddingClient(),
        vector_store=store,
        document_loader=DocumentLoader(chunker=TextChunker(chunk_size=30, chunk_overlap=5)),
    )

    r1 = await svc.ingest_document(
        b"First version with enough text to produce multiple chunks.",
        filename="doc.txt",
        document_id="doc-1",
        user_id="u1",
    )
    assert r1.chunks_indexed >= 2
    assert r1.chunks_deleted == 0
    ids_v1 = store.list_ids(DOCUMENTS_COLLECTION, user_id="u1", document_id="doc-1")
    assert all(r1.version_id in i for i in ids_v1)

    # Re-ingest with shorter content -> old version removed, new version active
    r2 = await svc.ingest_document(
        b"Short v2.",
        filename="doc.txt",
        document_id="doc-1",
        user_id="u1",
    )
    assert r2.version_id != r1.version_id
    assert r2.chunks_indexed == 1
    assert r2.chunks_deleted == r1.chunks_indexed
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1


@pytest.mark.asyncio
async def test_ingest_project_code_and_deleted_files(tmp_path) -> None:
    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def b():\n    return 2\n", encoding="utf-8")

    class _FakePM:
        def get_project(self, project_id: str, owner_id: str):
            if owner_id != "u1":
                raise ProjectNotFoundError("Not found")
            return SimpleNamespace(project_id=project_id, owner_id=owner_id, workspace_path=str(tmp_path))

    store = ChromaVectorStore(tmp_path / "chroma")
    svc = RAGIngestionService(
        embedding_client=_FakeEmbeddingClient(),
        vector_store=store,
        code_loader=CodeLoader(project_manager=_FakePM()),
    )

    r1 = await svc.ingest_project("proj-1", user_id="u1")
    assert r1.chunks_indexed == 2
    assert store.count_records(CODE_COLLECTION, user_id="u1") == 2

    # Delete b.py and re-index -> only a.py remains
    (tmp_path / "b.py").unlink()
    r2 = await svc.ingest_project("proj-1", user_id="u1")
    assert r2.chunks_indexed == 1
    assert r2.chunks_deleted == 2
    assert store.count_records(CODE_COLLECTION, user_id="u1") == 1

    with pytest.raises(ProjectNotFoundError):
        await svc.ingest_project("proj-1", user_id="u2")

    svc.delete_project(user_id="u1", project_id="proj-1")
    assert store.count_records(CODE_COLLECTION, user_id="u1") == 0


@pytest.mark.asyncio
async def test_embedding_and_upsert_failures_preserve_previous_index(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    emb = _FakeEmbeddingClient()
    svc = RAGIngestionService(embedding_client=emb, vector_store=store)

    await svc.ingest_document(b"Original content", filename="a.txt", document_id="d1", user_id="u1")
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1

    # Embedding failure preserves v1
    emb.fail = True
    with pytest.raises(IngestionError):
        await svc.ingest_document(b"New content", filename="a.txt", document_id="d1", user_id="u1")
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1

    # Upsert failure preserves v1
    emb.fail = False
    orig_upsert = store.upsert_records

    def _failing_upsert(*args, **kwargs):
        raise VectorStoreError("disk full")

    store.upsert_records = _failing_upsert  # type: ignore[method-assign]
    with pytest.raises(IngestionError):
        await svc.ingest_document(b"New content", filename="a.txt", document_id="d1", user_id="u1")
    store.upsert_records = orig_upsert  # type: ignore[method-assign]
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1


@pytest.mark.asyncio
async def test_stale_cleanup_failure_reported_explicitly(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    svc = RAGIngestionService(embedding_client=_FakeEmbeddingClient(), vector_store=store)
    await svc.ingest_document(b"v1", filename="a.txt", document_id="d1", user_id="u1")

    def _fail_delete(*args, **kwargs):
        raise VectorStoreError("delete failed")

    store.delete_by_ids = _fail_delete  # type: ignore[method-assign]
    res = await svc.ingest_document(b"v2", filename="a.txt", document_id="d1", user_id="u1")
    assert res.stale_cleanup_failed is True
    assert res.cleanup_error is not None
