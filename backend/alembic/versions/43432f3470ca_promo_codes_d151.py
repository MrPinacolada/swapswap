"""promo_codes + points_tx_type += PROMO + admin_audit_action += PROMO_CODE_* (D-151, 2026-09-24).

Одноразовые промокоды на баллы. В таблице — HMAC кода и last4, самого кода нет.

`ALTER TYPE ... ADD VALUE` допустим внутри транзакции на PG12+, пока новое значение не
используется в этой же транзакции (прецеденты c7a4e9b21f36, a5df84339801) — здесь не используется.

Revision ID: 43432f3470ca
Revises: 9f31f11b8c42
Create Date: 2026-09-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "43432f3470ca"
down_revision = "9f31f11b8c42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE points_tx_type ADD VALUE IF NOT EXISTS 'PROMO'")
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'PROMO_CODE_CREATED'")
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'PROMO_CODE_REVOKED'")
    op.create_table(
        "promo_codes",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_last4", sa.String(4), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "redeemed_by_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("points > 0", name="ck_promo_codes_points_positive"),
        sa.UniqueConstraint("code_hash", name="promo_codes_code_hash_key"),
    )
    op.create_index("ix_promo_codes_redeemed_by_id", "promo_codes", ["redeemed_by_id"])


def downgrade() -> None:
    # Значения enum не удаляются (прецедент b7d2e4f19c53: пересоздание типа на живом журнале
    # опаснее лишнего значения). Строки PROMO в журнале баллов остаются — журнал append-only.
    op.drop_index("ix_promo_codes_redeemed_by_id", table_name="promo_codes")
    op.drop_table("promo_codes")
