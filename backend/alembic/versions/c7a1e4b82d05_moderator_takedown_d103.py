"""DealCancelReason.MODERATOR_TAKEDOWN (D-102) — модератор снял вещь из ленты.

Причина обязана быть отличима в базе, потому что на ней стоит АМНИСТИЯ РЕЙТИНГА. У takedown
`cancelled_by` остаётся NULL (инициатор — не сторона сделки, и квоту честных отмен такая отмена
не расходует никому), а общий предикат `rating_service._rating_value` читает NULL как молчание
и штрафует ОБЕИХ. Без отдельного значения хозяйка и получательница получали бы просадку
рейтинга за административное решение.

Revision ID: c7a1e4b82d05
Revises: b5d9e0c31f27
"""

from __future__ import annotations

from alembic import op

revision = "c7a1e4b82d05"
down_revision = "b5d9e0c31f27"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE допустим в транзакции на PG12+, ПОКА новое значение не используется в этой же
    # транзакции (прецедент: e2f4b90ad713, a3f8c2d91e06) — backfill-строк здесь нет.
    op.execute("ALTER TYPE deal_cancel_reason ADD VALUE IF NOT EXISTS 'MODERATOR_TAKEDOWN'")


def downgrade() -> None:
    # PG не умеет DROP VALUE у enum; значение остаётся — безвредно (строки с ним просто
    # перестанут создаваться на старом коде).
    pass
