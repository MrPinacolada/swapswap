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
    ActiveUser,
    BearerToken,
    BgRemovalEnqueueDep,
    CurrentUser,
    FeedBgRemovalEnqueueDep,
    RedisDep,
    SessionDep,
    ShopPhotosEnqueueDep,
    StorageDep,
)
from app.api.wardrobe import require_wardrobe_enabled
from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.enums import ItemSize, ShopInteractionOutcome
from app.schemas.shop import (
    ShopDecisionIn,
    ShopFavoriteResponse,
    ShopFeedPage,
    ShopFilters,
    ShopOutIn,
    ShopOutResponse,
    ShopProductDetail,
    ShopSkipIn,
    ShopStoreRead,
    ShopWardrobeIn,
    ShopWardrobeResponse,
)
from app.services import (
    analytics,
    feed_deck,
    shop_service,
    shop_signal_service,
    wardrobe_service,
)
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
    redis: RedisDep,
    token: BearerToken = None,
    position: Annotated[Position, Query()] = "main",
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    # L-7 (security 21.09): потолок на длину списков — `IN (…)` на тысячи значений это лишняя
    # работа планировщику, а шторка фильтров столько чипов не показывает физически.
    categories: Annotated[list[str] | None, Query(max_length=50)] = None,
    sizes: Annotated[list[ItemSize] | None, Query()] = None,
    # L-1 (security 24.09 B): без верхней границы 2**70 доезжал до asyncpg (500), а шторка ещё и
    # запоминала его в `shop:price_max:{uid}:{position}` — битый потолок ронял профиль ленты.
    price_max: Annotated[int | None, Query(ge=0, le=10_000_000)] = None,
    stores: Annotated[list[int] | None, Query(max_length=50)] = None,
    discount: Annotated[bool, Query()] = False,
) -> ShopFeedPage:
    # Security 24.09 (M-3): каждая страница считает оконную функцию по всему каталогу — чтение
    # под тем же лимитером, что запись, своим действием и своим (щедрее) потолком.
    await _limit(redis, user.id, "feed")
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
        redis=redis,
        service_account=bool(user.is_seed or user.is_moderator),
    )
    if not cursor:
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
    return await shop_service.product(
        session, product_id=product_id, user_id=user.id, storage=storage
    )


# Журнал решений (план ленты 25.09, S-LOG): сердце, снятие сердца, скип и «в гардероб» принимают
# необязательное тело `ShopDecisionIn` — те же имена полей, что у свайпа Даром. Строка пишется
# только на настоящую смену состояния и только при `feed_signals_enabled`, в транзакции действия.


@router.post("/products/{product_id}/favorite", response_model=ShopFavoriteResponse)
async def favorite_add(
    product_id: int,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    body: ShopDecisionIn | None = None,
) -> ShopFavoriteResponse:
    await _limit(redis, user.id, "favorite")
    n, inserted = await shop_service.favorite_add(session, user_id=user.id, product_id=product_id)
    if inserted:
        await shop_signal_service.record_decision(
            session,
            user_id=user.id,
            product_id=product_id,
            outcome=ShopInteractionOutcome.HEART,
            body=body,
            redis=redis,
        )
    await session.commit()
    # feed-signals §12.4 (за флагом `feed_sess_enabled`, дефолт OFF): сердце на товаре +2 → тот
    # же эфемерный буст группы, что у Даром. После коммита и best-effort внутри.
    await shop_service.session_bump_for_product(
        session,
        redis,
        get_settings(),
        user_id=user.id,
        product_id=product_id,
        delta=feed_deck.SESS_FAVORITE_DELTA,
    )
    return ShopFavoriteResponse(unseen_count=n)


