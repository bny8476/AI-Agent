from functools import lru_cache

from fastapi import Depends, Request

from backend.app.config.settings import Settings, get_settings
from backend.app.llm.base import LLMProvider
from backend.app.llm.provider import create_llm_provider
from backend.app.projects.manager import ProjectManager
from backend.app.rag.embeddings import EmbeddingClient, OllamaEmbeddingClient
from backend.app.rag.ingestion import RAGIngestionService
from backend.app.rag.loaders import CodeLoader, DocumentLoader
from backend.app.rag.retrieval import RAGRetrievalService
from backend.app.rag.vector_store import ChromaVectorStore, VectorStore
from backend.app.rag.version_registry import RAGVersionRegistry


def get_llm_provider(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> LLMProvider:
    """Provide the configured LLMProvider instance."""
    chat_client = getattr(request.app.state, "ollama_chat_client", None)
    return create_llm_provider(settings, http_client=chat_client)


@lru_cache
def get_project_manager() -> ProjectManager:
    """Provide the singleton ProjectManager instance."""
    settings = get_settings()
    return ProjectManager(allowed_roots=settings.approved_root_list)


def get_embedding_client(request: Request | None = None) -> EmbeddingClient:
    """Provide the EmbeddingClient instance."""
    settings = get_settings()
    embed_client = (
        getattr(request.app.state, "ollama_embed_client", None)
        if request is not None
        else None
    )
    embed_limiter = (
        getattr(request.app.state, "ollama_embed_limiter", None)
        if request is not None
        else None
    )
    return OllamaEmbeddingClient(
        base_url=settings.rag_embedding_base_url,
        model=settings.rag_embedding_model,
        timeout_seconds=settings.rag_embedding_timeout_seconds,
        batch_size=settings.rag_embedding_batch_size,
        http_client=embed_client,
        limiter=embed_limiter,
    )


get_embedding_client.cache_clear = lambda: None  # type: ignore[attr-defined]


@lru_cache
def get_vector_store() -> VectorStore:
    """Provide the singleton ChromaVectorStore instance."""
    settings = get_settings()
    return ChromaVectorStore(persist_dir=settings.rag_chroma_dir)


@lru_cache
def get_version_registry() -> RAGVersionRegistry:
    """Provide the singleton RAGVersionRegistry instance."""
    return RAGVersionRegistry()


@lru_cache
def get_rag_ingestion_service() -> RAGIngestionService:
    """Provide the singleton RAGIngestionService instance."""
    return RAGIngestionService(
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
        document_loader=DocumentLoader(),
        code_loader=CodeLoader(project_manager=get_project_manager()),
        version_registry=get_version_registry(),
    )


@lru_cache
def get_rag_retrieval_service() -> RAGRetrievalService:
    """Provide the singleton RAGRetrievalService instance."""
    settings = get_settings()
    return RAGRetrievalService(
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
        version_registry=get_version_registry(),
        top_k=settings.rag_top_k,
        max_distance=settings.rag_max_distance,
        max_context_chars=settings.rag_max_context_chars,
    )
