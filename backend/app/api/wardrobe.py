"""Wardrobe (D-66): personal closet — add own / feed garments into a private, bg-removed collection.
Thin router; logic in wardrobe_service. The whole feature sits behind WARDROBE_ENABLED (staged
rollout, like Kids D-58): when off, every route 404s so it's invisible to users."""

from __future__ import annotations

import contextlib
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from sqlalchemy import func, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    BodyCheckDep,
    CurrentUser,
    LookTryOnEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    get_weather_provider,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import (
    RateLimited,
    Window,
    enforce,
    enforce_fixed,
    enforce_look_tryon_quota,
    enforce_tryon_model_photo_quota,
    enforce_wardrobe_own_upload_quota,
)
from app.models.enums import (
    CreditWallet,
    LookSlot,
    WardrobeSourceType,
    WardrobeWarmth,
)
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.wardrobe import (
    CreateCustomCategoryIn,
    CreateLookIn,
    DrawerOrderIn,
    DrawerOrderRead,
    LookItemRead,
    LookLayout,
    LookMissingRead,
    LookReactionIn,
    LookReactionOut,
    LookRead,
    LookTryOnAccepted,
    ModelPresetRead,
    PhotoGuideRead,
    RenameLookIn,
    SetCustomCategoryIn,
    SetDisplayModeIn,
    SetGroupIn,
    SetLookItemIn,
    SetLookLayoutIn,
    SetLookMannequinIn,
    SetModelPresetIn,
    TryOnModelRead,
    WardrobeCounts,
    WardrobeCustomCategoryRead,
    WardrobeFirstSlotRead,
    WardrobeHomeRead,
    WardrobeItemRead,
    WardrobeItemsPage,
    WardrobeLadderRead,
    WardrobeLimits,
    WardrobeMissingRead,
    WardrobePairRead,
    WardrobeShopProductRead,
)
from app.services import (
    analytics,
    billing_service,
    body_photo,
    body_photo_check,
    consent_gate,
    look_reaction,
    look_service,
    look_tryon,
    model_presets,
    outfit_service,
    render_cache,
    shop_service,
    tg_bot_service,
    today_service,
    wardrobe_home,
    wardrobe_service,
    weather,
    weather_score,
)
from app.services.autopost import wording
from app.services.images import process_image_async, read_upload_capped
from app.services.storage import StorageProvider, storage_key
from app.services.weather import WeatherProvider
from app.workers import look_tryon as look_tryon_worker

_settings = get_settings()


def require_wardrobe_enabled() -> None:
    if not get_settings().wardrobe_enabled:  # read live — flip WARDROBE_ENABLED without a redeploy
        raise AppError("not_found", "Не найдено.", 404)


_log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/wardrobe",
    tags=["wardrobe"],
    dependencies=[Depends(require_wardrobe_enabled)],
)


def _to_read(
    wi: WardrobeItem,
    storage: StorageProvider,
    shop_products: dict[int, shop_service.WardrobeProductBrief] | None = None,
) -> WardrobeItemRead:
    # Товар магазина: цена и наличие — ЖИВЫЕ, из каталога, а не из снимка. Карточки может уже не
    # быть (снятие фида унесло, FK погас) — тогда остаётся сам факт источника, без ссылки.
    brief = (
        shop_products.get(wi.shop_product_id)
        if (shop_products and wi.shop_product_id is not None)
        else None
    )
    return WardrobeItemRead(
        id=wi.id,
        source_type=wi.source_type,
        shop_product_id=wi.shop_product_id,
        shop_product=(
            WardrobeShopProductRead(
                id=brief.id,
                title=brief.title,
                price=brief.price,
                store_name=brief.store_name,
                available=brief.available,
            )
            if brief is not None
            else None
        ),
        title=wi.title,
        group_key=wi.group_key,
        custom_category_id=wi.custom_category_id,
        warmth=wi.warmth,
        bg_status=wi.bg_status,
        display_mode=wi.display_mode,
        has_cutout=wardrobe_service.has_cutout(wi),
        photo=storage.url(wardrobe_service.display_key(wi)),
        pair=_pair_read(wi),
        category_word=wording.category_singular(wi.category_key),
    )


def _pair_read(wi: WardrobeItem) -> WardrobePairRead | None:
    """Волна 2, 11д: «Подобрать к ней в магазинах» — чистая функция без запросов к базе."""
    p = wardrobe_home.pair_for(wi)
    if p is None:
        return None
    return WardrobePairRead(groups=list(p.groups), line=p.line, title=p.title, reason=p.reason)


async def _shop_briefs(
    session: AsyncSession, rows: Sequence[WardrobeItem]
) -> dict[int, shop_service.WardrobeProductBrief]:
    """Живые карточки товаров для списка вещей — одним запросом и только когда они там есть.

    Пустой набор id отсекается ДО вызова: у подавляющего большинства шкафов товаров магазина нет
    вовсе, и платить лишним обращением за каждый список гардероба из-за новой фичи нечем.
    """
    ids = [wi.shop_product_id for wi in rows if wi.shop_product_id is not None]
    return await shop_service.briefs_for_wardrobe(session, ids) if ids else {}


async def _read_item(
    session: AsyncSession, storage: StorageProvider, wi: WardrobeItem
) -> WardrobeItemRead:
    """Одна вещь с тем же набором полей, что список (правки вещи отвечают ровно так же)."""
    briefs = await _shop_briefs(session, [wi])
    return _to_read(wi, storage, shop_products=briefs)


