"""promo_campaigns + promo_campaign_redemptions + admin_audit_action += PROMO_CAMPAIGN_* (D-166).

Промокоды для листовок: один код на многих, каждому один раз. Код — HMAC для поиска и шифротекст
для показа владельцу (`models/promo_campaign.py`).

`ALTER TYPE ... ADD VALUE` внутри транзакции допустим на PG12+, пока значение в ней не
используется (прецедент 43432f3470ca) — здесь не используется.

Revision ID: b6e2d8f41a07
Revises: e3a7c5d19b42
Create Date: 2026-09-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b6e2d8f41a07"
down_revision = "e3a7c5d19b42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for value in (
        "PROMO_CAMPAIGN_CREATED",
        "PROMO_CAMPAIGN_REVOKED",
        "PROMO_CAMPAIGN_CODE_REVEALED",
    ):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")
    op.create_table(
        "promo_campaigns",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_last4", sa.String(4), nullable=False),
        sa.Column("code_cipher", sa.String(128), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_redemptions", sa.Integer(), nullable=False),
        sa.Column("daily_max_redemptions", sa.Integer(), nullable=False),
        sa.Column("redemptions_count", sa.Integer(), server_default="0", nullable=False),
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
        sa.CheckConstraint("points > 0", name="ck_promo_campaigns_points_positive"),
        sa.CheckConstraint(
            "max_redemptions BETWEEN 1 AND 1000", name="ck_promo_campaigns_max_redemptions"
        ),
        sa.CheckConstraint(
            "daily_max_redemptions BETWEEN 1 AND max_redemptions",
            name="ck_promo_campaigns_daily_max",
        ),
        sa.CheckConstraint(
            "redemptions_count BETWEEN 0 AND max_redemptions",
            name="ck_promo_campaigns_redemptions_count",
        ),
        sa.UniqueConstraint("code_hash", name="promo_campaigns_code_hash_key"),
    )
    op.create_table(
        "promo_campaign_redemptions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "campaign_id",
            sa.BigInteger(),
            sa.ForeignKey("promo_campaigns.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.CheckConstraint("points > 0", name="ck_promo_campaign_redemptions_points_positive"),
        sa.UniqueConstraint("campaign_id", "user_id", name="uq_promo_campaign_redemption_user"),
    )
    op.create_index(
        "ix_promo_campaign_redemptions_campaign_created",
        "promo_campaign_redemptions",
        ["campaign_id", "created_at"],
    )
    op.create_index("ix_promo_campaign_redemptions_user", "promo_campaign_redemptions", ["user_id"])


def downgrade() -> None:
    # Значения enum не удаляются (прецедент 43432f3470ca). Строки PROMO в журнале баллов остаются —
    # журнал append-only.
    op.drop_index("ix_promo_campaign_redemptions_user", table_name="promo_campaign_redemptions")
    op.drop_index(
        "ix_promo_campaign_redemptions_campaign_created", table_name="promo_campaign_redemptions"
    )
    op.drop_table("promo_campaign_redemptions")
    op.drop_table("promo_campaigns")
