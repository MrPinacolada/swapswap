"""looks.tryon_result_key/tryon_failed_slot — персистентный результат примерки образа (§4.1):
раньше результат жил только в WS-ивенте и умирал с ним (owner 2026-07-24 «зайду через пару
часов — пропадёт?»).

Revision ID: d4e6a1b8c2f5
Revises: c9d2e4f7a1b3
Create Date: 2026-07-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4e6a1b8c2f5"
down_revision = "c9d2e4f7a1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("looks", sa.Column("tryon_result_key", sa.String(length=255), nullable=True))
    op.add_column("looks", sa.Column("tryon_failed_slot", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("looks", "tryon_failed_slot")
    op.drop_column("looks", "tryon_result_key")
