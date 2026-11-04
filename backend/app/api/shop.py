"""SWAP Shop (D-0.36, 08-ui-final §1.5): лента товаров магазинов-партнёров, карточка, магазин,
фильтры, сохранить/скрыть, уход к магазину. Тонкий роутер; логика в `shop_service`.

Весь модуль за `SHOP_FEED_ENABLED` (образец — `require_wardrobe_enabled`): выключен → каждый
маршрут отвечает 404, и для клиента магазинов не существует. Флаг читается живым
`get_settings()`, чтобы флип на проде доезжал без пересборки.

Все маршруты под `CurrentUser`. `user_id` наружу не уходит: subid в партнёрской ссылке и в
`shop_out_clicks` — партнёрская метка (`analytics.subid`; с D-183 по своему ключу `SUBID_KEY`,
без ключа — хэш сессии, как у D-60).
"""

from __future__ import annotations

import contextlib
import logging
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import Field
from sqlalchemy import select

from app.api.deps import (
    ActiveUser,
    BearerToken,
    BgRemovalEnqueueDep,
    CurrentUser,
    DelayedBgRemovalEnqueueDep,
    RedisDep,
    SessionDep,
    ShopPhotosEnqueueDep,
    StorageDep,
    get_weather_provider,
)
from app.api.wardrobe import require_wardrobe_enabled
from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemSize, LookSlot, ShopInteractionOutcome, WardrobeSourceType
from app.models.shop import ShopProduct
from app.models.wardrobe_item import WardrobeItem
from app.schemas.shop import (
    SKIP_GESTURES,
    ShopDecisionIn,
    ShopFavoriteResponse,
    ShopFeedPage,
    ShopFilters,
    ShopLookApplyIn,
    ShopLookApplyOut,
    ShopLookCardRead,
    ShopLookMemberRead,
    ShopOutIn,
    ShopOutResponse,
    ShopProductDetail,
    ShopSearchParsed,
    ShopSkipIn,
    ShopViewsIn,
    ShopWardrobeIn,
    ShopWardrobeResponse,
)
from app.services import (
    access,
    analytics,
    geo,
    look_service,
    shop_attr_lexicon,
    shop_color_map,
    shop_look_card,
    shop_search,
    shop_service,
    shop_signal_service,
    style_service,
    wardrobe_home,
    wardrobe_service,
    weather,
    weather_score,
)
from app.services.autopost import wording
from app.services.shop_service import FeedFilters
from app.services.weather import WeatherProvider
from app.shop.connectors.base import tokens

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


#: Группы, которыми лента с опорой (13к) сужает выдачу — те же, что у дополнений образа.
FeedGroup = Literal["TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR", "BAGS", "ACCESSORIES"]

#: Текст запроса едет ЗАГОЛОВКОМ, а не параметром URL (security 04.10, H-1): строку запроса
#: uvicorn и прокси пишут в access-лог целиком, оттуда она уходит в Loki на 30 дней рядом с
#: `user=…` соседней строки, а legal 02.10 требует, чтобы текст запроса не хранился построчно.
#: Заголовки в access-лог не попадают. Значение — percent-encoded UTF-8 (заголовок обязан быть
#: ASCII); потолок длины по кодированной строке, точный — после декодирования.
SEARCH_HEADER = "X-Search-Query"
#: Размеров в шкалах проекта меньше сотни; длиннее список приходит только от злоупотребления.
_SIZES_MAX = 80
#: Идентификатор магазина в фильтре: в границах int4 (security 04.10, раунд 2). `2**70` доезжал
#: до asyncpg и отдавал 500.
StoreId = Annotated[int, Field(ge=1, le=2_147_483_647)]
_SEARCH_HEADER_MAX = shop_search.MAX_QUERY_CHARS * 12
SearchHeader = Annotated[str | None, Header(alias=SEARCH_HEADER, max_length=_SEARCH_HEADER_MAX)]


