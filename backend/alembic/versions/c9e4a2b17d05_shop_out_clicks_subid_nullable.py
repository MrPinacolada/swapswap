"""shop_out_clicks.subid nullable: ретенция обнуляет session-псевдоним через 12 мес (security 21.09, M-4)

Revision ID: c9e4a2b17d05
Revises: b7d2e4f19c53
Create Date: 2026-09-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9e4a2b17d05"
down_revision = "b7d2e4f19c53"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("shop_out_clicks", "subid", existing_type=sa.String(64), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM shop_out_clicks WHERE subid IS NULL")
    op.alter_column("shop_out_clicks", "subid", existing_type=sa.String(64), nullable=False)
