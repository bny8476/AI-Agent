"""enforce conversations.pinned NOT NULL

Revision ID: 0002_conversations_pinned
Revises: 0001_baseline
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_conversations_pinned"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conversations = sa.table(
        "conversations",
        sa.column("pinned", sa.Boolean()),
    )
    op.execute(
        conversations.update()
        .where(conversations.c.pinned.is_(None))
        .values(pinned=sa.false())
    )
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.alter_column(
            "pinned",
            existing_type=sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.alter_column(
            "pinned",
            existing_type=sa.Boolean(),
            nullable=True,
            server_default=sa.false(),
        )