def _look_to_read(
    look: Look,
    members: list[tuple[LookItem, WardrobeItem]],
    storage: StorageProvider,
    liked_kind: str | None = None,
) -> LookRead:
    liked = look.src_look_id is not None
    # Волна 3 (5.4): образ из фоновой примерки одной вещи — «примерка» на полке.
    origin: Literal["liked", "built", "tryon"] | None = (
        "liked"
        if liked
        else "tryon"
        if look.kind == "tryon"
        else "built"
        if look.kind == "manual" and look.daily_on is None
        else None
    )
    return LookRead(
        id=look.id,
        title=look.title,
        kind=look.kind,
        reaction=look.reaction,
        origin=origin,
        liked_kind=liked_kind if liked else None,
        liked_at=look.created_at if liked else None,
        created_at=look.created_at,
        has_shop=any(wi.source_type == WardrobeSourceType.SHOP_PRODUCT for _li, wi in members),
        frame="tryon" if look.tryon_result_key else "flat",
        mannequin=look.mannequin,
        daily=look.daily_on is not None,
        off_weather=look.off_weather,  # B-77 этап 2: честная подпись «собран мимо погоды»
        items=[
            LookItemRead(
                slot=li.slot,
                item=_to_read(wi, storage),
                # D-119: объект целиком либо есть, либо его нет. Частично заполненной раскладки не
                # бывает — сервис пишет все четыре поля вместе, — но проверяем всё равно по всем
                # четырём: пол-раскладки на клиенте дало бы вещь, уехавшую без масштаба.
                layout=(
                    LookLayout(
                        dx=li.layout_dx,
                        dy=li.layout_dy,
                        scale=li.layout_scale,
                        deg=li.layout_deg,
                        z=li.layout_z,
                    )
                    if None not in (li.layout_dx, li.layout_dy, li.layout_scale, li.layout_deg)
                    else None
                ),
            )
            for li, wi in members
        ],
        tryon_result_url=(storage.url(look.tryon_result_key) if look.tryon_result_key else None),
        tryon_failed_slot=LookSlot(look.tryon_failed_slot) if look.tryon_failed_slot else None,
    )


# D-115: закрытый набор источников. Свободную строку с клиента в аналитику пускать нельзя —
# props уходят в общую таблицу, и «что угодно» там означает и мусор, и потенциальную утечку.
_ADD_SOURCES = frozenset({"camera", "gallery_single", "batch"})

# §12.2: потолок эхо-строки визуальных осей. Настоящий блок — ~300 символов (9 коротких enum-осей
# + два тега); 4К — щедрый запас, а не приглашение парсить мегабайтный JSON из multipart-поля.
_VISUAL_ATTRS_MAX_LEN = 4096


def _decode_visual_attrs(raw: str | None) -> dict[str, Any] | None:
    """Транспортный декод эхо-блока §12.2: JSON-строка → dict. Любой мусор (не-JSON, не-объект,
    оверсайз) → None МОЛЧА: атрибуты — довесок к созданию вещи, и ронять его они права не имеют
    (доктрина «клэмп, не 422», §4.1). Семантика валидируется дальше в сервисе."""
    if not raw or len(raw) > _VISUAL_ATTRS_MAX_LEN:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        # RecursionError (ревью 2026-08-28): пара тысяч уровней '[' укладывается в потолок 4096
        # и валит рекурсивный спуск json-парсера — это тот же мусор, что не-JSON, а не 500.
        return None
    return data if isinstance(data, dict) else None


@router.post("/items", response_model=WardrobeItemRead, status_code=201)
async def add_own_item(
    # ActiveUser, не CurrentUser (security review 2026-08-19, M-7): загрузка ставит в очередь
    # self-host ONNX-инференс (удаление фона) — платную/дорогую работу по тому же принципу, что
    # уже закрыт для примерки (tryon.py). Временно забаненный не должен продолжать её драйвить.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    enqueue_bg: BgRemovalEnqueueDep,
    photo: Annotated[UploadFile, File()],
    group_key: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
    custom_category_id: Annotated[int | None, Form()] = None,
    # D-118: утепление вещи из того же вызова распознавания, что группа и название. Клиент
    # передаёт его как есть; не передал — вещь считается по кривой группы, как до D-118.
    warmth: Annotated[WardrobeWarmth | None, Form()] = None,
    # B-77 этап 2: атомик из того же детекта. Валидация — в сервисе, по живой таблице Category.
    category_key: Annotated[str | None, Form()] = None,
    # §12.2: эхо блока визуальных осей детекта — JSON-строкой (multipart вложенных структур не
    # знает). Недоверенный вход: сервис перевалидирует через parse_visual_attrs; здесь только
    # транспортный декод — мусорная строка молча падает в None (довесок не роняет создание вещи,
    # та же доктрина «клэмп, не 422», что у сигналов свайпа §4.1).
    visual_attrs: Annotated[str | None, Form()] = None,
    # D-115: откуда кадр — camera | gallery_single | batch. Нигде не хранится, уходит только в
    # аналитику: без него «завели вещь» неотличимо по источнику, а весь смысл работы над
    # наполнением (§3.1 wardrobe-core) в том, какой источник реально работает.
    source: Annotated[str | None, Form()] = None,
) -> WardrobeItemRead:
    # H-4: до этого ручку не метрировало НИЧТО. Потолки шкафа (50/200) были про размер, а не про
    # темп: DELETE освобождает место мгновенно, так что цикл «загрузил → удалил» гонял ONNX на
    # общем воркере без границы и вставал в ту же очередь, что публикация вещей. С D-142 потолков
    # размера нет вовсе, и этот бакет — ЕДИНСТВЕННЫЙ рубеж наполнения.
    # D-142: бакет теперь только про СВОИ кадры — импорт из ленты считается отдельно.
    await enforce_wardrobe_own_upload_quota(redis, _settings, user_id=user.id)
    raw = await read_upload_capped(photo, _settings.max_photo_bytes)
    if not raw or len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Нужно фото до 8 МБ.", 422)
    wi = await wardrobe_service.add_own_item(
        session,
        storage,
        user_id=user.id,
        photo_raw=raw,
        group_key=group_key,
        title=title,
        max_dim=_settings.image_max_dimension,
        custom_category_id=custom_category_id,
        warmth=warmth,
        category_key=category_key,
        visual_attrs=_decode_visual_attrs(visual_attrs),
        source=source if source in _ADD_SOURCES else None,
    )
    await session.commit()
    await enqueue_bg(wi.id)
    return _to_read(wi, storage)


async def _wardrobe_limit(redis: RedisDep, windows: list[Window]) -> None:
    """Анти-DoS-потолки Шкафа 2.0 (security 20.10: M-2, L-2, перепроверка N-1/N-2). Окна
    фиксированные и атомарные (`enforce_fixed`): пачка параллельных запросов пропускает ровно
    `limit`. Best-effort, как `shop._limit`: 429 долетает честно, а упавший Valkey Шкаф не роняет
    (погода тут же написана так же — гардероб без брокера жить обязан)."""
    try:
        await enforce_fixed(redis, windows)
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации Шкафа
        _log.warning("wardrobe rate-limit skipped: Valkey unavailable")


