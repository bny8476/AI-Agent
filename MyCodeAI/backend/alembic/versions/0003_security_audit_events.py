"""Add security_audit_events table.

Revision ID: 0003_security_audit_events
Revises: 0002_conversations_pinned
Create Date: 2026-12-31 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_security_audit_events"
down_revision = "0002_conversations_pinned"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("security_audit_events"):
        return
    op.create_table(
        "security_audit_events",
        sa.Column("event_id", sa.String(length=64), primary_key=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("tool_name", sa.String(length=64), nullable=True),
        sa.Column("policy_id", sa.String(length=128), nullable=True),
        sa.Column("decision", sa.String(length=24), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
    )
    op.create_index("ix_security_audit_events_occurred_at", "security_audit_events", ["occurred_at"])
    op.create_index("ix_security_audit_events_user_occurred", "security_audit_events", ["user_id", "occurred_at"])
    op.create_index("ix_security_audit_events_request_id", "security_audit_events", ["request_id"])
    op.create_index("ix_security_audit_events_type_occurred", "security_audit_events", ["event_type", "occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_security_audit_events_type_occurred", table_name="security_audit_events")
    op.drop_index("ix_security_audit_events_request_id", table_name="security_audit_events")
    op.drop_index("ix_security_audit_events_user_occurred", table_name="security_audit_events")
    op.drop_index("ix_security_audit_events_occurred_at", table_name="security_audit_events")
    op.drop_table("security_audit_events")
