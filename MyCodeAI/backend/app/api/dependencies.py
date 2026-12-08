from functools import lru_cache

from fastapi import Depends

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


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider:
    """Provide the configured LLMProvider instance."""
    return create_llm_provider(settings)


@lru_cache
def get_project_manager() -> ProjectManager:
    """Provide the singleton ProjectManager instance."""
    settings = get_settings()
    return ProjectManager(allowed_roots=settings.approved_root_list)


@lru_cache
def get_embedding_client() -> EmbeddingClient:
    """Provide the singleton EmbeddingClient instance."""
    settings = get_settings()
    return OllamaEmbeddingClient(
        base_url=settings.rag_embedding_base_url,
        model=settings.rag_embedding_model,
        timeout_seconds=settings.rag_embedding_timeout_seconds,
        batch_size=settings.rag_embedding_batch_size,
    )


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
