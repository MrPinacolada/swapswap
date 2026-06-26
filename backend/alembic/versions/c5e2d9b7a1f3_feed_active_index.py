"""partial composite feed index on items (Sprint 3 scale)

Revision ID: c5e2d9b7a1f3
Revises: b3f1a2c4d5e6
Create Date: 2026-06-26 17:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c5e2d9b7a1f3'
down_revision: str | None = 'b3f1a2c4d5e6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Feed: ACTIVE items per district, newest first. Partial (district, id DESC) so the
    # district-IN + ORDER BY id DESC + LIMIT plan stays index-only at scale.
    op.create_index(
        'ix_items_feed_active',
        'items',
        ['district', sa.text('id DESC')],
        unique=False,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index('ix_items_feed_active', table_name='items')
