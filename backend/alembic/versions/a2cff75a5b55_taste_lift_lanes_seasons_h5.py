"""Вкус долей: p/e/ê/n + линия профиля + год захода сезона (H5, K-LEAK, SEAS, M14; план ленты 25.09)

- `user_category_taste`: колонки `lane` (ADULT / KIDS_DAROM / KIDS_SHOP), `season_year` (год
  захода сезона: зима 2026 — декабрь 2026 и январь–февраль 2027), `p`, `e`, `e_hat`, `n`; ключ
  становится (user, lane, category, season, season_year).
- `user_store_taste`: `lane`, `p`, `e`, `e_hat`, `n`; ключ (user, lane, store).
- `shop_swipes_left.filtered` — скип сделан под активным фильтром ленты (M14), NULL — неизвестно.

Обе таблицы вкуса — производные агрегаты, которые ночной крон `recompute_taste_profiles`
пересчитывает из сырья за 90 дней. Прежние строки новых чисел не несут и под новый ключ не
раскладываются (линии и года захода в них нет), поэтому миграция их СНОСИТ: первая же ночь
собирает таблицы заново. Память прошедших сезонов на альфе тоньше дня: сбор сигналов включён
28.08, так что прошлым заходом была только последняя неделя лета.

Revision ID: a2cff75a5b55
Revises: 43432f3470ca
Create Date: 2026-09-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a2cff75a5b55"
down_revision = "43432f3470ca"
branch_labels = None
depends_on = None

_H5_COLS = ("p", "e", "e_hat", "n")


def upgrade() -> None:
    op.execute("DELETE FROM user_category_taste")
    op.execute("DELETE FROM user_store_taste")

    op.add_column(
        "user_category_taste",
        sa.Column("lane", sa.String(16), nullable=False, server_default="ADULT"),
    )
    op.add_column("user_category_taste", sa.Column("season_year", sa.Integer(), nullable=False))
    op.drop_constraint("user_category_taste_pkey", "user_category_taste", type_="primary")
    op.create_primary_key(
        "user_category_taste_pkey",
        "user_category_taste",
        ["user_id", "lane", "category_key", "season", "season_year"],
    )

    op.add_column(
        "user_store_taste",
        sa.Column("lane", sa.String(16), nullable=False, server_default="ADULT"),
    )
    op.drop_constraint("user_store_taste_pkey", "user_store_taste", type_="primary")
    op.create_primary_key(
        "user_store_taste_pkey", "user_store_taste", ["user_id", "lane", "store_id"]
    )

    for table in ("user_category_taste", "user_store_taste"):
        for col in _H5_COLS:
            op.add_column(table, sa.Column(col, sa.Float(), nullable=False, server_default="0"))

    op.add_column("shop_swipes_left", sa.Column("filtered", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("shop_swipes_left", "filtered")

    # Строки разных линий и годов захода под старый ключ не складываются — агрегаты производные,
    # ночной пересчёт старого кода соберёт их заново.
    op.execute("DELETE FROM user_category_taste")
    op.execute("DELETE FROM user_store_taste")
    for table in ("user_category_taste", "user_store_taste"):
        for col in _H5_COLS:
            op.drop_column(table, col)

    op.drop_constraint("user_store_taste_pkey", "user_store_taste", type_="primary")
    op.create_primary_key("user_store_taste_pkey", "user_store_taste", ["user_id", "store_id"])
    op.drop_column("user_store_taste", "lane")

    op.drop_constraint("user_category_taste_pkey", "user_category_taste", type_="primary")
    op.create_primary_key(
        "user_category_taste_pkey",
        "user_category_taste",
        ["user_id", "category_key", "season"],
    )
    op.drop_column("user_category_taste", "season_year")
    op.drop_column("user_category_taste", "lane")
