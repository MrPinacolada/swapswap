"""Профиль человека для ленты магазинов — фаза C (D-0.49, 21-feed-personalisation §3а.2).

Что здесь проверяется:

- словарь цвета (`shop_color_map`): русские слова без регистра и ё, вендорные коды с
  английским словом после кода, неизвестное → None, семьи только из нейроразметки;
- сборка профиля из пяти источников: публикации (модальный размер по шкале), память шторки
  (размеры и `price_max`), сохранённое (коридор от медианы), гардероб (семьи цвета и счётчики
  групп), город;
- кэш Valkey: TTL, попадание отдаёт снимок, сброс памятью шторки;
- при выключателе — пустой профиль без единого запроса;
- замок на read-path: ни фильтр «Мой размер», ни слагаемые профиля не компилируются в
  `EXISTS (SELECT … FROM shop_skus …)`.

Эффект слагаемых на порядок ленты — в `test_shop_api.py`.
"""

from __future__ import annotations

from typing import Any, get_args

import pytest
from redis.asyncio import Redis
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    ItemSize,
    ItemStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import shop_color_map, shop_profile
from app.services.moderation import _COLORS_PRIMARY
from app.services.shop_service import _BRANCH, FeedFilters, Position, _filter_where, _visible_where

SM = async_sessionmaker[AsyncSession]


# ── Словарь цвета ────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "family"),
    [
        ("Черный", "BLACK"),
        ("чёрный", "BLACK"),
        ("  Бежевый ", "BEIGE"),
        ("Голубой", "LIGHT_BLUE"),
        ("Синий", "BLUE"),
        ("темно-синий", "BLUE"),
        ("Мультицвет", "MULTI"),
        ("Золотой", "METALLIC"),
        ("Серебряный", "METALLIC"),
        ("200 black", "BLACK"),
        ("200 MC black", "BLACK"),
        ("101 cosmic blue", "BLUE"),
        ("2002 dark grey denim", "DENIM"),
        ("255 mouse melange", "GREY"),
        ("211 light silver", "GREY"),  # у вендорных кодов silver — серый меланж, не металлик
        ("536 sea foam", "GREEN"),
        ("355 MC rose water", "PINK"),
        ("346 peach whip", "ORANGE"),
        ("713 grain", "BEIGE"),
        ("Кофейный", "BROWN"),  # Gate31, 28.09
        ("Персиковый", "ORANGE"),
        ("Пепельный", "GREY"),
        ("Гранатовый", "RED"),
        ("мультиколор", "MULTI"),  # befree, 29.09
        ("темный тинт", "DENIM"),
        ("дымчатый индиго", "BLUE"),
        ("ванильный", "BEIGE"),
        ("кирпичный", "BROWN"),  # Gloria Jeans, 06.10
        ("бирюза", "LIGHT_BLUE"),
        ("медиум-лайт/айс", "LIGHT_BLUE"),
        ("синий /медиум айс/", "BLUE"),  # «айс» один основной цвет не перебивает
        ("фуксия", None),
        ("108 mirrow", None),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_color_family_table(raw: str | None, family: str | None) -> None:
    assert shop_color_map.color_family(raw) == family


def test_families_are_exactly_the_moderation_axis() -> None:
    """Семьи словаря — семьи первичной оси цвета нейроразметки (+ MULTI), и только они: гардероб
    размечен ими, и сравнивать товар с чем-то ещё было бы сравнением ни с чем."""
    assert shop_color_map.FAMILIES == frozenset(_COLORS_PRIMARY)
    used = {shop_color_map.color_family(w) for w in shop_color_map._WORDS}
    assert used <= shop_color_map.FAMILIES


def test_words_for_resolves_raw_catalogue_values_through_the_table() -> None:
    vocabulary = ["Черный", "200 black", "Белый", "Бежевый", "108 mirrow", "", "Синий"]
    assert shop_color_map.words_for({"BLACK", "BEIGE"}, vocabulary) == [
        "200 black",
        "Бежевый",
        "Черный",
    ]
    assert shop_color_map.words_for(set(), vocabulary) == []


# ── Сборка профиля ───────────────────────────────────────────────────────────────────────────


async def _user(sm: SM, phone: str, *, city: str | None = None) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city=city)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: SM) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        return c.id


