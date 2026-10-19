"""SWAP 2.0, волна 1 (w1-m2): вид обратной связи «жалоба на картинку».

Спека `08-wave1-spec.md` §4: Google Play требует в приложениях с ИИ-генерацией кнопку «Пожаловаться
на результат» (license-engineer 19.10). Жалоба на кадр примерки уходит нынешним `POST /feedback` с
видом `AI_IMAGE`. `feedback_kind` — нативный PG-enum: `ADD VALUE IF NOT EXISTS` в обычной транзакции,
значение в этой ревизии не используется (как `027589e52391`).

Откат: no-op — Postgres не удаляет значения из enum; лишнее значение безвредно.

Revision ID: e1271750f4da
Revises: 2e568384671c
Create Date: 2026-10-19
"""

from __future__ import annotations

from alembic import op

revision = "e1271750f4da"
down_revision = "2e568384671c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE feedback_kind ADD VALUE IF NOT EXISTS 'AI_IMAGE'")


def downgrade() -> None:
    pass
