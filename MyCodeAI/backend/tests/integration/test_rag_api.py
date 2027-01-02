from pathlib import Path
from typing import List
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.dependencies import (
    get_project_manager,
    get_rag_ingestion_service,
    get_rag_retrieval_service,
)
from backend.app.auth.dependencies import get_current_user
from backend.app.database.connection import Base, get_db
from backend.app.database.models import User
from backend.app.database.repositories.rag_document_repository import RAGDocumentRepository
from backend.app.main import app
from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager
from backend.app.rag.embeddings import (
    EmbeddingClient,
    EmbeddingTimeoutError,
    EmbeddingUnavailableError,
)
from backend.app.rag.ingestion import RAGIngestionService
from backend.app.rag.loaders import CodeLoader, DocumentLoader
from backend.app.rag.retrieval import RAGRetrievalService
from backend.app.rag.vector_store import ChromaVectorStore
from backend.app.rag.version_registry import RAGVersionRegistry


class FakeEmbeddingClient(EmbeddingClient):
    async def embed_text(self, text: str) -> List[float]:
        lower = text.lower()
        if "python" in lower or "fastapi" in lower:
            return [1.0, 0.0, 0.0]
        if "react" in lower or "frontend" in lower:
            return [0.0, 1.0, 0.0]
        return [0.0, 0.0, 1.0]

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        return [await self.embed_text(t) for t in texts]


@pytest.fixture()
def rag_test_env(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    user_a = User(user_id="user-a", username="alice", email="a@example.com", password_hash="x")
    user_b = User(user_id="user-b", username="bob", email="b@example.com", password_hash="x")
    active_user = {"user": user_a}

    workspace_root = tmp_path / "projects"
    workspace_root.mkdir()
    proj_dir = workspace_root / "demo_proj"
    proj_dir.mkdir()
    (proj_dir / "main.py").write_text("def hello_fastapi():\n    return 'fastapi'\n", encoding="utf-8")

    # ProjectManager uses SessionLocal internally unless we patch or use a temp DB;
    # here we create a ProjectManager and override its DB session or use a mock-free approach:
    # ProjectManager uses SessionLocal, so we only need it for get_project/list_files.
    # Actually ProjectManager uses SessionLocal from connection.py; let's create a clean stub/wrapper:
    projects_store = {}

    class TestProjectManager(ProjectManager):
        def create_project(self, payload: ProjectCreate, owner_id: str = "local-user"):
            from datetime import datetime, timezone

            from backend.app.models.project import ProjectResponse
            pid = f"proj-{len(projects_store) + 1}"
            now = datetime.now(timezone.utc)
            p = ProjectResponse(
                project_id=pid,
                name=payload.name,
                workspace_path=payload.workspace_path,
                branch=payload.branch or "main",
                created_at=now,
                updated_at=now,
            )
            projects_store[pid] = (owner_id, p)
            return p

        def get_project(self, project_id: str, owner_id: str = "local-user"):
            from backend.app.projects.manager import ProjectNotFoundError
            entry = projects_store.get(project_id)
            if entry is None or entry[0] != owner_id:
                raise ProjectNotFoundError("Project not found.")
            return entry[1]

    test_manager = TestProjectManager(allowed_roots=[str(workspace_root)])
    proj_a = test_manager.create_project(
        ProjectCreate(name="Demo", workspace_path=str(proj_dir)),
        owner_id="user-a",
    )

    vector_store = ChromaVectorStore(persist_dir=str(tmp_path / "chroma"))
    registry = RAGVersionRegistry(session_factory=TestingSessionLocal)
    embeddings = FakeEmbeddingClient()
    ingestion = RAGIngestionService(
        embedding_client=embeddings,
        vector_store=vector_store,
        document_loader=DocumentLoader(),
        code_loader=CodeLoader(project_manager=test_manager),
        version_registry=registry,
    )
    retrieval = RAGRetrievalService(
        embedding_client=embeddings,
        vector_store=vector_store,
        version_registry=registry,
        top_k=3,
        max_distance=0.65,
        max_context_chars=1200,
        session_factory=TestingSessionLocal,
    )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_current_user():
        return active_user["user"]

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_project_manager] = lambda: test_manager
    app.dependency_overrides[get_rag_ingestion_service] = lambda: ingestion
    app.dependency_overrides[get_rag_retrieval_service] = lambda: retrieval

    client = TestClient(app)
    yield {
        "client": client,
        "user_a": user_a,
        "user_b": user_b,
        "active_user": active_user,
        "project_a": proj_a,
        "vector_store": vector_store,
        "registry": registry,
        "ingestion": ingestion,
        "retrieval": retrieval,
        "session_factory": TestingSessionLocal,
    }
    app.dependency_overrides.clear()
    try:
        from chromadb.api.client import SharedSystemClient

        SharedSystemClient.clear_system_cache()
    except Exception:
        pass


