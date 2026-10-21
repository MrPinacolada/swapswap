"""Ф2b (план ленты 25.09, волна C, пакет C3): лента Shop читает живой профиль.

Держится тестами на ЭФФЕКТ, а не на «не падает»:

- страница N+1 учится на свайпах страницы N без ночи: сердца в категории X на первой странице
  дают долю X на второй ≥ 1,5× (приёмка плана);
- SQL-слагаемое совпадает с `feed_profile.score_many` по каждому товару — персональная часть
  одна и та же, что у движка, а не своя приблизительная копия;
- полный проход ленты «страница → свайпнуть всё → следующая» без потерь и дублей при живом
  профиле, ε на каждой странице и странице 10 — в режиме множества и в keyset-фолбэке;
- детская лента учится своей линией KIDS_SHOP и не двигает основную (K-LEAK), и наоборот;
- ε на каждой странице (L12) и равномерно по магазинам, с пропенсити 1/S·1/N_s;
- страница режется до 10, старый клиент с limit=20 листает без «конца ленты»;
- выключенный флаг, shadow и холдаут — прежний вкус волны A (policy v1).
"""

# ruff: noqa: F401, F811 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers

from __future__ import annotations

import asyncio
import math
import os
import random
import statistics
import time
from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_redis
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.enums import (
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
from app.services import feed_log, feed_profile, shop_features, shop_profile, shop_service
from tests.feed_profile_helpers import engine_on, r

SM = async_sessionmaker[AsyncSession]

CATS: tuple[tuple[str, str], ...] = (
    ("DRESSES_DRESSES", "DRESSES"),
    ("BOTTOMS_SKIRTS", "BOTTOMS"),
    ("TOPS_TSHIRTS", "TOPS"),
    ("OUTERWEAR_COATS", "OUTERWEAR"),
)
X = "BOTTOMS_SKIRTS"


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def shop_live(engine_on: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Shop включён, движок включён (мастер-флаг сбора + SHOP_PROFILE_V2=on), лимитер Shop
    раздвинут: тесты свайпают десятки карточек за секунды. Кэши процесса пусты."""
    s = engine_on
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "shop_action_rate_per_min", 100_000)
    monkeypatch.setattr(s, "shop_action_rate_per_day", 100_000)
    shop_service.reset_live_caches()
    return s


@pytest_asyncio.fixture
async def dead_valkey(api: httpx.AsyncClient) -> AsyncIterator[None]:
    """Valkey «лёг» (закрытый порт): лента уходит в keyset-фолбэк с первой страницы."""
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
    sm: SM,
    *,
    stores: int,
    per_cat: int,
    placement: ShopPlacement = ShopPlacement.MAIN,
    branch: str | None = None,
    prefix: str = "m",
    categories: bool = True,
) -> dict[str, list[int]]:
    """`stores` магазинов, в каждом по `per_cat` товаров каждой категории, ОДНОЙ свежести, без
    скидок и одной цены: базовый скор равный, и порядок страницы определяет персональная часть
    (при равном скоре — ярусы по магазинам и id вниз). Категории перемешаны внутри магазина,
    поэтому первая страница без профиля — смесь всех четырёх. Возвращает атомик → id."""
    seen = datetime.now(UTC) - timedelta(days=1)
    out: dict[str, list[int]] = {k: [] for k, _ in CATS}
    async with sm() as s, s.begin():
        if categories:
            s.add_all(
                [Category(key=k, name=k.title(), base_price_points=9, group_key=g) for k, g in CATS]
            )
        rows = [
            ShopStore(
                connector_key=f"admitad_{prefix}{k}",
                network=ShopNetwork.ADMITAD,
                external_id=f"{prefix}{k}",
                name=f"Магазин {prefix}{k}",
                placement=placement,
                ready_for_feed=True,
            )
            for k in range(stores)
        ]
        s.add_all(rows)
        await s.flush()
        for st in rows:
            for n in range(per_cat):
                for key, _g in CATS:
                    p = ShopProduct(
                        store_id=st.id,
                        external_key=f"{st.connector_key}-{key}-{n}",
                        title=f"{key} {n}",
                        category_key=key,
                        price=2990,
                        pictures=[f"https://cdn.example/{st.id}/{key}/{n}.jpg"],
                        out_url="https://ad.example/?subid={subid}",
                        status=ShopProductStatus.ACTIVE,
                        attrs={"branch": branch} if branch else None,
                    )
                    p.first_seen_at = seen
                    s.add(p)
                    await s.flush()
                    out[key].append(p.id)
    return out


async def _page(
    api: httpx.AsyncClient, uid: int, *, cursor: str | None = None, **params: Any
) -> dict[str, Any]:
    q: dict[str, Any] = {"limit": 10, **params}
    if cursor:
        q["cursor"] = cursor
    resp = await api.get("/shop/feed", headers=_auth(uid), params=q)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _swipe(api: httpx.AsyncClient, uid: int, pid: int, how: str) -> None:
    resp = await api.post(f"/shop/products/{pid}/{how}", headers=_auth(uid))
    assert resp.status_code in (200, 204), resp.text


def _share(ids: list[int], pool: list[int]) -> float:
    return sum(1 for i in ids if i in set(pool)) / len(ids)


# ── Приёмка: страница N+1 учится на странице N ───────────────────────────────────────────────


@pytest.mark.parametrize("thompson", [False, True])
async def test_hearts_on_page_one_raise_that_category_on_page_two(
    api: httpx.AsyncClient,
    sm: SM,
    shop_live: Settings,
    monkeypatch: pytest.MonkeyPatch,
    thompson: bool,
) -> None:
    """Приёмка Ф2b: сердца в категории X на странице 1 → доля X на странице 2 ≥ 1,5×, без ночного
    пересчёта. Контроль (без Thompson) — та же сессия у другой юзерки без решений: у неё доля X
    не растёт. С Thompson (по умолчанию) X — та категория, что на первой
    странице есть, но не преобладает (разведка может поднять любую)."""
    if not thompson:
        monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
        # Слот разведки выбирает магазин системным генератором: при равном скоре всего каталога
        # контроль с ним то получал юбки на первой странице, то нет (3 из 10 падений, гейт
        # tester D, находка 2). Без разведки контроль детерминирован.
        monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    cat = await _catalogue(sm, stores=4, per_cat=8)
    uid = await _user(sm, "+79996660001")
    p1 = await _page(api, uid)
    ids1 = [int(it["id"]) for it in p1["items"]]
    assert len(ids1) == 10
    by_cat = {k: [i for i in ids1 if i in set(v)] for k, v in cat.items()}
    present = sorted((len(v), k) for k, v in by_cat.items() if v)
    assert len(present) >= 2, by_cat  # первая страница без профиля — смесь
    x = X if not thompson else present[0][1]  # наименее представленная, но есть
    share1 = _share(ids1, cat[x])
    for pid in ids1:
        await _swipe(api, uid, pid, "favorite" if pid in set(cat[x]) else "skip")

    p2 = await _page(api, uid, cursor=p1["next_cursor"])
    ids2 = [int(it["id"]) for it in p2["items"]]
    share2 = _share(ids2, cat[x])
    assert share2 >= 1.5 * share1, (x, share1, share2, ids1, ids2)
    assert not set(ids1) & set(ids2)

    if thompson:
        return  # у контроля своя разведка по атомикам: его доля X случайна, сравнивать не с чем
    # Контроль: та же сессия без решений — доля X на второй странице не растёт так, как у неё.
    # («Всё влево» контролем не годится: скип — минус своей категории, и наименее пролистанная
    # категория честно поднимается; гейт tester D, находка 2.)
    ctl = await _user(sm, "+79996660002")
    c1 = await _page(api, ctl)
    cids1 = [int(it["id"]) for it in c1["items"]]
    c2 = await _page(api, ctl, cursor=c1["next_cursor"])
    cids2 = [int(it["id"]) for it in c2["items"]]
    assert _share(cids2, cat[x]) < 1.5 * max(_share(cids1, cat[x]), 0.1), (cids1, cids2)
    assert _share(cids2, cat[x]) < share2, (cids1, cids2)


async def test_flag_off_keeps_wave_a_taste_and_same_day_hearts_do_not_move_page_two(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SHOP_PROFILE_V2=off: прежний вкус волны A (ночной срез). Сердца страницы 1 до ночи
    страницу 2 не меняют — ровно то, что Ф2b чинит; формула в логе выдачи — v1."""
    monkeypatch.setattr(shop_live, "shop_profile_v2", "off")
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    cat = await _catalogue(sm, stores=4, per_cat=8)
    uid = await _user(sm, "+79996660003")
    p1 = await _page(api, uid)
    ids1 = [int(it["id"]) for it in p1["items"]]
    share1 = _share(ids1, cat[X])
    for pid in ids1:
        await _swipe(api, uid, pid, "favorite" if pid in set(cat[X]) else "skip")
    p2 = await _page(api, uid, cursor=p1["next_cursor"])
    ids2 = [int(it["id"]) for it in p2["items"]]
    assert _share(ids2, cat[X]) < 1.5 * max(share1, 0.1)
    redis = Redis.from_url(shop_live.redis_url, decode_responses=True)
    try:
        meta = await feed_log.lookup(
            redis, user_id=uid, stream=feed_log.shop_stream("main"), item_id=ids2[0]
        )
    finally:
        await redis.aclose()
    assert meta is not None and meta.policy_version == f"shop-v1-{shop_live.feed_policy_rev}"


@pytest.mark.parametrize("mode", ["shadow", "holdout"])
async def test_shadow_and_holdout_serve_the_old_formula(
    api: httpx.AsyncClient,
    sm: SM,
    shop_live: Settings,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    """shadow профиль считает, но выдачу не меняет; холдаут (плечо v1) живёт на формуле волны A.
    Порядок первой страницы — тот же, что при выключенном флаге. Контроль в конце — тот же
    человек на `on` без холдаута: X поднимается (Thompson выключен, чтобы разведка не
    перекрыла слабый сигнал четырёх сердец)."""
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
    cat = await _catalogue(sm, stores=3, per_cat=4)
    uid = await _user(sm, "+79996660004")
    # Сердца в X — в журнале (живой профиль их видит), в ночном срезе их нет.
    async with sm() as s, s.begin():
        for pid in cat[X][:4]:
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=pid,
                    outcome=ShopInteractionOutcome.HEART,
                    lane="ADULT",
                    category_key=X,
                    group_key="BOTTOMS",
                )
            )
    monkeypatch.setattr(shop_live, "shop_profile_v2", "off")
    off = [int(it["id"]) for it in (await _page(api, uid))["items"]]
    if mode == "shadow":
        monkeypatch.setattr(shop_live, "shop_profile_v2", "shadow")
    else:
        monkeypatch.setattr(shop_live, "shop_profile_v2", "on")
        monkeypatch.setattr(shop_live, "feed_holdout_pct", 50)
        # Первый человек теста — uid 1, его корзина 9: при доле 50 % он в холдауте.
        assert feed_log.holdout_bucket(uid) < 50
    got = [int(it["id"]) for it in (await _page(api, uid))["items"]]
    assert got == off
    # BA-гейт волны C: страница 10 режется независимо от плеча — shadow и холдаут v1 тоже.
    assert len((await _page(api, uid, limit=20))["items"]) == 10
    monkeypatch.setattr(shop_live, "shop_profile_v2", "on")
    monkeypatch.setattr(shop_live, "feed_holdout_pct", 0)
    live = [int(it["id"]) for it in (await _page(api, uid))["items"]]
    assert _share(live, cat[X]) > _share(off, cat[X]), (off, live)


# ── SQL = движок ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("feed_fallback", [True, False])
async def test_sql_personal_part_equals_score_many_for_every_product(
    sm: SM, r: Redis, shop_live: Settings, monkeypatch: pytest.MonkeyPatch, feed_fallback: bool
) -> None:
    """Персональная часть в SQL — ровно `feed_profile.score_many` по признакам `shop_features`
    (атомик, группа, магазин, ценовая полоса, цвет), вместе с Thompson того же сида. Цвет и
    полосы включены, чтобы проверить все таблицы.

    Цвет (гейт 25.09): обе стороны читают ОДНО правило источников — строка Sonnet с уверенным
    цветом, Sonnet с неуверенным цветом, Sonnet без цвета при сказавшем фиде (Sonnet вытесняет
    фид), строка только фида и товар вовсе без строки признаков; и при выключенном запасном пути."""
    monkeypatch.setattr(shop_live, "feed_attr_features", True)
    monkeypatch.setattr(shop_live, "shop_color_feed_fallback", feed_fallback)
    cat = await _catalogue(sm, stores=3, per_cat=2)
    async with sm() as s, s.begin():
        prods = list(await s.scalars(select(ShopProduct).order_by(ShopProduct.id)))
        colors = ["Черный", "красный", "200 black", None, "Голубой", "мультицвет"]
        prices = [500, 1500, 2990, 7000, 15000, 30000, None]
        for i, p in enumerate(prods):
            p.attrs = {"color": colors[i % len(colors)]} if colors[i % len(colors)] else None
            p.price = prices[i % len(prices)] or 0
    # Строки признаков: пять видов по кругу; у пятого вида строки нет вовсе.
    sonnet: dict[int, tuple[str | None, float | None]] = {}
    async with sm() as s, s.begin():
        for i, p in enumerate(prods):
            kind = i % 5
            if kind == 4:
                continue
            fam, _g, band = shop_features.feed_values(p)
            row = ShopProductFeatures(
                product_id=p.id, store_id=p.store_id, feed_color=fam, price_band=band
            )
            if kind == 0:  # Sonnet увидел другой цвет, чем в фиде, и уверен
                row.source, row.color_primary, row.color_confidence = SOURCE_SONNET, "RED", 0.9
                # Ф4: атрибуты с уверенным блоком — принт, стиль, силуэт, второй цвет.
                row.print = ["FLORAL", "SOLID"][i % 2]
                row.style_tags = [["ROMANTIC", "CASUAL"], ["CASUAL"]][i % 2]
                row.silhouette, row.color_secondary = "A_LINE", "WHITE"
                row.attrs_confidence = 0.8
            elif kind == 1:  # Sonnet неуверен — цвета в скоре нет, и фид его не заменяет
                row.source, row.color_primary, row.color_confidence = SOURCE_SONNET, "BLACK", 0.3
                row.print, row.attrs_confidence = "STRIPES", 0.3  # неуверенный блок — не признак
            elif kind == 2:  # Sonnet цвета не разглядел, фид говорит — всё равно без цвета
                row.source, row.color_primary, row.color_confidence = SOURCE_SONNET, None, None
            if row.source == SOURCE_SONNET:
                sonnet[p.id] = (row.color_primary, row.color_confidence)
            s.add(row)
    uid = await _user(sm, "+79996660005")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        for k, p in enumerate(prods[:10]):
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=p.id,
                    outcome=ShopInteractionOutcome.HEART
                    if k % 3 == 0
                    else ShopInteractionOutcome.SKIP,
                    lane="ADULT",
                    category_key=p.category_key,
                    group_key=dict(CATS)[str(p.category_key)],
                    store_id=p.store_id,
                    price_band=1 + k % 4,
                    color_family=["BLACK", "RED", "LIGHT_BLUE"][k % 3],
                    created_at=now - timedelta(minutes=5 - k * 0.1),
                )
            )
    async with sm() as s:
        prof = await feed_profile.live_profile(
            s, r, shop_live, user_id=uid, lane=TasteLane.ADULT, surface="shop"
        )
        assert prof.enabled and prof.trust > 0
        # Ф4: профиль выучил атрибуты по ответам Sonnet (`attach_attrs`), не только цвет.
        assert {k[0] for k in prof.terms} >= {"color1", "print", "style", "silhouette"}
        seed = 424242
        terms = await shop_service._live_terms(s, prof, seed=seed)
        assert terms.needs_features
        stmt = shop_service.join_features(
            select(ShopProduct.id, terms.expr.label("p")).select_from(ShopProduct)
        )
        sql = {int(i): float(v) for i, v in (await s.execute(stmt)).all()}
        feats = await feed_profile.shop_features(s, list(sql), shop_live)
    want = feed_profile.score_many(prof, feats.values(), seed=seed).scores
    assert set(sql) == set(want) and len(sql) == len(prods)
    for pid, v in want.items():
        assert sql[pid] == pytest.approx(v, abs=1e-9), pid
    assert len({round(v, 6) for v in sql.values()}) > 3, "персональная часть различает товары"
    # Правило источников доведено до скора: Sonnet вытесняет фид (у товара «Черный» в фиде цвет
    # в скоре — RED, вес 1), неуверенный и пустой ответ Sonnet цвета не дают, фид — с весом 0,6
    # и только при включённом запасном пути.
    for i, p in enumerate(prods):
        cf = feats[p.id]
        color = [a for a in cf.attrs if a[0] == "color1"]
        rest = {a[0]: a[1] for a in cf.attrs if a[0] != "color1"}
        if p.id in sonnet:
            fam, conf = sonnet[p.id]
            if fam is not None and conf is not None and conf >= 0.5:
                assert color == [("color1", fam)] and cf.attr_weight == 1.0
            else:
                assert color == []
            # Ф4: принт/стиль/силуэт/второй цвет — только у уверенного блока Sonnet.
            if i % 5 == 0:
                assert rest == {
                    "color2": "WHITE",
                    "print": ["FLORAL", "SOLID"][i % 2],
                    "style": ["ROMANTIC", "CASUAL"][i % 2],
                    "silhouette": "A_LINE",
                }
            else:
                assert rest == {}
        elif shop_features.feed_values(p)[0] and feed_fallback:
            assert cf.attrs == (("color1", shop_features.feed_values(p)[0]),)
            assert cf.attr_weight == pytest.approx(shop_live.shop_color_feed_weight)
        else:
            assert cf.attrs == ()
    _ = cat