def _home_windows(user_id: int) -> list[Window]:
    """`GET /wardrobe/home` — тот же потолок, что у `POST /today`: подборщик и погода на вызов,
    живому человеку хватает единиц за заход (security 20.10, L-2)."""
    return [Window(f"rl:wardrobe-home:{user_id}", 30, 60)]


@router.get(
    "/home",
    response_model=WardrobeHomeRead,
)
async def wardrobe_home_state(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather_provider: Annotated[WeatherProvider, Depends(get_weather_provider)],
) -> WardrobeHomeRead:
    """Шкаф 2.0 одной ручкой (`11-wave2-spec.md` шаг 2): ступень по своим вещам, числа половин и
    полки, лесенка (1–2 свои), места образа входа (0 своих), строка «не хватает» (3+)."""
    await _wardrobe_limit(redis, _home_windows(user.id))
    s = get_settings()
    snap = await weather.get(redis, weather_provider, s, user.city) if s.shop_feed_enabled else None
    c = weather_score.conditions_from(snap) if snap is not None else None
    st = await wardrobe_home.home(session, redis, s, user, now=datetime.now(UTC), c=c)
    missing: WardrobeMissingRead | None = None
    if st.missing is not None:
        pid = st.missing.product.id
        cards = shop_service.cards_for(storage, await shop_service._hydrate(session, [pid]), [pid])
        if cards:
            missing = WardrobeMissingRead(
                anchor=_to_read(st.missing.anchor, storage),
                product=cards[0],
                group_key=st.missing.group_key,
                title=st.missing.title,
                query=st.missing.query,
                reason_title=st.missing.reason_title,
                reason_sub=st.missing.reason_sub,
            )
    return WardrobeHomeRead(
        stage=st.stage,
        looks_total=st.looks_total,
        own_count=st.own_count,
        shop_count=st.shop_count,
        ladder=WardrobeLadderRead(
            items=[_to_read(wi, storage) for wi in st.ladder.items],
            need=st.ladder.need,
            title=st.ladder.title,
            missing_line=st.ladder.missing_line,
        )
        if st.ladder is not None
        else None,
        missing=missing,
        first_slots=[
            WardrobeFirstSlotRead(
                group_key=f.group_key, label=f.label, item=_to_read(f.item, storage)
            )
            for f in st.first_slots
        ]
        if st.first_slots
        else None,
    )


@router.get("/items", response_model=None)
async def list_items(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    envelope: Annotated[str | None, Query()] = None,
    limit: Annotated[int | None, Query(ge=1)] = None,
    cursor: Annotated[int | None, Query(ge=1)] = None,
    # Шкаф 2.0 (волна 2, 1.1): `own` — половина «Мои», только снятые ею и не отданные. Без
    # параметра — весь шкаф, как раньше.
    source: Annotated[Literal["own"] | None, Query()] = None,
) -> WardrobeItemsPage | list[WardrobeItemRead]:
    """§4.7 (D-106): энвелоп вместо голого массива — но ТОЛЬКО тому, кто его попросил.

    Счётчики приезжают с сервера, потому что при включении пагинации клиентское сведение из
    полного массива молча начнёт считать страницу вместо шкафа. Живая сетка при этом продолжает
    считать бирки локально — ей нужны ещё не долетевшие до сервера вещи партии (см. `counts` в
    WardrobeScreen); серверные агрегаты — источник правды для всего, что не про партию.

    ФЛАГ `envelope` — ЭТО РЕМЕНЬ БЕЗОПАСНОСТИ НА ОКНО ВЫКАТА, а не настройка. Гардероб включён на
    проде, и OTA доезжает не мгновенно (второй холодный старт, а тот, кто не открывал приложение
    неделю, не получит её вообще). Смени форму ответа безусловно — и у всех, кто ещё на старом
    JS, экран падает в момент деплоя бэка. Поэтому старый клиент (без флага) продолжает получать
    ровно тот голый массив, который он умеет читать.

    Убрать вместе с флагом и с ветвью в `mobile/src/api/wardrobe.ts`, когда сборок без него не
    останется. Оба конца помечены D-106, чтобы их нашли одним грепом.

    D-142: пагинация включается КЛИЕНТОМ через `limit`, а не выкатом бэка. Не прислал `limit` —
    получил прежнее поведение: весь шкаф одним куском, `next_cursor = null`. Потолков размера
    шкафа больше нет, поэтому у такого ответа есть свой предохранитель `wardrobe_list_hard_max`
    (по умолчанию 200 — ровно прежний потолок, то есть ни один существующий шкаф не изменился).
    """
    paged = limit is not None
    next_cursor: int | None = None
    if paged:
        page_size = min(
            limit or _settings.wardrobe_list_page_size,
            _settings.wardrobe_list_max_page_size,
        )
        items, next_cursor = await wardrobe_service.list_items_page(
            session, user_id=user.id, limit=page_size, cursor=cursor, own_only=source == "own"
        )
    else:
        items = (
            await wardrobe_service.list_items(session, user_id=user.id, own_only=source == "own")
        )[: _settings.wardrobe_list_hard_max]
    briefs = await _shop_briefs(session, items)
    rows = [_to_read(wi, storage, briefs) for wi in items]
    # Разбор нарочно мягкий: всё непонятное — «не просили». Объявленный `bool` отвечал 422 на
    # `?envelope=` и `?envelope` без значения, то есть ремень безопасности сам ронял экран на
    # пустом флаге (ревью 2026-08-19). Ручка обязана деградировать в старую форму, а не падать.
    if (envelope or "").strip().lower() not in {"1", "true", "yes", "on"}:
        return rows
    # D-142: агрегаты по ВСЕМУ шкафу, а не по отданным строкам. На странице сведение из `items`
    # показывало бы человеку размер страницы вместо размера шкафа.
    agg = await wardrobe_service.aggregates(session, user_id=user.id)
    return WardrobeItemsPage(
        items=rows,
        total=agg.total,
        own_total=agg.own_total,
        own_live_total=agg.own_live_total,
        shop_total=agg.shop_total,
        counts=WardrobeCounts(by_group=agg.by_group, by_category=agg.by_category),
        limits=WardrobeLimits(
            max_custom_categories=_settings.wardrobe_max_custom_categories,
        ),
        next_cursor=str(next_cursor) if next_cursor is not None else None,
    )


