import logging
import uuid
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.api.dependencies import (
    get_project_manager,
    get_rag_ingestion_service,
    get_rag_retrieval_service,
)
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, get_db
from backend.app.database.models import RAGDocument, User
from backend.app.database.repositories.rag_document_repository import (
    AmbiguousCommitError,
    ConfirmedRollbackError,
    QuotaExceededError,
    RAGDocumentRepository,
)
from backend.app.models.rag import (
    CombinedSearchRequest,
    DocumentDeleteResponse,
    DocumentMetadataResponse,
    DocumentSearchRequest,
    DocumentUploadResponse,
    ProjectIndexResponse,
    ProjectSearchRequest,
    RAGSearchHit,
    RAGSearchResponse,
)
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.rag.embeddings import EmbeddingTimeoutError, EmbeddingUnavailableError
from backend.app.rag.ingestion import IngestionError, RAGIngestionService
from backend.app.rag.loaders import DOCUMENT_EXTENSIONS, LoaderValidationError
from backend.app.rag.retrieval import RAGRetrievalService, RetrievalError, RetrievedChunk
from backend.app.rag.vector_store import VectorStoreError
from backend.app.rag.version_registry import VersionRegistryError
from backend.app.security.path_validator import PathValidationError

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024

router = APIRouter(
    prefix="/api/rag",
    tags=["rag"],
    dependencies=[Depends(get_current_user)],
)


def _raise_for_rag_error(exc: Exception, *, default_detail: str) -> None:
    cause = exc.__cause__
    if isinstance(cause, (EmbeddingUnavailableError, EmbeddingTimeoutError)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Embedding service is currently unavailable.",
        ) from exc
    if isinstance(cause, LoaderValidationError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(cause),
        ) from exc
    if isinstance(cause, (VectorStoreError, VersionRegistryError)):
        logger.exception("RAG backend storage error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=default_detail,
        ) from exc
    if isinstance(exc, RetrievalError) and cause is None:
        msg = str(exc)
        if msg.startswith("Query must be") or msg.startswith("top_k must be"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=msg,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=default_detail,
        ) from exc
    logger.exception("Unexpected RAG service error: %s", exc)
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=default_detail,
    ) from exc


def _to_search_response(query: str, chunks: List[RetrievedChunk]) -> RAGSearchResponse:
    return RAGSearchResponse(
        query=query,
        total=len(chunks),
        results=[
            RAGSearchHit(
                id=chunk.id,
                text=chunk.text,
                metadata=chunk.metadata,
                distance=chunk.distance,
                source_type=chunk.source_type,  # type: ignore[arg-type]
            )
            for chunk in chunks
        ],
    )