async def test_feed_ranks_by_sonnet_colour_not_feed_word(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт 25.09: профиль учит цвет по Sonnet, значит и кандидат оценивается по Sonnet. Футболки
    A: в фиде «Черный», Sonnet — RED; футболки B: в фиде «Красный», Sonnet — BLACK. Её вкус —
    красное (сердца красных платьев, скипы чёрных пальто): через API страница ставит A выше B."""
    monkeypatch.setattr(shop_live, "feed_attr_features", True)
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
    cat = await _catalogue(sm, stores=2, per_cat=4)
    tees = cat["TOPS_TSHIRTS"]
    a, b = set(tees[::2]), set(tees[1::2])
    async with sm() as s, s.begin():
        for p in await s.scalars(select(ShopProduct).where(ShopProduct.id.in_(tees))):
            feed_word, sonnet = ("Черный", "RED") if p.id in a else ("Красный", "BLACK")
            p.attrs = {"color": feed_word}
            s.add(
                ShopProductFeatures(
                    product_id=p.id,
                    store_id=p.store_id,
                    source=SOURCE_SONNET,
                    feed_color=shop_features.feed_values(p)[0],
                    color_primary=sonnet,
                    color_confidence=0.9,
                )
            )
    uid = await _user(sm, "+79996660015")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        for k, (pid, outcome, fam, key, grp) in enumerate(
            [
                (i, ShopInteractionOutcome.HEART, "RED", "DRESSES_DRESSES", "DRESSES")
                for i in cat["DRESSES_DRESSES"][:4]
            ]
            + [
                (i, ShopInteractionOutcome.SKIP, "BLACK", "OUTERWEAR_COATS", "OUTERWEAR")
                for i in cat["OUTERWEAR_COATS"][:4]
            ]
        ):
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=pid,
                    outcome=outcome,
                    lane="ADULT",
                    category_key=key,
                    group_key=grp,
                    color_family=fam,
                    created_at=now - timedelta(minutes=5 - k * 0.1),
                )
            )
    p1 = await _page(api, uid)
    p2 = await _page(api, uid, cursor=p1["next_cursor"])
    order = [int(it["id"]) for it in p1["items"] + p2["items"]]
    rank = {pid: n for n, pid in enumerate(order)}
    ra = [rank[i] for i in a if i in rank]
    rb = [rank.get(i, len(order)) for i in b]
    assert ra and max(ra) < min(rb), (sorted(ra), sorted(rb))


# ── Полнота прохода ──────────────────────────────────────────────────────────────────────────


async def _walk(
    api: httpx.AsyncClient, uid: int, *, limit: int = 10, max_pages: int = 80
) -> list[int]:
    """Мобилка: страница → свайпнуть всё (каждое третье — сердце) → следующая."""
    shown: list[int] = []
    cursor: str | None = None
    n = 0
    for _ in range(max_pages):
        body = await _page(api, uid, cursor=cursor, limit=limit)
        page = [int(it["id"]) for it in body["items"]]
        shown.extend(page)
        for pid in page:
            await _swipe(api, uid, pid, "favorite" if n % 3 == 0 else "skip")
            n += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return shown
    raise AssertionError("лента не кончилась за max_pages")


async def test_live_profile_every_page_explore_covers_catalogue_without_loss(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings
) -> None:
    """Живой профиль меняется на каждой странице, ε на каждой странице, страница 10: проход
    6 магазинов × 4 категории × 5 = 120 товаров — 120/120, ни одного повтора."""
    cat = await _catalogue(sm, stores=6, per_cat=5)
    catalogue = [i for ids in cat.values() for i in ids]
    uid = await _user(sm, "+79996660006")
    shown = await _walk(api, uid)
    assert len(shown) == len(set(shown)), "повторы"
    assert set(shown) == set(catalogue)


async def test_old_client_asking_twenty_gets_ten_and_walks_to_the_end(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings
) -> None:
    """Страница 10 без OTA: старая линия просит limit=20, сервер отдаёт 10 и курсор; клиент
    считает ленту законченной только по `next_cursor = null`, поэтому листает до конца."""
    assert shop_live.shop_live_page_size == 10
    cat = await _catalogue(sm, stores=3, per_cat=5)
    catalogue = [i for ids in cat.values() for i in ids]
    uid = await _user(sm, "+79996660007")
    first = await _page(api, uid, limit=20)
    assert len(first["items"]) == 10 and first["next_cursor"]
    shown = await _walk(api, await _user(sm, "+79996660008"), limit=20)
    assert len(shown) == len(set(shown)) and set(shown) == set(catalogue)


async def test_keyset_fallback_with_live_profile_loses_nothing(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, dead_valkey: None
) -> None:
    """Valkey лёг: сессия идёт keyset'ом, живой профиль заморожен на якорь (события после него
    не читаются, сид Thompson на сессию) — скор одинаковый на всех страницах, граница курсора
    верна, хотя человек сердечками меняет журнал между страницами."""
    cat = await _catalogue(sm, stores=5, per_cat=4)
    catalogue = [i for ids in cat.values() for i in ids]
    uid = await _user(sm, "+79996660009")
    shown = await _walk(api, uid)
    assert len(shown) == len(set(shown)), "повторы"
    assert set(shown) == set(catalogue)


async def test_frozen_profile_does_not_depend_on_the_process_norms_cache(
    sm: SM, r: Redis, shop_live: Settings
) -> None:
    """Keyset-фолбэк: страницы одной сессии попадают в разные процессы и по разные стороны
    5-минутного кэша норм. Замороженный профиль (`until`) обязан быть одинаковым при любом
    содержимом кэша, иначе скор плывёт между страницами и граница курсора теряет карточки.
    Контроль: живой профиль (без `until`) от того же кэша меняется — у теста есть зубы."""
    cat = await _catalogue(sm, stores=2, per_cat=3)
    uid = await _user(sm, "+79996660013")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        for k, pid in enumerate(cat[X][:3] + cat["TOPS_TSHIRTS"][:3]):
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=pid,
                    outcome=ShopInteractionOutcome.HEART if k < 3 else ShopInteractionOutcome.SKIP,
                    lane="ADULT",
                    category_key=X if k < 3 else "TOPS_TSHIRTS",
                    group_key="BOTTOMS" if k < 3 else "TOPS",
                    created_at=now - timedelta(minutes=10 - k),
                )
            )
    primed = feed_profile.PopStats(
        rates={f"{feed_profile.SRC_SHOP}:ADULT": 0.9, f"{feed_profile.SRC_DAROM}:ADULT": 0.9}
    )

    async def build(*, until: datetime | None, prime: bool) -> dict[Any, float]:
        feed_profile.reset_caches()
        if prime:
            feed_profile._pop_cache["pop"] = (time.monotonic(), primed)
        async with sm() as s:
            prof = await feed_profile.live_profile(
                s,
                r,
                shop_live,
                user_id=uid,
                lane=TasteLane.ADULT,
                surface="shop",
                now=now,  # как у ленты: фолбэк считает на якорь
                until=until,
            )
        assert prof.enabled
        return dict(prof.terms)

    frozen_cold = await build(until=now, prime=False)
    frozen_warm = await build(until=now, prime=True)
    assert frozen_cold and frozen_cold == frozen_warm
    live_cold = await build(until=None, prime=False)
    live_warm = await build(until=None, prime=True)
    assert live_cold != live_warm, "нормы должны влиять на живой профиль"


# ── Детская линия ────────────────────────────────────────────────────────────────────────────


async def test_kids_hearts_teach_the_kids_feed_and_leave_main_alone(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K-LEAK: сердца на детской ленте учат линию KIDS_SHOP — детская страница 2 поднимает X, а
    основная лента той же мамы выглядит так же, как у человека без действий."""
    monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    main = await _catalogue(sm, stores=3, per_cat=4, prefix="m")
    kids = await _catalogue(
        sm,
        stores=3,
        per_cat=4,
        placement=ShopPlacement.KIDS,
        branch="kids",
        prefix="k",
        categories=False,
    )
    mom = await _user(sm, "+79996660010")
    k1 = await _page(api, mom, position="kids")
    kid_ids = [int(it["id"]) for it in k1["items"]]
    assert set(kid_ids) <= {i for v in kids.values() for i in v}
    share1 = _share(kid_ids, kids[X])
    for pid in kid_ids:
        await _swipe(api, mom, pid, "favorite" if pid in set(kids[X]) else "skip")
    k2 = await _page(api, mom, position="kids", cursor=k1["next_cursor"])
    assert _share([int(it["id"]) for it in k2["items"]], kids[X]) >= 1.5 * share1

    async with sm() as s:
        lanes = set(
            await s.scalars(select(ShopInteraction.lane).where(ShopInteraction.user_id == mom))
        )
    assert lanes == {"KIDS_SHOP"}
    stranger = await _user(sm, "+79996660011")
    mom_main = [int(it["id"]) for it in (await _page(api, mom))["items"]]
    ref_main = [int(it["id"]) for it in (await _page(api, stranger))["items"]]
    assert mom_main == ref_main, "детские сердца не двигают основную ленту"
    assert set(mom_main) <= {i for v in main.values() for i in v}


