"""SWAP 2.0, волна 0 (m5): кэш промежуточных кадров цепочки примерки.

Спека §2.4. Ключ префикса — sha256 упорядоченного списка (вещь, файл, категория fashn), рядом
те же шаги id-шками (`item_ids`) для подборщика. `last_hit_at NOT NULL DEFAULT now()`: иначе свип
по давности пропускал бы строки без попаданий. Кадры — производные фото тела, приватный бакет.

Откат: таблица снимается; объекты `tryon-cache/` добирает свип сирот.

Revision ID: 590360d0edcd
Revises: 7759831cdd0e
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "590360d0edcd"
down_revision = "7759831cdd0e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "render_cache",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(32), nullable=False),
        sa.Column("generation_mode", sa.String(8), nullable=False),
        sa.Column("prefix_key", sa.String(64), nullable=False),
        sa.Column("item_ids", ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("steps", sa.SmallInteger(), nullable=False),
        sa.Column("s3_key", sa.String(128), nullable=False),
        sa.Column("bytes", sa.Integer()),
        sa.Column(
            "last_hit_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "uq_render_cache_prefix",
        "render_cache",
        ["user_id", "body_hash", "model_id", "generation_mode", "prefix_key"],
        unique=True,
    )
    op.create_index("ix_render_cache_user", "render_cache", ["user_id"])
    op.create_index("ix_render_cache_last_hit", "render_cache", ["last_hit_at"])


def downgrade() -> None:
    op.drop_table("render_cache")
