"""Колода Даром после аудита ленты 2026-09-25 (план docs/feed-algorithm-plan-2026-09-25.md, Ф0b):
тесты на ЭФФЕКТ по критериям приёмки пунктов H6, M2, M3, L10, L26.

- H6: после паузы дольше TTL колоды — ноль дублей без клиентского дедупа, первая карточка =
  топ новой колоды без отданного;
- M2: лайк меняет порядок следующей свежей колоды без ожидания кэша 120 с; пустой профиль не
  кэшируется; отозванная заявка в плюс не идёт;
- M3: десяток детских лайков не меняет взрослые бусты;
- L10: свежий топ не уходит глубже позиции 20; ε есть на глубине 100;
- L26: вещь, вернувшаяся в ACTIVE, вливается в живую колоду.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealCancelReason, DealStatus, ItemCondition, ItemStatus
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import feed_deck
from app.services.feed_deck import DeckCandidate


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Москва", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession], key: str, group: str) -> int:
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
    impressions: int = 10,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            photos=["items/x.jpg"],
            title="Вещь",
            district="Москва",
        )
        s.add(it)
        await s.flush()
        it.feed_score = score
        it.impressions = impressions
        if status != ItemStatus.ACTIVE:
            it.status = status
        return it.id


async def _set_status(
    sm: async_sessionmaker[AsyncSession], item_id: int, status: ItemStatus
) -> None:
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = status


@pytest.fixture(autouse=True)
def _page_20(monkeypatch: pytest.MonkeyPatch) -> None:
    """Тесты модуля написаны под страницу 20 (контракт до волны C). Страница 10 — в
    test_feed_deck_c2.py."""
    monkeypatch.setattr(get_settings(), "feed_live_page_size", 20)


@pytest_asyncio.fixture
async def r() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield client
    await client.aclose()


def _deck_on(monkeypatch: pytest.MonkeyPatch, *, epsilon: float | None = None) -> None:
    monkeypatch.setattr(get_settings(), "feed_deck_enabled", True)
    if epsilon is not None:
        monkeypatch.setattr(get_settings(), "feed_explore_epsilon", epsilon)


async def _expire_deck(r: Redis, user_id: int) -> None:
    """Пауза дольше feed_deck_ttl_sec (31 мин): все deck-ключи истекли, served-набор (24 ч) жив."""
    await r.delete(
        feed_deck.deck_key(user_id),
        feed_deck.deck_explore_key(user_id),
        feed_deck.deck_built_at_key(user_id),
        feed_deck.deck_scope_sig_key(user_id),
    )


async def _ids(api: httpx.AsyncClient, viewer: int, qs: str = "") -> list[int]:
    resp = await api.get(f"/items/feed{qs}", headers=_auth(viewer))
    assert resp.status_code == 200, resp.text
    return [it["id"] for it in resp.json()]


# ── H6: протухший курсор без дублей ─────────────────────────────────────────────────────────


async def test_h6_pause_31min_no_dupes_first_card_is_new_top(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Приёмка H6: после паузы 31 мин 0 дублей на клиенте БЕЗ дедупа (0.1.0/0.1.2), и первая
    карточка = топ новой колоды без отданного. С дефолтным ε: последняя карточка первой
    страницы — ε-пин, ровно тот случай, где прежняя ступень 3 уводила в хвост колоды."""
    _deck_on(monkeypatch)
    owner = await _user(sm, "+79997000001")
    viewer = await _user(sm, "+79997000002")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    for i in range(40):
        await _item(sm, owner=owner, cid=cid, score=90.0 - i)
    for _ in range(6):
        await _item(sm, owner=owner, cid=cid, score=1.0, impressions=0)  # холодные → ε-пины

    page1 = await _ids(api, viewer)
    assert len(page1) == 20
    # Свайпнула 15, пять карточек лежат в буфере клиента непросвайпнутыми.
    for iid in page1[:15]:
        resp = await api.post("/swipes/left", json={"item_id": iid}, headers=_auth(viewer))
        assert resp.status_code == 204
    await _expire_deck(r, viewer)
    # За паузу выложили новую сильную вещь — она обязана быть первой.
    fresh = await _item(sm, owner=owner, cid=cid, score=500.0)

    page2 = await _ids(api, viewer, f"?cursor={page1[-1]}")
    assert set(page2).isdisjoint(page1)  # ни свайпнутых, ни лежащих в буфере — 0 дублей
    assert page2[0] == fresh
    deck_now = [int(x) for x in await r.lrange(feed_deck.deck_key(viewer), 0, -1)]  # type: ignore[misc]
    top_unserved = next(i for i in deck_now if i not in set(page1))
    assert page2[0] == top_unserved  # первая = топ новой колоды без отданного