# ── ε: каждая страница, равномерно по магазинам ──────────────────────────────────────────────


async def test_explore_picks_stores_uniformly_not_products(sm: SM, shop_live: Settings) -> None:
    """L12: один магазин с 60 товарами и пять по два. Равномерно по товарам большой магазин брал
    бы 60/70 ≈ 86 % слотов; равномерно по магазинам — около 1/6. Пропенсити = 1/S · 1/N_s."""
    async with sm() as s, s.begin():
        s.add_all(
            [Category(key=k, name=k.title(), base_price_points=9, group_key=g) for k, g in CATS]
        )
        stores = [
            ShopStore(
                connector_key=f"admitad_u{k}",
                network=ShopNetwork.ADMITAD,
                external_id=f"u{k}",
                name=f"U{k}",
                placement=ShopPlacement.MAIN,
                ready_for_feed=True,
            )
            for k in range(6)
        ]
        s.add_all(stores)
        await s.flush()
        for k, st in enumerate(stores):
            for n in range(60 if k == 0 else 2):
                s.add(
                    ShopProduct(
                        store_id=st.id,
                        external_key=f"u{k}-{n}",
                        title="t",
                        category_key="OUTERWEAR_COATS",
                        price=2990,
                        pictures=["https://cdn.example/x.jpg"],
                        out_url="https://ad.example/?subid={subid}",
                        status=ShopProductStatus.ACTIVE,
                    )
                )
        big = stores[0].id
    hits: Counter[int] = Counter()
    async with sm() as s:
        for _ in range(240):
            rows, props = await shop_service._explore_rows(
                s,
                scope=shop_service._visible_where("main"),
                taken_ids=[],
                taken_categories={"DRESSES_DRESSES"},
                n=1,
            )
            assert len(rows) == 1
            row = rows[0]
            hits[int(row.store_id)] += 1
            n_s = 60 if int(row.store_id) == big else 2
            assert props[int(row.id)] == pytest.approx(1 / 6 / n_s)
    assert hits[big] / 240 < 0.35, hits
    assert len(hits) == 6, hits


