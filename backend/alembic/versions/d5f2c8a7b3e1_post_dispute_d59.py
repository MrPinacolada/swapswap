"""D-59: пост-спор для авто-закрытых сделок (T6).

deals += settled_by/settled_at (кем и когда сделка доведена до COMPLETED; NULL у закрытых до
фичи — их окно всё равно прошло) + post_dispute_* (флаг/причина/вердикт — статус и деньги при
открытии НЕ трогаются, только модераторская очередь).

Revision ID: d5f2c8a7b3e1
Revises: c3f8a1b6d9e2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d5f2c8a7b3e1"
down_revision: str | None = "c3f8a1b6d9e2"
branch_labels = None
depends_on = None

_SETTLED_BY = sa.Enum("RECEIVER", "AUTO", "ADMIN", name="deal_settled_by")
_OUTCOME = sa.Enum("REJECTED", "FRAUD_CONFIRMED", name="post_dispute_outcome")


def upgrade() -> None:
    _SETTLED_BY.create(op.get_bind(), checkfirst=True)
    _OUTCOME.create(op.get_bind(), checkfirst=True)
    op.add_column("deals", sa.Column("settled_by", _SETTLED_BY, nullable=True))
    op.add_column("deals", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "deals", sa.Column("post_dispute_opened_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("deals", sa.Column("post_dispute_reason", sa.Text(), nullable=True))
    op.add_column(
        "deals", sa.Column("post_dispute_resolved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("deals", sa.Column("post_dispute_outcome", _OUTCOME, nullable=True))


def downgrade() -> None:
    for col in (
        "post_dispute_outcome",
        "post_dispute_resolved_at",
        "post_dispute_reason",
        "post_dispute_opened_at",
        "settled_at",
        "settled_by",
    ):
        op.drop_column("deals", col)
    _OUTCOME.drop(op.get_bind(), checkfirst=True)
    _SETTLED_BY.drop(op.get_bind(), checkfirst=True)
