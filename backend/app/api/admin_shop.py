"""Раздел «Магазины» в CRM (D-0.36, 08-ui-final §1.5 строка `admin` и §3).

Тонкий роутер над `services/admin_shop_service.py`. Все ручки за `ModeratorUser`, кроме
изменения бюджета кадров (`PUT /frames`, только владелец — security 24.09, M-4). Мастер-флагом
`SHOP_FEED_ENABLED` НЕ гейтится намеренно: города, решения по узлам и первое снятие фида
готовятся ДО того, как ленту включают пользователям (порядок в 08-ui-final §4).

Пагинация очереди — offset (`page`, `limit`), как у остальных admin-списков.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, status

from app.api.deps import (
    ModeratorUser,
    RedisDep,
    SessionDep,
    ShopSyncEnqueueDep,
    StorageDep,
    SuperAdminUser,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.models.enums import ShopCategoryMapStatus
from app.schemas.admin_shop import (
    AdminShopCategoryMapDecideIn,
    AdminShopCategoryMapDecideOut,
    AdminShopCategoryMapOut,
    AdminShopFramesIn,
    AdminShopFramesOut,
    AdminShopMediaBackfillIn,
    AdminShopStorePatch,
    AdminShopStoreRow,
    AdminShopSyncOut,
)
from app.services import admin_shop_service

router = APIRouter(prefix="/admin/shop", tags=["admin-shop"])


def _ip(request: Request) -> str:
    return client_ip(request, get_settings())  # QS-M1: proxy-aware behind the reverse proxy


def _map_status(raw: str | None) -> ShopCategoryMapStatus | None:
    """`?status=pending|auto|manual|ignored` — регистр не важен (ТЗ раздела пишет строчными)."""
    if raw is None or not raw.strip():
        return None
    try:
        return ShopCategoryMapStatus(raw.strip().upper())
    except ValueError:
        allowed = ", ".join(s.value.lower() for s in ShopCategoryMapStatus)
        raise AppError("invalid_status", f"Статус должен быть одним из: {allowed}.", 400) from None


@router.get("/stores", response_model=list[AdminShopStoreRow])
async def list_stores(
    _mod: ModeratorUser, session: SessionDep, storage: StorageDep
) -> list[AdminShopStoreRow]:
    """Все коннекторы реестра (и ни разу не снимавшиеся тоже) со статусом, последним снятием,
    счётчиками карточек, городами, размером очереди узлов и логотипами (D-0.45)."""
    return await admin_shop_service.list_stores(session, get_settings(), storage)


@router.patch("/stores/{connector_key}", response_model=AdminShopStoreRow)
async def patch_store(
    connector_key: str,
    data: AdminShopStorePatch,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminShopStoreRow:
    """Флаг CRM, города присутствия (D-0.28), размещение. 409 — строки магазина ещё нет
    (не снимался) или включение поверх env-выключателя (D-0.34)."""
    return await admin_shop_service.patch_store(
        session,
        get_settings(),
        connector_key=connector_key,
        data=data,
        moderator_id=mod.id,
        moderator_ip=_ip(request),
        storage=storage,
    )


@router.post(
    "/stores/{connector_key}/sync",
    response_model=AdminShopSyncOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def sync_store(
    connector_key: str,
    mod: ModeratorUser,
    session: SessionDep,
    enqueue: ShopSyncEnqueueDep,
    redis: RedisDep,
    request: Request,
) -> AdminShopSyncOut:
    """Ручной запуск снятия фида (`shop_sync_store`). Гонку с кроном снимает Valkey-лок внутри
    задачи; 409 — коннектор выключен окружением или снятие этого фида уже идёт."""
    queued = await admin_shop_service.request_sync(
        session,
        get_settings(),
        connector_key=connector_key,
        enqueue=enqueue,
        moderator_id=mod.id,
        moderator_ip=_ip(request),
        redis=redis,
    )
    return AdminShopSyncOut(queued=queued)


@router.post("/stores/{connector_key}/media-backfill", response_model=AdminShopStoreRow)
async def media_backfill(
    connector_key: str,
    data: AdminShopMediaBackfillIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminShopStoreRow:
    """D-0.48: прогон «обработать все фото магазина» — запустить, остановить, продолжить.

    Ручка только переключает состояние; кадры кладёт в очередь крон воркера, порциями по
    глубине медиа-очереди (`services/shop_media_backfill`). 409 — магазин ещё не снимался,
    выключен окружением, прогон уже идёт (на `start`) или не идёт (на `stop`).
    """
    return await admin_shop_service.request_media_backfill(
        session,
        get_settings(),
        connector_key=connector_key,
        action=data.action,
        moderator_id=mod.id,
        moderator_ip=_ip(request),
        storage=storage,
    )


@router.get("/category-map", response_model=AdminShopCategoryMapOut)
async def category_map(
    _mod: ModeratorUser,
    session: SessionDep,
    connector_key: str | None = None,
    status_: str | None = Query(default=None, alias="status"),
    page: int = 1,
    limit: int = 20,
) -> AdminShopCategoryMapOut:
    """Очередь узлов `shop_category_map` (19-feed-mapping §3.5): путь, число товаров, примеры
    названий; вместе со справочником групп и атомиков для селекта."""
    return await admin_shop_service.list_category_map(
        session, connector_key=connector_key, status=_map_status(status_), page=page, limit=limit
    )


@router.put("/category-map/{map_id}", response_model=AdminShopCategoryMapDecideOut)
async def decide_category_map(
    map_id: int,
    data: AdminShopCategoryMapDecideIn,
    mod: ModeratorUser,
    session: SessionDep,
    request: Request,
) -> AdminShopCategoryMapDecideOut:
    """Решение по узлу: атомик → MANUAL (карточки узла оживают, если магазин живой), null →
    IGNORED (карточки узла гаснут). Дальше снятие фида применяет решение само."""
    return await admin_shop_service.decide_category_map(
        session,
        get_settings(),
        map_id=map_id,
        category_key=data.category_key,
        moderator_id=mod.id,
        moderator_ip=_ip(request),
    )


# ── порядок кадров от нейронки: бюджет в сутки (D-0.46, владелец 23.09) ─────────────────────


@router.get("/frames", response_model=AdminShopFramesOut)
async def frames(_mod: ModeratorUser, session: SessionDep) -> AdminShopFramesOut:
    return await admin_shop_service.frames_status(session, get_settings())


@router.put("/frames", response_model=AdminShopFramesOut)
async def put_frames(
    mod: SuperAdminUser, session: SessionDep, data: AdminShopFramesIn, request: Request
) -> AdminShopFramesOut:
    """Бюджет в долларах на московские сутки. Ставит и коммитит сервис; `null` снимает бюджет
    (прогон возвращается под env-флаг и потолок позиций), `0` останавливает.

    Security 24.09 (M-4): только владелец (`SuperAdminUser`, как ручная коррекция баланса) —
    это единственная ручка раздела, которая двигает реальный расход, а не каталог; приглашённый
    модератор (D-139) получает 403. Чтение (`GET /frames`) остаётся модераторам. Каждое
    изменение пишется в журнал аудита со старым и новым значением."""
    await admin_shop_service.set_frames_budget(
        session, budget_usd=data.budget_usd, moderator_id=mod.id, moderator_ip=_ip(request)
    )
    return await admin_shop_service.frames_status(session, get_settings())
