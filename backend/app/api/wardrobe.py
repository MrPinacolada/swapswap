"""Wardrobe (D-66): personal closet — add own / feed garments into a private, bg-removed collection.
Thin router; logic in wardrobe_service. The whole feature sits behind WARDROBE_ENABLED (staged
rollout, like Kids D-58): when off, every route 404s so it's invisible to users."""

from __future__ import annotations

import contextlib
import uuid
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from sqlalchemy import func, update
from sqlalchemy.engine import CursorResult

from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    CurrentUser,
    LookTryOnEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import enforce_look_tryon_quota, enforce_wardrobe_upload_quota
from app.models.enums import CreditWallet, LookSlot
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.wardrobe import (
    AddFeedItemIn,
    CreateCustomCategoryIn,
    CreateLookIn,
    DrawerColorsIn,
    DrawerColorsRead,
    DrawerOrderIn,
    DrawerOrderRead,
    ItemsOrderIn,
    LookItemRead,
    LookRead,
    LookTryOnAccepted,
    RenameLookIn,
    SetCustomCategoryIn,
    SetDisplayModeIn,
    SetGroupIn,
    SetLookItemIn,
    SetTitleIn,
    WardrobeCounts,
    WardrobeCustomCategoryRead,
    WardrobeItemRead,
    WardrobeItemsPage,
    WardrobeLimits,
)
from app.services import (
    analytics,
    billing_service,
    look_service,
    look_tryon,
    tg_bot_service,
    wardrobe_service,
)
from app.services.images import process_image, read_upload_capped
from app.services.storage import StorageProvider, storage_key

_settings = get_settings()


def require_wardrobe_enabled() -> None:
    if not get_settings().wardrobe_enabled:  # read live — flip WARDROBE_ENABLED without a redeploy
        raise AppError("not_found", "Не найдено.", 404)


router = APIRouter(
    prefix="/wardrobe",
    tags=["wardrobe"],
    dependencies=[Depends(require_wardrobe_enabled)],
)


def _to_read(
    wi: WardrobeItem, storage: StorageProvider, given_ids: frozenset[int] = frozenset()
) -> WardrobeItemRead:
    return WardrobeItemRead(
        id=wi.id,
        source_type=wi.source_type,
        item_id=wi.item_id,
        title=wi.title,
        group_key=wi.group_key,
        custom_category_id=wi.custom_category_id,
        bg_status=wi.bg_status,
        display_mode=wi.display_mode,
        has_cutout=wardrobe_service.has_cutout(wi),
        photo=storage.url(wardrobe_service.display_key(wi)),
        given_away=wi.item_id in given_ids,  # None in given_ids is False — safe for OWN
    )


def _look_to_read(
    look: Look,
    members: list[tuple[LookItem, WardrobeItem]],
    storage: StorageProvider,
    given_ids: frozenset[int] = frozenset(),
) -> LookRead:
    return LookRead(
        id=look.id,
        title=look.title,
        items=[
            LookItemRead(slot=li.slot, item=_to_read(wi, storage, given_ids)) for li, wi in members
        ],
        tryon_result_url=(storage.url(look.tryon_result_key) if look.tryon_result_key else None),
        tryon_failed_slot=LookSlot(look.tryon_failed_slot) if look.tryon_failed_slot else None,
    )


# D-115: закрытый набор источников. Свободную строку с клиента в аналитику пускать нельзя —
# props уходят в общую таблицу, и «что угодно» там означает и мусор, и потенциальную утечку.
_ADD_SOURCES = frozenset({"camera", "gallery_single", "batch"})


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
    # D-115: откуда кадр — camera | gallery_single | batch. Нигде не хранится, уходит только в
    # аналитику: без него «завели вещь» неотличимо по источнику, а весь смысл работы над
    # наполнением (§3.1 wardrobe-core) в том, какой источник реально работает.
    source: Annotated[str | None, Form()] = None,
) -> WardrobeItemRead:
    # H-4: до этого ручку не метрировало НИЧТО. Потолки шкафа (50/200) — про размер, а не про
    # темп: DELETE освобождает место мгновенно, так что цикл «загрузил → удалил» гонял ONNX на
    # общем воркере без границы и вставал в ту же очередь, что публикация вещей.
    await enforce_wardrobe_upload_quota(redis, _settings, user_id=user.id)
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
        max_own_items=_settings.wardrobe_max_own_items,
        max_dim=_settings.image_max_dimension,
        custom_category_id=custom_category_id,
        source=source if source in _ADD_SOURCES else None,
    )
    await session.commit()
    await enqueue_bg(wi.id)
    return _to_read(wi, storage)


@router.post("/items/from-feed", response_model=WardrobeItemRead, status_code=201)
async def add_feed_item(
    body: AddFeedItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> WardrobeItemRead:
    wi, created = await wardrobe_service.add_feed_item(
        session,
        storage,
        user_id=user.id,
        item_id=body.item_id,
        max_items=_settings.wardrobe_max_items,
        max_dim=_settings.image_max_dimension,
    )
    await session.commit()
    if created:  # idempotent re-add returns the existing row without re-processing
        await enqueue_bg(wi.id)
    # A FEED_ITEM's source may already be handed-over by this user (giver) → compute the flag so a
    # re-add response matches GET /items (a fresh add can't be, but the idempotent re-add can).
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


@router.get("/items", response_model=None)
async def list_items(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    envelope: Annotated[str | None, Query()] = None,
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
    """
    items = await wardrobe_service.list_items(session, user_id=user.id)
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    rows = [_to_read(wi, storage, given_ids) for wi in items]
    # Разбор нарочно мягкий: всё непонятное — «не просили». Объявленный `bool` отвечал 422 на
    # `?envelope=` и `?envelope` без значения, то есть ремень безопасности сам ронял экран на
    # пустом флаге (ревью 2026-08-19). Ручка обязана деградировать в старую форму, а не падать.
    if (envelope or "").strip().lower() not in {"1", "true", "yes", "on"}:
        return rows
    by_group, by_category, total, own_total = wardrobe_service.counts_of(items)
    return WardrobeItemsPage(
        items=rows,
        total=total,
        own_total=own_total,
        counts=WardrobeCounts(by_group=by_group, by_category=by_category),
        limits=WardrobeLimits(
            max_items=_settings.wardrobe_max_items,
            max_custom_categories=_settings.wardrobe_max_custom_categories,
        ),
    )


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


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
async def set_items_order(
    body: ItemsOrderIn, user: CurrentUser, session: SessionDep
) -> Response:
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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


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
    user: CurrentUser,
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
    given_ids = frozenset(await wardrobe_service.given_away_item_ids(session, user_id=user.id))
    return _to_read(wi, storage, given_ids)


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
    if not user.trans_border_consent:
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
        analytics.emit(session, "look_tryon_no_credits", props={"tg_linked": tg_linked})
        await session.commit()
        raise billing_service.NoCredits(CreditWallet.LOOK)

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
        body_data, body_ct, body_ext = process_image(raw, settings.image_max_dimension)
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
