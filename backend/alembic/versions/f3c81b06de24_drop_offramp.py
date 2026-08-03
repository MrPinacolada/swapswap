"""Снятие §6 off-ramp (D-51 ретайрится).

Владелец 2026-08-03: предложение «передать в благотворительность / оставить / убрать» убрано с
карточки, а следом и с бэка — «убирать, если не юзаем». Ночной воркер больше не ставит флаг,
ручка `/items/{id}/handoff` удалена, WS-событие `item:handoff_offer` не шлётся.

Колонки механизма предложения (флаг, время, счётчик показов, версия копии) дропаем: они питали
только эту петлю и без неё превращаются в мёртвое состояние, которое следующий читатель кода
примет за живую фичу.

ЧТО ОСТАЁТСЯ НАМЕРЕННО:
  • `items.charity_intent_at` — след решения живого человека; новых не появится, стирать нечем.
  • `ItemStatus.CHARITY_PENDING` — PostgreSQL не умеет DROP VALUE у enum, и уже проставленные
    строки обязаны читаться. На экране «Мои вещи» они живут в сегменте «История».

Revision ID: f3c81b06de24
Revises: e2f4b90ad713
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f3c81b06de24"
down_revision = "e2f4b90ad713"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("items", "needs_handoff")
    op.drop_column("items", "handoff_offered_at")
    op.drop_column("items", "handoff_offer_count")
    op.drop_column("items", "handoff_offer_version")


def downgrade() -> None:
    op.add_column(
        "items",
        sa.Column("needs_handoff", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("items", sa.Column("handoff_offered_at", sa.DateTime(timezone=True)))
    op.add_column(
        "items",
        sa.Column("handoff_offer_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("items", sa.Column("handoff_offer_version", sa.String(length=16)))