async def test_every_page_logs_its_explore_card_with_its_own_propensity(
    api: httpx.AsyncClient, sm: SM, r: Redis, shop_live: Settings
) -> None:
    """L12 + лог выдачи: у каждой страницы режима множества — свой ε-слот, помеченный в карточке
    и в мете выдачи; пропенсити у подмешанного своя (выбор равномерен по магазинам)."""
    cat = await _catalogue(sm, stores=3, per_cat=6)
    uid = await _user(sm, "+79996660012")
    cursor: str | None = None
    for page_no in range(3):
        body = await _page(api, uid, cursor=cursor)
        flagged = [int(it["id"]) for it in body["items"] if it["explore"]]
        assert len(flagged) == 1, (page_no, body["items"])
        meta = await feed_log.lookup(
            r, user_id=uid, stream=feed_log.shop_stream("main"), item_id=flagged[0]
        )
        assert meta is not None and meta.explore is True and meta.page_seq == page_no + 1
        assert meta.explore_propensity is not None and 0 < meta.explore_propensity <= 1
        assert meta.policy_version == f"shop-v2-{shop_live.feed_policy_rev}"
        cursor = body["next_cursor"]
        assert cursor
    _ = cat


# ── Нагрузка (вручную) ───────────────────────────────────────────────────────────────────────