async def _publish(sm: SM, uid: int, cat_id: int, sizes: list[ItemSize | None]) -> None:
    """Публикации любого статуса — снятая с ленты вещь всё равно была её размера."""
    async with sm() as s, s.begin():
        for i, size in enumerate(sizes):
            s.add(
                Item(
                    owner_id=uid,
                    category_id=cat_id,
                    photos=["items/x.jpg"],
                    title=f"Вещь {i}",
                    status=ItemStatus.ACTIVE if i % 2 else ItemStatus.WITHDRAWN,
                    size=size,
                )
            )


async def _store_with_products(sm: SM, colors: list[str | None]) -> list[int]:
    """Магазин с товарами заданных цветов — словарь каталога для `color_words` и мишени для
    сохранений."""
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(st)
        await s.flush()
        ids: list[int] = []
        for i, color in enumerate(colors):
            p = ShopProduct(
                store_id=st.id,
                external_key=f"p{i}",
                title=f"Товар {i}",
                category_key=None,  # категория этим тестам не нужна: словарь цвета и цены
                price=1000 * (i + 1),
                pictures=[f"https://cdn.example/p{i}.jpg"],
                out_url=f"https://ad.example/g/p{i}/?subid={{subid}}",
                status=ShopProductStatus.ACTIVE,
                attrs={"color": color} if color else {},
            )
            s.add(p)
            await s.flush()
            ids.append(p.id)
        return ids


async def _save(sm: SM, uid: int, product_ids: list[int], prices: list[int]) -> None:
    async with sm() as s, s.begin():
        for pid, price in zip(product_ids, prices, strict=True):
            s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=price))


async def _wardrobe(sm: SM, uid: int, rows: list[tuple[str | None, str | None]]) -> None:
    """(group_key, color_primary) на вещь; None — поля нет."""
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


def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def _load(
    sm: SM, redis: Redis | None, uid: int, position: Position = "main"
) -> shop_profile.ShopProfile:
    async with sm() as s:
        return await shop_profile.load(s, redis, get_settings(), user_id=uid, position=position)


async def test_profile_from_publications_saved_wardrobe_and_city(sm: SM) -> None:
    """Пять источников в одном профиле. Размер — модальный по каждой шкале (44 дважды против 46
    один раз; обувь отдельно); коридор — от медианы трёх сохранений; цвет — две самые частые
    семьи среди ≥ 5 вещей с цветом; счётчики групп; город."""
    cat = await _category(sm)
    uid = await _user(sm, "+79995550301", city="Казань")
    await _publish(
        sm,
        uid,
        cat,
        [ItemSize.APPAREL_44, ItemSize.APPAREL_46, ItemSize.APPAREL_44, ItemSize.SHOE_38, None],
    )
    pids = await _store_with_products(
        sm, ["Черный", "200 black", "Белый", "Бежевый", "108 mirrow", None]
    )
    await _save(sm, uid, pids[:3], [1000, 3000, 5000])  # медиана 3000 → [1500, 6000]
    await _wardrobe(
        sm,
        uid,
        [
            ("BOTTOMS", "BLACK"),
            ("BOTTOMS", "BLACK"),
            ("BOTTOMS", "BLACK"),
            ("TOPS", "BEIGE"),
            ("TOPS", "BEIGE"),
            ("DRESSES", "RED"),
            ("DRESSES", None),
            (None, "GREEN"),
        ],
    )

    p = await _load(sm, None, uid)
    assert p.sizes == {"APPAREL": {"APPAREL_44"}, "SHOE": {"SHOE_38"}}
    assert (p.price_lo, p.price_hi) == (1500, 6000)
    assert p.colors == {"BLACK", "BEIGE"}
    assert p.color_words == ("200 black", "Бежевый", "Черный")
    assert p.group_counts == {"BOTTOMS": 3, "TOPS": 2, "DRESSES": 2}
    assert p.city == "Казань"
    assert shop_profile.needs_category(p) is True  # 7 вещей по группам ≥ 6


