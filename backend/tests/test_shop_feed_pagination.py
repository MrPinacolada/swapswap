"""H1 (аудит ленты 25.09): пагинация Shop по множеству отданного.

Старый keyset по `(ярус, скор, id)` считал ярус ПОСЛЕ исключения сохранённого и скрытого:
человек свайпал страницу, ранги магазина сдвигались, и граница курсора отсекала 4–6-е места
каждого магазина — 17 карточек из 24. Здесь держится тестами:

- режим множества (Valkey жив): «страница → свайпнуть всё → следующая» проходит каталог целиком
  и без повторов — 24/24 на перекошенной модели аудита и 300/300 на 10 магазинах × 30, в том
  числе когда между страницами меняется профиль и вкус и когда мобилка догружает страницу с
  пятью несвайпнутыми карточками на руках;
- фолбэк (Valkey лёг / протух ключ): keyset с ярусом по каталогу без исключений человека и с
  профилем, замороженным на якорь, — те же 24/24 и 300/300;
- курсор старого бэка (без `n`) читается и продолжает сессию keyset'ом, мусор в новых полях — 422.
"""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_redis
from app.core import ratelimit
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus, TasteLane, TasteSeason
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_store_taste import UserStoreTaste
from app.services import shop_profile, shop_service
from app.services.shop_service import FeedFilters
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture(autouse=True)
def _shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # Память проекта: только `monkeypatch.setattr` на синглтон, никакого `cache_clear()`.
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    # Подмес случаен по построению; здесь проверяется полнота прохода, а не исследование.
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    # Анти-DoS-лимитер Shop (M-3) рассчитан на человека; тест пролистывает 300 карточек за секунды.
    monkeypatch.setattr(get_settings(), "shop_action_rate_per_min", 100_000)
    monkeypatch.setattr(get_settings(), "shop_action_rate_per_day", 100_000)
    # Волна 2: у скипа своё окно (`ratelimit.SKIP_PER_*`).
    monkeypatch.setattr(ratelimit, "SKIP_PER_MIN", 100_000)
    monkeypatch.setattr(ratelimit, "SKIP_PER_DAY", 100_000)


@pytest_asyncio.fixture
async def dead_valkey(api: httpx.AsyncClient) -> AsyncIterator[None]:
    """Valkey «лёг»: клиент смотрит в закрытый порт. Роутер, лимитер, профиль и множество
    отданного переживают это сами — так и на проде."""
    broken = Redis.from_url(
        "redis://127.0.0.1:1/0", decode_responses=True, socket_connect_timeout=0.2
    )
    app.dependency_overrides[get_redis] = lambda: broken
    yield
    await broken.aclose()


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня")
        s.add(u)
        await s.flush()
        return u.id


async def _catalogue(
    sm: SM, *, stores: int, per_store: int, kids_decoys: int = 0
) -> tuple[list[int], list[int]]:
    """`stores` магазинов по `per_store` товаров, свежесть ступенькой внутри магазина и с
    перекосом между магазинами (модель аудита), цены разные — чтобы коридор цены профиля реально
    двигал ранги. `kids_decoys` — товары детской ветки: в женскую ленту они не попадают, но их
    можно сохранить и тем сдвинуть коридор цены посреди сессии. Возвращает (лента, приманки)."""
    now = datetime.now(UTC)
    feed_ids: list[int] = []
    decoys: list[int] = []
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"),
                Category(key="TOPS", name="Топы", base_price_points=6, group_key="TOPS"),
            ]
        )
        shops = [
            ShopStore(
                connector_key=f"admitad_p{k}",
                network=ShopNetwork.ADMITAD,
                external_id=str(k),
                name=f"Магазин {k}",
                placement=ShopPlacement.BOTH,
                ready_for_feed=True,
            )
            for k in range(stores)
        ]
        s.add_all(shops)
        await s.flush()
        for k, st in enumerate(shops):
            for n in range(per_store):
                p = ShopProduct(
                    store_id=st.id,
                    external_key=f"s{k}p{n}",
                    title=f"S{k}P{n}",
                    category_key="DRESSES" if n % 2 else "TOPS",
                    price=1000 + 170 * ((n * 7 + k * 3) % 23),
                    pictures=[f"https://cdn.example/s{k}p{n}.jpg"],
                    out_url="https://ad.example/?subid={subid}",
                    status=ShopProductStatus.ACTIVE,
                )
                s.add(p)
                await s.flush()
                # Перекос по магазинам (как в живом каталоге: один залит вчера, другой неделю
                # назад): каталог магазина k целиком старше каталога k−1. Именно тут старый
                # keyset терял места 4–6 свежего магазина — они переезжали в ярус выше границы.
                p.first_seen_at = now - timedelta(hours=n * 2 + k * 30)
                feed_ids.append(p.id)
        for n in range(kids_decoys):
            p = ShopProduct(
                store_id=shops[0].id,
                external_key=f"kid{n}",
                title=f"K{n}",
                category_key="TOPS",
                price=[300, 400, 500, 9000, 12000, 15000][n % 6],
                pictures=[f"https://cdn.example/kid{n}.jpg"],
                out_url="https://ad.example/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                attrs={"branch": "kids"},
            )
            s.add(p)
            await s.flush()
            decoys.append(p.id)
    return feed_ids, decoys