async def _bench_catalog(sm: SM) -> None:
    """Каталог бенча: ~12 тыс. товаров в 10 магазинах, у каждого строка признаков Sonnet."""
    seen = datetime.now(UTC) - timedelta(days=1)
    async with sm() as s, s.begin():
        s.add_all(
            [Category(key=k, name=k.title(), base_price_points=9, group_key=g) for k, g in CATS]
        )
        stores = [
            ShopStore(
                connector_key=f"admitad_b{k}",
                network=ShopNetwork.ADMITAD,
                external_id=f"b{k}",
                name=f"Магазин b{k}",
                placement=ShopPlacement.MAIN,
                ready_for_feed=True,
            )
            for k in range(10)
        ]
        s.add_all(stores)
        await s.flush()
        rows = [
            {
                "store_id": st.id,
                "external_key": f"{st.connector_key}-{key}-{n}",
                "title": f"{key} {n}",
                "category_key": key,
                "price": 990 + 97 * (n % 40),
                "pictures": [f"https://cdn.example/{st.id}/{key}/{n}.jpg"],
                "out_url": "https://ad.example/?subid={subid}",
                "status": ShopProductStatus.ACTIVE,
                "first_seen_at": seen - timedelta(hours=n % 72),
            }
            for st in stores
            for key, _g in CATS
            for n in range(300)
        ]
        await s.execute(insert(ShopProduct), rows)
        # Строки признаков, как на проде (гейт tester D, INFO): у почти каждого товара ответ
        # Sonnet — цена атрибутов в SQL тоже входит в замер.
        pids = list(
            (
                await s.execute(
                    select(ShopProduct.id, ShopProduct.store_id).order_by(ShopProduct.id)
                )
            ).all()
        )
        prints = ["SOLID", "FLORAL", "STRIPES", "CHECK"]
        colors = ["BLACK", "WHITE", "RED", "BLUE", "BEIGE"]
        await s.execute(
            insert(ShopProductFeatures),
            [
                {
                    "product_id": pid,
                    "store_id": sid,
                    "source": SOURCE_SONNET,
                    "color_primary": colors[k % 5],
                    "color_confidence": 0.9,
                    "color_secondary": colors[(k + 2) % 5],
                    "print": prints[k % 4],
                    "style_tags": ["CASUAL"],
                    "silhouette": "STRAIGHT",
                    "attrs_confidence": 0.8,
                }
                for k, (pid, sid) in enumerate(pids)
            ],
        )
    # Статистика, как на проде (autovacuum): без неё планировщик видит каталог в одну строку и
    # выбирает вложенные циклы, и бенч мерит план, которого на проде не бывает (21.10).
    async with sm() as s:
        for table in ("shop_products", "shop_product_features", "shop_stores"):
            await s.execute(text(f"ANALYZE {table}"))
        await s.commit()