async def test_sources_stay_silent_below_their_thresholds(sm: SM) -> None:
    """Два сохранения — не коридор, четыре вещи с цветом — не палитра, пять вещей — не гардероб
    для комплементарности (но счётчики отдаются: они и для чтения)."""
    cat = await _category(sm)
    uid = await _user(sm, "+79995550302")
    await _publish(sm, uid, cat, [None])
    pids = await _store_with_products(sm, ["Черный", "Черный", "Черный"])
    await _save(sm, uid, pids[:2], [1000, 3000])
    await _wardrobe(
        sm,
        uid,
        [
            ("BOTTOMS", "BLACK"),
            ("BOTTOMS", "BLACK"),
            ("TOPS", "BLACK"),
            ("TOPS", "BLACK"),
            ("TOPS", None),
        ],
    )
    p = await _load(sm, None, uid)
    assert p.sizes == {}
    assert (p.price_lo, p.price_hi) == (None, None)
    assert p.colors == set() and p.color_words == ()
    assert p.group_counts == {"BOTTOMS": 2, "TOPS": 3}
    assert shop_profile.needs_category(p) is False
    assert p.city is None
    assert shop_profile.terms(get_settings(), p) == []


async def test_filter_memory_replaces_sizes_cuts_the_ceiling_and_drops_the_cache(sm: SM) -> None:
    """Шторка: выбор размера по шкале вытесняет прошлый выбор этой шкалы (K-LEAK, срез M12), другие
    шкалы не трогает; `price_max` режет потолок коридора (а без коридора задаёт его сам); живут
    30 дней; кэш профиля сбрасывается тем же вызовом."""
    s = get_settings()
    uid = await _user(sm, "+79995550303")
    pids = await _store_with_products(sm, ["Черный"] * 3)
    await _save(sm, uid, pids, [2000, 4000, 6000])  # медиана 4000 → [2000, 8000]
    redis = _redis()
    try:
        first = await _load(sm, redis, uid)
        assert (first.price_lo, first.price_hi) == (2000, 8000)
        assert await redis.exists(shop_profile.profile_key(uid, "main")) == 1

        await shop_profile.remember_filters(
            redis,
            s,
            user_id=uid,
            position="main",
            filters=FeedFilters(sizes=(ItemSize.APPAREL_48, ItemSize.SHOE_39), price_max=3000),
        )
        assert await redis.exists(shop_profile.profile_key(uid, "main")) == 0, "кэш сброшен"
        ttl = await redis.ttl(shop_profile.sizes_key(uid, "main"))
        assert (
            s.shop_profile_filter_memory_days * 86400 - 60
            < ttl
            <= s.shop_profile_filter_memory_days * 86400
        )
        p = await _load(sm, redis, uid)
        assert p.sizes == {"APPAREL": {"APPAREL_48"}, "SHOE": {"SHOE_39"}}
        assert (p.price_lo, p.price_hi) == (2000, 3000), "потолок срезан шторкой"

        # Новый выбор одежды вытесняет 48, а не копится с ним; обувь, которой в выборе нет, живёт.
        await shop_profile.remember_filters(
            redis,
            s,
            user_id=uid,
            position="main",
            filters=FeedFilters(sizes=(ItemSize.APPAREL_50,), price_max=3000),
        )
        p = await _load(sm, redis, uid)
        assert p.sizes == {"APPAREL": {"APPAREL_50"}, "SHOE": {"SHOE_39"}}

        # Потолок ниже пола схлопывает пол: коридор не бывает пустым.
        await shop_profile.remember_filters(
            redis, s, user_id=uid, position="main", filters=FeedFilters(price_max=1500)
        )
        p = await _load(sm, redis, uid)
        assert (p.price_lo, p.price_hi) == (1500, 1500)
    finally:
        await redis.aclose()


async def test_lifted_ceiling_is_forgotten_at_once(sm: SM) -> None:
    """M14: первая страница без `price_max` — потолок снят, и память о нём стирается сразу (а не
    держит штраф 30 дней). Размеры при этом остаются: снятый чип размера — «не фильтруй», а не
    «не мой размер». Пустая шторка без потолка в памяти кэш не трогает."""
    s = get_settings()
    uid = await _user(sm, "+79995550306")
    redis = _redis()
    try:
        await shop_profile.remember_filters(
            redis,
            s,
            user_id=uid,
            position="main",
            filters=FeedFilters(sizes=(ItemSize.APPAREL_44,), price_max=2000),
        )
        assert (await _load(sm, redis, uid)).price_hi == 2000

        await shop_profile.remember_filters(
            redis, s, user_id=uid, position="main", filters=FeedFilters()
        )
        assert await redis.exists(shop_profile.price_max_key(uid, "main")) == 0
        assert await redis.exists(shop_profile.profile_key(uid, "main")) == 0, "кэш сброшен"
        p = await _load(sm, redis, uid)
        assert (p.price_lo, p.price_hi) == (None, None)
        assert p.sizes == {"APPAREL": {"APPAREL_44"}}

        # Потолка уже нет — пустая шторка ничего не пишет и кэш не сбрасывает.
        await shop_profile.remember_filters(
            redis, s, user_id=uid, position="main", filters=FeedFilters()
        )
        assert await redis.exists(shop_profile.profile_key(uid, "main")) == 1

        # Шторка с размером и без потолка тоже снимает потолок.
        await shop_profile.remember_filters(
            redis, s, user_id=uid, position="main", filters=FeedFilters(price_max=5000)
        )
        await shop_profile.remember_filters(
            redis,
            s,
            user_id=uid,
            position="main",
            filters=FeedFilters(sizes=(ItemSize.APPAREL_46,)),
        )
        p = await _load(sm, redis, uid)
        assert p.price_hi is None and p.sizes == {"APPAREL": {"APPAREL_46"}}
    finally:
        await redis.aclose()


