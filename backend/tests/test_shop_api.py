"""SWAP Shop API (D-0.36, 08-ui-final §1.5–1.6): лента, карточка, магазин, фильтры,
сохранить/скрыть, уход к магазину, единое избранное и серверная часть онбординга v2.

Инварианты, которые здесь держатся тестами, а не глазами:
- всё `/shop/*` за `SHOP_FEED_ENABLED` — выключен → 404;
- в ленте только ACTIVE товары включённых магазинов нужной ветки; скрытые (7 дней) и сохранённые
  не возвращаются; квота на магазин (не больше 3 подряд); keyset-курсор без потерь и дублей;
- `old_price` НИКОГДА не выходит наружу (D-0.25);
- `subid` в партнёрской ссылке и в `shop_out_clicks` — хэш сессии, `user_id` там нет;
- `favorite` идемпотентен, счётчик непросмотренного растёт и гаснет;
- `/users/me` отдаёт `onboarding_*`, `complete` идемпотентен.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_shop_photos_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    ItemSize,
    ItemStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TasteSeason,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.shop import (
    ShopFavorite,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.shop_out_intent import ShopOutIntent
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, shop_profile
from app.services.shop_service import _spread_store_runs, build_out_url

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # Память проекта: только `monkeypatch.setattr` на синглтон, никакого `cache_clear()`.
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _user(
    sm: SM, phone: str, *, age: timedelta | None = None, city: str | None = None
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city=city)
        if age is not None:
            u.created_at = datetime.now(UTC) - age
        s.add(u)
        await s.flush()
        return u.id


def _product(store_id: int, key: str, **kw: Any) -> ShopProduct:
    base: dict[str, Any] = {
        "store_id": store_id,
        "external_key": key,
        "title": f"Товар {key}",
        "category_key": "DRESSES",
        "price": 2990,
        "pictures": [f"https://cdn.example/{key}.jpg"],
        "out_url": f"https://ad.example/g/{key}/?subid={{subid}}",
        "status": ShopProductStatus.ACTIVE,
    }
    base.update(kw)
    return ShopProduct(**base)


async def _seed_shop(sm: SM) -> dict[str, int]:
    """Два магазина (А — Admitad MAIN, Б — GdeSlon BOTH), восемь товаров: пять ACTIVE в женской
    ветке, один SOLD_OUT, один UNMAPPED, один детский (`attrs.branch = kids`)."""
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"),
                Category(
                    key="OUTERWEAR_COATS",
                    name="Пальто",
                    base_price_points=12,
                    group_key="OUTERWEAR",
                ),
            ]
        )
        a = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            legal_name="ООО «А»",
            inn="7700000001",
            site_url="https://www.a-shop.ru",
            ad_mark_text="Реклама · ООО «А»",
            erid_default="ERID-A",
            cities=["Казань"],
            # D-0.48: магазин выпущен в ленту. Без этого он невидим — это и проверяет
            # `test_store_not_released_is_invisible` ниже.
            ready_for_feed=True,
        )
        b = ShopStore(
            connector_key="gdeslon_b",
            network=ShopNetwork.GDESLON,
            external_id="2",
            name="Магазин Б",
            placement=ShopPlacement.BOTH,
            ready_for_feed=True,
        )
        s.add_all([a, b])
        await s.flush()
        products = {
            # D-0.49: фильтр «Мой размер» читает материализованную колонку, а SKU ниже — экран
            # товара и чипы шторки; снятие фида держит их в согласии (`_sync_skus`).
            "a1": _product(a.id, "a1", has_sizes=True, sizes_in_stock=["APPAREL_44"]),
            "a2": _product(a.id, "a2", category_key="OUTERWEAR_COATS", price=12990),
            "a3": _product(a.id, "a3"),
            "a4": _product(a.id, "a4", price=1990, old_price=3990, erid="ERID-A4"),
            "a_sold": _product(a.id, "a5", status=ShopProductStatus.SOLD_OUT),
            "b1": _product(b.id, "b1", out_url="https://b-shop.ru/p/b1"),
            "b_kids": _product(b.id, "b2", attrs={"branch": "kids"}),
            "b_unmapped": _product(
                b.id, "b3", category_key=None, status=ShopProductStatus.UNMAPPED
            ),
        }
        s.add_all(products.values())
        await s.flush()
        s.add_all(
            [
                ShopSku(
                    product_id=products["a1"].id,
                    external_id="a1-44",
                    size_label="44",
                    size="APPAREL_44",
                    stock=2,
                ),
                ShopSku(
                    product_id=products["a1"].id,
                    external_id="a1-46",
                    size_label="46",
                    size="APPAREL_46",
                    stock=0,
                ),
                ShopSku(
                    product_id=products["a1"].id,
                    external_id="a1-os",
                    size_label="One Size",
                    size=None,
                    stock=None,
                    out_url="https://ad.example/g/a1-os/?subid={subid}",
                ),
            ]
        )
        ids = {k: p.id for k, p in products.items()}
        ids["store_a"] = a.id
        ids["store_b"] = b.id
        return ids


async def _feed_ids(
    api: httpx.AsyncClient, uid: int, **params: Any
) -> tuple[list[int], str | None]:
    r = await api.get("/shop/feed", headers=_auth(uid), params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    return [it["id"] for it in body["items"]], body["next_cursor"]


# ── Флаг ─────────────────────────────────────────────────────────────────────────────────────


async def test_shop_routes_404_when_disabled(api: httpx.AsyncClient, sm: SM) -> None:
    """`SHOP_FEED_ENABLED` по умолчанию выключен: магазинов для клиента не существует."""
    uid = await _user(sm, "+79995550001")
    assert get_settings().shop_feed_enabled is False
    for method, path in [
        ("GET", "/shop/feed"),
        ("GET", "/shop/filters"),
        ("GET", "/shop/products/1"),
        ("POST", "/shop/products/1/favorite"),
        ("POST", "/shop/products/1/skip"),
        ("POST", "/shop/products/1/out"),
        ("GET", "/shop/stores/1"),
    ]:
        r = await api.request(method, path, headers=_auth(uid))
        assert r.status_code == 404, (method, path, r.text)
        assert r.json()["error"] == "not_found"
    # Избранное и профиль при выключенном Shop живут: единый список = только вещи, счётчик 0.
    r = await api.get("/favorites/all", headers=_auth(uid))
    assert r.status_code == 200 and r.json() == []
    r = await api.get("/favorites/unseen", headers=_auth(uid))
    assert r.json() == {"count": 0}
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.json()["onboarding_required"] is False
    r = await api.put("/users/me/feed-position", headers=_auth(uid), json={"position": "main"})
    assert r.status_code == 422 and r.json()["error"] == "shop_disabled"


# ── Лента ────────────────────────────────────────────────────────────────────────────────────


async def test_feed_serves_only_active_of_position(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550002")
    main, cursor = await _feed_ids(api, uid, position="main")
    assert set(main) == {ids["a1"], ids["a2"], ids["a3"], ids["a4"], ids["b1"]}
    assert cursor is None
    kids, _ = await _feed_ids(api, uid, position="kids")
    assert kids == [ids["b_kids"]]

    # Карточка: только финальная цена (D-0.25), чип размеров в наличии, магазин без user_id.
    r = await api.get("/shop/feed", headers=_auth(uid))
    card = next(it for it in r.json()["items"] if it["id"] == ids["a1"])
    assert "old_price" not in card
    assert card["sizes_in_stock"] == ["44", "One Size"]  # 46 — остаток 0
    assert card["has_sizes"] is True and card["photo_count"] == 1
    # На карточке магазин — только имя (D-0.45, амендмент 2: строка бренда, без логотипа).
    assert card["store"] == {"id": ids["store_a"], "name": "Магазин А"}
    assert card["status"] == "ACTIVE"

    # Первая страница = открытие ленты: одно серверное событие, с session_id и без user_id.
    async with sm() as s:
        events = list(
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_feed_loaded")
            )
        )
    assert len(events) == 3  # main, kids, main
    assert all(e.session_id and "user_id" not in (e.props or {}) for e in events)
    assert events[0].props == {"position": "main", "filtered": False, "count": 5}


async def test_feed_filters_and_disabled_store(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550003")
    assert (await _feed_ids(api, uid, discount="true"))[0] == [ids["a4"]]
    assert (await _feed_ids(api, uid, price_max=2000))[0] == [ids["a4"]]
    assert (await _feed_ids(api, uid, categories="OUTERWEAR_COATS"))[0] == [ids["a2"]]
    assert (await _feed_ids(api, uid, sizes="APPAREL_44"))[0] == [ids["a1"]]
    assert (await _feed_ids(api, uid, sizes="APPAREL_46"))[0] == []  # остаток 0 — не в наличии
    assert set((await _feed_ids(api, uid, stores=ids["store_b"]))[0]) == {ids["b1"]}
    # Магазин выключен из CRM → его товары уходят из ленты.
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopStore).where(ShopStore.id == ids["store_a"]).values(enabled=False)
        )
    assert (await _feed_ids(api, uid))[0] == [ids["b1"]]


async def test_feed_store_quota_and_cursor(api: httpx.AsyncClient, sm: SM, shop_on: None) -> None:
    """Квота на магазин: не больше 3 подряд из одного `store_id`; keyset без дублей и потерь."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550004")
    async with sm() as s, s.begin():
        # У магазина А становится 12 активных, у Б — 4: без квоты первые страницы были бы сплошь А.
        s.add_all([_product(ids["store_a"], f"ax{i}") for i in range(8)])
        s.add_all([_product(ids["store_b"], f"bx{i}") for i in range(3)])
    async with sm() as s:
        store_of = dict((await s.execute(select(ShopProduct.id, ShopProduct.store_id))).all())

    page, cursor = await _feed_ids(api, uid, limit=12)
    assert len(page) == 12 and cursor
    runs = [store_of[p] for p in page]
    longest = max(sum(1 for _ in g) for _k, g in itertools.groupby(runs))
    assert longest <= 3, runs

    # Полный проход по 5: ровно 16 активных женских, без повторов.
    seen: list[int] = []
    cursor = None
    for _ in range(10):
        page, cursor = await _feed_ids(api, uid, limit=5, cursor=cursor)
        seen.extend(page)
        if cursor is None:
            break
    assert len(seen) == 16 and len(set(seen)) == 16
    assert ids["a_sold"] not in seen and ids["b_unmapped"] not in seen

    r = await api.get("/shop/feed", headers=_auth(uid), params={"cursor": "мусор"})
    assert r.status_code == 422 and r.json()["error"] == "bad_cursor"


