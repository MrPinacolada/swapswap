"""Персональная колода ленты (docs/architecture/feed-deck-spec.md): pure-сборка (§3/§4),
снапшот и sliding TTL (§5), лесенка пагинации §6 (включая Valkey down → legacy, не 500),
рантайм-вливание новых вещей (§5), shadow-режим (§9), обогащение сигнала deck_position/explore
(§12) и сессионный буст §12.4 сигналов (за флагом). Обязательный список тестов — §9 спеки."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_redis
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.services import feed_deck
from app.services.feed_deck import DeckCandidate

# ── Хелперы (паттерн test_feed_ranking.py) ──────────────────────────────────────────────────


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    district: str = "Москва",
    *,
    opt_in: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district=district, city=district, taste_profile_opt_in=opt_in)
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker[AsyncSession], key: str = "TOPS_TSHIRTS", group: str = "TOPS"
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name=key, base_price_points=6, group_key=group)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    *,
    owner: int,
    cid: int,
    score: float,
    impressions: int = 10,  # ≥ feed_explore_impr_ceiling (5) → НЕ ε-кандидат, если не сказано иное
    condition: ItemCondition = ItemCondition.GOOD,
    district: str = "Москва",
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            status=ItemStatus.ACTIVE,  # lifecycle проставит activated_at + seed feed_score
            condition=condition,
            price_points=7,
            photos=["items/x.jpg"],
            title="Вещь",
            district=district,
        )
        s.add(it)
        await s.flush()
        it.feed_score = score  # детерминированный порядок; intrinsic read-only для колоды
        it.impressions = impressions
        return it.id


async def _set_status(
    sm: async_sessionmaker[AsyncSession], item_id: int, status: ItemStatus
) -> None:
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = status


@pytest_asyncio.fixture
async def r() -> AsyncIterator[Redis]:
    """Свой Valkey-клиент под event loop теста — инспекция deck-ключей."""
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield client
    await client.aclose()


def _deck_on(monkeypatch: pytest.MonkeyPatch, *, epsilon: float | None = None) -> None:
    monkeypatch.setattr(get_settings(), "feed_deck_enabled", True)
    if epsilon is not None:
        monkeypatch.setattr(get_settings(), "feed_explore_epsilon", epsilon)


class _DownRedis:
    """Valkey недоступен: каждый вызов — ConnectionError (лесенка §6 п.5 и хардениг §0 п.7)."""

    def pipeline(self, *args: object, **kwargs: object) -> Any:
        raise ConnectionError("valkey down")

    def __getattr__(self, name: str) -> Any:
        async def _fail(*args: object, **kwargs: object) -> Any:
            raise ConnectionError("valkey down")

        return _fail


# ── Pure-часть: формула, пины, инварианты сборки ────────────────────────────────────────────


def test_deck_score_formula(monkeypatch: pytest.MonkeyPatch) -> None:
    """§3: intrinsic + w_pers·affinity + w_sess·clamp(eff/6, −0.5, 1.0). Явного минуса нет —
    негатив только поведенческий (w_anti, фаза 4; решение владельца 2026-08-28)."""
    s = get_settings()
    c = DeckCandidate(id=1, feed_score=50.0, group_key="TOPS")
    base = feed_deck.deck_score(s, c, affinity={})
    assert base == pytest.approx(50.0)
    lifted = feed_deck.deck_score(s, c, affinity={"TOPS": 1.0})
    assert lifted == pytest.approx(50.0 + s.feed_w_pers)
    # §12.4: буст клэмпится [−0.5, 1.0] от eff/6.
    boosted = feed_deck.deck_score(s, c, affinity={}, session_boost={"TOPS": 6.0})
    assert boosted == pytest.approx(50.0 + s.feed_w_sess)
    negative = feed_deck.deck_score(s, c, affinity={}, session_boost={"TOPS": -60.0})
    assert negative == pytest.approx(50.0 - 0.5 * s.feed_w_sess)


def test_explore_pin_positions_match_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    """§4: ε=0.15 → шаг ⌈1/ε⌉=7, позиции 5, 12, 19, … (3 пина на первых 20). L10: по умолчанию
    на всю глубину колоды (не до 60), короткая колода — не меньше страницы; явная глубина —
    прежний рычаг."""
    s = get_settings()
    positions = feed_deck.explore_pin_positions(s, deck_len=130)
    assert positions[:8] == [5, 12, 19, 26, 33, 40, 47, 54]
    assert positions[-1] == 124 and max(positions) >= 100  # разведка и на глубине 100+
    assert len([p for p in positions if p < 20]) == 3  # сегодняшняя плотность 3/20 сохранена
    assert feed_deck.explore_pin_positions(s, deck_len=3) == [5, 12, 19]  # минимум страница
    monkeypatch.setattr(s, "feed_deck_explore_depth", 60)
    assert feed_deck.explore_pin_positions(s, deck_len=130) == [5, 12, 19, 26, 33, 40, 47, 54]


def test_explore_pin_positions_min_one_per_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """L10: при малом ε (шаг ⌈1/ε⌉ шире страницы) на каждой странице по 20 всё равно есть слот."""
    s = get_settings()
    monkeypatch.setattr(s, "feed_explore_epsilon", 0.02)  # ⌈1/ε⌉ = 50 > 20
    positions = feed_deck.explore_pin_positions(s, deck_len=200)
    for page in range(10):
        assert any(page * 20 <= p < (page + 1) * 20 for p in positions), page


def test_build_deck_sorts_by_score_len_preserved() -> None:
    """§9: сборка сортирует по deck_score и ничего не выкидывает — len(deck) == len(candidates)
    («не скрывать — сортировать», §12.6)."""
    s = get_settings()
    cands = [
        DeckCandidate(id=1, feed_score=45.0, group_key="BOTTOMS"),
        DeckCandidate(id=2, feed_score=50.0, group_key="TOPS"),
        DeckCandidate(id=3, feed_score=40.0, group_key="BOTTOMS"),
        DeckCandidate(id=4, feed_score=10.0, group_key="TOPS"),
    ]
    deck = feed_deck.build_deck(s, cands, affinity={"BOTTOMS": 1.0})
    assert len(deck.ids) == len(cands)  # сортировка — не фильтр
    assert deck.ids == [1, 3, 2, 4]  # аффинность (+w_pers=12) подняла BOTTOMS 40 над TOPS 50


def test_build_deck_pins_explore_without_dupes() -> None:
    """§4: ε-пины — перестановка (кандидат, уже сидящий в колоде, не дублируется), за-кэпный
    ε-кандидат ВЛИВАЕТСЯ; пиновые id попадают в explore_ids."""
    s = get_settings()
    cands = [DeckCandidate(id=i, feed_score=100.0 - i, group_key="TOPS") for i in range(1, 9)]
    inside = cands[-1]  # уже в кандидатах (низкий скор)
    outside = DeckCandidate(id=99, feed_score=1.0, group_key="TOPS")  # мимо кэпа, из полного пула
    deck = feed_deck.build_deck(s, cands, affinity={}, explore=[inside, outside])
    assert len(deck.ids) == len(set(deck.ids)) == 9  # без дублей; outside влит
    assert deck.ids[5] == inside.id  # первый пин — позиция 5
    assert deck.ids[8] == outside.id  # второй пин (12) клэмпнут в конец короткой колоды
    assert set(deck.explore_ids) == {inside.id, outside.id}
    assert deck.herfindahl20 == pytest.approx(1.0)  # одна группа → монитор пузыря на максимуме


# ── Deck-ветка API: порядок, курсор, добор, санитария ───────────────────────────────────────


async def test_deck_order_and_snapshot(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000001")
    viewer = await _user(sm, "+79996000002")
    cid = await _category(sm)
    low = await _item(sm, owner=owner, cid=cid, score=10.0)
    high = await _item(sm, owner=owner, cid=cid, score=90.0)
    mid = await _item(sm, owner=owner, cid=cid, score=50.0)
    resp = await api.get("/items/feed", headers=_auth(viewer))
    assert resp.status_code == 200, resp.text
    assert [it["id"] for it in resp.json()] == [high, mid, low]
    # Снапшот в Valkey — LIST id в порядке колоды.
    assert await r.lrange(feed_deck.deck_key(viewer), 0, -1) == [str(high), str(mid), str(low)]  # type: ignore[misc]


async def test_deck_cursor_continuation_no_dupes(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§6 ступень 2: cursor=id → LPOS → продолжение; страницы не пересекаются."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000010")
    viewer = await _user(sm, "+79996000011")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    resp1 = await api.get("/items/feed?limit=2", headers=_auth(viewer))
    page1 = [it["id"] for it in resp1.json()]
    assert page1 == [a, b]
    resp2 = await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))
    page2 = [it["id"] for it in resp2.json()]
    assert page2 == [c]
    assert set(page1).isdisjoint(page2)


async def test_deck_hydration_refills_after_dead_ids(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§9: дека без дублей, включая добор после умерших id — вещь, ушедшая из ACTIVE между
    сборкой и показом, не отдаётся, страница добирается следующими id."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000020")
    viewer = await _user(sm, "+79996000021")
    cid = await _category(sm)
    ids = [await _item(sm, owner=owner, cid=cid, score=90.0 - i) for i in range(5)]
    assert (await api.get("/items/feed?limit=2", headers=_auth(viewer))).status_code == 200
    # Вторая по порядку из ЕЩЁ не показанных умирает (кто-то попросил вещь).
    await _set_status(sm, ids[2], ItemStatus.PENDING_ACCEPTANCE)
    resp2 = await api.get(f"/items/feed?limit=2&cursor={ids[1]}", headers=_auth(viewer))
    page2 = [it["id"] for it in resp2.json()]
    assert page2 == [ids[3], ids[4]]  # ids[2] выпал, добор дотянул до limit
    assert ids[2] not in page2


async def test_deck_hydration_sanitizes_needs_review(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§9: hydration-санитария — NEEDS_REVIEW между сборкой и показом не отдаётся."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000030")
    viewer = await _user(sm, "+79996000031")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    assert (await api.get("/items/feed?limit=1", headers=_auth(viewer))).status_code == 200
    await _set_status(sm, b, ItemStatus.NEEDS_REVIEW)
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={a}", headers=_auth(viewer))).json()
    ]
    assert b not in page2 and page2 == []


async def test_deck_second_device_excludes_swiped(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§5 «два устройства»: свайп на устройстве A вычищается hydration-анти-джойном на B —
    колода общая, пересборки нет, свайпнутое не показывается."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000040")
    viewer = await _user(sm, "+79996000041")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    resp1 = await api.get("/items/feed?limit=1", headers=_auth(viewer))
    assert [it["id"] for it in resp1.json()] == [a]
    # Устройство A свайпает b влево; снапшот НЕ трогается (иммутабелен).
    left = await api.post("/swipes/left", json={"item_id": b}, headers=_auth(viewer))
    assert left.status_code == 204
    assert str(b) in await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    # Устройство B продолжает по тому же курсору — b вычищен анти-джойном, добор дал c.
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={a}", headers=_auth(viewer))).json()
    ]
    assert page2 == [c]


# ── ε-квота (§4) ────────────────────────────────────────────────────────────────────────────


async def test_deck_explore_quota_cold_pinned(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§9: ε-квота занята при наличии холодных вещей. Холодная вещь пинится на позицию 5
    (первый слот при ε=0.15); ε-кандидаты берутся из полного пула без исключений."""
    _deck_on(monkeypatch)  # дефолтный ε=0.15
    owner = await _user(sm, "+79996000050")
    viewer = await _user(sm, "+79996000051")
    tops = await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    warm = [await _item(sm, owner=owner, cid=tops, score=90.0 - i) for i in range(8)]
    cold = await _item(sm, owner=owner, cid=tops, score=5.0, impressions=0)

    ids = [it["id"] for it in (await api.get("/items/feed?limit=20", headers=_auth(viewer))).json()]
    assert ids[5] == cold  # холодная — в первом ε-слоте
    assert len(ids) == len(warm) + 1  # ничего не скрыто
    explore_set = await r.smembers(feed_deck.deck_explore_key(viewer))  # type: ignore[misc]
    assert explore_set == {str(cold)}  # ε-набор — ровно вставшие в пины


