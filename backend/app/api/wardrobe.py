"""Wardrobe (D-66): personal closet — add own / feed garments into a private, bg-removed collection.
Thin router; logic in wardrobe_service. The whole feature sits behind WARDROBE_ENABLED (staged
rollout, like Kids D-58): when off, every route 404s so it's invisible to users."""

from __future__ import annotations

import contextlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    CurrentUser,
    DailyRenderEnqueueDep,
    DailyRenderEnqueuer,
    FeedBgRemovalEnqueueDep,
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
    DailyLookRenderQuotaExceeded,
    Window,
    enforce,
    enforce_daily_look_render_quota,
    enforce_look_tryon_quota,
    enforce_tryon_model_photo_quota,
    enforce_wardrobe_feed_quota,
    enforce_wardrobe_own_upload_quota,
)
from app.models.enums import (
    CreditWallet,
    ItemStatus,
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
    AddFeedItemIn,
    ComfortBandRead,
    CreateCustomCategoryIn,
    CreateLookIn,
    DailyLookRead,
    DailySlateRead,
    DailyWeatherRead,
    DrawerColorsIn,
    DrawerColorsRead,
    DrawerOrderIn,
    DrawerOrderRead,
    ItemsOrderIn,
    LookItemRead,
    LookLayout,
    LookRead,
    LookTryOnAccepted,
    ModelPresetRead,
    PhotoGuideRead,
    RenameLookIn,
    ReviewItemIn,
    SetCustomCategoryIn,
    SetDisplayModeIn,
    SetGroupIn,
    SetLookItemIn,
    SetLookLayoutIn,
    SetLookMannequinIn,
    SetModelPresetIn,
    SetTitleIn,
    TryOnModelRead,
    WardrobeCounts,
    WardrobeCustomCategoryRead,
    WardrobeItemRead,
    WardrobeItemsPage,
    WardrobeLimits,
    WardrobeShopProductRead,
    WeatherBadgeRead,
)
from app.services import (
    analytics,
    billing_service,
    consent_gate,
    daily_look_service,
    geo,
    look_caption,
    look_service,
    look_tryon,
    model_presets,
    outfit_service,
    quota_hits,
    render_cache,
    shop_service,
    tg_bot_service,
    tryon_model,
    wardrobe_service,
    weather,
    weather_score,
)
from app.services.images import process_image_async, read_upload_capped
from app.services.storage import StorageProvider, storage_key
from app.services.weather import WeatherProvider, WeatherSnapshot

_settings = get_settings()


def require_wardrobe_enabled() -> None:
    if not get_settings().wardrobe_enabled:  # read live — flip WARDROBE_ENABLED without a redeploy
        raise AppError("not_found", "Не найдено.", 404)


router = APIRouter(
    prefix="/wardrobe",
    tags=["wardrobe"],
    dependencies=[Depends(require_wardrobe_enabled)],
)


# D-142: наружу уходит ОГРУБЛЁННОЕ состояние публикации, а не сырой статус.
#
# Повод — гейт security: у чужой вещи из «Избранного» шкаф отдавал её сырой статус, включая
# модераторское REJECTED, тогда как обычная ручка `GET /items/{id}` те же статусы прячет за 404.
# Владелец 2026-09-09 принял цену импорта («такова цена»), но потребовал консистентности — она
# здесь: одна вокабула на свои и чужие вещи, и подробностей о чужой модерации в ней нет.
#
# Своя вещь видит СЕБЯ полностью: это её публикация, и человек вправе знать, что с ней.
_PUBLIC_STATUS = {
    ItemStatus.PENDING: "PENDING",
    ItemStatus.NEEDS_REVIEW: "PENDING",
    ItemStatus.ACTIVE: "ACTIVE",
    ItemStatus.PENDING_ACCEPTANCE: "RESERVED",
    ItemStatus.RESERVED: "RESERVED",
    ItemStatus.HANDED_OVER: "HANDED_OVER",
}


def _public_status(wi: WardrobeItem, st: wardrobe_service.PublicationState | None) -> str | None:
    if st is None:
        return None
    if wi.source_type == WardrobeSourceType.OWN:
        return st.status.value
    # Чужая вещь: снятая и отклонённая одинаково «недоступна» — почему именно, посторонний знать
    # не должен, и разница кодов сама по себе была бы утечкой решения модерации.
    return _PUBLIC_STATUS.get(st.status, "UNAVAILABLE")


