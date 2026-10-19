"""SWAP 2.0, волна 0 (m3): кредиты, тариф и источник оплаты в журнале расхода.

Спека §2.1–§2.3. Строка на каждый вызов провайдера с кредитами fashn по режиму (balanced = 2,
а «Деньги» до волны 0 считали один кредит на вызов), частью бюджета, периодом, тарифом и
источником оплаты. Старые строки не бэкфиллятся: `credits = 0`, нынешние пользователи получают
свежие счётчики 2.0 (владелец 19.10), деньги считают старые строки по режиму.

`credits NOT NULL DEFAULT 0` — быстрый дефолт Postgres ≥ 11, без перезаписи таблицы.

Откат: колонки и индекс снимаются.

Revision ID: 1ae9796429c7
Revises: e0c911ecd39b
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "1ae9796429c7"
down_revision = "e0c911ecd39b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("feature_usage", sa.Column("provider", sa.String(16)))
    op.add_column("feature_usage", sa.Column("model", sa.String(48)))
    op.add_column(
        "feature_usage",
        sa.Column("credits", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.add_column("feature_usage", sa.Column("part", sa.String(16)))
    op.add_column("feature_usage", sa.Column("period_key", sa.String(10)))
    op.add_column("feature_usage", sa.Column("plan", sa.String(8)))
    op.add_column("feature_usage", sa.Column("funding", sa.String(8)))
    op.add_column("feature_usage", sa.Column("cost_usd_micro", sa.BigInteger()))
    op.create_index(
        "ix_feature_usage_user_period_part",
        "feature_usage",
        ["user_id", "period_key", "part"],
        postgresql_where=sa.text("period_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_feature_usage_user_period_part", table_name="feature_usage")
    for name in (
        "cost_usd_micro",
        "funding",
        "plan",
        "period_key",
        "part",
        "credits",
        "model",
        "provider",
    ):
        op.drop_column("feature_usage", name)