def _search_text(raw: str | None) -> str | None:
    if not raw:
        return None
    text = unquote(raw).strip()
    if len(text) > shop_search.MAX_QUERY_CHARS:
        raise AppError("bad_query", "Слишком длинный запрос.", 422)
    return text or None


def _no_store(response: Response) -> None:
    """Ответ зависит от заголовка `X-Search-Query`, а адрес один на все запросы: посредник, если
    он когда-нибудь появится, не должен отдать чужой ответ (гейты 04.10, раунд 2)."""
    response.headers["Cache-Control"] = "no-store"


def _subid(token: str | None) -> str:
    """Партнёрская метка для ссылки Admitad. D-183: с `SUBID_KEY` — HMAC(ключ, "subid:" + токен),
    отдельный от сессии псевдоним, который не совпадает ни с чем в строках человека (security
    12.10); без ключа — прежний хэш сессии. Токен есть всегда (маршрут под CurrentUser); запасной
    вариант — случайная метка, но никогда не `user_id`."""
    return analytics.subid(token)


@router.get("/feed", response_model=ShopFeedPage)
async def feed(
    response: Response,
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
    # Потолок длины (security 04.10, H-2): без него список на тысячи размеров проходил целиком.
    sizes: Annotated[list[ItemSize] | None, Query(max_length=_SIZES_MAX)] = None,
    # L-1 (security 24.09 B): без верхней границы 2**70 доезжал до asyncpg (500), а шторка ещё и
    # запоминала его в `shop:price_max:{uid}:{position}` — битый потолок ронял профиль ленты.
    price_max: Annotated[int | None, Query(ge=0, le=10_000_000)] = None,
    stores: Annotated[list[StoreId] | None, Query(max_length=50)] = None,
    # Поиск (02.10): оси признаков и остаток слов. Оси клиент берёт из `GET /shop/search/parse`
    # (или из редакторов осей), остаток слов — заголовком `X-Search-Query`: лента его не
    # перепарсит, снятый чип категории не вернётся через текст.
    colors: Annotated[list[str] | None, Query(max_length=16)] = None,
    print_: Annotated[list[str] | None, Query(alias="print", max_length=10)] = None,
    fit: Annotated[list[str] | None, Query(max_length=8)] = None,
    silhouette: Annotated[list[str] | None, Query(max_length=10)] = None,
    length: Annotated[list[str] | None, Query(max_length=8)] = None,
    # Стадии ослабления (вариант Б) — ТОЛЬКО когда приложение само их просит (гейты 04.10, блокер
    # B1). Это технический параметр версии приложения, а не согласие человека: сборки до поиска
    # идут по любому `next_cursor` и поля `boundary` не читают, и без этого параметра их «до
    # 2 000 ₽» молча продолжалось бы товарами дороже. Новое приложение шлёт `stages=true` всегда.
    stages: Annotated[bool, Query()] = False,
    search_query: SearchHeader = None,
    # Волна 2, лента с опорой (13к): «Сумка к пальто», «Низ и обувь к свитеру» — группы дополнения
    # раскрываются в атомики здесь, дальше это обычный фильтр категорий (решения с `filtered`).
    groups: Annotated[list[FeedGroup] | None, Query(max_length=7)] = None,
    # Волна 2, «Похожие» (13ж): лента того же атомика, что у товара. Сам товар в выдачу не идёт.
    similar_to: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    # Волна 3, «В твоём направлении» (4.3): вес стиль-профиля усилен, «не хочу» — фильтром.
    style: Annotated[bool, Query()] = False,
    # «В духе знака» — кнопка на карте знака: профиль знака вверх, «не подходит» — фильтром.
    sign: Annotated[bool, Query()] = False,
) -> ShopFeedPage:
    # Security 24.09 (M-3): каждая страница считает оконную функцию по всему каталогу — чтение
    # под тем же лимитером, что запись, своим действием и своим (щедрее) потолком.
    await _limit(redis, user.id, "feed")
    _no_store(response)
    similar_title: str | None = None
    if similar_to is not None:
        atom = await session.scalar(
            select(ShopProduct.category_key).where(ShopProduct.id == similar_to)
        )
        if atom:
            categories = list(dict.fromkeys([*(categories or []), atom]))
            word = wording.category_singular(atom)
            if word:
                similar_title = f"Похожие на {wardrobe_home.this_accusative(word)}"
    if groups:
        group_atoms = list(
            await session.scalars(select(Category.key).where(Category.group_key.in_(groups)))
        )
        categories = list(dict.fromkeys([*(categories or []), *group_atoms])) or None
    filters = _feed_filters(
        categories=categories,
        sizes=sizes,
        price_max=price_max,
        stores=stores,
        colors=colors,
        print_=print_,
        fit=fit,
        silhouette=silhouette,
        length=length,
        q=_search_text(search_query),
    )
    # Волна 3: мудборд и знак — только во взрослой ленте и только в 2.0 (лупа живёт в Valkey, в
    # базу страница не ходит). Детская лента — не про её стиль.
    s = get_settings()
    lens: dict[str, Any] | None = None
    sign_key: str | None = None
    if s.style_feed_enabled and position == "main":
        lens = await style_service.lens_for(session, redis, user.id)
        sign_key = user.sun_sign
    page = await shop_service.feed(
        session,
        user_id=user.id,
        position=position,
        cursor=cursor,
        limit=limit,
        filters=filters,
        stages=stages,
        storage=storage,
        session_id=analytics.session_hash(token),
        redis=redis,
        service_account=user.is_moderator,
        style_lens=lens,
        sign_key=sign_key,
        style_focus=style and lens is not None and not sign,
        sign_focus=sign and sign_key is not None,
    )
    if similar_to is not None:
        # «Похожие на это платье» без самого платья: оно уже на экране под шапкой.
        page.items = [it for it in page.items if it.id != similar_to]
        page.title = similar_title
    if not cursor:
        await session.commit()  # `shop_feed_loaded` — первая страница = открытие ленты
        # Запрос в профиль — ОТДЕЛЬНОЙ транзакцией после коммита событий (security 04.10, M-1,
        # тот же приём, что у намерения в `/out`): в общей у строки `SEARCH` (с `user_id`) и
        # событий `shop_search` / `shop_feed_loaded` (с псевдонимом сессии) совпадал `now()`, и
        # пара человек ↔ сессия восстанавливалась одним джойном по времени.
        #
        # Best-effort (гейты 04.10, раунд 2): страница уже собрана и события записаны, сбой
        # записи вкуса не должен превращать её в 500. Минус один сигнал, а не минус лента.
        try:
            await shop_service.record_search(
                session, user_id=user.id, position=position, filters=filters
            )
            await session.commit()
        except Exception:  # noqa: BLE001 — журнал вкуса не важнее страницы ленты
            await session.rollback()
            _log.warning("shop search journal skipped: write failed")
    return page


