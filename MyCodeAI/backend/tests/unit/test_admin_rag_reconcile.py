from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.api.routes import admin as admin_routes
from backend.app.auth.dependencies import require_admin
from backend.app.database.models import User
from backend.app.main import app
from backend.app.rag.reconcile import reconcile_rag_documents


@pytest.fixture
def admin_client():
    admin_user = User(user_id="admin-1", username="admin", password_hash="x", role="admin", is_active=True)
    app.dependency_overrides[require_admin] = lambda: admin_user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_reconcile_endpoint_requires_admin() -> None:
    client = TestClient(app)
    resp = client.post("/api/admin/rag/reconcile")
    assert resp.status_code == 401

    normal_user = User(user_id="user-1", username="bob", password_hash="x", role="user", is_active=True)
    app.dependency_overrides[admin_routes.require_admin] = admin_routes.require_admin
    from backend.app.auth.dependencies import get_current_user

    app.dependency_overrides[get_current_user] = lambda: normal_user
    try:
        resp_forbidden = client.post("/api/admin/rag/reconcile")
        assert resp_forbidden.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(admin_routes.require_admin, None)


def test_reconcile_endpoint_malformed_input_returns_422(admin_client: TestClient) -> None:
    resp = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": "not-a-bool"})
    assert resp.status_code == 422