async def test_price_max_alone_sets_the_ceiling(sm: SM) -> None:
    uid = await _user(sm, "+79995550304")
    redis = _redis()
    try:
        await shop_profile.remember_filters(
            redis,
            get_settings(),
            user_id=uid,
            position="main",
            filters=FeedFilters(price_max=2500),
        )
        p = await _load(sm, redis, uid)
        assert (p.price_lo, p.price_hi) == (None, 2500)
    finally:
        await redis.aclose()


async def test_cache_serves_the_snapshot_until_ttl(sm: SM) -> None:
    """Попадание в кэш отдаёт снимок как есть (новые сохранения не видны до истечения TTL или
    сброса); TTL — `shop_profile_ttl_sec`; удалённый ключ → пересборка."""
    s = get_settings()
    uid = await _user(sm, "+79995550305", city="Москва")
    pids = await _store_with_products(sm, ["Черный"] * 4)
    redis = _redis()
    try:
        p1 = await _load(sm, redis, uid)
        assert p1.price_hi is None and p1.city == "Москва"
        ttl = await redis.ttl(shop_profile.profile_key(uid, "main"))
        assert 0 < ttl <= s.shop_profile_ttl_sec

        await _save(sm, uid, pids[:3], [1000, 2000, 3000])
        p2 = await _load(sm, redis, uid)
        assert p2 == p1, "снимок из кэша, сохранения ещё не учтены"

        await redis.delete(shop_profile.profile_key(uid, "main"))
        p3 = await _load(sm, redis, uid)
        assert (p3.price_lo, p3.price_hi) == (1000, 4000)

        # Битая запись — промах, не 500.
        await redis.set(shop_profile.profile_key(uid, "main"), "{not json")
        assert (await _load(sm, redis, uid)).price_hi == 4000
        await redis.set(shop_profile.profile_key(uid, "main"), '{"v": 99}')
        assert (await _load(sm, redis, uid)).price_hi == 4000
    finally:
        await redis.aclose()


# ── Файрвол детское ↔ взрослое (K-LEAK) ─────────────────────────────────────────────────────


async def _lane_catalogue(sm: SM) -> dict[str, list[int]]:
    """Три магазина: взрослый (MAIN), детский (KIDS, ветки в `attrs` нет — детская по размещению)
    и общий (BOTH, ветка каждой карточки в `attrs.branch`). По 12 товаров на ветку."""
    async with sm() as s, s.begin():
        stores = {
            placement: ShopStore(
                connector_key=f"admitad_{placement.value.lower()}",
                network=ShopNetwork.ADMITAD,
                external_id=placement.value,
                name=f"Магазин {placement.value}",
                placement=placement,
                ready_for_feed=True,
            )
            for placement in (ShopPlacement.MAIN, ShopPlacement.KIDS, ShopPlacement.BOTH)
        }
        s.add_all(stores.values())
        await s.flush()
        out: dict[str, list[int]] = {"women": [], "kids": []}
        for i in range(12):
            for branch, store, attrs in (
                ("women", stores[ShopPlacement.MAIN], {}),
                ("women", stores[ShopPlacement.BOTH], {"branch": "women"}),
                ("kids", stores[ShopPlacement.KIDS], {}),
                ("kids", stores[ShopPlacement.BOTH], {"branch": "kids"}),
            ):
                p = ShopProduct(
                    store_id=store.id,
                    external_key=f"{branch}-{store.placement.value}-{i}",
                    title=f"Товар {i}",
                    category_key=None,
                    price=1000,
                    pictures=["https://cdn.example/x.jpg"],
                    out_url="https://ad.example/g/x/?subid={subid}",
                    status=ShopProductStatus.ACTIVE,
                    attrs=attrs,
                )
                s.add(p)
                await s.flush()
                out[branch].append(p.id)
        return out


