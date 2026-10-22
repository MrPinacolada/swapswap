"""SWAP 2.0, волна 5 (m16): коллаж мудборда — сборки, жалобы, согласие на её фото.

Спека `21-wave5-spec.md`:

1. `mood_builds` — одна сборка коллажа (шаг 1): ключ повтора, статус, что ушло в генерацию, её фото
   или нет. Одна живая сборка на человека — частичный уникальный индекс.
2. `mood_reports` — жалоба на коллаж снимком (шаг 9.4), `build_id` без FK.
3. `users.mood_face_consent` и `user_consents.mood_face` / `mood_face_v` — отдельная цель «её фото
   с лицом → Higgsfield» (шаг 2.5, гейт legal 22.10). NULL у `users` — ещё не решала.
4. Частичный уникальный индекс `feature_usage (feature, ref_id) WHERE feature = 'mood_build'` —
   засчитанная сборка считается в лимит один раз (шаг 5.2).
5. Значения журнала CRM `MOOD_REPORT_VIEW` / `MOOD_REPORT_RESOLVED`.

Всё аддитивно; откат снимает индекс, колонки и таблицы, значения enum остаются (Postgres их не
удаляет).

Revision ID: d5f2c9e1a8b4
Revises: c4e8a1f2b7d3
Create Date: 2026-10-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d5f2c9e1a8b4"
down_revision = "c4e8a1f2b7d3"
branch_labels = None
depends_on = None

_BUILD_INDEX = "uq_feature_usage_mood_build_ref"


def upgrade() -> None:
    op.create_table(
        "mood_builds",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("req_id", sa.String(36), nullable=False),
        sa.Column("trigger", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(24)),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("step", sa.String(10)),
        sa.Column("answers_rev", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("collage_key", sa.String(160)),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("provider", sa.String(16)),
        sa.Column("model", sa.String(64)),
        sa.Column("prompt_v", sa.String(16)),
        sa.Column("refs_v", sa.String(16)),
        sa.Column("seed", sa.BigInteger()),
        sa.Column("provider_request_id", sa.String(64)),
        sa.Column("face_used", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("face_skip", sa.String(12)),
        sa.Column("consent_v", sa.String(16)),
        sa.Column("gen_paid", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(32)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "trigger IN ('first', 'rebuild', 'meh', 'refine')", name="ck_mood_builds_trigger"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'building', 'done', 'failed')", name="ck_mood_builds_status"
        ),
    )
    op.create_index("uq_mood_builds_user_req", "mood_builds", ["user_id", "req_id"], unique=True)
    op.create_index(
        "uq_mood_builds_user_live",
        "mood_builds",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'building')"),
    )
    op.create_index("ix_mood_builds_user_id_desc", "mood_builds", ["user_id", sa.text("id DESC")])

    op.create_table(
        "mood_reports",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("build_id", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("collage_key", sa.String(160)),
        sa.Column("face_used", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("model", sa.String(64)),
        sa.Column("status", sa.String(12), nullable=False, server_default="new"),
        sa.Column("reviewed_by", sa.BigInteger()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.Text()),
        sa.CheckConstraint(
            "reason IN ('not_me', 'indecent', 'someone_else', 'other')",
            name="ck_mood_reports_reason",
        ),
        sa.CheckConstraint(
            "status IN ('new', 'reviewed', 'actioned')", name="ck_mood_reports_status"
        ),
        sa.CheckConstraint("octet_length(comment) <= 1200", name="ck_mood_reports_comment_len"),
    )
    op.create_index(
        "uq_mood_reports_user_build",
        "mood_reports",
        ["user_id", "build_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index("ix_mood_reports_status_created", "mood_reports", ["status", "created_at"])

    op.add_column("users", sa.Column("mood_face_consent", sa.Boolean()))
    op.add_column(
        "user_consents",
        sa.Column("mood_face", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("user_consents", sa.Column("mood_face_v", sa.String(16)))

    op.create_index(
        _BUILD_INDEX,
        "feature_usage",
        ["feature", "ref_id"],
        unique=True,
        postgresql_where=sa.text("feature = 'mood_build'"),
    )
    for value in ("MOOD_REPORT_VIEW", "MOOD_REPORT_RESOLVED"):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_index(_BUILD_INDEX, table_name="feature_usage")
    op.drop_column("user_consents", "mood_face_v")
    op.drop_column("user_consents", "mood_face")
    op.drop_column("users", "mood_face_consent")
    op.drop_index("ix_mood_reports_status_created", table_name="mood_reports")
    op.drop_index("uq_mood_reports_user_build", table_name="mood_reports")
    op.drop_table("mood_reports")
    op.drop_index("ix_mood_builds_user_id_desc", table_name="mood_builds")
    op.drop_index("uq_mood_builds_user_live", table_name="mood_builds")
    op.drop_index("uq_mood_builds_user_req", table_name="mood_builds")
    op.drop_table("mood_builds")
