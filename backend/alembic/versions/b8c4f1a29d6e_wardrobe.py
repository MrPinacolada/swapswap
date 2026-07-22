"""wardrobe: WardrobeItem / Look / LookItem tables (D-66).

Personal wardrobe — combine own + feed garments into looks. Photos are snapshots (private
wardrobe/ keys), background-removed by the self-host rembg worker. Separate from Item/Favorite.

Revision ID: b8c4f1a29d6e
Revises: a7f3e9c2d5b8
Create Date: 2026-07-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8c4f1a29d6e"
down_revision = "a7f3e9c2d5b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wardrobe_items",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_type",
            sa.Enum("OWN", "FEED_ITEM", name="wardrobe_source_type"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            sa.BigInteger(),
            sa.ForeignKey("items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("original_photo_key", sa.String(), nullable=False),
        sa.Column("cutout_photo_key", sa.String(), nullable=True),
        sa.Column(
            "bg_status",
            sa.Enum("PENDING", "DONE", "FAILED", name="wardrobe_bg_status"),
            nullable=False,
        ),
        sa.Column("bg_retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "display_mode",
            sa.Enum("AUTO", "ORIGINAL", name="wardrobe_display_mode"),
            nullable=False,
        ),
        sa.Column("group_key", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_wardrobe_items_user_id", "wardrobe_items", ["user_id"])
    op.create_index("ix_wardrobe_items_item_id", "wardrobe_items", ["item_id"])
    op.create_index(
        "uq_wardrobe_user_feed_item",
        "wardrobe_items",
        ["user_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("source_type = 'FEED_ITEM'"),
    )

    op.create_table(
        "looks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_looks_user_id", "looks", ["user_id"])

    op.create_table(
        "look_items",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "look_id",
            sa.BigInteger(),
            sa.ForeignKey("looks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wardrobe_item_id",
            sa.BigInteger(),
            sa.ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "slot",
            sa.Enum(
                "TOP",
                "BOTTOM",
                "DRESS",
                "OUTERWEAR",
                "FOOTWEAR",
                "BAG",
                "ACCESSORY",
                name="look_slot",
            ),
            nullable=False,
        ),
    )
    op.create_index("ix_look_items_look_id", "look_items", ["look_id"])
    op.create_index("ix_look_items_wardrobe_item_id", "look_items", ["wardrobe_item_id"])
    op.create_index(
        "uq_look_slot_single",
        "look_items",
        ["look_id", "slot"],
        unique=True,
        postgresql_where=sa.text("slot != 'ACCESSORY'"),
    )


def downgrade() -> None:
    op.drop_table("look_items")
    op.drop_table("looks")
    op.drop_table("wardrobe_items")
    op.execute("DROP TYPE IF EXISTS look_slot")
    op.execute("DROP TYPE IF EXISTS wardrobe_display_mode")
    op.execute("DROP TYPE IF EXISTS wardrobe_bg_status")
    op.execute("DROP TYPE IF EXISTS wardrobe_source_type")