@router.get("/filters", response_model=ShopFilters)
async def filters(
    response: Response,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    position: Annotated[Position, Query()] = "main",
    categories: Annotated[list[str] | None, Query(max_length=50)] = None,
    sizes: Annotated[list[ItemSize] | None, Query(max_length=_SIZES_MAX)] = None,
    price_max: Annotated[int | None, Query(ge=0, le=10_000_000)] = None,
    stores: Annotated[list[StoreId] | None, Query(max_length=50)] = None,
    colors: Annotated[list[str] | None, Query(max_length=16)] = None,
    print_: Annotated[list[str] | None, Query(alias="print", max_length=10)] = None,
    fit: Annotated[list[str] | None, Query(max_length=8)] = None,
    silhouette: Annotated[list[str] | None, Query(max_length=10)] = None,
    length: Annotated[list[str] | None, Query(max_length=8)] = None,
    scoped: Annotated[bool, Query()] = False,
    search_query: SearchHeader = None,
) -> ShopFilters:
    """Без `scoped` — словарь ленты, как раньше. С `scoped=true` и теми же параметрами, что у
    ленты, — ещё и «нашлось N», «без одного чипа», фасеты цвета и деталей по текущему выбору."""
    # Security 02.10 (HIGH-1): фасеты по скоупу это до шести проходов по каталогу — под
    # лимитером, своим действием (шторка открывается реже, чем листается лента).
    await _limit(redis, user.id, "filters")
    _no_store(response)
    scope = (
        _feed_filters(
            categories=categories,
            sizes=sizes,
            price_max=price_max,
            stores=stores,
            colors=colors,
            print_=print_,
            fit=fit,
            silhouette=silhouette,
            length=length,
            q=_search_text(search_query),
        )
        if scoped
        else None
    )
    return await shop_service.filters(session, position=position, scope=scope)


