"""baseline schema

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-21
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    from backend.app.database.connection import Base
    from backend.app.database import models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    from backend.app.database.connection import Base
    from backend.app.database import models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
