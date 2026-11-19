"""m24: мудборд v4 — тройка в сборке и её фото для мудбордов.

Спека `docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 2.3:
- `mood_builds.plan` — замысел тройки (текст беседы + структура), `mood_builds.boards` — три
  мудборда по порядку; `collage_key` остаётся первым готовым (места, где одна картинка);
- триггер `try` — «Ещё три направления» (текст 2 теста);
- `style_profiles.mood_photos` — слот → ключ её фото для мудбордов (приватный S3).

Колонки nullable, без бэкфилла: старых анкет нет (решение владельца 19.11).
Откат: колонки снимаются, триггер `try` — после удаления таких строк.

Revision ID: c4e9a2d71b30
Revises: b7d2e9a4c1f6
Create Date: 2026-11-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c4e9a2d71b30"
down_revision = "b7d2e9a4c1f6"
branch_labels = None
depends_on = None

_OLD = "('first', 'rebuild', 'meh', 'refine')"
_NEW = "('first', 'rebuild', 'meh', 'refine', 'try')"


def upgrade() -> None:
    op.add_column("mood_builds", sa.Column("plan", postgresql.JSONB()))
    op.add_column("mood_builds", sa.Column("boards", postgresql.JSONB()))
    op.add_column("style_profiles", sa.Column("mood_photos", postgresql.JSONB()))
    op.drop_constraint("ck_mood_builds_trigger", "mood_builds", type_="check")
    op.create_check_constraint("ck_mood_builds_trigger", "mood_builds", f"trigger IN {_NEW}")


def downgrade() -> None:
    op.execute("DELETE FROM mood_builds WHERE trigger = 'try'")
    op.drop_constraint("ck_mood_builds_trigger", "mood_builds", type_="check")
    op.create_check_constraint("ck_mood_builds_trigger", "mood_builds", f"trigger IN {_OLD}")
    op.drop_column("style_profiles", "mood_photos")
    op.drop_column("mood_builds", "boards")
    op.drop_column("mood_builds", "plan")
