"""enforce conversations.pinned NOT NULL

Revision ID: 0002_conversations_pinned_not_null
Revises: 0001_baseline
Create Date: 2026-12-21
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_conversations_pinned_not_null"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE conversations SET pinned = 0 WHERE pinned IS NULL")
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.alter_column(
            "pinned",
            existing_type=sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.alter_column(
            "pinned",
            existing_type=sa.Boolean(),
            nullable=True,
            server_default=sa.text("0"),
        )
