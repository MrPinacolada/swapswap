"""looks.daily_on — образ дня отделён от сохранённого образа (§3.3)

NULL = образ, который человек собрал и сохранил сам (считается в кап `wardrobe_max_looks`).
Дата = предложение автоподбора на эту дату (в кап не входит, в лукбуке не показывается).

⚠️ Написано РУКАМИ. `alembic revision --autogenerate` на этой схеме предложил заодно снести восемь
посторонних индексов — включая УНИКАЛЬНЫЕ `uq_ops_notify_targets_chat` и `uq_ops_notify_targets_user`,
что открыло бы дубли адресатов оповещений. Причина ложных срабатываний — частичные индексы
(`postgresql_where`): автогенерация сравнивает их условие неточно и считает индекс изменившимся.
Вывод на будущее: вывод автогенерации на этой схеме ОБЯЗАТЕЛЬНО вычитывать построчно, а не
применять как есть.

Revision ID: 3a91ab6d167e
Revises: c3e5a7192d48
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3a91ab6d167e"
down_revision: str | None = "c3e5a7192d48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("looks", sa.Column("daily_on", sa.Date(), nullable=True))
    # Частичный: сохранённые образы — подавляющее большинство строк, и в этот индекс им незачем.
    # Обе выборки фичи идут по (юзер, дата): «слейт на сегодня» и «что показывали за последние дни».
    op.create_index(
        "ix_looks_user_daily",
        "looks",
        ["user_id", "daily_on"],
        unique=False,
        postgresql_where=sa.text("daily_on IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_looks_user_daily", table_name="looks", postgresql_where=sa.text("daily_on IS NOT NULL")
    )
    op.drop_column("looks", "daily_on")
