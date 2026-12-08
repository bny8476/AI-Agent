from datetime import datetime, timezone
from typing import Callable, Dict, Optional

from sqlalchemy.orm import Session

import backend.app.database.connection as db_conn
from backend.app.database.models import RAGActiveVersion


class VersionRegistryError(Exception):
    """Raised when active-version registry operations fail."""


def make_scope_key(user_id: str, collection: str, target_id: str) -> str:
    return f"{user_id}:{collection}:{target_id}"


class RAGVersionRegistry:
    """SQLite-backed transactional registry for active RAG ingestion versions."""

    def __init__(self, session_factory: Optional[Callable[[], Session]] = None) -> None:
        self._session_factory = session_factory or db_conn.SessionLocal

    def get_active_version(
        self,
        *,
        user_id: str,
        collection: str,
        target_id: str,
    ) -> Optional[str]:
        scope_key = make_scope_key(user_id, collection, target_id)
        db = self._session_factory()
        try:
            row = (
                db.query(RAGActiveVersion)
                .filter(
                    RAGActiveVersion.scope_key == scope_key,
                    RAGActiveVersion.user_id == user_id,
                )
                .first()
            )
            return row.version_id if row else None
        except Exception as exc:
            raise VersionRegistryError("Failed to read active version.") from exc
        finally:
            db.close()

    def get_active_versions_for_collection(
        self,
        *,
        user_id: str,
        collection: str,
    ) -> Dict[str, str]:
        db = self._session_factory()
        try:
            rows = (
                db.query(RAGActiveVersion)
                .filter(
                    RAGActiveVersion.user_id == user_id,
                    RAGActiveVersion.collection == collection,
                )
                .all()
            )
            return {r.target_id: r.version_id for r in rows}
        except Exception as exc:
            raise VersionRegistryError("Failed to list active versions.") from exc
        finally:
            db.close()

    def set_active_version(
        self,
        *,
        user_id: str,
        collection: str,
        target_id: str,
        version_id: str,
    ) -> None:
        scope_key = make_scope_key(user_id, collection, target_id)
        now = datetime.now(timezone.utc)
        db = self._session_factory()
        try:
            row = (
                db.query(RAGActiveVersion)
                .filter(RAGActiveVersion.scope_key == scope_key)
                .first()
            )
            if row is None:
                row = RAGActiveVersion(
                    scope_key=scope_key,
                    user_id=user_id,
                    collection=collection,
                    target_id=target_id,
                    version_id=version_id,
                    updated_at=now,
                )
                db.add(row)
            else:
                row.version_id = version_id
                row.updated_at = now
            db.commit()
        except Exception as exc:
            db.rollback()
            raise VersionRegistryError("Failed to update active version.") from exc
        finally:
            db.close()

    def delete_active_version(
        self,
        *,
        user_id: str,
        collection: str,
        target_id: str,
    ) -> None:
        scope_key = make_scope_key(user_id, collection, target_id)
        db = self._session_factory()
        try:
            db.query(RAGActiveVersion).filter(
                RAGActiveVersion.scope_key == scope_key,
                RAGActiveVersion.user_id == user_id,
            ).delete()
            db.commit()
        except Exception as exc:
            db.rollback()
            raise VersionRegistryError("Failed to delete active version.") from exc
        finally:
            db.close()