@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    ingestion: RAGIngestionService = Depends(get_rag_ingestion_service),
) -> DocumentUploadResponse:
    safe_name = Path(file.filename or "").name.strip()
    if not safe_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid filename is required.",
        )
    ext = Path(safe_name).suffix.lower()
    if ext not in DOCUMENT_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported document type: '{ext or 'none'}'.",
        )

    settings = get_settings()
    max_upload_bytes = settings.rag_max_upload_bytes

    chunks_buf: List[bytes] = []
    total_bytes = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Document exceeds maximum allowed file size ({max_upload_bytes} bytes).",
            )
        chunks_buf.append(chunk)

    if total_bytes == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded document is empty.",
        )

    repo = RAGDocumentRepository(db)
    pre_count, pre_bytes = repo.get_user_usage(current_user.user_id)
    if pre_count + 1 > settings.rag_max_documents_per_user:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Document quota exceeded (maximum {settings.rag_max_documents_per_user} documents per user).",
        )
    if pre_bytes + total_bytes > settings.rag_max_total_bytes_per_user:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Storage quota exceeded (maximum {settings.rag_max_total_bytes_per_user} bytes per user).",
        )

    data = b"".join(chunks_buf)
    document_id = uuid.uuid4().hex

    try:
        result = await ingestion.ingest_document(
            data,
            filename=safe_name,
            document_id=document_id,
            user_id=current_user.user_id,
        )
    except IngestionError as exc:
        _raise_for_rag_error(exc, default_detail="Failed to index document.")

    try:
        repo.create_with_quota(
            document_id=document_id,
            user_id=current_user.user_id,
            filename=safe_name,
            file_ext=ext,
            size_bytes=total_bytes,
            version_id=result.version_id,
            chunks_indexed=result.chunks_indexed,
            max_documents=settings.rag_max_documents_per_user,
            max_total_bytes=settings.rag_max_total_bytes_per_user,
        )
    except QuotaExceededError as exc:
        logger.warning("Quota exceeded on commit for %s; rolling back index.", document_id)
        try:
            ingestion.delete_document(
                document_id=document_id,
                user_id=current_user.user_id,
            )
        except Exception:
            logger.exception("Rollback cleanup failed for quota-rejected document %s.", document_id)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=exc.detail,
        ) from exc
    except AmbiguousCommitError as exc:
        verified: bool | None = None
        fresh_db = SessionLocal()
        try:
            verified = (
                fresh_db.query(RAGDocument.document_id)
                .filter(RAGDocument.document_id == document_id)
                .first()
                is not None
            )
        except Exception:
            verified = None
        finally:
            fresh_db.close()

        logger.warning(
            "Ambiguous commit outcome for document_id=%s (fresh_db_exists=%s); preserving vectors.",
            document_id,
            verified,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to confirm document metadata persistence.",
        ) from exc
    except (ConfirmedRollbackError, Exception) as exc:
        logger.exception("Failed to save document metadata for %s; rolling back index.", document_id)
        try:
            ingestion.delete_document(
                document_id=document_id,
                user_id=current_user.user_id,
            )
        except Exception:
            logger.exception("Rollback cleanup failed for orphaned document index %s.", document_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save document metadata.",
        ) from exc

    return DocumentUploadResponse(
        document_id=document_id,
        filename=safe_name,
        file_ext=ext,
        size_bytes=total_bytes,
        version_id=result.version_id,
        chunks_indexed=result.chunks_indexed,
        stale_cleanup_failed=result.stale_cleanup_failed,
    )


@router.get("/documents", response_model=List[DocumentMetadataResponse])
async def list_documents(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[DocumentMetadataResponse]:
    docs = RAGDocumentRepository(db).list_by_user(current_user.user_id)
    return [
        DocumentMetadataResponse(
            document_id=doc.document_id,
            filename=doc.filename,
            file_ext=doc.file_ext,
            size_bytes=doc.size_bytes,
            version_id=doc.version_id,
            chunks_indexed=doc.chunks_indexed,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )
        for doc in docs
    ]


@router.delete("/documents/{document_id}", response_model=DocumentDeleteResponse)
async def delete_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    ingestion: RAGIngestionService = Depends(get_rag_ingestion_service),
) -> DocumentDeleteResponse:
    repo = RAGDocumentRepository(db)
    doc = repo.get_by_id(document_id, user_id=current_user.user_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    try:
        chunks_deleted = ingestion.delete_document(
            document_id=document_id,
            user_id=current_user.user_id,
        ) or 0
    except IngestionError as exc:
        _raise_for_rag_error(exc, default_detail="Failed to delete document index.")

    try:
        repo.delete(document_id, user_id=current_user.user_id)
    except Exception as exc:
        logger.exception("Failed to delete document metadata for %s.", document_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document metadata.",
        ) from exc

    return DocumentDeleteResponse(
        document_id=document_id,
        chunks_deleted=chunks_deleted,
    )


@router.post("/documents/search", response_model=RAGSearchResponse)
async def search_documents(
    request: DocumentSearchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    retrieval: RAGRetrievalService = Depends(get_rag_retrieval_service),
) -> RAGSearchResponse:
    if request.document_ids:
        repo = RAGDocumentRepository(db)
        for doc_id in request.document_ids:
            if repo.get_by_id(doc_id, user_id=current_user.user_id) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Document not found.",
                )

    try:
        if request.document_ids and len(request.document_ids) > 1:
            merged: List[RetrievedChunk] = []
            for doc_id in request.document_ids:
                merged.extend(
                    await retrieval.retrieve_documents(
                        query=request.query,
                        user_id=current_user.user_id,
                        document_id=doc_id,
                        top_k=request.top_k,
                    )
                )
            merged.sort(key=lambda c: c.distance)
            chunks = merged[: request.top_k] if request.top_k else merged
        else:
            doc_id = request.document_ids[0] if request.document_ids else None
            chunks = await retrieval.retrieve_documents(
                query=request.query,
                user_id=current_user.user_id,
                document_id=doc_id,
                top_k=request.top_k,
            )
    except RetrievalError as exc:
        _raise_for_rag_error(exc, default_detail="Failed to search documents.")

    return _to_search_response(request.query, chunks)


