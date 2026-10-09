"""Мода в образе дня (спека tg-autopost §17, D-181).

1. Таблицы `fashion_guides`, `fashion_phrases`, `fashion_signal_points`, `fashion_trends`,
   `fashion_trend_overrides`, `fashion_source_runs` (см. `app/models/fashion.py`).
2. Сид: сезонный гайд осень-зима 2026/27 v1 (часть Б `stylist-handbook-draft.md`, владелец
   одобрил 09.10) — активной версией. Длинные тире заменены: текст уходит в промпт стилиста, а
   модель повторяет этот знак. Словарь фраз сидится не здесь, а идемпотентно из `app/seed.py`
   (`services/fashion/seed.py`): дальше его правит CRM.
3. Значения аудита `FASHION_*` (гайд, выключатель, словарь, пересборка). При откате остаются,
   как прочие.

Revision ID: e9d1f4a7c2b8
Revises: b7c3e9f14a2d
Create Date: 2026-10-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e9d1f4a7c2b8"
down_revision = "b7c3e9f14a2d"
branch_labels = None
depends_on = None

_AXIS_CHECK = "axis IN ('color', 'print', 'fit', 'silhouette', 'length', 'material_look', 'style')"

GUIDE_V1 = """Сезонный гайд: осень-зима 2026/27 (v1)

В моде:
- цвет: бордовый и винный (особенно в коже и трикотаже); шоколадный и кэмел как тёплая база; глубокий синий и кобальт как замена чёрному; фиолетовый и сиреневый как яркая база; приглушённый глиняный;
- силуэт: длинное пальто с выраженными плечами; параллельно приталенность: жакеты и пальто по фигуре, пояс;
- фактуры: рифлёный и крупный трикотаж, бархат, жаккард, сатин в многослойности, замша, овчина и искусственный мех на воротниках и отделке, кожа;
- приёмы: спорт-шик (спортивная вещь в собранном образе), многослойность, тон в тон в коричневых.

Уходит:
- тотальный оверсайз (оверсайз только одна вещь в образе);
- сплошной чёрный образ без фактур;
- ультракороткие вещи в холод.

Удачные сочетания сезона:
- бордовый + серый, бордовый + шоколадный, бордовый + молочный, бордовый + синий деним;
- шоколадный + кэмел + молочный (тон в тон);
- синий + серый, синий + коричневый;
- фиолетовый + серый, фиолетовый + молочный;
- замша + рифлёный трикотаж + деним.

Под наш климат: всё вышеперечисленное через фильтр погоды: замша, сатин и светлая кожа только в сухие дни; при +5 и ниже плотные фактуры и закрытая обувь."""

_AUDIT = (
    "FASHION_GUIDE_UPDATE",
    "FASHION_OVERRIDE",
    "FASHION_PHRASE_CREATE",
    "FASHION_PHRASE_UPDATE",
    "FASHION_REBUILD",
)


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    for value in _AUDIT:
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")

    op.create_table(
        "fashion_guides",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        _ts("created_at"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("updated_by", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        _ts("updated_at"),
    )
    op.create_index(
        "uq_fashion_guides_active",
        "fashion_guides",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    op.create_table(
        "fashion_phrases",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        _ts("created_at"),
        sa.Column("axis", sa.String(16), nullable=False),
        sa.Column("value", sa.String(16), nullable=False),
        sa.Column("category_key", sa.String(40)),
        sa.Column("phrase_ru", sa.String(120), nullable=False, unique=True),
        sa.Column("baseline_ru", sa.String(120)),
        sa.Column(
            "phrases_global",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("updated_by", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        _ts("updated_at"),
        sa.CheckConstraint(_AXIS_CHECK, name="ck_fashion_phrases_axis"),
    )
    op.create_index("ix_fashion_phrases_axis_value", "fashion_phrases", ["axis", "value"])

    op.create_table(
        "fashion_signal_points",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        _ts("created_at"),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("geo", sa.String(8), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        _ts("fetched_at"),
        sa.UniqueConstraint("source", "key", "geo", "week", name="uq_fashion_signal_points"),
        sa.CheckConstraint(
            "source IN ('wordstat', 'dataforseo', 'audience', 'supply')",
            name="ck_fashion_signal_points_source",
        ),
    )

    op.create_table(
        "fashion_trends",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        _ts("created_at"),
        sa.Column("week", sa.Date(), nullable=False, unique=True),
        _ts("built_at"),
        sa.Column(
            "items", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("payload", postgresql.JSONB()),
    )

    op.create_table(
        "fashion_trend_overrides",
        sa.Column("axis", sa.String(16), primary_key=True),
        sa.Column("value", sa.String(16), primary_key=True),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("updated_by", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        _ts("updated_at"),
        sa.CheckConstraint(_AXIS_CHECK, name="ck_fashion_trend_overrides_axis"),
        sa.CheckConstraint("mode IN ('off', 'on')", name="ck_fashion_trend_overrides_mode"),
    )

    op.create_table(
        "fashion_source_runs",
        sa.Column("source", sa.String(16), primary_key=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("message", sa.String(300)),
        sa.Column("week", sa.Date()),
        sa.Column(
            "progress", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'no_key', 'disabled')",
            name="ck_fashion_source_runs_status",
        ),
    )

    guides = sa.table(
        "fashion_guides",
        sa.column("text", sa.Text()),
        sa.column("is_active", sa.Boolean()),
    )
    op.bulk_insert(guides, [{"text": GUIDE_V1, "is_active": True}])


def downgrade() -> None:
    op.drop_table("fashion_source_runs")
    op.drop_table("fashion_trend_overrides")
    op.drop_table("fashion_trends")
    op.drop_table("fashion_signal_points")
    op.drop_index("ix_fashion_phrases_axis_value", table_name="fashion_phrases")
    op.drop_table("fashion_phrases")
    op.drop_index("uq_fashion_guides_active", table_name="fashion_guides")
    op.drop_table("fashion_guides")
