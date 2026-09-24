"""admin_audit_action += SHOP_STORE_TOGGLED, SHOP_SYNC_REQUESTED, SHOP_CATEGORY_DECIDED

Раздел «Магазины» в CRM (D-0.36, 08-ui-final §3). Три действия модератора, по которым через
месяц спросят «кто и когда»: выключение магазина гасит его каталог у всех пользователей разом,
ручное снятие фида дёргает сеть партнёра и переписывает каталог, решение по узлу категорий
меняет, что видят в ленте (и подхватывается всеми следующими снятиями автоматом).

Отдельной миграцией, а не правкой предыдущей (прецеденты f3c8b1d27a54, c3e5a7192d48).
ADD VALUE допустим внутри транзакции на PG12+; значения в этой же миграции не используются.

Revision ID: b7d2e4f19c53
Revises: e5b2d7c81f39
"""

from __future__ import annotations

from alembic import op

revision = "b7d2e4f19c53"
down_revision = "e5b2d7c81f39"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for value in ("SHOP_STORE_TOGGLED", "SHOP_SYNC_REQUESTED", "SHOP_CATEGORY_DECIDED"):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живом журнале опаснее, чем оставить лишнее значение (D-112: откат — через бэкап).
    pass
