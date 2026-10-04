"""Поиск по каталогу Shop (02.10.2026, `docs/research/shop-search-2026-10-02/04-architecture.md`):
словари осей по тексту магазина, разбор запроса стемами, оси в фильтре ленты по правилу
«текст магазина + Sonnet», остаток слов по `search_tsv`, фасеты и счётчики по скоупу.

Два источника признаков в одном каталоге: у одних джинсов принт назван в названии, у других
его разглядел только Sonnet, у третьих Sonnet ответил `SOLID` на вещь, про которую магазин
молчит. Правило по оси должно найти первых двух и не найти третьих.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import (
    ItemSize,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TasteLane,
)
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_interaction import ShopInteraction
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.services import (
    account_service,
    feed_profile,
    shop_features,
    shop_search,
    shop_signal_service,
)
from app.services import shop_attr_lexicon as lex
from app.services.feed_profile import Ev
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(get_settings(), "shop_live_page_size", 0)


@pytest.fixture(autouse=True)
def _fresh_stem_index() -> None:
    # Индекс стемов живёт в процессе; тестовая база своя — пересобираем на каждый тест.
    shop_search.reset_index()


def _product(store_id: int, key: str, **kw: Any) -> ShopProduct:
    base: dict[str, Any] = {
        "store_id": store_id,
        "external_key": key,
        "title": f"Товар {key}",
        "category_key": "BOTTOMS_JEANS",
        "price": 2990,
        "pictures": [f"https://cdn.example/{key}.jpg"],
        "out_url": f"https://ad.example/g/{key}/?subid={{subid}}",
        "status": ShopProductStatus.ACTIVE,
        "attrs": {},
    }
    base.update(kw)
    return ShopProduct(**base)


async def _seed(sm: SM) -> dict[str, int]:
    """Магазин и шесть товаров: четверо джинсов с разными источниками принта, платье, куртка."""
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(
                    key="BOTTOMS_JEANS", name="Джинсы", base_price_points=9, group_key="BOTTOMS"
                ),
                Category(
                    key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"
                ),
                Category(
                    key="OUTERWEAR_JACKETS",
                    name="Куртки",
                    base_price_points=12,
                    group_key="OUTERWEAR",
                ),
            ]
        )
        store = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(store)
        await s.flush()
        rows = {
            # принт назван магазином
            "j_text": _product(
                store.id,
                "j1",
                title="Прямые джинсы с цветочным принтом",
                price=2999,
                attrs={"color": "Синий"},
            ),
            # принта нет, зато в описании слово для остатка запроса
            "j_plain": _product(
                store.id,
                "j2",
                title="Широкие джинсы",
                description="Джинсы с заплатками на коленях. Сочетайте с футболкой с принтом.",
                price=3500,
                attrs={"color": "Голубой"},
            ),
            # принт разглядел только Sonnet
            "j_sonnet": _product(
                store.id, "j3", title="Джинсы клеш", price=1999, attrs={"color": "Черный"}
            ),
            # магазин сказал «однотонные», Sonnet согласен
            "j_solid": _product(
                store.id, "j4", title="Джинсы мом однотонные", price=2500, attrs={"color": "Серый"}
            ),
            "dress": _product(
                store.id,
                "d1",
                title="Красное платье миди",
                category_key="DRESSES_DRESSES",
                price=4999,
                attrs={"color": "Красный"},
            ),
            "jacket": _product(
                store.id,
                "c1",
                title="Джинсовая куртка оверсайз",
                category_key="OUTERWEAR_JACKETS",
                price=5999,
                attrs={"color": "Синий"},
            ),
        }
        s.add_all(rows.values())
        await s.flush()
        ids = {name: int(p.id) for name, p in rows.items()}
        ids["store"] = int(store.id)
        # Ночное снятие: фид + текстовые оси.
        await shop_features.refresh_store_feed(s, store.id)
        # Sonnet: у «клеш» принт FLORAL и чёрный цвет, у «однотонных» SOLID.
        await s.execute(
            update(ShopProductFeatures)
            .where(ShopProductFeatures.product_id == ids["j_sonnet"])
            .values(
                source=SOURCE_SONNET,
                print="FLORAL",
                color_primary="BLACK",
                color_confidence=0.9,
                attrs_confidence=0.9,
            )
        )
        await s.execute(
            update(ShopProductFeatures)
            .where(ShopProductFeatures.product_id == ids["j_solid"])
            .values(source=SOURCE_SONNET, print="SOLID", attrs_confidence=0.9)
        )
    async with sm() as s, s.begin():
        u = User(phone="+79996700001", name="Аня")
        s.add(u)
        await s.flush()
        ids["user"] = int(u.id)
    return ids


# ── 1. Словари осей по тексту ─────────────────────────────────────────────────────────────────


def test_text_axes_lexicon() -> None:
    assert lex.text_axes("Прямые джинсы с цветочным принтом") == lex.TextAxes(
        print="FLORAL", silhouette="STRAIGHT"
    )
    assert lex.text_axes("Джинсы багги с низкой посадкой и принтом").print == lex.PRINT_ANY
    assert lex.text_axes("Джинсы клеш без принта") == lex.TextAxes(
        print=lex.PRINT_SOLID, silhouette="FLARE"
    )
    assert lex.text_axes("Однотонное платье миди") == lex.TextAxes(print="SOLID", length="MIDI")
    assert lex.text_axes("Куртка оверсайз укороченная") == lex.TextAxes(
        fit="OVERSIZE", length="CROPPED"
    )
    # Префикс токена, не подстрока; короткие формы только целиком.
    assert lex.match_token(lex.AXIS_PRINT, "спринтер") is None
    assert lex.match_token(lex.AXIS_SILHOUETTE, "момент") is None
    assert lex.match_token(lex.AXIS_SILHOUETTE, "прямо") is None
    assert lex.text_axes("Брюки, прямой крой").silhouette == "STRAIGHT"
    # Описание добирает только то, о чём молчит название, и не из советов «сочетайте с…».
    assert lex.text_axes("Широкие джинсы", "Сочетайте с футболкой с принтом").print is None
    assert lex.text_axes("Широкие джинсы", "Джинсы с цветочным принтом по низу").print == "FLORAL"


# ── 2. Снятие пишет текстовые оси, снос нейронки их не трогает ───────────────────────────────


async def test_refresh_writes_text_axes_and_purge_keeps_them(sm: SM) -> None:
    ids = await _seed(sm)
    async with sm() as s:
        rows = {
            int(r.product_id): r
            for r in await s.scalars(
                select(ShopProductFeatures).where(ShopProductFeatures.store_id == ids["store"])
            )
        }
    assert (rows[ids["j_text"]].text_print, rows[ids["j_text"]].text_silhouette) == (
        "FLORAL",
        "STRAIGHT",
    )
    assert rows[ids["j_plain"]].text_print is None
    assert rows[ids["j_plain"]].text_silhouette == "WIDE"
    assert (rows[ids["j_solid"]].text_print, rows[ids["j_solid"]].text_silhouette) == (
        "SOLID",
        "MOM",
    )
    assert rows[ids["jacket"]].text_fit == "OVERSIZE"
    assert rows[ids["j_sonnet"]].text_silhouette == "FLARE"

    async with sm() as s, s.begin():
        await shop_features.purge_store_derived(s, "admitad_a")
    async with sm() as s:
        row = await s.get(ShopProductFeatures, ids["j_sonnet"])
    assert row is not None
    assert row.print is None and row.source == "feed"
    assert row.text_silhouette == "FLARE"  # слово магазина переживает снос


# ── 3. Разбор запроса ─────────────────────────────────────────────────────────────────────────


async def test_parse_query_stems_axes_numbers_and_negation(sm: SM) -> None:
    await _seed(sm)
    async with sm() as s:
        p = await shop_search.parse_query(s, "джинсов с принтом до 3 тыс")
        assert p.category_keys == ("BOTTOMS_JEANS",)
        assert p.print == (lex.PRINT_ANY,)
        assert p.price_max == 3000 and p.rest == ()

        p = await shop_search.parse_query(s, "красное платье 44")
        assert p.category_keys == ("DRESSES_DRESSES",)
        assert p.colors == ("RED",) and p.sizes == (ItemSize.APPAREL_44,)

        p = await shop_search.parse_query(s, "кедах 38 белых")
        assert p.category_keys == ("FOOTWEAR_SNEAKERS",)
        assert p.sizes == (ItemSize.SHOE_38,) and p.colors == ("WHITE",)

        p = await shop_search.parse_query(s, "джинсы клеш без принта с заплатками")
        assert p.silhouette == ("FLARE",) and p.print == ()
        assert p.negated == {lex.AXIS_PRINT: (lex.PRINT_ANY,)}
        assert p.rest == ("заплатками",)
        assert shop_search.tsquery_text(p.rest) == "заплатками:*"

        # Первое известное слово побеждает: джинсовая куртка это куртка (и цвет деним).
        p = await shop_search.parse_query(s, "джинсовая куртка")
        assert p.category_keys == ("OUTERWEAR_JACKETS",) and p.colors == ("DENIM",)

        # Короткий стем «пол» только точной формой: «поло» это футболки, «пол» ничего.
        assert (await shop_search.parse_query(s, "поло")).category_keys == ("TOPS_TSHIRTS",)
        assert (await shop_search.parse_query(s, "пол")).category_keys == ()
        # Тысячи без «до» и одним токеном (tester 02.10, M-1).
        assert (await shop_search.parse_query(s, "платье 10 тыс")).price_max == 10_000
        assert (await shop_search.parse_query(s, "джинсы 5к")).price_max == 5_000
        assert (await shop_search.parse_query(s, "платье 10 тыс")).rest == ()
        # Отрицание цвета и категории не глотается молча (tester 02.10, M-2).
        p = await shop_search.parse_query(s, "платье не чёрное")
        assert p.colors == () and p.negated == {"colors": ("BLACK",)}
        p = await shop_search.parse_query(s, "не джинсы")
        assert p.category_keys == () and p.negated == {"categories": ("BOTTOMS_JEANS",)}
        # Стоп-слова стеммера в остаток не идут: «как для» — не поиск.
        assert (await shop_search.parse_query(s, "как для")).rest == ()


def _q(uid: int, text: str) -> dict[str, str]:
    """Заголовки запроса с текстом поиска: текст едет `X-Search-Query` (percent-encoded), не в
    URL — строка запроса оседает в access-логе (security 04.10, H-1)."""
    return {**_auth(uid), "X-Search-Query": quote(text)}


async def test_search_parse_endpoint_counts(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    r = await api.get("/shop/search/parse", headers=_q(ids["user"], "джинсы с принтом до 3000"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["category_keys"] == ["BOTTOMS_JEANS"]
    assert body["print"] == ["PRINT"]
    assert body["price_max"] == 3000
    # Текстовый принт (2 999 ₽) и принт от Sonnet (1 999 ₽); «однотонные» и «широкие» мимо.
    assert body["result_count"] == 2

    r = await api.get("/shop/search/parse", headers=_q(ids["user"], "широкие с заплатками"))
    assert r.status_code == 200, r.text
    assert r.json()["rest"] == ["заплатками"]
    assert r.json()["silhouette"] == ["WIDE"]
    assert r.json()["result_count"] == 1
    # Текст в URL сервер не читает вовсе: без заголовка это пустой запрос, а не поиск.
    r = await api.get("/shop/search/parse", params={"q": "джинсы"}, headers=_auth(ids["user"]))
    assert r.status_code == 422 and r.json()["error"] == "bad_query"
    # Длиннее потолка — 422, не обрезка молча.
    r = await api.get("/shop/search/parse", headers=_q(ids["user"], "а" * 121))
    assert r.status_code == 422 and r.json()["error"] == "bad_query"


async def test_filters_report_search_capability(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Признак «сервер умеет поиск» в словаре: по нему приложение показывает поле поиска и
    новые оси. Отдельного выключателя нет (владелец 04.10); бэк до поиска поля не шлёт вовсе."""
    ids = await _seed(sm)
    r = await api.get("/shop/filters", headers=_auth(ids["user"]))
    assert r.json()["search"] is True


