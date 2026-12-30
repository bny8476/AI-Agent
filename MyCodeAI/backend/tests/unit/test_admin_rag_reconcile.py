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
    assert resp.status_code in {401, 403}


def test_reconcile_endpoint_defaults_to_dry_run_and_supports_apply(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []

    def _fake_reconcile(*, apply: bool = False):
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
        lambda *, apply=False: reconcile_rag_documents(
            session_factory=lambda: db,
            vector_store=vs,
            apply=apply,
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
