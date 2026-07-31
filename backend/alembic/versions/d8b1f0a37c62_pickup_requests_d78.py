"""D-78: pickup_requests — заявка на выездной сбор вещей с публичной формы лендинга.

Заявка приходит БЕЗ авторизации, поэтому ни FK на users, ни IP-колонок тут нет (связь с
аккаунтом — LEFT JOIN по телефону только в admin-ответе, IP-антиабьюз эфемерный в Valkey).
Разбирается в CRM: NEW → CONTACTED → SCHEDULED → COMPLETED, DECLINED из любого нетерминального.
Ретеншн — 90 дней после resolved_at (workers/retention.purge_pickup_requests).

Revision ID: d8b1f0a37c62
Revises: c3e5a90f4721
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d8b1f0a37c62"
down_revision: str | None = "c3e5a90f4721"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pickup_requests",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("public_ref", sa.String(length=12), nullable=False),
        sa.Column("contact_name", sa.String(length=80), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("district", sa.String(length=80), nullable=True),
        sa.Column(
            "items_estimate",
            sa.Enum("UP_TO_5", "FROM_6_TO_15", "MORE_THAN_15", name="pickup_items_estimate"),
            nullable=False,
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "NEW", "CONTACTED", "SCHEDULED", "COMPLETED", "DECLINED",
                name="pickup_request_status",
            ),
            server_default="NEW",
            nullable=False,
        ),
        sa.Column(
            "captcha_unavailable", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("contacted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decline_reason", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    # public_ref — «номер обращения»: уникальность нужна не для красоты, на неё опирается
    # генератор ref'а (коллизия ловится IntegrityError и ref перевыпускается).
    op.create_index("ix_pickup_requests_public_ref", "pickup_requests", ["public_ref"], unique=True)
    # phone — дедуп повторного сабмита за 24ч + LEFT JOIN на users в CRM.
    op.create_index("ix_pickup_requests_phone", "pickup_requests", ["phone"])
    op.create_index("ix_pickup_requests_status", "pickup_requests", ["status"])
    op.create_index("ix_pickup_request_status_id", "pickup_requests", ["status", "id"])


def downgrade() -> None:
    op.drop_index("ix_pickup_request_status_id", table_name="pickup_requests")
    op.drop_index("ix_pickup_requests_status", table_name="pickup_requests")
    op.drop_index("ix_pickup_requests_phone", table_name="pickup_requests")
    op.drop_index("ix_pickup_requests_public_ref", table_name="pickup_requests")
    op.drop_table("pickup_requests")
    sa.Enum(name="pickup_request_status").drop(op.get_bind())
    sa.Enum(name="pickup_items_estimate").drop(op.get_bind())
