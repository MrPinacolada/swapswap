"""D-80: фото в чате сделки — вложение на сообщении + якорь жалобы на сообщение.

ChatMessage.text становится nullable (фото без подписи — обычный случай), целостность держит
CHECK: либо текст, либо фото, либо отметка об удалении фото модератором. Пустого сообщения
не существует.

UserReport.source_message_id — якорь жалобы на конкретный кадр. Пока жалоба не разобрана,
фото этого сообщения не отдаётся участникам (объект при этом жив — он улика).

Новое значение user_report_reason: INAPPROPRIATE_CONTENT. В PostgreSQL значение enum'а
добавляется без переписывания таблицы, но НЕ откатывается (DROP VALUE не существует) —
downgrade оставляет его в типе, это осознанно и безопасно: строк с ним после отката не будет.

Revision ID: c1a7d3f80b56
Revises: d8b1f0a37c62
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c1a7d3f80b56"
down_revision: str | None = "d8b1f0a37c62"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chat_messages", sa.Column("image_key", sa.String(length=255), nullable=True))
    op.add_column("chat_messages", sa.Column("image_w", sa.SmallInteger(), nullable=True))
    op.add_column("chat_messages", sa.Column("image_h", sa.SmallInteger(), nullable=True))
    op.add_column(
        "chat_messages", sa.Column("image_blurhash", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "chat_messages", sa.Column("image_removed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("chat_messages", sa.Column("image_removed_by", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_chat_messages_image_removed_by",
        "chat_messages",
        "users",
        ["image_removed_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.alter_column("chat_messages", "text", existing_type=sa.String(length=2000), nullable=True)
    op.create_check_constraint(
        "chk_chat_message_payload",
        "chat_messages",
        "(text IS NOT NULL AND length(btrim(text)) > 0)"
        " OR image_key IS NOT NULL"
        " OR image_removed_at IS NOT NULL",
    )
    op.create_index(
        "ix_chat_image_key",
        "chat_messages",
        ["image_key"],
        postgresql_where=sa.text("image_key IS NOT NULL"),
    )

    op.add_column("user_reports", sa.Column("source_message_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_user_reports_source_message_id",
        "user_reports",
        "chat_messages",
        ["source_message_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_user_reports_source_message_id", "user_reports", ["source_message_id"]
    )
    # ADD VALUE не идёт внутри транзакции в старых PG; IF NOT EXISTS делает шаг идемпотентным
    # при повторном прогоне после частичного отказа.
    op.execute(
        "ALTER TYPE user_report_reason ADD VALUE IF NOT EXISTS 'INAPPROPRIATE_CONTENT'"
    )


def downgrade() -> None:
    op.drop_index("ix_user_reports_source_message_id", table_name="user_reports")
    op.drop_constraint("fk_user_reports_source_message_id", "user_reports", type_="foreignkey")
    op.drop_column("user_reports", "source_message_id")

    op.drop_index("ix_chat_image_key", table_name="chat_messages")
    op.drop_constraint("chk_chat_message_payload", "chat_messages", type_="check")
    # Откат делает text NOT NULL обратно: строки без текста (фото без подписи) до этого шага
    # обязаны исчезнуть, иначе alter упадёт. Чистим их явно — это фото-сообщения, которых в
    # откаченной схеме существовать не может.
    op.execute("DELETE FROM chat_messages WHERE text IS NULL")
    op.alter_column("chat_messages", "text", existing_type=sa.String(length=2000), nullable=False)
    op.drop_constraint("fk_chat_messages_image_removed_by", "chat_messages", type_="foreignkey")
    op.drop_column("chat_messages", "image_removed_by")
    op.drop_column("chat_messages", "image_removed_at")
    op.drop_column("chat_messages", "image_blurhash")
    op.drop_column("chat_messages", "image_h")
    op.drop_column("chat_messages", "image_w")
    op.drop_column("chat_messages", "image_key")
