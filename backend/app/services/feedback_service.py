"""feedback_service — «Написать нам» (D-72). Create (user-facing) + CRM triage (list/set-status).

No neuromoderation (single internal recipient — BA-gate). Status is forward-only; the transition
guard lives HERE so both the API and any future caller enforce it identically.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.enums import FeedbackKind, FeedbackPlatform, FeedbackStatus
from app.models.feedback import Feedback
from app.models.user import User

# Forward-only ranking: a status may only move to a STRICTLY higher rank (BA-gate: DONE terminal,
# no reverse, no no-op re-set).
_STATUS_RANK: dict[FeedbackStatus, int] = {
    FeedbackStatus.NEW: 0,
    FeedbackStatus.SEEN: 1,
    FeedbackStatus.DONE: 2,
}
_OPEN_STATUSES = (FeedbackStatus.NEW, FeedbackStatus.SEEN)


async def create_feedback(
    session: AsyncSession,
    *,
    user_id: int,
    kind: FeedbackKind,
    text: str,
    app_version: str | None,
    platform: FeedbackPlatform | None,
) -> int:
    """Persist one feedback row (status defaults to NEW). Caller commits. Returns the new id."""
    fb = Feedback(
        user_id=user_id, kind=kind, text=text, app_version=app_version, platform=platform
    )
    session.add(fb)
    await session.flush()
    return fb.id


@dataclass(frozen=True)
class AdminFeedbackRow:
    id: int
    user_id: int
    user_name: str | None
    kind: FeedbackKind
    text: str
    app_version: str | None
    platform: FeedbackPlatform | None
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None


async def list_feedback(
    sm: async_sessionmaker[AsyncSession],
    *,
    status: FeedbackStatus | None,
    kind: FeedbackKind | None,
    limit: int,
    offset: int,
) -> list[AdminFeedbackRow]:
    """CRM queue. No status → the OPEN queue (NEW+SEEN), mirroring /admin/user-reports'
    default-open behaviour. Newest-first."""
    async with sm() as session:
        stmt = select(Feedback, User.name).join(User, User.id == Feedback.user_id)
        if status is not None:
            stmt = stmt.where(Feedback.status == status)
        else:
            stmt = stmt.where(Feedback.status.in_(_OPEN_STATUSES))
        if kind is not None:
            stmt = stmt.where(Feedback.kind == kind)
        rows = (
            await session.execute(stmt.order_by(Feedback.id.desc()).limit(limit).offset(offset))
        ).all()
    return [
        AdminFeedbackRow(
            id=fb.id,
            user_id=fb.user_id,
            user_name=name,
            kind=fb.kind,
            text=fb.text,
            app_version=fb.app_version,
            platform=fb.platform,
            status=fb.status,
            created_at=fb.created_at,
            resolved_at=fb.resolved_at,
        )
        for fb, name in rows
    ]


async def set_status(
    sm: async_sessionmaker[AsyncSession], *, feedback_id: int, status: FeedbackStatus
) -> None:
    """Move a feedback row forward (NEW → SEEN → DONE). A non-forward move → 409. Stamps
    seen_at / resolved_at (the retention anchor)."""
    async with sm() as session, session.begin():
        fb = await session.get(Feedback, feedback_id, with_for_update=True)
        if fb is None:
            raise AppError("not_found", "Обращение не найдено.", 404)
        if _STATUS_RANK[status] <= _STATUS_RANK[fb.status]:
            raise AppError("invalid_transition", "Статус можно двигать только вперёд.", 409)
        now = datetime.now(UTC)
        if fb.seen_at is None:  # any forward move implies it was seen
            fb.seen_at = now
        if status == FeedbackStatus.DONE:
            fb.resolved_at = now
        fb.status = status
