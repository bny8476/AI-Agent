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
