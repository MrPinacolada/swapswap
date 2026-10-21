"""Сборка блока `Features` (SWAP 2.0, волна 0, §2.2): потолки тарифа минус потрачено.

Отдельно от `entitlements` (чистые правила, без БД и Valkey), чтобы правила тестировались без
инфраструктуры, а здесь была только сборка.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import StyleProfile, StylistMessage
from app.models.user import User
from app.schemas.features import Features
from app.services import budget, entitlements, fashn_credits, free_grants, onboarding2_service
from app.services.entitlements import LIMITS, PlanState


def _window(state: PlanState, part: str, user: User, now: datetime) -> tuple[datetime, datetime]:
    """Границы периода части — для счёта ответов Нити и видео по их собственным таблицам."""
    if state.plan != "free" and state.period_start and state.period_end:
        return state.period_start, state.period_end
    days = 30 if part == "stylist" else 90
    n = max(0, (now - user.created_at).days // days)
    start = user.created_at + timedelta(days=days * n)
    return start, start + timedelta(days=days)


async def build(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    user: User,
    *,
    now: datetime | None = None,
) -> Features:
    now = now or entitlements.now_utc()
    state = await entitlements.plan_of(session, user.id)
    cpc = fashn_credits.credits_for(None, settings)
    own = user.own_items_added
    reg = user.created_at

    async def left(part: str) -> tuple[int, int, int]:
        """(осталось вызовов в допуске, всего вызовов за период, потрачено кредитов)."""
        total = entitlements.total_credits(state, part, own_items_added=own)
        key = entitlements.period_key(state, part, registered_at=reg, now=now)
        used = await budget.spent(redis, sm, user_id=user.id, period_key=key, part=part)
        allow = entitlements.allowance(total, part=part, state=state, now=now, credits_per_call=cpc)
        return max(0, (allow - used) // cpc), total // cpc, used

    look_left, _look_total, look_used = await left("look")
    look_next_at = None
    if state.plan != "free" and look_left == 0 and state.period_start is not None:
        total = entitlements.total_credits(state, "look", own_items_added=own)
        if look_used < total:
            weeks = (now - state.period_start).days // 7
            look_next_at = state.period_start + timedelta(days=7 * (weeks + 1))
    tryon_left, tryon_total, _ = await left("tryon")

    openings_left = tryon_sign_left = None
    wall = wall_tomorrow = False
    if state.plan == "free":
        used_openings = await free_grants.counter(
            session, settings, phone=user.phone, name="openings_used"
        )
        openings_left = max(0, entitlements.free_openings(own) - used_openings)
        wall, wall_tomorrow = openings_left == 0, openings_left == 1
        sign_left, _, _ = await left("tryon_sign")
        # Волна 3 (5.3): бесплатная под знак — раз на НОМЕР; после перерегистрации бюджет новый,
        # а маркер тот же, и кнопка не должна обещать то, что `claim` не отдаст.
        if sign_left and await free_grants.was_granted(
            session, settings, phone=user.phone, kind="tryon_sign"
        ):
            sign_left = 0
        tryon_sign_left = sign_left

    limits = LIMITS[state.plan]
    stylist_left = None
    if limits.stylist_answers is not None:
        start, end = _window(state, "stylist", user, now)
        answered = await session.scalar(
            select(func.count()).where(
                StylistMessage.user_id == user.id,
                StylistMessage.author_kind == "nit",
                StylistMessage.status == "done",
                StylistMessage.created_at >= start,
                StylistMessage.created_at < end,
            )
        )
        stylist_left = max(0, limits.stylist_answers - int(answered or 0))

    video_left = 0
    if limits.video_per_period:
        start, end = _window(state, "video", user, now)
        videos = await session.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == user.id,
                FeatureUsage.part == "video",
                FeatureUsage.created_at >= start,
                FeatureUsage.created_at < end,
            )
        )
        video_left = max(0, limits.video_per_period - int(videos or 0))

    built_at = await session.scalar(
        select(StyleProfile.built_at).where(StyleProfile.user_id == user.id)
    )
    rebuild_at = built_at + timedelta(days=limits.mood_rebuild_days) if built_at else None
    return Features(
        plan=state.plan,
        period_end=state.period_end,
        look_left=look_left,
        look_next_at=look_next_at,
        on_me_openings_left=openings_left,
        wall=wall,
        wall_tomorrow=wall_tomorrow,
        tryon_left=tryon_left,
        tryon_total=tryon_total,
        tryon_sign_left=tryon_sign_left,
        stylist_left=stylist_left,
        video_left=video_left,
        mood_rebuild_at=rebuild_at if rebuild_at and rebuild_at > now else None,
        queue_priority=limits.queue_priority,
        onboarding2_required=onboarding2_service.required(user, settings),
    )
