"""chat_service — deal chat (D-25). Access is scoped to the deal's two participants
(404 to anyone else, anti-enumeration). Writes allowed while the deal is live
(AGREED / GIVER_CONFIRMED / DISPUTED); terminal deals (COMPLETED / CANCELLED) are
read-only (422 on write). Reads are allowed in every status (history). Messages are
immutable — there is no edit/delete API. Persist-before-broadcast: the row commits,
then the router fans the WS event out to both participants.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus
from app.services.points_service import atomic

# System seed dropped into the chat the moment the giver accepts (deal → AGREED), so the
# first screen Маша and Лена see is actionable, not blank (UX start-gate, Sprint 5).
SEED_AGREED_TEXT = "Договоритесь, где и когда встретитесь. Вещь ждёт вас."

_WRITABLE = (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED, DealStatus.DISPUTED)


@dataclass(frozen=True)
class PostedMessage:
    id: int
    deal_id: int
    sender_id: int
    text: str
    created_at: datetime
    giver_id: int
    receiver_id: int


def add_system_message(session: AsyncSession, deal_id: int, text: str) -> None:
    """Append a platform message (sender_id NULL). Runs in the caller's transaction."""
    session.add(
        ChatMessage(deal_id=deal_id, sender_id=None, text=text, created_at=datetime.now(UTC))
    )


def _assert_participant(deal: Deal | None, user_id: int) -> Deal:
    # 404 (not 403) so deal ids can't be enumerated to confirm a deal exists (D-25).
    if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
        raise AppError("not_found", "Сделка не найдена.", 404)
    return deal


async def post_message(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int, text: str
) -> PostedMessage:
    async with atomic(sm) as session:
        deal = _assert_participant(await session.get(Deal, deal_id), user_id)
        if deal.status not in _WRITABLE:
            raise AppError("deal_closed", "Сделка закрыта — чат доступен только для чтения.", 422)
        now = datetime.now(UTC)
        msg = ChatMessage(deal_id=deal_id, sender_id=user_id, text=text, created_at=now)
        session.add(msg)
        await session.flush()  # assigns msg.id
        return PostedMessage(
            id=msg.id,
            deal_id=deal_id,
            sender_id=user_id,
            text=text,
            created_at=now,
            giver_id=deal.giver_id,
            receiver_id=deal.receiver_id,
        )


async def list_messages(
    session: AsyncSession, *, user_id: int, deal_id: int, cursor: int | None, limit: int
) -> list[ChatMessage]:
    """Newest-first cursor page. Read access in ALL statuses (D-25) — guarded to participants."""
    _assert_participant(await session.get(Deal, deal_id), user_id)
    limit = min(max(limit, 1), 100)
    stmt = select(ChatMessage).where(ChatMessage.deal_id == deal_id)
    if cursor is not None:
        stmt = stmt.where(ChatMessage.id < cursor)
    stmt = stmt.order_by(ChatMessage.id.desc()).limit(limit)
    return list(await session.scalars(stmt))
