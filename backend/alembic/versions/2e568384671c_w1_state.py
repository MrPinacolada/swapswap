"""SWAP 2.0, волна 1 (w1-m1): состояние входа, флаги пушей «Сегодня», статусы рендера образа.

Спека `08-wave1-spec.md` §2.1, §2.4, §5.7, §7.1.

- `users.onboarding_state` — серверный шаг онбординга 2.0 (второе устройство, переустановка, закрытое
  приложение). Пишет только API условным UPDATE; статус примерки сюда не пишется.
- `users.push_ask_state` — строка П4 «Утренний образ пушем?» (сколько показали, когда, «больше не
  предлагать») и отдельный флаг утренних пушей.
- `looks.render_state` / `render_attempts` / `video_state` — статус примерки образа. Пишет воркер
  цепочки; из него выводятся и экраны входа, и «Сегодня» 9д / 9л. Раньше «идёт» было только меткой в
  Valkey на 30 минут, а провал на первом шаге вообще не оставлял следа в базе (architect 19.10).

`looks` маленькая (≤ 20 сохранённых + 14 дней образов дня на человека) — CHECK обычные.

Откат: колонки и ограничения снимаются.

Revision ID: 2e568384671c
Revises: a0b26751bbf3
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "2e568384671c"
down_revision = "a0b26751bbf3"
branch_labels = None
depends_on = None

RENDER_STATES = "'queued', 'rendering', 'ready', 'partial', 'failed', 'consent_missing'"
VIDEO_STATES = "'off', 'queued', 'rendering', 'ready', 'failed'"


def upgrade() -> None:
    op.add_column("users", sa.Column("onboarding_state", JSONB()))
    op.add_column("users", sa.Column("push_ask_state", JSONB()))
    op.add_column("looks", sa.Column("render_state", sa.String(16)))
    op.add_column(
        "looks",
        sa.Column("render_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.add_column("looks", sa.Column("video_state", sa.String(12)))
    op.create_check_constraint(
        "ck_looks_render_state",
        "looks",
        f"render_state IS NULL OR render_state IN ({RENDER_STATES})",
    )
    op.create_check_constraint(
        "ck_looks_video_state",
        "looks",
        f"video_state IS NULL OR video_state IN ({VIDEO_STATES})",
    )


def downgrade() -> None:
    op.drop_constraint("ck_looks_video_state", "looks", type_="check")
    op.drop_constraint("ck_looks_render_state", "looks", type_="check")
    for name in ("video_state", "render_attempts", "render_state"):
        op.drop_column("looks", name)
    for name in ("push_ask_state", "onboarding_state"):
        op.drop_column("users", name)