def _to_read(
    wi: WardrobeItem,
    storage: StorageProvider,
    given_ids: frozenset[int] = frozenset(),
    publication_states: dict[int, wardrobe_service.PublicationState] | None = None,
    now: datetime | None = None,
    shop_products: dict[int, shop_service.WardrobeProductBrief] | None = None,
) -> WardrobeItemRead:
    # D-137: связанная вещь ленты — у OWN это её ПУБЛИКАЦИЯ, у FEED_ITEM вещь-ИСТОЧНИК. Оба флага
    # ниже (`given_away`, `item_status`) обязаны смотреть на одну и ту же строку, поэтому она
    # считается один раз и общим хелпером.
    linked = wardrobe_service.linked_item_id(wi)
    st = publication_states.get(linked) if (publication_states and linked is not None) else None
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
        item_id=wi.item_id,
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
        given_away=linked is not None and linked in given_ids,
        reviewed_at=wi.reviewed_at,
        review_decision=wi.review_decision.value if wi.review_decision is not None else None,
        # Предикат считает СЕРВЕР (BA FR-5): сроки живут в настройках, и вторая их копия в бандле
        # разъехалась бы с первой молча — обе выглядели бы правдоподобно.
        review_pending=wardrobe_service.review_pending(
            wi,
            keep_days=_settings.wardrobe_review_keep_days,
            later_hours=_settings.wardrobe_review_later_hours,
            min_age_days=_settings.wardrobe_review_min_age_days,
            now=now,
            # D-142: тот же фильтр, что у серверной колоды. Разъедься они — предикат в списке
            # обещал бы разбор вещи, которой в колоде нет, и наоборот.
            has_live_publication=(
                st is not None and st.status not in wardrobe_service.PUBLISH_TERMINAL_STATUSES
            ),
        ),
        published_item_id=wi.published_item_id,
        item_status=_public_status(wi, st),
        # D-142: сколько попыток исправить осталось у ОТКЛОНЁННОЙ публикации. Только для неё:
        # у живой и у окончательно закрытой чинить нечего, и число там значило бы другое.
        published_resubmits_left=(
            max(0, _settings.item_max_resubmits - st.resubmit_count)
            if st is not None and st.status == ItemStatus.REJECTED
            else None
        ),
        # ОРИГИНАЛ, а не `photo`: в черновике публикации показывать вырезку нельзя — в ленту уедет
        # именно оригинал (FR-2). Только для своих: у чужой вещи публиковать нечего.
        original_photo_url=(
            storage.url(wi.original_photo_key) if wi.source_type == WardrobeSourceType.OWN else None
        ),
    )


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
    """Одна вещь со ВСЕМИ серверными признаками (D-137): бэнд «Отдана» и статус публикации.

    Существует, чтобы правки вещи и разбор отвечали ровно тем же набором полей, что список: до
    D-137 каждая ручка собирала ответ сама, и новое поле пришлось бы дописывать в восемь мест.
    """
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=wi.user_id))
    statuses = await wardrobe_service.publication_states_for(session, [wi])
    briefs = await _shop_briefs(session, [wi])
    return _to_read(wi, storage, given_ids, statuses, shop_products=briefs)


