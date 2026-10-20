"""Favorites: the right-swipe target (D-18). Zero-cost, no hold. GET derives the
badge state. Thin router; logic in favorite_service."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    require_darom_enabled,
)
from app.core import ratelimit
from app.core.config import get_settings
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.schemas.favorite import (
    FavoriteEntryRead,
    FavoriteItemRead,
    FavoriteProductRead,
    FavoritesUnseenRead,
)
from app.services import (
    favorite_service,
    feed_deck,
    feed_signal_service,
    push_service,
    shop_service,
)
from app.services.geo import distance_bucket, obfuscate_point
from app.services.storage import StorageProvider
from app.ws.manager import manager

router = APIRouter(prefix="/favorites", tags=["favorites"])
_settings = get_settings()
_log = logging.getLogger(__name__)


# ── D-0.36: единое избранное (вещи + товары), счётчик на сердце ──────────────────────────────
# Статические пути стоят ВЫШЕ `/{item_id}`: у параметра тип int, и «seen» / «all» / «unseen»
# иначе падали бы в 422 на разборе пути, а не доходили до своих обработчиков.


@router.get("/all", response_model=list[FavoriteEntryRead])
async def list_favorites_all(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[FavoriteEntryRead]:
    """Вещи и товары одним списком по времени сохранения (08-ui-final §1.5, экран 17). Старый
    `GET /favorites` не тронут — клиенты до Shop продолжают читать его. При выключенном
    `SHOP_FEED_ENABLED` здесь только вещи: товаров для клиента не существует. При выключенном
    `DAROM_ENABLED` (день релиза 2.0) — наоборот, только товары: вещей Даром больше нет."""
    entries: list[FavoriteEntryRead] = []
    if get_settings().darom_enabled:
        views = await favorite_service.list_favorites(session, user_id=user.id)
        entries.extend(
            FavoriteEntryRead(kind="item", saved_at=v.saved_at, item=_item_read(v, user, storage))
            for v in views
        )
    if get_settings().shop_feed_enabled:
        saved = await shop_service.list_saved(session, user_id=user.id, storage=storage)
        entries.extend(
            FavoriteEntryRead(
                kind="product",
                saved_at=p.saved_at,
                product=FavoriteProductRead(
                    **p.card.model_dump(),
                    saved_price=p.saved_price,
                    current_price=p.current_price,
                    price_drop=p.price_drop,
                    sold_out=p.sold_out,
                    seen=p.seen,
                    category_key=p.category_key,
                    looks_count=p.looks_count,
                ),
            )
            for p in saved
        )
    entries.sort(key=lambda e: e.saved_at, reverse=True)
    return entries


@router.get("/unseen", response_model=FavoritesUnseenRead)
async def favorites_unseen(user: CurrentUser, session: SessionDep) -> FavoritesUnseenRead:
    """Счётчик на сердце в баре (D-0.21). 0, пока Shop выключен — вещи в счётчик не входят,
    у них свой канал (`deal:*`)."""
    if not get_settings().shop_feed_enabled:
        return FavoritesUnseenRead(count=0)
    return FavoritesUnseenRead(count=await shop_service.unseen_count(session, user_id=user.id))


@router.post("/seen", status_code=204, response_class=Response)
async def favorites_seen(user: CurrentUser, session: SessionDep) -> Response:
    """Вход на вкладку «Избранное» гасит счётчик (D-0.21). Идемпотентно; при выключенном Shop —
    no-op, чтобы старый клиент ничего не ломал."""
    if get_settings().shop_feed_enabled:
        await shop_service.mark_seen(session, user_id=user.id)
        await session.commit()
    return Response(status_code=204)


_WATCHED_GUARD_TTL = 604_800  # 7d: «присматривается» fires once per item (the liquidity window)


async def _signal_budget_ok(redis: RedisDep, user_id: int) -> bool:
    """Ревью 2026-08-28: цикл POST/DELETE /favorites — единственный не-swipe путь записи в
    item_interactions (§4.4 завёл потолок именно для этого класса записей), и он обязан сидеть
    под ТЕМ ЖЕ лимитером, что /swipes/*. Но 429 здесь не годится — unfavorite/re-add это
    продуктовые действия, а не телеметрия: превышение потолка тихо отключает запись СЛЕДА,
    само действие проходит. Гейт мастер-флагом и best-effort по Valkey — как в /swipes/*."""
    if not _settings.feed_signals_enabled:
        return True  # сбор выключен: record_unfavorite сам no-op, бюджет не трогаем
    try:
        await ratelimit.enforce_swipe_signal(redis, _settings, user_id=user_id)
    except ratelimit.RateLimited:
        return False
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации действия
        _log.warning("favorites signal rate-limit skipped: Valkey unavailable")
    return True


_WATCHED_PUSH_MAX_ACTIVE = 3  # «маленький шкаф» — порог, за которым сигнал перестаёт быть новостью


async def _small_wardrobe(session: AsyncSession, owner_id: int) -> bool:
    """Сколько у владелицы вещей в ленте ПРЯМО СЕЙЧАС. Считаем, а не кэшируем: запрос дешёвый
    (индекс по owner_id + status), а срабатывает он раз в 7 дней на вещь (nx-гард выше)."""
    try:
        count = await session.scalar(
            select(func.count())
            .select_from(Item)
            .where(Item.owner_id == owner_id, Item.status == ItemStatus.ACTIVE)
        )
    except Exception:  # noqa: BLE001 — не смогли посчитать: молчим, это не критичный пуш
        _log.warning("push: active-item count failed for owner %s", owner_id)
        return False
    return (count or 0) <= _WATCHED_PUSH_MAX_ACTIVE


# SWAP 2.0 (§1.1): сердце на вещи Даром — линия Даром.
@router.post(
    "/{item_id}",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require_darom_enabled)],
)
async def add_favorite(
    item_id: int, user: CurrentUser, session: SessionDep, sm: SessionmakerDep, redis: RedisDep
) -> Response:
    res = await favorite_service.add_favorite(session, user_id=user.id, item_id=item_id)
    owner_id = res.first_interest_owner_id
    # §4.4 (ревью 2026-08-28): re-add — парная половина цикла POST/DELETE. Своей interactions-
    # строки у него нет, но бюджет он жжёт тот же, чтобы цикл упирался в потолок с обеих сторон
    # (иначе половина цикла бесплатна и потолок DELETE обходится вдвое). Отказ лимитера здесь
    # ничего не гейтит — само действие проходит всегда.
    if res.inserted:
        await _signal_budget_ok(redis, user.id)
    await session.commit()
    if res.inserted:
        await feed_deck.invalidate_affinity(redis, user.id)  # M2: лайк виден следующей колоде
    # §7: on the item's FIRST interest, break the «выложила и молчок» silence with a gentle one-shot
    # nudge to the owner. Valkey nx-guard → «разовый» (never a stuck-looking counter).
    if owner_id is not None:
        fired = await redis.set(f"watched:{item_id}", "1", ex=_WATCHED_GUARD_TTL, nx=True)
        if fired:
            await manager.send_to_user(owner_id, {"type": "item:watched", "item_id": item_id})
            # Пуш — ТОЛЬКО «малым» шкафам (D-129 C2). У кого в ленте десяток вещей, «твою вещь
            # заметили» превращается в фоновый шум и учит глушить всю категорию «Моя одежда»
            # целиком; у кого вещь одна-две, это единственный сигнал, что она вообще кому-то
            # нужна. Порог держим на сервере: клиент своего числа активных вещей не знает.
            if await _small_wardrobe(session, owner_id):
                await push_service.notify(
                    sm, user_ids=[owner_id], event_type="item:watched", entity_id=item_id
                )
    return Response(status_code=204)


@router.delete(
    "/{item_id}",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require_darom_enabled)],
)
async def remove_favorite(
    item_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    removed = await favorite_service.remove_favorite(session, user_id=user.id, item_id=item_id)
    # feed-signals §9 п.1 (owner 2026-08-28): снятие лайка — след сожаления outcome=UNFAVORITE,
    # той же транзакцией. Только на РЕАЛЬНОЕ удаление — идемпотентный повтор следа не плодит.
    # Потолок §4.4 (ревью 2026-08-28): превышение = след НЕ пишется, unfavorite проходит.
    if removed and await _signal_budget_ok(redis, user.id):
        await feed_signal_service.record_unfavorite(session, user=user, item_id=item_id)
    await session.commit()
    if removed:
        await feed_deck.invalidate_affinity(redis, user.id)  # M2: снятый лайк — тоже
    return Response(status_code=204)


def _item_read(
    v: favorite_service.FavoriteItemView, user: User, storage: StorageProvider
) -> FavoriteItemRead:
    """Один объект для списка и шторки (`GET /favorites`) и для строки-вещи в `/favorites/all`:
    два места едят одну форму, и расхождение между ними было бы расхождением в шторке."""
    # B-55: expose only the obfuscated circle, and only for a real pin (never the true lat/lon).
    approx_lat = approx_lon = None
    approx_radius = None
    if v.geo_pinned and v.lat is not None and v.lon is not None:
        approx_lat, approx_lon, approx_radius = obfuscate_point(
            _settings.item_geo_secret, v.owner_id, v.lat, v.lon
        )
    # UX-gate item 4: паритет с feed-карточкой (#41) — скрытый профиль не отдаёт owner_*.
    owner_hidden = v.owner_public_hidden
    return FavoriteItemRead(
        item_id=v.item_id,
        title=v.title,
        # B-90: ВСЕ кадры, как в ленте и `GET /users/{id}/items`. Раньше здесь стоял
        # `photo_keys[0]` — и шторка избранного, которая рисует полоску сегментов и
        # зоны тапа ровно как дека, при единственном кадре не рисовала полоску вовсе
        # (контракт `SegmentBar`): человек читал это как «переключателя тут нет».
        # Список и шторка едят ОДИН объект, поэтому обрезка в списке была обрезкой в
        # шторке. Ключи `items/` публичные (`_PUBLIC_PREFIXES`) — `storage.url` на них
        # склеивает строку, не подписывает, так что лишних кадров это не стоит ничего.
        photos=[storage.url(k) for k in v.photo_keys],
        price_points=v.price_points,
        condition=v.condition,
        size=v.size,  # B-80: размер в шторке (D-52), зеркало карточки ленты
        # B-84: изъяны — те же, что под фото в ленте. Заявка оформляется из этой шторки,
        # значит и знать про катышки/пятно человек обязан здесь, а не только в ленте.
        defect_flags=v.defect_flags,
        condition_note=v.condition_note,
        category_name=v.category_name,
        distance_bucket=distance_bucket(user.district, v.item_district),
        state=v.state,
        has_precise_location=v.geo_pinned,
        approx_lat=approx_lat,
        approx_lon=approx_lon,
        approx_radius_m=approx_radius,
        tryon_photo_ok=v.tryon_photo_ok,
        group_key=v.group_key,
        in_wardrobe=v.in_wardrobe,  # B-80: правда о кнопке «В гардероб» — с сервера
        owner_id=None if owner_hidden else v.owner_id,
        owner_name=None if owner_hidden else v.owner_name,
        owner_is_seed=(not owner_hidden and v.owner_is_seed),
        owner_avatar_url=(
            None if owner_hidden or not v.owner_avatar_key else storage.url(v.owner_avatar_key)
        ),
    )


@router.get(
    "", response_model=list[FavoriteItemRead], dependencies=[Depends(require_darom_enabled)]
)
async def list_favorites(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[FavoriteItemRead]:
    views = await favorite_service.list_favorites(session, user_id=user.id)
    return [_item_read(v, user, storage) for v in views]