# ── FAIR растворён (§4) и флаг OFF = legacy (§6) ────────────────────────────────────────────


async def test_deck_fair_present_include_worn_ignored(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§9: FAIR присутствует в дефолтной колоде — FAIR-гейт растворён в сортировке;
    include_worn принимается и игнорируется."""
    _deck_on(monkeypatch, epsilon=0.0)
    monkeypatch.setattr(get_settings(), "feed_fair_blend_min", 1)  # в legacy FAIR был бы отсечён
    owner = await _user(sm, "+79996000070")
    viewer = await _user(sm, "+79996000071")
    cid = await _category(sm)
    fresh1 = await _item(sm, owner=owner, cid=cid, score=90.0)
    fresh2 = await _item(sm, owner=owner, cid=cid, score=80.0)
    fair = await _item(sm, owner=owner, cid=cid, score=70.0, condition=ItemCondition.FAIR)
    ids = [it["id"] for it in (await api.get("/items/feed", headers=_auth(viewer))).json()]
    assert fair in ids and ids == [fresh1, fresh2, fair]
    # include_worn=true → тот же ответ (параметр игнорируется, не 422 и не другая ветка).
    ids2 = [
        it["id"]
        for it in (await api.get("/items/feed?include_worn=true", headers=_auth(viewer))).json()
    ]
    assert ids2 == ids


async def test_deck_flag_off_is_legacy_bit_for_bit(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§9: флаг OFF (дефолт) → legacy бит-в-бит: FAIR-гейт действует, ranked-порядок прежний,
    ни одного deck-ключа в Valkey не появляется."""
    monkeypatch.setattr(get_settings(), "feed_fair_blend_min", 1)
    owner = await _user(sm, "+79996000080")
    viewer = await _user(sm, "+79996000081")
    cid = await _category(sm)
    fresh1 = await _item(sm, owner=owner, cid=cid, score=50.0)
    fresh2 = await _item(sm, owner=owner, cid=cid, score=90.0)
    await _item(sm, owner=owner, cid=cid, score=70.0, condition=ItemCondition.FAIR)
    ids = [it["id"] for it in (await api.get("/items/feed", headers=_auth(viewer))).json()]
    assert ids == [fresh2, fresh1]  # FAIR отсечён legacy-гейтом; порядок — keyset по feed_score
    assert await r.keys("feed:deck:*") == []  # колода не собиралась и не наследила


# ── Лесенка §6: протухший ключ, пропавший id, Valkey down ──────────────────────────────────


async def test_deck_expired_key_rebuilds_and_continues(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§6 ступень 3: ключ протух / Valkey рестартнул → пересборка, LPOS по новой колоде —
    продолжение почти бесшовно."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000090")
    viewer = await _user(sm, "+79996000091")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    assert (await api.get("/items/feed?limit=2", headers=_auth(viewer))).status_code == 200
    await r.delete(
        feed_deck.deck_key(viewer),
        feed_deck.deck_explore_key(viewer),
        feed_deck.deck_built_at_key(viewer),
    )
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))).json()
    ]
    assert page2 == [c]  # b нашёлся в свежей колоде → продолжили после него
    assert a not in page2
    assert await r.exists(feed_deck.deck_key(viewer))  # снапшот пересобран


