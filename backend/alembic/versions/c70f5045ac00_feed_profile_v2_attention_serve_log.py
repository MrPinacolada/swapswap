"""user_feature_taste + внимание + серверный лог выдачи (план ленты 25.09, волна C, пакет C1).

- `user_feature_taste` — ночная подложка живого профиля (Ф2): незатухшие на `as_of` суммы
  p / e / n по (человек, линия, признак, значение, сезон). Новая таблица, старые агрегаты вкуса
  (`user_category_taste`, `user_store_taste`) не трогаются — Shop читает их до Ф2b.
- `item_interactions` += `info_opened` (второй экран карточки, внимание) и серверный лог выдачи:
  `page_seq`, `explore_propensity`, `lane`, `variant`, `policy_version`, `client_version`,
  `cold_start_variant` (`explore` / `deck_position` уже есть).
- `shop_interactions` += `info_opened`, снимки `price_band` / `filtered` и тот же лог выдачи плюс
  `deck_position`.

Миграция АДДИТИВНАЯ: только новые nullable-колонки без дефолта (мгновенно, без бэкфилла) и новая
таблица. Старый код с новой схемой работает (колонки ему неизвестны), новый со старой — нет, но
порядок «миграция → backend и worker» обычный; синхронного выката backend + worker (как у D-152)
не требуется.

Revision ID: c70f5045ac00
Revises: 60e6fa623779
Create Date: 2026-09-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c70f5045ac00"
down_revision = "60e6fa623779"
branch_labels = None
depends_on = None

_LOG_COLUMNS = (
    ("page_seq", sa.SmallInteger()),
    ("explore_propensity", sa.Float()),
    ("variant", sa.String(8)),
    ("policy_version", sa.String(24)),
    ("client_version", sa.String(20)),
    ("cold_start_variant", sa.String(16)),
)


def upgrade() -> None:
    # Тип `taste_season` уже создан миграцией user_category_taste — переиспользуем.
    season = postgresql.ENUM(
        "WINTER", "SPRING", "SUMMER", "AUTUMN", name="taste_season", create_type=False
    )
    op.create_table(
        "user_feature_taste",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("lane", sa.String(16), primary_key=True),
        sa.Column("feature", sa.String(24), primary_key=True),
        sa.Column("value", sa.String(96), primary_key=True),
        sa.Column("season", season, primary_key=True),
        sa.Column("p", sa.Float(), nullable=False),
        sa.Column("e", sa.Float(), nullable=False),
        sa.Column("n", sa.Float(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
    )

    op.add_column("item_interactions", sa.Column("info_opened", sa.Boolean(), nullable=True))
    op.add_column("item_interactions", sa.Column("lane", sa.String(16), nullable=True))
    for name, type_ in _LOG_COLUMNS:
        op.add_column("item_interactions", sa.Column(name, type_, nullable=True))

    op.add_column("shop_interactions", sa.Column("info_opened", sa.Boolean(), nullable=True))
    op.add_column("shop_interactions", sa.Column("price_band", sa.SmallInteger(), nullable=True))
    op.add_column("shop_interactions", sa.Column("filtered", sa.Boolean(), nullable=True))
    op.add_column("shop_interactions", sa.Column("deck_position", sa.SmallInteger(), nullable=True))
    for name, type_ in _LOG_COLUMNS:
        op.add_column("shop_interactions", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _type in reversed(_LOG_COLUMNS):
        op.drop_column("shop_interactions", name)
    op.drop_column("shop_interactions", "deck_position")
    op.drop_column("shop_interactions", "filtered")
    op.drop_column("shop_interactions", "price_band")
    op.drop_column("shop_interactions", "info_opened")

    for name, _type in reversed(_LOG_COLUMNS):
        op.drop_column("item_interactions", name)
    op.drop_column("item_interactions", "lane")
    op.drop_column("item_interactions", "info_opened")

    op.drop_table("user_feature_taste")
