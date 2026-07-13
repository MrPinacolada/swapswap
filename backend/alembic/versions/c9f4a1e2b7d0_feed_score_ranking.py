"""feed_score_ranking — denormalized signal counters + materialized feed_score on items

Revision ID: c9f4a1e2b7d0
Revises: b8d3f0a91c47
Create Date: 2026-07-13 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "c9f4a1e2b7d0"
down_revision: str | None = "b8d3f0a91c47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Feed ranking (Layer 1). Counters default 0; feed_score default 0 (worker fills within 5 min,
    # lifecycle seeds fresh items at activation). Server-default backfills existing rows.
    op.add_column("items", sa.Column("favorite_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("items", sa.Column("left_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("items", sa.Column("request_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("items", sa.Column("impressions", sa.Integer(), server_default="0", nullable=False))
    op.add_column("items", sa.Column("feed_score", sa.Float(), server_default="0", nullable=False))
    # Ranked-feed index (kept alongside the chronological one for safe rollout).
    op.create_index(
        "ix_items_feed_score_active",
        "items",
        ["district", sa.text("feed_score DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("ix_items_feed_score_active", table_name="items")
    op.drop_column("items", "feed_score")
    op.drop_column("items", "impressions")
    op.drop_column("items", "request_count")
    op.drop_column("items", "left_count")
    op.drop_column("items", "favorite_count")
