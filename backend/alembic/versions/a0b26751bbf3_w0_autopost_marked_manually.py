"""SWAP 2.0, волна 0 (m13): флаг `marked_manually` постам, отмеченным опубликованными вручную.

Подпись волны 0 (security L-5). С HR5 2026-10-19 «Отметить опубликованным» ставит посту
`data.marked_manually`, и «Снять» у такого поста не зовёт `deleteMessage`: id сообщения взят из
ссылки, которую вставил оператор, и бот не должен удалять по ней что попало. Посты, отмеченные
ДО правки, флага не имеют — эта ревизия проставляет его по журналу аудита.

Флаг получает только пост, который сейчас `published` и чья последняя ручная отметка
(`AUTOPOST_POST_MARK_PUBLISHED`) позже последнего снятия (`AUTOPOST_POST_REMOVE`). Пост, который
отметили, сняли, а потом отправил сам бот, остаётся без флага: его сообщение — наше.

Откат: no-op. Флаг безвреден, а отличить проставленные здесь от проставленных сервисом нельзя.

Revision ID: a0b26751bbf3
Revises: 027589e52391
Create Date: 2026-10-19
"""

from __future__ import annotations

from alembic import op

revision = "a0b26751bbf3"
down_revision = "027589e52391"
branch_labels = None
depends_on = None

BACKFILL_SQL = """
UPDATE autopost_posts AS p
SET data = p.data || '{"marked_manually": true}'::jsonb
WHERE p.status = 'published'
  AND NOT (p.data ? 'marked_manually')
  AND EXISTS (
    SELECT 1
    FROM admin_audit_log AS m
    WHERE m.target_type = 'autopost_post'
      AND m.target_id = p.id
      AND m.action = 'AUTOPOST_POST_MARK_PUBLISHED'
      AND NOT EXISTS (
        SELECT 1
        FROM admin_audit_log AS r
        WHERE r.target_type = 'autopost_post'
          AND r.target_id = p.id
          AND r.action = 'AUTOPOST_POST_REMOVE'
          AND r.created_at > m.created_at
      )
  )
"""


def upgrade() -> None:
    op.execute(BACKFILL_SQL)


def downgrade() -> None:
    pass
