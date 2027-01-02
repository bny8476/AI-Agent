"""Add SHA-256 hash chain columns and retention anchor table for security_audit_events."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_security_audit_chain"
down_revision = "0003_security_audit_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("security_audit_events")}
    existing_indexes = {idx["name"] for idx in inspector.get_indexes("security_audit_events")}

    if "chain_seq" not in existing_cols:
        op.add_column("security_audit_events", sa.Column("chain_seq", sa.Integer(), nullable=True))
    if "prev_hash" not in existing_cols:
        op.add_column("security_audit_events", sa.Column("prev_hash", sa.String(length=64), nullable=True))
    if "record_hash" not in existing_cols:
        op.add_column("security_audit_events", sa.Column("record_hash", sa.String(length=64), nullable=True))
    if "ix_security_audit_events_chain_seq" not in existing_indexes:
        op.create_index("ix_security_audit_events_chain_seq", "security_audit_events", ["chain_seq"])

    if "security_audit_chain_anchors" not in set(inspector.get_table_names()):
        op.create_table(
            "security_audit_chain_anchors",
            sa.Column("anchor_id", sa.String(length=32), primary_key=True),
            sa.Column("last_pruned_seq", sa.Integer(), nullable=False),
            sa.Column("last_pruned_hash", sa.String(length=64), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("security_audit_chain_anchors")
    op.drop_index("ix_security_audit_events_chain_seq", table_name="security_audit_events")
    op.drop_column("security_audit_events", "record_hash")
    op.drop_column("security_audit_events", "prev_hash")
    op.drop_column("security_audit_events", "chain_seq")