@router.get("/search/parse", response_model=ShopSearchParsed)
async def search_parse(
    response: Response,
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    position: Annotated[Position, Query()] = "main",
    search_query: SearchHeader = None,
) -> ShopSearchParsed:
    """Как бэк понял запрос (`shop_search.parse_query`) и сколько товаров под этим разбором.
    Клиент зовёт по мере набора; текст каталога здесь не читается — только стемы запроса и
    счёт по индексированным колонкам."""
    # Своё действие (security 02.10, LOW-3): клиент зовёт по мере набора, и ведро ленты он
    # выбирать не должен; окна как у чтения ленты (`_shop_action_windows`).
    await _limit(redis, user.id, "search")
    _no_store(response)
    q = _search_text(search_query)
    if q is None:
        raise AppError("bad_query", "Пустой запрос.", 422)
    parsed = await shop_search.parse_query(session, q)
    filters = FeedFilters(
        categories=parsed.category_keys,
        sizes=parsed.sizes,
        price_max=parsed.price_max,
        colors=parsed.colors,
        print=parsed.print,
        fit=parsed.fit,
        silhouette=parsed.silhouette,
        length=parsed.length,
        q=shop_search.tsquery_text(parsed.rest),
    )
    n = (
        await shop_service.count(session, position=position, filters=filters)
        if not parsed.empty
        else 0
    )
    return ShopSearchParsed(
        category_keys=list(parsed.category_keys),
        colors=list(parsed.colors),
        print=list(parsed.print),
        fit=list(parsed.fit),
        silhouette=list(parsed.silhouette),
        length=list(parsed.length),
        price_max=parsed.price_max,
        sizes=list(parsed.sizes),
        rest=list(parsed.rest),
        negated={axis: list(vals) for axis, vals in parsed.negated.items()},
        result_count=n,
    )


_AXIS_ALLOWED: dict[str, frozenset[str]] = {
    "colors": frozenset(shop_color_map.FAMILIES),
    "print": frozenset(shop_attr_lexicon.axis_values(shop_attr_lexicon.AXIS_PRINT)),
    "fit": frozenset(shop_attr_lexicon.axis_values(shop_attr_lexicon.AXIS_FIT)),
    "silhouette": frozenset(shop_attr_lexicon.axis_values(shop_attr_lexicon.AXIS_SILHOUETTE)),
    "length": frozenset(shop_attr_lexicon.axis_values(shop_attr_lexicon.AXIS_LENGTH)),
}


def _axis(name: str, raw: list[str] | None) -> tuple[str, ...]:
    """Значения оси из запроса: только коды словаря, иначе 422 (битое значение в `IN (…)` это
    пустая лента без объяснения)."""
    if not raw:
        return ()
    bad = [v for v in raw if v not in _AXIS_ALLOWED[name]]
    if bad:
        raise AppError("bad_filter", f"Неизвестное значение фильтра {name}: {bad[0]!r}.", 422)
    return tuple(dict.fromkeys(raw))


#: Ключ категории каталога (`Category.key`, до 40 символов). Произвольная строка уходила бы в
#: журнал как `category_key` и роняла запись при длине больше колонки (security 04.10, L-1).
_CATEGORY_KEY_RE = re.compile(r"[A-Z0-9_]{1,40}")


