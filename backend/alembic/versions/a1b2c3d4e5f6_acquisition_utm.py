"""acquisition_utm — мост «реклама → регистрация» (owner 2026-08-12)

Таблица кликов «скачать» с лендинга (UTM + хэш IP) и четыре acq_*-колонки на users:
при создании юзера бэк матчит последний клик с того же IP за 72ч и штампует источник.

Revision ID: a1b2c3d4e5f6
Revises: e7c2a1946f30
Create Date: 2026-08-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "e7c2a1946f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "acquisition_clicks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("ip_hash", sa.String(length=64), nullable=False),
        sa.Column("utm_source", sa.String(length=64), nullable=True),
        sa.Column("utm_medium", sa.String(length=64), nullable=True),
        sa.Column("utm_campaign", sa.String(length=64), nullable=True),
        sa.Column("utm_content", sa.String(length=64), nullable=True),
        sa.Column("platform", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_acquisition_clicks_ip_created", "acquisition_clicks", ["ip_hash", "created_at"]
    )

    op.add_column("users", sa.Column("acq_source", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("acq_medium", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("acq_campaign", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("acq_content", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "acq_content")
    op.drop_column("users", "acq_campaign")
    op.drop_column("users", "acq_medium")
    op.drop_column("users", "acq_source")
    op.drop_index("ix_acquisition_clicks_ip_created", table_name="acquisition_clicks")
    op.drop_table("acquisition_clicks")
