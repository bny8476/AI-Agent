import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config.settings import Settings
from backend.app.database.models import Base
from backend.app.database.repositories.rag_document_repository import RAGDocumentRepository


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_rag_quota_settings_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.rag_max_upload_bytes == 5 * 1024 * 1024
    assert s.rag_max_documents_per_user == 50
    assert s.rag_max_total_bytes_per_user == 50 * 1024 * 1024


@pytest.mark.parametrize(
    "field,value",
    [
        ("rag_max_upload_bytes", 0),
        ("rag_max_upload_bytes", -1),
        ("rag_max_documents_per_user", 0),
        ("rag_max_documents_per_user", -5),
        ("rag_max_total_bytes_per_user", 0),
        ("rag_max_total_bytes_per_user", -100),
    ],
)
def test_rag_quota_settings_reject_non_positive(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_rag_quota_settings_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_MAX_UPLOAD_BYTES", "1048576")
    monkeypatch.setenv("RAG_MAX_DOCUMENTS_PER_USER", "10")
    monkeypatch.setenv("RAG_MAX_TOTAL_BYTES_PER_USER", "10485760")
    s = Settings(_env_file=None)
    assert s.rag_max_upload_bytes == 1048576
    assert s.rag_max_documents_per_user == 10
    assert s.rag_max_total_bytes_per_user == 10485760


def test_get_user_usage_empty(db_session) -> None:
    repo = RAGDocumentRepository(db_session)
    assert repo.get_user_usage("user-1") == (0, 0)


def test_get_user_usage_single_and_multiple_documents(db_session) -> None:
    repo = RAGDocumentRepository(db_session)
    repo.create(
        document_id="doc-1",
        user_id="user-1",
        filename="a.txt",
        file_ext=".txt",
        size_bytes=1200,
        version_id="v1",
        chunks_indexed=2,
    )
    assert repo.get_user_usage("user-1") == (1, 1200)

    repo.create(
        document_id="doc-2",
        user_id="user-1",
        filename="b.md",
        file_ext=".md",
        size_bytes=3800,
        version_id="v1",
        chunks_indexed=4,
    )
    assert repo.get_user_usage("user-1") == (2, 5000)


def test_get_user_usage_user_isolation(db_session) -> None:
    repo = RAGDocumentRepository(db_session)
    repo.create(
        document_id="doc-a",
        user_id="user-a",
        filename="a.txt",
        file_ext=".txt",
        size_bytes=1024,
        version_id="v1",
        chunks_indexed=1,
    )
    repo.create(
        document_id="doc-b",
        user_id="user-b",
        filename="b.txt",
        file_ext=".txt",
        size_bytes=2048,
        version_id="v1",
        chunks_indexed=2,
    )
    assert repo.get_user_usage("user-a") == (1, 1024)
    assert repo.get_user_usage("user-b") == (1, 2048)
    assert repo.get_user_usage("user-c") == (0, 0)
