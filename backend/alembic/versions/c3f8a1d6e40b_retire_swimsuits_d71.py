"""D-71 (owner 2026-07-25): купальники нельзя отдавать (гигиена — надеваются на голое тело, как
бельё). SWIM_SWIMSUITS («Купальники») ретируется; пляжная одежда (SWIM_BEACHWEAR — парео/туники,
надеваются ПОВЕРХ) остаётся разрешённой. Живые вещи-купальники → REJECTED с подсказкой; история →
перемап на SWIM_BEACHWEAR (FK), ключ удаляется. Нейромодерация теперь помечает купальник prohibited
(services/moderation.py) — тем же правилом, что бельё/носки (D-56).

Зеркалит b7e2d4a9c1f3 (retire socks). Сид больше не вставляет SWIM_SWIMSUITS.

Revision ID: c3f8a1d6e40b
Revises: d4e6a1b8c2f5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3f8a1d6e40b"
down_revision: str | None = "d4e6a1b8c2f5"
branch_labels = None
depends_on = None

_REASON = (
    "Купальники нельзя передавать по правилам сообщества (гигиена). "
    "Пляжную одежду, которую надевают поверх, отдавать можно."
)


def upgrade() -> None:
    # Живые купальники → REJECTED (recoverable-подсказка). RESERVED/HANDED_OVER не трогаем — они
    # перемапятся на SWIM_BEACHWEAR ниже, чтобы FK не упал после DELETE (как в socks-миграции).
    op.execute(
        sa.text(
            "UPDATE items SET status = 'REJECTED', rejected_reason = :reason "
            "WHERE category_id = (SELECT id FROM categories WHERE key = 'SWIM_SWIMSUITS') "
            "AND status IN ('PENDING', 'NEEDS_REVIEW', 'ACTIVE', 'PENDING_ACCEPTANCE', "
            "'CHARITY_PENDING')"
        ).bindparams(reason=_REASON)
    )
    op.execute(
        "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = 'SWIM_BEACHWEAR') "
        "WHERE category_id = (SELECT id FROM categories WHERE key = 'SWIM_SWIMSUITS')"
    )
    op.execute("DELETE FROM categories WHERE key = 'SWIM_SWIMSUITS'")


def downgrade() -> None:
    op.execute(
        "INSERT INTO categories (key, name, group_key, base_price_points, sort_order) "
        "VALUES ('SWIM_SWIMSUITS', 'Купальники', 'SWIMWEAR', 6, 999) "
        "ON CONFLICT (key) DO NOTHING"
    )
