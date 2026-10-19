"""SWAP 2.0, волна 0 (m12): новые значения enum — отмена при закрытии платформы и аудит CRM.

1. `deal_cancel_reason += PLATFORM_SHUTDOWN` — день релиза 2.0, живые сделки отменяются через
   `deal_service` с возвратом холдов (план §6). Заводится заранее: значение, добавленное
   `ALTER TYPE … ADD VALUE`, нельзя использовать в той же транзакции.
2. `admin_audit_action += NOTIFY_TARGET_TOGGLED, WARDROBE_PHOTO_VIEW` — HR5 2026-10-19
   (auth M-4, data M-5).

`ADD VALUE IF NOT EXISTS` в обычной транзакции ревизии (как `b2d4f6081c37`): значения в ней не
используются.

Откат: no-op — Postgres не удаляет значения из enum; лишнее значение безвредно.

Revision ID: 027589e52391
Revises: ef4e651ebd1e
Create Date: 2026-10-19
"""

from __future__ import annotations

from alembic import op

revision = "027589e52391"
down_revision = "ef4e651ebd1e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE deal_cancel_reason ADD VALUE IF NOT EXISTS 'PLATFORM_SHUTDOWN'")
    for value in ("NOTIFY_TARGET_TOGGLED", "WARDROBE_PHOTO_VIEW"):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # Postgres не умеет удалять значение из enum без пересоздания типа; лишнее значение никому
    # не мешает, а пересоздание `deal_cancel_reason` переписало бы `deals` целиком.
    pass