async def _kids_life(sm: SM, redis: Redis, uid: int, kids_pids: list[int]) -> None:
    """Всё, что мама делает для ребёнка: 10 детских сердец по 500 ₽ (из детского магазина и из
    общего), шторка Kids «до 2 000» и рост 110, три отданные детские вещи на 98 (вырос), шесть
    розовых детских вещей в шкафу (одна — только с атомиком, без группы)."""
    await _save(sm, uid, kids_pids[:10], [500] * 10)
    await shop_profile.remember_filters(
        redis,
        get_settings(),
        user_id=uid,
        position="kids",
        filters=FeedFilters(sizes=(ItemSize.KIDS_H_110,), price_max=2000),
    )
    async with sm() as s, s.begin():
        kids_cat = Category(
            key="KIDS_TOPS", name="Детские кофты", base_price_points=6, group_key="KIDS"
        )
        s.add(kids_cat)
        await s.flush()
        kids_cat_id = kids_cat.id
    await _publish(sm, uid, kids_cat_id, [ItemSize.KIDS_H_98] * 3)
    await _wardrobe(sm, uid, [("KIDS", "PINK")] * 5)
    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.OWN,
                original_photo_key=f"wardrobe/{uid}/kids-atomic.jpg",
                bg_status=BgStatus.DONE,
                group_key=None,
                category_key="KIDS_TOPS",
                visual_attrs={"color_primary": "PINK"},
            )
        )


async def _adult_life(sm: SM, redis: Redis, uid: int, women_pids: list[int]) -> None:
    """Всё, что она делает для себя: 10 взрослых сердец по 5 000 ₽, шторка основной ленты «до
    10 000» и 46, свои публикации на 44, шесть чёрных вещей в шкафу (одна без группы)."""
    await _save(sm, uid, women_pids[:10], [5000] * 10)
    await shop_profile.remember_filters(
        redis,
        get_settings(),
        user_id=uid,
        position="main",
        filters=FeedFilters(sizes=(ItemSize.APPAREL_46,), price_max=10000),
    )
    cat = await _category(sm)
    await _publish(sm, uid, cat, [ItemSize.APPAREL_44, ItemSize.APPAREL_44, ItemSize.SHOE_38])
    await _wardrobe(
        sm, uid, [("BOTTOMS", "BLACK")] * 3 + [("TOPS", "BLACK")] * 2 + [(None, "BLACK")]
    )


async def _fresh(sm: SM, redis: Redis, uid: int, position: Position) -> shop_profile.ShopProfile:
    """Профиль, собранный заново (кэш этой ленты стёрт): файрвол проверяем по данным, а не по
    снимку, который случайно пережил изменения."""
    await redis.delete(shop_profile.profile_key(uid, position))
    return await _load(sm, redis, uid, position)


async def test_kids_life_does_not_move_the_adult_profile(sm: SM) -> None:
    """Файрвол K-LEAK, детское → взрослое: 10 детских сердец по 500 ₽, детская шторка, отданные
    детские вещи и детский шкаф не меняют во взрослом профиле ни коридор, ни `price_max`, ни
    размеры, ни палитру — бит в бит. И кэш взрослого профиля детская шторка не сбрасывает."""
    pids = await _lane_catalogue(sm)
    uid = await _user(sm, "+79995550310", city="Казань")
    redis = _redis()
    try:
        await _adult_life(sm, redis, uid, pids["women"])
        adult_before = await _fresh(sm, redis, uid, "main")
        assert (adult_before.price_lo, adult_before.price_hi) == (2500, 10000)
        assert adult_before.sizes == {"APPAREL": {"APPAREL_46"}, "SHOE": {"SHOE_38"}}
        assert adult_before.colors == {"BLACK"}

        await _kids_life(sm, redis, uid, pids["kids"])
        assert await redis.exists(shop_profile.profile_key(uid, "main")) == 1, (
            "детская шторка сбросила взрослый кэш"
        )
        assert await redis.get(shop_profile.price_max_key(uid, "main")) == "10000"
        assert await _fresh(sm, redis, uid, "main") == adult_before

        # А детский профиль при этом живёт своей жизнью.
        kids = await _fresh(sm, redis, uid, "kids")
        assert (kids.price_lo, kids.price_hi) == (250, 1000)
        assert kids.sizes == {"KIDS_HEIGHT": {"KIDS_H_110"}}, "98 из отданного не «мой рост»"
        assert kids.colors == {"PINK"}
        assert kids.group_counts == {"KIDS": 5}
        assert kids.city == adult_before.city == "Казань"
    finally:
        await redis.aclose()


