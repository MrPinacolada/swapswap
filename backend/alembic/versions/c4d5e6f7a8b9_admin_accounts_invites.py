"""D-139 (draft): admin_accounts + admin_invites — именные учётки операторов CRM

Две таблицы, шесть значений `admin_audit_action` (амендмент D-113) и CHECK на `users`
(security R-22): строка `admin:{login}` без роли модератора не должна появиться из миграции
данных или ручной правки.

`ADD VALUE` — отдельными `op.execute` после `create_table`, как в соседних файлах; на PG16
допустимо в транзакции, значения в этой же миграции не используются.

FK `admin_accounts.user_id` — RESTRICT (07-decisions): удаления учётки нет, только `disabled_at`;
история решений оператора не имеет права исчезнуть вместе со строкой `users`.

Revision ID: c4d5e6f7a8b9
Revises: a2b3c4d5e6f7
Create Date: 2026-09-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4d5e6f7a8b9"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None

_AUDIT_VALUES = (
    "ADMIN_INVITE_CREATED",
    "ADMIN_INVITE_REVOKED",
    "ADMIN_ACCOUNT_CREATED",
    "ADMIN_ACCOUNT_DISABLED",
    "ADMIN_ACCOUNT_ENABLED",
    "ADMIN_ACCOUNT_RESET",
)


def upgrade() -> None:
    op.create_table(
        "admin_accounts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("login", sa.String(length=32), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=60), nullable=False),
        sa.Column(
            "invited_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("invite_id", sa.BigInteger(), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_version", sa.String(length=20), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_ip", sa.String(length=45), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_unique_constraint("uq_admin_accounts_user_id", "admin_accounts", ["user_id"])
    op.create_unique_constraint("uq_admin_accounts_login", "admin_accounts", ["login"])

    op.create_table(
        "admin_invites",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "used_by_account_id",
            sa.BigInteger(),
            sa.ForeignKey("admin_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey("admin_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # Поиск инвайта идёт ТОЛЬКО по хешу токена (R-2) — unique и есть его индекс.
    op.create_unique_constraint("uq_admin_invites_token_hash", "admin_invites", ["token_hash"])

    for value in _AUDIT_VALUES:
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")

    # R-22. Существующих строк `admin:%` быть не может (префикс вводится этой же миграцией),
    # поэтому ограничение проходит на любых данных.
    op.create_check_constraint(
        "ck_users_admin_phone_is_moderator",
        "users",
        "phone NOT LIKE 'admin:%' OR is_moderator",
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_admin_phone_is_moderator", "users", type_="check")
    # Значения enum-типа PostgreSQL не удаляются — только пересозданием типа, что на живом журнале
    # опаснее, чем оставить лишние (тот же довод, что в b2d4f6081c37). Откат миграций у нас и так
    # не поддерживается (D-112).
    op.drop_constraint("uq_admin_invites_token_hash", "admin_invites", type_="unique")
    op.drop_table("admin_invites")
    op.drop_constraint("uq_admin_accounts_login", "admin_accounts", type_="unique")
    op.drop_constraint("uq_admin_accounts_user_id", "admin_accounts", type_="unique")
    op.drop_table("admin_accounts")
