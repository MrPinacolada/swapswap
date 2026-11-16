"""m22: повод оплаты в платеже (`payments.trigger`).

Спека `docs/research/audience-demand-2026-11-15/SPEC-0-1.md`, шаг 1.2. Повод экрана оплаты
(стена, Нить, примерки…) до сих пор жил только в событии `access_payment_created` и терялся к
моменту оплаты: воронку «повод → оплата» посчитать было не из чего. Колонка nullable, без
бэкфилла: старые платежи и сайт повода не знают.

Откат: колонка снимается.

Revision ID: a3c8e1f52d94
Revises: e2a7c4f9d1b3
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a3c8e1f52d94"
down_revision = "e2a7c4f9d1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("trigger", sa.String(16)))


def downgrade() -> None:
    op.drop_column("payments", "trigger")
