"""D-94: пользовательские категории гардероба + FK на wardrobe_items.

Revision ID: c94a1d5e7f02
Revises: b7d4e2f8a913
Create Date: 2026-08-15
"""

import sqlalchemy as sa
from alembic import op

revision = "c94a1d5e7f02"
down_revision = "b7d4e2f8a913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wardrobe_custom_categories",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_wardrobe_custom_categories_user_id", "wardrobe_custom_categories", ["user_id"]
    )
    op.create_index(
        "uq_wardrobe_custom_cat_user_name",
        "wardrobe_custom_categories",
        ["user_id", sa.text("lower(name)")],
        unique=True,
    )
    op.add_column(
        "wardrobe_items", sa.Column("custom_category_id", sa.BigInteger(), nullable=True)
    )
    op.create_foreign_key(
        "fk_wardrobe_items_custom_category_id",
        "wardrobe_items",
        "wardrobe_custom_categories",
        ["custom_category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_wardrobe_items_custom_category_id", "wardrobe_items", ["custom_category_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_wardrobe_items_custom_category_id", table_name="wardrobe_items")
    op.drop_constraint(
        "fk_wardrobe_items_custom_category_id", "wardrobe_items", type_="foreignkey"
    )
    op.drop_column("wardrobe_items", "custom_category_id")
    op.drop_index("uq_wardrobe_custom_cat_user_name", table_name="wardrobe_custom_categories")
    op.drop_index(
        "ix_wardrobe_custom_categories_user_id", table_name="wardrobe_custom_categories"
    )
    op.drop_table("wardrobe_custom_categories")
