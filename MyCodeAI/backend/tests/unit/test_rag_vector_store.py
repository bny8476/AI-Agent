import pytest

from backend.app.rag.vector_store import (
    CODE_COLLECTION,
    DOCUMENTS_COLLECTION,
    ChromaVectorStore,
    VectorRecord,
    VectorStoreValidationError,
)


def test_document_upsert_query_and_top_k(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    records = [
        VectorRecord(
            id="d1-0",
            text="FastAPI is a Python web framework.",
            embedding=[1.0, 0.0, 0.0],
            metadata={"document_id": "doc-1", "filename": "notes.txt", "chunk_index": 0},
        ),
        VectorRecord(
            id="d1-1",
            text="ChromaDB stores vector embeddings.",
            embedding=[0.0, 1.0, 0.0],
            metadata={"document_id": "doc-1", "filename": "notes.txt", "chunk_index": 1},
        ),
        VectorRecord(
            id="d1-2",
            text="Ollama runs local models.",
            embedding=[0.0, 0.0, 1.0],
            metadata={"document_id": "doc-1", "filename": "notes.txt", "chunk_index": 2},
        ),
    ]
    assert store.upsert_records(DOCUMENTS_COLLECTION, records, user_id="u1") == 3
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 3

    hits = store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0, 0.0], user_id="u1", top_k=2)
    assert len(hits) == 2
    assert hits[0].id == "d1-0"
    assert hits[0].metadata["user_id"] == "u1"


def test_cross_user_and_cross_project_isolation(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    store.upsert_records(
        DOCUMENTS_COLLECTION,
        [
            VectorRecord(
                id="u1-doc",
                text="User 1 secret doc",
                embedding=[1.0, 0.0],
                metadata={"document_id": "doc-1", "user_id": "spoofed-u2"},
            )
        ],
        user_id="u1",
    )
    store.upsert_records(
        CODE_COLLECTION,
        [
            VectorRecord(
                id="p1-code",
                text="def hello(): pass",
                embedding=[1.0, 0.0],
                metadata={"project_id": "proj-1", "file_path": "main.py"},
            ),
            VectorRecord(
                id="p2-code",
                text="def other(): pass",
                embedding=[1.0, 0.0],
                metadata={"project_id": "proj-2", "file_path": "other.py"},
            ),
        ],
        user_id="u1",
    )

    # User 2 sees nothing
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u2") == 0
    assert store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0], user_id="u2") == []

    # Project-scoped code query
    p1_hits = store.query_similar(CODE_COLLECTION, [1.0, 0.0], user_id="u1", project_id="proj-1")
    assert [h.id for h in p1_hits] == ["p1-code"]


def test_delete_by_document_and_project_and_idempotent_upsert(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")
    rec = VectorRecord(
        id="d1-0",
        text="v1",
        embedding=[1.0, 0.0],
        metadata={"document_id": "doc-1"},
    )
    store.upsert_records(DOCUMENTS_COLLECTION, [rec], user_id="u1")
    store.upsert_records(
        DOCUMENTS_COLLECTION,
        [VectorRecord(id="d1-0", text="v2", embedding=[1.0, 0.0], metadata={"document_id": "doc-1"})],
        user_id="u1",
    )
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1
    assert store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0], user_id="u1")[0].text == "v2"

    # Cross-user delete does nothing
    store.delete_by_document("u2", "doc-1")
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 1

    store.delete_by_document("u1", "doc-1")
    assert store.count_records(DOCUMENTS_COLLECTION, user_id="u1") == 0

    store.upsert_records(
        CODE_COLLECTION,
        [VectorRecord(id="c1", text="x = 1", embedding=[1.0, 0.0], metadata={"project_id": "p1"})],
        user_id="u1",
    )
    store.delete_by_project("u1", "p1")
    assert store.count_records(CODE_COLLECTION, user_id="u1") == 0


def test_validation_rejects_invalid_inputs(tmp_path) -> None:
    store = ChromaVectorStore(tmp_path / "chroma")

    with pytest.raises(VectorStoreValidationError):
        store.upsert_records("unknown_col", [], user_id="u1")

    with pytest.raises(VectorStoreValidationError):
        store.upsert_records(
            DOCUMENTS_COLLECTION,
            [VectorRecord(id="1", text="hi", embedding=[1.0, 0.0], metadata={})],
            user_id="u1",
        )

    with pytest.raises(VectorStoreValidationError):
        store.upsert_records(
            CODE_COLLECTION,
            [VectorRecord(id="1", text="hi", embedding=[float("nan"), 0.0], metadata={"project_id": "p1"})],
            user_id="u1",
        )

    with pytest.raises(VectorStoreValidationError):
        store.query_similar(CODE_COLLECTION, [1.0, 0.0], user_id="u1")

    # Empty collection returns []
    assert store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0], user_id="u1") == []



