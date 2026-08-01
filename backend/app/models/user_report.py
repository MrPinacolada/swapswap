"""UserReport — «пожаловаться на пользователя» (D-63, Play UGC compliance).

Feeds the CRM queue (/admin/user-reports); a moderator resolves each row once
(DISMISSED / WARNED / BANNED — the latter reuses the D-22 temp-ban). A hidden
(public_hidden) or soft-deleted target stays reportable — «спрятался ≠ неприкосновенен».
Abuse brakes live in Valkey, not here: per-reporter daily quota + 24h per-pair dedup.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import UserReportReason, UserReportResolution


class UserReport(Base, IdCreatedMixin):
    __tablename__ = "user_reports"

    reporter_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reported_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reason: Mapped[UserReportReason] = mapped_column(
        Enum(UserReportReason, name="user_report_reason"), nullable=False
    )
    # Free-text context (≤280 at the API edge); REQUIRED for OTHER (schema-gated, 422).
    note: Mapped[str | None] = mapped_column(Text)
    # Optional deal anchor (a scam/no-show report from a deal screen). SET NULL — a deleted
    # deal must not take the report about a PERSON down with it. Not in the MVP mobile body;
    # reserved for the deal-screen entry point.
    source_deal_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("deals.id", ondelete="SET NULL")
    )
    # D-80: якорь на КОНКРЕТНОЕ сообщение чата. Без него модератор получает жалобу «на
    # человека» и ищет нужный кадр глазами в транскрипте из восьмидесяти сообщений — а именно
    # этот кадр исчезнет по ретеншну раньше остальных. SET NULL по той же логике, что
    # `source_deal_id`: пурж переписки не должен уносить жалобу на человека.
    #
    # Пока жалоба не разобрана (`resolved_at IS NULL`), фото этого сообщения не отдаётся
    # НИКОМУ из участников — только модератору. Это не удаление: объект жив и остаётся уликой.
    source_message_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("chat_messages.id", ondelete="SET NULL"), index=True
    )
    # Moderator verdict (one-shot; replay → 409 already_resolved). NULL = open, in the queue.
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    resolution: Mapped[UserReportResolution | None] = mapped_column(
        Enum(UserReportResolution, name="user_report_resolution")
    )
