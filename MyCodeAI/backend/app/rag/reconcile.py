"""On-demand reconciliation for Documents RAG metadata and ChromaDB vectors."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal
from backend.app.database.models import RAGDocument
from backend.app.rag.vector_store import DOCUMENTS_COLLECTION, ChromaVectorStore

BATCH_SIZE = 500


def _is_non_empty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _parse_meta_timestamp(meta: dict[str, Any]) -> Optional[datetime]:
    raw = meta.get("created_at") or meta.get("indexed_at")
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(float(raw), tz=timezone.utc)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def reconcile_rag_documents(
    *,
    session_factory: Optional[Callable[[], Session]] = None,
    vector_store: Optional[ChromaVectorStore] = None,
    apply: bool = False,
    batch_size: int = BATCH_SIZE,
    min_age_minutes: Optional[int] = None,
    assume_old_before: Optional[datetime] = None,
) -> dict[str, Any]:
    """Scan RAGDocument rows and rag_documents ChromaDB metadata and optionally clean Case A orphans."""
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    sf = session_factory if session_factory is not None else SessionLocal
    db = sf()
    try:
        rows = db.query(
            RAGDocument.document_id,
            RAGDocument.user_id,
            RAGDocument.chunks_indexed,
        ).all()
        db_docs: dict[str, tuple[str, int]] = {
            r.document_id: (r.user_id, int(r.chunks_indexed or 0)) for r in rows
        }
    finally:
        db.close()

    vs = vector_store if vector_store is not None else ChromaVectorStore()
    col = vs._collections[DOCUMENTS_COLLECTION]

    chroma_counts: dict[tuple[str, str], int] = defaultdict(int)
    newest_ts: dict[tuple[str, str], datetime] = {}
    ambiguous_count = 0
    offset = 0
    scanned_chunks = 0

    while True:
        page = col.get(include=["metadatas"], limit=batch_size, offset=offset)
        ids = page.get("ids") or []
        metadatas = page.get("metadatas") or []
        if len(ids) != len(metadatas):
            raise RuntimeError("Incomplete ChromaDB scan: ids/metadatas length mismatch.")
        for meta in metadatas:
            scanned_chunks += 1
            if not isinstance(meta, dict):
                ambiguous_count += 1
                continue
            doc_id = meta.get("document_id")
            uid = meta.get("user_id")
            if not _is_non_empty_str(doc_id) or not _is_non_empty_str(uid):
                ambiguous_count += 1
                continue
            key = (uid.strip(), doc_id.strip())
            chroma_counts[key] += 1
            ts = _parse_meta_timestamp(meta)
            if ts is not None and (key not in newest_ts or ts > newest_ts[key]):
                newest_ts[key] = ts
        if len(ids) < batch_size:
            break
        offset += batch_size

    orphan_vectors: list[dict[str, Any]] = []
    for (uid, doc_id), count in sorted(chroma_counts.items()):
        if doc_id not in db_docs:
            orphan_vectors.append(
                {"user_id": uid, "document_id": doc_id, "chunks": count}
            )

    missing_vectors: list[dict[str, Any]] = []
    incomplete_indexing: list[dict[str, Any]] = []
    for doc_id, (uid, expected_chunks) in sorted(db_docs.items()):
        actual = chroma_counts.get((uid, doc_id), 0)
        if actual == 0:
            missing_vectors.append({"user_id": uid, "document_id": doc_id})
        elif actual != expected_chunks:
            incomplete_indexing.append(
                {
                    "user_id": uid,
                    "document_id": doc_id,
                    "expected_chunks": expected_chunks,
                    "actual_chunks": actual,
                }
            )

    unknown_age_candidates = sum(
        1 for item in orphan_vectors if newest_ts.get((item["user_id"], item["document_id"])) is None
    )
    deleted_documents = 0
    skipped_concurrent = 0
    skipped_young = 0
    skipped_unknown_age = 0
    failed_deletions: list[str] = []
    failed_count = 0
    effective_min_age = (
        get_settings().rag_reconcile_min_age_minutes
        if min_age_minutes is None
        else min_age_minutes
    )
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max(0, effective_min_age))
    if apply and orphan_vectors:
        for item in orphan_vectors:
            uid = item["user_id"]
            doc_id = item["document_id"]
            ts = newest_ts.get((uid, doc_id))
            if ts is None:
                if assume_old_before is None and effective_min_age > 0:
                    skipped_unknown_age += 1
                    continue
            elif effective_min_age > 0 and ts > cutoff:
                skipped_young += 1
                continue
            check_db = sf()
            try:
                exists = (
                    check_db.query(RAGDocument.document_id)
                    .filter(RAGDocument.document_id == doc_id)
                    .first()
                )
            except Exception:
                failed_count += 1
                if len(failed_deletions) < 50:
                    failed_deletions.append(doc_id)
                continue
            finally:
                check_db.close()
            if exists is not None:
                skipped_concurrent += 1
                continue
            try:
                vs.delete_by_document(user_id=uid, document_id=doc_id)
                deleted_documents += 1
            except Exception:
                failed_count += 1
                if len(failed_deletions) < 50:
                    failed_deletions.append(doc_id)

    return {
        "dry_run": not apply,
        "db_documents": len(db_docs),
        "scanned_chunks": scanned_chunks,
        "orphan_vectors": orphan_vectors,
        "missing_vectors": missing_vectors,
        "incomplete_indexing": incomplete_indexing,
        "ambiguous_records": ambiguous_count,
        "deleted_documents": deleted_documents,
        "skipped_concurrent": skipped_concurrent,
        "skipped_young": skipped_young,
        "skipped_unknown_age": skipped_unknown_age,
        "unknown_age_candidates": unknown_age_candidates,
        "failed_count": failed_count,
        "failed_deletions": failed_deletions,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile Documents RAG SQLite/PostgreSQL metadata and ChromaDB vectors."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Delete confirmed Case A orphan vectors (default is dry-run).",
    )
    args = parser.parse_args(argv)
    try:
        report = reconcile_rag_documents(apply=args.apply)
        print(json.dumps(report, indent=2))
        return 0
    except Exception as exc:
        print(f"Reconciliation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
