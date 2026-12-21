"""Dry-run orphan report script (counts per table for deleted owners; no deletion)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from backend.app.database.connection import DEFAULT_DB_PATH


def get_orphan_counts(db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        counts = {}
        for table, col in [
            ("projects", "user_id"),
            ("conversations", "user_id"),
            ("rag_documents", "user_id"),
            ("settings", "user_id"),
            ("command_approvals", "owner_id"),
        ]:
            counts[table] = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {col} NOT IN (SELECT user_id FROM users)"
            ).fetchone()[0]
        counts["message_branches"] = conn.execute(
            "SELECT COUNT(*) FROM message_branches WHERE message_id NOT IN (SELECT message_id FROM messages)"
        ).fetchone()[0]
        return counts
    finally:
        conn.close()


def main() -> int:
    counts = get_orphan_counts()
    for table, count in counts.items():
        print(f"{table}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