async def _bench_p95(api: httpx.AsyncClient, uids: list[int], rng: random.Random) -> list[float]:
    """Юзерки листают ленту в темпе человека: 4 страницы по курсору, между ними свайпы."""

    async def session_run(uid: int, lat: list[float]) -> None:
        await asyncio.sleep(rng.uniform(0, 0.3))
        body = await _page(api, uid)
        for _ in range(4):
            for it in body["items"]:
                await asyncio.sleep(rng.uniform(0.2, 0.6))
                await _swipe(api, uid, int(it["id"]), "favorite" if rng.random() < 0.3 else "skip")
            t0 = time.perf_counter()
            body = await _page(api, uid, cursor=body["next_cursor"])
            lat.append((time.perf_counter() - t0) * 1000.0)

    lat: list[float] = []
    await asyncio.gather(*(session_run(u, lat) for u in uids))
    return lat


@pytest.mark.skipif(not os.environ.get("FEED_BENCH"), reason="нагрузочный, запускается вручную")
async def test_load_20_users_p95_increment(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Волна D (задержка): 20 одновременных юзерок листают ленту магазинов в темпе человека
    (как бенч колоды Даром), каталог ~12 тыс. товаров в 10 магазинах. Прибавка p95 страницы по
    курсору с живым профилем (SHOP_PROFILE_V2=on) против формулы волны A (off) — ≤ 15 мс.
    Запуск: `FEED_BENCH=1 uv run pytest tests/test_shop_live_profile.py -k load -s`."""
    await _bench_catalog(sm)
    rng = random.Random(7)  # noqa: S311 — темп листания, не крипто
    users = int(os.environ.get("FEED_BENCH_USERS", "20"))
    res: dict[str, float] = {}
    for mode, base in (("off", 7000), ("on", 8000)):
        monkeypatch.setattr(shop_live, "shop_profile_v2", mode)
        shop_service.reset_live_caches()
        feed_profile.reset_caches()
        uids = [await _user(sm, f"+7999{base + k:07d}") for k in range(users)]
        lat = await _bench_p95(api, uids, rng)
        res[mode] = statistics.quantiles(lat, n=20)[18]
        print(f"shop {mode}: median={statistics.median(lat):.1f} ms")  # noqa: T201
    print(f"shop p95 off={res['off']:.1f} ms, on={res['on']:.1f} ms")  # noqa: T201
    assert res["on"] - res["off"] <= 15.0, res


@pytest.mark.skipif(not os.environ.get("FEED_BENCH"), reason="нагрузочный, запускается вручную")
async def test_load_style_term_p95_increment(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Волна 3 (`14-wave3-spec.md` 4.3): слагаемое стиля в ленте магазинов. У каждой юзерки
    собранный мудборд (лупа в Valkey: палитра, оси, «не хочу» обоих видов) и знак — худший
    случай: присоединяются признаки товара и считается совпадение. Обе половины в 2.0, разница
    только в `STYLE_FEED_ENABLED`. Прибавка p95 — ≤ 15 мс.
    Запуск: `FEED_BENCH=1 uv run pytest tests/test_shop_live_profile.py -k style_term -s`."""
    from app.services import style_profile, style_service

    monkeypatch.setattr(shop_live, "new_accent_enabled", True)
    await _bench_catalog(sm)
    lens = style_profile.lens(
        style_profile.compute(
            {
                "boards": {"1": "like", "3": "like", "5": "like", "8": "no", "9": "no"},
                "status": {"3": "me", "1": "pretty"},
                "colors": ["graphite", "bordeaux"],
                "avoid": ["mini", "rhinestones"],
            }
        )
    )
    assert lens and lens["families"] and lens["axes"] and lens["avoid"], lens
    vk = Redis.from_url(get_settings().redis_url, decode_responses=True)
    rng = random.Random(7)  # noqa: S311 — темп листания, не крипто
    users = int(os.environ.get("FEED_BENCH_USERS", "20"))
    res: dict[str, float] = {}
    # ABBA: машина шумит и база растёт от фазы к фазе — порядок «сначала off» сам по себе
    # добавлял «on» десятки мс. Каждая фаза — свои юзерки, задержки режима складываются.
    lats: dict[str, list[float]] = {"off": [], "on": []}
    try:
        for phase, mode in enumerate(("off", "on", "on", "off")):
            monkeypatch.setattr(shop_live, "style_feed_enabled", mode == "on")
            shop_service.reset_live_caches()
            feed_profile.reset_caches()
            base = 7100 + phase * 100
            uids = [await _user(sm, f"+7999{base + k:07d}") for k in range(users)]
            async with sm() as s, s.begin():
                for u in uids:
                    (await s.get(User, u)).sun_sign = "libra"  # type: ignore[union-attr]
            for u in uids:
                await style_service._write_lens(vk, u, lens)
            lats[mode] += await _bench_p95(api, uids, rng)
    finally:
        await vk.aclose()
    for mode, lat in lats.items():
        res[mode] = statistics.quantiles(lat, n=20)[18]
        print(f"style {mode}: median={statistics.median(lat):.1f} ms")  # noqa: T201
    print(f"style p95 off={res['off']:.1f} ms, on={res['on']:.1f} ms")  # noqa: T201
    assert res["on"] - res["off"] <= 15.0, res


def test_wardrobe_palette_term_steps_aside_under_live_colour(shop_live: Settings) -> None:
    """Ф4: при живом профиле с атрибутами цвет — общий признак вкуса; прежнее слагаемое «цвет
    шкафа от 5 вещей» (`shop_w_color`) второй раз его не добавляет. Без живого профиля — как
    было."""
    prof = shop_profile.ShopProfile(colors={"RED"}, color_words=("красный",))
    old = shop_profile.terms(shop_live, prof)
    live = shop_profile.terms(shop_live, prof, live_color=True)
    assert len(old) == 1 and live == []


# ── Ф5: мягкая квота на магазин ──────────────────────────────────────────────────────────────


async def _love_store(sm: SM, uid: int, pids: list[int]) -> None:
    """Сердца на товарах одного магазина — живой профиль учит магазин (и его категории)."""
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        prods = list(await s.scalars(select(ShopProduct).where(ShopProduct.id.in_(pids))))
        for k, p in enumerate(prods):
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=p.id,
                    outcome=ShopInteractionOutcome.HEART,
                    lane="ADULT",
                    category_key=p.category_key,
                    group_key=dict(CATS)[str(p.category_key)],
                    store_id=p.store_id,
                    created_at=now - timedelta(minutes=10 - k * 0.1),
                )
            )


