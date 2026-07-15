"""D-56: нижнее бельё нельзя отдавать (гигиена) — ретирование категории UNDER_UNDERWEAR.

Порядок (паттерн D-44):
1) живые вещи в категории → REJECTED с человекочитаемой причиной (в ленту не попадают);
   RESERVED не трогаем — сделка уже согласована, пусть довершится;
2) ВСЕ оставшиеся вещи (история: HANDED_OVER/REJECTED/RESERVED) → перемап на UNDER_SLEEPWEAR,
   чтобы FK (RESTRICT) не мешал удалению ключа;
3) DELETE ключа — пикер/фильтры больше его не увидят (сид ключи не удаляет by design).

Revision ID: a1c9e7f2b8d4
Revises: f3b8d2c091a4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a1c9e7f2b8d4"
down_revision: str | None = "f3b8d2c091a4"
branch_labels = None
depends_on = None

_REASON = (
    "Нижнее бельё нельзя передавать по правилам сообщества (гигиена). "
    "Загляни в Правила сообщества, чтобы узнать подробнее."
)


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE items SET status = 'REJECTED', rejected_reason = :reason "
            "WHERE category_id = (SELECT id FROM categories WHERE key = 'UNDER_UNDERWEAR') "
            "AND status IN ('PENDING', 'NEEDS_REVIEW', 'ACTIVE', 'PENDING_ACCEPTANCE', "
            "'CHARITY_PENDING')"
        ).bindparams(reason=_REASON)
    )
    op.execute(
        "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = 'UNDER_SLEEPWEAR') "
        "WHERE category_id = (SELECT id FROM categories WHERE key = 'UNDER_UNDERWEAR')"
    )
    op.execute("DELETE FROM categories WHERE key = 'UNDER_UNDERWEAR'")


def downgrade() -> None:
    # Ключ восстанавливается (перемап истории обратно невозможен — данные о принадлежности
    # к белью потеряны сознательно; REJECTED-вещи остаются REJECTED).
    op.execute(
        "INSERT INTO categories (key, name, group_key, base_price_points, sort_order, size_scale) "
        "VALUES ('UNDER_UNDERWEAR', 'Бельё', 'UNDERWEAR_HOME', 3, 999, 'APPAREL') "
        "ON CONFLICT (key) DO NOTHING"
    )
