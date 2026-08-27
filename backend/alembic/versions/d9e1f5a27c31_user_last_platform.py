"""users.last_platform — платформа последней активности (admin-аналитика iOS/Android).

Revision ID: d9e1f5a27c31
Revises: c4a91f2b7de3
Create Date: 2026-08-27
"""

import sqlalchemy as sa
from alembic import op

revision = "d9e1f5a27c31"
down_revision = "c4a91f2b7de3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_platform", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "last_platform")
