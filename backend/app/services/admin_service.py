"""Admin CRM read queries (D-49 follow-up) — dispute triage for the moderation panel. Isolated
from the big deal_service: read-only joins here, presign + serialize in the router.

Deals are already resolvable by id (POST /admin/deals/{id}/resolve); what was missing is a way to
SEE the queue of disputes and read the chat before deciding giver-vs-receiver."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.errors import AppError
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus
from app.models.item import Item
from app.models.user import User


@dataclass(frozen=True)
class AdminDealRow:
    deal_id: int
    item_id: int
    item_title: str
    item_photo: str | None  # first photo KEY (presigned in the router)
    giver_id: int
    giver_name: str | None
    receiver_id: int
    receiver_name: str | None
    status: DealStatus
    disputed_at: datetime | None
    created_at: datetime
    # D-59: пост-спор (settled_by=AUTO): очередь модератора фильтруется по открытым.
    settled_by: str | None
    post_dispute_opened_at: datetime | None
    post_dispute_reason: str | None
    post_dispute_resolved_at: datetime | None
    post_dispute_outcome: str | None


def _row(
    deal: Deal, title: str, photos: list[str], gname: str | None, rname: str | None
) -> AdminDealRow:
    return AdminDealRow(
        deal_id=deal.id,
        item_id=deal.item_id,
        item_title=title,
        item_photo=photos[0] if photos else None,
        giver_id=deal.giver_id,
        giver_name=gname,
        receiver_id=deal.receiver_id,
        receiver_name=rname,
        status=deal.status,
        disputed_at=deal.disputed_at,
        created_at=deal.created_at,
        settled_by=deal.settled_by.value if deal.settled_by else None,
        post_dispute_opened_at=deal.post_dispute_opened_at,
        post_dispute_reason=deal.post_dispute_reason,
        post_dispute_resolved_at=deal.post_dispute_resolved_at,
        post_dispute_outcome=deal.post_dispute_outcome.value if deal.post_dispute_outcome else None,
    )


def _base_select() -> Select[Any]:
    giver = aliased(User)
    receiver = aliased(User)
    stmt = (
        select(Deal, Item.title, Item.photos, giver.name, receiver.name)
        .join(Item, Item.id == Deal.item_id)
        .join(giver, giver.id == Deal.giver_id)
        .join(receiver, receiver.id == Deal.receiver_id)
    )
    return stmt


async def list_deals(
    sm: async_sessionmaker[AsyncSession],
    *,
    status: DealStatus | None,
    limit: int,
    offset: int,
    post_disputed: bool = False,
) -> list[AdminDealRow]:
    """Deals for the moderation list, optionally filtered by status (DISPUTED by default in the
    router). Disputed-first, then newest. D-59: `post_disputed=True` → только ОТКРЫТЫЕ пост-споры
    (status при этом игнорируется — они все COMPLETED)."""
    stmt = _base_select()
    if post_disputed:
        stmt = stmt.where(
            Deal.post_dispute_opened_at.is_not(None),
            Deal.post_dispute_resolved_at.is_(None),
        )
    elif status is not None:
        stmt = stmt.where(Deal.status == status)
    stmt = (
        stmt.order_by(Deal.disputed_at.desc().nullslast(), Deal.id.desc())
        .limit(limit)
        .offset(offset)
    )
    async with sm() as session:
        rows = (await session.execute(stmt)).all()
    return [_row(deal, title, photos, gname, rname) for deal, title, photos, gname, rname in rows]


async def get_deal_detail(
    sm: async_sessionmaker[AsyncSession], *, deal_id: int
) -> tuple[AdminDealRow, list[ChatMessage]]:
    """One deal + its full chat transcript (oldest-first, evidence order). 404 if unknown."""
    async with sm() as session:
        row = (await session.execute(_base_select().where(Deal.id == deal_id))).first()
        if row is None:
            raise AppError("not_found", "Сделка не найдена.", 404)
        deal, title, photos, gname, rname = row
        messages = list(
            (
                await session.scalars(
                    select(ChatMessage)
                    .where(ChatMessage.deal_id == deal_id)
                    .order_by(ChatMessage.id.asc())
                )
            ).all()
        )
    return _row(deal, title, photos, gname, rname), messages
