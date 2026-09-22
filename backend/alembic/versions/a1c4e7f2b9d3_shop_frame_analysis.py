"""shop: порядок кадров карточки от нейронки (D-0.46)

`shop_products.frame_analysis` — перестановка кадров и флаги пригодности (примерка, пэкшот) от
Claude Haiku через Batch API; `pictures` остаётся в порядке магазина, перестановка применяется при
чтении. `shop_frame_batches` — партии запросов: что ушло (снимок `src` по позициям), статус,
итоги применения и токены.

Revision ID: a1c4e7f2b9d3
Revises: f4b8c2d91e67
Create Date: 2026-09-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a1c4e7f2b9d3"
down_revision = "f4b8c2d91e67"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shop_products",
        sa.Column("frame_analysis", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_table(
        "shop_frame_batches",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("batch_id", sa.String(80), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("batch_id", name="uq_shop_frame_batches_batch_id"),
    )


def downgrade() -> None:
    op.drop_table("shop_frame_batches")
    op.drop_column("shop_products", "frame_analysis")