@router.post("/projects/{project_id}/index", response_model=ProjectIndexResponse)
async def index_project(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
    ingestion: RAGIngestionService = Depends(get_rag_ingestion_service),
) -> ProjectIndexResponse:
    try:
        manager.get_project(project_id, owner_id=current_user.user_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.") from exc

    try:
        result = await ingestion.ingest_project(
            project_id=project_id,
            user_id=current_user.user_id,
        )
    except IngestionError as exc:
        if isinstance(exc.__cause__, PathValidationError):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Project path validation failed.",
            ) from exc
        _raise_for_rag_error(exc, default_detail="Failed to index project.")

    return ProjectIndexResponse(
        project_id=project_id,
        version_id=result.version_id,
        chunks_indexed=result.chunks_indexed,
        chunks_deleted=result.chunks_deleted,
        stale_cleanup_failed=result.stale_cleanup_failed,
    )


@router.post("/projects/{project_id}/search", response_model=RAGSearchResponse)
async def search_project_code(
    project_id: str,
    request: ProjectSearchRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
    retrieval: RAGRetrievalService = Depends(get_rag_retrieval_service),
) -> RAGSearchResponse:
    try:
        manager.get_project(project_id, owner_id=current_user.user_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.") from exc

    try:
        chunks = await retrieval.retrieve_code(
            query=request.query,
            user_id=current_user.user_id,
            project_id=project_id,
            top_k=request.top_k,
        )
    except RetrievalError as exc:
        _raise_for_rag_error(exc, default_detail="Failed to search project code.")

    return _to_search_response(request.query, chunks)


@router.post("/search", response_model=RAGSearchResponse)
async def search_rag(
    request: CombinedSearchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    manager: ProjectManager = Depends(get_project_manager),
    retrieval: RAGRetrievalService = Depends(get_rag_retrieval_service),
) -> RAGSearchResponse:
    if request.document_ids:
        repo = RAGDocumentRepository(db)
        for doc_id in request.document_ids:
            if repo.get_by_id(doc_id, user_id=current_user.user_id) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Document not found.",
                )

    if request.project_id is not None:
        try:
            manager.get_project(request.project_id, owner_id=current_user.user_id)
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.") from exc

    try:
        doc_id = request.document_ids[0] if request.document_ids else None
        if request.mode == "documents":
            chunks = await retrieval.retrieve_documents(
                query=request.query,
                user_id=current_user.user_id,
                document_id=doc_id,
                top_k=request.top_k,
            )
        elif request.mode == "code":
            if not request.project_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="project_id is required when mode is 'code'.",
                )
            chunks = await retrieval.retrieve_code(
                query=request.query,
                user_id=current_user.user_id,
                project_id=request.project_id,
                top_k=request.top_k,
            )
        else:
            merged: List[RetrievedChunk] = []
            merged.extend(
                await retrieval.retrieve_documents(
                    query=request.query,
                    user_id=current_user.user_id,
                    document_id=doc_id,
                    top_k=request.top_k,
                )
            )
            if request.project_id:
                merged.extend(
                    await retrieval.retrieve_code(
                        query=request.query,
                        user_id=current_user.user_id,
                        project_id=request.project_id,
                        top_k=request.top_k,
                    )
                )
            merged.sort(key=lambda c: c.distance)
            chunks = merged[: request.top_k] if request.top_k else merged
    except RetrievalError as exc:
        _raise_for_rag_error(exc, default_detail="Failed to search RAG context.")

    return _to_search_response(request.query, chunks)
