"""shop_interactions — журнал решений по карточкам Shop (план ленты 25.09, S-LOG)

Близнец `item_interactions` для ленты магазинов: HEART / UNHEART / SKIP / WARDROBE с позицией,
вниманием и снимком категории, магазина, семьи цвета и линии профиля. Ухода в магазин (OUT) в
enum нет намеренно — он живёт только в `shop_out_intents` (M-1/D-60), см. докстринг модели.

Написана руками, не autogenerate (прецедент b4d2f0916ae7).

Revision ID: d69ad52e3a4b
Revises: 43432f3470ca
Create Date: 2026-09-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d69ad52e3a4b"
down_revision = "43432f3470ca"
branch_labels = None
depends_on = None

_OUTCOMES = ("HEART", "UNHEART", "SKIP", "WARDROBE")


def upgrade() -> None:
    outcome = sa.Enum(*_OUTCOMES, name="shop_interaction_outcome")
    outcome.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "shop_interactions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "outcome",
            postgresql.ENUM(*_OUTCOMES, name="shop_interaction_outcome", create_type=False),
            nullable=False,
        ),
        sa.Column("lane", sa.String(length=16), nullable=False),
        sa.Column("category_key", sa.String(length=40), nullable=True),
        sa.Column("group_key", sa.String(length=40), nullable=True),
        sa.Column("color_family", sa.String(length=24), nullable=True),
        sa.Column("dwell_ms", sa.Integer(), nullable=True),
        sa.Column("photo_views", sa.SmallInteger(), nullable=True),
        sa.Column("zoomed", sa.Boolean(), nullable=True),
        # Позиционные — NULL-яются через 14 дней (`retention.null_stale_shop_positions`).
        sa.Column("position", sa.SmallInteger(), nullable=True),
        sa.Column("session_seq", sa.SmallInteger(), nullable=True),
        sa.Column("explore", sa.Boolean(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("lane IN ('ADULT', 'KIDS_SHOP')", name="ck_shop_interactions_lane"),
    )
    op.create_index(
        "ix_shop_interactions_user_created", "shop_interactions", ["user_id", "created_at"]
    )
    op.create_index(
        "ix_shop_interactions_created_brin",
        "shop_interactions",
        ["created_at"],
        postgresql_using="brin",
    )


def downgrade() -> None:
    op.drop_index("ix_shop_interactions_created_brin", table_name="shop_interactions")
    op.drop_index("ix_shop_interactions_user_created", table_name="shop_interactions")
    op.drop_table("shop_interactions")
    sa.Enum(name="shop_interaction_outcome").drop(op.get_bind(), checkfirst=True)