def test_reconcile_endpoint_defaults_to_dry_run_and_supports_apply(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []

    def _fake_reconcile(*, apply: bool = False, assume_old_before=None):
        calls.append(apply)
        return {
            "dry_run": not apply,
            "db_documents": 2,
            "scanned_chunks": 4,
            "orphan_vectors": [{"user_id": "u1", "document_id": "d1", "chunks": 2}],
            "missing_vectors": [],
            "incomplete_indexing": [],
            "ambiguous_records": 0,
            "deleted_documents": 1 if apply else 0,
            "skipped_concurrent": 0,
            "failed_count": 0,
            "failed_deletions": [],
        }

    monkeypatch.setattr(admin_routes, "reconcile_rag_documents", _fake_reconcile)

    r1 = admin_client.post("/api/admin/rag/reconcile")
    assert r1.status_code == 200
    assert r1.json()["dry_run"] is True
    assert r1.json()["status"] == "completed"
    assert calls == [False]

    r2 = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": False})
    assert r2.status_code == 200
    assert r2.json()["dry_run"] is False
    assert r2.json()["deleted_documents"] == 1
    assert calls == [False, True]


def test_reconcile_endpoint_lock_contention_and_release_on_error(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert admin_routes._reconcile_lock.acquire(blocking=False)
    try:
        r_conflict = admin_client.post("/api/admin/rag/reconcile")
        assert r_conflict.status_code == 409
    finally:
        admin_routes._reconcile_lock.release()

    monkeypatch.setattr(
        admin_routes,
        "reconcile_rag_documents",
        MagicMock(side_effect=RuntimeError("chroma down")),
    )
    r_err = admin_client.post("/api/admin/rag/reconcile")
    assert r_err.status_code == 503
    # Lock must be released after exception
    assert admin_routes._reconcile_lock.acquire(blocking=False)
    admin_routes._reconcile_lock.release()


def test_reconcile_partial_deletion_failure_and_db_check_failure() -> None:
    # 2 orphan candidates: d1 fails deletion, d2 succeeds
    col = MagicMock()
    col.get.return_value = {
        "ids": ["c1", "c2"],
        "metadatas": [
            {"user_id": "u1", "document_id": "d1"},
            {"user_id": "u1", "document_id": "d2"},
        ],
    }
    vs = MagicMock()
    vs._collections = {"rag_documents": col}
    vs.delete_by_document.side_effect = [RuntimeError("delete err"), None]

    db = MagicMock()
    db.query.return_value.all.return_value = []
    db.query.return_value.filter.return_value.first.return_value = None

    report = reconcile_rag_documents(
        session_factory=lambda: db,
        vector_store=vs,
        apply=True,
        min_age_minutes=0,
    )
    assert report["deleted_documents"] == 1
    assert report["failed_count"] == 1
    assert report["failed_deletions"] == ["d1"]

    # DB verification failure must never delete vectors
    vs2 = MagicMock()
    vs2._collections = {"rag_documents": col}
    db_scan = MagicMock()
    db_scan.query.return_value.all.return_value = []
    db_check_fail = MagicMock()
    db_check_fail.query.side_effect = RuntimeError("db check failed")
    sessions = iter([db_scan, db_check_fail, db_check_fail])

    report2 = reconcile_rag_documents(
        session_factory=lambda: next(sessions),
        vector_store=vs2,
        apply=True,
        min_age_minutes=0,
    )
    assert report2["deleted_documents"] == 0
    assert report2["failed_count"] == 2
    vs2.delete_by_document.assert_not_called()


def test_reconcile_failed_deletions_bounded_to_50_and_status(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 56 orphan candidates: first 55 fail deletion, 56th succeeds
    ids = [f"c{i}" for i in range(56)]
    metadatas = [{"user_id": "u1", "document_id": f"doc-{i:02d}"} for i in range(56)]
    col = MagicMock()
    col.get.return_value = {"ids": ids, "metadatas": metadatas}

    vs = MagicMock()
    vs._collections = {"rag_documents": col}
    vs.delete_by_document.side_effect = [RuntimeError("err") for _ in range(55)] + [None]

    db = MagicMock()
    db.query.return_value.all.return_value = []
    db.query.return_value.filter.return_value.first.return_value = None

    monkeypatch.setattr(
        admin_routes,
        "reconcile_rag_documents",
        lambda *, apply=False, assume_old_before=None: reconcile_rag_documents(
            session_factory=lambda: db,
            vector_store=vs,
            apply=apply,
            min_age_minutes=0,
        ),
    )

    resp = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "completed_with_errors"
    assert body["deleted_documents"] == 1
    assert body["failed_count"] == 55
    assert len(body["failed_deletions"]) == 50
    assert body["failed_deletions"][0] == "doc-00"
    assert body["failed_deletions"][-1] == "doc-49"


def test_reconcile_endpoint_writes_audit_log(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(
        admin_routes,
        "reconcile_rag_documents",
        lambda *, apply=False, assume_old_before=None: {
            "dry_run": not apply,
            "db_documents": 1,
            "scanned_chunks": 2,
            "orphan_vectors": [{"user_id": "u1", "document_id": "d1", "chunks": 1}],
            "missing_vectors": [],
            "incomplete_indexing": [],
            "ambiguous_records": 0,
            "deleted_documents": 0,
            "skipped_concurrent": 0,
            "failed_count": 0,
            "failed_deletions": [],
        },
    )
    with caplog.at_level("INFO", logger=admin_routes.__name__):
        resp = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": True})
    assert resp.status_code == 200
    assert "user_id=admin-1" in caplog.text
    assert "dry_run=True" in caplog.text
    assert "orphan_candidates=1" in caplog.text
    assert "deleted_documents=0" in caplog.text


def test_reconcile_real_temp_db_and_vector_store(tmp_path) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base, RAGDocument

    engine = create_engine(f"sqlite:///{(tmp_path / 'reconcile.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = SessionLocal()
    try:
        db.add(
            RAGDocument(
                document_id="doc-valid",
                user_id="u1",
                filename="valid.txt",
                file_ext=".txt",
                size_bytes=10,
                version_id="v1",
                chunks_indexed=1,
            )
        )
        db.commit()
    finally:
        db.close()

    stored = [
        {"id": "c1", "user_id": "u1", "document_id": "doc-valid"},
        {"id": "c2", "user_id": "u1", "document_id": "doc-orphan"},
    ]

    class _FakeCol:
        def get(self, include=None, limit=500, offset=0):
            batch = stored[offset : offset + limit]
            return {
                "ids": [x["id"] for x in batch],
                "metadatas": [{"user_id": x["user_id"], "document_id": x["document_id"]} for x in batch],
            }

    class _FakeVS:
        _collections = {"rag_documents": _FakeCol()}

        def delete_by_document(self, *, user_id: str, document_id: str) -> None:
            stored[:] = [x for x in stored if not (x["user_id"] == user_id and x["document_id"] == document_id)]

    dry = reconcile_rag_documents(session_factory=SessionLocal, vector_store=_FakeVS(), apply=False, min_age_minutes=0)
    assert [o["document_id"] for o in dry["orphan_vectors"]] == ["doc-orphan"]
    assert len(stored) == 2

    applied = reconcile_rag_documents(session_factory=SessionLocal, vector_store=_FakeVS(), apply=True, min_age_minutes=0)
    assert applied["deleted_documents"] == 1
    assert [x["document_id"] for x in stored] == ["doc-valid"]
    engine.dispose()


def test_reconcile_skips_young_orphan_and_deletes_old_orphan(tmp_path) -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base

    engine = create_engine(f"sqlite:///{(tmp_path / 'reconcile_age.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    now = datetime.now(timezone.utc)
    stored = [
        {"id": "c-fresh", "user_id": "u1", "document_id": "doc-fresh", "created_at": (now - timedelta(minutes=1)).isoformat()},
        {"id": "c-old", "user_id": "u1", "document_id": "doc-old", "created_at": (now - timedelta(minutes=30)).isoformat()},
    ]

    class _FakeCol:
        def get(self, include=None, limit=500, offset=0):
            batch = stored[offset : offset + limit]
            return {
                "ids": [x["id"] for x in batch],
                "metadatas": [
                    {"user_id": x["user_id"], "document_id": x["document_id"], "created_at": x["created_at"]}
                    for x in batch
                ],
            }

    class _FakeVS:
        _collections = {"rag_documents": _FakeCol()}

        def delete_by_document(self, *, user_id: str, document_id: str) -> None:
            stored[:] = [x for x in stored if not (x["user_id"] == user_id and x["document_id"] == document_id)]

    result = reconcile_rag_documents(
        session_factory=SessionLocal,
        vector_store=_FakeVS(),
        apply=True,
        min_age_minutes=10,
    )
    assert result["skipped_young"] == 1
    assert result["deleted_documents"] == 1
    assert [x["document_id"] for x in stored] == ["doc-fresh"]
    engine.dispose()


def test_reconcile_skips_unknown_age_orphan(tmp_path) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base

    engine = create_engine(f"sqlite:///{(tmp_path / 'reconcile_unknown.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    stored = [{"id": "c-nodate", "user_id": "u1", "document_id": "doc-nodate"}]

    class _FakeCol:
        def get(self, include=None, limit=500, offset=0):
            batch = stored[offset : offset + limit]
            return {
                "ids": [x["id"] for x in batch],
                "metadatas": [{"user_id": x["user_id"], "document_id": x["document_id"]} for x in batch],
            }

    class _FakeVS:
        _collections = {"rag_documents": _FakeCol()}

        def delete_by_document(self, *, user_id: str, document_id: str) -> None:
            stored[:] = [x for x in stored if not (x["user_id"] == user_id and x["document_id"] == document_id)]

    result = reconcile_rag_documents(
        session_factory=SessionLocal,
        vector_store=_FakeVS(),
        apply=True,
        min_age_minutes=10,
    )
    assert result["skipped_unknown_age"] == 1
    assert result["deleted_documents"] == 0
    assert [x["document_id"] for x in stored] == ["doc-nodate"]
    engine.dispose()


@pytest.mark.asyncio
async def test_ingestion_writes_created_at_metadata() -> None:
    from datetime import datetime
    from unittest.mock import AsyncMock, MagicMock

    from backend.app.rag.ingestion import RAGIngestionService

    embeddings = MagicMock()
    embeddings.embed_texts = AsyncMock(return_value=[[0.1, 0.2]])
    vs = MagicMock()
    vs.upsert_records = MagicMock()
    svc = RAGIngestionService(embedding_client=embeddings, vector_store=vs)

    await svc.ingest_document(b"hello world", filename="a.txt", document_id="d1", user_id="u1")
    records = vs.upsert_records.call_args.args[1]
    assert len(records) >= 1
    ts = records[0].metadata.get("created_at")
    assert isinstance(ts, str) and datetime.fromisoformat(ts) is not None


def test_reconcile_assume_old_before_requires_confirm_and_preserves_fresh(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.app.database.models import Base

    engine = create_engine(f"sqlite:///{(tmp_path / 'reconcile_assume.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    now = datetime.now(timezone.utc)
    stored = [
        {"id": "c-nodate", "user_id": "u1", "document_id": "doc-nodate"},
        {"id": "c-fresh", "user_id": "u1", "document_id": "doc-fresh", "created_at": (now - timedelta(minutes=1)).isoformat()},
    ]

    class _FakeCol:
        def get(self, include=None, limit=500, offset=0):
            batch = stored[offset : offset + limit]
            return {
                "ids": [x["id"] for x in batch],
                "metadatas": [
                    {k: v for k, v in x.items() if k != "id"} for x in batch
                ],
            }

    class _FakeVS:
        _collections = {"rag_documents": _FakeCol()}

        def delete_by_document(self, *, user_id: str, document_id: str) -> None:
            stored[:] = [x for x in stored if not (x["user_id"] == user_id and x["document_id"] == document_id)]

    monkeypatch.setattr(
        admin_routes,
        "reconcile_rag_documents",
        lambda *, apply=False, assume_old_before=None: reconcile_rag_documents(
            session_factory=SessionLocal,
            vector_store=_FakeVS(),
            apply=apply,
            min_age_minutes=10,
            assume_old_before=assume_old_before,
        ),
    )

    cutoff_iso = (now - timedelta(hours=1)).isoformat()
    r_dry = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": True, "assume_old_before": cutoff_iso})
    assert r_dry.status_code == 200
    assert r_dry.json()["unknown_age_candidates"] == 1
    assert len(stored) == 2

    r_no_confirm = admin_client.post("/api/admin/rag/reconcile", json={"dry_run": False, "assume_old_before": cutoff_iso})
    assert r_no_confirm.status_code == 400

    r_apply = admin_client.post(
        "/api/admin/rag/reconcile",
        json={"dry_run": False, "confirm": True, "assume_old_before": cutoff_iso},
    )
    assert r_apply.status_code == 200
    assert r_apply.json()["deleted_documents"] == 1
    assert r_apply.json()["skipped_young"] == 1
    assert [x["document_id"] for x in stored] == ["doc-fresh"]
    engine.dispose()
