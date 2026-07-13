"""off-ramp handoff (D-51, feed-algorithm.md §6): needs_handoff flag + intent columns + CHARITY_PENDING

Revision ID: e2c7b419a6f3
Revises: d1a4e7c93f52
Create Date: 2026-07-13 16:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "e2c7b419a6f3"
down_revision: str | None = "d1a4e7c93f52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Off-ramp state — durable (survives restarts), unlike the Valkey report guard.
    op.add_column(
        "items", sa.Column("needs_handoff", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column("items", sa.Column("handoff_offered_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "items", sa.Column("handoff_offer_count", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("items", sa.Column("handoff_offer_version", sa.String(length=16), nullable=True))
    op.add_column("items", sa.Column("charity_intent_at", sa.DateTime(timezone=True), nullable=True))
    # New ItemStatus member. ADD VALUE can't be used in the same tx it's created in — run it in its
    # own autocommit block (PG16). Idempotent so a re-run / partial apply is safe.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE item_status ADD VALUE IF NOT EXISTS 'CHARITY_PENDING'")


def downgrade() -> None:
    # Postgres has no DROP VALUE; the CHARITY_PENDING enum member is left in place (harmless).
    op.drop_column("items", "charity_intent_at")
    op.drop_column("items", "handoff_offer_version")
    op.drop_column("items", "handoff_offer_count")
    op.drop_column("items", "handoff_offered_at")
    op.drop_column("items", "needs_handoff")
