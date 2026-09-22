"""SWAP Shop (D-0.36, 08-ui-final §1.5): лента товаров магазинов-партнёров, карточка, магазин,
фильтры, сохранить/скрыть, уход к магазину. Тонкий роутер; логика в `shop_service`.

Весь модуль за `SHOP_FEED_ENABLED` (образец — `require_wardrobe_enabled`): выключен → каждый
маршрут отвечает 404, и для клиента магазинов не существует. Флаг читается живым
`get_settings()`, чтобы флип на проде доезжал без пересборки.

Все маршруты под `CurrentUser`. `user_id` наружу не уходит: subid в партнёрской ссылке и в
`shop_out_clicks` — хэш сессии (`analytics.session_hash`, тот же псевдоним, что у D-60).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import (
    BearerToken,
    CurrentUser,
    RedisDep,
    SessionDep,
    ShopPhotosEnqueueDep,
    StorageDep,
)
from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.enums import ItemSize
from app.schemas.shop import (
    ShopFavoriteResponse,
    ShopFeedPage,
    ShopFilters,
    ShopOutIn,
    ShopOutResponse,
    ShopProductDetail,
    ShopStoreRead,
)
from app.services import analytics, shop_service
from app.services.shop_service import FeedFilters

Position = Literal["main", "kids"]


def require_shop_enabled() -> None:
    if not get_settings().shop_feed_enabled:  # живое чтение — флип без редеплоя
        raise AppError("not_found", "Не найдено.", 404)


_log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/shop",
    tags=["shop"],
    dependencies=[Depends(require_shop_enabled)],
)


async def _limit(redis: RedisDep, user_id: int, action: str) -> None:
    """Security 21.09 (M-3), best-effort как у `/swipes/*`: 429 долетает честно, упавший Valkey
    действие не роняет (ветка Shop без брокера жить обязана, лимитер это не ядро)."""
    try:
        await ratelimit.enforce_shop_action(redis, get_settings(), user_id=user_id, action=action)
    except ratelimit.RateLimited:
        raise
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации ленты
        _log.warning("shop action rate-limit skipped: Valkey unavailable")


def _subid(token: str | None) -> str:
    """Псевдоним сессии для партнёрской ссылки. Токен есть всегда (маршрут под CurrentUser);
    запасной вариант — случайный хэш, но никогда не `user_id`."""
    return analytics.session_hash(token) or hashlib.sha256(uuid.uuid4().bytes).hexdigest()[:16]


@router.get("/feed", response_model=ShopFeedPage)
async def feed(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    token: BearerToken = None,
    position: Annotated[Position, Query()] = "main",
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    # L-7 (security 21.09): потолок на длину списков — `IN (…)` на тысячи значений это лишняя
    # работа планировщику, а шторка фильтров столько чипов не показывает физически.
    categories: Annotated[list[str] | None, Query(max_length=50)] = None,
    sizes: Annotated[list[ItemSize] | None, Query()] = None,
    price_max: Annotated[int | None, Query(ge=0)] = None,
    stores: Annotated[list[int] | None, Query(max_length=50)] = None,
    discount: Annotated[bool, Query()] = False,
) -> ShopFeedPage:
    page = await shop_service.feed(
        session,
        user_id=user.id,
        position=position,
        cursor=cursor,
        limit=limit,
        filters=FeedFilters(
            categories=tuple(categories or ()),
            sizes=tuple(sizes or ()),
            price_max=price_max,
            stores=tuple(stores or ()),
            discount=discount,
        ),
        storage=storage,
        session_id=analytics.session_hash(token),
    )
    if cursor is None:
        await session.commit()  # `shop_feed_loaded` — первая страница = открытие ленты
    return page


@router.get("/filters", response_model=ShopFilters)
async def filters(
    user: CurrentUser,
    session: SessionDep,
    position: Annotated[Position, Query()] = "main",
) -> ShopFilters:
    return await shop_service.filters(session, position=position)


@router.get("/products/{product_id}", response_model=ShopProductDetail)
async def product(
    product_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> ShopProductDetail:
    return await shop_service.product(session, product_id=product_id, storage=storage)


@router.post("/products/{product_id}/favorite", response_model=ShopFavoriteResponse)
async def favorite_add(
    product_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> ShopFavoriteResponse:
    await _limit(redis, user.id, "favorite")
    n = await shop_service.favorite_add(session, user_id=user.id, product_id=product_id)
    await session.commit()
    return ShopFavoriteResponse(unseen_count=n)


@router.delete("/products/{product_id}/favorite", response_model=ShopFavoriteResponse)
async def favorite_remove(
    product_id: int, user: CurrentUser, session: SessionDep
) -> ShopFavoriteResponse:
    n = await shop_service.favorite_remove(session, user_id=user.id, product_id=product_id)
    await session.commit()
    return ShopFavoriteResponse(unseen_count=n)


@router.post("/products/{product_id}/photos", status_code=202, response_class=Response)
async def photos(
    product_id: int,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    enqueue_photos: ShopPhotosEnqueueDep,
) -> Response:
    """«Человек листает фото этой карточки — доготовь остальные кадры» (владелец 21.09).

    Снятие фида готовит только первые кадры (`FEED_PREFETCH_FRAMES`): при полусотне магазинов
    это сотни тысяч обработок, из которых подавляющее большинство никто не откроет. Тап за
    вторым фото — сигнал, что этот человек скорее всего пролистает всю карточку.

    202, а не 200: ответ означает «сигнал принят», а не «кадры готовы». Пока их нет, полосу
    рисует сам клиент (`glassBandMode` → `blur`), поэтому ждать ему нечего.
    """
    await _limit(redis, user.id, "photos")
    # Карточка должна существовать и быть открываемой — иначе ручка превращается в способ
    # ставить задачи по произвольным id.
    await shop_service.ensure_openable(session, product_id=product_id)
    await enqueue_photos(product_id)
    return Response(status_code=202)


@router.post("/products/{product_id}/skip", status_code=204, response_class=Response)
async def skip(
    product_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    await _limit(redis, user.id, "skip")
    await shop_service.skip(session, user_id=user.id, product_id=product_id)
    await session.commit()
    return Response(status_code=204)


@router.post("/products/{product_id}/out", response_model=ShopOutResponse)
async def out(
    product_id: int,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    body: ShopOutIn | None = None,
    token: BearerToken = None,
) -> ShopOutResponse:
    await _limit(redis, user.id, "out")
    url = await shop_service.out(
        session,
        product_id=product_id,
        sku_id=body.sku_id if body else None,
        subid=_subid(token),
    )
    await session.commit()
    return ShopOutResponse(url=url)


@router.get("/stores/{store_id}", response_model=ShopStoreRead)
async def store(
    store_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 30,
) -> ShopStoreRead:
    return await shop_service.store(
        session, store_id=store_id, cursor=cursor, limit=limit, storage=storage
    )
