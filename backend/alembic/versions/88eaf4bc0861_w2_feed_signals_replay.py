"""SWAP 2.0, волна 2 (w2-m1): поля для реплея вертикальной ленты и отмена крестика.

Спека `11-wave2-spec.md` 6.1 (в v1 стояло «миграций нет» — гейт data-scientist 20.10 показал, что без
этих колонок реплей весов через 3 недели не собирается):

1. `shop_interactions` += exit_v (скорость жеста, pt/с — по ней весит пролистывание, решение
   владельца 20.10), reason_kind (строка «почему» на карточке).
2. `shop_views` += explore, page, source, reason_kind, exit_v.
3. `shop_out_clicks` += explore (без человека, D-60/D-183 не задеты).
4. `shop_interaction_outcome` += UNSKIP — `reclaim` гасит им скип пары. `ADD VALUE IF NOT EXISTS`
   в обычной транзакции: значение в этой ревизии не используется (как `e1271750f4da`).

Все колонки nullable без default и без CHECK (большие таблицы, значения валидирует Pydantic).
Откат: колонки снимаются; значение enum остаётся (Postgres его не удаляет, лишнее безвредно).

Revision ID: 88eaf4bc0861
Revises: e1271750f4da
Create Date: 2026-10-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "88eaf4bc0861"
down_revision = "e1271750f4da"
branch_labels = None
depends_on = None

_INTERACTIONS = (("exit_v", sa.Integer()), ("reason_kind", sa.String(12)))
_VIEWS = (
    ("explore", sa.Boolean()),
    ("page", sa.SmallInteger()),
    ("source", sa.String(16)),
    ("reason_kind", sa.String(12)),
    ("exit_v", sa.Integer()),
)


def upgrade() -> None:
    for name, type_ in _INTERACTIONS:
        op.add_column("shop_interactions", sa.Column(name, type_, nullable=True))
    for name, type_ in _VIEWS:
        op.add_column("shop_views", sa.Column(name, type_, nullable=True))
    op.add_column("shop_out_clicks", sa.Column("explore", sa.Boolean(), nullable=True))
    op.execute("ALTER TYPE shop_interaction_outcome ADD VALUE IF NOT EXISTS 'UNSKIP'")


def downgrade() -> None:
    op.drop_column("shop_out_clicks", "explore")
    for name, _type in reversed(_VIEWS):
        op.drop_column("shop_views", name)
    for name, _type in reversed(_INTERACTIONS):
        op.drop_column("shop_interactions", name)
