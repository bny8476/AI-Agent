"""Unit tests for Phase 8.6.4.2 ChromaVectorStore client-server support."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from backend.app.config.settings import Settings
from backend.app.rag import vector_store
from backend.app.rag.vector_store import (
    ALLOWED_COLLECTIONS,
    ChromaVectorStore,
    VectorStoreValidationError,
)


def _make_fake_client() -> tuple[MagicMock, list[tuple[str, dict[str, Any]]]]:
    created: list[tuple[str, dict[str, Any]]] = []
    client = MagicMock()

    def fake_get_or_create(name: str, metadata: dict[str, Any]) -> MagicMock:
        created.append((name, metadata))
        col = MagicMock()
        col.count.return_value = 0
        return col

    def fake_get(name: str) -> MagicMock:
        created.append((name, {}))
        col = MagicMock()
        col.count.return_value = 0
        return col

    client.get_or_create_collection.side_effect = fake_get_or_create
    client.get_collection.side_effect = fake_get
    return client, created


def test_embedded_mode_uses_persistent_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_client, created = _make_fake_client()
    calls: list[str] = []

    def fake_persistent(path: str) -> MagicMock:
        calls.append(path)
        return fake_client

    monkeypatch.setattr(vector_store.chromadb, "PersistentClient", fake_persistent)
    monkeypatch.setattr(
        vector_store.chromadb,
        "HttpClient",
        lambda **kw: pytest.fail("HttpClient must not be called in embedded mode"),
    )
    s = Settings(
        deployment_mode="local",
        allow_insecure_dev_jwt=True,
        chroma_mode="embedded",
        rag_chroma_dir=str(tmp_path / "chroma_embedded"),
        _env_file=None,
    )
    monkeypatch.setattr(vector_store, "get_settings", lambda: s)

    store = ChromaVectorStore()
    assert calls == [str(tmp_path / "chroma_embedded")]
    assert store._client is fake_client
    assert {name for name, _ in created} == ALLOWED_COLLECTIONS
    assert all(meta == {"hnsw:space": "cosine"} for _, meta in created)


def test_server_mode_uses_http_client_with_and_without_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client, created = _make_fake_client()
    http_calls: list[dict[str, Any]] = []

    def fake_http(**kwargs: Any) -> MagicMock:
        http_calls.append(kwargs)
        return fake_client

    monkeypatch.setattr(vector_store.chromadb, "HttpClient", fake_http)
    monkeypatch.setattr(
        vector_store.chromadb,
        "PersistentClient",
        lambda **kw: pytest.fail("PersistentClient must not be called in server mode"),
    )

    # With auth token
    s_auth = Settings(
        deployment_mode="production_multi",
        jwt_secret="a" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        chroma_host="chroma.internal",
        chroma_port=8443,
        chroma_ssl=True,
        chroma_auth_token="  my-secret-token  ",
        _env_file=None,
    )
    monkeypatch.setattr(vector_store, "get_settings", lambda: s_auth)
    ChromaVectorStore()
    assert http_calls[-1] == {
        "host": "chroma.internal",
        "port": 8443,
        "ssl": True,
        "headers": {"Authorization": "Bearer my-secret-token"},
    }
    assert {name for name, _ in created} == ALLOWED_COLLECTIONS

    # Empty auth token omits headers
    s_empty = Settings(
        deployment_mode="production_single",
        jwt_secret="a" * 32,
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        chroma_host="chroma.local",
        chroma_port=8000,
        chroma_ssl=False,
        chroma_auth_token="",
        _env_file=None,
    )
    monkeypatch.setattr(vector_store, "get_settings", lambda: s_empty)
    ChromaVectorStore()
    assert http_calls[-1]["headers"] is None

    # Whitespace-only auth token omits headers
    s_ws = Settings(
        deployment_mode="production_single",
        jwt_secret="a" * 32,
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        chroma_host="chroma.local",
        chroma_port=8000,
        chroma_ssl=False,
        chroma_auth_token="   ",
        _env_file=None,
    )
    monkeypatch.setattr(vector_store, "get_settings", lambda: s_ws)
    ChromaVectorStore()
    assert http_calls[-1]["headers"] is None


def test_explicit_persist_dir_overrides_server_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_client, _ = _make_fake_client()
    calls: list[str] = []

    monkeypatch.setattr(
        vector_store.chromadb,
        "PersistentClient",
        lambda path: (calls.append(path), fake_client)[1],
    )
    monkeypatch.setattr(
        vector_store.chromadb,
        "HttpClient",
        lambda **kw: pytest.fail("HttpClient must not be called when persist_dir is explicit"),
    )
    s_server = Settings(
        deployment_mode="production_multi",
        jwt_secret="a" * 32,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        chroma_host="chroma.internal",
        _env_file=None,
    )
    monkeypatch.setattr(vector_store, "get_settings", lambda: s_server)

    explicit = tmp_path / "explicit_chroma"
    store = ChromaVectorStore(persist_dir=explicit)
    assert calls == [str(explicit)]
    assert store._client is fake_client

    with pytest.raises(VectorStoreValidationError):
        store.query_similar("rag_documents", [0.1, 0.2], user_id="")
