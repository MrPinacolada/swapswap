"""Сборка блока `Features` (SWAP 2.0, волна 0, §2.2): потолки тарифа минус потрачено.

Отдельно от `entitlements` (чистые правила, без БД и Valkey), чтобы правила тестировались без
инфраструктуры, а здесь была только сборка.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.enums import CreditWallet
from app.models.feature_usage import FeatureUsage
from app.models.user import User
from app.schemas.features import Features
from app.services import (
    access,
    billing_service,
    budget,
    consent_gate,
    entitlements,
    fashn_credits,
    free_grants,
    free_guard,
    nudge,
    onboarding2_service,
)
from app.services.entitlements import LIMITS, PlanState
from app.services.stylist import quota as stylist_quota


def _window(state: PlanState, part: str, user: User, now: datetime) -> tuple[datetime, datetime]:
    """Границы периода части — для счёта видео по его таблице (ответы Нити считает
    `stylist.quota` по `feature_usage`)."""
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
    tryon_left, tryon_total, tryon_used = await left("tryon")

    openings_left = tryon_sign_left = None
    look_on_me_next_at: date | None = None
    tryon_next_at: datetime | None = None
    look_bonus_open = free_paused = False
    wall = wall_tomorrow = False
    if state.plan == "free":
        # SPEC-2, шаг 5: образ на своём фото — один в местную неделю и награда за новую вещь.
        # Стены больше нет: `wall` и `wall_tomorrow` у бесплатных всегда `false`.
        week_used, week_bonus = await free_grants.week_look(
            session,
            settings,
            phone=user.phone,
            week=entitlements.look_week(user.city, now),
        )
        openings_left = max(
            0,
            entitlements.FREE_LOOKS_PER_WEEK
            + min(week_bonus, entitlements.FREE_LOOK_BONUS_PER_WEEK)
            - week_used,
        )
        if openings_left == 0:
            look_on_me_next_at = entitlements.look_week_next(user.city, now)
        # Награда за новую свою вещь — только если вещь ещё есть куда добавить (tester 17.11).
        look_bonus_open = week_bonus < entitlements.FREE_LOOK_BONUS_PER_WEEK and not (
            await access.wardrobe_full(session, settings, user)
        )
        # Примерки по номеру (шаг 8, D8): решает больший расход — аккаунта или номера, а окно
        # номера идёт от первой регистрации, на которой он тратил примерки.
        anchor, by_phone = await free_grants.tryon_window(
            session, settings, phone=user.phone, fallback_anchor=reg, now=now
        )
        if by_phone > tryon_used:
            total = entitlements.total_credits(state, "tryon", own_items_added=own)
            tryon_left = max(0, (total - by_phone) // cpc)
        if tryon_left == 0:
            tryon_next_at = entitlements.tryon_window_end(
                anchor if by_phone > tryon_used else reg, now
            )
            # SPEC-2, шаг 9 (G2): в день, когда примерки вернутся, — пуш.
            await nudge.mark_back(redis, "tryon", user.id, tryon_next_at)
        free_paused = await free_guard.paused(redis, settings, now)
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
    stylist_reset_at = None
    if limits.stylist_answers is not None:
        stylist_reset_at = entitlements.stylist_reset_at(user.city, now)
        # Волна 4 (1.4, блокер 1): по `feature_usage`, а не по треду — «Очистить переписку»
        # стирает тред, но не возвращает потраченные ответы; отказы и чипы лимит не тратят.
        stylist_left = (await stylist_quota.quota(session, user, now=now)).left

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

    # Волна 5 (5.4): дата — из лимита сборок коллажа (окно 90/30/7), а не от `built_at`: профиль
    # пересчитывается бесплатно и без лимита. Дата есть, только когда в окне не осталось сборок.
    from app.services.mood import builds as mood_builds

    _mood_left, rebuild_at = await mood_builds.left(session, user, now)
    view = await access.view(session, user.id, now)
    wallet = await billing_service.get_balance(sm, settings, user.id, CreditWallet.TRYON)
    look_wallet = await billing_service.get_balance(sm, settings, user.id, CreditWallet.LOOK)
    return Features(
        plan=state.plan,
        period_end=state.period_end,
        look_left=look_left,
        look_next_at=look_next_at,
        on_me_openings_left=openings_left,
        look_on_me_next_at=look_on_me_next_at,
        look_bonus_open=look_bonus_open,
        free_paused=free_paused,
        tryon_next_at=tryon_next_at,
        wall=wall,
        wall_tomorrow=wall_tomorrow,
        tryon_left=tryon_left,
        tryon_total=tryon_total,
        tryon_sign_left=tryon_sign_left,
        stylist_left=stylist_left,
        stylist_total=limits.stylist_answers,
        stylist_reset_at=stylist_reset_at,
        video_left=video_left,
        mood_rebuild_at=rebuild_at if rebuild_at and rebuild_at > now else None,
        queue_priority=limits.queue_priority,
        next_plan=view.next_plan,
        next_starts_at=view.next_starts_at,
        next_period_end=view.next_ends_at,
        access_ends_soon=view.ends_soon,
        can_buy_ahead=view.can_buy_ahead,
        tryon_wallet=max(0, wallet),
        look_wallet=max(0, look_wallet),
        # Демо-логин сторов: ни кнопок доступа, ни перехода в кассу или бота на ревью (D-189).
        access_on=access.selling(settings) and not consent_gate.is_demo_2_0(user),
        wardrobe_full=await access.wardrobe_full(session, settings, user),
        ended_plan=view.ended_plan,
        onboarding2_required=onboarding2_service.required(user, settings),
    )
