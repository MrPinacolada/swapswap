"""Утренний пуш «Сегодня» SWAP 2.0 (волна 1, `08-wave1-spec.md` §5.7).

Крон каждые 15 минут. В 9:00 по поясу города (без города — Москва; 9:00 — граница тихих часов,
поэтому окно 9:00–9:14, раньше не шлём) собирает образ дня ВЕЩАМИ (слейт, 0 ₽) и шлёт
«Образ на сегодня собран. Примерю на тебе, как откроешь» — примерка на ней при открытии (рычаг 4
из 05, решение по вопросу 2 спеки). В субботу, если образ дня — образ недели, текст «на выходные»:
один пуш в день, а не два.

Кому: включила утренние пуши строкой П4 (`push_ask_state.morning`), открыт 2.0, открывала
«Сегодня» за последние 7 дней (молчащим не напоминаем каждый день), не на стене. Маркер NX на
(человек, день); согласие, удаление и бан проверяет `push_service.notify`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models.user import User
from app.services import (
    entitlements,
    free_grants,
    geo,
    push_service,
    today_service,
    weather,
    weather_score,
)
from app.services.weather import make_weather_provider
from app.workers import enqueue

_log = logging.getLogger("swap.today_push")

PUSH_HOUR = 9
WINDOW_MIN = 15
QUIET_FOR = timedelta(days=7)
_MARK = "today:push:{user_id}:{day}"


async def _noop_render(*_a: object, **_k: object) -> None:
    return None


async def today_morning_push(ctx: dict[str, Any], *, now: datetime | None = None) -> int:
    settings = get_settings()
    now = now or datetime.now(UTC)
    redis = ctx.get("redis")
    provider = make_weather_provider(settings)
    async with SessionFactory() as session:
        candidates = list(
            await session.scalars(
                select(User).where(
                    User.deleted_at.is_(None),
                    User.push_ask_state["morning"].astext == "true",
                )
            )
        )
    sent = 0
    for user in candidates:
        try:
            if await _push_one(
                user.id, now=now, redis=redis, provider=provider, storage=ctx.get("storage")
            ):
                sent += 1
        except Exception:  # noqa: BLE001 — один человек не роняет рассылку остальным
            _log.warning("today push failed user=%s", user.id, exc_info=True)
    if sent:
        _log.info("today push sent=%s", sent)
    return sent


async def _push_one(
    user_id: int, *, now: datetime, redis: Any, provider: Any, storage: Any = None
) -> bool:
    settings = get_settings()
    async with SessionFactory() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None:
            return False
        local = geo.local_now(user.city or today_service.DEFAULT_CITY, now)
        if local.hour != PUSH_HOUR or local.minute >= WINDOW_MIN:
            return False
        day = today_service.today_of(user, settings, now)
        # «Открывала за 7 дней» — по отметкам настоящих открытий: слейт собирает и сам пуш (M-5).
        if today_service.opened_since(user, day - timedelta(days=QUIET_FOR.days)) == 0:
            return False
        # Бан: собранный слейт и пуш забаненной не нужны (§5.7, security 19.10 L-7).
        if user.banned_until is not None and user.banned_until > now:
            return False
        if (await entitlements.plan_of(session, user.id)).plan == "free":
            used = await free_grants.counter(
                session, settings, phone=user.phone, name="openings_used"
            )
            if used >= entitlements.free_openings(user.own_items_added):
                return False  # на стене утренний пуш не шлём
        if redis is not None and not await redis.set(
            _MARK.format(user_id=user.id, day=day.isoformat()), "1", nx=True, ex=2 * 86400
        ):
            return False
        snap = await weather.get(redis, provider, settings, user.city) if redis else None
        c = weather_score.conditions_from(snap) if snap is not None else None
        st = await today_service.open_today(
            session,
            redis,
            settings,
            user,
            render=_noop_render,
            c=c,
            now=now,
            allow_render=False,
            storage=storage,
        )
        if st.look is None:
            return False
        event = "today:week" if st.look.kind == "week" else "today:ready"
        if not today_service.render_allowed(user) or (
            redis is not None
            and not await today_service.on_her_budget_ok(
                session, redis, settings, user, now, st.look
            )
        ):
            # Волна 7 (1.10): фото нет или «Образ на мне» выключен — примерки не будет, пуш её не
            # обещает. Образ недели тоже: он рисуется по тому же правилу (сверка 25.10), а
            # «Образ на сегодня готов» в субботу так же верен. И у платной с выбранным бюджетом
            # недели: утром будет образ из любимых, а не свежий на ней.
            event = "today:ready_things"
        look_id = st.look.id
        grown = list(st.grown or [])
    for wid in grown:  # вещи роста Шкафа — на вырезку фона (N-1)
        try:
            await enqueue.enqueue_bg_removal(wid)
        except Exception:  # noqa: BLE001
            _log.warning("today push: bg removal enqueue failed item=%s", wid)
    await push_service.notify(
        SessionFactory, user_ids=[user_id], event_type=event, entity_id=look_id
    )
    return True