@pytest.mark.parametrize("soft", [True, False])
async def test_loved_store_gets_more_than_equal_share_but_not_the_page(
    api: httpx.AsyncClient,
    sm: SM,
    shop_live: Settings,
    monkeypatch: pytest.MonkeyPatch,
    soft: bool,
) -> None:
    """Ф5 (приёмка плана): магазин с высоким лифтом получает больше «поровну», но не больше 40 %
    страницы; Herfindahl по магазину в первых 20 карточках ≤ 0,5. На ярусах (флаг выкл) любимый
    магазин упирался в «поровну»: не больше трёх карточек подряд из яруса."""
    monkeypatch.setattr(shop_live, "shop_soft_quota", soft)
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
    await _catalogue(sm, stores=5, per_cat=4)
    async with sm() as s:
        by_store: dict[int, list[int]] = {}
        for pid, sid in (await s.execute(select(ShopProduct.id, ShopProduct.store_id))).all():
            by_store.setdefault(int(sid), []).append(int(pid))
    loved = min(by_store)
    uid = await _user(sm, "+79996660021" if soft else "+79996660022")
    await _love_store(sm, uid, by_store[loved][:8])
    p1 = await _page(api, uid)
    p2 = await _page(api, uid, cursor=p1["next_cursor"])
    first = [int(it["id"]) for it in p1["items"]]
    twenty = first + [int(it["id"]) for it in p2["items"]]
    store_of = {pid: sid for sid, pids in by_store.items() for pid in pids}
    loved_on_page = sum(1 for pid in first if store_of[pid] == loved)
    shares = Counter(store_of[pid] for pid in twenty)
    herfindahl = sum((n / len(twenty)) ** 2 for n in shares.values())
    if soft:
        assert 3 <= loved_on_page <= 4, loved_on_page  # больше «поровну» (2 из 10), потолок 40 %
        assert herfindahl <= 0.5, (herfindahl, shares)
    else:
        assert loved_on_page <= 3, loved_on_page
    assert len(set(twenty)) == len(twenty)  # без дублей между страницами