def _decode(cursor: str) -> dict[str, Any]:
    return dict(json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))))


def _encode(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


Swipe = Callable[[int, int], str]  # (номер карточки в сессии, id) → "skip" | "favorite"


def _alternate(n: int, _pid: int) -> str:
    return "favorite" if n % 3 == 0 else "skip"


async def _swipe(api: httpx.AsyncClient, uid: int, pid: int, how: str) -> None:
    r = await api.post(f"/shop/products/{pid}/{how}", headers=_auth(uid))
    assert r.status_code in (200, 204), r.text


async def _walk(
    api: httpx.AsyncClient,
    uid: int,
    *,
    limit: int,
    keep_in_hand: int = 0,
    swipe: Swipe | None = _alternate,
    between: Callable[[int], Any] | None = None,
    lose: Callable[[int], bool] | None = None,
    max_pages: int = 60,
) -> tuple[list[int], list[str]]:
    """Листать ленту как мобилка: получить страницу, свайпнуть всё, КРОМЕ последних
    `keep_in_hand` карточек (ShopSwipeDeck догружает, когда осталось 5), запросить следующую.
    `between(page_no)` — что меняется между страницами (профиль, вкус). `lose(page_no)` — ответ
    на эту страницу до мобилки не доехал (таймаут 15 с): сервер его собрал, клиент его не видел и
    повторяет запрос с тем же курсором. Возвращает все выданные id по порядку и курсоры."""
    shown: list[int] = []
    cursors: list[str] = []
    in_hand: list[int] = []
    swiped = 0
    cursor: str | None = None
    for page_no in range(max_pages):
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        if lose is not None and lose(page_no):
            lost = await api.get("/shop/feed", headers=_auth(uid), params=params)
            assert lost.status_code == 200, lost.text
        r = await api.get("/shop/feed", headers=_auth(uid), params=params)
        assert r.status_code == 200, r.text
        body = r.json()
        page = [int(it["id"]) for it in body["items"]]
        shown.extend(page)
        in_hand.extend(page)
        cursor = body["next_cursor"]
        if cursor:
            cursors.append(cursor)
        last = cursor is None
        cut = len(in_hand) if last else max(len(in_hand) - keep_in_hand, 0)
        if swipe is not None:
            for pid in in_hand[:cut]:
                await _swipe(api, uid, pid, swipe(swiped, pid))
                swiped += 1
        in_hand = in_hand[cut:]
        if last:
            return shown, cursors
        if between is not None:
            await between(page_no)
    raise AssertionError("лента не кончилась за max_pages")


def _assert_complete(shown: list[int], catalogue: list[int]) -> None:
    dups = len(shown) - len(set(shown))
    missing = set(catalogue) - set(shown)
    extra = set(shown) - set(catalogue)
    assert dups == 0, f"повторов: {dups}"
    assert not missing, f"не показано {len(missing)} из {len(catalogue)}"
    assert not extra, extra


# ── Режим множества (Valkey жив) ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("how", ["skip", "favorite", "mixed"])
async def test_skewed_catalogue_swipe_whole_page_24_of_24(
    api: httpx.AsyncClient, sm: SM, how: str
) -> None:
    """Модель аудита: 2 магазина × 12, страницы по 5, каждая свайпается целиком до следующей.
    До H1: 17 из 24, места 4–6 каждого магазина пропадали."""
    catalogue, _ = await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551001")
    swipe: Swipe = {
        "skip": lambda _n, _p: "skip",
        "favorite": lambda _n, _p: "favorite",
        "mixed": _alternate,
    }[how]
    shown, cursors = await _walk(api, uid, limit=5, swipe=swipe)
    _assert_complete(shown, catalogue)
    assert len(shown) == 24
    assert all("m" not in _decode(c) for c in cursors), "Valkey жив — фолбэк не нужен"


async def test_browse_without_swipes_and_prefetch_with_cards_in_hand(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Листать без свайпов и догружать, пока на руках 5 несвайпнутых: несвайпнутое уже отдано
    и второй раз не приходит (иначе мобилка показала бы дубль)."""
    catalogue, _ = await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551002")
    shown, _ = await _walk(api, uid, limit=5, swipe=None)
    _assert_complete(shown, catalogue)

    uid2 = await _user(sm, "+79995551003")
    shown2, _ = await _walk(api, uid2, limit=8, keep_in_hand=5)
    _assert_complete(shown2, catalogue)


async def test_ten_stores_by_thirty_300_of_300(api: httpx.AsyncClient, sm: SM) -> None:
    """Модель аудита на 10 магазинах × 30: страница 20, догрузка при пяти на руках (как
    ShopSwipeDeck), сердца и скипы вперемешку."""
    catalogue, _ = await _catalogue(sm, stores=10, per_store=30)
    uid = await _user(sm, "+79995551004")
    shown, _ = await _walk(api, uid, limit=20, keep_in_hand=5)
    _assert_complete(shown, catalogue)
    assert len(shown) == 300


async def test_profile_and_taste_change_between_pages_nothing_lost(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Режим множества разрешает профилю меняться между страницами: границы keyset нет, значит
    сдвиг скора ничего не отрезает. Между страницами — новые срезы вкуса (то в платья, то в
    топы), вкус по магазину, сохранения детских товаров с крайними ценами (двигают коридор) и
    сброс кэша профиля, чтобы следующая страница читала его живым."""
    catalogue, decoys = await _catalogue(sm, stores=10, per_store=30, kids_decoys=12)
    uid = await _user(sm, "+79995551005")
    async with sm() as s:
        store_ids = [int(i) for i in await s.scalars(select(ShopStore.id))]
    now = datetime.now(UTC)
    season = TasteSeason.of(now)
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)

    async def between(page_no: int) -> None:
        async with sm() as s, s.begin():
            key = "DRESSES" if page_no % 2 else "TOPS"
            # H5: вкус читается из долей (p, ê, n), а не из `taste_score` — срез растёт с каждой
            # страницей, чтобы lift реально сдвигал скор между страницами.
            n = 10.0 * (page_no + 1)
            await s.merge(
                UserCategoryTaste(
                    user_id=uid,
                    lane=TasteLane.ADULT,
                    category_key=key,
                    season=season,
                    season_year=TasteSeason.year_of(now),
                    group_key=key,
                    favorite_rate=0.0,
                    skip_rate=0.0,
                    zoom_rate=0.0,
                    p=0.6 * n,
                    e=n,
                    e_hat=0.2 * n,
                    n=n,
                )
            )
            st = store_ids[page_no % len(store_ids)]
            await s.merge(
                UserStoreTaste(
                    user_id=uid, lane=TasteLane.ADULT, store_id=st, p=5.0, e=10.0, e_hat=1.0, n=10.0
                )
            )
            if page_no < len(decoys):
                s.add(ShopFavorite(user_id=uid, product_id=decoys[page_no], saved_price=500))
        await r.delete(shop_profile.profile_key(uid, "main"))

    try:
        shown, _ = await _walk(api, uid, limit=20, keep_in_hand=5, between=between)
    finally:
        await r.aclose()
    _assert_complete(shown, catalogue)


async def test_served_set_lives_in_valkey_with_session_ttl(api: httpx.AsyncClient, sm: SM) -> None:
    """Отданное лежит в `shop:feed:served:{uid}:{лента}:{сессия}` с TTL сессии (30 мин), а
    новая первая страница — новая сессия со своим множеством."""
    await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551006")
    r1 = (await api.get("/shop/feed", headers=_auth(uid), params={"limit": 5})).json()
    cur = _decode(r1["next_cursor"])
    key = f"shop:feed:served:{uid}:main:{cur['n']}"
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        # Номер страницы — скор ZSET: первая страница — 0, курсор просит следующую, p=1.
        stored = await r.zrange(key, 0, -1, withscores=True)
        assert {int(v): sc for v, sc in stored} == {it["id"]: 0.0 for it in r1["items"]}
        assert cur["p"] == 1
        ttl = await r.ttl(key)
        assert 0 < ttl <= get_settings().shop_feed_served_ttl_sec
        r2 = (await api.get("/shop/feed", headers=_auth(uid), params={"limit": 5})).json()
        assert _decode(r2["next_cursor"])["n"] != cur["n"]
    finally:
        await r.aclose()


async def test_same_cursor_twice_gives_the_same_page(api: httpx.AsyncClient, sm: SM) -> None:
    """Мобилка повторяет `loadMore` с тем же курсором, если ответ не доехал (таймаут, обрыв).
    Повтор обязан собрать ту же страницу: страница p исключает только отданное на страницах < p.
    Без номера страницы в курсоре повтор отдавал бы СЛЕДУЮЩУЮ страницу, а карточки потерянного
    ответа числились бы отданными и в сессии больше не появлялись."""
    await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551007")
    r1 = (await api.get("/shop/feed", headers=_auth(uid), params={"limit": 5})).json()
    first = {it["id"] for it in r1["items"]}
    params = {"limit": 5, "cursor": r1["next_cursor"]}
    a = (await api.get("/shop/feed", headers=_auth(uid), params=params)).json()
    b = (await api.get("/shop/feed", headers=_auth(uid), params=params)).json()
    ids_a = [it["id"] for it in a["items"]]
    assert ids_a == [it["id"] for it in b["items"]]
    assert len(ids_a) == 5 and not first & set(ids_a)
    assert _decode(b["next_cursor"])["p"] == 2


@pytest.mark.parametrize("stores,per_store,limit", [(2, 12, 5), (10, 30, 20)])
async def test_lost_responses_lose_no_cards(
    api: httpx.AsyncClient, sm: SM, stores: int, per_store: int, limit: int
) -> None:
    """Каждый второй ответ теряется и запрос повторяется тем же курсором: клиент всё равно видит
    каталог целиком и без повторов — 24/24 и 300/300."""
    catalogue, _ = await _catalogue(sm, stores=stores, per_store=per_store)
    uid = await _user(sm, f"+7999555103{stores % 10}")
    shown, cursors = await _walk(
        api, uid, limit=limit, keep_in_hand=5 if limit > 5 else 0, lose=lambda n: n % 2 == 1
    )
    _assert_complete(shown, catalogue)
    assert all("m" not in _decode(c) for c in cursors)


async def test_late_attempt_of_an_old_page_does_not_erase_later_pages(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Первая попытка страницы 1 зависла, мобилка повторила запрос, получила страницу и ушла
    дальше, а зависшая попытка доехала до Valkey последней. Её запись не смеет стереть страницу 2:
    иначе страница 3 собралась бы без неё и отдала страницу 2 второй раз."""
    catalogue, _ = await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551008")

    async def page(cursor: str | None) -> tuple[list[int], str | None]:
        params: dict[str, Any] = {"limit": 5}
        if cursor:
            params["cursor"] = cursor
        r = await api.get("/shop/feed", headers=_auth(uid), params=params)
        assert r.status_code == 200, r.text
        return [int(it["id"]) for it in r.json()["items"]], r.json()["next_cursor"]

    shown, c1 = await page(None)
    p1, c2 = await page(c1)
    p2, cursor = await page(c2)
    shown += p1 + p2
    late, _ = await page(c1)  # зависшая попытка страницы 1 — её ответ уже никто не читает
    assert late == p1
    while cursor:
        ids, cursor = await page(cursor)
        shown += ids
    _assert_complete(shown, catalogue)


# ── Фолбэк: keyset с профилем, замороженным на якорь ─────────────────────────────────────────


@pytest.mark.parametrize("how", ["skip", "favorite", "mixed"])
async def test_fallback_skewed_catalogue_24_of_24(
    api: httpx.AsyncClient, sm: SM, dead_valkey: None, how: str
) -> None:
    catalogue, _ = await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551011")
    swipe: Swipe = {
        "skip": lambda _n, _p: "skip",
        "favorite": lambda _n, _p: "favorite",
        "mixed": _alternate,
    }[how]
    shown, cursors = await _walk(api, uid, limit=5, swipe=swipe)
    _assert_complete(shown, catalogue)
    assert cursors and all(_decode(c).get("m") == "k" for c in cursors)


async def test_fallback_ten_stores_by_thirty_300_of_300(
    api: httpx.AsyncClient, sm: SM, dead_valkey: None
) -> None:
    catalogue, _ = await _catalogue(sm, stores=10, per_store=30)
    uid = await _user(sm, "+79995551012")
    shown, _ = await _walk(api, uid, limit=20, keep_in_hand=5)
    _assert_complete(shown, catalogue)


async def test_fallback_freezes_profile_on_anchor(
    api: httpx.AsyncClient, sm: SM, dead_valkey: None
) -> None:
    """Сохранения посреди сессии двигают коридор цены (медиана сохранённого). В фолбэке профиль
    читается на момент якоря — скор между страницами не плывёт, keyset не теряет и не дублирует.
    Листание без свайпов: здесь проверяется именно профиль, а не исключения."""
    catalogue, decoys = await _catalogue(sm, stores=10, per_store=30, kids_decoys=12)
    uid = await _user(sm, "+79995551013")

    # Медиана сохранённого после каждой страницы: 2500 → 1700 → 1300 → …; коридор цены
    # [m/2, 2m] каждый раз режет каталог (1000–4740 ₽) по-новому, и скор карточек плывёт.
    saved_prices = [2500, 900, 1300, 3800]

    async def between(page_no: int) -> None:
        async with sm() as s, s.begin():
            for pid in decoys[page_no * 3 : page_no * 3 + 3]:
                price = saved_prices[page_no % len(saved_prices)]
                s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=price))

    shown, _ = await _walk(api, uid, limit=20, swipe=None, between=between)
    _assert_complete(shown, catalogue)


async def test_service_without_valkey_300_of_300_with_profile_drift(sm: SM) -> None:
    """То же без роутера: `redis=None` — сессия с первой страницы в фолбэке; между страницами
    сохранения (двигают коридор) и скипы."""
    catalogue, decoys = await _catalogue(sm, stores=10, per_store=30, kids_decoys=12)
    uid = await _user(sm, "+79995551014")
    shown: list[int] = []
    cursor: str | None = None
    for page_no in range(40):
        async with sm() as s, s.begin():
            page = await shop_service.feed(
                s,
                user_id=uid,
                position="main",
                cursor=cursor,
                limit=20,
                filters=FeedFilters(),
                storage=MemoryStorageProvider(),
                session_id=None,
                redis=None,
            )
        ids = [c.id for c in page.items]
        shown.extend(ids)
        async with sm() as s, s.begin():
            for pid in ids[::2]:
                await shop_service.skip(s, user_id=uid, product_id=pid)
            if page_no < len(decoys):
                s.add(ShopFavorite(user_id=uid, product_id=decoys[page_no], saved_price=300))
        cursor = page.next_cursor
        if cursor is None:
            break
    _assert_complete(shown, catalogue)


async def test_fallback_ignores_filter_memory_when_valkey_comes_back(sm: SM) -> None:
    """Сессия началась без Valkey (фолбэк с первой страницы), потом Valkey ожил, а в нём память
    шторки («не дороже N» с другого устройства) меняется между страницами. Замороженный профиль
    её не читает: иначе коридор цены плыл бы посреди keyset-сессии и граница теряла карточки."""
    catalogue, _ = await _catalogue(sm, stores=10, per_store=30)
    uid = await _user(sm, "+79995551016")
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    shown: list[int] = []
    cursor: str | None = None
    try:
        for page_no in range(40):
            async with sm() as s, s.begin():
                page = await shop_service.feed(
                    s,
                    user_id=uid,
                    position="main",
                    cursor=cursor,
                    limit=20,
                    filters=FeedFilters(),
                    storage=MemoryStorageProvider(),
                    session_id=None,
                    redis=None if page_no == 0 else r,
                )
            shown.extend(c.id for c in page.items)
            cursor = page.next_cursor
            if cursor is None:
                break
            assert _decode(cursor).get("m") == "k"
            price_max = [1400, 4600, 1900, 3600, 2500][page_no % 5]
            await r.set(shop_profile.price_max_key(uid, "main"), str(price_max))
    finally:
        await r.aclose()
    _assert_complete(shown, catalogue)


async def test_expired_served_set_switches_to_keyset_for_good(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Вернулась через час: множество протухло. Сервер не отдаёт ленту с начала (это были бы
    сплошные повторы), а продолжает keyset'ом — и в режим множества сессия уже не возвращается:
    отданное после переключения в множество не пишется."""
    await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551015")
    r1 = (await api.get("/shop/feed", headers=_auth(uid), params={"limit": 5})).json()
    first = [it["id"] for it in r1["items"]]
    cur = _decode(r1["next_cursor"])
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await r.delete(f"shop:feed:served:{uid}:main:{cur['n']}")
        r2 = (
            await api.get(
                "/shop/feed", headers=_auth(uid), params={"limit": 5, "cursor": r1["next_cursor"]}
            )
        ).json()
        assert not set(first) & {it["id"] for it in r2["items"]}
        nxt = _decode(r2["next_cursor"])
        assert nxt["m"] == "k" and nxt["n"] == cur["n"]
        r3 = (
            await api.get(
                "/shop/feed", headers=_auth(uid), params={"limit": 5, "cursor": r2["next_cursor"]}
            )
        ).json()
        assert _decode(r3["next_cursor"])["m"] == "k"
        assert await r.exists(f"shop:feed:served:{uid}:main:{cur['n']}") == 0
    finally:
        await r.aclose()


# ── Курсор: совместимость и мусор ────────────────────────────────────────────────────────────


async def test_old_backend_cursor_continues_as_keyset(api: httpx.AsyncClient, sm: SM) -> None:
    """Выкат посреди сессии: у клиента на руках курсор старого бэка (a/t/s/i/x, без `n`). Он
    читается, страница отдаётся, а сессия дальше идёт keyset'ом — множества у неё нет."""
    await _catalogue(sm, stores=2, per_store=12)
    uid = await _user(sm, "+79995551021")
    r1 = (await api.get("/shop/feed", headers=_auth(uid), params={"limit": 5})).json()
    old = {k: v for k, v in _decode(r1["next_cursor"]).items() if k in ("a", "t", "s", "i", "x")}
    resp = await api.get(
        "/shop/feed", headers=_auth(uid), params={"limit": 5, "cursor": _encode(old)}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 5
    nxt = _decode(body["next_cursor"])
    assert nxt["m"] == "k" and "n" not in nxt


def _bad_session_fields() -> Iterator[dict[str, Any]]:
    yield {"n": "../../etc"}
    yield {"n": "ABCDEF12"}  # только строчный hex
    yield {"n": "abc"}  # короче 8
    yield {"n": "a" * 33}
    yield {"n": 12345678}
    yield {"m": "x"}
    yield {"m": 1}
    yield {"n": "abcdef12", "p": 0}
    yield {"n": "abcdef12", "p": -1}
    yield {"n": "abcdef12", "p": "1"}
    yield {"n": "abcdef12", "p": True}
    yield {"n": "abcdef12", "p": 1.5}
    yield {"n": "abcdef12", "p": 10_001}


async def test_forged_session_fields_in_cursor_are_422(api: httpx.AsyncClient, sm: SM) -> None:
    """`n` уходит в имя ключа Valkey, а приходит от клиента: только строчный hex 8–32 знака.
    `m` — только "k", `p` — целое 1…10 000 (оно становится скором ZSET). Остальное — 422
    `bad_cursor`, до Valkey и SQL ничего не доезжает."""
    await _catalogue(sm, stores=1, per_store=3)
    uid = await _user(sm, "+79995551022")
    base = {"a": datetime.now(UTC).isoformat(), "t": 0, "s": 1.0, "i": 1}
    for extra in _bad_session_fields():
        resp = await api.get(
            "/shop/feed", headers=_auth(uid), params={"cursor": _encode({**base, **extra})}
        )
        assert resp.status_code == 422, (extra, resp.text)
        assert resp.json()["error"] == "bad_cursor"
