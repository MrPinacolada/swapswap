"""Feedback — «Написать нам» (D-72): the alpha bug/wish channel.

Free-text UGC tied to a user, triaged in the CRM (NEW → SEEN → DONE, forward-only). The single
recipient is an internal moderator, so — unlike public-facing item/profile UGC — no neuromoderation
(BA-gate). The `text` is DB-only and NEVER logged (same discipline D-60 applies to analytics props).
Retention: purged `feedback_retention_days` after DONE (workers/retention.purge_feedback).

legal-advisor gate is PENDING before real-user go-live: the published privacy.md (D-62) still says
feedback/complaints are «email-only», and this adds a new in-app processing surface — record + build
safeguards + proceed for the alpha (owner risk-posture), map onto a purpose + fix the wording before
scaling past the alpha cohort.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import FeedbackKind, FeedbackPlatform, FeedbackStatus


class Feedback(Base, IdCreatedMixin):
    __tablename__ = "feedback"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[FeedbackKind] = mapped_column(
        Enum(FeedbackKind, name="feedback_kind"), nullable=False
    )
    # ≤2000 at the API edge, trimmed non-empty.
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Diagnostic metadata (not PD): help reproduce a bug. Version is client-reported (spoofable —
    # context, not trust).
    app_version: Mapped[str | None] = mapped_column(String(40))
    platform: Mapped[FeedbackPlatform | None] = mapped_column(
        Enum(FeedbackPlatform, name="feedback_platform")
    )
    status: Mapped[FeedbackStatus] = mapped_column(
        Enum(FeedbackStatus, name="feedback_status"),
        default=FeedbackStatus.NEW,
        server_default=FeedbackStatus.NEW.value,
        # Без `index=True`: одиночный индекс по статусу ни одна миграция не создавала (дрейф,
        # `alembic check`), а фильтр по статусу покрывает составной `ix_feedback_status_id`.
        nullable=False,
    )
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when → DONE; anchors the retention purge (workers/retention.purge_feedback).
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # D-128: до какого ответа команды обращение прочитано. ID реплики, а не время — прецедент
    # D-110 (`Deal.giver_read_up_to`): индекс `ix_feedback_reply_feedback_id (feedback_id, id)`
    # уже есть, порядок ответов тоже по `id`, и совпасть два `id` не могут (в отличие от
    # `created_at`). Не FK — знак не должен откатываться назад из-за удаления строки.
    #
    # Курсор СЕРВЕРНЫЙ, а не в AsyncStorage: у обращения ровно один читатель, и «прочитал на
    # телефоне — точка на iPad погасла» тут ожидаемое поведение, а не роскошь. Двигается только
    # вперёд (GREATEST в `feedback_service.mark_read`).
    # (`server_default` строкой, а не `sa.text("0")`: имя `text` в этом классе занято колонкой.)
    user_read_up_to: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default="0", default=0
    )

    __table_args__ = (
        # CRM queue: filter by status, newest-first — (status, id DESC) covers the scan.
        Index("ix_feedback_status_id", "status", "id"),
    )
