
"""add publishing post status

Revision ID: dc3baec71c1f
Revises: 9891ab83dd3d
Create Date: 2026-12-20 14:59:16.139227

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'dc3baec71c1f'
down_revision: Union[str, Sequence[str], None] = '9891ab83dd3d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add publishing status to PostgreSQL enum."""
    op.execute(
        "ALTER TYPE post_status "
        "ADD VALUE IF NOT EXISTS 'publishing' BEFORE 'published'"
    )


def downgrade() -> None:
    """Remove publishing status from PostgreSQL enum."""
    op.execute(
        "UPDATE posts SET status = 'failed' "
        "WHERE status = 'publishing'"
    )
    op.execute("ALTER TYPE post_status RENAME TO post_status_old")
    op.execute(
        "CREATE TYPE post_status AS ENUM "
        "('new', 'generated', 'published', 'failed')"
    )
    op.execute(
        "ALTER TABLE posts ALTER COLUMN status "
        "TYPE post_status USING status::text::post_status"
    )
    op.execute("DROP TYPE post_status_old")