async def test_deck_dead_cursor_serves_from_top(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§6 ступень 4: id курсора в новой колоде не найден (вещь умерла) → отдать с позиции 0.
    H6: минус отданное — показанные-но-нерешённые карты второй раз не приходят."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000100")
    viewer = await _user(sm, "+79996000101")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    assert (await api.get("/items/feed?limit=2", headers=_auth(viewer))).status_code == 200
    await r.delete(feed_deck.deck_key(viewer), feed_deck.deck_built_at_key(viewer))
    await _set_status(sm, b, ItemStatus.WITHDRAWN)  # курсорная вещь умерла
    page = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))).json()
    ]
    assert page == [c] and a not in page  # с нуля новой колоды, без мёртвой b и отданной a


async def test_deck_alive_key_missing_id_serves_from_top(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§6 ступень 4 (вариант «ключ жив»): колода пересобрана без курсорной вещи (другое
    устройство) → LPOS None при живом ключе → с позиции 0 минус отданное (H6), не 500."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000110")
    viewer = await _user(sm, "+79996000111")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    assert (await api.get("/items/feed?limit=2", headers=_auth(viewer))).status_code == 200
    # «Пересборка» другим устройством без b.
    await r.lrem(feed_deck.deck_key(viewer), 0, str(b))  # type: ignore[misc]
    page = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))).json()
    ]
    assert page == [c] and a not in page  # a уже в буфере клиента — второй раз не приходит


