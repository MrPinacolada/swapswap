"""D-182: анкета «Твой мудборд» с лендинга (спека docs/research/mood-2026-10-10/README.md §5).

1. Таблица `moodboard_applications` (см. `app/models/moodboard.py`): контакты, согласие (время,
   версия, IP), ответы, события, фото, порядок метафор, метки капчи и визита. `status` — строка
   с CHECK (`DRAFT` / `SUBMITTED`), без PG-enum.
2. Значение аудита `MOODBOARD_PHOTO_VIEW` (просмотр фото в CRM, условие юр-гейта). При откате
   остаётся, как прочие значения `admin_audit_action`.

Revision ID: c4e7a2d9b1f6
Revises: f3a8c1d5e7b2
Create Date: 2026-10-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c4e7a2d9b1f6"
down_revision = "f3a8c1d5e7b2"
branch_labels = None
depends_on = None

_TABLE = "moodboard_applications"


def _jsonb(name: str, default: str) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(), nullable=False, server_default=sa.text(default))


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'MOODBOARD_PHOTO_VIEW'")

    op.create_table(
        _TABLE,
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("resume_token_hash", sa.String(64)),
        sa.Column("telegram", sa.String(32)),
        sa.Column("email", sa.String(254)),
        sa.Column("name", sa.String(40)),
        sa.Column("height_cm", sa.SmallInteger()),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consent_version", sa.String(20), nullable=False),
        sa.Column("consent_ip", sa.String(45)),
        sa.Column("status", sa.String(10), nullable=False, server_default="DRAFT"),
        sa.Column("step", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        _jsonb("answers", "'{}'::jsonb"),
        _jsonb("events", "'[]'::jsonb"),
        _jsonb("photos", "'[]'::jsonb"),
        _jsonb("metaphor_order", "'{}'::jsonb"),
        sa.Column(
            "captcha_unavailable", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "captcha_unavailable_submit",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("anonymized_at", sa.DateTime(timezone=True)),
        sa.Column("ym_client_id", sa.String(32)),
        sa.Column("utm_source", sa.String(64)),
        sa.Column("utm_medium", sa.String(64)),
        sa.Column("utm_campaign", sa.String(64)),
        sa.Column("utm_content", sa.String(64)),
        sa.Column("utm_term", sa.String(128)),
        sa.Column("click_id", sa.String(128)),
        sa.Column("click_id_kind", sa.String(16)),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')", name="ck_moodboard_applications_status"
        ),
    )
    op.create_index("uq_moodboard_applications_token", _TABLE, ["resume_token_hash"], unique=True)
    op.create_index("ix_moodboard_applications_status_id", _TABLE, ["status", "id"])
    op.create_index("ix_moodboard_applications_telegram", _TABLE, ["telegram"])
    op.create_index("ix_moodboard_applications_email", _TABLE, ["email"])


def downgrade() -> None:
    op.drop_index("ix_moodboard_applications_email", table_name=_TABLE)
    op.drop_index("ix_moodboard_applications_telegram", table_name=_TABLE)
    op.drop_index("ix_moodboard_applications_status_id", table_name=_TABLE)
    op.drop_index("uq_moodboard_applications_token", table_name=_TABLE)
    op.drop_table(_TABLE)
