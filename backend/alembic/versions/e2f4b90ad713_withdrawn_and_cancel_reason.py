"""ItemStatus.WITHDRAWN + причина/автор отмены сделки + флаг амнистии рейтинга.

Две связанные правки, которые обязаны ехать ОДНОЙ ревизией: `cascade_delete_item` после этого
релиза переводит вещь в WITHDRAWN и закрывает её сделки с `cancel_reason=OWNER_WITHDREW` —
если приедет только половина, снятие вещи упадёт на первой же записи в несуществующую колонку.

Зачем WITHDRAWN. Раньше «убрать вещь» делало `session.delete(item)`, и строка исчезала
физически. Вместе с ней вещь пропадала из ЗНАМЕНАТЕЛЯ 72ч-метрики ликвидности
(`count(*) FROM items WHERE activated_at IS NOT NULL`) — то есть каждый развалившийся кейс,
закрытый снятием, метрику не ухудшал, а улучшал. Строка обязана пережить снятие.

Зачем cancel_reason / cancelled_by / rating_exempt. Все пути отмены оставляли в базе
НЕОТЛИЧИМЫЕ строки (`accepted_at NOT NULL` + `status=CANCELLED` + `disputed_at NULL`), и
знаменатель рейтинга физически не мог отделить «контрагентка передумала» от «оба промолчали
72 часа». Без этих полей правило «чужая отмена не идёт в мой знаменатель» не выразимо.

ИСТОРИЮ НЕ ВОССТАНОВИТЬ: вещи, снятые до этого релиза, удалены вместе с `activated_at`.
Ликвидность за весь период до релиза остаётся завышенной, и данных, чтобы это починить, нет.
День релиза — точка разрыва ряда, до/после напрямую не сравнивать.

Revision ID: e2f4b90ad713
Revises: c1a7d3f80b56
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e2f4b90ad713"
down_revision = "c1a7d3f80b56"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE допустим в транзакции на PG12+, ПОКА новое значение не используется в этой же
    # транзакции — поэтому здесь нет ни одного backfill-UPDATE с 'WITHDRAWN'.
    op.execute("ALTER TYPE item_status ADD VALUE IF NOT EXISTS 'WITHDRAWN'")

    deal_cancel_reason = sa.Enum(
        "GIVER_DECLINE",
        "INSUFFICIENT_BALANCE",
        "REQUEST_TIMEOUT",
        "USER_CANCEL_PRE_MEET",
        "USER_CANCEL_POST_CONFIRM",
        "AGREED_TIMEOUT",
        "DISPUTE_RECEIVER",
        "OWNER_WITHDREW",
        name="deal_cancel_reason",
    )
    deal_cancel_reason.create(op.get_bind(), checkfirst=True)

    op.add_column("deals", sa.Column("cancelled_by", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_deals_cancelled_by_users",
        "deals",
        "users",
        ["cancelled_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("deals", sa.Column("cancel_reason", deal_cancel_reason, nullable=True))
    # server_default остаётся в схеме: строки, закрытые до релиза, обязаны читаться как
    # «амнистии не было» — иначе прошлые отмены задним числом выпали бы из знаменателя.
    op.add_column(
        "deals",
        sa.Column("rating_exempt", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    # Предикат знаменателя рейтинга бьёт по (cancelled_by, rating_exempt), а счётчик квоты —
    # по (cancelled_by, rating_exempt, cancelled_at). Оба узкие и частичные: строк с непустым
    # cancelled_by заметно меньше, чем сделок.
    op.create_index(
        "ix_deals_cancelled_by",
        "deals",
        ["cancelled_by", "cancelled_at"],
        postgresql_where=sa.text("cancelled_by IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_deals_cancelled_by", table_name="deals")
    op.drop_column("deals", "rating_exempt")
    op.drop_column("deals", "cancel_reason")
    op.drop_constraint("fk_deals_cancelled_by_users", "deals", type_="foreignkey")
    op.drop_column("deals", "cancelled_by")
    sa.Enum(name="deal_cancel_reason").drop(op.get_bind(), checkfirst=True)
    # item_status.WITHDRAWN не откатываем: PostgreSQL не умеет DROP VALUE у enum. Значение
    # останется в типе — это безвредно, код после отката его просто не использует.
