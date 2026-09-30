"""Погасить Telegram-привязки уже удалённых аккаунтов (защитная мера D-55).

До правки `account_service.delete_account` привязку не трогал: удаление мягкое, CASCADE по
`telegram_links.user_id` не срабатывает, и chat_id удалённого человека жил бессрочно, а бот
отвечал ему на /balance и /buy. Новые удаления теперь гасят привязку сами; эта миграция добирает
бэклог тем же способом: chat_id → NULL, DISABLED, согласие на канал снято. Строки не удаляются
(аудит, как при обычной отвязке).

Downgrade — no-op: погашенный chat_id не восстановить, и возвращать его было бы нельзя.

Revision ID: c7d4a9e1f2b3
Revises: b6e2d8f41a07
Create Date: 2026-09-30
"""

from __future__ import annotations

from alembic import op

revision = "c7d4a9e1f2b3"
down_revision = "b6e2d8f41a07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE telegram_links AS t
        SET chat_id = NULL,
            state = 'DISABLED',
            disabled_at = COALESCE(t.disabled_at, now())
        FROM users AS u
        WHERE u.id = t.user_id
          AND u.deleted_at IS NOT NULL
          AND (t.chat_id IS NOT NULL OR t.state <> 'DISABLED')
        """
    )
    op.execute(
        "UPDATE users SET telegram_consent = false "
        "WHERE deleted_at IS NOT NULL AND telegram_consent"
    )


def downgrade() -> None:
    pass
