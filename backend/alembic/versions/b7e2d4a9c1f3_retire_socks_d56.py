"""D-56 (амендмент): носки нельзя отдавать (гигиена, даже новые) — колготки остаются.

UNDER_SOCKS («Носки и колготки») ретируется; вместо неё UNDER_TIGHTS («Колготки»).
Живые вещи в старой категории могли быть и носками, и колготками — по-честному их не
различить, поэтому: живые → REJECTED с recoverable-подсказкой «если это колготки — выложи
заново», история → перемап на UNDER_TIGHTS (FK RESTRICT), ключ удаляется.

Revision ID: b7e2d4a9c1f3
Revises: a1c9e7f2b8d4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b7e2d4a9c1f3"
down_revision: str | None = "a1c9e7f2b8d4"
branch_labels = None
depends_on = None

_REASON = (
    "Носки нельзя передавать по правилам сообщества (гигиена). "
    "Если это колготки — выложи вещь заново в категории «Колготки»."
)


def upgrade() -> None:
    # Целевая категория нужна ДО перемапа (сид бежит после миграций); sort_order поправит сид.
    op.execute(
        "INSERT INTO categories (key, name, group_key, base_price_points, sort_order) "
        "VALUES ('UNDER_TIGHTS', 'Колготки', 'UNDERWEAR_HOME', 3, 999) "
        "ON CONFLICT (key) DO NOTHING"
    )
    op.execute(
        sa.text(
            "UPDATE items SET status = 'REJECTED', rejected_reason = :reason "
            "WHERE category_id = (SELECT id FROM categories WHERE key = 'UNDER_SOCKS') "
            "AND status IN ('PENDING', 'NEEDS_REVIEW', 'ACTIVE', 'PENDING_ACCEPTANCE', "
            "'CHARITY_PENDING')"
        ).bindparams(reason=_REASON)
    )
    op.execute(
        "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = 'UNDER_TIGHTS') "
        "WHERE category_id = (SELECT id FROM categories WHERE key = 'UNDER_SOCKS')"
    )
    op.execute("DELETE FROM categories WHERE key = 'UNDER_SOCKS'")


def downgrade() -> None:
    op.execute(
        "INSERT INTO categories (key, name, group_key, base_price_points, sort_order) "
        "VALUES ('UNDER_SOCKS', 'Носки и колготки', 'UNDERWEAR_HOME', 3, 999) "
        "ON CONFLICT (key) DO NOTHING"
    )
