"""SWAP 2.0, волна 7 (m19): причина отзыва периода доступа `deleted`.

`27-wave7-spec.md` 1.5 (решение владельца 23.10): при удалении аккаунта живой и оплаченные вперёд
периоды сгорают, возврат денег — по запросу. Причина отзыва — новое значение CHECK. Строки не
меняются; откат возвращает прежний список (строки с `deleted` откат не переживут — сначала их нужно
перевести в `manual`).

Revision ID: b5e1d7c3a9f4
Revises: f4c8d2a6b9e1
Create Date: 2026-10-25
"""

from __future__ import annotations

from alembic import op

revision = "b5e1d7c3a9f4"
down_revision = "f4c8d2a6b9e1"
branch_labels = None
depends_on = None

_NAME = "ck_access_periods_revoke_reason"


def upgrade() -> None:
    op.drop_constraint(_NAME, "access_periods", type_="check")
    op.create_check_constraint(
        _NAME,
        "access_periods",
        "revoke_reason IS NULL OR revoke_reason IN ('refund', 'converted', 'manual', 'deleted')",
    )


def downgrade() -> None:
    op.drop_constraint(_NAME, "access_periods", type_="check")
    op.create_check_constraint(
        _NAME,
        "access_periods",
        "revoke_reason IS NULL OR revoke_reason IN ('refund', 'converted', 'manual')",
    )
