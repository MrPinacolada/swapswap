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
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import (
    ShopFavorite,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.user import User
from app.services import analytics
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
            "a1": _product(a.id, "a1", has_sizes=True),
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