async def test_deck_scope_change_between_devices_rebuilds(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ревью 2026-08-28 (последняя отложенная находка): колода одна на юзера, а фильтры —
    per-запросные. Курсорная страница с ДРУГИМИ фильтрами обязана пересобрать колоду под свой
    скоуп (подпись не совпала → ступень 3), а не гидрировать чужую в пустоту — иначе телефон в
    SWAP Kids видел «Пока всё» при живом детском стоке, стоило планшету открыть обычную ленту."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000200")
    viewer = await _user(sm, "+79996000201")
    kids_cid = await _category(sm, key="KIDS_ALL", group="KIDS")
    cid = await _category(sm)
    k1 = await _item(sm, owner=owner, cid=kids_cid, score=90.0)
    k2 = await _item(sm, owner=owner, cid=kids_cid, score=80.0)
    a = await _item(sm, owner=owner, cid=cid, score=70.0)
    # Устройство A: детский режим, первая страница — колода собрана под KIDS.
    resp1 = await api.get("/items/feed?limit=1&groups=KIDS", headers=_auth(viewer))
    assert [it["id"] for it in resp1.json()] == [k1]
    # Устройство B: обычная лента — колода перезаписана БЕЗ детского стока вовсе.
    assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    deck_now = await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    assert str(a) in deck_now and str(k1) not in deck_now
    # Устройство A продолжает пагинацию: подпись скоупа чужая → пересборка под KIDS, k1 найден
    # в свежей колоде → бесшовное продолжение вместо пустой страницы.
    resp2 = await api.get(f"/items/feed?limit=2&cursor={k1}&groups=KIDS", headers=_auth(viewer))
    assert [it["id"] for it in resp2.json()] == [k2]


async def test_ranked_legacy_survives_valkey_down(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deck-spec §0 п.7: незащищённые smembers/sadd 500-или ranked-ленту без Valkey — теперь
    best-effort, лента отвечает 200 (деградация: возможен повтор explore-карты)."""
    owner = await _user(sm, "+79996000120")
    viewer = await _user(sm, "+79996000121")
    cid = await _category(sm)
    hi = await _item(sm, owner=owner, cid=cid, score=90.0)
    lo = await _item(sm, owner=owner, cid=cid, score=10.0, impressions=0)  # explore-кандидат
    app.dependency_overrides[get_redis] = lambda: _DownRedis()
    resp = await api.get("/items/feed", headers=_auth(viewer))
    assert resp.status_code == 200, resp.text
    ids = [it["id"] for it in resp.json()]
    assert hi in ids and lo in ids  # ranked + explore отработали без Valkey


async def test_deck_valkey_down_falls_back_to_legacy(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§6 ступень 5: Valkey недоступен целиком → deck-ветка отдаёт None → фолбэк на
    legacy-keyset, не 500 (обязательный тест спеки)."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000130")
    viewer = await _user(sm, "+79996000131")
    cid = await _category(sm)
    hi = await _item(sm, owner=owner, cid=cid, score=90.0)
    lo = await _item(sm, owner=owner, cid=cid, score=10.0)
    app.dependency_overrides[get_redis] = lambda: _DownRedis()
    resp = await api.get("/items/feed", headers=_auth(viewer))
    assert resp.status_code == 200, resp.text
    assert [it["id"] for it in resp.json()] == [hi, lo]  # legacy-keyset порядок


# ── TTL (§5) ────────────────────────────────────────────────────────────────────────────────


async def test_deck_ttl_set_on_every_key(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§9: TTL проставлен на КАЖДОМ deck-ключе — Valkey общий с ARQ-брокером, eviction
    включать нельзя, утечка ключей = рост до OOM рядом с брокером."""
    _deck_on(monkeypatch)  # ε дефолтный — чтобы existовал и explore-ключ
    owner = await _user(sm, "+79996000140")
    viewer = await _user(sm, "+79996000141")
    cid = await _category(sm)
    for i in range(7):
        await _item(sm, owner=owner, cid=cid, score=90.0 - i)
    await _item(sm, owner=owner, cid=cid, score=5.0, impressions=0)  # холодная → ε-набор непуст
    assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    ttl_deck = await r.ttl(feed_deck.deck_key(viewer))
    ttl_explore = await r.ttl(feed_deck.deck_explore_key(viewer))
    ttl_built = await r.ttl(feed_deck.deck_built_at_key(viewer))
    max_ttl = get_settings().feed_deck_ttl_sec
    assert 0 < ttl_deck <= max_ttl
    assert 0 < ttl_explore <= max_ttl
    assert 0 < ttl_built <= max_ttl
    assert await r.exists(feed_deck.deck_tmp_key(viewer)) == 0  # tmp не пережил RENAME


# ── Рантайм-вливание новых вещей (§5) ───────────────────────────────────────────────────────


async def test_deck_runtime_merge_inserts_new_item(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§5 (owner 2026-08-28): вещь, активированная после сборки, вливается на границе страницы
    в НЕПОКАЗАННУЮ зону по своему скору — без действий юзера и без дублей."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000150")
    viewer = await _user(sm, "+79996000151")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    d = await _item(sm, owner=owner, cid=cid, score=60.0)
    resp1 = await api.get("/items/feed?limit=2", headers=_auth(viewer))
    assert [it["id"] for it in resp1.json()] == [a, b]
    fresh = await _item(sm, owner=owner, cid=cid, score=100.0)  # активирована ПОСЛЕ сборки
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))).json()
    ]
    assert page2 == [fresh, c]  # скор 100 > c(70) → LINSERT перед c, в непоказанную зону
    deck = await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    assert deck == [str(a), str(b), str(fresh), str(c), str(d)]
    # Метка сдвинута: следующая граница страницы вещь повторно НЕ вливает.
    page3 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=3&cursor={c}", headers=_auth(viewer))).json()
    ]
    assert page3 == [d]
    assert (await r.lrange(feed_deck.deck_key(viewer), 0, -1)).count(str(fresh)) == 1  # type: ignore[misc]