# ── 4. Лента: оси по правилу и остаток слов ────────────────────────────────────────────────────


async def _feed_ids(
    api: httpx.AsyncClient, uid: int, text: str | None = None, **params: Any
) -> set[int]:
    headers = _q(uid, text) if text else _auth(uid)
    r = await api.get("/shop/feed", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return {int(c["id"]) for c in r.json()["items"]}


async def test_feed_filters_by_axes_color_and_text(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    # «Есть принт»: объединение свидетельств — текст магазина ИЛИ уверенный Sonnet, SOLID мимо.
    assert await _feed_ids(api, uid, categories="BOTTOMS_JEANS", print="PRINT") == {
        ids["j_text"],
        ids["j_sonnet"],
    }
    # Вид принта: текст назвал вид у первых, Sonnet у вторых.
    assert await _feed_ids(api, uid, print="FLORAL") == {ids["j_text"], ids["j_sonnet"]}
    # Остаток слов по описанию (GIN по `search_tsv`), префиксом.
    assert await _feed_ids(api, uid, "заплатками") == {ids["j_plain"]}
    assert await _feed_ids(api, uid, "заплатк") == {ids["j_plain"]}
    # Текст в URL лента не читает: `?q=` это не фильтр, колода как без запроса.
    assert len(await _feed_ids(api, uid, q="заплатками")) == 6
    # Цвет: семья по правилу источников (фид у платья, Sonnet у «клеш»).
    assert await _feed_ids(api, uid, colors="RED") == {ids["dress"]}
    assert await _feed_ids(api, uid, categories="BOTTOMS_JEANS", print="PRINT", colors="BLACK") == {
        ids["j_sonnet"]
    }
    # Силуэт и посадка из текста магазина.
    assert await _feed_ids(api, uid, silhouette="WIDE") == {ids["j_plain"]}
    assert await _feed_ids(api, uid, fit="OVERSIZE") == {ids["jacket"]}
    # Без фильтров — весь каталог, как раньше.
    assert len(await _feed_ids(api, uid)) == 6


async def test_feed_rejects_unknown_axis_value(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    r = await api.get("/shop/feed", params={"colors": "PLAID"}, headers=_auth(ids["user"]))
    assert r.status_code == 422
    assert r.json()["error"] == "bad_filter"
    # Security 04.10 (L-1, H-2): произвольная строка категорией не проходит, список размеров
    # длиннее потолка тоже; повторы размеров схлопываются, а не раздувают запрос.
    r = await api.get("/shop/feed", params={"categories": "x" * 60}, headers=_auth(ids["user"]))
    assert r.status_code == 422 and r.json()["error"] == "bad_filter"
    r = await api.get(
        "/shop/feed",
        params=[("sizes", "APPAREL_44")] * 81,
        headers=_auth(ids["user"]),
    )
    assert r.status_code == 422
    r = await api.get(
        "/shop/feed",
        params=[("sizes", "APPAREL_44")] * 40,
        headers=_auth(ids["user"]),
    )
    assert r.status_code == 200, r.text
    # Идентификатор магазина за границей int4 — 422, а не 500 от драйвера (раунд 2).
    for path in ("/shop/feed", "/shop/filters"):
        r = await api.get(path, params={"stores": str(2**70)}, headers=_auth(ids["user"]))
        assert r.status_code == 422, path


async def test_feed_survives_search_journal_failure(
    api: httpx.AsyncClient,
    sm: SM,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Вторая транзакция (строка `SEARCH`) best-effort: страница уже собрана, и сбой записи
    вкуса не превращает её в 500 (гейты 04.10, раунд 2)."""
    ids = await _seed(sm)

    async def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("journal down")

    monkeypatch.setattr(shop_signal_service, "record_search", boom)
    r = await api.get(
        "/shop/feed", params={"categories": "BOTTOMS_JEANS"}, headers=_auth(ids["user"])
    )
    assert r.status_code == 200, r.text
    assert r.json()["items"]


def test_engine_hides_sql_parameters() -> None:
    """Замок на security 04.10 (H-1): без `hide_parameters` ошибка SQL уносит в трейсбек слова
    запроса рядом с `user_id`. Снимается одной строкой, поэтому заперто тестом."""
    from app.core.db import engine

    assert engine.sync_engine.hide_parameters is True


# ── 5. Фасеты и счётчики по скоупу ────────────────────────────────────────────────────────────


async def test_filters_scoped_counts_and_facets(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    plain = await api.get("/shop/filters", headers=_auth(uid))
    assert plain.status_code == 200, plain.text
    assert plain.json()["total"] is None and plain.json()["colors"] == []

    r = await api.get(
        "/shop/filters",
        params={"scoped": "true", "categories": "BOTTOMS_JEANS", "print": "PRINT"},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    without = {w["chip"]: w["count"] for w in body["without"]}
    # Без категории — все вещи с принтом (их по-прежнему две); без принта — все джинсы.
    assert without == {"categories": 2, "print": 4}
    # Цвета по скоупу без оси цвета: синие (фид) и чёрные (Sonnet) принтованные джинсы.
    assert {c["key"]: c["count"] for c in body["colors"]} == {"BLUE": 1, "BLACK": 1}
    details = {(d["axis"], d["key"]): d["count"] for d in body["details"]}
    # Принт по скоупу без оси принта (все джинсы): «любой» 2, цветочный 2; SOLID и PRINT не строки.
    assert details[("print", "PRINT")] == 2
    assert details[("print", "FLORAL")] == 2
    assert ("print", "SOLID") not in details
    # Силуэты по скоупу с принтом: прямые (текст) и клёш (текст у Sonnet-джинсов).
    assert details[("silhouette", "STRAIGHT")] == 1
    assert details[("silhouette", "FLARE")] == 1
    # Старые источники чипов на месте.
    assert [c["key"] for c in body["categories"]] == [
        "BOTTOMS_JEANS",
        "DRESSES_DRESSES",
        "OUTERWEAR_JACKETS",
    ] or len(body["categories"]) == 3


# ── 6. Колода при поиске: стадии (вариант Б) ───────────────────────────────────────────────────


@pytest.fixture
def signals_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)


async def test_feed_stage_boundary_relaxes_print_then_ends(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    scope = {"categories": "BOTTOMS_JEANS", "print": "PRINT", "stages": "true"}
    r = await api.get("/shop/feed", params=scope, headers=_auth(uid))
    assert r.status_code == 200, r.text
    page = r.json()
    assert {c["id"] for c in page["items"]} == {ids["j_text"], ids["j_sonnet"]}
    assert page["total"] == 2 and page["stage"] == 0
    # Точный скоуп кончился: граница перед стадией без принта, там две пары джинсов.
    assert page["boundary"] == {"dropped": ["print"], "next_count": 2}
    assert page["next_cursor"]
    r2 = await api.get(
        "/shop/feed", params={**scope, "cursor": page["next_cursor"]}, headers=_auth(uid)
    )
    assert r2.status_code == 200, r2.text
    page2 = r2.json()
    assert page2["stage"] == 1
    # Стадия 1 — ДОПОЛНЕНИЕ: только джинсы без принта, показанное не повторяется.
    assert {c["id"] for c in page2["items"]} == {ids["j_plain"], ids["j_solid"]}
    assert page2["boundary"] is None and page2["next_cursor"] is None
    assert page2["total"] is None  # «нашлось» только на первой странице


async def test_feed_without_stages_param_ends_on_exact_scope(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Блокер гейтов 04.10 (B1): приложение до поиска параметра `stages` не шлёт и `boundary` не
    читает. Его потолок цены не должен молча сниматься: точный скоуп кончился — колода
    кончилась. Параметр технический (версия приложения), согласием человека он не является."""
    ids = await _seed(sm)
    uid = ids["user"]
    r = await api.get("/shop/feed", params={"price_max": 2000}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["items"] and all(c["price"] <= 2000 for c in page["items"])
    assert page["boundary"] is None and page["next_cursor"] is None
    # Тот же скоуп от нового приложения (`stages=true`): дальше товары дороже, и граница это
    # говорит.
    r = await api.get(
        "/shop/feed", params={"price_max": 2000, "stages": "true"}, headers=_auth(uid)
    )
    assert r.json()["boundary"] is not None and r.json()["boundary"]["dropped"] == ["price"]
    assert r.headers["cache-control"] == "no-store"
    # Принт без параметра тоже не ослабляется.
    r = await api.get(
        "/shop/feed",
        params={"categories": "BOTTOMS_JEANS", "print": "PRINT"},
        headers=_auth(uid),
    )
    assert r.json()["boundary"] is None and r.json()["next_cursor"] is None


async def test_feed_empty_exact_scope_has_no_boundary(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    r = await api.get(
        "/shop/feed",
        params={"categories": "DRESSES_DRESSES", "print": "PRINT", "stages": "true"},
        headers=_auth(ids["user"]),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Кадр «таких пока нет»: снять чип — решение человека, сервер за него не ослабляет.
    assert body["items"] == [] and body["total"] == 0
    assert body["boundary"] is None and body["next_cursor"] is None
    # Без фильтров — ни «нашлось», ни границы: обычная лента.
    r = await api.get("/shop/feed", headers=_auth(ids["user"]))
    assert r.json()["total"] is None and r.json()["boundary"] is None


async def test_feed_rejects_foreign_stage_cursor(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed(sm)
    r = await api.get(
        "/shop/feed",
        params={"categories": "BOTTOMS_JEANS", "print": "PRINT", "stages": "true"},
        headers=_auth(ids["user"]),
    )
    cursor = r.json()["next_cursor"]
    # Тот же курсор без чипа принта: стадия 1 при плане из нуля чипов — битый курсор, не 500.
    r = await api.get(
        "/shop/feed",
        params={"categories": "BOTTOMS_JEANS", "cursor": cursor, "stages": "true"},
        headers=_auth(ids["user"]),
    )
    assert r.status_code == 422
    assert r.json()["error"] == "bad_cursor"
    # Курсор стадии без параметра `stages` — тоже битый: плана нет.
    r = await api.get(
        "/shop/feed",
        params={"categories": "BOTTOMS_JEANS", "print": "PRINT", "cursor": cursor},
        headers=_auth(ids["user"]),
    )
    assert r.status_code == 422


# ── 7. Запрос в профиль ────────────────────────────────────────────────────────────────────────


async def test_search_is_journaled_once_with_axes(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    scope = {"categories": "BOTTOMS_JEANS", "print": "PRINT", "sizes": "APPAREL_44"}
    r = await api.get("/shop/feed", params=scope, headers=_q(uid, "с заплатками 44"))
    assert r.status_code == 200, r.text
    async with sm() as s:
        rows = list(
            await s.scalars(
                select(ShopInteraction).where(
                    ShopInteraction.user_id == uid,
                    ShopInteraction.outcome == ShopInteractionOutcome.SEARCH,
                )
            )
        )
    assert len(rows) == 1
    row = rows[0]
    assert row.product_id is None and row.lane == "ADULT"
    assert row.category_key == "BOTTOMS_JEANS" and row.group_key == "BOTTOMS"
    assert row.search_axes is not None
    assert row.search_axes["print"] == ["PRINT"]
    # Текста запроса под user_id нет (legal 02.10); счёт найденного — по точному скоупу.
    assert "q" not in row.search_axes
    # Размеры в строку не пишутся (security 04.10, H-2): профиль их не читает.
    assert "sizes" not in row.search_axes
    # Числа найденного в строке нет (security 04.10, раунд 2): оно же лежит в событии
    # `shop_search` с псевдонимом сессии, и пара «минута + число» сводила человека с сессией.
    assert "n" not in row.search_axes
    # Время строки — до минуты (M-1): точного совпадения с событиями той же загрузки нет.
    assert row.created_at.second == 0 and row.created_at.microsecond == 0
    # Листание того же запроса вторую строку не пишет.
    cursor = r.json()["next_cursor"]
    if cursor:
        await api.get(
            "/shop/feed",
            params={"categories": "BOTTOMS_JEANS", "print": "PRINT", "cursor": cursor},
            headers=_auth(uid),
        )
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(ShopInteraction)
            .where(ShopInteraction.outcome == ShopInteractionOutcome.SEARCH)
        )
    assert n == 1
    # Тот же запрос заново в пределах окна — возврат, а не новое намерение: строки нет.
    await api.get("/shop/feed", params=scope, headers=_q(uid, "с заплатками 44"))
    # Другой запрос — новая строка.
    await api.get("/shop/feed", params={"categories": "DRESSES_DRESSES"}, headers=_auth(uid))
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(ShopInteraction)
            .where(ShopInteraction.outcome == ShopInteractionOutcome.SEARCH)
        )
    assert n == 2
    # Телеметрия спроса ушла серверным событием.
    async with sm() as s:
        ev = await s.scalar(
            select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_search")
        )
    assert ev is not None and ev.props is not None
    assert "q" not in ev.props
    assert ev.props["q_terms"] == 1 and ev.props["result_count"] == r.json()["total"]
    # Слово спроса — только суточным агрегатом по людям (HyperLogLog суточных псевдонимов), без
    # строки и user_id; повтор того же человека счёт не растит.
    day = datetime.now(UTC).date().isoformat()
    member = shop_signal_service.demand_member(get_settings(), user_id=uid, day=day)
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        key = shop_signal_service.demand_key(day, "заплатками")
        assert await redis.pfcount(key) == 1
        assert 0 < await redis.ttl(key) <= 90 * 86_400
        assert len(member) == 16 and member != str(uid)
        assert await redis.pfadd(key, member) == 0  # в агрегате лежит псевдоним человека
        await redis.delete(key, f"demand:u:{day}:{member}")
    finally:
        await redis.aclose()


async def test_search_journal_daily_cap(
    api: httpx.AsyncClient,
    sm: SM,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Суточный потолок строк `SEARCH` на человека (security 04.10, H-2): живая свёртка читает
    их все на каждой странице ленты, а без потолка их писала каждая первая страница."""
    ids = await _seed(sm)
    uid = ids["user"]
    monkeypatch.setattr(shop_signal_service, "SEARCH_ROWS_PER_DAY", 2)
    for cat in ("BOTTOMS_JEANS", "DRESSES_DRESSES", "OUTERWEAR_JACKETS"):
        await api.get("/shop/feed", params={"categories": cat}, headers=_auth(uid))
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(ShopInteraction)
            .where(ShopInteraction.outcome == ShopInteractionOutcome.SEARCH)
        )
    assert n == 2


async def test_decision_under_search_records_fixed_axes(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    r = await api.post(
        f"/shop/products/{ids['j_text']}/favorite",
        json={"fixed": ["atom", "print", "bogus"]},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    async with sm() as s:
        row = await s.scalar(
            select(ShopInteraction).where(
                ShopInteraction.user_id == uid,
                ShopInteraction.outcome == ShopInteractionOutcome.HEART,
            )
        )
    assert row is not None
    assert row.scope_fixed == ["atom", "print"]  # чужое имя отброшено, не 422


def test_profile_learns_search_axes_and_skips_fixed_features(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "shop_attr_features", True)
    s = get_settings()
    now = datetime.now(UTC)
    search = Ev(
        uid=1,
        src="shop",
        kind="SEARCH",
        pair=-7,
        ts=now,
        cat="BOTTOMS_JEANS",
        grp="BOTTOMS",
        lane="ADULT",
        sattrs=(("print", "FLORAL"), ("silhouette", "WIDE")),
    )
    pf = feed_profile.pair_features([search], s)
    assert pf is not None
    lane, feats = pf
    assert lane is TasteLane.ADULT
    assert ("atom", "BOTTOMS_JEANS") in feats and ("group", "BOTTOMS") in feats
    assert ("print", "FLORAL|BOTTOMS_JEANS") in feats
    assert ("silhouette", "WIDE|BOTTOMS_JEANS") in feats
    ctx = feed_profile.RewardCtx(
        s=s,
        refs={TasteLane.ADULT: feed_profile.dwell_ref(None, (7.8, 8.5), s)},
        attention_on={"darom": True, "shop": True},
    )
    d = feed_profile.pair_decision([search], ctx)
    assert (
        d is not None
        and d.y == 1.0
        and d.w == pytest.approx(feed_profile.W_SEARCH * s.shop_action_scale)
    )

    # Сердце под запросом «джинсы»: атомик и группу несёт строка SEARCH, сердцу они не кредитуются.
    heart = Ev(
        uid=1,
        src="shop",
        kind="HEART",
        pair=5,
        ts=now,
        cat="BOTTOMS_JEANS",
        grp="BOTTOMS",
        store=3,
        band=2,
        color="BLUE",
        lane="ADULT",
        fixed=("atom", "color1"),
    )
    pf2 = feed_profile.pair_features([heart], s)
    assert pf2 is not None
    names = {f for f, _ in pf2[1]}
    assert "atom" not in names and "group" not in names and "color1" not in names
    assert ("store", "3") in pf2[1] and ("price_band", "2") in pf2[1]
    # «Любой принт» значением не считается: учить нечего.
    assert feed_profile._search_attrs({"print": ["PRINT"], "silhouette": ["MOM"]}) == (
        ("silhouette", "MOM"),
    )


def test_demand_words_filter_sensitive_and_noise() -> None:
    words = shop_signal_service.demand_words("хиджаб с заплатками 44 abcdefghij ivan@mail.ru")
    assert "хиджаб" not in words and "44" not in words and "abcdefghij" not in words
    assert words == ["заплатками", "ivan", "mail"] or words[:1] == ["заплатками"]
    assert shop_signal_service.demand_words("одежда для беременных") == ["одежда", "для"]
    assert shop_signal_service.demand_words(None) == []
    # Security 04.10 (M-2): соседние формы и латиница тоже мимо агрегата.
    assert shop_signal_service.demand_words("платье для кормления hijab") == ["платье", "для"]


async def test_account_deletion_purges_search_rows(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    ids = await _seed(sm)
    uid = ids["user"]
    r = await api.get("/shop/feed", params={"categories": "BOTTOMS_JEANS"}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    async with sm() as s:
        assert (
            await s.scalar(
                select(func.count())
                .select_from(ShopInteraction)
                .where(ShopInteraction.user_id == uid)
            )
            == 1
        )
    await account_service.delete_account(sm, user_id=uid, storage=MemoryStorageProvider())
    async with sm() as s:
        left = await s.scalar(
            select(func.count()).select_from(ShopInteraction).where(ShopInteraction.user_id == uid)
        )
    assert left == 0  # строка SEARCH уходит вместе с журналом при удалении аккаунта
