"""item size (D-52): Category.size_scale + Item.size + size_scale/item_size enums

Revision ID: f3b8d2c091a4
Revises: e2c7b419a6f3
Create Date: 2026-07-13 18:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.models.enums import ItemSize, SizeScale


revision: str = "f3b8d2c091a4"
down_revision: str | None = "e2c7b419a6f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    # Two new Postgres enum types + two additive, nullable, NON-backfilled columns. Existing rows →
    # NULL until seed_categories() re-runs (stamps size_scale) and owners re-upload/resubmit (size).
    size_scale = postgresql.ENUM(*(e.value for e in SizeScale), name="size_scale")
    size_scale.create(bind, checkfirst=True)
    op.add_column(
        "categories",
        sa.Column("size_scale", postgresql.ENUM(name="size_scale", create_type=False), nullable=True),
    )
    item_size = postgresql.ENUM(*(e.value for e in ItemSize), name="item_size")
    item_size.create(bind, checkfirst=True)
    op.add_column(
        "items",
        sa.Column("size", postgresql.ENUM(name="item_size", create_type=False), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("items", "size")
    op.drop_column("categories", "size_scale")
    postgresql.ENUM(name="item_size").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="size_scale").drop(op.get_bind(), checkfirst=True)