async def test_adult_life_does_not_move_the_kids_profile(sm: SM) -> None:
    """Файрвол K-LEAK, взрослое → детское: 10 взрослых сердец по 5 000 ₽, взрослая шторка, свои
    публикации и чёрный шкаф не меняют детский профиль — бит в бит."""
    pids = await _lane_catalogue(sm)
    uid = await _user(sm, "+79995550311")
    redis = _redis()
    try:
        await _kids_life(sm, redis, uid, pids["kids"])
        kids_before = await _fresh(sm, redis, uid, "kids")
        assert (kids_before.price_lo, kids_before.price_hi) == (250, 1000)

        await _adult_life(sm, redis, uid, pids["women"])
        assert await redis.exists(shop_profile.profile_key(uid, "kids")) == 1
        assert await redis.get(shop_profile.price_max_key(uid, "kids")) == "2000"
        assert await _fresh(sm, redis, uid, "kids") == kids_before
    finally:
        await redis.aclose()


async def test_given_away_kids_sizes_are_not_a_size_guess_anywhere(sm: SM) -> None:
    """Срез M12 без шторки: в файрвол-тесте рост 110 из шторки вытесняет догадку по своей шкале
    целиком, и «98 не мой рост» там прошло бы, даже если бы отданное детское считалось. Здесь
    шторки нет: пять отданных вещей на 98 и две на детскую обувь не дают размера ни детской ленте
    (ребёнок из них вырос), ни взрослой (это не её шкалы); взрослая догадка по публикациям жива."""
    uid = await _user(sm, "+79995550313")
    redis = _redis()
    try:
        async with sm() as s, s.begin():
            kids_cat = Category(
                key="KIDS_TOPS", name="Детские кофты", base_price_points=6, group_key="KIDS"
            )
            s.add(kids_cat)
            await s.flush()
            kids_cat_id = kids_cat.id
        await _publish(sm, uid, kids_cat_id, [ItemSize.KIDS_H_98] * 5 + [ItemSize.KIDS_S_25] * 2)
        await _publish(sm, uid, await _category(sm), [ItemSize.APPAREL_44])

        assert (await _load(sm, redis, uid, "kids")).sizes == {}
        assert (await _load(sm, redis, uid, "main")).sizes == {"APPAREL": {"APPAREL_44"}}
    finally:
        await redis.aclose()


async def test_lifting_the_kids_ceiling_keeps_the_adult_one(sm: SM) -> None:
    """M14 по лентам: снятый потолок детской шторки стирает только детскую память."""
    uid = await _user(sm, "+79995550312")
    redis = _redis()
    try:
        s = get_settings()
        for position in ("main", "kids"):
            await shop_profile.remember_filters(
                redis, s, user_id=uid, position=position, filters=FeedFilters(price_max=3000)
            )
        await shop_profile.remember_filters(
            redis, s, user_id=uid, position="kids", filters=FeedFilters()
        )
        assert (await _load(sm, redis, uid, "kids")).price_hi is None
        assert (await _load(sm, redis, uid, "main")).price_hi == 3000
    finally:
        await redis.aclose()


def test_branch_matches_the_feed_visibility() -> None:
    """Коридор по ветке и лента по ветке — одно правило: разъедутся, и детское сохранённое снова
    потечёт во взрослый коридор (или наоборот) при полностью зелёной ленте."""
    assert shop_profile._BRANCH_OF == _BRANCH
    for position in ("main", "kids"):
        lane = shop_profile.product_branch() == shop_profile._BRANCH_OF[position]
        assert _sql(lane) == _sql(_visible_where(position)[-1])


# ── Чистая арифметика ────────────────────────────────────────────────────────────────────────


