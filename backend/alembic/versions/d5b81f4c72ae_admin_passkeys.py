"""D-87: admin_passkeys — WebAuthn как второй фактор входа в CRM

Revision ID: d5b81f4c72ae
Revises: c4a7e51d09b3
Create Date: 2026-08-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d5b81f4c72ae"
down_revision = "c4a7e51d09b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_passkeys",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("credential_id", sa.LargeBinary(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("backed_up", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_admin_passkeys_user_id", "admin_passkeys", ["user_id"])
    # credential_id — то, по чему ключ ищется при проверке; уникален глобально по спецификации.
    op.create_unique_constraint(
        "uq_admin_passkeys_credential_id", "admin_passkeys", ["credential_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_admin_passkeys_credential_id", "admin_passkeys", type_="unique")
    op.drop_index("ix_admin_passkeys_user_id", table_name="admin_passkeys")
    op.drop_table("admin_passkeys")