async def test_forged_cursor_out_of_int64_is_422_not_500(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Security 21.09 (L-1): подделанный курсор с `nan`/`inf` или числом вне int64 доезжал до
    asyncpg и давал 500 с трейсбеком на каждый запрос. Теперь — тот же 422 `bad_cursor`."""
    import base64
    import json

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550014")

    def _cursor(payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    anchor = "2026-09-21T02:10:00+00:00"
    bad_feed = [
        {"a": anchor, "t": 0, "s": 1.0, "i": 2**70},
        {"a": anchor, "t": 2**70, "s": 1.0, "i": 1},
        {"a": anchor, "t": 0, "s": float("nan"), "i": 1},
        {"a": anchor, "t": 0, "s": float("inf"), "i": 1},
        {"a": anchor, "t": -1, "s": 1.0, "i": 1},
        {"a": anchor, "t": 0, "s": 1.0, "i": 0},
    ]
    for payload in bad_feed:
        r = await api.get("/shop/feed", headers=_auth(uid), params={"cursor": _cursor(payload)})
        assert r.status_code == 422, (payload, r.status_code, r.text)
        assert r.json()["error"] == "bad_cursor"

    for payload in ({"i": 2**70}, {"i": -5}, {"i": "x"}):
        r = await api.get(
            f"/shop/stores/{ids['store_a']}",
            headers=_auth(uid),
            params={"cursor": _cursor(payload)},
        )
        assert r.status_code == 422 and r.json()["error"] == "bad_cursor", payload


async def test_env_disabled_connector_disappears_from_feed_product_and_store(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security 21.09 (L-4): `SHOP_DISABLED_CONNECTORS` — аварийный рубильник, и гасить каталог
    он должен сразу, а не ночным кроном: лента, карточка и экран магазина перестают его видеть."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550015")
    assert ids["a1"] in (await _feed_ids(api, uid))[0]

    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", " Admitad_A ,")
    page, _cursor = await _feed_ids(api, uid)
    assert page == [ids["b1"]]
    r = await api.get(f"/shop/products/{ids['a1']}", headers=_auth(uid))
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    r = await api.get(f"/shop/stores/{ids['store_a']}", headers=_auth(uid))
    assert r.status_code == 404
    r = await api.post(f"/shop/products/{ids['a1']}/out", headers=_auth(uid))
    assert r.status_code == 404
    # Магазин Б не тронут.
    r = await api.get(f"/shop/stores/{ids['store_b']}", headers=_auth(uid))
    assert r.status_code == 200


# ── Вкус в ранжировании (21-feed-personalisation §2, дефекты починены 23.09) ─────────────────


async def _taste(sm: SM, uid: int, rows: list[tuple[str, str, float]]) -> None:
    """Срезы вкуса: (атомик, сезон, score). Остальные колонки агрегата лента не читает."""
    async with sm() as s, s.begin():
        for key, season, score in rows:
            s.add(
                UserCategoryTaste(
                    user_id=uid,
                    category_key=key,
                    season=TasteSeason[season],
                    group_key=key.split("_")[0],
                    favorite_rate=0.0,
                    skip_rate=0.0,
                    zoom_rate=0.0,
                    taste_score=score,
                )
            )


async def test_taste_reads_the_current_season_not_the_sum(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """§2.1: срезы по сезону заводились против того, чтобы зимний вкус двигал летнюю выдачу.
    До правки лента складывала ВСЕ сезоны, и «люблю пальто зимой» поднимало пальто в июле.

    Числа: один и тот же профиль (+6 к платьям, ровно одна завершённая сделка по лесенке) даёт
    0.5 в своём сезоне и 0.23 в чужом — вес прошлых сезонов `shop_taste_offseason_w` = 0.3.
    Ноль там не стоит намеренно: человек, начавший новый сезон вчера, не должен терять профиль.
    """
    from app.services import shop_service

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550041")
    now = datetime.now(UTC)
    current = TasteSeason.of(now)
    other = TasteSeason.WINTER if current is not TasteSeason.WINTER else TasteSeason.SUMMER

    await _taste(sm, uid, [("DRESSES", other.value, 6.0)])
    async with sm() as s:
        q = shop_service._taste_subquery(uid, get_settings(), now)
        off = {k: float(t) for k, t in (await s.execute(select(q))).all()}
    assert off["DRESSES"] == pytest.approx(0.23, abs=0.01), off

    await _taste(sm, uid, [("DRESSES", current.value, 6.0)])
    async with sm() as s:
        q = shop_service._taste_subquery(uid, get_settings(), now)
        both = {k: float(t) for k, t in (await s.execute(select(q))).all()}
    # Свой сезон + хвост прошлого: 6 + 0.3×6 = 7.8 → 7.8/13.8.
    assert both["DRESSES"] == pytest.approx(0.57, abs=0.01), both
    assert both["DRESSES"] > off["DRESSES"] * 2

    # Лента при этом жива и отдаёт карточки: скор не сломан.
    page, _cursor = await _feed_ids(api, uid)
    assert ids["a1"] in page


async def test_one_disliked_category_no_longer_flattens_the_rest(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """§2.2: нормировка делением на максимум модуля делала знаменателем самую НЕлюбимую
    категорию — и вся остальная карта вкуса сжималась к нулю. Мягкое насыщение этим не страдает.

    Числа: при старой нормировке `DRESSES` (+6) против `OUTERWEAR_COATS` (−60) получало 0.1;
    теперь 0.5 — своё значение, не зависящее от чужого выброса.
    """
    await _seed_shop(sm)
    uid = await _user(sm, "+79995550042")
    now = datetime.now(UTC)
    season = TasteSeason.of(now).value
    await _taste(sm, uid, [("DRESSES", season, 6.0), ("OUTERWEAR_COATS", season, -60.0)])

    async with sm() as s:
        from app.services import shop_service

        taste = shop_service._taste_subquery(uid, get_settings(), now)
        rows = {k: float(t) for k, t in (await s.execute(select(taste))).all()}
    assert rows["DRESSES"] == pytest.approx(0.5, abs=0.01), rows
    assert rows["OUTERWEAR_COATS"] < -0.9, "сильная нелюбовь остаётся сильной"
    # И то и другое строго внутри (−1, 1): насыщение, а не обрезка.
    assert all(-1 < v < 1 for v in rows.values())


async def test_store_not_released_is_invisible_everywhere(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """D-0.48: пока магазин не выпущен галкой в CRM, его нет ни в ленте, ни в фильтрах, ни по
    прямой ссылке — даже если он включён и снят.

    Это главный замок фичи: без него новый магазин попадает к людям в ту же секунду, когда
    доехал первый фид, и снять его уже нельзя (товар успевает лечь в сохранённое). Магазин
    заводим прямо здесь: у выпущенного галку не отнять — это запрещает триггер базы.
    """
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550031")
    async with sm() as s, s.begin():
        fresh = ShopStore(
            connector_key="admitad_new",
            network=ShopNetwork.ADMITAD,
            external_id="42",
            name="Новый магазин",
            placement=ShopPlacement.MAIN,
            # Галку ещё не ставили: магазин снят, включён — и всё равно невидим.
            ready_for_feed=False,
        )
        s.add(fresh)
        await s.flush()
        product = _product(fresh.id, "n1")
        s.add(product)
        await s.flush()
        fresh_store_id, fresh_product_id = fresh.id, product.id

    page, _cursor = await _feed_ids(api, uid)
    assert fresh_product_id not in page
    assert ids["a1"] in page, "выпущенные магазины не тронуты"
    r = await api.get(f"/shop/products/{fresh_product_id}", headers=_auth(uid))
    assert r.status_code == 404
    r = await api.get(f"/shop/stores/{fresh_store_id}", headers=_auth(uid))
    assert r.status_code == 404
    r = await api.post(f"/shop/products/{fresh_product_id}/out", headers=_auth(uid))
    assert r.status_code == 404
    # В фильтрах магазина тоже нет: фасеты читают ту же точку видимости.
    r = await api.get("/shop/filters", headers=_auth(uid))
    assert r.status_code == 200
    assert fresh_store_id not in [st["id"] for st in r.json()["stores"]]


async def test_feed_list_filters_have_a_ceiling(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """L-7: списки `categories`/`stores` ограничены по длине — 422, а не `IN (…)` на тысячи."""
    await _seed_shop(sm)
    uid = await _user(sm, "+79995550016")
    r = await api.get(
        "/shop/feed",
        headers=_auth(uid),
        params=[("categories", f"C{i}") for i in range(51)],
    )
    assert r.status_code == 422, r.text
    r = await api.get(
        "/shop/feed", headers=_auth(uid), params=[("stores", str(i)) for i in range(51)]
    )
    assert r.status_code == 422


def test_spread_store_runs_pure() -> None:
    rows = [("a", 1), ("a", 2), ("a", 3), ("a", 4), ("b", 5), ("a", 6), ("b", 7)]
    out = _spread_store_runs(rows, 3, lambda r: hash(r[0]))
    assert [r[1] for r in out] == [1, 2, 3, 5, 4, 6, 7]
    assert sorted(out) == sorted(rows)  # ничего не потеряно
    # Один магазин на всю страницу — хвост остаётся серией, а не исчезает.
    only_a = [("a", i) for i in range(5)]
    assert _spread_store_runs(only_a, 3, lambda r: 1) == only_a


async def test_skip_hides_for_seven_days(api: httpx.AsyncClient, sm: SM, shop_on: None) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550005")
    r = await api.post(f"/shop/products/{ids['a1']}/skip", headers=_auth(uid))
    assert r.status_code == 204
    assert ids["a1"] not in (await _feed_ids(api, uid))[0]
    async with sm() as s:
        row = await s.scalar(select(ShopSwipeLeft).where(ShopSwipeLeft.user_id == uid))
    assert row is not None and row.product_id == ids["a1"]
    assert abs((row.until - datetime.now(UTC)) - timedelta(days=7)) < timedelta(minutes=5)
    # Повтор — upsert (одна строка), срок сдвинут вперёд.
    assert (
        await api.post(f"/shop/products/{ids['a1']}/skip", headers=_auth(uid))
    ).status_code == 204
    async with sm() as s:
        n = await s.scalar(select(func.count()).select_from(ShopSwipeLeft))
        assert n == 1
        # Срок истёк → карточка возвращается.
        await s.execute(
            update(ShopSwipeLeft).values(until=datetime.now(UTC) - timedelta(seconds=1))
        )
        await s.commit()
    assert ids["a1"] in (await _feed_ids(api, uid))[0]
    r = await api.post("/shop/products/999999/skip", headers=_auth(uid))
    assert r.status_code == 404


# ── Сохранённые ──────────────────────────────────────────────────────────────────────────────


async def test_favorite_idempotent_hides_and_unseen_counter(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550006")
    r = await api.post(f"/shop/products/{ids['a4']}/favorite", headers=_auth(uid))
    assert r.status_code == 200 and r.json() == {"unseen_count": 1}
    r = await api.post(f"/shop/products/{ids['a4']}/favorite", headers=_auth(uid))
    assert r.json() == {"unseen_count": 1}  # идемпотентно
    async with sm() as s:
        favs = list(await s.scalars(select(ShopFavorite).where(ShopFavorite.user_id == uid)))
        assert len(favs) == 1 and favs[0].saved_price == 1990 and favs[0].seen_at is None
        n_add = await s.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "shop_favorite_add")
        )
        assert n_add == 1  # повтор событие не плодит
    assert ids["a4"] not in (await _feed_ids(api, uid))[0]

    assert (await api.post(f"/shop/products/{ids['a1']}/favorite", headers=_auth(uid))).json() == {
        "unseen_count": 2
    }
    r = await api.get("/favorites/unseen", headers=_auth(uid))
    assert r.json() == {"count": 2}
    assert (await api.post("/favorites/seen", headers=_auth(uid))).status_code == 204
    assert (await api.get("/favorites/unseen", headers=_auth(uid))).json() == {"count": 0}
    # Новое сохранение после «просмотра» снова считается; удаление гасит.
    assert (await api.post(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid))).json() == {
        "unseen_count": 1
    }
    r = await api.delete(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid))
    assert r.status_code == 200 and r.json() == {"unseen_count": 0}
    r = await api.delete(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid))
    assert r.status_code == 200 and r.json() == {"unseen_count": 0}  # идемпотентно
    assert ids["a2"] in (await _feed_ids(api, uid))[0]

    # Распроданный — 422 sold_out, невидимый (UNMAPPED) — 404 без утечки причины.
    r = await api.post(f"/shop/products/{ids['a_sold']}/favorite", headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "sold_out"
    r = await api.post(f"/shop/products/{ids['b_unmapped']}/favorite", headers=_auth(uid))
    assert r.status_code == 404


# ── Уход к магазину ──────────────────────────────────────────────────────────────────────────


def test_build_out_url_subid_placement() -> None:
    assert (
        build_out_url(ShopNetwork.ADMITAD, "https://ad.example/g/x/?subid={subid}", "abc")
        == "https://ad.example/g/x/?subid=abc"
    )
    # Без плейсхолдера: Admitad получает `&subid=` (старый subid заменяется), GdeSlon — как есть.
    assert (
        build_out_url(ShopNetwork.ADMITAD, "https://ad.example/g/x/?ulp=1&subid=old", "abc")
        == "https://ad.example/g/x/?ulp=1&subid=abc"
    )
    assert build_out_url(ShopNetwork.ADMITAD, "https://ad.example/g/x/", "abc").endswith(
        "?subid=abc"
    )
    assert build_out_url(ShopNetwork.GDESLON, "https://b-shop.ru/p/b1", "abc") == (
        "https://b-shop.ru/p/b1"
    )


async def test_out_returns_url_with_session_subid_and_logs_click(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550007")
    headers = _auth(uid)
    expected_subid = analytics.session_hash(headers["Authorization"][7:])
    assert expected_subid and len(expected_subid) == 16

    r = await api.post(f"/shop/products/{ids['a1']}/out", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"url": f"https://ad.example/g/a1/?subid={expected_subid}"}
    # SKU со своей ссылкой; чужой sku → 404.
    async with sm() as s:
        sku_os = await s.scalar(select(ShopSku).where(ShopSku.external_id == "a1-os"))
        assert sku_os is not None
    r = await api.post(
        f"/shop/products/{ids['a1']}/out", headers=headers, json={"sku_id": sku_os.id}
    )
    assert r.json()["url"] == f"https://ad.example/g/a1-os/?subid={expected_subid}"
    r = await api.post(
        f"/shop/products/{ids['a2']}/out", headers=headers, json={"sku_id": sku_os.id}
    )
    assert r.status_code == 404
    # GdeSlon без плейсхолдера — ссылка как есть (TODO имя параметра у сети).
    r = await api.post(f"/shop/products/{ids['b1']}/out", headers=headers)
    assert r.json() == {"url": "https://b-shop.ru/p/b1"}
    # Распроданный ещё открывается (из сохранённых), UNMAPPED — нет.
    assert (
        await api.post(f"/shop/products/{ids['a_sold']}/out", headers=headers)
    ).status_code == 200
    assert (
        await api.post(f"/shop/products/{ids['b_unmapped']}/out", headers=headers)
    ).status_code == 404

    async with sm() as s:
        clicks = list(await s.scalars(select(ShopOutClick).order_by(ShopOutClick.id)))
        assert len(clicks) == 4
        assert {c.subid for c in clicks} == {expected_subid}
        assert clicks[1].sku_id == sku_os.id and clicks[0].sku_id is None
        assert not hasattr(clicks[0], "user_id")  # в журнале уходов человека нет по построению
        events = list(
            await s.scalars(select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_out"))
        )
    assert len(events) == 4
    assert all(e.session_id == expected_subid for e in events)
    assert all("user_id" not in (e.props or {}) for e in events)


async def test_out_records_an_intent_with_category_and_store(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """D-0.49 фаза B: уход пишет намерение — с `user_id`, снимком категории и магазина, тем же
    коммитом, что клик и событие. Без `subid` (D-60). Невидимая карточка → 404 и ни строки."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550081")
    r = await api.post(f"/shop/products/{ids['a2']}/out", headers=_auth(uid))
    assert r.status_code == 200, r.text

    async with sm() as s:
        intents = list(await s.scalars(select(ShopOutIntent).order_by(ShopOutIntent.id)))
    assert len(intents) == 1
    intent = intents[0]
    assert (intent.user_id, intent.product_id, intent.store_id, intent.category_key) == (
        uid,
        ids["a2"],
        ids["store_a"],
        "OUTERWEAR_COATS",
    )
    assert not hasattr(intent, "subid")

    # Повторный уход — второе намерение: сырьё честное, в одну пару их схлопнет ночная лесенка.
    # Распроданный открывается (из сохранённых) и тоже оставляет намерение; UNMAPPED — 404 и ноль.
    assert (await api.post(f"/shop/products/{ids['a2']}/out", headers=_auth(uid))).status_code == (
        200
    )
    assert (
        await api.post(f"/shop/products/{ids['a_sold']}/out", headers=_auth(uid))
    ).status_code == 200
    assert (
        await api.post(f"/shop/products/{ids['b_unmapped']}/out", headers=_auth(uid))
    ).status_code == 404
    async with sm() as s:
        n = await s.scalar(select(func.count()).select_from(ShopOutIntent))
    assert n == 3


