"""DealCancelReason.RECEIVER_WITHDRAW (D-97, T1d) — получательница отзывает свою заявку до
принятия. Причина обязана быть отличима в базе: строки с accepted_at NULL и cancel_reason
GIVER_DECLINE / REQUEST_TIMEOUT / RECEIVER_WITHDRAW — три разных исхода одной стадии, и
воронка заявок (D-60) без отдельного значения не отличила бы «сама передумала» от «хозяйка
отказала».

Revision ID: a3f8c2d91e06
Revises: f8c3d1a27b04
"""

from __future__ import annotations

from alembic import op

revision = "a3f8c2d91e06"
down_revision = "f8c3d1a27b04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE допустим в транзакции на PG12+, ПОКА новое значение не используется в этой же
    # транзакции (прецедент: e2f4b90ad713) — backfill-строк здесь нет.
    op.execute("ALTER TYPE deal_cancel_reason ADD VALUE IF NOT EXISTS 'RECEIVER_WITHDRAW'")


def downgrade() -> None:
    # PG не умеет DROP VALUE у enum; значение остаётся — безвредно (строки с ним просто
    # перестанут создаваться на старом коде).
    pass