def test_rag_endpoints_require_authentication(rag_test_env):
    app.dependency_overrides.pop(get_current_user, None)
    client: TestClient = rag_test_env["client"]
    assert client.get("/api/rag/documents").status_code == 401
    assert client.post("/api/rag/documents", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 401
    assert client.delete("/api/rag/documents/doc1").status_code == 401
    assert client.post("/api/rag/documents/search", json={"query": "hello"}).status_code == 401
    assert client.post("/api/rag/projects/p1/index").status_code == 401
    assert client.post("/api/rag/projects/p1/search", json={"query": "hello"}).status_code == 401
    assert client.post("/api/rag/search", json={"query": "hello"}).status_code == 401


def test_document_upload_list_search_delete_lifecycle(rag_test_env):
    client: TestClient = rag_test_env["client"]

    resp = client.post(
        "/api/rag/documents",
        files={"file": ("../../notes.txt", b"FastAPI is a modern Python web framework.", "text/plain")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["filename"] == "notes.txt"
    assert data["file_ext"] == ".txt"
    assert data["chunks_indexed"] >= 1
    doc_id = data["document_id"]

    list_resp = client.get("/api/rag/documents")
    assert list_resp.status_code == 200
    docs = list_resp.json()
    assert len(docs) == 1
    assert docs[0]["document_id"] == doc_id

    search_resp = client.post(
        "/api/rag/documents/search",
        json={"query": "Python FastAPI", "document_ids": [doc_id]},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] >= 1

    del_resp = client.delete(f"/api/rag/documents/{doc_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["document_id"] == doc_id
    assert del_resp.json()["chunks_deleted"] == data["chunks_indexed"]
    assert del_resp.json()["chunks_deleted"] >= 1
    assert rag_test_env["vector_store"].list_ids("rag_documents", user_id="user-a") == []
    assert client.get("/api/rag/documents").json() == []


def test_upload_validation_errors(rag_test_env):
    client: TestClient = rag_test_env["client"]

    # Unsupported extension
    r1 = client.post("/api/rag/documents", files={"file": ("evil.exe", b"mz", "application/octet-stream")})
    assert r1.status_code == 400

    # Empty file
    r2 = client.post("/api/rag/documents", files={"file": ("empty.txt", b"", "text/plain")})
    assert r2.status_code == 400

    # Oversized (> 5 MB)
    r3 = client.post("/api/rag/documents", files={"file": ("big.txt", b"a" * (5 * 1024 * 1024 + 1), "text/plain")})
    assert r3.status_code == 413

    # Malformed PDF
    r4 = client.post("/api/rag/documents", files={"file": ("bad.pdf", b"not a pdf", "application/pdf")})
    assert r4.status_code == 400

    # Malformed DOCX
    r5 = client.post("/api/rag/documents", files={"file": ("bad.docx", b"not a docx", "application/zip")})
    assert r5.status_code == 400


def test_cross_user_ownership_isolation(rag_test_env):
    client: TestClient = rag_test_env["client"]
    active_user = rag_test_env["active_user"]
    proj_a = rag_test_env["project_a"]

    # User A uploads a document
    up = client.post("/api/rag/documents", files={"file": ("secret.txt", b"Python secret", "text/plain")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    # Switch to User B
    active_user["user"] = rag_test_env["user_b"]
    assert client.get("/api/rag/documents").json() == []
    assert client.delete(f"/api/rag/documents/{doc_id}").status_code == 404
    assert client.post("/api/rag/documents/search", json={"query": "secret", "document_ids": [doc_id]}).status_code == 404
    assert client.post(f"/api/rag/projects/{proj_a.project_id}/index").status_code == 404
    assert client.post(f"/api/rag/projects/{proj_a.project_id}/search", json={"query": "fastapi"}).status_code == 404


def test_project_index_search_and_combined_search(rag_test_env):
    client: TestClient = rag_test_env["client"]
    proj_a = rag_test_env["project_a"]

    up = client.post("/api/rag/documents", files={"file": ("doc.md", b"Python FastAPI guide", "text/markdown")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    idx = client.post(f"/api/rag/projects/{proj_a.project_id}/index")
    assert idx.status_code == 200
    assert idx.json()["chunks_indexed"] >= 1

    code_search = client.post(
        f"/api/rag/projects/{proj_a.project_id}/search",
        json={"query": "fastapi"},
    )
    assert code_search.status_code == 200
    assert code_search.json()["total"] >= 1

    # Combined search: all, documents, code
    for mode in ("all", "documents", "code"):
        res = client.post(
            "/api/rag/search",
            json={
                "query": "Python FastAPI",
                "mode": mode,
                "document_ids": [doc_id],
                "project_id": proj_a.project_id,
            },
        )
        assert res.status_code == 200
        assert res.json()["total"] >= 1

    # mode="code" without project_id -> 400
    bad_code = client.post("/api/rag/search", json={"query": "fastapi", "mode": "code"})
    assert bad_code.status_code == 400


def test_service_failures_and_metadata_rollback(rag_test_env, monkeypatch):
    client: TestClient = rag_test_env["client"]

    # Seed one document so search does not short-circuit on empty active versions
    seed = client.post("/api/rag/documents", files={"file": ("seed.txt", b"Python seed", "text/plain")})
    assert seed.status_code == 201

    # 1. Ollama unavailable -> 503
    failing_embed = MagicMock(spec=EmbeddingClient)
    failing_embed.embed_texts = AsyncMock(side_effect=EmbeddingUnavailableError("down"))
    failing_embed.embed_text = AsyncMock(side_effect=EmbeddingUnavailableError("down"))
    rag_test_env["ingestion"]._embeddings = failing_embed
    rag_test_env["retrieval"]._embeddings = failing_embed

    r_unavail = client.post("/api/rag/documents", files={"file": ("a.txt", b"hello", "text/plain")})
    assert r_unavail.status_code == 503

    r_search_unavail = client.post("/api/rag/documents/search", json={"query": "hello"})
    assert r_search_unavail.status_code == 503

    # 2. Embedding timeout -> 503
    failing_embed.embed_texts = AsyncMock(side_effect=EmbeddingTimeoutError("timeout"))
    r_timeout = client.post("/api/rag/documents", files={"file": ("a.txt", b"hello", "text/plain")})
    assert r_timeout.status_code == 503

    # Restore working embeddings
    rag_test_env["ingestion"]._embeddings = FakeEmbeddingClient()
    rag_test_env["retrieval"]._embeddings = FakeEmbeddingClient()

    # 3. SQLite metadata creation failure after indexing -> rollback index & 500
    monkeypatch.setattr(RAGDocumentRepository, "create_with_quota", MagicMock(side_effect=RuntimeError("db fail")))
    r_db_fail = client.post("/api/rag/documents", files={"file": ("rollback.txt", b"Python rollback", "text/plain")})
    assert r_db_fail.status_code == 500
    assert len(rag_test_env["vector_store"].list_ids("rag_documents", user_id="user-a")) == 1


def test_deletion_count_isolation_and_empty_document(rag_test_env):
    client: TestClient = rag_test_env["client"]
    ingestion: RAGIngestionService = rag_test_env["ingestion"]
    proj_a = rag_test_env["project_a"]

    # User A uploads a document, User B uploads a document
    r_a = client.post("/api/rag/documents", files={"file": ("a.txt", b"Python alpha", "text/plain")})
    assert r_a.status_code == 201
    doc_a = r_a.json()["document_id"]

    rag_test_env["active_user"]["user"] = rag_test_env["user_b"]
    r_b = client.post("/api/rag/documents", files={"file": ("b.txt", b"Python beta", "text/plain")})
    assert r_b.status_code == 201
    assert r_b.json()["document_id"]

    # Deleting User A's document counts only User A's chunks
    rag_test_env["active_user"]["user"] = rag_test_env["user_a"]
    del_a = client.delete(f"/api/rag/documents/{doc_a}")
    assert del_a.status_code == 200
    assert del_a.json()["chunks_deleted"] == r_a.json()["chunks_indexed"]
    assert len(rag_test_env["vector_store"].list_ids("rag_documents", user_id="user-b")) == r_b.json()["chunks_indexed"]

    # Deleting a document with no indexed chunks returns 0
    assert ingestion.delete_document(user_id="user-a", document_id="nonexistent-doc") == 0

    # Indexing and deleting a project returns the exact deleted chunk count
    idx = client.post(f"/api/rag/projects/{proj_a.project_id}/index")
    assert idx.status_code == 200
    expected_code_chunks = idx.json()["chunks_indexed"]
    assert expected_code_chunks >= 1
    assert ingestion.delete_project(user_id="user-a", project_id=proj_a.project_id) == expected_code_chunks
    assert ingestion.delete_project(user_id="user-a", project_id=proj_a.project_id) == 0


def test_retrieval_never_returns_silent_empty_200_on_store_or_metadata_failure(rag_test_env):
    """VectorStoreError or committed-document metadata failure must return 503, never silent 200."""
    from backend.app.rag.vector_store import VectorStoreError

    client: TestClient = rag_test_env["client"]
    seed = client.post("/api/rag/documents", files={"file": ("seed2.txt", b"Python seed2", "text/plain")})
    assert seed.status_code == 201

    # 1. Vector store query_similar raises VectorStoreError -> 503
    orig_query = rag_test_env["vector_store"].query_similar
    rag_test_env["vector_store"].query_similar = MagicMock(side_effect=VectorStoreError("chroma down"))
    try:
        r_vs = client.post("/api/rag/documents/search", json={"query": "Python"})
        assert r_vs.status_code == 503
        body_vs = r_vs.json()
        assert body_vs.get("detail")
        for leak in ("Traceback", "chroma down", "VectorStoreError", "RetrievalError", "\\", "/"):
            assert leak not in body_vs["detail"]
    finally:
        rag_test_env["vector_store"].query_similar = orig_query

    # 2. Committed-document metadata lookup raises -> 503
    from backend.app.rag.retrieval import RetrievalError

    orig_lookup = rag_test_env["retrieval"]._get_committed_document_versions
    rag_test_env["retrieval"]._get_committed_document_versions = MagicMock(side_effect=RetrievalError("db down"))
    try:
        r_meta = client.post("/api/rag/documents/search", json={"query": "Python"})
        assert r_meta.status_code == 503
        body_meta = r_meta.json()
        assert body_meta.get("detail")
        for leak in ("Traceback", "db down", "RetrievalError", "\\", "/"):
            assert leak not in body_meta["detail"]
    finally:
        rag_test_env["retrieval"]._get_committed_document_versions = orig_lookup


def test_ingest_then_immediate_search_no_probe_wait(rag_test_env):
    """Real user path: ingest a document and immediately call retrieval API with no probe wait."""
    client: TestClient = rag_test_env["client"]
    up = client.post(
        "/api/rag/documents",
        files={"file": ("immediate.txt", b"FastAPI immediate retrieval test", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    res = client.post(
        "/api/rag/documents/search",
        json={"query": "FastAPI immediate", "document_ids": [doc_id]},
    )
    assert res.status_code == 200
    assert res.json()["total"] >= 1