def _look_to_read(
    look: Look,
    members: list[tuple[LookItem, WardrobeItem]],
    storage: StorageProvider,
    given_ids: frozenset[int] = frozenset(),
    saved: bool = False,
) -> LookRead:
    return LookRead(
        id=look.id,
        title=look.title,
        mannequin=look.mannequin,
        daily=look.daily_on is not None,
        saved=saved,
        off_weather=look.off_weather,  # B-77 этап 2: честная подпись «собран мимо погоды»
        items=[
            LookItemRead(
                slot=li.slot,
                item=_to_read(wi, storage, given_ids),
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


@router.post("/items/from-feed", response_model=WardrobeItemRead, status_code=201)
async def add_feed_item(
    body: AddFeedItemIn,
    # ActiveUser, не CurrentUser (D-22; добор по M-7, security review 2026-08-19): импорт из ленты —
    # тот же платный путь, что и своё фото. Ручка читает исходник из S3, пережимает его и ставит в
    # очередь ONNX-вырезку на общем с модерацией воркере. Соседняя `add_own_item` закрыта для
    # забаненных именно за это, а здесь гейт забыли — цикл «добавил → удалил → добавил» гонял
    # платную работу от лица человека, которому вход в продукт уже закрыт.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    # D-142: постановка с ЗАДЕРЖКОЙ — окно отмены. См. `get_feed_bg_removal_enqueuer`.
    enqueue_bg: FeedBgRemovalEnqueueDep,
) -> WardrobeItemRead:
    wi, created = await wardrobe_service.add_feed_item(
        session,
        storage,
        user_id=user.id,
        item_id=body.item_id,
        max_dim=_settings.image_max_dimension,
        # D-142: квота заряжается ВНУТРИ сервиса, а не здесь. Идемпотентный повтор той же вещи
        # возвращает существующую строку и ничего не ставит в очередь — списывать за него бюджет
        # значило бы наказывать за ретрай на таймауте.
        charge_quota=partial(enforce_wardrobe_feed_quota, redis, _settings, user_id=user.id),
    )
    await session.commit()
    if created:  # idempotent re-add returns the existing row without re-processing
        await enqueue_bg(wi.id)
    # A FEED_ITEM's source may already be handed-over by this user (giver) → compute the flag so a
    # re-add response matches GET /items (a fresh add can't be, but the idempotent re-add can).
    return await _read_item(session, storage, wi)


@router.get("/items", response_model=None)
async def list_items(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    envelope: Annotated[str | None, Query()] = None,
    limit: Annotated[int | None, Query(ge=1)] = None,
    cursor: Annotated[int | None, Query(ge=1)] = None,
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
            session, user_id=user.id, limit=page_size, cursor=cursor
        )
    else:
        items = (await wardrobe_service.list_items(session, user_id=user.id))[
            : _settings.wardrobe_list_hard_max
        ]
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    # D-137: статусы связанных вещей — ОДНИМ запросом на весь шкаф, и одно «сейчас» на весь ответ
    # (иначе вещь на границе срока разбора попадала бы в колоду через строку).
    statuses = await wardrobe_service.publication_states_for(session, items)
    briefs = await _shop_briefs(session, items)
    now = datetime.now(UTC)
    rows = [_to_read(wi, storage, given_ids, statuses, now, briefs) for wi in items]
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


@router.get("/review-deck", response_model=list[WardrobeItemRead])
async def review_deck(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 8,
) -> list[WardrobeItemRead]:
    """Колода разбора с сервера (D-142). Дефолт 8 — клиентский `SORT_DECK_CAP`.

    До пагинации клиент тянул весь шкаф и отбирал колоду у себя. Со страницами это перестало
    работать: первая страница — не весь шкаф, и колода собиралась бы из его начала.

    Порядок роутов важен: этот путь объявлен ДО `/items/{wardrobe_item_id}`, иначе FastAPI
    попробовал бы разобрать «review-deck» как число и ответил 422.
    """
    items = await wardrobe_service.review_deck(
        session,
        user_id=user.id,
        limit=limit,
        keep_days=_settings.wardrobe_review_keep_days,
        later_hours=_settings.wardrobe_review_later_hours,
        min_age_days=_settings.wardrobe_review_min_age_days,
    )
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    statuses = await wardrobe_service.publication_states_for(session, items)
    # Одно «сейчас» на весь ответ — тот же довод, что в списке: иначе вещь на границе срока
    # попадала бы в колоду через строку.
    now = datetime.now(UTC)
    # Товаров магазина в колоде разбора не бывает по построению (`review_deck` берёт только OWN) —
    # запрос честно вернёт пусто и обойдётся без обращения к базе (см. `_shop_briefs`).
    briefs = await _shop_briefs(session, items)
    return [_to_read(wi, storage, given_ids, statuses, now, briefs) for wi in items]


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


@router.delete("/categories/{custom_category_id}", status_code=204, response_class=Response)
async def delete_custom_category(
    custom_category_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    await wardrobe_service.delete_custom_category(
        session, storage, user_id=user.id, custom_category_id=custom_category_id
    )
    await session.commit()
    return Response(status_code=204)


@router.put("/items-order", status_code=204, response_class=Response)
async def set_items_order(body: ItemsOrderIn, user: CurrentUser, session: SessionDep) -> Response:
    await wardrobe_service.set_items_order(session, user_id=user.id, ids=body.ids)
    await session.commit()
    return Response(status_code=204)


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


@router.get("/drawer-colors", response_model=DrawerColorsRead)
async def get_drawer_colors(user: CurrentUser, session: SessionDep) -> DrawerColorsRead:
    return DrawerColorsRead(
        colors=await wardrobe_service.get_drawer_colors(session, user_id=user.id)
    )


@router.put("/drawer-colors", response_model=DrawerColorsRead)
async def set_drawer_colors(
    body: DrawerColorsIn, user: CurrentUser, session: SessionDep
) -> DrawerColorsRead:
    """D-99 «Цвет шкафа»: словарь целиком, как и порядок ящиков. Неизвестные ключи расцветок
    клиент рисует дефолтом — палитра живёт в мобилке, бэк стережёт только формат."""
    colors = await wardrobe_service.set_drawer_colors(session, user_id=user.id, colors=body.colors)
    await session.commit()
    return DrawerColorsRead(colors=colors)


@router.patch("/categories/{custom_category_id}", response_model=WardrobeCustomCategoryRead)
async def rename_custom_category(
    custom_category_id: int,
    body: CreateCustomCategoryIn,
    user: CurrentUser,
    session: SessionDep,
) -> WardrobeCustomCategoryRead:
    cat = await wardrobe_service.rename_custom_category(
        session, user_id=user.id, custom_category_id=custom_category_id, name=body.name
    )
    await session.commit()
    return WardrobeCustomCategoryRead(id=cat.id, name=cat.name)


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


@router.patch("/items/{wardrobe_item_id}/title", response_model=WardrobeItemRead)
async def set_title(
    wardrobe_item_id: int,
    body: SetTitleIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_title(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, title=body.title
    )
    await session.commit()
    return await _read_item(session, storage, wi)


@router.post("/items/{wardrobe_item_id}/review", response_model=WardrobeItemRead)
async def review_item(
    wardrobe_item_id: int,
    body: ReviewItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
) -> WardrobeItemRead:
    """D-137: отметить решение сессии разбора («Витрина», §5).

    `keep` — «Оставляю себе», `later` — «Потом», `reset` — Undo (обнуляет отметку целиком).
    Отдаём вещь ЦЕЛИКОМ, а не 204: клиент перерисовывает плитку по тому же объекту, что пришёл в
    списке, и второй формы ответа для одной сущности заводить не за чем.

    Кап 300/час — не UX-лимитер: сессия разбора это десятки жестов с отменами (кап 8 карточек за
    заход, но заходов за час может быть несколько), а 300 останавливает только скрипт. Окно
    `enforce`, а не дневной бакет: разбор бёрстовый по природе, и дневной потолок либо мешал бы
    живому человеку, либо не ловил бы вообще ничего.
    """
    await enforce(redis, [Window(f"rl:wardrobe-review:{user.id}", 300, 3600)])
    wi = await wardrobe_service.set_review(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, decision=body.decision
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


@router.post("/items/{wardrobe_item_id}/retry-bg-removal", response_model=WardrobeItemRead)
async def retry_bg_removal(
    wardrobe_item_id: int,
    # ActiveUser, не CurrentUser (D-22; добор по M-7): ручка затем и существует, чтобы поставить
    # ONNX-вырезку заново. `bg_removal_max_retries` ограничивает число попыток НА ВЕЩЬ, но вход
    # тому, кому платную работу драйвить нельзя, не закрывает.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.retry_bg_removal(
        session,
        user_id=user.id,
        wardrobe_item_id=wardrobe_item_id,
        max_retries=_settings.bg_removal_max_retries,
    )
    await session.commit()
    await enqueue_bg(wi.id)
    return await _read_item(session, storage, wi)


# ---- Looks: compose garments into slotted outfits (D-66). Try-on is a separate later slice. ----


async def _read_look(
    session: SessionDep,
    storage: StorageProvider,
    look: Look,
    given_ids: frozenset[int] = frozenset(),
) -> LookRead:
    members = await look_service.members_for(session, [look.id])
    return _look_to_read(look, members.get(look.id, []), storage, given_ids)


@router.post("/looks", response_model=LookRead, status_code=201)
async def create_look(
    body: CreateLookIn, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    look = await look_service.create_look(
        session, user_id=user.id, title=body.title, max_looks=_settings.wardrobe_max_looks
    )
    await session.commit()
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _look_to_read(look, [], storage, given_ids)  # freshly created → no members yet


@dataclass(frozen=True)
class _RenderOutcome:
    """Чем кончилась попытка заказать кадры: кому картинка едет и упёрлись ли мы в дневной кап."""

    #: id образов, у которых цепочка действительно поставлена (→ `DailyLookRead.tryon_pending`).
    pending: set[int]
    #: Дневной кап отрисовок исчерпан (→ `DailySlateRead.tryon_quota_reached`). Отдельно от пустого
    #: `pending`, потому что пустота бывает по трём разным причинам, а объяснить человеку надо
    #: именно эту: она временная и сама пройдёт в полночь UTC.
    quota_reached: bool


async def _enqueue_renders(
    session: SessionDep,
    redis: RedisDep,
    looks: list[Look],
    source: tryon_model.ModelSource,
    render: DailyRenderEnqueuer,
) -> _RenderOutcome:
    """Поставить отрисовку образов слейта — по одному разу на образ. Возвращает id тех, у кого
    картинка действительно ЕДЕТ, и признак упора в дневной кап.

    План строится тем же `build_plan`, что у ручной примерки: расхождение означало бы, что карточка
    и примерка рисуют разные образы. Оба денежных предохранителя ручного пути тоже здесь: длина
    цепочки и дневной кап.

    Упор в кап — не ошибка запроса: слейт человек получает как обычно, просто без новой картинки.
    Тот же принцип, что у отказа по трансграничному согласию (см. `daily_slate`; с D-122 он бьёт
    только по своему фото).

    ⚠️ И ровно поэтому набор возвращается наружу. «Отдадим слейт без картинки» — половина решения:
    вторая половина в том, что клиент обязан ОТЛИЧИТЬ её от «картинка едет». Он этого не умел и
    рисовал спиннер «Образ готовится» на любой карточке с пустым кадром, то есть при упоре в кап
    человек смотрел на вечную загрузку того, что не приедет никогда, до самой смены суток. Здесь и
    только здесь известно, чем кончилась попытка, — отсюда `DailyLookRead.tryon_pending`.
    """
    pending = [lk for lk in looks if lk.tryon_result_key is None]
    if not pending:
        return _RenderOutcome(set(), False)
    # Выключатель отрисовки (`DAILY_LOOK_RENDER_ENABLED=false`). До маркера и до квоты: ни то, ни
    # другое трогать нельзя, иначе после включения первое открытие упёрлось бы в «уже поставлено»
    # или в сожжённый впустую бакет. Наружу — «кадра не будет, и это не кап»: клиент рисует
    # раскладку вещей, а не спиннер и не подпись про лимит.
    if not _settings.daily_look_render_enabled:
        return _RenderOutcome(set(), False)
    enqueued: set[int] = set()
    members = await look_service.members_for(session, [lk.id for lk in pending])
    for lk in pending:
        plan = look_tryon.build_plan([(li.slot, wi) for li, wi in members.get(lk.id, [])])
        if not plan:
            continue  # нечего надевать (например, только сумка) — платить не за что
        # Тот же кап длины цепочки, что у ручной примерки (`start_look_tryon` → 422
        # look_tryon_too_many). Шаг цепочки — это ПЛАТНЫЙ вызов fashn, а слоистый образ (D-98:
        # платье поверх верха и низа, плюс верхняя одежда и обувь) даёт пять шагов при капе в
        # четыре. Кап стоял только на ручном пути, хотя план строит один и тот же `build_plan`.
        #
        # Здесь режем, а не отвергаем: образ собрали МЫ, человек его не выбирал, и отказ означал бы
        # «предложили комплект, но показывать не будем». Режется ХВОСТ — порядок цепочки идёт от
        # тела наружу, и обрезать голову значит надевать пальто на голое тело.
        plan = plan[: _settings.wardrobe_tryon_chain_max_garments]
        # Маркер «уже поставлено». `nx` — атомарная защита от двух параллельных открытий экрана;
        # срок заведомо длиннее цепочки (она идёт минуты), чтобы повтор не удвоил счёт, но и не
        # вечный — иначе сорвавшийся рендер никогда бы не попробовали заново.
        if not await redis.set(_RENDER_MARK.format(look_id=lk.id), "1", nx=True, ex=1800):
            # Маркер уже стоит — цепочку поставил предыдущий запрос, и она идёт прямо сейчас.
            # Для клиента это «картинка едет», а не «её не будет»: карточка ждёт по делу.
            enqueued.add(lk.id)
            continue
        # Дневной кап — ПОСЛЕ маркера и ДО постановки. Порядок не косметика: бакет считает только
        # допущенные, а до маркера мы ещё не знаем, будет ли новая цепочка вообще. Человек,
        # заглянувший в гардероб пять раз за утро, доходит сюда все пять раз — проверка выше сожгла
        # бы бюджет за четыре рендера, которых не было.
        try:
            await enforce_daily_look_render_quota(redis, _settings, user_id=lk.user_id)
        except DailyLookRenderQuotaExceeded:
            # Маркер снимаем: он значит «отрисовка поставлена», а её не поставили. Оставить —
            # значит запретить рендер этого образа ещё на полчаса и после того, как кап перестанет
            # быть при чём (сутки сменились, человек сменил фигуру).
            with contextlib.suppress(Exception):
                await redis.delete(_RENDER_MARK.format(look_id=lk.id))
            # D-138 (draft): отказ проглочен и до обработчика ошибок не дойдёт — «упёрлись в
            # лимит» пишем здесь сами (BA 02 AC-12). Своей сессией, а не сессией запроса: в ней
            # сейчас несохранённый слейт, и коммит посреди выдачи — не место для учёта.
            await quota_hits.record_detached(lk.user_id, "daily_look")
            # `enqueued` намеренно не пополняем — ни этим образом, ни теми, до кого не дошли:
            # кап дневной и общий на юзера, остальным он откажет так же. Пустое место в наборе и
            # есть тот самый сигнал «картинки не будет», ради которого он возвращается.
            #
            # А вот ПОЧЕМУ её не будет, из пустого места не следует: ровно так же выглядят «своё
            # фото без согласия на трансграничную передачу» и «в образе нечего надевать». Для
            # человека это три разных новости — одна чинится согласием, вторая не чинится никак,
            # третья пройдёт сама в полночь UTC. Отсюда отдельный признак наружу.
            return _RenderOutcome(enqueued, True)
        await render(
            lk.user_id,
            lk.id,
            source.key,
            [dict(step.__dict__) for step in plan],
            source.generation_mode,
        )
        enqueued.add(lk.id)
    return _RenderOutcome(enqueued, False)


def _note_of(
    members: list[tuple[LookItem, WardrobeItem]], snap: WeatherSnapshot | None
) -> str | None:
    """Погодная оговорка для карточки. `None` — сказать нечего, и карточка молчит.

    Осталась ради сборок, разошедшихся до появления баджа: они читают только это поле."""
    if snap is None:
        return None
    c = weather_score.conditions_from(snap)
    return outfit_service.weather_note((wi for _, wi in members), c.t_ref)


def _badge_of(
    members: list[tuple[LookItem, WardrobeItem]], snap: WeatherSnapshot | None
) -> WeatherBadgeRead | None:
    """Погодный бадж карточки. Считается на КАЖДЫЙ запрос по свежему снимку, тогда как сам образ
    подобран один раз за сутки — в этом и смысл: бадж и есть то, что обновляется."""
    if snap is None:
        return None
    tone, text = outfit_service.weather_badge(
        (wi for _, wi in members), weather_score.conditions_from(snap)
    )
    return WeatherBadgeRead(tone=tone, text=text)


def _band_of(members: list[tuple[LookItem, WardrobeItem]]) -> ComfortBandRead | None:
    """B-77 этап 2: полоса уместности off_weather-образа. Зовётся ТОЛЬКО для образов, собранных
    мимо погоды (BA FR-4.1) — на каждый образ подпись-диапазон уже отклонена владельцем как шум
    (см. докстринг `outfit_service.weather_note`). `None` — полоса не ограничена или считать не
    по чему; клиент тогда показывает generic-подпись по самому флагу (FR-4.3)."""
    band = outfit_service.comfort_band(wi for _, wi in members)
    if band is None:
        return None
    lo, hi = band
    return ComfortBandRead(min_c=lo, max_c=hi)


async def _remember_shown(
    session: AsyncSession,
    looks: list[Look],
    members: dict[int, list[tuple[LookItem, WardrobeItem]]],
    snap: WeatherSnapshot,
    badges: dict[int, WeatherBadgeRead | None],
    bands: dict[int, ComfortBandRead | None],
) -> None:
    """Записать, ЧТО ИМЕННО увидел человек на карточке. Один раз на образ, дальше не трогаем.

    Зачем вообще (owner 2026-09-04): владелец разбирает выдачу в CRM спустя дни и обязан видеть ту
    подпись, что стояла под кадром в то утро. Пересчитать её потом невозможно — снимок погоды живёт
    в Валки час и в БД не попадает, поэтому единственный момент, когда правду можно зафиксировать,
    это сама выдача.

    Почему запись однократная. Слейт запрашивается на каждом открытии гардероба, и перезапись
    отвечала бы на другой вопрос — «что человек видел в последний раз», а не «что ему показали».
    Гард стоит ДВАЖДЫ: по загруженному объекту (чтобы на горячем пути не слать UPDATE вообще) и в
    самом `WHERE` (чтобы два одновременных открытия не переписали друг друга).

    Баллы вещей кладутся снимком, а не считаются потом заново: у вещи могут переопределить
    утепление или атомарную категорию, и пересчёт задним числом описывал бы решение, которого
    подбор не принимал.
    """
    now = datetime.now(UTC)
    c = weather_score.conditions_from(snap)
    wrote = False
    for lk in looks:
        if lk.shown_as is not None:
            continue
        badge = badges.get(lk.id)
        if badge is None:  # без баджа подписи на экране нет — записывать нечего
            continue
        band = bands.get(lk.id)
        payload: dict[str, Any] = {
            "at": now.isoformat(),
            "temp_c": snap.temp_c,
            "feels_like_c": snap.feels_like_c,
            "condition": snap.condition,
            "t_ref": round(c.t_ref, 2),
            "badge_tone": badge.tone,
            "badge_text": badge.text,
            "caption": look_caption.caption(snap.feels_like_c, snap.condition, badge.text),
            # Вторая строка есть ТОЛЬКО у образа, собранного мимо погоды, — ровно как на экране.
            "off_weather_line": (
                look_caption.off_weather_line(
                    band.min_c if band else None, band.max_c if band else None
                )
                if lk.off_weather
                else None
            ),
            "comfort_band": [band.min_c, band.max_c] if band else None,
            "scores": {
                str(wi.id): round(outfit_service.item_score(wi, c), 1)
                for _, wi in members.get(lk.id, [])
            },
        }
        await session.execute(
            update(Look)
            .where(Look.id == lk.id, Look.shown_as.is_(None))
            .values(shown_at=now, shown_as=payload)
        )
        lk.shown_at, lk.shown_as = now, payload
        wrote = True
    # Коммит только когда что-то записали: после первого открытия за сутки все образы уже со
    # снимком, и безусловный commit на каждом `/wardrobe/daily` был лишним round-trip'ом на
    # горячем пути (ревью 2026-09-04, F13).
    if wrote:
        await session.commit()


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
    old = user.tryon_model_key
    user.tryon_model_key = key
    stale_frames = await _purge_frames_of(session, user.id, old)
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
    await _drop_own_photo(storage, old)
    return _model_read(user, storage)


@router.post("/model/photo", response_model=TryOnModelRead)
async def set_tryon_model_photo(
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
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
    raw = await read_upload_capped(photo, _settings.max_photo_bytes)
    if not raw or len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    data, content_type, ext = await process_image_async(raw, _settings.image_max_dimension)
    key = storage_key(ext, "tryon-model")
    await storage.put(key, data, content_type)

    old = user.tryon_model_key
    user.tryon_model_key = key
    stale_frames = await _purge_frames_of(session, user.id, old)
    await session.commit()
    await render_cache.drop_objects(storage, stale_frames)
    # Сегодняшние кадры не сбрасываем — та же причина, что у выбора готовой фигуры (D-123).
    await _drop_own_photo(storage, old)
    return _model_read(user, storage)


async def _purge_frames_of(session: AsyncSession, user_id: int, old_key: str | None) -> list[str]:
    """SWAP 2.0, волна 0 (§2.4): прежнее СВОЁ фото уходит — уходят и кадры кэша цепочки,
    нарисованные на нём (производные фото тела, ПД). Кадры на готовой фигуре — наш сток, их не
    трогаем: вернувшись к той же фигуре, человек снова попадёт в кэш."""
    if not old_key or model_presets.is_preset_key(old_key):
        return []
    return await render_cache.purge_user(session, user_id)


async def _drop_own_photo(storage: StorageProvider, key: str | None) -> None:
    """Убрать прежнее СВОЁ фото. Готовые фигуры не трогаем — они общие. Best-effort: не удалилось
    — не повод валить запрос, объект подберёт ретеншн."""
    if not key or model_presets.is_preset_key(key):
        return
    with contextlib.suppress(Exception):
        await storage.delete(key)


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


@router.get("/daily", response_model=DailySlateRead)
async def daily_slate(
    # ActiveUser, не CurrentUser (security review 2026-08-19, M-7): открытие гардероба ставит
    # платную цепочку к зарубежному провайдеру. Забаненному (D-22) закрыты оба входа ручной
    # примерки — этот остался открыт, хотя платит из того же кармана.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather_provider: Annotated[WeatherProvider, Depends(get_weather_provider)],
    render: DailyRenderEnqueueDep,
) -> DailySlateRead:
    """§3.3 «Образ дня»: что надеть сегодня из того, что уже в шкафу.

    Считается один раз за день и дальше отдаётся как есть — человек, вернувшийся в обед, обязан
    увидеть тот же комплект, что утром. Дата — местная по городу человека (волна 0 SWAP 2.0, §3.3;
    до неё была UTC, и у Владивостока «новый день» наступал в 10 утра). Окно погоды скользящее.

    Погода необязательна во всех смыслах: провайдер лёг — подбор идёт без отсева, а не падает.
    """
    snap = await weather.get(redis, weather_provider, _settings, user.city)
    # Сырые условия, а не готовые баллы по группам (D-118): подбор считает балл НА ВЕЩЬ, с учётом
    # её утепления, и словарь по группам был бы прямым запретом на этот сигнал.
    c = weather_score.conditions_from(snap) if snap is not None else None
    today = geo.local_day(user.city, datetime.now(UTC))

    orphaned: list[str] = []
    picked = await daily_look_service.slate(
        session, user_id=user.id, on_date=today, c=c, orphaned_keys=orphaned
    )
    looks = picked.looks
    await session.commit()

    # D-121: человек убрал сегодняшнее предложение из ленты. Отсев стоит ЗДЕСЬ, а не в подборе:
    # там скрытая строка обязана и дальше значить «слейт на сегодня уже есть», иначе следующее же
    # открытие гардероба соберёт и оплатит новый образ взамен скрытого. Здесь же он должен стоять
    # ДО постановки рендера — платить за кадр, который никто не увидит, незачем.
    #
    # Флаг едет наружу, потому что «карточки нет» и «карточку убрали» — разные вещи для текста
    # рядом с лентой: без него человеку с полным шкафом сразу после его же действия говорилось бы
    # «в шкафу нет ничего подходящего под такую погоду», то есть неправда.
    daily_hidden = any(lk.hidden_at is not None for lk in looks)
    looks = [lk for lk in looks if lk.hidden_at is None]

    # Кадры удалённых старых слейтов — best-effort ПОСЛЕ коммита: строки уже нет, файл не должен
    # осиротеть. Тот же порядок, что у ручного удаления образа.
    for key in orphaned:
        with contextlib.suppress(Exception):
            await storage.delete(key)

    # Отрисовка на модели. Это деньги, поэтому от повтора защищаемся МАРКЕРОМ НА ОБРАЗ, а не
    # признаком «слейт только что создан».
    #
    # Сначала я привязался к созданию слейта — и это был баг. Слейт создаётся на первом открытии
    # гардероба, а модель человек выбирает уже ПОСЛЕ, глядя на предложение в ленте. К этому моменту
    # слейт сегодняшний уже есть, `created` равно False, и рендер не запускался бы до завтра:
    # человек выбрал фигуру и остался смотреть на пустые карточки весь день.
    #
    # Маркер решает обе задачи разом. Ставится только если образ ещё не отрисован; живёт дольше
    # самой длинной цепочки, поэтому пять открытий подряд дают один рендер, а не пять. И когда
    # истечёт — неудавшийся рендер попробуется заново на следующем открытии, чего признак создания
    # не умел вовсе.
    #
    # Фигура не выбрана — рисуем на средней (owner 2026-08-26). Раньше здесь стоял отказ, и
    # человек, не дошедший до выбора, видел карточку без картинки — то есть ровно тот, кого
    # картинка и должна была привести в гардероб.
    #
    # ⚠️ Согласие на трансграничную передачу (Цель 4) требуется НЕ ВСЕГДА, и порядок строк здесь
    # именно поэтому такой: сначала считаем, на КОМ рисуем, и только потом спрашиваем про
    # согласие. На стоковой фигуре наружу уходит наш собственный сток, а не изображение человека —
    # согласия она не требует (D-122). На своём фото требует, и без него рендер не ставится.
    #
    # Прежняя редакция гейтила согласием любой рендер, включая сток, и это било по самому частому
    # случаю: у человека без галочки нет и своего фото, рисуем мы его на пресете, а картинку он
    # всё равно не видел.
    #
    # Отказ здесь не ошибка запроса: слейт человек получает как обычно, просто без картинок на
    # теле. И вот ЭТОГО он по-прежнему не понимает — но теперь только в одном случае из прежних
    # двух, когда фигура это его собственное фото. Ручная примерка отвечает 403 и поднимает
    # карточку согласия на месте, а здесь отказывать некому: рендер асинхронный. Открытый долг,
    # сузившийся до своего фото; кап (ниже) закрыл только свою треть тройки.
    #
    # `rendering` — те, у кого картинка ЕДЕТ. Пустой кадр и «кадр в пути» — разные состояния
    # карточки, и различать их обязан сервер: клиент видит только пустое поле и до этой правки
    # рисовал на нём вечный спиннер. Без согласия набор пуст целиком, и это правильно — рендера
    # не будет, значит и ждать нечего.
    rendering = _RenderOutcome(set(), False)
    source = tryon_model.resolve_or_default(user, _settings)
    if looks and tryon_model.foreign_render_allowed(user, source):
        rendering = await _enqueue_renders(session, redis, looks, source, render)

    members = await look_service.members_for(session, [lk.id for lk in looks])
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    saved_srcs = await look_service.saved_sources(
        session, user_id=user.id, src_look_ids=[lk.id for lk in looks]
    )

    # D-120: показывать ли полноэкранный экран «образ на сегодня готов». Условия считает СЕРВЕР:
    # есть образ, кадр уже дошёл (без него показывать нечего — плоская раскладка это не то, ради
    # чего экран заказан) и сегодня его ещё не показывали. Отдельно спрашивать про согласие и про
    # порог разнообразия не нужно: без них не было бы ни образа, ни кадра.
    reveal = bool(looks) and looks[0].tryon_result_key is not None
    reveal = reveal and user.daily_look_revealed_on != today

    # Бадж и полоса считаются ОДИН раз и переиспользуются: то, что уедет в ответ, и то, что ляжет
    # в снимок для CRM, обязано быть одним и тем же значением, а не двумя одинаковыми на вид
    # вычислениями. B-77 этап 2: полоса — только у образов мимо погоды (FR-4.1), остальным None.
    badges = {lk.id: _badge_of(members.get(lk.id, []), snap) for lk in looks}
    bands = {lk.id: (_band_of(members.get(lk.id, [])) if lk.off_weather else None) for lk in looks}
    if snap is not None and looks:
        await _remember_shown(session, looks, members, snap, badges, bands)

    return DailySlateRead(
        date=today,
        reveal=reveal,
        hidden=daily_hidden,
        tryon_quota_reached=rendering.quota_reached,
        rotation_exhausted=picked.rotation_exhausted,
        variety_short=picked.variety_short,
        looks=[
            DailyLookRead(
                **_look_to_read(
                    lk, members.get(lk.id, []), storage, given_ids, lk.id in saved_srcs
                ).model_dump(),
                weather_badge=badges[lk.id],
                weather_note=_note_of(members.get(lk.id, []), snap),
                tryon_pending=lk.id in rendering.pending,
                comfort_band=bands[lk.id],
            )
            for lk in looks
        ],
        missing_groups=await daily_look_service.missing(session, user_id=user.id),
        weather=(
            DailyWeatherRead(
                temp_c=snap.temp_c, feels_like_c=snap.feels_like_c, condition=snap.condition
            )
            if snap is not None
            else None
        ),
    )


@router.post("/daily/revealed", status_code=204, response_class=Response)
async def mark_daily_look_revealed(user: CurrentUser, session: SessionDep) -> Response:
    """D-120: полноэкранный показ образа дня состоялся.

    Отмечает КЛИЕНТ и только после того, как экран действительно появился. Ставить отметку на
    выдаче слейта нельзя: слейт запрашивается и тогда, когда человек просто зашёл в гардероб, и
    единственный за сутки показ сгорал бы, ни разу не показавшись.
    """
    today = geo.local_day(user.city, datetime.now(UTC))
    user.daily_look_revealed_on = today
    # D-138 (draft): показ — на КОНКРЕТНЫХ образах дня, а не только на человеке. Поле на юзере
    # перезаписывается каждый день без истории, а строки образов живут 14 дней — поэтому факт
    # показа уходит в append-only `feature_usage` (`daily_look_revealed`, calls=0, ref_id = id
    # образа). Пара «daily_look без daily_look_revealed на тот же ref_id» и есть «рендер впустую».
    # Идемпотентно НА УРОВНЕ БД: partial unique index `(feature, ref_id) WHERE
    # feature='daily_look_revealed'` + `ON CONFLICT DO NOTHING` — два параллельных POST (двойной
    # тап, ретрай сети) дают одну строку на образ, а не две (ревью 14 N-6: read-then-insert
    # инвариант не держал).
    look_ids = list(
        await session.scalars(
            select(Look.id).where(Look.user_id == user.id, Look.daily_on == today)
        )
    )
    if look_ids:
        await session.execute(
            pg_insert(FeatureUsage)
            .values(
                [
                    {
                        "feature": "daily_look_revealed",
                        "user_id": user.id,
                        "calls": 0,
                        "ref_id": look_id,
                    }
                    for look_id in look_ids
                ]
            )
            .on_conflict_do_nothing(
                index_elements=["feature", "ref_id"],
                index_where=text("feature = 'daily_look_revealed'"),
            )
        )
    await session.commit()
    return Response(status_code=204)


@router.get("/looks", response_model=list[LookRead])
async def list_looks(user: CurrentUser, session: SessionDep, storage: StorageDep) -> list[LookRead]:
    looks = await look_service.list_looks(session, user_id=user.id)
    members = await look_service.members_for(session, [look.id for look in looks])
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return [_look_to_read(look, members.get(look.id, []), storage, given_ids) for look in looks]


@router.get("/looks/{look_id}", response_model=LookRead)
async def get_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    look = await look_service.get_look(session, user_id=user.id, look_id=look_id)
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)


@router.delete("/looks/{look_id}", status_code=204, response_class=Response)
async def delete_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    tryon_key = await look_service.delete_look(session, user_id=user.id, look_id=look_id)
    await session.commit()
    if tryon_key:  # best-effort ПОСЛЕ commit: строка уже удалена, файл не должен осиротеть
        with contextlib.suppress(Exception):
            await storage.delete(tryon_key)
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


@router.post("/looks/{look_id}/unhide", status_code=204, response_class=Response)
async def unhide_look(look_id: int, user: CurrentUser, session: SessionDep) -> Response:
    """Отмена скрытия — «Отменить» в тосте. Живёт без срока: возвращать нечего, кроме флага."""
    await look_service.set_hidden(session, user_id=user.id, look_id=look_id, hidden=False)
    await session.commit()
    return Response(status_code=204)


@router.put("/looks/{look_id}/items", response_model=LookRead)
async def set_look_item(
    look_id: int,
    body: SetLookItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.set_item(
        session,
        user_id=user.id,
        look_id=look_id,
        wardrobe_item_id=body.wardrobe_item_id,
        slot=body.slot,
        max_accessories=_settings.wardrobe_max_accessories_per_look,
    )
    await session.commit()
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)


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
    copy, src_key = await look_service.copy_look(
        session, user_id=user.id, look_id=look_id, max_looks=_settings.wardrobe_max_looks
    )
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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, copy, given_ids)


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)


# Страховочный TTL in-flight-лока примерки: цепочка ≤ ~3×60с; лок снимает воркер в finally,
# TTL спасает только от жёсткой смерти воркера (иначе юзер залипнет навсегда).
_TRYON_INFLIGHT_TTL_SEC = 15 * 60

#: §3.3: «отрисовка этого образа уже поставлена». Не в БД, потому что это состояние очереди, а не
#: продукта: живёт минуты, самовосстанавливается по сроку и не переживает смысла.
_RENDER_MARK = "look:daily_render:{look_id}"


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return await _read_look(session, storage, look, given_ids)
