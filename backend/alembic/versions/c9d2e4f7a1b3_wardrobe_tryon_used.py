"""users.wardrobe_tryon_used — счётчик примерок образа (§4.1 D-66, единица = ЛУК).

Revision ID: c9d2e4f7a1b3
Revises: b8c4f1a29d6e
Create Date: 2026-07-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9d2e4f7a1b3"
down_revision = "b8c4f1a29d6e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("wardrobe_tryon_used", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "wardrobe_tryon_used")