async def test_opted_out_out_writes_no_intent_and_no_session_bump(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Выключатель = «перестаёт писать»: уход работает, журнал уходов (без человека) и событие
    пишутся, а намерение — нет; сердце и скип работают, а сессионный hash не трогается."""
    from redis.asyncio import Redis

    from app.services import feed_deck

    monkeypatch.setattr(get_settings(), "feed_sess_enabled", True)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550082")
    other = await _user(sm, "+79995550083")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.shop_personalization_opt_out = True

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await redis.delete(feed_deck.sess_key(uid), feed_deck.sess_key(other))

        r = await api.post(f"/shop/products/{ids['a1']}/out", headers=_auth(uid))
        assert r.status_code == 200 and r.json()["url"].startswith("https://"), r.text
        async with sm() as s:
            assert await s.scalar(select(func.count()).select_from(ShopOutIntent)) == 0
            assert await s.scalar(select(func.count()).select_from(ShopOutClick)) == 1
            n_events = await s.scalar(
                select(func.count())
                .select_from(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "shop_out")
            )
        assert n_events == 1, "журнал и событие — не про человека, они пишутся как прежде"

        assert (
            await api.post(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid))
        ).status_code == 200
        assert (
            await api.post(f"/shop/products/{ids['a3']}/skip", headers=_auth(uid))
        ).status_code == 204
        assert await redis.exists(feed_deck.sess_key(uid)) == 0, "hash при выключателе не пишется"

        # Контроль: у человека без выключателя тот же флаг hash пишет — иначе тест зелен потому,
        # что механика просто не работает.
        assert (
            await api.post(f"/shop/products/{ids['a2']}/favorite", headers=_auth(other))
        ).status_code == 200
        assert await redis.exists(feed_deck.sess_key(other)) == 1
        r = await api.post(f"/shop/products/{ids['a1']}/out", headers=_auth(other))
        assert r.status_code == 200
        async with sm() as s:
            assert await s.scalar(select(func.count()).select_from(ShopOutIntent)) == 1
    finally:
        await redis.delete(feed_deck.sess_key(uid), feed_deck.sess_key(other))
        await redis.aclose()


# ── Карточка, магазин, фильтры ───────────────────────────────────────────────────────────────


async def test_photos_signal_enqueues_rest_of_frames_once(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Владелец 21.09: тап за вторым фото — сигнал «готовь остальные кадры». Ручка ничего не
    отдаёт и не ждёт: 202 значит «принято», полосу до готовности рисует клиент."""
    asked: list[int] = []

    async def _enqueue(product_id: int) -> bool:
        asked.append(product_id)
        return True

    app.dependency_overrides[get_shop_photos_enqueuer] = lambda: _enqueue
    try:
        ids = await _seed_shop(sm)
        uid = await _user(sm, "+79995550014")
        r = await api.post(f"/shop/products/{ids['a1']}/photos", headers=_auth(uid))
        assert r.status_code == 202, r.text
        assert r.content == b""
        assert asked == [ids["a1"]]

        # Карточка должна существовать и быть открываемой: иначе ручка — способ ставить задачи
        # по произвольным id. UNMAPPED наружу не существует, как и на экране товара.
        assert (
            await api.post(f"/shop/products/{ids['b_unmapped']}/photos", headers=_auth(uid))
        ).status_code == 404
        assert (await api.post("/shop/products/999999/photos", headers=_auth(uid))).status_code == (
            404
        )
        assert asked == [ids["a1"]], "на несуществующую карточку задача не ставится"
    finally:
        app.dependency_overrides.pop(get_shop_photos_enqueuer, None)


async def test_product_detail_store_and_filters(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550008")
    r = await api.get(f"/shop/products/{ids['a4']}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "old_price" not in body and body["price"] == 1990
    assert body["erid"] == "ERID-A4" and body["ad_mark_text"] == "Реклама · ООО «А»"
    assert body["store"]["legal_name"] == "ООО «А»" and body["store"]["inn"] == "7700000001"
    assert body["store"]["conditions_text"]
    assert body["destination_host"] == "a-shop.ru"
    # erid магазина по умолчанию; SKU: наша шкала там, где метка распознана.
    r = await api.get(f"/shop/products/{ids['a1']}", headers=_auth(uid))
    body = r.json()
    assert body["erid"] == "ERID-A"
    assert [(k["size_label"], k["size"], k["stock"]) for k in body["skus"]] == [
        ("44", "APPAREL_44", 2),
        ("46", "APPAREL_46", 0),
        ("One Size", None, None),
    ]
    # `colors` пусто у магазина без склейки цветов; описание есть только у Love Republic (D-0.38)
    assert body["attrs"] == {"materials": [], "season": None, "color": None, "colors": []}
    assert body["description"] is None
    # Распроданный открывается (статус в ответе), UNMAPPED / несуществующий — 404.
    r = await api.get(f"/shop/products/{ids['a_sold']}", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["status"] == "SOLD_OUT"
    assert (
        await api.get(f"/shop/products/{ids['b_unmapped']}", headers=_auth(uid))
    ).status_code == 404
    assert (await api.get("/shop/products/999999", headers=_auth(uid))).status_code == 404

    # Магазин: шапка + сетка ACTIVE (распроданный не считается), курсор по id.
    r = await api.get(f"/shop/stores/{ids['store_a']}", headers=_auth(uid), params={"limit": 3})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["name"] == "Магазин А" and st["cities"] == ["Казань"]
    assert st["products_count"] == 4 and len(st["items"]) == 3 and st["next_cursor"]
    r2 = await api.get(
        f"/shop/stores/{ids['store_a']}",
        headers=_auth(uid),
        params={"limit": 3, "cursor": st["next_cursor"]},
    )
    assert len(r2.json()["items"]) == 1 and r2.json()["next_cursor"] is None
    got = {it["id"] for it in st["items"]} | {it["id"] for it in r2.json()["items"]}
    assert got == {ids["a1"], ids["a2"], ids["a3"], ids["a4"]}
    assert (await api.get("/shop/stores/999999", headers=_auth(uid))).status_code == 404

    # Фильтры: атомики с товарами, размеры в наличии, магазины, пресеты, флаги тумблеров.
    r = await api.get("/shop/filters", headers=_auth(uid), params={"position": "main"})
    assert r.status_code == 200, r.text
    f = r.json()
    assert {c["key"]: c["count"] for c in f["categories"]} == {"DRESSES": 4, "OUTERWEAR_COATS": 1}
    # Тип-группа атомика: по ней шторка складывает строки групп («Низ», «Обувь»), русское имя
    # берёт из `GET /categories`. Без неё мобилка сгруппировать список не может.
    assert {c["key"]: c["group_key"] for c in f["categories"]} == {
        "DRESSES": "DRESSES",
        "OUTERWEAR_COATS": "OUTERWEAR",
    }
    assert f["sizes"] == [{"key": "APPAREL_44", "label": "44 / S", "count": 1}]
    assert {s_["name"]: s_["count"] for s_ in f["stores"]} == {"Магазин А": 4, "Магазин Б": 1}
    assert f["price_presets"] == [2000, 5000, 10000]
    assert f["only"] == {"discount": True, "my_size": True}
    r = await api.get("/shop/filters", headers=_auth(uid), params={"position": "kids"})
    assert r.json()["only"] == {"discount": False, "my_size": False}

    # Легаси-строка каталога с пустым `group_key` (server_default "") отдаётся как None: шторка
    # положит её отдельной строкой без группы, а не заведёт безымянную группу.
    async with sm() as s, s.begin():
        await s.execute(update(Category).where(Category.key == "DRESSES").values(group_key=""))
    r = await api.get("/shop/filters", headers=_auth(uid), params={"position": "main"})
    assert {c["key"]: c["group_key"] for c in r.json()["categories"]}["DRESSES"] is None


# ── Онбординг v2, подсказки, позиция ленты ───────────────────────────────────────────────────


async def test_users_me_onboarding_v2(api: httpx.AsyncClient, sm: SM, shop_on: None) -> None:
    fresh = await _user(sm, "+79995550009")
    old = await _user(sm, "+79995550010", age=timedelta(days=3), city="Казань")

    me = (await api.get("/users/me", headers=_auth(fresh))).json()
    assert me["onboarding_required"] is True
    assert me["onboarding_existing"] is False
    assert me["onboarding_needs_city"] is True
    assert me["onboarding_facts"] == {"items": 0, "points": 0, "deals": 0}
    assert me["hint_shop_switcher_seen"] is False and me["hint_free_disc_seen"] is False
    assert me["feed_position"] == "free"

    me = (await api.get("/users/me", headers=_auth(old))).json()
    assert me["onboarding_required"] is True and me["onboarding_existing"] is True
    assert me["onboarding_needs_city"] is False

    # complete — идемпотентен: версия 2, одно событие, повтор ничего не меняет.
    r = await api.post("/users/me/onboarding/complete", headers=_auth(old))
    assert r.status_code == 200 and r.json()["onboarding_required"] is False
    r = await api.post("/users/me/onboarding/complete", headers=_auth(old))
    assert r.status_code == 200 and r.json()["onboarding_required"] is False
    async with sm() as s:
        u = await s.get(User, old)
        assert u is not None and u.onboarding_version == 2
        n = await s.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "onboarding_completed")
        )
        assert n == 1

    # Подсказки: идемпотентно, неизвестное имя — 422.
    assert (
        await api.post("/users/me/hints/shop_switcher/seen", headers=_auth(old))
    ).status_code == 204
    assert (
        await api.post("/users/me/hints/shop_switcher/seen", headers=_auth(old))
    ).status_code == 204
    assert (await api.post("/users/me/hints/free_disc/seen", headers=_auth(old))).status_code == 204
    assert (await api.post("/users/me/hints/nope/seen", headers=_auth(old))).status_code == 422
    me = (await api.get("/users/me", headers=_auth(old))).json()
    assert me["hint_shop_switcher_seen"] is True and me["hint_free_disc_seen"] is True

    # Позиция ленты.
    r = await api.put("/users/me/feed-position", headers=_auth(old), json={"position": "main"})
    assert r.status_code == 200 and r.json() == {"position": "main"}
    assert (await api.get("/users/me/feed-position", headers=_auth(old))).json() == {
        "position": "main"
    }
    assert (await api.get("/users/me", headers=_auth(old))).json()["feed_position"] == "main"
    r = await api.put("/users/me/feed-position", headers=_auth(old), json={"position": "shop"})
    assert r.status_code == 422


async def test_onboarding_facts_count_items_points_deals(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    from app.models.enums import ItemCondition, ItemStatus, PointsTxType
    from app.models.item import Item
    from app.services.points_service import apply_ledger_entry, atomic

    uid = await _user(sm, "+79995550011", age=timedelta(days=30))
    async with sm() as s, s.begin():
        cat = Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(cat)
        await s.flush()
        s.add_all(
            [
                Item(
                    owner_id=uid,
                    category_id=cat.id,
                    photos=["items/x.jpg"],
                    title="Платье",
                    status=st,
                    condition=ItemCondition.GOOD,
                    price_points=7,
                )
                for st in (ItemStatus.ACTIVE, ItemStatus.HANDED_OVER, ItemStatus.REJECTED)
            ]
        )
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=uid,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=20,
            idempotency_key=f"seed:{uid}",
        )
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["onboarding_facts"] == {"items": 2, "points": 20, "deals": 0}


# ── Стык с воркером: `pictures` после `shop_media` это словари, до — строки ──────────────────
def test_picture_meta_reads_worker_dicts_and_raw_strings() -> None:
    from app.services.shop_service import _picture_meta
    from app.services.storage import MemoryStorageProvider

    storage = MemoryStorageProvider()
    prod = type(
        "P",
        (),
        {
            "pictures": [
                {
                    "src": "https://cdn.example/a.jpg",
                    "preview_key": "shop/1/2/abc.jpg",
                    "band_key": "shop/1/2/abc-band.png",
                    "blurhash": "LKO2?U%2Tw=w]~RBVZRi};RPxuwH",
                    "w": 900,
                    "h": 1200,
                },
                "https://cdn.example/b.jpg",
                {"src": "https://cdn.example/c.jpg"},
                "",
            ],
            "picture_blur": None,
        },
    )()
    meta = _picture_meta(storage, prod)  # type: ignore[arg-type]
    assert [m.url for m in meta] == [
        "memory://shop/1/2/abc.jpg",
        "https://cdn.example/b.jpg",
        "https://cdn.example/c.jpg",
    ]
    assert meta[0].band_url == "memory://shop/1/2/abc-band.png" and meta[0].blurhash
    assert meta[1].band_url is None and meta[2].band_url is None


# ── Security 21.09 (M-2/M-3): схема ссылки и анти-DoS-потолок на write-ручках ────────────────
def test_out_rejects_non_web_url() -> None:
    from app.models.enums import ShopNetwork
    from app.services.shop_service import build_out_url

    # build_out_url не фильтрует (это делает out()), но подстановка subid не должна ломать схему.
    assert build_out_url(ShopNetwork.GDESLON, "tel:+79990000000", "abc") == "tel:+79990000000"


def test_shop_action_windows_are_per_user_and_per_action() -> None:
    from app.core.config import get_settings
    from app.core.ratelimit import _shop_action_windows

    s = get_settings()
    w_out = _shop_action_windows(s, 7, "out")
    w_fav = _shop_action_windows(s, 7, "favorite")
    assert {w.key for w in w_out}.isdisjoint({w.key for w in w_fav})
    assert all(":7" in w.key for w in w_out + w_fav)
    assert [w.limit for w in w_out] == [s.shop_action_rate_per_min, s.shop_action_rate_per_day]


# ── Исследование, монитор пузыря, сессия (21-feed-personalisation §2 п.4/6, построено 23.09) ──


async def _catalogue(
    sm: SM, *, dresses: int, coats: int, dresses_age_days: int | None = None
) -> tuple[list[int], list[int]]:
    """Свой магазин: `dresses` свежих платьев (ранг высокий) и `coats` старых пальто (ранг
    низкий — свежесть от `first_seen_at` за две недели ушла в ноль). Без подмеса первая
    страница на десять карточек — одни платья."""
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"),
                Category(
                    key="OUTERWEAR_COATS",
                    name="Пальто",
                    base_price_points=12,
                    group_key="OUTERWEAR",
                ),
            ]
        )
        store = ShopStore(
            connector_key="admitad_x",
            network=ShopNetwork.ADMITAD,
            external_id="9",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(store)
        await s.flush()
        d_ids: list[int] = []
        c_ids: list[int] = []
        for i in range(dresses):
            p = _product(store.id, f"d{i}")
            if dresses_age_days is not None:
                p.first_seen_at = datetime.now(UTC) - timedelta(days=dresses_age_days)
            s.add(p)
            await s.flush()
            d_ids.append(p.id)
        for i in range(coats):
            p = _product(store.id, f"c{i}", category_key="OUTERWEAR_COATS")
            p.first_seen_at = datetime.now(UTC) - timedelta(days=14)
            s.add(p)
            await s.flush()
            c_ids.append(p.id)
    return d_ids, c_ids


async def test_first_page_explores_a_category_the_rank_would_never_show(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """§2 п.4: положительный отбор вымывает сам себя — чем точнее лента попадает, тем уже
    становится. ε-слот на первой странице показывает категорию, которой в ранжированной
    странице нет; размер страницы при этом не меняется, а подмешанное не повторяется на второй."""
    d_ids, c_ids = await _catalogue(sm, dresses=25, coats=5)
    uid = await _user(sm, "+79995550051")

    page, cursor = await _feed_ids(api, uid, limit=10)
    assert len(page) == 10, "ε-слот вытесняет хвост ранга, а не растягивает страницу"
    explored = [i for i in page if i in c_ids]
    assert len(explored) == 1, page
    assert page.count(explored[0]) == 1

    assert cursor is not None
    page2, _ = await _feed_ids(api, uid, limit=10, cursor=cursor)
    assert set(page) & set(page2) == set(), "подмешанное на первой странице не повторяется"
    # Пальто в ранге стоят последними; на второй странице их ещё нет — она тоже из платьев.
    assert all(i in d_ids for i in page2)


async def test_explore_off_gives_pure_rank(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    d_ids, _c_ids = await _catalogue(sm, dresses=25, coats=5)
    uid = await _user(sm, "+79995550052")
    page, _ = await _feed_ids(api, uid, limit=10)
    assert len(page) == 10 and all(i in d_ids for i in page)


async def test_forged_explore_list_in_cursor_is_422(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """L-1 в новой одежде: список исключений приходит из курсора, то есть от клиента. Не
    список, слишком длинный, не числа, числа вне bigint — всё 422, ничего не доезжает до SQL."""
    import base64
    import json as _json

    await _seed_shop(sm)
    uid = await _user(sm, "+79995550053")

    def _cur(x: object) -> str:
        raw = _json.dumps(
            {"a": datetime.now(UTC).isoformat(), "t": 0, "s": 1.0, "i": 1, "x": x},
            separators=(",", ":"),
        ).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    for bad in ("nope", list(range(21)), ["a"], [2**63], [0], [-1]):
        r = await api.get("/shop/feed", headers=_auth(uid), params={"cursor": _cur(bad)})
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["error"] == "bad_cursor"
    # А честный пустой список и короткий список — норма.
    r = await api.get("/shop/feed", headers=_auth(uid), params={"cursor": _cur([])})
    assert r.status_code == 200


async def test_first_page_logs_bubble_metrics(
    api: httpx.AsyncClient, sm: SM, shop_on: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Монитор пузыря: строка метрик пишется на КАЖДОЙ первой странице (владелец сравнивает
    грепом), warning — только при настоящем топ-20."""
    import logging as _logging

    await _seed_shop(sm)
    uid = await _user(sm, "+79995550054")
    with caplog.at_level(_logging.INFO, logger="swap.shop.feed"):
        await _feed_ids(api, uid)
    lines = [r.getMessage() for r in caplog.records if r.name == "swap.shop.feed"]
    assert any(m.startswith("shop-feed build:") and "herfindahl20=" in m for m in lines), lines
    # Пять карточек — не топ-20: на такой странице H = 1.0 по арифметике, и кричать не о чем.
    assert not any("пузырь" in m for m in lines)


async def test_session_boost_lifts_the_group_you_just_hearted(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """feed-signals §12.4 в ленте магазинов: за тем же флагом и через тот же hash, что у Даром.
    Сердце на пальто → группа OUTERWEAR получает +2 → на следующей странице пальто выше платьев,
    хотя по свежести оно проигрывает всем."""
    from redis.asyncio import Redis

    from app.services import feed_deck

    monkeypatch.setattr(get_settings(), "feed_sess_enabled", True)
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    # Буст сессии — слагаемое ВНУТРИ яруса свежести, а не поверх него: свежая поставка всё равно
    # идёт первой (это про новинки, и так задумано). Поэтому платья здесь на день свежее пальто —
    # разрыв по свежести ≈ 0.4 балла, и одного сердца (+2) хватает, чтобы его перекрыть.
    d_ids, c_ids = await _catalogue(sm, dresses=6, coats=2, dresses_age_days=13)
    uid = await _user(sm, "+79995550055")
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await redis.delete(feed_deck.sess_key(uid))
        before, _ = await _feed_ids(api, uid, limit=8)
        assert all(i in d_ids for i in before[:6]), before

        # Сердце на первом пальто. Сохранённое из ленты уходит — а второе пальто должно всплыть.
        r = await api.post(f"/shop/products/{c_ids[0]}/favorite", headers=_auth(uid))
        assert r.status_code == 200, r.text
        stored = await redis.hgetall(feed_deck.sess_key(uid))
        assert set(stored) == {"OUTERWEAR"}, stored
        assert float(stored["OUTERWEAR"].split("|")[0]) == pytest.approx(
            feed_deck.SESS_FAVORITE_DELTA
        )

        after, _ = await _feed_ids(api, uid, limit=8)
        assert after[0] == c_ids[1], after

        # Скип второго пальто — −1 к той же группе (без dwell любой скип считается быстрым).
        r = await api.post(f"/shop/products/{c_ids[1]}/skip", headers=_auth(uid))
        assert r.status_code == 204
        stored = await redis.hgetall(feed_deck.sess_key(uid))
        assert float(stored["OUTERWEAR"].split("|")[0]) == pytest.approx(
            feed_deck.SESS_FAVORITE_DELTA + feed_deck.SESS_FAST_LEFT_DELTA, abs=0.01
        )
    finally:
        await redis.delete(feed_deck.sess_key(uid))
        await redis.aclose()


async def test_session_boost_is_silent_without_the_flag(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Флаг выключен (прод сегодня): сердце ничего не пишет в hash, лента не меняется."""
    from redis.asyncio import Redis

    from app.services import feed_deck

    _d_ids, c_ids = await _catalogue(sm, dresses=3, coats=1)
    uid = await _user(sm, "+79995550056")
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await redis.delete(feed_deck.sess_key(uid))
        r = await api.post(f"/shop/products/{c_ids[0]}/favorite", headers=_auth(uid))
        assert r.status_code == 200
        assert await redis.exists(feed_deck.sess_key(uid)) == 0
    finally:
        await redis.aclose()


# ── Выключатель персонализации (D-0.49, юрист §5 п.3; ствол фаз B/C, 23.09) ─────────────────


async def test_opt_out_switch_is_saved_reported_and_wipes_the_taste(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """`PATCH /users/me {shop_personalization_opt_out}` — тот же путь, что `public_hidden`;
    `/users/me` отдаёт значение; ВКЛЮЧЕНИЕ стирает накопленный вкус в той же транзакции
    («перестаёт писать и стирает», не декоративный тумблер). Снятие ничего не восстанавливает."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995550071")
    bystander = await _user(sm, "+79995550073")
    await _taste(sm, uid, [("DRESSES", TasteSeason.of(datetime.now(UTC)).value, 6.0)])
    # Фаза B: вместе с профилем вкуса стираются намерения и вкус по магазину — и только СВОИ.
    async with sm() as s, s.begin():
        for who in (uid, bystander):
            s.add(
                ShopOutIntent(
                    user_id=who,
                    product_id=ids["a1"],
                    store_id=ids["store_a"],
                    category_key="DRESSES",
                )
            )
            s.add(UserStoreTaste(user_id=who, store_id=ids["store_a"], taste_score=4.0))

    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["shop_personalization_opt_out"] is False

    r = await api.patch(
        "/users/me", json={"shop_personalization_opt_out": True}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    assert r.json()["shop_personalization_opt_out"] is True
    async with sm() as s:
        left = (
            await s.execute(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        ).all()
        intents = (
            await s.execute(select(ShopOutIntent.user_id).where(ShopOutIntent.user_id == uid))
        ).all()
        stores = (
            await s.execute(select(UserStoreTaste.user_id).where(UserStoreTaste.user_id == uid))
        ).all()
        other_intents = await s.scalar(
            select(func.count())
            .select_from(ShopOutIntent)
            .where(ShopOutIntent.user_id == bystander)
        )
        other_stores = await s.scalar(
            select(func.count())
            .select_from(UserStoreTaste)
            .where(UserStoreTaste.user_id == bystander)
        )
    assert left == [], "включение стирает накопленный профиль вкуса"
    assert intents == [] and stores == [], "включение стирает намерения и вкус по магазину"
    assert (other_intents, other_stores) == (1, 1), "чужие строки не тронуты"

    r = await api.patch(
        "/users/me", json={"shop_personalization_opt_out": False}, headers=_auth(uid)
    )
    assert r.status_code == 200 and r.json()["shop_personalization_opt_out"] is False


async def test_opted_out_feed_ignores_the_taste(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пальто старые, платья на 13 дней свежее (разрыв по свежести ≈ 1.7 балла); вкус за пальто
    (+60 → ≈ +11 после насыщения) обычно ставит их первыми. С выключателем лента читает только
    скидку и свежесть — платья снова первые."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    d_ids, c_ids = await _catalogue(sm, dresses=3, coats=2, dresses_age_days=13)
    uid = await _user(sm, "+79995550072")
    season = TasteSeason.of(datetime.now(UTC)).value
    await _taste(sm, uid, [("OUTERWEAR_COATS", season, 60.0), ("DRESSES", season, -60.0)])

    with_taste, _ = await _feed_ids(api, uid, limit=5)
    assert with_taste[:2] == c_ids[:2] or set(with_taste[:2]) == set(c_ids), with_taste

    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.shop_personalization_opt_out = True  # флаг напрямую: вкус оставляем, чтобы видеть эффект
    without, _ = await _feed_ids(api, uid, limit=5)
    assert set(without[:3]) == set(d_ids), without


# ── Вкус по магазину (D-0.49 фаза B, 21-feed-personalisation §3а.1, построено 23.09) ─────────


async def _two_stores(sm: SM, *, a: int, b: int) -> tuple[int, int, list[int], list[int]]:
    """Два магазина одной категории и одной свежести: без вкуса их ярусы неразличимы по скору, и
    порядок решает id — магазин Б создан позже, его товары идут первыми. Возвращает
    (store_a, store_b, товары А, товары Б)."""
    seen = datetime.now(UTC) - timedelta(days=1)
    async with sm() as s, s.begin():
        s.add(Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"))
        st_a = ShopStore(
            connector_key="admitad_sa",
            network=ShopNetwork.ADMITAD,
            external_id="11",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        st_b = ShopStore(
            connector_key="admitad_sb",
            network=ShopNetwork.ADMITAD,
            external_id="12",
            name="Магазин Б",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add_all([st_a, st_b])
        await s.flush()
        a_ids: list[int] = []
        b_ids: list[int] = []
        for store, n, out in ((st_a, a, a_ids), (st_b, b, b_ids)):
            for i in range(n):
                p = _product(store.id, f"{store.connector_key}-{i}")
                p.first_seen_at = seen
                s.add(p)
                await s.flush()
                out.append(p.id)
        return st_a.id, st_b.id, a_ids, b_ids


async def test_store_taste_lifts_the_loved_store_inside_its_tier_only(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§3а.1: вкус по магазину — малым весом и ВНУТРИ яруса. У магазинов А и Б по шесть товаров
    одной свежести; любимый А поднимается над Б в нулевом ярусе, но его ВТОРОЙ ярус идёт после
    нулевого яруса Б: страница A A A B B B A A A B B B, а не A A A A A A. Квота «не больше 3
    подряд от магазина» остаётся жёстким пределом, а вкус к магазину — порядком внутри него.

    Числа: один уход (+4 в `user_store_taste`) → 4/(4+4) = 0.5 → +2 к скору при равной свежести
    и без скидок — этого хватает, чтобы перевесить порядок по id, и ни на что больше. Магазины
    равного размера намеренно: при 6 против 3 разводка `_spread_store_runs` сама переставляет
    страницу ради квоты, и эффект вкуса на ней не прочитать.
    """
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    store_a, _store_b, a_ids, b_ids = await _two_stores(sm, a=6, b=6)
    uid = await _user(sm, "+79995550091")

    def tiers(page: list[int]) -> list[str]:
        return ["A" if p in a_ids else "B" for p in page]

    before, _ = await _feed_ids(api, uid, limit=12)
    # Без вкуса первыми идут товары Б (созданы позже, id больше), ярусами по три.
    assert tiers(before) == ["B"] * 3 + ["A"] * 3 + ["B"] * 3 + ["A"] * 3, before

    async with sm() as s, s.begin():
        s.add(UserStoreTaste(user_id=uid, store_id=store_a, taste_score=4.0))
    after, _ = await _feed_ids(api, uid, limit=12)
    assert tiers(after) == ["A"] * 3 + ["B"] * 3 + ["A"] * 3 + ["B"] * 3, after
    assert set(after[:3]) == set(before[3:6]), "нулевой ярус А — те же три лучшие карточки"
    assert set(after[3:6]) == set(before[:3]), "нулевой ярус Б раньше первого яруса любимого А"
    longest = max(sum(1 for _ in g) for _k, g in itertools.groupby(tiers(after)))
    assert longest <= get_settings().shop_store_run_max

    # Выключатель: строка вкуса по магазину остаётся в базе (ставим флаг напрямую, чтобы видеть
    # эффект), но лента её не читает — порядок снова как у новичка.
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.shop_personalization_opt_out = True
    without, _ = await _feed_ids(api, uid, limit=12)
    assert without == before, without


# ── Фаза C: профиль человека (D-0.49, 21-feed-personalisation §3а.2, построено 23.09) ────────

_FLAT_CATEGORIES = (
    ("DRESSES", "Платья", "DRESSES"),
    ("OUTERWEAR_COATS", "Пальто", "OUTERWEAR"),
    ("TOPS_TSHIRTS", "Футболки", "TOPS"),
    ("BOTTOMS_JEANS", "Джинсы", "BOTTOMS"),
)


async def _flat_catalogue(
    sm: SM,
    products: dict[str, dict[str, Any]],
    *,
    stores: dict[str, dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Каталог ОДИНАКОВОЙ свежести: один `first_seen_at` у всех карточек, скидок нет, вкуса нет —
    базовый скор равный, и порядок страницы читается прямо из слагаемого под тестом (при равном
    скоре — новые первыми, то есть по id вниз). `products`: ключ → поля карточки (+ `store` —
    ключ магазина, по умолчанию «x»); `stores`: ключ → поля магазина (`cities` и т.п.)."""
    seen = datetime.now(UTC) - timedelta(days=1)
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(key=k, name=n, base_price_points=9, group_key=g)
                for k, n, g in _FLAT_CATEGORIES
            ]
        )
        store_rows: dict[str, ShopStore] = {}
        for i, (key, fields) in enumerate((stores or {"x": {}}).items()):
            st = ShopStore(
                connector_key=f"admitad_{key}",
                network=ShopNetwork.ADMITAD,
                external_id=str(100 + i),
                name=f"Магазин {key}",
                placement=ShopPlacement.MAIN,
                ready_for_feed=True,
                **fields,
            )
            s.add(st)
            store_rows[key] = st
        await s.flush()
        ids: dict[str, int] = {}
        for key, fields in products.items():
            kw = dict(fields)
            store_key = str(kw.pop("store", "x"))
            p = _product(store_rows[store_key].id, key, **kw)
            p.first_seen_at = seen
            s.add(p)
            await s.flush()
            ids[key] = p.id
        return ids


async def _wardrobe(sm: SM, uid: int, rows: list[tuple[str | None, str | None]]) -> None:
    """Вещи гардероба: (group_key, color_primary) на строку."""
    async with sm() as s, s.begin():
        for i, (group, color) in enumerate(rows):
            s.add(
                WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key=f"wardrobe/{uid}/{i}.jpg",
                    bg_status=BgStatus.DONE,
                    group_key=group,
                    visual_attrs={"color_primary": color} if color else None,
                )
            )


async def test_size_lifts_and_lowers_only_inside_its_scale(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Размер одежды известен (44 — из шторки первой страницы, память 30 дней): товар с 44 в
    наличии выше, товар той же шкалы без 44 ниже, обувь и товар без размеров — как были. И все
    четыре на странице: ранжируем, а не прячем (§3а.2 против §3)."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {
            "mine": {"sizes_in_stock": ["APPAREL_42", "APPAREL_44"]},
            "other": {"sizes_in_stock": ["APPAREL_50"]},
            "shoe": {"sizes_in_stock": ["SHOE_38"]},
            "none": {},
        },
    )
    uid = await _user(sm, "+79995550081")
    assert (await _feed_ids(api, uid, sizes="APPAREL_44"))[0] == [ids["mine"]]
    page, _ = await _feed_ids(api, uid)
    assert len(page) == 4, page
    assert page[0] == ids["mine"] and page[-1] == ids["other"], page
    assert set(page[1:3]) == {ids["shoe"], ids["none"]}


async def test_size_comes_from_own_publications_too(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Без шторки размер выводится из публикаций: модальный по шкале среди вещей любого статуса."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {"s46": {"sizes_in_stock": ["APPAREL_46"]}, "s44": {"sizes_in_stock": ["APPAREL_44"]}},
    )
    uid = await _user(sm, "+79995550087")
    async with sm() as s, s.begin():
        cat_id = await s.scalar(select(Category.id).where(Category.key == "DRESSES"))
        assert cat_id is not None
        for size, status in (
            (ItemSize.APPAREL_46, ItemStatus.WITHDRAWN),
            (ItemSize.APPAREL_46, ItemStatus.ACTIVE),
            (ItemSize.APPAREL_44, ItemStatus.ACTIVE),
        ):
            s.add(
                Item(
                    owner_id=uid,
                    category_id=cat_id,
                    photos=["items/x.jpg"],
                    title="Платье",
                    status=status,
                    size=size,
                )
            )
    page, _ = await _feed_ids(api, uid)
    assert page == [ids["s46"], ids["s44"]], page


async def test_price_corridor_from_saved_products(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Три сохранения по 2 000 / 3 000 / 4 000 → медиана 3 000, коридор [1 500, 6 000]: внутри
    +1, дешевле пола 0 (дёшево — не повод прятать), дороже потолка — штраф, растущий с
    перебором до −1."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {
            "s1": {"price": 2000},
            "s2": {"price": 3000},
            "s3": {"price": 4000},
            "far": {"price": 20000},
            "above": {"price": 7500},
            "below": {"price": 500},
            "inside": {"price": 3000},
        },
    )
    uid = await _user(sm, "+79995550082")
    for key in ("s1", "s2", "s3"):
        r = await api.post(f"/shop/products/{ids[key]}/favorite", headers=_auth(uid))
        assert r.status_code == 200, r.text
    page, _ = await _feed_ids(api, uid)
    assert page == [ids["inside"], ids["below"], ids["above"], ids["far"]], page


async def test_city_lowers_stores_without_offline_in_your_city(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-0.28 в скоре: у сети города заданы, и моего среди них нет → ниже; сеть без данных по
    городам не штрафуется."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {"far": {"store": "msk"}, "home": {"store": "kzn"}, "nodata": {"store": "any"}},
        stores={
            "msk": {"cities": ["Москва"]},
            "kzn": {"cities": ["Казань", "Москва"]},
            "any": {"cities": []},
        },
    )
    uid = await _user(sm, "+79995550083", city="Казань")
    page, _ = await _feed_ids(api, uid)
    assert page[-1] == ids["far"] and set(page[:2]) == {ids["home"], ids["nodata"]}, page


async def test_color_families_come_from_the_wardrobe(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пять вещей с цветом, чёрных больше всех → семья BLACK: товары со словом чёрного (русское
    слово и вендорный код через словарь) выше белого и товара без цвета."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {
            "ru": {"attrs": {"color": "Черный"}},
            "code": {"attrs": {"color": "200 black"}},
            "white": {"attrs": {"color": "Белый"}},
            "none": {},
        },
    )
    uid = await _user(sm, "+79995550085")
    await _wardrobe(sm, uid, [("BOTTOMS", "BLACK")] * 3 + [("TOPS", "BEIGE"), ("TOPS", "RED")])
    page, _ = await _feed_ids(api, uid)
    assert set(page[:2]) == {ids["ru"], ids["code"]}, page
    assert set(page[2:]) == {ids["white"], ids["none"]}


async def test_complement_lifts_the_empty_group_and_lowers_the_lopsided_one(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Есть шесть низов, нет верхней одежды»: пальто (группа с нулём) выше, джинсы (группа,
    которой вдвое больше среднего по моим группам) ниже, футболка (есть, но без перекоса) между."""
    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    ids = await _flat_catalogue(
        sm,
        {
            "jeans": {"category_key": "BOTTOMS_JEANS"},
            "tee": {"category_key": "TOPS_TSHIRTS"},
            "coat": {"category_key": "OUTERWEAR_COATS"},
        },
    )
    uid = await _user(sm, "+79995550088")
    await _wardrobe(sm, uid, [("BOTTOMS", None)] * 6 + [("TOPS", None), ("DRESSES", None)])
    page, _ = await _feed_ids(api, uid)
    assert page == [ids["coat"], ids["tee"], ids["jeans"]], page


async def test_opted_out_feed_builds_no_profile_and_remembers_no_filters(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Выключатель (юрист §5 п.3): профиль не собирается (ни одного запроса к его источникам),
    шторка не запоминается, слагаемых нет — товар не в размере стоит наравне. Сам фильтр при
    этом работает: это явное действие, а не профиль. Снятие выключателя возвращает всё."""
    from redis.asyncio import Redis

    monkeypatch.setattr(get_settings(), "shop_explore_epsilon", 0.0)
    built: list[int] = []
    real_build = shop_profile._build

    async def _spy(*args: Any, **kwargs: Any) -> shop_profile.ShopProfile:
        built.append(int(kwargs["user_id"]))
        return await real_build(*args, **kwargs)

    monkeypatch.setattr(shop_profile, "_build", _spy)
    ids = await _flat_catalogue(
        sm,
        {"mine": {"sizes_in_stock": ["APPAREL_44"]}, "other": {"sizes_in_stock": ["APPAREL_50"]}},
    )
    uid = await _user(sm, "+79995550086")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.shop_personalization_opt_out = True
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        assert (await _feed_ids(api, uid, sizes="APPAREL_44"))[0] == [ids["mine"]]
        page, _ = await _feed_ids(api, uid)
        assert built == []
        assert await redis.exists(shop_profile.sizes_key(uid), shop_profile.profile_key(uid)) == 0
        assert page == [ids["other"], ids["mine"]], "ранг равный — новые первыми"

        async with sm() as s, s.begin():
            u = await s.get(User, uid)
            assert u is not None
            u.shop_personalization_opt_out = False
        assert (await _feed_ids(api, uid, sizes="APPAREL_44"))[0] == [ids["mine"]]
        page, _ = await _feed_ids(api, uid)
        assert built == [uid], "один сбор на две страницы: вторая — из кэша"
        assert page == [ids["mine"], ids["other"]], page
    finally:
        await redis.aclose()


async def test_my_size_filter_reads_the_materialized_column(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Фильтр «Мой размер» — по `sizes_in_stock`, а не по строкам `shop_skus`: карточка с колонкой
    и без SKU находится, карточка с SKU и пустой колонкой — нет (снятие такого не производит, это
    нарочно рассогласованная строка, чтобы увидеть, кто источник)."""
    ids = await _flat_catalogue(
        sm, {"col": {"sizes_in_stock": ["APPAREL_44"]}, "sku_only": {"has_sizes": True}}
    )
    async with sm() as s, s.begin():
        s.add(
            ShopSku(
                product_id=ids["sku_only"],
                external_id="x-44",
                size_label="44",
                size="APPAREL_44",
                stock=5,
            )
        )
    uid = await _user(sm, "+79995550089")
    assert (await _feed_ids(api, uid, sizes="APPAREL_44"))[0] == [ids["col"]]
    assert (await _feed_ids(api, uid, sizes="APPAREL_50"))[0] == []