def test_corridor_math() -> None:
    assert shop_profile._corridor([], None) == (None, None)
    assert shop_profile._corridor([1000, 2000], None) == (None, None)
    assert shop_profile._corridor([1000, 3000, 5000], None) == (1500, 6000)
    assert shop_profile._corridor([1000, 2000, 3000, 4000], None) == (1250, 5000)  # медиана 2500
    assert shop_profile._corridor([1000, 3000, 5000], 4000) == (1500, 4000)
    assert shop_profile._corridor([1000, 3000, 5000], 9000) == (1500, 6000)
    assert shop_profile._corridor([1000, 3000, 5000], 1000) == (1000, 1000)
    assert shop_profile._corridor([], 2500) == (None, 2500)
    assert shop_profile._corridor([], 0) == (None, None)


def test_complement_plan_is_relative_to_the_groups_you_own() -> None:
    """Три верха и три низа — ровный шкаф (перекоса нет); перекос — группа, которой вдвое
    больше среднего по ТВОИМ группам."""
    mk = lambda counts: shop_profile.ShopProfile(group_counts=counts)  # noqa: E731
    assert shop_profile._complement_plan(mk({"BOTTOMS": 3, "TOPS": 2})) is None  # 5 < 6
    assert shop_profile._complement_plan(mk({"BOTTOMS": 3, "TOPS": 3})) == (
        frozenset({"BOTTOMS", "TOPS"}),
        frozenset(),
    )
    assert shop_profile._complement_plan(mk({"BOTTOMS": 6, "TOPS": 1, "DRESSES": 1})) == (
        frozenset({"BOTTOMS", "TOPS", "DRESSES"}),
        frozenset({"BOTTOMS"}),
    )
    assert shop_profile._complement_plan(mk({"BOTTOMS": 7})) == (
        frozenset({"BOTTOMS"}),
        frozenset(),
    )
    assert shop_profile._complement_plan(mk({"": 7, "TOPS": 0})) is None


# ── Замок на read-path (D-0.49) ─────────────────────────────────────────────────────────────


def _sql(expr: Any) -> str:
    return str(expr.compile(dialect=postgresql.dialect()))


def test_terms_and_size_filter_never_subquery_shop_skus() -> None:
    """D-0.49: read-path остаётся SQL-по-странице, и дорогим в нём был коррелированный
    `EXISTS (SELECT … FROM shop_skus)` на каждую строку каталога. Ни фильтр «Мой размер», ни
    слагаемые профиля его больше не порождают — размер читается из `sizes_in_stock` через `&&`."""
    s = get_settings()
    size_filter = _filter_where(FeedFilters(sizes=(ItemSize.APPAREL_44, ItemSize.SHOE_38)))
    assert len(size_filter) == 1
    sql = _sql(size_filter[0])
    assert "shop_skus" not in sql and "EXISTS" not in sql.upper()
    assert "sizes_in_stock &&" in sql

    profile = shop_profile.ShopProfile(
        sizes={"APPAREL": {"APPAREL_44"}, "SHOE": {"SHOE_38"}},
        price_lo=1500,
        price_hi=6000,
        colors={"BLACK"},
        color_words=("Черный", "200 black"),
        group_counts={"BOTTOMS": 6, "TOPS": 1, "DRESSES": 1},
        city="Казань",
    )
    terms = shop_profile.terms(s, profile)
    assert len(terms) == 6  # два размера (две шкалы), цена, цвет, комплементарность, город
    joined = " ".join(_sql(t) for t in terms)
    assert "shop_skus" not in joined
    assert "EXISTS" not in joined.upper() and "SELECT" not in joined.upper()
    assert joined.count("sizes_in_stock &&") == 4  # по две проверки на шкалу: мои и вся шкала
    assert "shop_products.price >" in joined and "least(" in joined
    assert "shop_products.attrs ->> " in joined and " IN (" in joined
    assert "categories.group_key IN" in joined
    assert "cardinality(shop_stores.cities)" in joined and "@>" in joined
    assert shop_profile.needs_category(profile) is True

    # Без гардероба по группам — джойн категории ленте не нужен, слагаемых на одно меньше.
    lean = shop_profile.ShopProfile(city="Казань", price_hi=3000)
    assert len(shop_profile.terms(s, lean)) == 2
    assert shop_profile.needs_category(lean) is False


def test_forget_covers_every_feed_position() -> None:
    """`forget` стирает ключи по `_POSITIONS`: новая позиция ленты, не попавшая туда, пережила бы
    удаление аккаунта на 30 дней (L-3)."""
    assert set(shop_profile._POSITIONS) == set(get_args(Position)) == set(shop_profile._BRANCH_OF)
