import re
from typing import Dict, List, Tuple

TOPIC_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "frontend": ("react", "typescript", "vite", "tailwind", "frontend", "aiprompt"),
    "database": ("sqlite", "sqlalchemy", "database", "sessionlocal", "init_db"),
    "embeddings": ("embedding", "embeddings", "all-minilm", "ollamaembeddingclient", "/api/embed"),
    "vector_store": ("chromadb", "chroma", "vector store", "vector database", "chromavectorstore", "cosine", "similarity search"),
    "ingestion": ("ingestion", "ingest", "chunking", "chunker", "loader", "loaders", "active-version", "active version", "version registry", "ragversionregistry"),
    "retrieval": ("retrieval", "retrieve", "ragretrievalservice"),
    "chat_api": ("chat api", "/api/chat", "chatagent", "rag_used", "chatgpt integration"),
    "auth_security": ("authentication", "auth", "jwt", "token", "ownership", "permissions", "authorization", "pathvalidator"),
}

# Cohesive groups (max 3 subqueries) mapping topic buckets to focused subqueries
_SUBQUERY_GROUPS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (
        ("ingestion",),
        "Document and code ingestion, loading, chunking, and active-version management.",
    ),
    (
        ("embeddings", "vector_store"),
        "Ollama embeddings and ChromaDB vector storage, persistence, and similarity search.",
    ),
    (
        ("retrieval", "chat_api"),
        "Code RAG retrieval, filtering, ranking, Chat API integration, and ChatAgent context.",
    ),
    (
        ("auth_security",),
        "User authentication, JWT token validation, project ownership, and API authorization.",
    ),
    (
        ("frontend",),
        "Frontend React, TypeScript, Vite architecture, and UI integration.",
    ),
    (
        ("database",),
        "SQLite database engine configuration, SQLAlchemy models, and initialization.",
    ),
)


def _matches_term(text: str, term: str) -> bool:
    if " " in term or "/" in term or "-" in term:
        return term in text
    return re.search(rf"\b{re.escape(term)}\b", text) is not None


def detect_topics(query: str) -> List[str]:
    """Return distinct technical topic buckets matched in the query."""
    if not query or not query.strip():
        return []
    q = query.lower()
    matched: List[str] = []
    for bucket, terms in TOPIC_KEYWORDS.items():
        if any(_matches_term(q, term) for term in terms):
            matched.append(bucket)
    return matched


_INGESTION_G1 = (
    "codeloader",
    "file loading",
    "source loading",
    "textchunker",
    "chunking",
    "splitting",
    "recursivecharactertextsplitter",
)
_INGESTION_G2 = (
    "embeddings",
    "embedding generation",
    "ollamaembeddingclient",
    "chromadb",
    "chromavectorstore",
    "vector storage",
)
_INGESTION_G3 = (
    "ragingestionservice",
    "ingestion orchestration",
    "ragversionregistry",
    "active version",
    "active-version",
    "active index version",
    "version registry",
    "version management",
)


def decompose_query(query: str) -> List[str]:
    """Return [query] for single-topic/unknown queries, or up to 3 cohesive subqueries."""
    q = (query or "").lower()
    if (
        any(_matches_term(q, t) for t in _INGESTION_G1)
        and any(_matches_term(q, t) for t in _INGESTION_G2)
        and any(_matches_term(q, t) for t in _INGESTION_G3)
    ):
        return [
            "CodeLoader project file loading and TextChunker source code splitting.",
            "OllamaEmbeddingClient embedding generation and ChromaVectorStore vector storage.",
            "RAGIngestionService ingestion orchestration and RAGVersionRegistry get_active_version set_active_version active version management.",
        ]

    topics = detect_topics(query)
    if len(topics) <= 1:
        return [query]

    topic_set = set(topics)
    subqueries: List[str] = []
    for group_buckets, subquery_text in _SUBQUERY_GROUPS:
        if any(b in topic_set for b in group_buckets):
            subqueries.append(subquery_text)
            if len(subqueries) == 3:
                break
    return subqueries if len(subqueries) > 1 else [query]
