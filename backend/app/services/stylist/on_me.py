"""Нить: образ из ответа «На мне» (SPEC-2, шаг 12; владелец 16.11.2026).

Плитка образа в ответе Нити — раскладка вещей. По кнопке «На мне» (у Pro первый образ ответа — сам,
до `PRO_AUTO_PER_DAY` в сутки) образ рисуется на её фигуре тем же воркером, что фоновая примерка.

Из чего списывается:
- бесплатная — из недельного счёта образов на своём фото (`free_grants.week_look`): один в неделю и
  награда за новую вещь; счёт общий с образом дня на «Сегодня». Засчитывает воркер по готовому
  кадру, как и образ дня;
- Basic и Pro — из бюджета образа тарифа, по настоящей цене способа (`fashn_credits.look_credits`).

Образ для отрисовки — строка `Look(kind='stylist')`, скрытая (`hidden_at`), пока его не отметили ♥:
тогда на полку идёт она же, уже с кадром (`reactions.like`). Товары магазина при этом переносятся
в Шкаф без сердца и до ♥ не видны. Связь с ответом — `Look.client_req_id = nit:<ответ>:<n>` (она же
идемпотентность: второй тап вторую отрисовку не ставит) и `render_look_id` в образе ответа.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import LookSlot
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.services import (
    analytics,
    consent_gate,
    entitlements,
    free_guard,
    limit_hits,
    look_service,
    look_tryon,
    today_service,
    tryon_model,
    tryon_saved,
)
from app.services.storage import StorageProvider
from app.services.stylist import reactions, thread
from app.workers import look_tryon as chain

#: Сколько образов в сутки у Pro рисуется само, без кнопки: ответов у Pro до 60 в сутки, а бюджет
#: образа 32 кредита на срок — без потолка он сгорел бы за день (владелец 16.11: «ок», три).
PRO_AUTO_PER_DAY: Final = 3
#: Отрисовка дольше этого считается сорвавшейся: плитка возвращается к раскладке.
STALE_AFTER: Final = timedelta(minutes=30)
SURFACE: Final = "stylist"


def req_id(answer_id: int, n: int) -> str:
    return f"nit:{answer_id}:{n}"


def state_of(look: Look | None, now: datetime) -> str | None:
    """Состояние плитки по строке образа: `ready` — кадр есть; `pending` — рисуется и не зависла;
    иначе `None` (раскладка и снова кнопка)."""
    if look is None:
        return None
    if look.tryon_result_key:
        return "ready"
    fresh = look.created_at is None or now - look.created_at < STALE_AFTER
    return "pending" if look.render_state in ("queued", "rendering") and fresh else None


def limit_error(next_at: Any = None) -> AppError:
    """Образов на фото сейчас нет: клиент открывает экран доступа (до шага 6 — он же мягкий)."""
    return AppError(
        "stylist_on_me_limit",
        "Образы на тебе на сейчас закончились.",
        402,
        details={"part": "look", "next_at": next_at.isoformat() if next_at else None},
    )


async def _morning_reserve(session: AsyncSession, user: User, now: datetime) -> int:
    """Сколько единиц объёма держим под утренние образы «Сегодня» до конца недельной части срока:
    по одной на каждое оставшееся утро (образ одним запросом стоит одну). Автообраз Pro их не
    трогает: иначе он расходовал бы утренние образы без её нажатия, а это ухудшение условий
    оферты (SPEC-2, шаг 7, юр-гейт 16.11)."""
    state = await entitlements.plan_of(session, user.id, now)
    if state.period_start is None:
        return 0
    weeks = (now - state.period_start).days // 7
    week_end = state.period_start + timedelta(days=7 * (weeks + 1))
    if state.period_end is not None:
        week_end = min(week_end, state.period_end)
    return max(0, (week_end - now).days)


async def _funding(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    calls: int,
    now: datetime,
    *,
    auto: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """(токен списания, контекст бюджета). Бесплатная — недельный счёт, списывает воркер по
    готовому кадру; платная — бюджет образа тарифа. Автообраз Pro оставляет запас на утра."""
    day = today_service.today_of(user, settings, now)
    week = await today_service._free_openings(session, settings, user, day)
    if week is not None:
        if week[0] >= week[1]:
            raise limit_error(day + timedelta(days=7 - day.weekday()))
        if await free_guard.paused(redis, settings, now):
            raise limit_error(free_guard.resumes_at(now))  # предохранитель суток (шаг 8)
        return "", None
    source = tryon_saved.figure(user, settings)
    reserve = await _morning_reserve(session, user, now) if auto else 0
    ctx, next_at = await today_service._look_budget(
        session, redis, settings, user, source, now, calls=calls, reserve=reserve
    )
    if ctx is None:
        raise limit_error(next_at)
    return chain.BUDGET_CHARGE, ctx


async def start(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    enqueue: Callable[..., Awaitable[None]],
    *,
    user: User,
    answer_id: int,
    n: int,
    auto: bool = False,
    entry: bool = False,
) -> list[int]:
    """Поставить отрисовку образа `n` ответа `answer_id` на её фигуре. Возвращает вещи Шкафа,
    которым нужна вырезка фона. Повтор по тому же образу ничего не ставит и не списывает."""
    now = datetime.now(UTC)
    await thread.lock(session, user.id)
    row, looks, look = await reactions._answer_look(session, user.id, answer_id, n)
    existing = await session.scalar(
        select(Look).where(Look.user_id == user.id, Look.client_req_id == req_id(answer_id, n))
    )
    if state_of(existing, now) is not None:
        return []

    try:
        src = tryon_saved.figure(user, settings)  # нет ни фото, ни размера — 409 `model_required`
    except AppError:
        if not entry:
            raise
        # Первый образ входа: размера ещё может не быть — средняя готовая фигура, как у образа дня.
        src = tryon_model.resolve_or_default(user, settings)
    if not consent_gate.foreign_allowed(user, "tryon_body", body_key=src.key):
        raise AppError(
            "trans_border_consent_required",
            "Чтобы примерить образ, включи согласие на обработку фото за рубежом.",
            403,
        )
    members, slots, added, _not_added = await reactions.materialize(
        session, storage, settings, user_id=user.id, look=look, favorite=False
    )
    if not slots:
        raise AppError("stylist_look_gone", "Вещей этого образа уже нет.", 409)

    # Одна цепочка на человека — общий лок с фоновой примеркой и примеркой образа из Шкафа.
    lock = chain.saved_lock_key(user.id)
    if not await redis.set(lock, "starting", nx=True, ex=chain.SAVED_LOCK_TTL):
        raise AppError("tryon_in_progress", "Примерка уже идёт, покажу, как будет готово.", 429)
    try:
        render = existing
        if render is None and look.get("look_id"):
            # Образ уже на полке (♥ раньше «На мне»): кадр ложится на него же.
            render = await session.scalar(
                select(Look).where(Look.id == int(look["look_id"]), Look.user_id == user.id)
            )
        if render is None:
            render = Look(user_id=user.id, kind="stylist", title="Образ от Нити", hidden_at=now)
            session.add(render)
            await session.flush()
            for slot, wid in slots:
                session.add(LookItem(look_id=render.id, wardrobe_item_id=wid, slot=LookSlot(slot)))
            await session.flush()
        rows = (await look_service.members_for(session, [render.id])).get(render.id, [])
        plan = look_tryon.build_plan([(li.slot, wi) for li, wi in rows])
        plan = plan[: settings.wardrobe_tryon_chain_max_garments]
        if not plan:
            raise AppError(
                "look_tryon_nothing_wearable", "В образе нет вещей, которые можно примерить.", 422
            )
        try:
            # Первый образ входа (SPEC-3, шаг 14): грант входа по номеру берёт вызывающий
            # (`onboarding3`), неделю и бюджет не трогаем, расход — частью `onboarding`.
            charge, budget_ctx = (
                ("", None)
                if entry
                else await _funding(session, redis, settings, user, len(plan), now, auto=auto)
            )
        except AppError as exc:
            if exc.error == "stylist_on_me_limit" and not auto:
                state = await entitlements.plan_of(session, user.id, now)
                await limit_hits.note(sm, redis, user, "look", state.plan, now)
            raise
        await session.execute(
            update(Look)
            .where(Look.id == render.id)
            .values(
                client_req_id=req_id(answer_id, n),
                render_state="queued",
                tryon_charge_refunded=False,
                created_at=now,  # от него считается «зависла» (`state_of`)
            )
        )
        looks[n] = {**look, "members": members, "render_look_id": render.id}
        reactions._save(row, looks)
        analytics.emit(
            session,
            "stylist_look_on_me",
            props={
                "source": "entry" if entry else "auto" if auto else "button",
                "steps_total": len(plan),
            },
            actor=user.id,
        )
        await session.commit()
    except BaseException:
        await session.rollback()
        with contextlib.suppress(Exception):
            await redis.delete(lock)
        raise
    with contextlib.suppress(Exception):
        await redis.set(lock, str(render.id), xx=True, ex=chain.SAVED_LOCK_TTL)
    with contextlib.suppress(Exception):
        await chain.park_charge(redis, render.id, charge, budget_ctx)
    if not charge and budget_ctx is None and not entry:
        # Бесплатная: засчитать образ в ту неделю, которую проверили сейчас, а не в неделю города
        # на момент готового кадра — иначе смена города во время отрисовки снова открывала бы
        # неделю (security 17.11, остаток H-1).
        with contextlib.suppress(Exception):
            await redis.set(
                chain.on_me_day_key(render.id),
                today_service.today_of(user, settings, now).isoformat(),
                ex=chain.ON_ME_DAY_TTL,
            )
    try:
        await enqueue(
            user.id,
            render.id,
            src.key,
            [
                {
                    "wardrobe_item_id": s.wardrobe_item_id,
                    "slot": s.slot.value,
                    "fashn_category": s.fashn_category,
                    "garment_key": s.garment_key,
                }
                for s in plan
            ],
            charge,
            budget_ctx,
            chain.ENTRY_SURFACE if entry else SURFACE,
            None,
            src.generation_mode,
        )
    except Exception as exc:
        async with sm() as s2, s2.begin():
            await s2.execute(update(Look).where(Look.id == render.id).values(render_state="failed"))
        with contextlib.suppress(Exception):
            await redis.delete(lock)
        raise AppError(
            "tryon_enqueue_failed", "Не получилось запустить примерку. Попробуй ещё раз.", 503
        ) from exc
    return added


def _auto_key(user: User, settings: Settings, now: datetime) -> str:
    return f"stylist:on_me:auto:{user.id}:{today_service.today_of(user, settings, now).isoformat()}"


async def auto_allowed(session: AsyncSession, redis: Redis, settings: Settings, user: User) -> bool:
    """Pro: первый образ ответа рисуется сам, но не больше `PRO_AUTO_PER_DAY` в сутки. Счёт в
    Valkey; недоступен — не рисуем: без счёта авторасход не делаем. Выключила «Образ на мне
    каждое утро» — сам не рисуем и в чате: тот же выбор «на моём фото без нажатия» (оферта 2.2,
    п. 7.8)."""
    if not user.daily_on_me_enabled:
        return False
    if (await entitlements.plan_of(session, user.id)).plan != "pro":
        return False
    key = _auto_key(user, settings, datetime.now(UTC))
    try:
        used = await redis.incr(key)
        await redis.expire(key, 2 * 86_400)
    except Exception:  # noqa: BLE001
        return False
    return int(used) <= PRO_AUTO_PER_DAY