async def test_deck_merge_lock_skips_concurrent_merge(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ревью 2026-08-28: merge — check-then-act (LRANGE-чек и LINSERT разделены DB-запросами),
    два конкурентных merge вставляли одну свежую вещь дважды. Лок NX EX сериализует: чужой лок
    → merge пропущен (вещь придёт следующей границей), после освобождения — вливается ровно
    один раз."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000180")
    viewer = await _user(sm, "+79996000181")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    d = await _item(sm, owner=owner, cid=cid, score=60.0)
    assert [
        it["id"] for it in (await api.get("/items/feed?limit=2", headers=_auth(viewer))).json()
    ] == [a, b]
    fresh = await _item(sm, owner=owner, cid=cid, score=100.0)  # активирована ПОСЛЕ сборки
    # «Merge второго устройства в полёте»: лок занят → эта граница страницы вливание пропускает.
    await r.set(feed_deck.deck_merge_lock_key(viewer), "1", ex=30)
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))).json()
    ]
    assert page2 == [c, d]  # без fresh — и без дубля
    assert str(fresh) not in await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    # Лок освободился (держатель закончил/умер по TTL) → следующая граница вливает один раз.
    await r.delete(feed_deck.deck_merge_lock_key(viewer))
    page3 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=3&cursor={d}", headers=_auth(viewer))).json()
    ]
    assert page3 == [fresh]
    assert (await r.lrange(feed_deck.deck_key(viewer), 0, -1)).count(str(fresh)) == 1  # type: ignore[misc]


async def test_deck_hydration_drops_list_duplicates(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ревью 2026-08-28, страховочный слой к локу merge: даже если дубль каким-то путём попал в
    LIST, до экрана он не доезжает — seen-set в _hydrate."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000190")
    viewer = await _user(sm, "+79996000191")
    cid = await _category(sm)
    a = await _item(sm, owner=owner, cid=cid, score=90.0)
    b = await _item(sm, owner=owner, cid=cid, score=80.0)
    c = await _item(sm, owner=owner, cid=cid, score=70.0)
    assert [
        it["id"] for it in (await api.get("/items/feed?limit=1", headers=_auth(viewer))).json()
    ] == [a]
    await r.rpush(feed_deck.deck_key(viewer), str(b))  # type: ignore[misc] # дубль b в хвосте LIST
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=10&cursor={a}", headers=_auth(viewer))).json()
    ]
    assert page2 == [b, c]  # b один раз, несмотря на два вхождения в снапшоте


async def test_deck_merge_sets_ttl_and_never_resurrects_dead_deck(
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
) -> None:
    """Ревью 2026-08-28: RPUSH/LINSERT в merge могли пересоздать deck-ключ, чей TTL истёк уже
    внутри окна merge, — БЕЗ TTL (Valkey общий с ARQ-брокером, eviction включать нельзя —
    бессмертный ключ = утечка до OOM). После вставок merge ставит EXPIRE безусловно; мёртвую
    колоду (ключ истёк до merge) он не воскрешает вовсе."""
    s = get_settings()
    owner = await _user(sm, "+79996000200")
    viewer = await _user(sm, "+79996000201")
    cid = await _category(sm)
    await _item(sm, owner=owner, cid=cid, score=90.0)
    await _item(sm, owner=owner, cid=cid, score=80.0)
    scope = [Item.status == ItemStatus.ACTIVE]
    async with sm() as db:
        assert await feed_deck.build_snapshot(db, r, s, user_id=viewer, scope=scope) is not None
    fresh = await _item(sm, owner=owner, cid=cid, score=100.0)  # активирована после метки
    # Смоделировать «TTL истёк внутри окна merge»: снять TTL — merge обязан его восстановить.
    await r.persist(feed_deck.deck_key(viewer))
    await r.persist(feed_deck.deck_built_at_key(viewer))
    async with sm() as db:
        await feed_deck.merge_new_items(db, r, s, user_id=viewer, scope=scope, unseen_from=0)
    assert str(fresh) in await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    assert 0 < await r.ttl(feed_deck.deck_key(viewer)) <= s.feed_deck_ttl_sec
    assert 0 < await r.ttl(feed_deck.deck_built_at_key(viewer)) <= s.feed_deck_ttl_sec
    assert await r.exists(feed_deck.deck_merge_lock_key(viewer)) == 0  # лок освобождён
    # Колода умерла ДО merge (остался только built_at) → вливать некуда, ключ не пересоздаётся.
    await r.delete(feed_deck.deck_key(viewer))
    await _item(sm, owner=owner, cid=cid, score=95.0)
    async with sm() as db:
        await feed_deck.merge_new_items(db, r, s, user_id=viewer, scope=scope, unseen_from=0)
    assert await r.exists(feed_deck.deck_key(viewer)) == 0


