"""D-138 (draft): раздел «Деньги» в CRM — таблицы ввода и журналы расхода.

Шесть таблиц под лист Excel «SWAP — деньги», который владелец вёл руками:

- `acquisition_spend` — «Реклама и офлайн»: траты на привлечение по каналам;
- `fixed_costs` — «Постоянные»: сервер, VDS, подписки. Становится ИСТОЧНИКОМ ПРАВДЫ для
  «Постоянных» в отчёте о себестоимости (D-136); `COST_INFRA_MONTHLY_RUB` остаётся фолбэком
  на пустую таблицу;
- `founder_hours_log` — «Часы»: труд владельца, главная цифра «часов на переданную вещь»;
- `money_settings` — единичные вводимые числа («Готовы вложить всего»);
- `feature_usage` — append-only журнал платных вызовов по фичам. Нужен потому, что боевые
  таблицы историю не держат: образы дня чистятся через 14 дней, у ручной примерки нет даты
  прогона, `moderation_meta.usage` копится по вещи. Сетка «Фичи × месяц» строится по нему;
- `feature_quota_hits` — «упёрлись в лимит»: (человек, фича, MSK-день), один раз в день.

Сид `fixed_costs` — две строки, суммарно те же 2800 ₽/мес, что сейчас в env (D-136): Timeweb
2200 и VDS в Казахстане 600. Обе — реальные сущности, а не искусственный сплит; хранение S3 сидит
внутри 2200 и отдельной строкой не идёт (BA-гейт 02 §3). Цифра в дашборде после миграции не
прыгает.

Колонки `looks.revealed_at` здесь НЕТ намеренно (07-decisions): источник «впустую» — журнал.

Revision ID: a2b3c4d5e6f7
Revises: c7e4a91b60d3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a2b3c4d5e6f7"
down_revision = "c7e4a91b60d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "acquisition_spend",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("spent_on", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(24), nullable=False),
        sa.Column("title", sa.String(120), nullable=True),
        sa.Column("money_rub", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hours", sa.Numeric(6, 2), nullable=True),
        sa.Column("users_came", sa.Integer(), nullable=True),
        sa.Column("reached_feed", sa.Integer(), nullable=True),
        sa.Column("items_brought", sa.Integer(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_acquisition_spend_spent_on", "acquisition_spend", ["spent_on"])

    op.create_table(
        "fixed_costs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("period", sa.String(8), nullable=False),
        sa.Column("amount_rub", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "founder_hours_log",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("worked_on", sa.Date(), nullable=False),
        sa.Column("activity", sa.String(32), nullable=False),
        sa.Column("hours", sa.Numeric(6, 2), nullable=False),
        sa.Column("items_brought", sa.Integer(), nullable=True),
        sa.Column("items_listed", sa.Integer(), nullable=True),
        sa.Column("handed_14d", sa.Integer(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_founder_hours_log_worked_on", "founder_hours_log", ["worked_on"])

    op.create_table(
        "money_settings",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("value_int", sa.BigInteger(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "feature_usage",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("feature", sa.String(32), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_feature_usage_feature_created", "feature_usage", ["feature", "created_at"])
    # Один показ образа дня на образ: `POST /wardrobe/daily/revealed` пишет
    # `INSERT … ON CONFLICT DO NOTHING`, и два параллельных запроса не дают двух строк (ревью 14
    # N-6). Частичный — остальные значения `feature` (`daily_look`, `tryon_look`) на один `ref_id`
    # пишут по строке на ПРОГОН, и им уникальность противопоказана.
    op.create_index(
        "uq_feature_usage_daily_look_revealed_ref",
        "feature_usage",
        ["feature", "ref_id"],
        unique=True,
        postgresql_where=sa.text("feature = 'daily_look_revealed'"),
    )

    op.create_table(
        "feature_quota_hits",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("feature", sa.String(32), primary_key=True),
        sa.Column("hit_on", sa.Date(), primary_key=True),
    )
    op.create_index(
        "ix_feature_quota_hits_feature_hit_on", "feature_quota_hits", ["feature", "hit_on"]
    )

    # Сид: те же 2800 ₽/мес, что в `cost_infra_monthly_rub` (D-136), только по строкам.
    op.execute(
        sa.text(
            "INSERT INTO fixed_costs (title, period, amount_rub) VALUES "
            "('Timeweb: сервер, S3, трафик', 'monthly', 2200), "
            "('VDS в Казахстане', 'monthly', 600)"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_feature_quota_hits_feature_hit_on", table_name="feature_quota_hits")
    op.drop_table("feature_quota_hits")
    op.drop_index("uq_feature_usage_daily_look_revealed_ref", table_name="feature_usage")
    op.drop_index("ix_feature_usage_feature_created", table_name="feature_usage")
    op.drop_table("feature_usage")
    op.drop_table("money_settings")
    op.drop_index("ix_founder_hours_log_worked_on", table_name="founder_hours_log")
    op.drop_table("founder_hours_log")
    op.drop_table("fixed_costs")
    op.drop_index("ix_acquisition_spend_spent_on", table_name="acquisition_spend")
    op.drop_table("acquisition_spend")