@router.get("/items/{wardrobe_item_id}", response_model=WardrobeItemRead)
async def get_item(
    wardrobe_item_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    """Одна вещь по id (D-142). Нужна там, где клиент раньше искал её в полном списке — со
    страницами такой поиск находил бы вещь через раз. 404 и на чужую, и на несуществующую."""
    wi = await wardrobe_service.get_owned_item(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id
    )
    return await _read_item(session, storage, wi)


@router.patch("/items/{wardrobe_item_id}/display-mode", response_model=WardrobeItemRead)
async def set_display_mode(
    wardrobe_item_id: int,
    body: SetDisplayModeIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_display_mode(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, mode=body.display_mode
    )
    await session.commit()
    return await _read_item(session, storage, wi)


@router.patch("/items/{wardrobe_item_id}/group", response_model=WardrobeItemRead)
async def set_group(
    wardrobe_item_id: int,
    body: SetGroupIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_group(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, group_key=body.group_key
    )
    await session.commit()
    return await _read_item(session, storage, wi)


# ---- D-94: пользовательские категории («полки») ----


@router.get("/categories", response_model=list[WardrobeCustomCategoryRead])
async def list_custom_categories(
    user: CurrentUser, session: SessionDep
) -> list[WardrobeCustomCategoryRead]:
    cats = await wardrobe_service.list_custom_categories(session, user_id=user.id)
    return [WardrobeCustomCategoryRead(id=c.id, name=c.name) for c in cats]


@router.post("/categories", response_model=WardrobeCustomCategoryRead)
async def create_custom_category(
    body: CreateCustomCategoryIn, user: CurrentUser, session: SessionDep
) -> WardrobeCustomCategoryRead:
    cat = await wardrobe_service.create_custom_category(
        session,
        user_id=user.id,
        name=body.name,
        max_count=_settings.wardrobe_max_custom_categories,
    )
    await session.commit()
    return WardrobeCustomCategoryRead(id=cat.id, name=cat.name)


@router.get("/drawer-order", response_model=DrawerOrderRead)
async def get_drawer_order(user: CurrentUser, session: SessionDep) -> DrawerOrderRead:
    return DrawerOrderRead(order=await wardrobe_service.get_drawer_order(session, user_id=user.id))


@router.put("/drawer-order", response_model=DrawerOrderRead)
async def set_drawer_order(
    body: DrawerOrderIn, user: CurrentUser, session: SessionDep
) -> DrawerOrderRead:
    order = await wardrobe_service.set_drawer_order(session, user_id=user.id, order=body.order)
    await session.commit()
    return DrawerOrderRead(order=order)


@router.patch("/items/{wardrobe_item_id}/custom-category", response_model=WardrobeItemRead)
async def set_custom_category(
    wardrobe_item_id: int,
    body: SetCustomCategoryIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_custom_category(
        session,
        user_id=user.id,
        wardrobe_item_id=wardrobe_item_id,
        custom_category_id=body.custom_category_id,
    )
    await session.commit()
    return await _read_item(session, storage, wi)


@router.delete("/items/{wardrobe_item_id}", status_code=204, response_class=Response)
async def delete_item(
    wardrobe_item_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    await wardrobe_service.delete_item(
        session, storage, user_id=user.id, wardrobe_item_id=wardrobe_item_id
    )
    await session.commit()
    return Response(status_code=204)


# ---- Looks: compose garments into slotted outfits (D-66). Try-on is a separate later slice. ----


async def _read_look(
    session: SessionDep,
    storage: StorageProvider,
    look: Look,
) -> LookRead:
    members = await look_service.members_for(session, [look.id])
    return _look_to_read(look, members.get(look.id, []), storage)


def _look_write_windows(user_id: int) -> list[Window]:
    """Security 20.10 (M-2): потолок числа образов снят (решение 14.10), и он был единственной
    границей у записи образов. Это анти-DoS-потолок, а не продуктовый лимит: одно сохранение в
    конструкторе — создание и по запросу на слот (до ~9), поэтому 60 в минуту и 500 в сутки живому
    человеку не мешают. Общий на создание и состав."""
    return [
        Window(f"rl:look-write:min:{user_id}", 60, 60),
        Window(f"rl:look-write:day:{user_id}", 500, 86_400),
    ]


@router.post("/looks", response_model=LookRead, status_code=201)
async def create_look(
    body: CreateLookIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
) -> LookRead:
    await _wardrobe_limit(redis, _look_write_windows(user.id))
    look = await look_service.create_look(session, user_id=user.id, title=body.title)
    await session.commit()
    return _look_to_read(look, [], storage)  # freshly created → no members yet


@router.get("/model", response_model=TryOnModelRead)
async def get_tryon_model(
    user: CurrentUser, storage: StorageDep, session: SessionDep
) -> TryOnModelRead:
    """Каталог готовых фигур + что выбрано сейчас. Показывается перед первым образом дня."""
    return _model_read(user, storage)


@router.put("/model", response_model=TryOnModelRead)
async def set_tryon_model_preset(
    body: SetModelPresetIn,
    # ActiveUser, не CurrentUser (security review 2026-08-19, M-7). Тогда обоснование звучало как
    # «смена фигуры сбрасывает кадр и заказывает новую платную цепочку»; сброса больше нет
    # (D-123), но гейт остаётся: выбранная фигура определяет, на ком и в каком режиме поедет
    # СЛЕДУЮЩАЯ платная цепочка, и заблокированному аккаунту нечего ею управлять. Соседи по
    # денежному пути — `POST /wardrobe/model/photo` и оба входа примерки — под гейтом изначально.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
) -> TryOnModelRead:
    """Выбрать готовую фигуру. Прежнее СВОЁ фото при этом удаляется из хранилища: человек ушёл с
    личного фото на общую фигуру, и держать его снимок тела «на всякий случай» мы не вправе."""
    key = model_presets.key_of(body.preset_id)
    if key is None:
        raise AppError("model_preset_unknown", "Такой фигуры нет.", 422)
    old, stale_frames = await body_photo.adopt_model(session, user=user, key=key)
    await session.commit()
    await render_cache.drop_objects(storage, stale_frames)
    # Сегодняшние кадры НЕ сбрасываем (D-123, решение владельца): «смена фигуры в пределах суток
    # не вызывает перерисовки, новая применится в новые сутки». Человек, увидевший образ на
    # средней фигуре и выбравший свою, до вечера смотрит на среднюю — и это нормальное поведение,
    # а не баг.
    #
    # Утром 2026-08-26 это чинили ровно наоборот (B-71: «выбрал XL, вижу M»), и вместе со сбросом
    # тут стояли: снятие redis-маркера отрисовки, гард «та же фигура — ничего не делаем» и сверка
    # фигуры в воркере. Всё это существовало только ради перерисовки и удалено вместе с ней.
    #
    # Кадр при этом не «замораживается» насовсем: если его ещё НЕТ (цепочка сорвалась, маркер
    # истёк, упёрлись в дневной кап), следующее открытие гардероба честно пробует снова — и уже
    # на текущей фигуре, потому что она берётся в момент постановки.
    await body_photo.drop_own_photo(storage, old)
    return _model_read(user, storage)


@router.delete("/model", response_model=TryOnModelRead)
async def delete_tryon_model_photo(
    user: CurrentUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> TryOnModelRead:
    """«Удалить моё фото» (волна 3, 5.7): фото тела, кадры кэша цепочки и кадры примерок на нём
    уходят сразу; образы остаются без кадра; фигура — готовая по размеру. `CurrentUser`: убрать
    своё фото можно и под баном. Своего фото нет — ничего не делаем, 200."""
    # Идущая цепочка на этом фото останавливается с возвратом (ux 20.10). Метка — ДО удаления
    # (гейты 21.10: security L-2 / tester L-7): воркер, проверивший её раньше, после записи кадра
    # перепроверяет и сотрёт свой кадр сам; иначе в окне между коммитом и меткой кадр оставался.
    own = user.tryon_model_key
    if own and not model_presets.is_preset_key(own):
        with contextlib.suppress(Exception):
            await redis.set(
                look_tryon_worker.FORGOTTEN_KEY.format(key=own),
                "1",
                ex=look_tryon_worker.FORGOTTEN_TTL,
            )
    old, objects = await body_photo.forget_own(session, user=user)
    await session.commit()
    await render_cache.drop_objects(storage, objects)
    await body_photo.drop_own_photo(storage, old)
    return _model_read(user, storage)


@router.post("/model/photo", response_model=TryOnModelRead)
async def set_tryon_model_photo(
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    checker: BodyCheckDep,
    photo: Annotated[UploadFile, File()],
) -> TryOnModelRead:
    """Загрузить СВОЁ фото как модель.

    ⚠️ Это ПД другого класса, чем аватар: снимок в полный рост, человек узнаваем целиком. Поэтому
    приватный бакет, EXIF/GPS-strip и собственный префикс — НЕ `tryon-src/`: тот подчищается
    ретеншн-свипом через сутки (`retention.py`, осиротевшие фото тела), и выбранная модель молча
    исчезала бы у человека каждый день.
    """
    # Дневной бакет заведён от того, что здесь 8 МБ на вход и Pillow-ресайз (CPU; с 2026-09-01
    # хотя бы в отдельном потоке, а не поверх event loop). Потолка шкафа тут нет вовсе — фигура
    # ОДНА, каждая новая затирает прежнюю, то есть повторять запрос можно бесконечно.
    # D-142: бакет СВОЙ, а не общий со шкафом. Общим он был исторически, и от этого отказ на смене
    # фигуры съедал бюджет пополнения гардероба, хотя в очередь эта ручка не ставит ничего.
    await enforce_tryon_model_photo_quota(redis, _settings, user_id=user.id)
    data, content_type, ext = await body_photo.read_photo(photo, _settings)
    await _check_body_photo_2_0(session, checker, user, data, content_type)
    key = await body_photo.put_model_photo(storage, data, content_type, ext)
    old, stale_frames = await body_photo.adopt_model(session, user=user, key=key)
    await session.commit()
    # Сегодняшние кадры не сбрасываем — та же причина, что у выбора готовой фигуры (D-123).
    await body_photo.after_switch(storage, old, stale_frames)
    return _model_read(user, storage)


async def _check_body_photo_2_0(
    session: AsyncSession, checker: Any, user: User, data: bytes, content_type: str
) -> None:
    """2.0: своё фото тела проходит ту же проверку, что на входе (§2.3) — иначе снимок с чужими
    людьми, переснятый с «Сегодня», становился бы моделью и уходил в fashn (security 19.10 M-3).
    «Всё равно использовать» здесь нет: отказ — 422 с причиной, экран предлагает другое фото."""
    if consent_gate.is_demo_2_0(user):
        raise AppError("demo_body_photo", "В демо-аккаунте примерка только на готовой фигуре.", 403)
    if not consent_gate.foreign_allowed(user, "body_check"):
        raise AppError("consent_required", "Нужно согласие на передачу фото.", 403)
    result = await checker.check(image=data, mime=content_type)
    if result.check == "done":
        session.add(
            FeatureUsage(
                feature="body_check", user_id=user.id, calls=1, part="photo", funding="free"
            )
        )
        await session.commit()
    if not result.ok:
        first = result.reasons[0] if result.reasons else body_photo_check.REFUSED
        raise AppError(
            "photo_check_failed",
            body_photo_check.REASON_TEXT.get(first, body_photo_check.REASON_TEXT["none"]),
            422,
            details={"reasons": list(result.reasons)},
        )


def _model_read(user: User, storage: StorageProvider) -> TryOnModelRead:
    key = user.tryon_model_key
    chosen_preset = next((p for p in model_presets.PRESETS if p.key == key), None)
    return TryOnModelRead(
        presets=[
            ModelPresetRead(id=p.id, label=p.label, url=storage.url(p.key))
            for p in model_presets.PRESETS
        ],
        chosen_preset_id=chosen_preset.id if chosen_preset else None,
        chosen_url=storage.url(key) if key else None,
        photo_guide=PhotoGuideRead(
            good_url=storage.url(model_presets.PHOTO_GUIDE_GOOD_KEY),
            bad_url=storage.url(model_presets.PHOTO_GUIDE_BAD_KEY),
        ),
    )


@router.get("/looks", response_model=list[LookRead])
async def list_looks(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    # Волна 2 («Все образы»): страница новых сверху. Без параметров — как раньше, но не больше
    # `LOOKS_PAGE_MAX`: потолок образов снят. `cursor` — id последнего образа прошлой страницы.
    limit: Annotated[int | None, Query(ge=1, le=look_service.LOOKS_PAGE_MAX)] = None,
    cursor: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> list[LookRead]:
    looks = await look_service.list_looks(session, user_id=user.id, limit=limit, before_id=cursor)
    members = await look_service.members_for(session, [look.id for look in looks])
    kinds = await look_service.source_kinds(session, looks)
    return [
        _look_to_read(
            look,
            members.get(look.id, []),
            storage,
            liked_kind=kinds.get(look.src_look_id) if look.src_look_id else None,
        )
        for look in looks
    ]


@router.get("/looks/{look_id}", response_model=LookRead)
async def get_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    look = await look_service.get_look(session, user_id=user.id, look_id=look_id)
    members = await look_service.members_for(session, [look.id])
    rows = members.get(look.id, [])
    out = _look_to_read(look, rows, storage)
    if get_settings().shop_feed_enabled:
        out.missing = _look_missing(out, [wi for _li, wi in rows])
    return out


def _look_missing(read: LookRead, items: list[WardrobeItem]) -> LookMissingRead | None:
    """C15 (сверка 26.10): «Не хватает: обувь · в магазинах» в карточке образа → лента 13к."""
    group = outfit_service.missing_in_look(items)
    noun = today_service._TO_LOOK_NOUN.get(group or "")
    if group is None or noun is None or not read.items:
        return None
    anchor = next((r.item for r in read.items if r.item.source_type == "OWN"), read.items[0].item)
    return LookMissingRead(
        group_key=group,
        title=f"Не хватает: {noun}",
        query=f"{noun[:1].upper()}{noun[1:]} к образу",
        anchor_id=anchor.id,
        anchor_photo=anchor.photo,
    )


@router.patch("/looks/{look_id}", response_model=LookRead)
async def rename_look(
    look_id: int,
    body: RenameLookIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.rename_look(
        session, user_id=user.id, look_id=look_id, title=body.title
    )
    await session.commit()
    return await _read_look(session, storage, look)


@router.delete("/looks/{look_id}", status_code=204, response_class=Response)
async def delete_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    keys = await look_service.delete_look(session, user_id=user.id, look_id=look_id)
    await session.commit()
    for key in keys:  # best-effort ПОСЛЕ commit: строка уже удалена, файл не должен осиротеть
        with contextlib.suppress(Exception):
            await storage.delete(key)
    return Response(status_code=204)


@router.post("/looks/{look_id}/hide", status_code=204, response_class=Response)
async def hide_look(look_id: int, user: CurrentUser, session: SessionDep) -> Response:
    """D-121: убрать сегодняшнее предложение из ленты.

    Не удаление, и разница не в вежливости слова. Строка образа дня — это память подбора:
    `_recently_shown` и `_shown_combos` читают такие строки за 14 дней, чтобы не повторяться.
    Удали её — и отвергнутый состав через несколько дней вернётся как новый, то есть человек
    получил бы ровно то, от чего отказался.

    Нового образа взамен НЕ собираем: отрисовка на фигуре — платный внешний вызов, и «скрыл →
    нарисуй другой» превратило бы кнопку в способ гонять его без счёта. Сегодня лента без
    карточки дня, завтра придёт новая.
    """
    await look_service.set_hidden(session, user_id=user.id, look_id=look_id, hidden=True)
    # Как часто прячут — прямой ответ на «нравится ли людям подбор», и собирать его надо с первого
    # дня фичи, а не размечать задним числом.
    analytics.emit(session, "daily_look_hidden")
    await session.commit()
    return Response(status_code=204)


@router.put("/looks/{look_id}/items", response_model=LookRead)
async def set_look_item(
    look_id: int,
    body: SetLookItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
) -> LookRead:
    await _wardrobe_limit(redis, _look_write_windows(user.id))
    look = await look_service.set_item(
        session,
        user_id=user.id,
        look_id=look_id,
        wardrobe_item_id=body.wardrobe_item_id,
        slot=body.slot,
        max_accessories=_settings.wardrobe_max_accessories_per_look,
    )
    await session.commit()
    return await _read_look(session, storage, look)


@router.post("/looks/{look_id}/save", response_model=LookRead, status_code=201)
async def save_daily_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    """D-119: положить образ дня в «Мои образы».

    До этого образ дня было НЕВОЗМОЖНО сохранить вообще: он открывался в том же композере, где
    кнопка активна только при отличии состава от серверного, а у образа дня он совпадает по
    построению. И даже нажатая, она писала бы в саму строку образа дня — в лукбук всё равно ничего
    бы не попало.

    Кадр примерки копируется ПОД НОВЫМ КЛЮЧОМ, а не переиспользуется: удаление любого из двух
    образов стирает файл по своему ключу и осиротило бы картинку второго. Копия best-effort —
    не скопировалось, значит образ сохранён без кадра, и это лучше, чем отказать в сохранении
    из-за хранилища.
    """
    copy, src_key = await look_service.copy_look(session, user_id=user.id, look_id=look_id)
    if src_key:
        # Расширение берём у источника: кадр уже лежит в хранилище, и менять ему тип на копии
        # незачем. Пусто — считаем jpg, как и весь остальной пайплайн примерки.
        ext = src_key.rsplit(".", 1)[-1] if "." in src_key else "jpg"
        dst = storage_key(ext, "tryon")
        # Best-effort: хранилище моргнуло — образ всё равно сохраняем, просто без кадра. Отказать
        # в сохранении из-за картинки значило бы потерять то, ради чего человек нажал кнопку.
        copied = False
        with contextlib.suppress(Exception):
            await storage.copy(src_key, dst)
            copied = True
        if copied:
            copy.tryon_result_key = dst
            copy.tryon_failed_slot = None
    await session.commit()
    return await _read_look(session, storage, copy)


@router.post(
    "/looks/{look_id}/reaction",
    response_model=LookReactionOut,
)
async def react_to_look(
    look_id: int,
    body: LookReactionIn,
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
) -> LookReactionOut:
    """SWAP 2.0, волна 1 (§4): «Нравится / Не очень» на образе входа, дня или недели. На чужой
    образ — 404; та же реакция — no-op. «Нравится» на образе дня кладёт копию в Шкаф (кадр
    копируется под новым ключом, как у «Сохранить»); «Отменить» снимает только свою копию."""
    await enforce(redis, [Window(f"rl:look_reaction:{user.id}", 30, 60)])
    res = await look_reaction.react(
        session,
        user_id=user.id,
        look_id=look_id,
        reaction=body.reaction,
        reasons=body.reasons,
    )
    if res.copy is not None and res.copy_src_key and res.copy.tryon_result_key is None:
        ext = res.copy_src_key.rsplit(".", 1)[-1] if "." in res.copy_src_key else "jpg"
        dst = storage_key(ext, "tryon")
        copied = False
        with contextlib.suppress(Exception):
            await storage.copy(res.copy_src_key, dst)
            copied = True
        if copied:
            res.copy.tryon_result_key = dst
            res.copy.tryon_failed_slot = None
    await session.commit()
    for key in res.doomed_keys:
        with contextlib.suppress(Exception):
            await storage.delete(key)
    look = res.look
    return LookReactionOut(
        look_id=look.id,
        reaction=look.reaction,
        reasons=list(look.reaction_reasons or []),
        saved_look_id=res.copy.id if res.copy is not None else None,
    )


@router.put("/looks/{look_id}/mannequin", response_model=LookRead)
async def set_look_mannequin(
    look_id: int,
    body: SetLookMannequinIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    """D-119: силуэт формы под вещами — у каждого образа свой."""
    look = await look_service.set_mannequin(session, user_id=user.id, look_id=look_id, on=body.on)
    await session.commit()
    return await _read_look(session, storage, look)


@router.put("/looks/{look_id}/layout", response_model=LookRead)
async def set_look_layout(
    look_id: int,
    body: SetLookLayoutIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    """D-119: сохранить ручную раскладку сцены. Один запрос на всю сцену по «Готово»."""
    look = await look_service.set_layout(
        session,
        user_id=user.id,
        look_id=look_id,
        layouts={
            it.wardrobe_item_id: (
                it.layout.dx,
                it.layout.dy,
                it.layout.scale,
                it.layout.deg,
                it.layout.z,
            )
            for it in body.items
        },
    )
    await session.commit()
    return await _read_look(session, storage, look)


# Страховочный TTL in-flight-лока примерки: цепочка ≤ ~3×60с; лок снимает воркер в finally,
# TTL спасает только от жёсткой смерти воркера (иначе юзер залипнет навсегда).
_TRYON_INFLIGHT_TTL_SEC = 15 * 60


@router.post("/looks/{look_id}/tryon", response_model=LookTryOnAccepted, status_code=202)
async def start_look_tryon(
    look_id: int,
    user: ActiveUser,
    session: SessionDep,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
    enqueue_tryon: LookTryOnEnqueueDep,
    file: Annotated[UploadFile, File()],
) -> LookTryOnAccepted:
    """§4.1: примерка ОБРАЗА цепочкой fashn-вызовов. 202 → результат по WS. Гейты в порядке
    дешевизны: consent (403) → быстрый чек оплаты (402) → in-flight-лок (429) → план (422) → фото.
    Списание (D-55 амендмент 2026-07-29): промо → бесплатно; бесплатный счётчик (атомарный
    conditional UPDATE, security-review HIGH) → charge="quota"; счётчик исчерпан → SPEND −1 из
    кошелька LOOK (свой баланс, НЕ примерки) → charge="spend:<key>"; пустой кошелёк → 402
    look_no_credits (клиент открывает paywall луков). Воркер возвращает списание при неполном
    успехе; лок «одна цепочка на юзера» закрывает и промо-безлимит."""
    from datetime import UTC, datetime  # локально: единственный потребитель в модуле

    settings = get_settings()
    # Правило то же, что у образа дня (D-122): согласия требует своё фото, а не сток. Здесь оно
    # выглядит безусловным, и это не расхождение — у ручной примерки другой фигуры не бывает.
    # Кадр тела приходит ФАЙЛОМ в этом же запросе (`file` обязателен), выбранную фигуру она не
    # трогает вовсе, так что «на стоке» примерить нельзя даже при желании: развилки нет, значит
    # нет и второй ветки. Появится вход на сохранённой фигуре — здесь обязан появиться
    # `tryon_model.foreign_render_allowed`, а не второй ответ на тот же вопрос.
    if not consent_gate.foreign_allowed(user, "tryon_body"):  # волна 0 (§3.7): одно правило
        raise AppError(
            "trans_border_consent_required",
            "Чтобы примерить образ, включи согласие на обработку фото за рубежом.",
            403,
        )
    promo = look_tryon.promo_active(
        settings, user_created_at=user.created_at, now=datetime.now(UTC)
    )
    # Быстрый честный отказ по снапшоту (авторитетно списание ниже): бесплатный счётчик
    # исчерпан И кошелёк LOOK пуст → 402 ДО тяжёлого фото-пайплайна.
    if (
        look_tryon.quota_exceeded(settings, used=user.wardrobe_tryon_used, promo=promo)
        and await billing_service.get_balance(sm, settings, user.id, CreditWallet.LOOK) <= 0
    ):
        # Событие №1 для кошелька ОБРАЗОВ (owner 2026-07-30: «открыл гардероб, луки кончились —
        # бот молчал»). Раньше нудж жил только в одиночной примерке, и половина кассы была немой.
        tg_linked = await tg_bot_service.notify_no_credits(
            sm, redis, settings, user.id, CreditWallet.LOOK
        )
        analytics.emit(
            session, "look_tryon_no_credits", props={"tg_linked": tg_linked}, actor=user.id
        )
        await session.commit()
        # D-138 (draft): `user_id` → «упёрлись в лимит» (tryon_look_credits) из обработчика ошибок.
        raise billing_service.NoCredits(CreditWallet.LOOK, user_id=user.id)

    # Дневной потолок цепочек (security review 2026-08-19, MED-3). Стоит ЗДЕСЬ, а не выше: бакет
    # считает только допущенные, а до этой строки запрос ещё мог отвалиться на 402 — списывать
    # бюджет за отказ нельзя (контракт `enforce`). И обязательно ДО in-flight лока, иначе отказ по
    # капу оставил бы лок висеть на 15 минут. Промо кап НЕ снимает: `promo_active()` убирает
    # квоту кошелька, а деньги провайдеру платятся всё те же.
    await enforce_look_tryon_quota(redis, settings, user_id=user.id)

    lock_key = look_tryon.inflight_key(user.id)
    if not await redis.set(lock_key, "1", nx=True, ex=_TRYON_INFLIGHT_TTL_SEC):
        raise AppError("look_tryon_in_progress", "Примерка уже идёт — дождись результата.", 429)

    body_key: str | None = None
    charge = ""  # "" промо | "quota" бесплатный счётчик | "spend:<key>" кошелёк LOOK
    free_before = max(0, settings.wardrobe_tryon_free_looks - user.wardrobe_tryon_used)
    try:
        look = await look_service.get_look(session, user_id=user.id, look_id=look_id)
        members = await look_service.members_for(session, [look.id])
        plan = look_tryon.build_plan([(li.slot, wi) for li, wi in members.get(look.id, [])])
        if not plan:
            raise AppError(
                "look_tryon_nothing_wearable", "В образе нет вещей, которые можно примерить.", 422
            )
        if len(plan) > settings.wardrobe_tryon_chain_max_garments:
            raise AppError(
                "look_tryon_too_many",
                f"Для примерки выбери до {settings.wardrobe_tryon_chain_max_garments} вещей.",
                422,
            )

        raw = await read_upload_capped(file, settings.max_photo_bytes)
        if not raw or len(raw) > settings.max_photo_bytes:
            raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
        # EXIF/GPS-strip + resize, RF-first (ст.18 ч.5) — как в одиночном try-on.
        body_data, body_ct, body_ext = await process_image_async(raw, settings.image_max_dimension)
        body_key = storage_key(body_ext, "tryon-src")
        await storage.put(body_key, body_data, body_ct)

        if not promo:
            # Атомарный резерв бесплатной квоты: инкремент под условием лимита — TOCTOU-гонка
            # конкурентных запросов упирается в БД, а не в прочитанный снапшот. Partial/fail
            # остаются бесплатными: воркер вернёт списание (§4.1).
            res = await session.execute(
                update(User)
                .where(
                    User.id == user.id,
                    User.wardrobe_tryon_used < settings.wardrobe_tryon_free_looks,
                )
                .values(wardrobe_tryon_used=User.wardrobe_tryon_used + 1)
            )
            if (cast("CursorResult[Any]", res).rowcount or 0) > 0:
                charge = "quota"
            else:
                # Бесплатный лук исчерпан → кошелёк LOOK (D-55): SPEND −1 в своей быстрой
                # транзакции (advisory-лок — миллисекунды); пустой баланс → 402 look_no_credits.
                request_key = uuid.uuid4().hex
                await billing_service.spend(sm, settings, user.id, request_key, CreditWallet.LOOK)
                charge = f"spend:{request_key}"
        # Маркер идемпотентности возврата — ОДИН НА ЗАПУСК, а не на всю жизнь лука: флаг
        # ставится воркером при возврате, и без сброса второй прогон того же лука остался бы
        # без компенсации навсегда (ревью D-76). Сбрасываем той же транзакцией, что и списание.
        await session.execute(
            update(Look).where(Look.id == look.id).values(tryon_charge_refunded=False)
        )
        analytics.emit(
            session,
            "look_tryon_started",
            props={"steps_total": len(plan), "promo": promo, "paid": charge.startswith("spend:")},
            actor=user.id,  # D-183
        )
        await session.commit()  # квота/аналитика атомарны; LOOK-спенд ревертится в except ниже
    except Exception:
        # Неудавшийся запуск не должен оставить ни лока, ни ПД-фото тела (tester MEDIUM-2),
        # ни висящего LOOK-списания (реверт идемпотентен, на не-спенд путях он no-op).
        if charge.startswith("spend:"):
            await billing_service.revert_spend(
                sm, user.id, charge.removeprefix("spend:"), CreditWallet.LOOK
            )
        if body_key is not None:
            with contextlib.suppress(Exception):
                await storage.delete(body_key)
        with contextlib.suppress(Exception):
            await redis.delete(lock_key)
        raise

    try:
        await enqueue_tryon(
            user.id,
            look.id,
            body_key,
            [
                {
                    "wardrobe_item_id": s.wardrobe_item_id,
                    "slot": s.slot.value,
                    "fashn_category": s.fashn_category,
                    "garment_key": s.garment_key,
                }
                for s in plan
            ],
            charge,  # воркер: full success → списание остаётся, иначе вернёт по токену
        )
    except Exception as exc:
        # Очередь легла ПОСЛЕ списания — компенсируем всё: возврат квоты/LOOK-кредита, чистка
        # ПД-фото, снятие лока. Юзеру честный 503 с ретраем.
        if charge == "quota":
            await session.execute(
                update(User)
                .where(User.id == user.id)
                .values(wardrobe_tryon_used=func.greatest(User.wardrobe_tryon_used - 1, 0))
            )
            await session.commit()
        elif charge.startswith("spend:"):
            await billing_service.revert_spend(
                sm, user.id, charge.removeprefix("spend:"), CreditWallet.LOOK
            )
        with contextlib.suppress(Exception):
            await storage.delete(body_key)
        with contextlib.suppress(Exception):
            await redis.delete(lock_key)
        raise AppError(
            "look_tryon_enqueue_failed", "Не получилось запустить примерку. Попробуй ещё раз.", 503
        ) from exc

    return LookTryOnAccepted(
        steps=[s.slot for s in plan],
        total=len(plan),
        promo=promo,
        free_looks_left=free_before,  # «до этого запуска» — резерв выше уже мог списать 1
    )


@router.delete("/looks/{look_id}/items/{wardrobe_item_id}", response_model=LookRead)
async def remove_look_item(
    look_id: int,
    wardrobe_item_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.remove_item(
        session, user_id=user.id, look_id=look_id, wardrobe_item_id=wardrobe_item_id
    )
    await session.commit()
    return await _read_look(session, storage, look)


# SWAP 2.0, волна 1 (§5): «Сегодня» рисует образ так же, как Шкаф, — одной сборкой карточки и
# одной строкой «почему так». Публичные имена для `api/today.py`, чтобы не дублировать сборку.
look_to_read = _look_to_read