async def test_h6_served_set_is_bounded_and_expires(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """served-набор — последние 20 отданных id на линию, TTL ≤ 24 ч; первая страница (полный
    reload) начинает его заново, детский режим — своя линия."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000010")
    viewer = await _user(sm, "+79997000011")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    kids = await _category(sm, "KIDS_ALL", "KIDS")
    for i in range(45):
        await _item(sm, owner=owner, cid=cid, score=100.0 - i)
    k = await _item(sm, owner=owner, cid=kids, score=50.0)

    page1 = await _ids(api, viewer)
    page2 = await _ids(api, viewer, f"?cursor={page1[-1]}")
    key = feed_deck.served_key(viewer, feed_deck.LANE_DAROM)
    served = [int(x) for x in await r.lrange(key, 0, -1)]  # type: ignore[misc]
    assert served == page2  # последние 20 — ровно буфер клиента
    assert 0 < await r.ttl(key) <= get_settings().feed_deck_served_ttl_sec
    reloaded = await _ids(api, viewer)
    assert [int(x) for x in await r.lrange(key, 0, -1)] == reloaded  # type: ignore[misc]
    await _ids(api, viewer, "?groups=KIDS")
    assert await r.lrange(feed_deck.served_key(viewer, feed_deck.LANE_KIDS), 0, -1) == [str(k)]  # type: ignore[misc]


# ── M2 / M3: аффинность ─────────────────────────────────────────────────────────────────────


async def test_m2_like_reorders_next_fresh_deck_without_cache_wait(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Приёмка M2: лайк меняет порядок следующей свежей колоды без ожидания 120 с."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000020")
    viewer = await _user(sm, "+79997000021")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    bottoms = await _category(sm, "BOTTOMS_JEANS", "BOTTOMS")
    liked_top = await _item(sm, owner=owner, cid=tops, score=10.0)
    liked_b1 = await _item(sm, owner=owner, cid=bottoms, score=9.0)
    liked_b2 = await _item(sm, owner=owner, cid=bottoms, score=8.0)
    t = await _item(sm, owner=owner, cid=tops, score=50.0)
    b = await _item(sm, owner=owner, cid=bottoms, score=45.0)

    await api.post("/swipes/right", json={"item_id": liked_top}, headers=_auth(viewer))
    first = await _ids(api, viewer)
    assert first.index(t) < first.index(b)  # TOPS +12
    assert await r.exists(feed_deck.affinity_key(viewer))  # профиль закэширован на 120 с

    for iid in (liked_b1, liked_b2):
        resp = await api.post("/swipes/right", json={"item_id": iid}, headers=_auth(viewer))
        assert resp.status_code == 204
    second = await _ids(api, viewer)
    assert second.index(b) < second.index(t)  # BOTTOMS 1.0 против TOPS 0.5 — сразу


async def test_m2_empty_profile_not_cached(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000030")
    viewer = await _user(sm, "+79997000031")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    await _item(sm, owner=owner, cid=cid, score=50.0)
    await _ids(api, viewer)
    assert not await r.exists(feed_deck.affinity_key(viewer))


async def test_m2_receiver_withdrawn_request_not_counted(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M2: заявка, которую получательница отозвала сама, в аффинность не идёт; отказ хозяйки —
    идёт (намерение забрать было настоящим)."""
    owner = await _user(sm, "+79997000040")
    viewer = await _user(sm, "+79997000041")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    bottoms = await _category(sm, "BOTTOMS_JEANS", "BOTTOMS")
    withdrawn = await _item(sm, owner=owner, cid=tops, score=1.0)
    declined = await _item(sm, owner=owner, cid=bottoms, score=1.0)
    async with sm() as s, s.begin():
        s.add(
            Deal(
                item_id=withdrawn,
                giver_id=owner,
                receiver_id=viewer,
                status=DealStatus.CANCELLED,
                cancel_reason=DealCancelReason.RECEIVER_WITHDRAW,
            )
        )
        s.add(
            Deal(
                item_id=declined,
                giver_id=owner,
                receiver_id=viewer,
                status=DealStatus.CANCELLED,
                cancel_reason=DealCancelReason.GIVER_DECLINE,
            )
        )
    async with sm() as s:
        affinity = await feed_deck.affinity_by_group(s, viewer)
    assert affinity == {"BOTTOMS": 1.0}


async def test_m3_kids_likes_do_not_change_adult_boosts(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Приёмка M3: 10 детских лайков не меняют взрослые бусты (KIDS вне пика нормировки)."""
    owner = await _user(sm, "+79997000050")
    viewer = await _user(sm, "+79997000051")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    bottoms = await _category(sm, "BOTTOMS_JEANS", "BOTTOMS")
    kids = await _category(sm, "KIDS_ALL", "KIDS")
    adult = [
        await _item(sm, owner=owner, cid=tops, score=1.0),
        await _item(sm, owner=owner, cid=tops, score=1.0),
        await _item(sm, owner=owner, cid=bottoms, score=1.0),
    ]
    async with sm() as s, s.begin():
        for iid in adult:
            s.add(Favorite(user_id=viewer, item_id=iid))
    async with sm() as s:
        before = await feed_deck.affinity_by_group(s, viewer)
    kid_items = [await _item(sm, owner=owner, cid=kids, score=1.0) for _ in range(10)]
    async with sm() as s, s.begin():
        for iid in kid_items:
            s.add(Favorite(user_id=viewer, item_id=iid))
    async with sm() as s:
        after = await feed_deck.affinity_by_group(s, viewer)
    assert before == {"TOPS": 1.0, "BOTTOMS": 0.5}
    assert {g: v for g, v in after.items() if g != "KIDS"} == before
    assert after["KIDS"] == 1.0  # 10 против взрослого пика 2 — потолок


async def test_m3_single_kids_like_measured_by_adult_peak(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M3 (ревью): один детский лайк при живом взрослом профиле не даёт детскому полный буст —
    KIDS меряется взрослым пиком (важно, когда явный фильтр groups смешивает детское и взрослое).
    Без взрослых действий детская линия — единственная, и её значение 1.0."""
    owner = await _user(sm, "+79997000055")
    viewer = await _user(sm, "+79997000056")
    kid_only = await _user(sm, "+79997000057")
    tops = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    kids = await _category(sm, "KIDS_ALL", "KIDS")
    tops_items = [await _item(sm, owner=owner, cid=tops, score=1.0) for _ in range(4)]
    kid = await _item(sm, owner=owner, cid=kids, score=1.0)
    async with sm() as s, s.begin():
        for iid in [*tops_items, kid]:
            s.add(Favorite(user_id=viewer, item_id=iid))
        s.add(Favorite(user_id=kid_only, item_id=kid))
    async with sm() as s:
        assert await feed_deck.affinity_by_group(s, viewer) == {"TOPS": 1.0, "KIDS": 0.25}
        assert await feed_deck.affinity_by_group(s, kid_only) == {"KIDS": 1.0}


# ── L10: ε вне топа и на всю глубину ───────────────────────────────────────────────────────


async def test_l10_fresh_top_never_pinned_deep(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Приёмка L10: свежий топ не уходит глубже позиции 20. Свежие вещи холодные (0 показов),
    и прежде ε-запрос вынимал их из верха и пинил до позиции 54."""
    _deck_on(monkeypatch)
    owner = await _user(sm, "+79997000060")
    viewer = await _user(sm, "+79997000061")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    fresh_top = [
        await _item(sm, owner=owner, cid=cid, score=200.0 - i, impressions=0) for i in range(5)
    ]
    for i in range(60):
        await _item(sm, owner=owner, cid=cid, score=90.0 - i, impressions=0 if i % 3 else 10)
    for _ in range(8):  # независимые сборки — ε-выборка случайна
        await _ids(api, viewer)
        deck = [int(x) for x in await r.lrange(feed_deck.deck_key(viewer), 0, -1)]  # type: ignore[misc]
        for iid in fresh_top:
            assert deck.index(iid) < 20
        explore = {int(x) for x in await r.smembers(feed_deck.deck_explore_key(viewer))}  # type: ignore[misc]
        assert explore  # разведка при этом есть
        assert explore.isdisjoint(fresh_top)


def test_l10_explore_present_at_depth_100() -> None:
    """Приёмка L10: на глубине 100 есть ε (прежде пины кончались на 54), и пин только поднимает
    вещь — кандидат с естественной позицией выше слота в него не ставится."""
    s = get_settings()
    cands = [DeckCandidate(id=i, feed_score=1000.0 - i, group_key="TOPS") for i in range(150)]
    top = cands[0]
    cold = [c for c in cands if c.id >= 130]  # низкий скор — естественно глубоко
    deck = feed_deck.build_deck(s, cands, affinity={}, explore=[top, *cold])
    assert len(deck.ids) == 150 and len(set(deck.ids)) == 150
    assert deck.ids[0] == top.id and top.id not in deck.explore_ids  # топ не утащен вниз
    deep = [i for i, iid in enumerate(deck.ids) if iid in deck.explore_ids and i >= 100]
    assert deep  # ε на глубине 100+
    for i, iid in enumerate(deck.ids):
        if iid in deck.explore_ids:
            assert iid >= i  # естественная позиция (= id) не выше итоговой: пин только поднимает


def test_l10_deep_slot_not_starved_by_shallow_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """L10 (ревью): редкий «глубокий» ε-кандидат достаётся глубокому слоту. При обходе слотов
    сверху слот 5 забирал первую годную вещь (natural 149), и слот 145 оставался пустым — хвост
    длинной сессии опять без разведки. Кандидат natural 10 годится только в слот 5."""
    s = get_settings()
    monkeypatch.setattr(s, "feed_explore_epsilon", 1 / 140)  # шаг → страница: слоты 18, 38, …
    cands = [DeckCandidate(id=i, feed_score=1000.0 - i, group_key="TOPS") for i in range(150)]
    positions = feed_deck.explore_pin_positions(s, deck_len=150)
    assert positions == [18, 38, 58, 78, 98, 118, 138]
    deep, shallow = cands[149], cands[20]
    deck = feed_deck.build_deck(s, cands, affinity={}, explore=[deep, shallow])
    assert deck.explore_ids == {deep.id, shallow.id}  # оба встали, ни один слот не украден
    assert deck.ids.index(deep.id) == 138 and deck.ids.index(shallow.id) == 18


async def test_l10_half_explore_from_full_pool(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """L10: половина ε-кандидатов — из полного пула без потолка показов (несмещённая база), а
    топ-N по intrinsic в ε-кандидаты не попадает вовсе."""
    owner = await _user(sm, "+79997000070")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    top = [await _item(sm, owner=owner, cid=cid, score=500.0 - i, impressions=0) for i in range(3)]
    cold = [await _item(sm, owner=owner, cid=cid, score=5.0, impressions=0) for _ in range(3)]
    warm = [await _item(sm, owner=owner, cid=cid, score=50.0, impressions=99) for _ in range(10)]
    s = get_settings()
    scope = [Item.status == ItemStatus.ACTIVE]
    async with sm() as session:
        got = await feed_deck._explore_candidates(session, s, scope, 3, exclude=top)
    ids = [c.id for c in got]
    assert set(ids).isdisjoint(top)
    assert set(ids[0::2]) <= set(cold)  # чётные — холодная половина
    assert set(ids[1::2]) <= set(warm)  # нечётные — полный пул (показы 99 ≥ потолка)
    assert len([i for i in ids if i in warm]) == 3


# ── L26: вернувшаяся в ACTIVE вещь вливается ────────────────────────────────────────────────


async def test_l26_item_back_to_active_merges_into_live_deck(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L26: вещь, вернувшаяся в ACTIVE (хозяйка отклонила заявку / истёк таймаут), вливается в
    живую колоду на границе страницы, а не ждёт пересборки. activated_at у неё старый — по
    нему одному вливание её не видело."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000080")
    viewer = await _user(sm, "+79997000081")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    back = await _item(sm, owner=owner, cid=cid, score=95.0, status=ItemStatus.PENDING_ACCEPTANCE)
    ids = [await _item(sm, owner=owner, cid=cid, score=90.0 - i) for i in range(5)]
    page1 = await _ids(api, viewer, "?limit=2")
    assert page1 == ids[:2] and back not in page1
    await _set_status(sm, back, ItemStatus.ACTIVE)  # отказ хозяйки → вещь снова в ленте
    page2 = await _ids(api, viewer, f"?limit=2&cursor={ids[1]}")
    assert page2 == [back, ids[2]]


async def test_l26_back_to_active_above_cursor_returns_without_skipping(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L26 (ревью): колоду собрали, пока вещь была ACTIVE; потом её попросили, и страница
    прошла мимо неё (гидрация отдаёт только ACTIVE). Хозяйка отказала — вещь снова в ленте, но
    лежит в колоде ВЫШЕ курсора, и чек присутствия не пускал её назад до пересборки. Теперь она
    переезжает в непоказанную зону, а курсор не теряет следующую карточку."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000090")
    viewer = await _user(sm, "+79997000091")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    ids = [await _item(sm, owner=owner, cid=cid, score=90.0 - i) for i in range(6)]
    back = await _item(sm, owner=owner, cid=cid, score=87.5)  # колода: 0,1,2,back,3,4,5
    page1 = await _ids(api, viewer, "?limit=2")
    assert page1 == ids[:2]
    await _set_status(sm, back, ItemStatus.PENDING_ACCEPTANCE)  # её попросили
    page2 = await _ids(api, viewer, f"?limit=2&cursor={ids[1]}")
    assert page2 == [ids[2], ids[3]]  # гидрация прошла мимо неё
    await _set_status(sm, back, ItemStatus.ACTIVE)  # отказ хозяйки
    page3 = await _ids(api, viewer, f"?limit=2&cursor={ids[3]}")
    assert page3 == [back, ids[4]]  # вернулась, и ids[4] не потерян сдвигом
    page4 = await _ids(api, viewer, f"?limit=2&cursor={ids[4]}")
    assert page4 == [ids[5]]


async def test_h6_served_card_deep_in_rebuilt_deck_never_returns(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H6 (ревью): отданная, но не свайпнутая карточка, которая в новой колоде стоит глубоко
    (скор упал за паузу — типичный ε-пин прошлой страницы), не приходит ни на первой странице
    после паузы, ни страницами позже. Раньше `exclude` чистил только первую страницу."""
    _deck_on(monkeypatch, epsilon=0.0)
    owner = await _user(sm, "+79997000100")
    viewer = await _user(sm, "+79997000101")
    cid = await _category(sm, "TOPS_TSHIRTS", "TOPS")
    for i in range(60):
        await _item(sm, owner=owner, cid=cid, score=90.0 - i)
    page1 = await _ids(api, viewer)
    buffered = page1[-1]  # лежит в буфере клиента, ack свайпа потерян
    for iid in page1[:-1]:
        resp = await api.post("/swipes/left", json={"item_id": iid}, headers=_auth(viewer))
        assert resp.status_code == 204
    async with sm() as s, s.begin():
        it = await s.get(Item, buffered)
        assert it is not None
        it.feed_score = -100.0  # за паузу скор упал — в новой колоде она в самом конце
    await _expire_deck(r, viewer)
    got: list[int] = []
    cursor = page1[-1]
    for _ in range(4):
        page = await _ids(api, viewer, f"?cursor={cursor}")
        if not page:
            break
        got.extend(page)
        cursor = page[-1]
    assert len(got) == 40  # весь остаток колоды долистан
    assert buffered not in got
    assert len(set(got)) == len(got)
