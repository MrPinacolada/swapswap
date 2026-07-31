"""Retention workers (D-32/D-33, ст.21 152-ФЗ) — make the published Privacy Policy honest.

Daily ARQ cron. Each pass is idempotent (re-run = no-op) and batched. Windows are tunable
via Settings (no migration). The anchors (Item.terminal_at, Deal.cancelled_at, User.deleted_at)
are stamped by the lifecycle listener / account-deletion, so the clocks are precise.

- purge_item_photos: delete S3 objects 7d after item terminal, then clear Item.photos (idem).
- purge_chats: delete ChatMessage 90d after the deal reached COMPLETED/CANCELLED.
- pseudonymize_phones: 30d after account deletion → HMAC the phone + null profile fields;
  12mo later → purge the hash. Also drops device tokens for deleted accounts.
- cleanup_swipe_lefts: physical cleanup of left-swipes older than the recovery window.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, and_, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.models.analytics_event import AnalyticsEvent
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import DealStatus, FeedbackStatus, ItemStatus, PickupRequestStatus
from app.models.feedback import Feedback
from app.models.item import Item
from app.models.pickup_request import PickupRequest
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.services.storage import StorageProvider, make_storage

_log = logging.getLogger("swap.retention")

_ITEM_TERMINAL = (ItemStatus.HANDED_OVER, ItemStatus.REJECTED)
_DEAL_TERMINAL = (DealStatus.COMPLETED, DealStatus.CANCELLED)


async def purge_item_photos(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, days: int, batch: int
) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    # D-59: пока по сделке вещи открыт нерешённый пост-спор — фото НЕ пуржим (это улики для
    # модератора; SLA модерации сверху не ограничен, как и у обычного DISPUTED).
    open_post_dispute = exists().where(
        Deal.item_id == Item.id,
        Deal.post_dispute_opened_at.is_not(None),
        Deal.post_dispute_resolved_at.is_(None),
    )
    async with sm() as session:
        rows = (
            await session.execute(
                select(Item.id, Item.photos)
                .where(
                    Item.status.in_(_ITEM_TERMINAL),
                    Item.terminal_at.is_not(None),
                    Item.terminal_at < cutoff,
                    func.coalesce(func.array_length(Item.photos, 1), 0) > 0,
                    ~open_post_dispute,
                )
                .limit(batch)
            )
        ).all()
    purged = 0
    for item_id, photos in rows:
        for key in photos:  # storage.delete is idempotent (gone key → no-op)
            await storage.delete(key)
        async with sm() as session, session.begin():
            item = await session.get(Item, item_id, with_for_update=True)
            if item is not None and item.photos:
                item.photos = []
                purged += 1
    return purged


async def purge_chats(sm: async_sessionmaker[AsyncSession], *, days: int, batch: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        deal_ids = (
            await session.scalars(
                select(Deal.id)
                .where(
                    Deal.status.in_(_DEAL_TERMINAL),
                    # QS-H3 (B-65): a dispute resolved for the GIVER (admin_resolve outcome=giver)
                    # → COMPLETED with BOTH receiver_confirmed_at AND cancelled_at NULL, so the old
                    # 2-arg coalesce never matched → the (moderator-read, most sensitive) dispute
                    # chat was NEVER purged (152-ФЗ hole). disputed_at is always set on that path
                    # (the deal was DISPUTED first) → the final fallback makes every terminal deal
                    # have a non-null purge anchor.
                    func.coalesce(
                        Deal.receiver_confirmed_at, Deal.cancelled_at, Deal.disputed_at
                    )
                    < cutoff,
                    Deal.id.in_(select(ChatMessage.deal_id.distinct())),  # still has messages
                )
                .limit(batch)
            )
        ).all()
        if not deal_ids:
            return 0
        result = await session.execute(
            delete(ChatMessage).where(ChatMessage.deal_id.in_(deal_ids))
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def pseudonymize_phones(sm: async_sessionmaker[AsyncSession], *, settings: Settings) -> int:
    now = datetime.now(UTC)
    pseudo_cut = now - timedelta(days=settings.phone_pseudonymize_days)
    purge_cut = now - timedelta(days=settings.phone_hash_ttl_days)
    salt = settings.phone_hash_salt.encode()
    count = 0
    async with sm() as session, session.begin():
        # 30d: deleted account, phone not yet pseudonymized → HMAC + null profile fields.
        fresh = (
            await session.scalars(
                select(User).where(
                    User.deleted_at.is_not(None),
                    User.deleted_at < pseudo_cut,
                    User.phone.not_like("pseudo:%"),
                    User.phone.not_like("purged:%"),
                )
            )
        ).all()
        for user in fresh:
            digest = hmac.new(salt, user.phone.encode(), hashlib.sha256).hexdigest()
            user.phone = f"pseudo:{digest}"
            user.name = None
            user.avatar_url = None
            user.city = None
            user.district = None
            user.lat = None
            user.lon = None
            count += 1
        # 12mo: drop the anti-fraud hash entirely (unique per user to avoid collision).
        old = (
            await session.scalars(
                select(User).where(
                    User.phone.like("pseudo:%"),
                    User.deleted_at.is_not(None),
                    User.deleted_at < purge_cut,
                )
            )
        ).all()
        for user in old:
            user.phone = f"purged:{user.id}"
            count += 1
        # Deleted accounts keep no push targets.
        await session.execute(
            delete(DeviceToken).where(
                DeviceToken.user_id.in_(select(User.id).where(User.deleted_at.is_not(None)))
            )
        )
    return count


async def cleanup_swipe_lefts(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(SwipeLeft).where(SwipeLeft.created_at < cutoff)
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_session_analytics(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """D-60 (legal-gate, ст.5 ч.1 п.7): строки analytics_events С session-псевдонимом — это
    поведенческая телеметрия, ей положен потолок хранения (12 мес). Чисто агрегатные записи
    (session_id IS NULL) остаются вечными by design (D-34): в них нечего деанонимизировать."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(AnalyticsEvent).where(
                AnalyticsEvent.session_id.is_not(None), AnalyticsEvent.created_at < cutoff
            )
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_precise_geo(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """B-55: null the private pickup point (and clear geo_pinned) N days after an item goes
    terminal — the true home address must not linger past its purpose (legal gate, same clock as
    photo-purge D-32). A cheap column update, no batching needed."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            update(Item)
            .where(
                Item.geo_pinned.is_(True),
                Item.status.in_(_ITEM_TERMINAL),
                Item.terminal_at.is_not(None),
                Item.terminal_at < cutoff,
            )
            .values(lat=None, lon=None, geo_pinned=False)
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_orphan_tryon_src(storage: StorageProvider, *, hours: int) -> int:
    """Осиротевшие фото тела `tryon-src/` (tester MEDIUM-2): нормальный путь удаляет их
    delete-after-fetch в воркере (+компенсация при фейле enqueue), но жёсткая смерть процесса
    между put и enqueue оставляет ПД-объект навсегда. Любой tryon-src старше N часов —
    гарантированный сирота (цепочка живёт минуты)."""
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    purged = 0
    for key, modified in await storage.list_keys("tryon-src/"):
        ts = modified if modified.tzinfo is not None else modified.replace(tzinfo=UTC)
        if ts < cutoff:
            try:
                await storage.delete(key)
                purged += 1
            except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
                _log.warning("retention: failed to purge orphan %s", key)
    return purged


async def purge_feedback(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """D-72 (BA-gate): «Написать нам» holds free-text UGC tied to a user, so DONE rows get a
    retention window like every other PD-bearing table — purge N days after resolution. Alpha
    volume is tiny → no batching needed."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(Feedback).where(
                Feedback.status == FeedbackStatus.DONE,
                Feedback.resolved_at.is_not(None),
                Feedback.resolved_at < cutoff,
            )
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def purge_pickup_requests(
    sm: async_sessionmaker[AsyncSession], *, days: int, max_age_days: int
) -> int:
    """D-78: заявка на вывоз несёт имя, телефон и свободный комментарий постороннего человека
    (часто вообще не пользователя приложения) — минимизация тут жёстче, чем у Feedback: 90 дней
    после терминального статуса, а не 180.

    Два условия, а не одно (ревью D-78). Первое — терминальные старше `days` по resolved_at.
    Второе — АБСОЛЮТНЫЙ потолок по created_at для всего остального: якорь resolved_at ставится
    только на COMPLETED/DECLINED, поэтому строка, до которой у модератора не дошли руки, жила
    бы вечно. Форма публичная и неаутентифицированная: устойчивый флуд под глобальным капом
    накапливает тысячи таких строк с чужими телефонами, и разгрести их можно было бы только
    руками, отклоняя по одной.
    """
    cutoff = datetime.now(UTC) - timedelta(days=days)
    hard_cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(PickupRequest).where(
                or_(
                    and_(
                        PickupRequest.status.in_(
                            (PickupRequestStatus.COMPLETED, PickupRequestStatus.DECLINED)
                        ),
                        PickupRequest.resolved_at.is_not(None),
                        PickupRequest.resolved_at < cutoff,
                    ),
                    PickupRequest.created_at < hard_cutoff,
                )
            )
        )
        return cast("CursorResult[Any]", result).rowcount or 0


