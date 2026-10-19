"""SWAP 2.0, волна 0 (m7): вид образа, реакция, слот магазина и видео.

Спека §1.2, README §27 (мостик в партнёрку). `looks` — маленькая таблица (≤ 20 сохранённых на
человека + 14 дней образов дня), поэтому CHECK обычные и backfill в той же ревизии:
`kind='daily'` у строк с `daily_on`.

Откат: колонки, ограничения и индекс снимаются.

Revision ID: fda4a923e3cb
Revises: eb18d036f87f
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "fda4a923e3cb"
down_revision = "eb18d036f87f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "looks", sa.Column("kind", sa.String(16), nullable=False, server_default="manual")
    )
    op.add_column("looks", sa.Column("reaction", sa.String(8)))
    op.add_column("looks", sa.Column("reaction_reasons", JSONB()))
    op.add_column("looks", sa.Column("reacted_at", sa.DateTime(timezone=True)))
    op.add_column(
        "looks",
        sa.Column(
            "shop_slot_product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("looks", sa.Column("video_key", sa.String(128)))
    op.execute("UPDATE looks SET kind = 'daily' WHERE daily_on IS NOT NULL")
    op.create_check_constraint(
        "ck_looks_kind",
        "looks",
        "kind IN ('manual', 'daily', 'week', 'onboarding', 'stylist', 'stars')",
    )
    op.create_check_constraint(
        "ck_looks_reaction", "looks", "reaction IS NULL OR reaction IN ('like', 'meh')"
    )
    op.create_index("ix_looks_user_kind_created", "looks", ["user_id", "kind", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_looks_user_kind_created", table_name="looks")
    op.drop_constraint("ck_looks_reaction", "looks", type_="check")
    op.drop_constraint("ck_looks_kind", "looks", type_="check")
    for name in (
        "video_key",
        "shop_slot_product_id",
        "reacted_at",
        "reaction_reasons",
        "reaction",
        "kind",
    ):
        op.drop_column("looks", name)