# ── Обогащение сигнала при ack свайпа (§12) ────────────────────────────────────────────────


async def test_deck_swipe_ack_enriches_position_and_explore(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§12 пп.1-2: при ack свайпа в deck-режиме сервер пишет deck_position (LPOS в момент ack)
    и explore (принадлежность ε-набору) в строку item_interactions."""
    _deck_on(monkeypatch)  # ε дефолтный: холодная вещь пинится на позицию 5
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    owner = await _user(sm, "+79996000160")
    viewer = await _user(sm, "+79996000161", opt_in=True)
    cid = await _category(sm)
    warm = [await _item(sm, owner=owner, cid=cid, score=90.0 - i) for i in range(8)]
    cold = await _item(sm, owner=owner, cid=cid, score=5.0, impressions=0)
    ids = [it["id"] for it in (await api.get("/items/feed?limit=20", headers=_auth(viewer))).json()]
    assert ids[0] == warm[0] and ids[5] == cold
    # Органическая вершина колоды → deck_position=0, explore=False.
    assert (
        await api.post("/swipes/right", json={"item_id": warm[0]}, headers=_auth(viewer))
    ).status_code == 204
    # ε-пин → deck_position=5, explore=True.
    assert (
        await api.post("/swipes/left", json={"item_id": cold}, headers=_auth(viewer))
    ).status_code == 204
    async with sm() as s:
        rows = {
            row.item_id: row
            for row in (
                await s.execute(select(ItemInteraction).where(ItemInteraction.user_id == viewer))
            ).scalars()
        }
    assert rows[warm[0]].deck_position == 0 and rows[warm[0]].explore is False
    assert rows[cold].deck_position == 5 and rows[cold].explore is True


async def test_legacy_swipe_leaves_deck_marks_null(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§12: в legacy-режиме (deck OFF) deck_position/explore остаются NULL."""
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    owner = await _user(sm, "+79996000170")
    viewer = await _user(sm, "+79996000171", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, owner=owner, cid=cid, score=50.0)
    assert (
        await api.post("/swipes/right", json={"item_id": item}, headers=_auth(viewer))
    ).status_code == 204
    async with sm() as s:
        row = (
            await s.execute(select(ItemInteraction).where(ItemInteraction.user_id == viewer))
        ).scalar_one()
    assert row.deck_position is None and row.explore is None


# ── Shadow-режим (§9 фаза 1) и Herfindahl-монитор ──────────────────────────────────────────


async def test_shadow_builds_snapshot_serves_legacy(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """§9 фаза 1: shadow на page-1 собирает колоду и снапшот, отдаёт LEGACY-ответ и логирует
    латентность/overlap@20/Herfindahl/FAIR-долю."""
    monkeypatch.setattr(get_settings(), "feed_deck_shadow", True)
    monkeypatch.setattr(get_settings(), "feed_explore_epsilon", 0.0)
    monkeypatch.setattr(get_settings(), "feed_fair_blend_min", 1)
    owner = await _user(sm, "+79996000180")
    viewer = await _user(sm, "+79996000181")
    cid = await _category(sm)
    fresh1 = await _item(sm, owner=owner, cid=cid, score=90.0)
    fresh2 = await _item(sm, owner=owner, cid=cid, score=50.0)
    fair = await _item(sm, owner=owner, cid=cid, score=70.0, condition=ItemCondition.FAIR)
    with caplog.at_level(logging.INFO):
        resp = await api.get("/items/feed", headers=_auth(viewer))
    assert resp.status_code == 200
    ids = [it["id"] for it in resp.json()]
    assert ids == [fresh1, fresh2]  # ответ — legacy: FAIR-гейт ДЕЙСТВУЕТ (deck его растворил бы)
    deck = await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
    assert str(fair) in deck and len(deck) == 3  # а снапшот колоды собран, и FAIR в нём есть
    shadow_logs = [rec.message for rec in caplog.records if "feed-deck shadow" in rec.message]
    assert shadow_logs and "overlap@20=2/2" in shadow_logs[0]


async def test_herfindahl_warning_on_single_group(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """§9/§12 п.4: Herfindahl топ-20 считается при КАЖДОЙ сборке; > 0.60 → warning-лог
    (одна группа → H = 1.0). Но только на колоде, где топ-20 вообще есть: на двух карточках
    H = 1.0 по арифметике, и такой warning 112 раз за две недели сработал на `deck=1`
    (разбор логов 2026-09-17), похоронив монитор в шуме."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000190")
    viewer = await _user(sm, "+79996000191")
    cid = await _category(sm)
    await _item(sm, owner=owner, cid=cid, score=90.0)
    await _item(sm, owner=owner, cid=cid, score=80.0)
    with caplog.at_level(logging.WARNING, logger="app.services.feed_deck"):
        assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    # Две карточки одной группы: метрика в строке техметрик есть, warning'а про пузырь нет.
    assert not any(
        rec.levelno == logging.WARNING and "пузырь" in rec.message for rec in caplog.records
    )


async def test_herfindahl_warning_fires_on_full_single_group_deck(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Двадцать карточек одной группы — вот это уже пузырь, и монитор обязан кричать.
    Отдельный тест, а не второй запрос в предыдущем: снапшот колоды живёт `feed_deck_ttl_sec`,
    и повторный GET отдал бы кэш, собранный из двух карточек."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000192")
    viewer = await _user(sm, "+79996000193")
    cid = await _category(sm)
    for i in range(20):
        await _item(sm, owner=owner, cid=cid, score=90.0 - i)
    with caplog.at_level(logging.WARNING, logger="app.services.feed_deck"):
        assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    assert any(rec.levelno == logging.WARNING and "пузырь" in rec.message for rec in caplog.records)


def _metrics_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Строки техметрик сборки: namespace — `feed-deck <слово>:` (пробел после `feed-deck`),
    ровно то, что владелец достаёт из прода `grep 'feed-deck '`. Warning'и модуля пишутся как
    `feed-deck:` (двоеточие вплотную) и в выборку не попадают."""
    return [rec.message for rec in caplog.records if rec.message.startswith("feed-deck ")]


async def test_live_deck_logs_build_metrics(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Правка 2026-09-01: техметрики сборки пишутся и в БОЕВОМ режиме. До неё их эмитила одна
    только shadow-ветка `api/items.py` под условием `not deck_mode` — флип `feed_deck_enabled`
    гасил поток вместе с ней, и новый алгоритм поехал бы к людям вслепую."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79996000200")
    viewer = await _user(sm, "+79996000201")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    bottoms = await _category(sm, "BOTTOMS_JEANS", "BOTTOMS")
    await _item(sm, owner=owner, cid=tops, score=90.0)
    await _item(sm, owner=owner, cid=bottoms, score=80.0)  # две группы → H = 0.5, без warning
    with caplog.at_level(logging.INFO):
        assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    lines = _metrics_lines(caplog)
    assert len(lines) == 1  # одна сборка — одна строка
    assert lines[0].startswith(f"feed-deck build: user={viewer} build_ms=")
    assert "herfindahl20=0.500 fair20=0.00 deck=2" in lines[0]
    # overlap@20 сравнивает колоду с legacy-выдачей, а в бою legacy-запрос не выполняется —
    # единственная метрика shadow-строки, которой в боевой взяться неоткуда.
    assert "overlap@20" not in lines[0]


async def test_shadow_logs_single_metrics_line(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Обратная сторона той же правки: shadow НЕ задваивает строки. Общая строка гасится
    (`log_metrics=False`), печатается одна shadow-строка того же формата плюс overlap@20 —
    формат не менялся, четырёхдневная выгрузка «до флипа» остаётся сравнимой."""
    monkeypatch.setattr(get_settings(), "feed_deck_shadow", True)
    monkeypatch.setattr(get_settings(), "feed_explore_epsilon", 0.0)
    owner = await _user(sm, "+79996000210")
    viewer = await _user(sm, "+79996000211")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    bottoms = await _category(sm, "BOTTOMS_JEANS", "BOTTOMS")
    await _item(sm, owner=owner, cid=tops, score=90.0)
    await _item(sm, owner=owner, cid=bottoms, score=80.0)
    with caplog.at_level(logging.INFO):
        assert (await api.get("/items/feed", headers=_auth(viewer))).status_code == 200
    lines = _metrics_lines(caplog)
    assert len(lines) == 1  # НЕ две: build-строка и shadow-строка не сосуществуют
    assert lines[0].startswith(f"feed-deck shadow: user={viewer} build_ms=")
    assert "overlap@20=2/2 herfindahl20=0.500 fair20=0.00 deck=2" in lines[0]


# ── Сессионный буст (feed-signals §12.4, за флагом) ────────────────────────────────────────


async def test_session_boost_off_by_default_no_writes(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
) -> None:
    """§12.4: дефолт OFF — свайп не оставляет ни ключа сессии, ни строк interactions
    (мастер-флаг сигналов тоже выключен) — файрвол-тест №2 обеднённый до дефолта."""
    owner = await _user(sm, "+79996000200")
    viewer = await _user(sm, "+79996000201")
    cid = await _category(sm)
    item = await _item(sm, owner=owner, cid=cid, score=50.0)
    assert (
        await api.post("/swipes/right", json={"item_id": item}, headers=_auth(viewer))
    ).status_code == 204
    assert await r.exists(feed_deck.sess_key(viewer)) == 0
    async with sm() as s:
        assert (await s.execute(select(ItemInteraction))).first() is None


async def test_session_boost_events_and_firewall(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§12.4 (флаг ON): favorite +2, быстрый left −1, медленный left — не событие; в hash —
    ТОЛЬКО group_key → счёт (файрвол №1: никакой телеметрии), счётчики не текут в
    item_interactions (файрвол №2 — сбор сигналов выключен)."""
    monkeypatch.setattr(get_settings(), "feed_sess_enabled", True)
    owner = await _user(sm, "+79996000210")
    viewer = await _user(sm, "+79996000211")
    cid = await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    a = await _item(sm, owner=owner, cid=cid, score=50.0)
    b = await _item(sm, owner=owner, cid=cid, score=40.0)
    c = await _item(sm, owner=owner, cid=cid, score=30.0)
    assert (
        await api.post("/swipes/right", json={"item_id": a}, headers=_auth(viewer))
    ).status_code == 204
    raw = await r.hgetall(feed_deck.sess_key(viewer))  # type: ignore[misc]
    assert set(raw) == {"TOPS"}  # файрвол №1: только group_key, ни dwell, ни item_id
    assert float(raw["TOPS"].split("|")[0]) == pytest.approx(2.0)  # favorite +2
    # Быстрый left (<1.2с) → −1; медленный — не событие.
    assert (
        await api.post("/swipes/left", json={"item_id": b, "dwell_ms": 400}, headers=_auth(viewer))
    ).status_code == 204
    raw = await r.hgetall(feed_deck.sess_key(viewer))  # type: ignore[misc]
    assert float(raw["TOPS"].split("|")[0]) == pytest.approx(1.0, abs=0.01)
    assert (
        await api.post("/swipes/left", json={"item_id": c, "dwell_ms": 5000}, headers=_auth(viewer))
    ).status_code == 204
    raw = await r.hgetall(feed_deck.sess_key(viewer))  # type: ignore[misc]
    assert float(raw["TOPS"].split("|")[0]) == pytest.approx(1.0, abs=0.01)
    assert 0 < await r.ttl(feed_deck.sess_key(viewer)) <= get_settings().feed_sess_ttl_sec
    async with sm() as s:  # файрвол №2: счётчики сессии не пишутся в interactions
        assert (await s.execute(select(ItemInteraction))).first() is None


async def test_session_boost_decay_and_clamp(
    sm: async_sessionmaker[AsyncSession], r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§12.4: клэмп [−6, +8] и lazy-decay 2^(−Δмин/15) на чтении."""
    monkeypatch.setattr(get_settings(), "feed_sess_enabled", True)
    s_cfg = get_settings()
    owner = await _user(sm, "+79996000220")
    viewer = await _user(sm, "+79996000221")
    cid = await _category(sm)
    item = await _item(sm, owner=owner, cid=cid, score=50.0)
    async with sm() as s:
        for _ in range(3):  # 3 × (+4) → клэмп на +8
            await feed_deck.session_bump_for_item(
                s, r, s_cfg, user_id=viewer, item_id=item, delta=feed_deck.SESS_REQUEST_DELTA
            )
    boost = await feed_deck.session_boost(r, s_cfg, user_id=viewer)
    assert boost["TOPS"] == pytest.approx(8.0, abs=0.05)
    # Пишем полураспад-старую метку руками: чтение обязано вернуть половину.
    await r.hset(feed_deck.sess_key(viewer), "TOPS", f"8.0|{time.time() - 15 * 60:.3f}")  # type: ignore[misc]
    boost = await feed_deck.session_boost(r, s_cfg, user_id=viewer)
    assert boost["TOPS"] == pytest.approx(4.0, abs=0.05)


# ── B-85 (хвост): колода наследует скоуп ленты ───────────────────────────────────────────────


async def test_deck_scope_drops_items_of_deleted_owner(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B-85: `deck_scope = list(base_where)`, поэтому клауза «владелец не удалён» должна попадать
    и в сборку колоды, и в её гидрацию — иначе снапшот и лента разошлись бы, и вещь ушедшего
    владельца доезжала бы до экрана из кэша Valkey уже после того, как исчезла из ленты.

    Проверяются ОБА конца §5. Гидрация — обязательно по курсору: page-1 (cursor=None) — это
    ступень 1, полная пересборка, и на ней снапшот проверить нечем."""
    _deck_on(monkeypatch, epsilon=0.0)
    ghost = await _user(sm, "+79996085001")
    alive = await _user(sm, "+79996085002")
    viewer = await _user(sm, "+79996085003")
    cid = await _category(sm)
    head = await _item(sm, owner=alive, cid=cid, score=90.0)
    doomed = await _item(sm, owner=ghost, cid=cid, score=80.0)
    tail = await _item(sm, owner=alive, cid=cid, score=70.0)

    first = await api.get("/items/feed?limit=1", headers=_auth(viewer))
    assert [it["id"] for it in first.json()] == [head]
    assert await r.lrange(feed_deck.deck_key(viewer), 0, -1) == [  # type: ignore[misc]
        str(head),
        str(doomed),
        str(tail),
    ]

    async with sm() as s, s.begin():
        u = await s.get(User, ghost)
        assert u is not None
        u.deleted_at = datetime.now(UTC)

    # Ступень 2 (гидрация живого снапшота): id остался в LIST, на страницу не выходит — ровно
    # как у любой умершей вещи, добор дотягивает следующим id.
    page2 = await api.get(f"/items/feed?limit=5&cursor={head}", headers=_auth(viewer))
    assert [it["id"] for it in page2.json()] == [tail]
    assert str(doomed) in await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]

    # Ступень 1 (свежая сборка) — вещи нет уже и в кандидатах, то есть в самом снапшоте.
    rebuilt = await api.get("/items/feed", headers=_auth(viewer))
    assert [it["id"] for it in rebuilt.json()] == [head, tail]
    assert str(doomed) not in await r.lrange(feed_deck.deck_key(viewer), 0, -1)  # type: ignore[misc]