async def test_even_a_strong_store_love_is_capped_at_half_a_page(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ф5: сколько ни люби магазин, он не больше половины страницы (D-163, владелец 28.09: 5 из
    10, было 4) — лента магазинов не превращается в витрину одного бренда; остальное место —
    другим магазинам, а не пустота."""
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    monkeypatch.setattr(shop_live, "profile_thompson_cap", 0.0)
    monkeypatch.setattr(shop_live, "shop_store_repeat_penalty", 0.0)  # только потолок
    await _catalogue(sm, stores=4, per_cat=6)
    async with sm() as s:
        by_store: dict[int, list[int]] = {}
        for pid, sid in (await s.execute(select(ShopProduct.id, ShopProduct.store_id))).all():
            by_store.setdefault(int(sid), []).append(int(pid))
    loved = min(by_store)
    uid = await _user(sm, "+79996660023")
    await _love_store(sm, uid, by_store[loved])
    body = await _page(api, uid)
    ids = [int(it["id"]) for it in body["items"]]
    assert len(ids) == 10
    assert sum(1 for pid in ids if pid in set(by_store[loved])) == 5


# ── Гейт security волны D: профиль не роняет страницу ────────────────────────────────────────


def test_negative_cell_gives_flat_lift_not_a_crash() -> None:
    """M-1: подложку строили на другом наборе признаков (флаги backend и worker разъехались,
    атрибуты у товара появились после ночи) — живая дельта увела ячейку в минус. Лифт должен
    остаться конечным, а не `math domain error` на всей странице."""
    prof = feed_profile.LiveProfile(
        user_id=1,
        lane=TasteLane.ADULT,
        enabled=True,
        weights={"store": 6.0, "color1": 12.0},
        r_u={"shop": 0.2},
    )
    prof.long[("store", "7")] = [-9.0, 0.0, -40.0, 3.0]
    prof.long[("color1", "RED")] = [-6.0, 0.0, -10.0, 2.0]
    prof.long[("_attr:color1", "RED|DRESSES")] = [-6.0, 0.0, -10.0, 2.0]
    feed_profile._finalize(prof, get_settings())
    assert all(math.isfinite(v) for v in prof.terms.values())


async def test_shop_page_survives_a_failing_live_profile(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-1: упал живой профиль — страница уходит по формуле волны A (200, а не 500), и лог выдачи
    пишет её же."""
    cat = await _catalogue(sm, stores=2, per_cat=3)

    async def boom(*_a: Any, **_k: Any) -> Any:
        raise ValueError("math domain error")

    monkeypatch.setattr(feed_profile, "live_profile", boom)
    uid = await _user(sm, "+79996660031")
    body = await _page(api, uid)
    ids = [int(it["id"]) for it in body["items"]]
    assert ids
    redis = Redis.from_url(shop_live.redis_url, decode_responses=True)
    try:
        meta = await feed_log.lookup(
            redis, user_id=uid, stream=feed_log.shop_stream("main"), item_id=ids[0]
        )
    finally:
        await redis.aclose()
    assert meta is not None and meta.policy_version == f"shop-v1-{shop_live.feed_policy_rev}"
    _ = cat


async def test_unsure_sonnet_colour_is_not_snapshotted_into_the_decision_log(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт tester D, находка 1: цвет в снимке журнала решений — только тот, которому верит скор
    (порог 0,5). Неуверенный ответ Sonnet (0,3) профиль не учит; уверенный (0,9) — учит."""
    monkeypatch.setattr(shop_live, "shop_explore_epsilon", 0.0)
    cat = await _catalogue(sm, stores=1, per_cat=2)
    unsure, sure = cat["DRESSES_DRESSES"][:2]
    async with sm() as s, s.begin():
        for pid, fam, conf in ((unsure, "BLACK", 0.3), (sure, "RED", 0.9)):
            p = await s.get(ShopProduct, pid)
            assert p is not None
            s.add(
                ShopProductFeatures(
                    product_id=pid,
                    store_id=p.store_id,
                    source=SOURCE_SONNET,
                    color_primary=fam,
                    color_confidence=conf,
                )
            )
    uid = await _user(sm, "+79996660041")
    await _swipe(api, uid, unsure, "favorite")
    await _swipe(api, uid, sure, "favorite")
    async with sm() as s:
        got = dict(
            (
                await s.execute(select(ShopInteraction.product_id, ShopInteraction.color_family))
            ).all()
        )
    assert got == {unsure: None, sure: "RED"}


def test_wardrobe_palette_is_the_colour_cold_start(shop_live: Settings) -> None:
    """Гейт tester D, находка 3: пока в живом профиле цвета нет, палитра шкафа работает (свои
    сфотографированные вещи событиями профиля не являются); как только цвет выучен — уступает."""
    prof = shop_profile.ShopProfile(colors={"RED"}, color_words=("красный",))
    assert len(shop_profile.terms(shop_live, prof, live_color=False)) == 1
    assert shop_profile.terms(shop_live, prof, live_color=True) == []


# ── Умная разведка (владелец 28.09, офлайн-симуляция ленты) ───────────────────────────────────


def test_smart_explore_share_falls_with_decisions() -> None:
    """Доля разведочных слотов падает с числом решений: у новичка половина страницы, после
    `half_n` решений — посередине между максимумом и минимумом, у давней — минимум."""
    s = get_settings().model_copy(
        update={
            "shop_smart_explore_eps_max": 0.5,
            "shop_smart_explore_eps_min": 0.1,
            "shop_smart_explore_half_n": 40.0,
        }
    )
    fresh = shop_service.smart_explore_slots(s, 0.0, 10)
    assert len(fresh) == 5 and len(set(fresh)) == 5 and all(0 <= p < 10 for p in fresh)
    assert len(shop_service.smart_explore_slots(s, 40.0, 10)) == 3
    assert len(shop_service.smart_explore_slots(s, 10_000.0, 10)) == 1


async def test_smart_explore_spreads_a_newcomer_page_across_categories(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Новичок: половина первой страницы — разведка, помеченная `explore`, без повторов. Она
    добирает то, чего человеку ещё не показали: каждая категория, которой нет в ранжированной
    части страницы, приходит разведкой, и на странице оказываются все четыре. (Сколько раз какая —
    не инвариант: жадный выбор берёт наименее показанное, и при перекосе ранга одна категория
    может прийти трижды.)"""
    monkeypatch.setattr(shop_live, "shop_smart_explore", True)
    by_cat = await _catalogue(sm, stores=3, per_cat=8)
    cat_of = {pid: key for key, ids in by_cat.items() for pid in ids}
    uid = await _user(sm, "+79996660091")
    items = (await _page(api, uid))["items"]
    explored = [it for it in items if it["explore"]]
    assert len(items) == 10 and len({it["id"] for it in items}) == 10
    assert len(explored) == 5, items
    assert {cat_of[int(it["id"])] for it in items} == set(by_cat), items
    ranked = {cat_of[int(it["id"])] for it in items if not it["explore"]}
    assert set(by_cat) - ranked <= {cat_of[int(it["id"])] for it in explored}, items


async def test_smart_explore_off_keeps_the_single_random_slot(
    api: httpx.AsyncClient, sm: SM, shop_live: Settings
) -> None:
    """Флаг выключен (прод по умолчанию) — прежний ε-слот: одна разведочная карточка на страницу."""
    await _catalogue(sm, stores=3, per_cat=8)
    uid = await _user(sm, "+79996660092")
    items = (await _page(api, uid))["items"]
    assert sum(1 for it in items if it["explore"]) == 1, items