@router.delete("/products/{product_id}/favorite", response_model=ShopFavoriteResponse)
async def favorite_remove(
    product_id: int,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    body: ShopDecisionIn | None = None,
) -> ShopFavoriteResponse:
    n, deleted = await shop_service.favorite_remove(session, user_id=user.id, product_id=product_id)
    if deleted:
        await shop_signal_service.record_decision(
            session,
            user_id=user.id,
            product_id=product_id,
            outcome=ShopInteractionOutcome.UNHEART,
            body=body,
            redis=redis,
        )
    await session.commit()
    return ShopFavoriteResponse(unseen_count=n)


@router.post("/products/{product_id}/wardrobe", response_model=ShopWardrobeResponse)
async def wardrobe_add(
    product_id: int,
    # ActiveUser, не CurrentUser: ручка копирует кадр и ставит в очередь ONNX-вырезку на общем с
    # модерацией воркере — тот же платный путь, что `POST /wardrobe/items` и `…/from-feed`, и
    # закрыт он там ровно за это. Временно забаненный не должен продолжать его драйвить.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    # Две постановки, и выбор между ними — про деньги, а не про скорость. У импорта из ленты
    # задержка куплена тем, что тап запускал платный пэкшот fashn раньше, чем человек успевал
    # передумать (D-142). У товара магазина платный шаг теперь тоже бывает — ровно когда кадр не
    # пэкшотный (владелец 22.09, см. `workers/wardrobe.py`), и в этом случае действует тот же
    # довод. Когда кадр уже пэкшотный, платить не за что и тормозить вырезку не за что.
    enqueue_bg: BgRemovalEnqueueDep,
    enqueue_bg_delayed: FeedBgRemovalEnqueueDep,
    body: ShopWardrobeIn | None = None,
) -> ShopWardrobeResponse:
    """Товар магазина в гардероб ДО покупки (владелец 22.09: «смотришь, как вещь вписывается»).

    Идемпотентно: повтор возвращает ту же вещь и НИЧЕГО не ставит в очередь — партиал-уникальный
    `uq_wardrobe_user_shop_product` плюс advisory-лок в сервисе держат это и на дабл-тапе.
    """
    require_wardrobe_enabled()
    await _limit(redis, user.id, "wardrobe")
    product = await shop_service.load_addable(session, product_id=product_id)
    wi, created = await wardrobe_service.add_shop_product(
        session,
        storage,
        user_id=user.id,
        product=product,
        max_dim=get_settings().image_max_dimension,
        max_photo_bytes=get_settings().max_photo_bytes,
        entry=body.entry if body is not None else None,
        # Квота заряжается ВНУТРИ сервиса, после всех отказов и только на создании строки — тот же
        # порядок, что у импорта из ленты: за ретрай на таймауте бюджет не списывается. Сервис
        # передаёт `paid` (кадр не пэкшот): платный импорт списывает бакет ленты (M-2 24.09).
        charge_quota=lambda paid: ratelimit.enforce_wardrobe_shop_quota(
            redis, get_settings(), user_id=user.id, paid=paid
        ),
    )
    if created:
        await shop_signal_service.record_decision(
            session,
            user_id=user.id,
            product_id=product_id,
            outcome=ShopInteractionOutcome.WARDROBE,
            body=body,
            redis=redis,
        )
    await session.commit()
    if created:
        paid = wi.shop_frame_packshot is False  # кадр на модели → пэкшот fashn будет оплачен
        await (enqueue_bg_delayed if paid else enqueue_bg)(wi.id)
    return ShopWardrobeResponse(in_wardrobe=True, wardrobe_item_id=wi.id)


