# ruff: noqa: F401, F811 — фикстура `engine_on` живёт в tests.feed_profile_helpers
"""SWAP 2.0, волна 3 (`14-wave3-spec.md` 4.3): стиль-профиль и знак в ленте магазинов.

- профиль работает при доверии вкуса 0 (новенькая без решений);
- вес убывает с решениями, но держит пол;
- уверенное «не хочу» исключает, по названию — штрафует; «В твоём направлении» — фильтром всё;
- знак — слабее, без профиля тоже двигает;
- пустая лупа кэшируется: страница ленты в базу за ней не ходит.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.schemas.style import StyleAnswersIn
from app.services import shop_service, style_feed, style_service
from app.services.autopost import zodiac
from app.services.shop_service import FeedFilters
from app.services.storage import MemoryStorageProvider
from tests.feed_profile_helpers import engine_on

SM = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _feed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "shop_explore_epsilon", 0.0)
    # Ярусов по магазину нет: порядок здесь задаёт только скор.
    monkeypatch.setattr(s, "shop_store_run_max", 100)


async def _setup(sm: SM) -> tuple[int, int]:
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(key="DRESSES_X", name="Платья", base_price_points=9, group_key="DRESSES"),
                Category(key="TOPS_X", name="Топы", base_price_points=6, group_key="TOPS"),
            ]
        )
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        u = User(phone="+79995550971", city="Казань")
        s.add_all([st, u])
        await s.flush()
        return st.id, u.id


async def _product(sm: SM, store: int, title: str, cat: str = "TOPS_X", **feat: object) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store,
            external_key=title,
            title=title,
            category_key=cat,
            price=3990,
            pictures=["https://cdn.example/x.jpg"],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            first_seen_at=datetime.now(UTC) - timedelta(hours=1),
        )
        s.add(p)
        await s.flush()
        if feat:
            s.add(ShopProductFeatures(product_id=p.id, store_id=store, **feat))
        return p.id


async def _page(sm: SM, uid: int, **kw: object) -> list[int]:
    async with sm() as s:
        page = await shop_service.feed(
            s,
            user_id=uid,
            position="main",
            cursor=None,
            limit=20,
            filters=FeedFilters(),
            storage=MemoryStorageProvider(),
            session_id=None,
            **kw,  # type: ignore[arg-type]
        )
        await s.rollback()
    return [it.id for it in page.items]


def test_weight_decays_with_decisions_but_keeps_a_floor() -> None:
    s = get_settings()
    assert style_feed.weight(s, 0) == pytest.approx(s.style_feed_w)
    assert style_feed.weight(s, s.style_feed_half_n) == pytest.approx(s.style_feed_w / 2)
    assert style_feed.weight(s, 1e9) == pytest.approx(s.style_feed_w * s.style_feed_floor)
    assert style_feed.weight(s, 0, focus=True) > style_feed.weight(s, 0)


async def test_profile_lifts_her_palette_on_a_cold_start(sm: SM) -> None:
    store, uid = await _setup(sm)
    red = await _product(sm, store, "Топ красный", feed_color="RED")
    grey = await _product(sm, store, "Топ графит", feed_color="GREY")
    bare = await _product(sm, store, "Топ без признаков")
    assert (await _page(sm, uid))[0] == bare  # без лупы — по id, новые первыми
    lens = {"families": ["GREY"], "axes": {}, "avoid": []}
    got = await _page(sm, uid, style_lens=lens)
    assert got[0] == grey and set(got) == {red, grey, bare}  # порядок, не фильтр


async def test_sure_avoid_excludes_and_title_avoid_only_demotes(sm: SM) -> None:
    store, uid = await _setup(sm)
    mini = await _product(sm, store, "Платье мини", "DRESSES_X", text_length="SHORT")
    unsure = await _product(
        sm, store, "Платье", "DRESSES_X", source=SOURCE_SONNET, length="SHORT", attrs_confidence=0.1
    )
    sequins = await _product(sm, store, "Топ с пайетками")
    plain = await _product(sm, store, "Топ")
    lens = {"families": [], "axes": {}, "avoid": ["mini", "rhinestones"]}
    got = await _page(sm, uid, style_lens=lens)
    assert mini not in got and unsure in got  # неуверенный Sonnet — не повод прятать
    assert got.index(sequins) > got.index(plain)  # по названию — вниз, но не вон
    focus = await _page(sm, uid, style_lens=lens, style_focus=True)
    assert mini not in focus and sequins not in focus  # «В твоём направлении» — фильтром всё


async def test_sign_moves_its_colors_without_a_profile(sm: SM) -> None:
    store, uid = await _setup(sm)
    sign = next(p for p in zodiac.profiles() if "BLACK" in p.colors and "RED" not in p.colors)
    black = await _product(sm, store, "Топ чёрный", feed_color="BLACK")
    red = await _product(sm, store, "Топ красный", feed_color="RED")
    got = await _page(sm, uid, sign_key=sign.key)
    assert got.index(black) < got.index(red)
    # Флаг выключен — ни профиля, ни знака.
    s = get_settings()
    orig = s.style_feed_enabled
    try:
        s.style_feed_enabled = False
        assert (await _page(sm, uid, sign_key=sign.key))[0] == red
    finally:
        s.style_feed_enabled = orig


async def test_empty_lens_is_cached_and_a_save_wins_over_a_stale_fill(sm: SM) -> None:
    _store, uid = await _setup(sm)
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s:
            assert await style_service.lens_for(s, r, uid) is None
        assert await r.get(style_service.lens_key(uid)) == "null"  # без профиля — в кэше
        async with sm() as s, s.begin():
            await style_service.save_answers(s, r, uid, StyleAnswersIn(avoid=["mini"]))
        # Дозапись из чтения не перезаписывает свежую лупу (NX).
        await style_service._write_lens(r, uid, None, fill=True)
        async with sm() as s:
            got = await style_service.lens_for(s, r, uid)
        assert got == {"families": [], "axes": {}, "avoid": ["mini"]}
    finally:
        await r.delete(style_service.lens_key(uid))
        await r.aclose()


async def test_return_hidden_unhides_and_keeps_the_journal(sm: SM, api: object) -> None:
    import httpx

    from app.core.security import create_access_token
    from app.models.shop import ShopSwipeLeft

    assert isinstance(api, httpx.AsyncClient)
    s = get_settings()
    store, uid = await _setup(sm)
    a = await _product(sm, store, "Топ А")
    b = await _product(sm, store, "Топ Б")
    async with sm() as ss, ss.begin():
        for pid in (a, b):
            ss.add(
                ShopSwipeLeft(
                    user_id=uid, product_id=pid, until=datetime.now(UTC) + timedelta(days=3)
                )
            )
    assert set(await _page(sm, uid)).isdisjoint({a, b})
    h = {"Authorization": f"Bearer {create_access_token(uid)}"}
    orig = s.new_accent_enabled
    try:
        s.new_accent_enabled = False
        assert (await api.delete("/shop/hidden", headers=h)).status_code == 404  # вне 2.0
        s.new_accent_enabled = True
        assert (await api.delete("/shop/hidden", headers=h)).status_code == 204
        assert (await api.get("/style/explain", headers=h)).json()["hidden"] == 0
    finally:
        s.new_accent_enabled = orig
    assert {a, b} <= set(await _page(sm, uid))
    async with sm() as ss:
        from sqlalchemy import func, select

        n = await ss.scalar(
            select(func.count()).select_from(ShopSwipeLeft).where(ShopSwipeLeft.user_id == uid)
        )
    assert n == 2  # строки целы: отказ остаётся во вкусе, вернулась только видимость


async def test_mood_shop_row_two_tiles_without_her_avoid(sm: SM, api: object) -> None:
    import httpx

    from app.core.security import create_access_token

    assert isinstance(api, httpx.AsyncClient)
    store, uid = await _setup(sm)
    mini = await _product(sm, store, "Платье мини", "DRESSES_X", text_length="SHORT")
    midi = await _product(sm, store, "Платье миди", "DRESSES_X", text_length="MIDI")
    top = await _product(sm, store, "Топ графит", feed_color="GREY")
    h = {"Authorization": f"Bearer {create_access_token(uid)}"}
    s = get_settings()
    orig = s.new_accent_enabled
    try:
        s.new_accent_enabled = True
        await api.put("/style/answers", headers=h, json={"avoid": ["mini"]})
        got = [it["id"] for it in (await api.get("/style/shop", headers=h)).json()["items"]]
        assert got == [midi, top]  # по вещи из группы, мини — фильтром
        assert mini not in got
    finally:
        s.new_accent_enabled = orig


# ── Прод-путь: живой профиль, мягкая квота, пул (бенч 21.10) ─────────────────────────────────


async def _page_live(
    sm: SM, uid: int, r: Redis, cursor: str | None = None, **kw: object
) -> tuple[list[int], str | None]:
    async with sm() as s:
        page = await shop_service.feed(
            s,
            user_id=uid,
            position="main",
            cursor=cursor,
            limit=10,
            filters=FeedFilters(),
            storage=MemoryStorageProvider(),
            session_id=None,
            redis=r,
            **kw,  # type: ignore[arg-type]
        )
        await s.commit()
    return [it.id for it in page.items], page.next_cursor


async def test_pooled_style_keeps_the_order_and_the_page(
    sm: SM, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Рычаг `STYLE_FEED_POOL`: слагаемое по пулу лучших по основному скору. Пул, накрывающий
    каталог, даёт тот же порядок, что весь каталог, и страница не короче обычной."""
    s = engine_on
    assert s.shop_soft_quota
    monkeypatch.setattr(s, "style_feed_pool", 400)  # по умолчанию 0 (владелец 21.10), рычаг
    store, uid = await _setup(sm)
    greys = [await _product(sm, store, f"Топ графит {i}", feed_color="GREY") for i in range(3)]
    others = [await _product(sm, store, f"Топ красный {i}", feed_color="RED") for i in range(12)]
    lens = {"families": ["GREY"], "axes": {}, "avoid": []}
    r = Redis.from_url(s.redis_url, decode_responses=True)
    sql: list[str] = []
    bind = sm.kw["bind"].sync_engine

    def grab(_c: object, _cur: object, statement: str, *_a: object) -> None:
        sql.append(statement)

    event.listen(bind, "before_cursor_execute", grab)
    try:
        got, cursor = await _page_live(sm, uid, r, style_lens=lens)
        assert any("shop_pool" in q for q in sql)  # прод-путь: слагаемое по пулу
        assert len(got) == 10 and cursor  # пул не укоротил страницу
        assert set(got[:3]) == set(greys)  # её палитра наверху, как без пула
        nxt, _ = await _page_live(sm, uid, r, cursor=cursor, style_lens=lens)
        assert set(got) | set(nxt) == set(greys) | set(others)  # и лента не кончилась раньше
    finally:
        event.remove(bind, "before_cursor_execute", grab)
        await r.aclose()