def _category_keys(raw: list[str] | None) -> tuple[str, ...]:
    if not raw:
        return ()
    bad = [v for v in raw if not _CATEGORY_KEY_RE.fullmatch(v)]
    if bad:
        raise AppError("bad_filter", "Неизвестная категория в фильтре.", 422)
    return tuple(dict.fromkeys(raw))


def _feed_filters(
    *,
    categories: list[str] | None,
    sizes: list[ItemSize] | None,
    price_max: int | None,
    stores: list[int] | None,
    colors: list[str] | None,
    print_: list[str] | None,
    fit: list[str] | None,
    silhouette: list[str] | None,
    length: list[str] | None,
    q: str | None,
) -> FeedFilters:
    return FeedFilters(
        categories=_category_keys(categories),
        sizes=tuple(dict.fromkeys(sizes or ())),
        price_max=price_max,
        stores=tuple(stores or ()),
        colors=_axis("colors", colors),
        print=_axis("print", print_),
        fit=_axis("fit", fit),
        silhouette=_axis("silhouette", silhouette),
        length=_axis("length", length),
        q=shop_search.tsquery_text(tokens(q)) if q else None,
        q_text=q,
    )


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
            fixed=body.fixed if body is not None else None,
            redis=redis,
        )
    # Сессионного буста (`feed:sess`) у Shop больше нет (Ф2b): следующая страница ленты читает
    # это сердце из журнала решений через живой профиль.
    await session.commit()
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
            fixed=body.fixed if body is not None else None,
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
    enqueue_bg_delayed: DelayedBgRemovalEnqueueDep,
    body: ShopWardrobeIn | None = None,
) -> ShopWardrobeResponse:
    """Товар магазина в гардероб ДО покупки (владелец 22.09: «смотришь, как вещь вписывается»).

    Идемпотентно: повтор возвращает ту же вещь и НИЧЕГО не ставит в очередь — партиал-уникальный
    `uq_wardrobe_user_shop_product` плюс advisory-лок в сервисе держат это и на дабл-тапе.
    """
    require_wardrobe_enabled()
    await _limit(redis, user.id, "wardrobe")
    product = await shop_service.load_addable(session, product_id=product_id)
    if body is not None and body.mine:
        # D-189: «В шкаф» кладёт вещь в «Мои». Повторное нажатие по уже её вещи не отказ.
        already_mine = await session.scalar(
            select(WardrobeItem.id).where(
                WardrobeItem.user_id == user.id,
                WardrobeItem.shop_product_id == product_id,
                WardrobeItem.source_type == WardrobeSourceType.OWN,
            )
        )
        if already_mine is None:
            await access.ensure_wardrobe_room(session, get_settings(), user)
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
            fixed=body.fixed if body is not None else None,
            redis=redis,
        )
    if body is not None and body.mine:
        # «У меня есть» (владелец 26.10): вещь — её, в «Мои»; сердце снимаем — пуш «подешевело»
        # про купленную вещь ни к чему.
        wardrobe_service.claim_shop_item(wi)
        await shop_service.favorite_remove(session, user_id=user.id, product_id=product_id)
    await session.commit()
    if created:
        paid = wi.shop_frame_packshot is False  # кадр на модели → пэкшот fashn будет оплачен
        await (enqueue_bg_delayed if paid else enqueue_bg)(wi.id)
    # `in_wardrobe` — тот же смысл, что у карточки: вещь её (гейт 26.10, tester M-7).
    return ShopWardrobeResponse(
        in_wardrobe=wi.source_type == WardrobeSourceType.OWN, wardrobe_item_id=wi.id
    )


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


