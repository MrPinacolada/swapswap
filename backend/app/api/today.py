"""«Сегодня» SWAP 2.0 (волна 1, `08-wave1-spec.md` §5).

Рендер при открытии, один в сутки, кэш на день (05 §2, рычаг 4): только этот путь, со счётчиком
открытий, стеной и выключателем (выдача 1.x `GET /wardrobe/daily` снята 25.10).
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import wardrobe as wardrobe_api
from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    DailyRenderEnqueueDep,
    RedisDep,
    SessionDep,
    StorageDep,
    get_weather_provider,
)
from app.core.config import Settings, get_settings
from app.core.ratelimit import Window, enforce
from app.models.enums import LookSlot
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.schemas.today import (
    PushRowIn,
    TodayAlternative,
    TodayLook,
    TodayOut,
    TodayShopSlot,
    TodayWall,
    TodayWeather,
)
from app.services import (
    access,
    entitlements,
    free_grants,
    geo,
    look_render,
    look_service,
    outfit_service,
    shop_service,
    style_service,
    today_service,
    wardrobe_service,
    weather,
    weather_score,
)
from app.services.tryon_video import MEDIA_TTL_SEC
from app.services.weather import WeatherProvider

router = APIRouter(prefix="/today", tags=["today"])


async def _can_earn_look(session: AsyncSession, settings: Settings, user: User) -> bool:
    if (await entitlements.plan_of(session, user.id)).plan != "free":
        return False
    week = entitlements.look_week(user.city, entitlements.now_utc())
    _used, bonus = await free_grants.week_look(session, settings, phone=user.phone, week=week)
    if bonus >= entitlements.FREE_LOOK_BONUS_PER_WEEK:
        return False
    # Шкаф полон — новую вещь не добавить, звать за наградой некуда (tester 17.11).
    return not await access.wardrobe_full(session, settings, user)


@router.post("", response_model=TodayOut)
async def open_today(
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather_provider: Annotated[WeatherProvider, Depends(get_weather_provider)],
    render: DailyRenderEnqueueDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> TodayOut:
    settings = get_settings()
    await enforce(redis, [Window(f"rl:today:{user.id}", 30, 60)])
    snap = await weather.get(redis, weather_provider, settings, user.city)
    c = weather_score.conditions_from(snap) if snap is not None else None
    # Постановка рендера — ПОСЛЕ commit (tester 19.10 L-1): быстрый воркер успевал записать
    # «rendering», а commit запроса перезаписывал статус обратно на «queued» до конца дня.
    jobs: list[tuple[Any, ...]] = []

    async def _collect(*args: Any) -> None:
        jobs.append(args)

    st = await today_service.open_today(
        session, redis, settings, user, render=_collect, c=c, storage=storage
    )
    await session.commit()
    for args in jobs:
        try:
            await render(*args)
        except Exception:  # noqa: BLE001 — очередь недоступна: статус назад, откроет — поставим
            look_id = int(args[1])
            await session.execute(update(Look).where(Look.id == look_id).values(render_state=None))
            await session.commit()
            with contextlib.suppress(Exception):
                await redis.delete(look_render.RENDER_MARK.format(look_id=look_id))
    # Вещи, перенесённые ростом Шкафа, — на вырезку фона, как «В шкаф» из ленты (N-1).
    for wid in st.grown or []:
        with contextlib.suppress(Exception):
            await enqueue_bg(wid)
    for key in st.orphaned or []:
        with contextlib.suppress(Exception):
            await storage.delete(key)

    look_out: TodayLook | None = None
    if st.look is not None:
        shop_slot: TodayShopSlot | None = None
        if st.shop_product is not None and st.shop_role is not None:
            hydrated = await shop_service._hydrate(session, [st.shop_product.id])
            cards = shop_service.cards_for(storage, hydrated, [st.shop_product.id])
            if cards:
                shop_slot = TodayShopSlot(
                    role=st.shop_role, group_key=st.shop_group, product=cards[0]
                )
        kind = st.look.kind if st.look.kind in ("onboarding", "daily", "week") else "daily"
        look_out = TodayLook(
            kind=kind,
            look=wardrobe_api.look_to_read(st.look, today_service.dressed(st.members), storage),
            composition=today_service.composition(st.members, st.shop_role, st.shop_group),
            why=today_service.why_line(st.members, snap, has_city=bool(user.city)),
            items_line=today_service.items_line(st.members),
            tryon=st.tryon,
            video_url=storage.url(st.look.video_key, ttl_sec=MEDIA_TTL_SEC)
            if st.look.video_key and st.look.video_state == "ready"
            else None,
            reaction=st.look.reaction,
            shop_slot=shop_slot,
        )
    wall = None
    if st.screen in ("wall", "liked"):
        hero = st.hero
        wall = TodayWall(
            hero_look_id=hero.id if hero else None,
            hero_url=storage.url(hero.tryon_result_key)
            if hero is not None and hero.tryon_result_key
            else None,
            # Дата по местному дню города, как шапка «Сегодня»: лайк в 01:30 по Москве — не вчера.
            hero_date=geo.local_day(user.city, hero.created_at) if hero is not None else None,
            hero_kind=None
            if hero is None
            else ("onboarding" if hero.kind == "onboarding" else "liked"),
            # Новая своя вещь даёт бесплатной ещё один образ на фото на этой неделе, раз в неделю
            # (SPEC-2, шаг 5); у платной упор — в бюджет недели.
            can_earn=await _can_earn_look(session, settings, user),
            next_at=st.budget_next_at,
        )
    return TodayOut(
        date=st.day,
        city=user.city,
        weather=TodayWeather(temp_c=snap.temp_c, condition=snap.condition) if snap else None,
        screen=st.screen,
        source=st.source,
        look=look_out,
        reveal=st.reveal,
        push_row=today_service.push_row(user, st.day, st.screen),
        wall_hint=st.wall_hint,
        wall=wall,
    )


@router.get("/alternatives", response_model=list[TodayAlternative])
async def alternatives(
    user: ActiveUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> list[TodayAlternative]:
    """«Другие сочетания» (9г): до трёх составов из её вещей — картинками, без примерки (у
    бесплатных примерки сочетаний нет, 05 §3; у платных — волна 6, через сохранённые сервером
    образы и `look_id`, security H-2)."""
    settings = get_settings()
    await enforce(redis, [Window(f"rl:today_alt:{user.id}", 30, 60)])
    day = today_service.today_of(user, settings, datetime.now(UTC))
    items = await wardrobe_service.list_items(session, user_id=user.id)
    today_look = await session.scalar(
        Look.__table__.select()
        .with_only_columns(Look.id)
        .where(Look.user_id == user.id, Look.daily_on == day)
        .limit(1)
    )
    taken: frozenset[int] = frozenset()
    if today_look is not None:
        members = await look_service.members_for(session, [int(today_look)])
        taken = frozenset(wi.id for _li, wi in members.get(int(today_look), []))
    out: list[TodayAlternative] = []
    seed = user.id * 7919 + day.toordinal()
    lens = await style_service.lens_for(session, redis, user.id)
    for outfit in outfit_service.generate(items, None, count=6, seed=seed, style=lens):
        ids = frozenset(wi.id for _s, wi in outfit.members)
        if ids == taken:
            continue
        transient = Look(
            id=0, user_id=user.id, kind="daily", mannequin=False, off_weather=outfit.off_weather
        )
        pairs = today_service.dressed(
            [
                (LookItem(slot=LookSlot(slot), wardrobe_item_id=wi.id), wi)
                for slot, wi in outfit.members
            ]
        )
        out.append(TodayAlternative(look=wardrobe_api.look_to_read(transient, pairs, storage)))
        if len(out) >= 3:
            break
    return out


@router.post("/push-row", status_code=204, response_class=Response)
async def push_row(body: PushRowIn, user: ActiveUser, session: SessionDep) -> Response:
    """Строка П4: показана, «Больше не предлагать» или «Включить» (утренние пуши)."""
    day = today_service.today_of(user, get_settings(), datetime.now(UTC))
    today_service.note_push_row(user, day, body.action)
    await session.commit()
    return Response(status_code=204)