async def test_sure_avoid_never_comes_back_through_explore(
    sm: SM, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ε-подмес считает магазины без «не хочу», но товар выбирает с ним: уверенно скрытое не
    приходит и разведкой."""
    s = engine_on
    monkeypatch.setattr(s, "shop_explore_epsilon", 0.5)
    store, uid = await _setup(sm)
    minis = {
        await _product(sm, store, f"Платье {i}", "DRESSES_X", text_length="SHORT") for i in range(8)
    }
    rest = {await _product(sm, store, f"Топ {i}", feed_color="RED") for i in range(8)}
    lens = {"families": [], "axes": {}, "avoid": ["mini"]}
    r = Redis.from_url(s.redis_url, decode_responses=True)
    try:
        seen: set[int] = set()
        cursor: str | None = None
        for _ in range(4):
            got, cursor = await _page_live(sm, uid, r, cursor=cursor, style_lens=lens)
            seen |= set(got)
            if not cursor:
                break
        assert seen == rest and not (seen & minis)
    finally:
        await r.aclose()


# ── «В духе знака» — кнопка на карте знака (владелец 21.10) ───────────────────────────────────


async def test_sign_feed_puts_her_sign_first_and_hides_what_does_not_suit(sm: SM) -> None:
    store, uid = await _setup(sm)
    cap = zodiac.by_key("capricorn")
    assert cap is not None and "PINK" in cap.avoid.colors and "LEATHER" in cap.materials
    leather = await _product(
        sm,
        store,
        "Куртка",
        source=SOURCE_SONNET,
        attrs_confidence=0.9,
        material_look="LEATHER",
        color_primary="BLACK",
    )
    black = await _product(sm, store, "Топ чёрный", feed_color="BLACK")
    bare = await _product(sm, store, "Топ без признаков")
    pink = await _product(sm, store, "Топ розовый", feed_color="PINK")
    got = await _page(sm, uid, sign_key="capricorn", sign_focus=True)
    assert got[:2] == [leather, black]  # материал и цвет знака выше одного цвета
    assert pink not in got  # «не подходит» — фильтром
    assert bare in got  # без признаков — не повод прятать
    assert pink in await _page(sm, uid, sign_key="capricorn")  # без режима розовый на месте


async def test_sign_feed_through_the_api(sm: SM, api: object) -> None:
    import httpx
    from sqlalchemy import update

    from app.core.security import create_access_token

    assert isinstance(api, httpx.AsyncClient)
    store, uid = await _setup(sm)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(sun_sign="capricorn"))
    black = await _product(sm, store, "Топ чёрный", feed_color="BLACK")
    pink = await _product(sm, store, "Топ розовый", feed_color="PINK")
    h = {"Authorization": f"Bearer {create_access_token(uid)}"}
    s = get_settings()
    orig = s.new_accent_enabled
    try:
        s.new_accent_enabled = True
        r = await api.get("/shop/feed", headers=h, params={"position": "main", "sign": "true"})
        ids = [it["id"] for it in r.json()["items"]]
        assert black in ids and pink not in ids
    finally:
        s.new_accent_enabled = orig


async def test_sign_feed_works_for_the_2_0_allowlist(
    sm: SM, api: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейты 21.10 (tester M-2): на «неделе на своих» глобальный флаг выключен, 2.0 открыта
    списком — режимы стиля и знака обязаны работать и у них."""
    import httpx
    from sqlalchemy import update

    from app.core.security import create_access_token

    assert isinstance(api, httpx.AsyncClient)
    store, uid = await _setup(sm)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(sun_sign="capricorn"))
    black = await _product(sm, store, "Топ чёрный", feed_color="BLACK")
    pink = await _product(sm, store, "Топ розовый", feed_color="PINK")
    st = get_settings()
    monkeypatch.setattr(st, "new_accent_enabled", False)
    monkeypatch.setattr(st, "_new_accent_ids", frozenset({uid}))
    h = {"Authorization": f"Bearer {create_access_token(uid)}"}
    r = await api.get("/shop/feed", headers=h, params={"position": "main", "sign": "true"})
    ids = [it["id"] for it in r.json()["items"]]
    assert black in ids and pink not in ids


def test_policy_version_marks_the_style_term() -> None:
    """Гейт tester 21.10 (M-6): страницы со стилем отличимы в журнале выдачи."""
    from app.services import feed_log

    s = get_settings()
    rev = s.feed_policy_rev
    assert feed_log.policy_version("shop", live=True, s=s) == f"shop-v2-{rev}"
    assert feed_log.policy_version("shop", live=True, s=s, style="sg") == f"shop-v2-{rev}+sg"
    assert len(feed_log.policy_version("shop", live=True, s=s, style="sf")) <= 24
