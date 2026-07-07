"""Account deletion (ст.21 152-ФЗ, D-33). Soft-delete: set User.deleted_at (the anchor for
the 30d phone-pseudonymization worker), null the non-essential profile fields immediately,
drop push tokens. Blocked while the user is party to a live deal (protects the counterparty's
HOLD + chat audit). NOT a hard delete — that would cascade away the consent audit (now SET
NULL) and orphan live deals. After deletion, auth is blocked (403) everywhere."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import LIVE_DEAL_STATUSES
from app.models.item import Item
from app.models.user import User
from app.services.storage import StorageProvider


async def delete_account(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, storage: StorageProvider
) -> None:
    old_avatar: str | None = None
    async with sm() as session, session.begin():
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.deleted_at is not None:
            return  # already gone (idempotent)
        live = await session.scalar(
            select(Deal.id)
            .where(
                Deal.status.in_(LIVE_DEAL_STATUSES),
                or_(Deal.giver_id == user_id, Deal.receiver_id == user_id),
            )
            .limit(1)
        )
        if live is not None:
            raise AppError(
                "active_deal_exists", "Сначала заверши активные сделки, потом удаляй аккаунт.", 409
            )
        user.deleted_at = datetime.now(UTC)
        # Immediate PD minimization (phone is pseudonymized later by the 30d worker, D-32).
        old_avatar = user.avatar_url
        user.name = None
        user.avatar_url = None
        user.bio = None  # B-04: drop «о себе» immediately (legal req 11)
        user.city = None
        user.district = None
        user.lat = None
        user.lon = None
        # M2 (security-audit / D-43): null the private pickup point on this user's items too —
        # deletion doesn't move live items to a terminal status, so the retention purge
        # (purge_precise_geo) would otherwise never fire and the true home-area coordinate lingers.
        await session.execute(
            update(Item)
            .where(Item.owner_id == user_id, Item.geo_pinned.is_(True))
            .values(lat=None, lon=None, geo_pinned=False)
        )
        await session.execute(delete(DeviceToken).where(DeviceToken.user_id == user_id))
    # After commit: best-effort purge of the avatar object from storage (B-04 legal req 12 — no
    # file kept past its reference). A stored key only; seeded http:// URLs aren't ours to delete.
    if old_avatar and not old_avatar.startswith("http"):
        with contextlib.suppress(Exception):
            await storage.delete(old_avatar)