def test_server_mode_uses_get_collection_only(monkeypatch) -> None:
    from types import SimpleNamespace

    from backend.app.rag import vector_store as vs

    calls = {"get": [], "get_or_create": [], "create": []}

    class FakeHttpClient:
        def __init__(self, **kwargs):
            pass

        def get_collection(self, *, name: str):
            calls["get"].append(name)
            return SimpleNamespace(name=name)

        def get_or_create_collection(self, **kwargs):
            calls["get_or_create"].append(kwargs)
            raise AssertionError("get_or_create_collection must not be called in server mode")

        def create_collection(self, **kwargs):
            calls["create"].append(kwargs)
            raise AssertionError("create_collection must not be called in server mode")

    monkeypatch.setattr(
        vs,
        "get_settings",
        lambda: SimpleNamespace(
            chroma_mode="server",
            chroma_auth_token="tok",
            chroma_host="127.0.0.1",
            chroma_port=8000,
            chroma_ssl=False,
        ),
    )
    monkeypatch.setattr(vs.chromadb, "HttpClient", FakeHttpClient)

    store = vs.ChromaVectorStore()
    assert set(calls["get"]) == {DOCUMENTS_COLLECTION, CODE_COLLECTION}
    assert calls["get_or_create"] == []
    assert calls["create"] == []
    assert store._get_collection(DOCUMENTS_COLLECTION).name == DOCUMENTS_COLLECTION
    assert store._get_collection(CODE_COLLECTION).name == CODE_COLLECTION


@pytest.mark.parametrize("missing_name", [DOCUMENTS_COLLECTION, CODE_COLLECTION])
def test_server_mode_missing_collection_raises_without_creating(monkeypatch, missing_name: str) -> None:
    from types import SimpleNamespace

    from backend.app.rag import vector_store as vs

    class FakeHttpClient:
        def __init__(self, **kwargs):
            pass

        def get_collection(self, *, name: str):
            if name == missing_name:
                raise RuntimeError(f"Collection {name} does not exist")
            return SimpleNamespace(name=name)

        def get_or_create_collection(self, **kwargs):
            raise AssertionError("get_or_create_collection must not be called")

        def create_collection(self, **kwargs):
            raise AssertionError("create_collection must not be called")

    monkeypatch.setattr(
        vs,
        "get_settings",
        lambda: SimpleNamespace(
            chroma_mode="server",
            chroma_auth_token="",
            chroma_host="127.0.0.1",
            chroma_port=8000,
            chroma_ssl=False,
        ),
    )
    monkeypatch.setattr(vs.chromadb, "HttpClient", FakeHttpClient)

    with pytest.raises(vs.VectorStoreError, match="Failed to initialize vector store"):
        vs.ChromaVectorStore()



def test_query_similar_retries_transient_hnsw_error_and_succeeds(monkeypatch, caplog) -> None:
    import logging

    from backend.app.rag import vector_store as vs

    caplog.set_level(logging.WARNING)
    attempts = {"count": 0}

    class FakeCol:
        def count(self):
            return 1

        def get(self, **kwargs):
            return {"ids": ["id1"]}

        def query(self, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("Error creating hnsw segment reader: Nothing found on disk")
            return {
                "ids": [["id1"]],
                "documents": [["hello"]],
                "metadatas": [[{"user_id": "u1"}]],
                "distances": [[0.1]],
            }

    store = vs.ChromaVectorStore.__new__(vs.ChromaVectorStore)
    store._collections = {DOCUMENTS_COLLECTION: FakeCol()}
    monkeypatch.setattr(vs.time, "sleep", lambda _: None)

    hits = store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0], user_id="u1")
    assert len(hits) == 1
    assert attempts["count"] == 2
    assert any("Transient ChromaDB HNSW query error" in r.message for r in caplog.records)


def test_query_similar_raises_vector_store_error_after_max_retries(monkeypatch, caplog) -> None:
    import logging

    from backend.app.rag import vector_store as vs

    caplog.set_level(logging.WARNING)
    attempts = {"count": 0}

    class FakeCol:
        def count(self):
            return 1

        def get(self, **kwargs):
            return {"ids": ["id1"]}

        def query(self, **kwargs):
            attempts["count"] += 1
            raise RuntimeError("Error creating hnsw segment reader: Nothing found on disk")

    store = vs.ChromaVectorStore.__new__(vs.ChromaVectorStore)
    store._collections = {DOCUMENTS_COLLECTION: FakeCol()}
    monkeypatch.setattr(vs.time, "sleep", lambda _: None)

    with pytest.raises(vs.VectorStoreError, match="Failed to query vector store"):
        store.query_similar(DOCUMENTS_COLLECTION, [1.0, 0.0], user_id="u1")
    assert attempts["count"] == 3
    assert sum("Transient ChromaDB HNSW query error" in r.message for r in caplog.records) == 2
