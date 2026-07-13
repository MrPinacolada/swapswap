"""item presentation_quality — Layer 2 feed-ranking photo signal (§3 C)

Revision ID: d1a4e7c93f52
Revises: c9f4a1e2b7d0
Create Date: 2026-07-13 15:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "d1a4e7c93f52"
down_revision: str | None = "c9f4a1e2b7d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 0..1 photo-presentation quality from the neuro pass. NULLABLE (no server default): existing
    # rows stay NULL → the feed's photo term contributes 0 until a Layer-2 vision pass sets it.
    op.add_column("items", sa.Column("presentation_quality", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("items", "presentation_quality")