@router.post(
    "/views",
    status_code=204,
    response_class=Response,
    # Security 20.10 (M-1): шлёт только лента 2.0 — до релиза ручки для остальных нет.
)
async def views(
    body: ShopViewsIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Пакет показов вертикальной ленты без строки решения (`11-wave2-spec.md` 5.1 п. 6), раз в
    страницу. Движок ранжирования таблицу не читает — она для реплея весов и отношения к ε. Ретрай
    пакета может задвоить строки: сводка считает показы с дедупом по (человек, товар,
    `session_seq`). Собирается только при включённом сборе сигналов (D-127), как журнал решений."""
    await _limit(redis, user.id, "views")
    if body.views and get_settings().feed_signals_enabled:
        await shop_signal_service.record_views(session, redis, user_id=user.id, views=body.views)
        await session.commit()
    return Response(status_code=204)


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
    gesture = body.gesture if body is not None and body.gesture in SKIP_GESTURES else None
    if gesture == "dismiss":
        # Крестик на сохранённой (5.1 п. 2): снимаем сердце здесь же, той же транзакцией. Двумя
        # запросами из клиентской очереди (по ключу карточки) снятие сердца могло потеряться, и
        # сердце перебивало бы крестик.
        _n, unhearted = await shop_service.favorite_remove(
            session, user_id=user.id, product_id=product_id
        )
        if unhearted:
            await shop_signal_service.record_decision(
                session,
                user_id=user.id,
                product_id=product_id,
                outcome=ShopInteractionOutcome.UNHEART,
                body=body,
                redis=redis,
            )
    if gesture == "scroll" and (
        await shop_service.tried_on_recently(session, user_id=user.id, product_id=product_id)
        or await shop_service.kept(session, user_id=user.id, product_id=product_id)
    ):
        # Волна 3 (5.4): пролистнутая в вертикальной ленте примеренная за 7 дней — не отказ. Она
        # её уже видела на себе; рядом с клиентским правилом волны 2 это серверная страховка.
        # Так же сохранённая и лежащая в Шкафу (гейт 26.10, tester M-6). Крестик и свайп колоды
        # 1.x (жеста нет) — явный отказ, пишем (гейт tester 21.10, L-3).
        await session.commit()
        return Response(status_code=204)
    # M14: тело необязательное — голый POST старых линий OTA даёт filtered = NULL (полный вес).
    _until, fresh = await shop_service.skip(
        session,
        user_id=user.id,
        product_id=product_id,
        filtered=body.filtered if body is not None else None,
        gesture=gesture,
    )
    if fresh:
        await shop_signal_service.record_decision(
            session,
            user_id=user.id,
            product_id=product_id,
            outcome=ShopInteractionOutcome.SKIP,
            body=body,
            fixed=body.fixed if body is not None else None,
            redis=redis,
            filtered=body.filtered if body is not None else None,
        )
    await session.commit()
    return Response(status_code=204)


#: Образы, уже унесённые в гардероб с карточки (05.10): «образ уже сохранён — карточку этого
#: образа больше не показываем». Год памяти — дольше живёт разве что сам гардероб.
LOOK_APPLIED_TTL_SEC = 365 * 86_400


#: Потолок множеств «уже было» в Valkey (security 05.10, M-3): память общего брокера не растёт
#: без края. Лишнее выкидывается случайно — забыть старую пару дешевле, чем держать всё.
SEEN_SET_MAX = 500
SEEN_SET_DROP = 100


async def _trim_set(redis: RedisDep, key: str) -> None:
    if int(await redis.scard(key)) > SEEN_SET_MAX:  # type: ignore[misc]
        await redis.spop(key, SEEN_SET_DROP)  # type: ignore[misc]


@router.get("/look-card", response_model=ShopLookCardRead | None)
async def look_card(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather_provider: Annotated[WeatherProvider, Depends(get_weather_provider)],
) -> ShopLookCardRead | None:
    """Карточка образа для колоды Shop (владелец 04–05.10): свои вещи плюс товары магазина, хотя
    бы одна из сохранённых. `null` — собрать нечего. Без гардероба ручки нет (404), как у
    остальных путей в шкаф."""
    require_wardrobe_enabled()
    await _limit(redis, user.id, "look_card")
    snap = await weather.get(redis, weather_provider, get_settings(), user.city)
    c = weather_score.conditions_from(snap) if snap is not None else None
    applied = await shop_look_card.applied_signatures(redis, user.id)
    card = await shop_look_card.build(
        session,
        storage,
        user_id=user.id,
        c=c,
        local_today=geo.local_now(user.city, datetime.now(UTC)),
        skip_signatures=applied,
    )
    if card is None:
        return None
    return ShopLookCardRead(
        members=[
            ShopLookMemberRead(
                slot=m.slot,
                kind=m.kind,
                wardrobe_item_id=m.wardrobe_item_id,
                product=m.product,
                photo_url=m.photo_url,
                title=m.title,
            )
            for m in card.members
        ],
        title=card.title,
        kicker=card.kicker,
        temp=card.temp,
        signature=card.signature,
    )


@router.post("/look-card/apply", response_model=ShopLookApplyOut)
async def look_card_apply(
    body: ShopLookApplyIn,
    # ActiveUser: тот же платный путь в шкаф, что `POST /products/{id}/wardrobe`.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    enqueue_bg: BgRemovalEnqueueDep,
    enqueue_bg_delayed: DelayedBgRemovalEnqueueDep,
) -> ShopLookApplyOut:
    """«Примерить в гардеробе» на карточке образа (владелец 05.10): товары образа ложатся в
    гардероб (идемпотентно, как с экрана товара), образ сохраняется, ответ — его id; примерку
    приложение запускает уже в гардеробе. Одна транзакция: не вышло — ни образа, ни половины
    вещей."""
    require_wardrobe_enabled()
    await _limit(redis, user.id, "wardrobe")
    s = get_settings()
    # Сначала всё дешёвое, потом всё дорогое (security 05.10, M-1): состав и
    # владение своими вещами проверяются ДО того, как товары поедут с CDN магазина в S3 и спишут
    # квоту. Иначе отказ на капе каждый раз оставлял бы в хранилище осиротевшие кадры.
    for m in body.members:
        if (m.wardrobe_item_id is None) == (m.product_id is None):
            raise AppError("look_member_invalid", "Вещь образа задана неверно.", 422)
    own_ids = {m.wardrobe_item_id for m in body.members if m.wardrobe_item_id is not None}
    if own_ids:
        mine = set(
            (
                await session.scalars(
                    select(WardrobeItem.id).where(
                        WardrobeItem.user_id == user.id, WardrobeItem.id.in_(own_ids)
                    )
                )
            ).all()
        )
        if mine != own_ids:
            raise AppError("wardrobe_item_not_found", "Вещь не найдена.", 404)
    created_items: list[tuple[int, bool]] = []
    placed: list[tuple[int, LookSlot]] = []
    for m in body.members:
        if m.product_id is not None:
            product = await shop_service.load_addable(session, product_id=m.product_id)
            wi, created = await wardrobe_service.add_shop_product(
                session,
                storage,
                user_id=user.id,
                product=product,
                max_dim=s.image_max_dimension,
                max_photo_bytes=s.max_photo_bytes,
                charge_quota=lambda paid: ratelimit.enforce_wardrobe_shop_quota(
                    redis, get_settings(), user_id=user.id, paid=paid
                ),
            )
            if created:
                created_items.append((wi.id, wi.shop_frame_packshot is False))
            # Как «В шкаф» (решение 15.10): с сердцем. Иначе вещь лежала в Шкафу невидимой —
            # «Из магазинов» строится из сердец (сверка 25.10).
            with contextlib.suppress(AppError):
                await shop_service.favorite_add(session, user_id=user.id, product_id=product.id)
            placed.append((wi.id, m.slot))
        elif m.wardrobe_item_id is not None:
            placed.append((m.wardrobe_item_id, m.slot))
    look = await look_service.create_look(session, user_id=user.id, title=body.title)
    for wi_id, slot in placed:
        await look_service.set_item(
            session,
            user_id=user.id,
            look_id=look.id,
            wardrobe_item_id=wi_id,
            slot=slot,
            max_accessories=s.wardrobe_max_accessories_per_look,
        )
    await session.commit()
    for wi_id, paid in created_items:
        await (enqueue_bg_delayed if paid else enqueue_bg)(wi_id)
    # Состав считает сервер (security 05.10, L-3), тем же правилом, что `shop_look_card.build`:
    # свои вещи — их id, товары — минус id товара.
    signature = ",".join(
        sorted(
            str(m.wardrobe_item_id) if m.wardrobe_item_id is not None else str(-(m.product_id or 0))
            for m in body.members
        )
    )
    try:
        key = shop_look_card.applied_key(user.id)
        await redis.sadd(key, signature)  # type: ignore[misc]
        await redis.expire(key, LOOK_APPLIED_TTL_SEC)
        await _trim_set(redis, key)
    except Exception:  # noqa: BLE001
        _log.warning("shop look card: applied signature not stored, Valkey unavailable")
    return ShopLookApplyOut(look_id=look.id, added=len(created_items))


@router.delete(
    "/hidden",
    status_code=204,
    response_class=Response,
)
async def unhide_all(user: CurrentUser, session: SessionDep, redis: RedisDep) -> Response:
    """«Вернуть скрытое» на «Что учитываю в образах» (волна 3, 4.4): все скрытые товары снова
    в ленте. Журнал решений не трогаем — это история."""
    await _limit(redis, user.id, "reclaim")
    await shop_service.unhide_all(session, user_id=user.id)
    await session.commit()
    return Response(status_code=204)


@router.post("/products/{product_id}/reclaim", status_code=204, response_class=Response)
async def reclaim(
    product_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Снять крестик: вернуть скрытый товар в ленту (2.0 — повторный тап по залитому крестику,
    листнув назад; 1.x — полка «Мимо»). Анти-DoS потолок тот же, что у остальных записей Shop
    (security 05.10, L-1). Журнал получает `UNSKIP`: иначе отменённый крестик учил бы профиль с
    полным весом (гейт data-scientist 20.10)."""
    await _limit(redis, user.id, "reclaim")
    await shop_service.reclaim(
        session,
        user_id=user.id,
        product_id=product_id,
        within_hours=get_settings().swipe_missed_window_hours,
    )
    await shop_signal_service.record_decision(
        session,
        user_id=user.id,
        product_id=product_id,
        outcome=ShopInteractionOutcome.UNSKIP,
        body=None,
        redis=redis,
    )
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
    # Признаки «товар лежал у неё в шкафу» (22.09) и «примеряла» (05.10) снимаются ЗДЕСЬ, в
    # момент ухода: вещь потом уберут из шкафа, и задним числом состояние не восстановить. В
    # событие клика они НЕ идут (security 05.10, M-1), см. `bump_out_context` ниже.
    in_wardrobe = await shop_service.in_wardrobe_ids(
        session, user_id=user.id, product_ids=[product_id], mine_only=False
    )
    after_tryon = await shop_service.tried_on(session, user_id=user.id, product_id=product_id)
    url = await shop_service.out(
        session,
        product_id=product_id,
        sku_id=body.sku_id if body else None,
        subid=_subid(token),
        surface=body.entry if body else None,
        explore=body.explore if body else None,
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
    # Контекст ухода (шкаф, примерка, откуда нажата кнопка) — почасовым счётчиком в Valkey, без
    # строки на уход: строка склеивалась с кликом по соседнему id (security 05.10, M-1).
    await shop_signal_service.bump_out_context(
        redis,
        entry=body.entry if body else None,
        in_wardrobe=product_id in in_wardrobe,
        after_tryon=after_tryon,
    )
    # План ленты 25.09 (S-LOG): в журнал решений уход НЕ пишется (M-1/D-60) — живому профилю он
    # достаётся эфемерным счётчиком без `product_id`, после всех коммитов и best-effort.
    await shop_signal_service.bump_out(session, redis, user_id=user.id, product_id=product_id)
    return ShopOutResponse(url=url)