async def run_retention(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """ARQ cron entrypoint — runs all retention passes once. Best-effort; logs counts."""
    _ = ctx
    settings = get_settings()
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    photos = await purge_item_photos(
        SessionFactory, storage, days=settings.photo_purge_days,
        batch=settings.photo_purge_batch_size,
    )
    geo = await purge_precise_geo(SessionFactory, days=settings.photo_purge_days)
    chats = await purge_chats(
        SessionFactory, days=settings.chat_purge_days, batch=settings.retention_batch_size
    )
    phones = await pseudonymize_phones(SessionFactory, settings=settings)
    swipes = await cleanup_swipe_lefts(SessionFactory, days=settings.swipe_left_retention_days)
    analytics_rows = await purge_session_analytics(
        SessionFactory, days=settings.analytics_session_retention_days
    )
    tryon_src = await purge_orphan_tryon_src(storage, hours=settings.tryon_src_orphan_hours)
    feedback_rows = await purge_feedback(SessionFactory, days=settings.feedback_retention_days)
    pickup_rows = await purge_pickup_requests(
        SessionFactory,
        days=settings.pickup_request_retention_days,
        max_age_days=settings.pickup_request_max_age_days,
    )
    result = {
        "photos": photos, "geo": geo, "chats": chats, "phones": phones,
        "swipe_lefts": swipes, "analytics": analytics_rows, "tryon_src_orphans": tryon_src,
        "feedback": feedback_rows, "pickup_requests": pickup_rows,
    }
    _log.info("retention pass: %s", result)
    return result
