"""One-time ChromaDB collection initializer for server mode."""

from __future__ import annotations

import chromadb

from backend.app.config.settings import get_settings
from backend.app.rag.vector_store import ALLOWED_COLLECTIONS


def init_chroma_collections() -> list[str]:
    """Create the required ChromaDB collections if they do not exist."""
    settings = get_settings()
    if settings.chroma_mode == "server":
        token = settings.chroma_auth_token.strip()
        headers = {"Authorization": f"Bearer {token}"} if token else None
        client = chromadb.HttpClient(
            host=settings.chroma_host,
            port=settings.chroma_port,
            ssl=settings.chroma_ssl,
            headers=headers,
        )
    else:
        client = chromadb.PersistentClient(path=settings.rag_chroma_dir)

    created_or_verified: list[str] = []
    for name in sorted(ALLOWED_COLLECTIONS):
        client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )
        created_or_verified.append(name)
    return created_or_verified


if __name__ == "__main__":
    cols = init_chroma_collections()
    print("Initialized ChromaDB collections:", ", ".join(cols))
