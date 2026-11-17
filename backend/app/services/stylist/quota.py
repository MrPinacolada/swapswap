"""Лимиты и учёт Нити (волна 4, `18-wave4-spec.md` 1.4).

Единица лимита — живой ответ модели на свободный вопрос. Быстрые вопросы, уточнения кодом, отказы и
готовые тексты лимит не тратят. Счёт — по `feature_usage` (`feature='stylist_answer'`, `ref_id` = id
ответа, один раз — частичный уникальный индекс m15), а не по треду: «Очистить переписку» стирает
тред, но не возвращает потраченные ответы (блокер 1 гейта).

Каждый вызов провайдера — своя строка (`stylist_route` / `_write` / `_memory` / `_photo`) до вызова;
токены и стоимость дописываются после ответа. Это расход для «Денег», в лимит не идёт.

Режим ответа решается при отправке, под блокировкой человека (один ответ в работе):
- `chip` — быстрый вопрос: модель зовётся, лимит не тратится, свой суточный потолок;
- `full` — живой ответ в лимите;
- `short` — Pro сверх fair-use в сутки: коротко текстом без образов;
- `limit` — Free и Basic без остатка на сегодня, Pro сверх технического потолка: отказ кодом с
  `details.reset_at`; клиент показывает «Нить снова ответит завтра» и кнопку «Открыть сейчас»
  (мягкий лимит, SPEC-0-1 шаг 2; до 16.11 сразу открывался экран доступа, D-189). Кризисный
  текст проходит раньше.

Лимит суточный (владелец 15.11.2026): free 5, basic 15 живых ответов за местные сутки
(`entitlements.stylist_day`), Pro без потолка.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import RateLimited, Window, enforce_fixed
from app.models.feature_usage import FeatureUsage
from app.models.user import User
from app.services import analytics, consent_gate, entitlements
from app.services.entitlements import LIMITS, Plan, PlanState

#: Живой ответ в лимите тарифа.
LIVE = "stylist_answer"
#: Вызовы провайдера — расход, не лимит.
CALL_FEATURES: tuple[str, ...] = (
    "stylist_route",
    "stylist_write",
    "stylist_memory",
    "stylist_photo",
)
PART = "stylist"
Mode = Literal["chip", "full", "short", "limit"]


class StylistUnavailable(AppError):
    """Valkey лежит: без счётчиков платный вызов не делаем (fail-closed, как бюджеты)."""

    def __init__(self) -> None:
        super().__init__("stylist_busy_service", "Нить перегружена, попробуй через минуту.", 503)


@dataclass(frozen=True)
class Quota:
    plan: Plan
    period_key: str
    #: Живых ответов осталось; `None` — без потолка в интерфейсе (Pro).
    left: int | None
    period_end: datetime | None


def _period_end(state: PlanState, user: User, now: datetime) -> datetime | None:
    """Когда вернутся живые ответы: у суточного лимита (free, basic) — следующая местная полночь,
    у Pro (лимита нет) — конец оплаченного срока."""
    if LIMITS[state.plan].stylist_answers is None:
        return state.period_end
    return entitlements.stylist_reset_at(user.city, now)


#: Смена города сдвигает местные сутки. Чтобы переездом туда-сюда не набрать лишнего, за любые
#: 24 часа человек получает не больше двух суточных лимитов (SPEC-0-1, 2.2).
ROLLING_WINDOW = timedelta(hours=24)
ROLLING_FACTOR = 2


async def quota(session: AsyncSession, user: User, *, now: datetime | None = None) -> Quota:
    now = now or entitlements.now_utc()
    state = await entitlements.plan_of(session, user.id)
    key = entitlements.period_key(
        state, PART, registered_at=user.created_at, now=now, city=user.city
    )
    limit = LIMITS[state.plan].stylist_answers
    if limit is None:
        return Quota(state.plan, key, None, _period_end(state, user, now))
    used = await session.scalar(
        select(func.count()).where(
            FeatureUsage.user_id == user.id,
            FeatureUsage.feature == LIVE,
            FeatureUsage.period_key == key,
        )
    )
    left = max(0, limit - int(used or 0))
    if left:
        recent = await session.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == user.id,
                FeatureUsage.feature == LIVE,
                FeatureUsage.created_at > now - ROLLING_WINDOW,
            )
        )
        if int(recent or 0) >= limit * ROLLING_FACTOR:
            left = 0
    return Quota(state.plan, key, left, _period_end(state, user, now))


async def note_limit_hit(session: AsyncSession, redis: Redis, user: User, q: Quota) -> None:
    """Серверный факт «упёрлась в лимит Нити»: раз в сутки на человека (`limit_hit`). Ключ в
    Valkey живёт до конца местных суток; Valkey лежит — событие не пишем, отказ важнее."""
    try:
        key = f"rl:limit_hit:stylist:{user.id}:{q.period_key}"
        first = await redis.set(key, "1", nx=True, ex=172_800)
    except RedisError:
        return
    if first:
        analytics.emit(session, "limit_hit", props={"part": PART, "plan": q.plan}, actor=user.id)
        if q.period_end is not None:
            # SPEC-2, шаг 9 (G2): утром, когда Нить снова отвечает, — пуш.
            from app.services import nudge

            await nudge.mark_back(redis, "stylist", user.id, q.period_end)


def _day() -> int:
    return int(time.time() // 86_400)


def _day_key(kind: str, user_id: int) -> str:
    return f"rl:stylist:{kind}:{user_id}:{_day()}"


async def _bump(redis: Redis, key: str) -> int:
    pipe = redis.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    return int((await pipe.execute())[0])


async def decide_mode(
    redis: Redis, settings: Settings, user: User, q: Quota, *, chip: bool
) -> Mode:
    """Режим ответа и списание суточных потолков. Перебор технического потолка — 429. Valkey
    недоступен — 503: без счётчиков платный вызов не делаем."""
    try:
        await enforce_fixed(
            redis, [Window(f"rl:stylist:{user.id}", settings.stylist_rate_per_min, 60)]
        )
        if consent_gate.is_demo_2_0(user):
            # Демо-логин сторов: Нить для ревью, но со своим маленьким потолком (общий аккаунт).
            if await _bump(redis, _day_key("demo", user.id)) > settings.stylist_demo_per_day:
                raise RateLimited(3600)
        if chip:
            if await _bump(redis, _day_key("chips", user.id)) > settings.stylist_chips_per_day:
                raise RateLimited(3600)
            return "chip"
        # Free и Basic без остатка (у Pro `left` нет): вызывающий открывает экран доступа (D-189).
        if q.left == 0:
            return "limit"
        live = await _bump(redis, _day_key("live", user.id))
    except RedisError as exc:
        raise StylistUnavailable() from exc
    if live > settings.stylist_tech_per_day:
        if q.plan == "pro":  # Pro продавать нечего: экран «Нить ответит завтра»
            return "limit"
        raise RateLimited(3600)
    if q.plan == "pro" and live > settings.stylist_pro_soft_per_day:
        return "short"
    return "full"


async def count_answer(session: AsyncSession, *, user_id: int, answer_id: int, q: Quota) -> None:
    """Засчитать живой ответ — один раз на ответ (повтор задачи ничего не добавит)."""
    stmt = (
        pg_insert(FeatureUsage)
        .values(
            feature=LIVE,
            user_id=user_id,
            calls=0,
            ref_id=answer_id,
            part=PART,
            period_key=q.period_key,
            plan=q.plan,
            funding="budget",
            credits=0,
        )
        .on_conflict_do_nothing(
            index_elements=["feature", "ref_id"],
            # Литералом, не параметром (tester C-1, 22.10): с `$n` Postgres на шестом исполнении
            # переходит на общий план, не узнаёт частичный индекс и отвечает «no unique or
            # exclusion constraint matching the ON CONFLICT» — засчитывание падало бы на каждом
            # соединении воркера после пяти ответов. Как `api/wardrobe.py` (daily_look_revealed).
            index_where=text(f"feature = '{LIVE}'"),
        )
    )
    await session.execute(stmt)


def cost_usd_micro(settings: Settings, model: str, input_tokens: int, output_tokens: int) -> int:
    """Стоимость вызова по токенам; глубокая модель — по своим ставкам, остальные — по быстрым."""
    if model == settings.stylist_model_deep:
        rate_in, rate_out = settings.stylist_deep_in_usd_mtok, settings.stylist_deep_out_usd_mtok
    else:
        rate_in, rate_out = settings.stylist_fast_in_usd_mtok, settings.stylist_fast_out_usd_mtok
    return round(input_tokens * rate_in + output_tokens * rate_out)
