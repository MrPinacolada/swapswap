"""Поведенческие сигналы ленты (docs/architecture/feed-signals.md v1+v2, feed-deck-spec.md §12).

Одной ревизией — всё новое хранилище FR:
- `item_interactions` — пер-юзерный лог решений деки (§3.1) + позиционные колонки §12.1 и
  deck-пара `explore`/`deck_position` (заполняет колода в волне 2); BRIN по created_at —
  будущая крупнейшая таблица (§12.1);
- `user_category_taste` — ночной агрегат вкуса срезами по сезону (§3.2) + лесенка §12.3;
- `users.taste_profile_opt_in` — opt-in Цели 11 (§6), дефолт false;
- `items.dwell_ms_sum`/`dwell_samples`/`zoom_count` — труба A, анонимный агрегат внимания (§3).

Написана руками, не autogenerate (прецедент b4d2f0916ae7: автогенерация предлагает сносить
посторонние индексы).

Revision ID: a3c9e5f17b42
Revises: f4d8b2a91c37
Create Date: 2026-08-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a3c9e5f17b42"
down_revision = "f4d8b2a91c37"
branch_labels = None
depends_on = None

_OUTCOMES = ("FAVORITE", "SKIP", "UNFAVORITE")
_SEASONS = ("WINTER", "SPRING", "SUMMER", "AUTUMN")


def upgrade() -> None:
    outcome = sa.Enum(*_OUTCOMES, name="interaction_outcome")
    outcome.create(op.get_bind(), checkfirst=True)
    season = sa.Enum(*_SEASONS, name="taste_season")
    season.create(op.get_bind(), checkfirst=True)

    # §3.1: сырьё вкуса. user CASCADE (аккаунт умер — сырьё умерло), item SET NULL (ретайр вещи
    # не стирает вкусовой факт), категория — снимком строкой (атомики ретайрятся, D-71).
    # Без unique (user, item): второе настоящее решение после «Пропущенных» (D-31) легитимно.
    op.create_table(
        "item_interactions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id", sa.BigInteger(), sa.ForeignKey("items.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("category_key", sa.String(length=40), nullable=False),
        sa.Column("group_key", sa.String(length=40), nullable=False),
        sa.Column(
            "outcome",
            postgresql.ENUM(*_OUTCOMES, name="interaction_outcome", create_type=False),
            nullable=False,
        ),
        sa.Column("dwell_ms", sa.Integer(), nullable=True),
        sa.Column("photo_views", sa.SmallInteger(), nullable=True),
        sa.Column("zoomed", sa.Boolean(), nullable=True),
        # §12.1: позиция внутри страницы + сквозной номер в сессии; NULL-яются через 14 дней.
        sa.Column("position", sa.SmallInteger(), nullable=True),
        sa.Column("session_seq", sa.SmallInteger(), nullable=True),
        # feed-deck-spec §12: заполняет колода (волна 2); NULL в legacy-режиме.
        sa.Column("explore", sa.Boolean(), nullable=True),
        sa.Column("deck_position", sa.SmallInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_item_interactions_item_id", "item_interactions", ["item_id"])
    op.create_index("ix_item_interactions_user_created", "item_interactions", ["user_id", "created_at"])
    # BRIN: created_at монотонен, таблица append-only и станет крупнейшей в проекте (§12.1).
    op.create_index(
        "ix_item_interactions_created_brin",
        "item_interactions",
        ["created_at"],
        postgresql_using="brin",
    )

    # §3.2 + §12.3: агрегат вкуса, композитный PK (user, category, season) — upsert-ключ.
    op.create_table(
        "user_category_taste",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("category_key", sa.String(length=40), primary_key=True),
        sa.Column(
            "season",
            postgresql.ENUM(*_SEASONS, name="taste_season", create_type=False),
            primary_key=True,
        ),
        sa.Column("group_key", sa.String(length=40), nullable=False),
        sa.Column("favorite_rate", sa.Float(), nullable=False),
        sa.Column("skip_rate", sa.Float(), nullable=False),
        sa.Column("dwell_avg_ms", sa.Float(), nullable=True),
        sa.Column("zoom_rate", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_favorited", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_requested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_completed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_wardrobe", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_cancelled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ladder_disputed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("taste_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    # §6: opt-in Цели 11, дефолт false — профиль не условие пользования лентой.
    op.add_column(
        "users",
        sa.Column("taste_profile_opt_in", sa.Boolean(), nullable=False, server_default="false"),
    )
    # §3 труба A: анонимный агрегат внимания на вещи (flush из Valkey, паттерн impressions).
    op.add_column(
        "items", sa.Column("dwell_ms_sum", sa.BigInteger(), nullable=False, server_default="0")
    )
    op.add_column(
        "items", sa.Column("dwell_samples", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "items", sa.Column("zoom_count", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("items", "zoom_count")
    op.drop_column("items", "dwell_samples")
    op.drop_column("items", "dwell_ms_sum")
    op.drop_column("users", "taste_profile_opt_in")
    op.drop_table("user_category_taste")
    op.drop_index("ix_item_interactions_created_brin", table_name="item_interactions")
    op.drop_index("ix_item_interactions_user_created", table_name="item_interactions")
    op.drop_index("ix_item_interactions_item_id", table_name="item_interactions")
    op.drop_table("item_interactions")
    sa.Enum(name="taste_season").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="interaction_outcome").drop(op.get_bind(), checkfirst=True)