@router.delete("/products/{product_id}/wardrobe", response_model=ShopWardrobeResponse)
async def wardrobe_remove(
    product_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> ShopWardrobeResponse:
    """Убрать товар из гардероба. Идемпотентно: вещи нет — не ошибка, а то же состояние.

    `CurrentUser`, а не `ActiveUser`: снятие ничего в очередь не ставит и денег не стоит, а
    забаненному запрещать уборку в собственном шкафу не за что (тот же принцип, что у
    `DELETE /wardrobe/items/{id}`).
    """
    require_wardrobe_enabled()
    await wardrobe_service.remove_shop_product(
        session, storage, user_id=user.id, shop_product_id=product_id
    )
    await session.commit()
    return ShopWardrobeResponse(in_wardrobe=False)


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
    product_id: int,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    body: ShopSkipIn | None = None,
) -> Response:
    # L9 (аудит 25.09): 429 отсюда уходит клиенту честно — `_limit` его не глотает, и скип при
    # этом не пишется ни в `shop_swipe_lefts`, ни в журнал. Повтор после Retry-After — забота
    # клиента (идемпотентность держит upsert: повтор уже скрытого — не новое решение, строки нет).
    await _limit(redis, user.id, "skip")
    # M14: тело необязательное — голый POST старых линий OTA даёт filtered = NULL (полный вес).
    _until, fresh = await shop_service.skip(
        session,
        user_id=user.id,
        product_id=product_id,
        filtered=body.filtered if body is not None else None,
    )
    if fresh:
        await shop_signal_service.record_decision(
            session,
            user_id=user.id,
            product_id=product_id,
            outcome=ShopInteractionOutcome.SKIP,
            body=body,
            redis=redis,
            filtered=body.filtered if body is not None else None,
        )
    await session.commit()
    # §12.4: скип −1. У колоды Даром «быстрый left» классифицируется по dwell; у скипа товара
    # dwell не приходит, поэтому любой скип считается за него — слабее сердца вдвое, как и в
    # ночной лесенке (шоп-скип чаще про цену, чем про категорию).
    await shop_service.session_bump_for_product(
        session,
        redis,
        get_settings(),
        user_id=user.id,
        product_id=product_id,
        delta=feed_deck.SESS_FAST_LEFT_DELTA,
    )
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
    # Признак «товар лежал у неё в шкафу» снимается ЗДЕСЬ и уезжает в событие булевым: `out()`
    # про человека не знает и знать не должен (§0), а путь «положила в гардероб → ушла в магазин»
    # владелец хочет видеть числом. В шкафу вещь долго не живёт — снять состояние задним числом
    # по `shop_out_clicks` будет уже нечем.
    in_wardrobe = await shop_service.in_wardrobe_ids(
        session, user_id=user.id, product_ids=[product_id]
    )
    url = await shop_service.out(
        session,
        product_id=product_id,
        sku_id=body.sku_id if body else None,
        subid=_subid(token),
        in_wardrobe=product_id in in_wardrobe,
    )
    await session.commit()
    # D-0.49 фаза B: намерение «ушла в магазин» пишется ЗДЕСЬ, где `user.id` и так есть, и
    # ОТДЕЛЬНОЙ функцией — `out()` про человека не знает и знать не должен (§0, D-60: `subid` и
    # `user_id` не встречаются в одной строке). Выключателя нет (владелец 23.09: подбор всегда
    # включён); прекратить запись можно только удалением аккаунта.
    #
    # ОТДЕЛЬНОЙ транзакцией после коммита клика (security 24.09, M-1): в общей у клика и намерения
    # совпадал `now()` до микросекунды, и пара subid → человек восстанавливалась одним джойном.
    # Цена — редкий уход без намерения, если второй коммит упадёт: это минус один сигнал вкуса,
    # а не ложь в сверке с сетью (журнал уходов уже записан и от намерения не зависит).
    product = await shop_service.load_openable(session, product_id=product_id)
    await shop_service.record_out_intent(session, user_id=user.id, product=product)
    await session.commit()
    # План ленты 25.09 (S-LOG): в журнал решений уход НЕ пишется (M-1/D-60) — живому профилю он
    # достаётся эфемерным счётчиком без `product_id`, после всех коммитов и best-effort.
    await shop_signal_service.bump_out(session, redis, user_id=user.id, product_id=product_id)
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
        session, store_id=store_id, user_id=user.id, cursor=cursor, limit=limit, storage=storage
    )
