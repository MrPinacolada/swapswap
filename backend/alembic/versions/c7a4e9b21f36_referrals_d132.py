"""referrals_d132 — реферальная регистрация: ссылки, заявки по HMAC номера, исходы

Три таблицы + два значения в `points_tx_type` + `points_transactions.related_referral_id`.
Контракт — docs/architecture/referral-spec.md §2, обоснования — D-132.

Несущая деталь схемы — ПАРТИАЛ-уникальный индекс `UNIQUE(phone_hmac) WHERE status='PENDING'`.
На нём держится last-click-wins: на номер в моменте живёт максимум одна активная заявка, а
повторный переход по ДРУГОЙ ссылке перезаписывает `referral_link_id` той же строки через
ON CONFLICT DO UPDATE. Обычный UNIQUE тут не годится — потреблённые заявки того же номера
остаются в таблице до ретеншна и коллизировали бы с новой.

`ALTER TYPE ... ADD VALUE` допустим внутри транзакции на PG12+, пока новое значение не
ИСПОЛЬЗУЕТСЯ в той же транзакции. Здесь оно только объявляется (прецедент f3c8b1d27a54).

`referrals.claim_id` — ON DELETE SET NULL, а не CASCADE: заявку через 30 дней физически сносит
ретеншн, и исход обязан это пережить, иначе чистка хэшей задним числом стирала бы историю
начислений.

Revision ID: c7a4e9b21f36
Revises: e2a7c5d31f68
Create Date: 2026-09-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c7a4e9b21f36"
down_revision = "e2a7c5d31f68"
branch_labels = None
depends_on = None

# create_type=False: тип создаётся явно (checkfirst) в upgrade(); иначе create_table выпустил бы
# ВТОРОЙ CREATE TYPE и упал с DuplicateObjectError (прецедент b8d3f0a91c47).
referral_claim_status = postgresql.ENUM(
    "PENDING",
    "CONSUMED",
    "EXPIRED",
    "VOID",
    name="referral_claim_status",
    create_type=False,
)
referral_status = postgresql.ENUM(
    "CREDITED",
    "VOID_SELF",
    "VOID_DECLINED",
    "VOID_REFERRER_GONE",
    "VOID_CAP_EXCEEDED",
    "VOID_FRAUD",
    name="referral_status",
    create_type=False,
)


def upgrade() -> None:
    op.execute("ALTER TYPE points_tx_type ADD VALUE IF NOT EXISTS 'REFERRAL_REWARD'")
    op.execute("ALTER TYPE points_tx_type ADD VALUE IF NOT EXISTS 'REFERRAL_CLAWBACK'")
    op.add_column(
        "points_transactions", sa.Column("related_referral_id", sa.BigInteger(), nullable=True)
    )

    referral_claim_status.create(op.get_bind(), checkfirst=True)
    referral_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "referral_links",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "owner_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column("token", sa.String(length=16), nullable=False),
    )
    op.create_index("ix_referral_links_token", "referral_links", ["token"], unique=True)

    op.create_table(
        "referral_phone_claims",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("phone_hmac", sa.String(length=64), nullable=False),
        sa.Column(
            "referral_link_id",
            sa.BigInteger(),
            sa.ForeignKey("referral_links.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", referral_claim_status, server_default="PENDING", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "consumed_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_referral_phone_claims_phone_hmac", "referral_phone_claims", ["phone_hmac"])
    op.create_index(
        "ix_referral_phone_claims_referral_link_id", "referral_phone_claims", ["referral_link_id"]
    )
    op.create_index("ix_referral_phone_claims_expires_at", "referral_phone_claims", ["expires_at"])
    # Ядро схемы (см. шапку): одна ЖИВАЯ заявка на номер.
    op.create_index(
        "uq_referral_claim_pending_phone",
        "referral_phone_claims",
        ["phone_hmac"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )

    op.create_table(
        "referrals",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "referral_link_id",
            sa.BigInteger(),
            sa.ForeignKey("referral_links.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "referrer_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # UNIQUE: у приглашённого не может быть двух рефералов за жизнь — третий из трёх
        # независимых уровней идемпотентности начисления (§4 спеки).
        sa.Column(
            "invitee_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column(
            "claim_id",
            sa.BigInteger(),
            sa.ForeignKey("referral_phone_claims.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", referral_status, nullable=False),
    )
    op.create_index("ix_referrals_referral_link_id", "referrals", ["referral_link_id"])
    op.create_index("ix_referrals_referrer_user_id", "referrals", ["referrer_user_id"])
    op.create_index("ix_referral_referrer_created", "referrals", ["referrer_user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_referral_referrer_created", table_name="referrals")
    op.drop_index("ix_referrals_referrer_user_id", table_name="referrals")
    op.drop_index("ix_referrals_referral_link_id", table_name="referrals")
    op.drop_table("referrals")
    op.drop_index("uq_referral_claim_pending_phone", table_name="referral_phone_claims")
    op.drop_index("ix_referral_phone_claims_expires_at", table_name="referral_phone_claims")
    op.drop_index("ix_referral_phone_claims_referral_link_id", table_name="referral_phone_claims")
    op.drop_index("ix_referral_phone_claims_phone_hmac", table_name="referral_phone_claims")
    op.drop_table("referral_phone_claims")
    op.drop_index("ix_referral_links_token", table_name="referral_links")
    op.drop_table("referral_links")
    referral_status.drop(op.get_bind(), checkfirst=True)
    referral_claim_status.drop(op.get_bind(), checkfirst=True)
    op.drop_column("points_transactions", "related_referral_id")
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живом журнале баллов опаснее, чем оставить лишнее значение (D-112: откат — через бэкап).
