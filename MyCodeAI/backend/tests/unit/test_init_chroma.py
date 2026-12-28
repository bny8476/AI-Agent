"""Unit tests for backend/app/rag/init_chroma.py."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.app.rag import init_chroma
from backend.app.rag import vector_store as vs


def test_init_chroma_creates_both_collections_with_cosine_and_is_idempotent(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def get_or_create_collection(self, *, name: str, metadata: dict):
            calls.append((name, metadata))
            return SimpleNamespace(name=name)

    monkeypatch.setattr(
        init_chroma,
        "get_settings",
        lambda: SimpleNamespace(
            chroma_mode="server",
            chroma_auth_token="tok",
            chroma_host="127.0.0.1",
            chroma_port=8000,
            chroma_ssl=False,
        ),
    )
    monkeypatch.setattr(init_chroma.chromadb, "HttpClient", FakeClient)

    first = init_chroma.init_chroma_collections()
    second = init_chroma.init_chroma_collections()
    assert first == ["rag_code", "rag_documents"]
    assert second == ["rag_code", "rag_documents"]
    assert len(calls) == 4
    assert all(meta == {"hnsw:space": "cosine"} for _, meta in calls)


def test_vector_store_server_mode_missing_collection_gives_clear_message(monkeypatch) -> None:
    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def get_collection(self, *, name: str):
            raise RuntimeError(f"Missing {name}")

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
    monkeypatch.setattr(vs.chromadb, "HttpClient", FakeClient)

    with pytest.raises(vs.VectorStoreError, match="collection missing: run init_chroma"):
        vs.ChromaVectorStore()
