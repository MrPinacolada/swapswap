"""D-95: пользовательский порядок ящиков комода.

Revision ID: e5b2c7a91d03
Revises: c94a1d5e7f02
Create Date: 2026-08-15
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b2c7a91d03"
down_revision = "c94a1d5e7f02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wardrobe_drawer_prefs",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("drawer_order", sa.JSON(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("wardrobe_drawer_prefs")
