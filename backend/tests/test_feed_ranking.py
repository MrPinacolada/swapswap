"""Feed ranking (docs/architecture/feed-algorithm.md, Layer 1): the pure scoring model, the
denormalized signal counters (+ self-favorite fix), the recompute/impression worker, the lifecycle
seed, and the ranked read-path (behind feed_ranking_enabled)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    PointsTxType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.points_transaction import PointsTransaction
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.services import deal_service, favorite_service, feed_ranking, swipe_service
from app.services.feed_ranking import compute_feed_score, freshness_seed
from app.workers import feed_ranking as feed_worker


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _base(**over: object) -> dict[str, object]:
    now = datetime.now(UTC)
    d: dict[str, object] = dict(
        now=now,
        condition=ItemCondition.GOOD,
        activated_at=now,
        favorite_count=0,
        left_count=0,
        request_count=0,
        impressions=0,
        owner_rating=5.0,
        owner_deal_denom=0,
        owner_banned_until=None,
    )
    d.update(over)
    return d


# ── Pure scoring (no DB) ────────────────────────────────────────────────────────────────────


def test_freshness_decays() -> None:
    s = get_settings()
    now = datetime.now(UTC)
    fresh = compute_feed_score(s, **_base(now=now, activated_at=now))  # type: ignore[arg-type]
    aged = compute_feed_score(s, **_base(now=now, activated_at=now - timedelta(hours=24)))  # type: ignore[arg-type]
    assert fresh > aged  # a just-activated item outranks a day-old one, all else equal


def test_condition_offsets() -> None:
    s = get_settings()
    new = compute_feed_score(s, **_base(condition=ItemCondition.NEW))  # type: ignore[arg-type]
    good = compute_feed_score(s, **_base(condition=ItemCondition.GOOD))  # type: ignore[arg-type]
    fair = compute_feed_score(s, **_base(condition=ItemCondition.FAIR))  # type: ignore[arg-type]
    assert new - good == pytest.approx(s.feed_cond_new)
    assert good - fair == pytest.approx(-s.feed_cond_fair)  # FAIR sinks by |−30|


def test_rejection_gated_by_impressions() -> None:
    s = get_settings()
    # Below the 20-impression gate, left-swipes contribute nothing (can't sink a fresh card).
    below = compute_feed_score(s, **_base(left_count=3, impressions=5))  # type: ignore[arg-type]
    below_clean = compute_feed_score(s, **_base(left_count=0, impressions=5))  # type: ignore[arg-type]
    assert below == pytest.approx(below_clean)
    # Above the gate, a high left-rate applies a penalty.
    rejected = compute_feed_score(s, **_base(left_count=24, impressions=30))  # type: ignore[arg-type]
    clean = compute_feed_score(s, **_base(left_count=0, impressions=30))  # type: ignore[arg-type]
    assert rejected < clean


def test_reputation_newcomer_zero() -> None:
    s = get_settings()
    newcomer = compute_feed_score(s, **_base(owner_rating=5.0, owner_deal_denom=0))  # type: ignore[arg-type]
    below_gate = compute_feed_score(s, **_base(owner_rating=5.0, owner_deal_denom=2))  # type: ignore[arg-type]
    veteran = compute_feed_score(s, **_base(owner_rating=5.0, owner_deal_denom=10))  # type: ignore[arg-type]
    assert below_gate == pytest.approx(newcomer)  # gate on deal COUNT, not the (default 5.0) rating
    assert veteran > newcomer


def test_staleness_and_fraud() -> None:
    s = get_settings()
    now = datetime.now(UTC)
    at72 = compute_feed_score(s, **_base(now=now, activated_at=now - timedelta(hours=72)))  # type: ignore[arg-type]
    at168 = compute_feed_score(s, **_base(now=now, activated_at=now - timedelta(hours=168)))  # type: ignore[arg-type]
    assert at168 < at72  # staleness ramp + spent freshness
    clean = compute_feed_score(s, **_base(now=now, owner_banned_until=None))  # type: ignore[arg-type]
    banned = compute_feed_score(s, **_base(now=now, owner_banned_until=now + timedelta(days=10)))  # type: ignore[arg-type]
    assert clean - banned == pytest.approx(s.feed_fraud_penalty)


def test_freshness_seed() -> None:
    s = get_settings()
    assert freshness_seed(s, ItemCondition.NEW) == pytest.approx(s.feed_w_fresh + s.feed_cond_new)
    assert freshness_seed(s, ItemCondition.GOOD) == pytest.approx(s.feed_w_fresh)
    # Layer 2: the photo term folds into the seed too (a well-shot new item starts even higher).
    full = s.feed_w_fresh + s.feed_w_photo
    assert freshness_seed(s, ItemCondition.GOOD, 1.0) == pytest.approx(full)
    assert freshness_seed(s, ItemCondition.GOOD, None) == pytest.approx(s.feed_w_fresh)


def test_presentation_quality_lifts_and_clamps() -> None:
    s = get_settings()
    none_pq = compute_feed_score(s, **_base())  # type: ignore[arg-type]
    good_pq = compute_feed_score(s, **_base(presentation_quality=1.0))  # type: ignore[arg-type]
    poor_pq = compute_feed_score(s, **_base(presentation_quality=0.0))  # type: ignore[arg-type]
    assert good_pq - poor_pq == pytest.approx(s.feed_w_photo)  # full-range photo spread = w_photo
    assert poor_pq == pytest.approx(none_pq)  # 0.0 and «unscored» both add nothing
    # A hallucinated out-of-range score can't distort the feed (clamped to [0, 1]).
    over = compute_feed_score(s, **_base(presentation_quality=1.4))  # type: ignore[arg-type]
    assert over == pytest.approx(good_pq)


# ── §7 exploration: pure mix_explore ────────────────────────────────────────────────────────


def test_mix_explore_blends_and_keeps_ranked_tail() -> None:
    ranked = [f"r{i}" for i in range(20)]
    explore = ["e0", "e1", "e2"]
    out = feed_ranking.mix_explore(ranked, explore, 20)
    assert len(out) == 20
    assert set(explore) <= set(out)  # every explore row blended in
    assert out[-1].startswith("r")  # last slot is a ranked row → next cursor stays valid
    assert len(set(out)) == 20  # no duplicates


def test_mix_explore_noop_on_empty_or_tiny() -> None:
    ranked = ["r0", "r1", "r2"]
    assert feed_ranking.mix_explore(ranked, [], 20) == ranked  # nothing to explore
    assert feed_ranking.mix_explore(["r0"], ["e0"], 20) == ["r0"]  # <2 ranked → no blend


def test_personalize_reranks_body_keeps_tail() -> None:
    # rows as (name, feed_score, group); affinity boosts TOPS so it overtakes a higher-score row.
    rows = [("a", 55.0, "BOTTOMS"), ("b", 50.0, "TOPS"), ("c", 10.0, "BOTTOMS")]
    aff = {"TOPS": 1.0}
    out = feed_ranking.personalize(rows, lambda r: r[1] + 12.0 * aff.get(r[2], 0.0))
    assert out[-1] == ("c", 10.0, "BOTTOMS")  # cursor tail untouched
    assert [r[0] for r in out] == ["b", "a", "c"]  # b (50+12=62) floats above a (55)


def test_personalize_noop_when_tiny() -> None:
    rows = [("a", 10.0, "X"), ("b", 5.0, "Y")]
    assert feed_ranking.personalize(rows, lambda r: r[1]) == rows  # <3 rows → unchanged


# ── DB helpers ──────────────────────────────────────────────────────────────────────────────


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, district: str = "Москва") -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district=district, city=district)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_BOTTOMS", name="Верх/Низ", base_price_points=6)
        s.add(c)
        await s.flush()
        return c.id


async def _active_item(
    sm: async_sessionmaker[AsyncSession],
    *,
    owner: int,
    cid: int,
    district: str = "Москва",
    condition: ItemCondition = ItemCondition.GOOD,
    feed_score: float | None = None,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner,
            category_id=cid,
            status=ItemStatus.ACTIVE,  # lifecycle seeds feed_score + activated_at on this flush
            condition=condition,
            price_points=7,
            photos=["items/x.jpg"],
            title="Куртка",
            district=district,
        )
        s.add(item)
        await s.flush()
        if feed_score is not None:
            item.feed_score = feed_score  # deterministic override for ordering tests
        return item.id


async def _grant(sm: async_sessionmaker[AsyncSession], user_id: int, amount: int = 9) -> None:
    async with sm() as s, s.begin():
        s.add(
            PointsTransaction(
                user_id=user_id,
                type=PointsTxType.SIGNUP_BONUS,
                amount=amount,
                idempotency_key=f"seed:{user_id}",
            )
        )


# ── Counters + self-favorite ────────────────────────────────────────────────────────────────


async def test_favorite_counter_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000001")
    viewer = await _user(sm, "+79995000002")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    for _ in range(2):  # second add is a no-op (idempotent) — must not double-count
        async with sm() as s, s.begin():
            await favorite_service.add_favorite(s, user_id=viewer, item_id=item_id)
    async with sm() as s:
        assert (await s.get(Item, item_id)).favorite_count == 1
    async with sm() as s, s.begin():
        await favorite_service.remove_favorite(s, user_id=viewer, item_id=item_id)
        await favorite_service.remove_favorite(s, user_id=viewer, item_id=item_id)  # absent → no-op
    async with sm() as s:
        assert (await s.get(Item, item_id)).favorite_count == 0  # floored, never negative


async def test_first_favorite_signals_owner(sm: async_sessionmaker[AsyncSession]) -> None:
    """§7: the item's FIRST favorite returns the owner id (→ «присматривается» WS); a later favorite
    on an already-noticed item returns None (the signal is one-shot, never a repeat)."""
    owner = await _user(sm, "+79995000500")
    u1 = await _user(sm, "+79995000501")
    u2 = await _user(sm, "+79995000502")
    cid = await _category(sm)
    item = await _active_item(sm, owner=owner, cid=cid)

    async with sm() as s, s.begin():
        first = await favorite_service.add_favorite(s, user_id=u1, item_id=item)
    assert first.first_interest_owner_id == owner  # first interest → notify the owner
    async with sm() as s, s.begin():
        second = await favorite_service.add_favorite(s, user_id=u2, item_id=item)
    assert second.first_interest_owner_id is None  # already noticed → no repeat


async def test_favorite_after_a_request_is_not_first_interest(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """§7: a request already fires deal:requested, so a favorite landing on an item that already has
    a request is NOT a first interest — no duplicate «присматривается»."""
    owner = await _user(sm, "+79995000510")
    u1 = await _user(sm, "+79995000511")
    cid = await _category(sm)
    item = await _active_item(sm, owner=owner, cid=cid)
    async with sm() as s, s.begin():
        it = await s.get(Item, item)
        assert it is not None
        it.request_count = 1  # a request already notified the owner
    async with sm() as s, s.begin():
        r = await favorite_service.add_favorite(s, user_id=u1, item_id=item)
    assert r.first_interest_owner_id is None


async def test_self_favorite_blocked(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000010")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    with pytest.raises(AppError) as ei:
        async with sm() as s, s.begin():
            await favorite_service.add_favorite(s, user_id=owner, item_id=item_id)
    assert ei.value.error == "self_favorite" and ei.value.status_code == 422
    async with sm() as s:
        assert (await s.get(Item, item_id)).favorite_count == 0


async def test_left_swipe_counter(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000020")
    viewer = await _user(sm, "+79995000021")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    for _ in range(2):
        async with sm() as s, s.begin():
            await swipe_service.skip(s, user_id=viewer, item_id=item_id)
    async with sm() as s:
        assert (await s.get(Item, item_id)).left_count == 1
    async with sm() as s, s.begin():
        await swipe_service.reclaim(s, user_id=viewer, item_id=item_id, within_hours=72)
    async with sm() as s:
        assert (await s.get(Item, item_id)).left_count == 0


async def test_request_bumps_request_drops_favorite(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000030")
    viewer = await _user(sm, "+79995000031")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    await _grant(sm, viewer, 9)  # enough to request the 7-point item
    async with sm() as s, s.begin():
        await favorite_service.add_favorite(s, user_id=viewer, item_id=item_id)
    await deal_service.request(sm, user_id=viewer, item_id=item_id)
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None and it.request_count == 1 and it.favorite_count == 0


# ── Lifecycle seed + worker ─────────────────────────────────────────────────────────────────


async def test_lifecycle_seeds_feed_score(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000040")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid, condition=ItemCondition.NEW)
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        assert it.feed_score == pytest.approx(freshness_seed(get_settings(), ItemCondition.NEW))


async def test_lifecycle_seed_includes_presentation(sm: async_sessionmaker[AsyncSession]) -> None:
    """Real moderation write path: presentation_quality is set in the SAME txn that flips → ACTIVE,
    so the before_flush seed must fold in the photo term (not just freshness + condition)."""
    owner = await _user(sm, "+79995000045")
    cid = await _category(sm)
    async with sm() as s, s.begin():  # PENDING first (no seed yet)
        item = Item(
            owner_id=owner, category_id=cid, status=ItemStatus.PENDING, photos=["x"], title="x"
        )
        s.add(item)
        await s.flush()
        item_id = item.id
    async with sm() as s, s.begin():  # neuro verdict: set presentation + condition, then ACTIVE
        it = await s.get(Item, item_id)
        assert it is not None
        it.presentation_quality = 0.9
        it.condition = ItemCondition.GOOD
        it.status = ItemStatus.ACTIVE
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        expected = freshness_seed(get_settings(), ItemCondition.GOOD, 0.9)
        assert it.feed_score == pytest.approx(expected)


async def test_worker_rescores_only_active(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000050")
    cid = await _category(sm)
    active_id = await _active_item(sm, owner=owner, cid=cid, feed_score=0.0)  # force to 0 first
    async with sm() as s, s.begin():
        p = Item(
            owner_id=owner, category_id=cid, status=ItemStatus.PENDING, photos=["x"], title="x"
        )
        s.add(p)
        await s.flush()
        pending_id = p.id
    async with sm() as s, s.begin():
        scored = await feed_worker.rescore(s)
    assert scored == 1  # only the ACTIVE item
    async with sm() as s:
        assert (await s.get(Item, active_id)).feed_score > 0  # freshness-based, recomputed off 0
        assert (await s.get(Item, pending_id)).feed_score == 0  # non-ACTIVE untouched


async def test_impressions_buffer_flush(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79995000060")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(feed_ranking.IMPRESSIONS_PENDING)
    await r.hincrby(feed_ranking.IMPRESSIONS_PENDING, str(item_id), 5)
    async with sm() as s, s.begin():
        n = await feed_worker.flush_impressions(s, r)
    assert n == 1
    async with sm() as s:
        assert (await s.get(Item, item_id)).impressions == 5
    # A second flush with nothing pending is a no-op.
    async with sm() as s, s.begin():
        assert await feed_worker.flush_impressions(s, r) == 0
    await r.aclose()


async def _set_signals(
    sm: async_sessionmaker[AsyncSession],
    item_id: int,
    *,
    impressions: int = 0,
    left_count: int,
    favorite_count: int = 0,
    defects: list[str] | None = None,
) -> None:
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.impressions = impressions
        it.left_count = left_count
        it.favorite_count = favorite_count
        it.defect_flags = defects


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Redis]:
    """Свой Valkey-клиент под event loop теста (жалобы — Valkey-сет `/items/{id}/report`)."""
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield client
    await client.aclose()


async def _normal_pool(
    sm: async_sessionmaker[AsyncSession], *, owner: int, cid: int, n: int = 10
) -> list[int]:
    """Фон пула: обычные вещи с долей «мимо» 0.8 среди решений (24 из 30) — так выглядит
    нормальная карточка в свайп-колоде, где правый свайп — редкость."""
    ids = [await _active_item(sm, owner=owner, cid=cid) for _ in range(n)]
    for i in ids:
        await _set_signals(sm, i, impressions=200, left_count=24, favorite_count=6)
    return ids


async def test_autohide_crowd_rejected(
    sm: async_sessionmaker[AsyncSession], redis_client: Redis
) -> None:
    """§5 + M5/M6 (аудит ленты 2026-09-25): автоскрытие — только за явный хлам. Толпа «мимо»
    (доля среди РЕШЕНИЙ заметно выше, чем у пула) скрывает вещь, только если у неё есть дефекты
    или жалоба. Нишевая вещь без дефектов и жалоб с той же толпой остаётся в ленте (уходит
    вниз сортировкой), обычная — тем более, как и вещь с малым числом решений."""
    owner = await _user(sm, "+79995000200")
    cid = await _category(sm)
    normals = await _normal_pool(sm, owner=owner, cid=cid)
    defect = await _active_item(sm, owner=owner, cid=cid)
    reported = await _active_item(sm, owner=owner, cid=cid)
    niche = await _active_item(sm, owner=owner, cid=cid)
    few = await _active_item(sm, owner=owner, cid=cid)
    await _set_signals(sm, defect, left_count=80, defects=["stains"])
    await _set_signals(sm, reported, left_count=80)
    await _set_signals(sm, niche, left_count=80, impressions=500)
    await _set_signals(sm, few, left_count=10, defects=["stains"])
    await redis_client.sadd(f"report:reporters:{reported}", "777")  # type: ignore[misc]

    async with sm() as s, s.begin():
        n = await feed_worker.autohide_rejected(s, r=redis_client)
    assert n == 2
    async with sm() as s:
        assert (await s.get(Item, defect)).status == ItemStatus.NEEDS_REVIEW
        assert (await s.get(Item, reported)).status == ItemStatus.NEEDS_REVIEW
        assert (await s.get(Item, niche)).status == ItemStatus.ACTIVE  # ни дефектов, ни жалоб
        assert (await s.get(Item, few)).status == ItemStatus.ACTIVE  # решений < 20
        for i in normals:
            assert (await s.get(Item, i)).status == ItemStatus.ACTIVE  # 0.8 — норма пула


async def test_autohide_normal_left_share_with_defects_kept(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M6: знаменатель по решениям делает «мимо» 80 % нормой. Вещь с дефектом, но с долей на
    уровне пула, не скрывается — прежний абсолютный порог Wilson ≥ 0.60 скрыл бы её."""
    owner = await _user(sm, "+79995000210")
    cid = await _category(sm)
    await _normal_pool(sm, owner=owner, cid=cid)
    worn = await _active_item(sm, owner=owner, cid=cid)
    await _set_signals(sm, worn, left_count=48, favorite_count=12, defects=["pilling"])
    async with sm() as s, s.begin():
        assert await feed_worker.autohide_rejected(s) == 0
    async with sm() as s:
        assert (await s.get(Item, worn)).status == ItemStatus.ACTIVE


async def test_manual_approve_resets_crowd_and_is_not_rehidden(
    sm: async_sessionmaker[AsyncSession], redis_client: Redis
) -> None:
    """M5: одобренная модератором вещь не скрывается повторно. Одобрение обнуляет «мимо» и
    показы и ставит `feed_reset_at`: ни ночной пересчёт счётчиков (строки swipe_lefts ещё живы),
    ни следующий тик автоскрытия не возвращают её в очередь на тех же данных."""
    from app.services import moderation_service

    owner = await _user(sm, "+79995000220")
    cid = await _category(sm)
    junk = await _active_item(sm, owner=owner, cid=cid)
    swipers = [await _user(sm, f"+7999503{k:04d}") for k in range(80)]
    async with sm() as s, s.begin():
        for u in swipers:
            s.add(SwipeLeft(user_id=u, item_id=junk))
    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    async with sm() as s:
        assert (await s.get(Item, junk)).left_count == 80  # строки swipe_lefts — источник
    await _normal_pool(sm, owner=owner, cid=cid)
    await _set_signals(sm, junk, left_count=80, impressions=300, defects=["stains"])
    async with sm() as s, s.begin():
        assert await feed_worker.autohide_rejected(s, r=redis_client) == 1

    await moderation_service.manual_approve(
        sm, item_id=junk, moderator_id=owner, condition=ItemCondition.GOOD, category_id=cid
    )
    async with sm() as s:
        it = await s.get(Item, junk)
        assert it is not None and it.status == ItemStatus.ACTIVE
        assert it.left_count == 0 and it.impressions == 0 and it.feed_reset_at is not None

    # Следующие 5 минут и ночь: пересчёт счётчиков + автоскрытие на тех же строках swipe_lefts.
    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
        assert await feed_worker.autohide_rejected(s, r=redis_client) == 0
    async with sm() as s:
        it = await s.get(Item, junk)
        assert it is not None and it.status == ItemStatus.ACTIVE and it.left_count == 0


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def test_approve_via_crm_forgets_reports_so_new_crowd_alone_cannot_rehide(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], redis_client: Redis
) -> None:
    """M5 (ревью): одобрение из CRM сбрасывает и жалобы. Иначе жалоба, которую модератор уже
    рассмотрел, держала бы гейт «дефект или жалоба» открытым, и следующая толпа «мимо»
    снимала бы одобренную вещь без единой новой жалобы."""
    mod = await _moderator(sm, "+79995000240")
    owner = await _user(sm, "+79995000241")
    cid = await _category(sm)
    await _normal_pool(sm, owner=owner, cid=cid)
    item = await _active_item(sm, owner=owner, cid=cid)
    await _set_signals(sm, item, left_count=80)
    await redis_client.sadd(feed_ranking.report_reporters_key(item), "777")  # type: ignore[misc]
    async with sm() as s, s.begin():
        assert await feed_worker.autohide_rejected(s, r=redis_client) == 1

    resp = await api.post(
        f"/admin/moderation/items/{item}/approve",
        json={"condition": "GOOD", "category_id": cid},
        headers=_auth(mod),
    )
    assert resp.status_code == 200, resp.text
    assert not await redis_client.exists(feed_ranking.report_reporters_key(item))
    # Новая толпа после одобрения — такая же огромная, но жалоб нет: вещь остаётся в ленте.
    async with sm() as s, s.begin():
        it = await s.get(Item, item)
        assert it is not None and it.feed_reset_at is not None
        it.left_count = 80
    async with sm() as s, s.begin():
        assert await feed_worker.autohide_rejected(s, r=redis_client) == 0
    async with sm() as s:
        assert (await s.get(Item, item)).status == ItemStatus.ACTIVE


async def test_restore_after_takedown_resets_crowd(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], redis_client: Redis
) -> None:
    """M5 (ревью): второй путь, которым человек возвращает вещь в ленту, — восстановление после
    снятия (D-103). Он обязан обнулять толпу так же, как одобрение из очереди."""
    mod = await _moderator(sm, "+79995000250")
    owner = await _user(sm, "+79995000251")
    cid = await _category(sm)
    item = await _active_item(sm, owner=owner, cid=cid)
    await _set_signals(sm, item, left_count=80, impressions=300, defects=["stains"])
    await redis_client.sadd(feed_ranking.report_reporters_key(item), "777")  # type: ignore[misc]
    takedown = {"reason": "prohibited_item", "reason_text": "Проверка ленты после снятия."}
    resp = await api.post(
        f"/admin/moderation/items/{item}/takedown", json=takedown, headers=_auth(mod)
    )
    assert resp.status_code == 200, resp.text
    resp = await api.post(f"/admin/moderation/items/{item}/restore", headers=_auth(mod))
    assert resp.status_code == 200, resp.text
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE
        assert (it.left_count, it.left_count_archived, it.impressions) == (0, 0, 0)
        assert it.feed_reset_at is not None
    assert not await redis_client.exists(feed_ranking.report_reporters_key(item))


def test_rejection_relative_to_pool_keeps_sign_of_normal_items() -> None:
    """M6 (приёмка): на синтетике feed_score не меняет знак у нормальных вещей. Обычная карточка
    свайп-колоды — 24 «мимо» из 30 решений; при прежней абсолютной шкале на знаменателе решений
    она получала полный штраф −40 и уходила в минус, от базы пула — ноль штрафа."""
    s = get_settings()
    now = datetime.now(UTC)
    aged = dict(now=now, activated_at=now - timedelta(hours=100))
    base = feed_ranking.rejection_baseline(s, total_left=2400, total_seen=3000)  # пул ≈ 0.8
    normal = compute_feed_score(
        s, **_base(**aged, left_count=24, favorite_count=6, impressions=30), rej_baseline=base
    )
    no_lefts = compute_feed_score(
        s, **_base(**aged, left_count=0, favorite_count=6, impressions=30), rej_baseline=base
    )
    assert normal == pytest.approx(no_lefts)  # доля на уровне пула — штрафа нет
    assert normal > 0
    old_scale = compute_feed_score(
        s, **_base(**aged, left_count=24, favorite_count=6, impressions=30)
    )
    assert old_scale < 0  # то, от чего защищает база: прежняя шкала переворачивала знак
    junk = compute_feed_score(
        s, **_base(**aged, left_count=60, favorite_count=0, impressions=60), rej_baseline=base
    )
    assert junk < normal  # явный хлам штраф получает


async def test_rescore_denominator_is_decisions_not_delivered(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M6: доля спроса считается по решениям (item_interactions), а отданные страницы
    (`impressions`) в feed_score не входят вовсе — они только потолок ε-разведки."""
    owner = await _user(sm, "+79995000230")
    viewer = await _user(sm, "+79995000231")
    cid = await _category(sm)
    decided = await _active_item(sm, owner=owner, cid=cid)
    quiet = await _active_item(sm, owner=owner, cid=cid)
    delivered = await _active_item(sm, owner=owner, cid=cid)
    for i in (decided, quiet, delivered):
        await _set_signals(sm, i, left_count=0, favorite_count=5)
    await _set_signals(sm, delivered, left_count=0, favorite_count=5, impressions=1000)
    async with sm() as s, s.begin():
        for k in range(100):
            s.add(
                ItemInteraction(
                    user_id=viewer,
                    item_id=decided,
                    category_key="TOPS_BOTTOMS",
                    group_key="TOPS",
                    outcome=InteractionOutcome.FAVORITE if k < 5 else InteractionOutcome.SKIP,
                )
            )
    async with sm() as s, s.begin():
        await feed_worker.rescore(s)
    async with sm() as s:
        d = (await s.get(Item, decided)).feed_score
        q = (await s.get(Item, quiet)).feed_score
        dl = (await s.get(Item, delivered)).feed_score
    assert d < q  # 5 лайков из 100 решений — слабее, чем 5 из 5
    assert dl == pytest.approx(q)  # 1000 отданных карточек на скор не влияют


async def test_reset_crowd_does_not_inflate_demand_rate(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M5/M6 (ревью): сброс толпы обнуляет знаменатель ОТКАЗОВ, но не спроса. Лайки одобрение
    не трогает; если бы их делили на решения только после сброса (≈ 0 → нижняя граница = сами
    лайки), одобренная вещь получала бы долю спроса 100 % и взлетала над такой же неодобренной."""
    owner = await _user(sm, "+79995000260")
    viewer = await _user(sm, "+79995000261")
    cid = await _category(sm)
    approved = await _active_item(sm, owner=owner, cid=cid)
    control = await _active_item(sm, owner=owner, cid=cid)
    for i in (approved, control):
        await _set_signals(sm, i, left_count=0, favorite_count=30)
    async with sm() as s, s.begin():
        for i in (approved, control):
            for k in range(100):
                s.add(
                    ItemInteraction(
                        user_id=viewer,
                        item_id=i,
                        category_key="TOPS_BOTTOMS",
                        group_key="TOPS",
                        outcome=InteractionOutcome.FAVORITE if k < 30 else InteractionOutcome.SKIP,
                    )
                )
    async with sm() as s, s.begin():
        it = await s.get(Item, approved)
        assert it is not None
        feed_ranking.reset_crowd(it, datetime.now(UTC) + timedelta(seconds=1))
    async with sm() as s, s.begin():
        decisions = await feed_worker._decisions_by_item(s)
        assert decisions[approved] == (100, 0) and decisions[control] == (100, 100)
        await feed_worker.rescore(s, decisions=decisions)
    async with sm() as s:
        a = (await s.get(Item, approved)).feed_score
        c = (await s.get(Item, control)).feed_score
    # 30 лайков из 100 решений у обеих; допуск — миллисекунды разницы в свежести.
    assert a == pytest.approx(c, abs=0.01)


async def test_heal_recomputes_counters_from_source(sm: async_sessionmaker[AsyncSession]) -> None:
    """§8: the nightly heal recomputes favorite/left/request counters from the source tables, so
    any drift in the fast-path increments is corrected (bounded to a day)."""
    owner = await _user(sm, "+79995000300")
    viewer = await _user(sm, "+79995000301")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    async with sm() as s, s.begin():
        s.add(SwipeLeft(user_id=viewer, item_id=item_id))  # 1 real left-swipe
        s.add(
            Deal(item_id=item_id, giver_id=owner, receiver_id=viewer, status=DealStatus.REQUESTED)
        )
        it = await s.get(Item, item_id)
        assert it is not None
        it.left_count = it.request_count = it.favorite_count = 50  # inject drift

    async with sm() as s, s.begin():
        fixed, scope = await feed_worker.heal_feed_counters(s)
    # Метрика честная: три счётчика одной вещи разошлись → три починки, и вещь в scope одна
    # (прежняя редакция вернула бы scope под именем «healed» — см. правку 2026-08-29).
    assert (fixed, scope) == (3, 1)
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        assert it.left_count == 1  # from swipe_lefts
        assert it.request_count == 1  # from deals
        assert it.favorite_count == 0  # no favorites → 0


async def test_heal_request_count_skips_receiver_withdraw(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Security-ревью «Корешок» 2026-09-03 (MEDIUM): отозванная получателем заявка — не спрос.
    `withdraw()` откатывает +1 от `request()`, и ночной пересчёт обязан считать так же, иначе он
    цементировал бы накрутку «забрать → отменить». Отказ хозяйки и таймаут считаются как раньше."""
    from app.models.enums import DealCancelReason

    owner = await _user(sm, "+79995000310")
    withdrawn, declined, timed_out = (
        await _user(sm, "+79995000311"),
        await _user(sm, "+79995000312"),
        await _user(sm, "+79995000313"),
    )
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    async with sm() as s, s.begin():
        for receiver, reason in (
            (withdrawn, DealCancelReason.RECEIVER_WITHDRAW),
            (declined, DealCancelReason.GIVER_DECLINE),
            (timed_out, DealCancelReason.REQUEST_TIMEOUT),
        ):
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=owner,
                    receiver_id=receiver,
                    status=DealStatus.CANCELLED,
                    cancel_reason=reason,
                )
            )
        it = await s.get(Item, item_id)
        assert it is not None
        it.request_count = 50  # inject drift

    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        assert it.request_count == 2  # declined + timed out; the withdrawn one is not demand


async def test_heal_young_favorite_dampener(sm: async_sessionmaker[AsyncSession]) -> None:
    """§5: a favorite from a young (< cutoff) OR never-completed-a-deal account counts ½ (fake-farm
    guard); an aged account or one with an accepted deal counts full. Recomputed in the §8 heal."""
    owner = await _user(sm, "+79995000310")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    host = await _active_item(sm, owner=owner, cid=cid)  # host for the "accepted deal" trust path
    uids: list[int] = []
    async with sm() as s, s.begin():
        for i in range(4):  # 4 fresh, no deal → all young → ×0.5
            u = User(phone=f"+7999541{i:04d}", district="Москва", city="Москва")
            s.add(u)
            await s.flush()
            uids.append(u.id)
            s.add(Favorite(user_id=u.id, item_id=item_id))

    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None and it.favorite_count == 2  # 4 × 0.5 = 2.0 (dampened, not 4)

    # Backdate 2 accounts past the young window (full weight) + give a 3rd an accepted deal (trust).
    async with sm() as s, s.begin():
        for uid in uids[:2]:
            u = await s.get(User, uid)
            assert u is not None
            u.created_at = datetime.now(UTC) - timedelta(days=10)
        s.add(
            Deal(
                item_id=host,
                giver_id=owner,
                receiver_id=uids[2],
                status=DealStatus.AGREED,
                accepted_at=datetime.now(UTC),
            )
        )
    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    async with sm() as s:
        it = await s.get(Item, item_id)
        # 2 aged (×1.0) + 1 accepted-deal (×1.0) + 1 still-young (×0.5) = 3.5 → round 4
        assert it is not None and it.favorite_count == 4


# ── Ranked read-path (behind the flag) ──────────────────────────────────────────────────────


async def test_feed_ranked_order(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feed_ranking_enabled", True)
    owner = await _user(sm, "+79995000100")
    viewer = await _user(sm, "+79995000101")
    cid = await _category(sm)
    low = await _active_item(sm, owner=owner, cid=cid, feed_score=10.0)
    high = await _active_item(sm, owner=owner, cid=cid, feed_score=90.0)
    mid = await _active_item(sm, owner=owner, cid=cid, feed_score=50.0)
    r = await api.get("/items/feed", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    assert [it["id"] for it in r.json()] == [high, mid, low]


async def test_feed_ranked_keyset_cursor(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feed_ranking_enabled", True)
    owner = await _user(sm, "+79995000110")
    viewer = await _user(sm, "+79995000111")
    cid = await _category(sm)
    a = await _active_item(sm, owner=owner, cid=cid, feed_score=90.0)
    b = await _active_item(sm, owner=owner, cid=cid, feed_score=80.0)
    c = await _active_item(sm, owner=owner, cid=cid, feed_score=70.0)
    page1 = await api.get("/items/feed?limit=2", headers=_auth(viewer))
    assert [it["id"] for it in page1.json()] == [a, b]
    # cursor = last item's id (contract unchanged); server resolves its score for the keyset.
    page2 = await api.get(f"/items/feed?limit=2&cursor={b}", headers=_auth(viewer))
    assert [it["id"] for it in page2.json()] == [c]


async def test_feed_explore_surfaces_low_impression_item(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7: a low-impression item that ranks below the page cut is still pulled onto page 1 by the
    ε-greedy explore query — while the last slot stays the top-ranked item (cursor-safe)."""
    monkeypatch.setattr(get_settings(), "feed_explore_epsilon", 0.5)  # limit 2 → 1 explore slot
    owner = await _user(sm, "+79995000400")
    viewer = await _user(sm, "+79995000401")
    cid = await _category(sm)
    hi1 = await _active_item(sm, owner=owner, cid=cid, feed_score=90.0)
    hi2 = await _active_item(sm, owner=owner, cid=cid, feed_score=80.0)
    explore = await _active_item(sm, owner=owner, cid=cid, feed_score=5.0)  # low score, 0 impr
    await _set_signals(sm, hi1, impressions=10, left_count=0)  # impr ≥ ceiling → not explore-able
    await _set_signals(sm, hi2, impressions=10, left_count=0)

    r = await api.get("/items/feed?limit=2", headers=_auth(viewer))
    ids = [it["id"] for it in r.json()]
    assert explore in ids  # low-impression item surfaced by exploration
    assert ids[-1] == hi1  # top-ranked stays the tail → next cursor is a valid keyset position
    assert len(ids) == 2


async def test_feed_personalizes_by_group_affinity(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Slой 4: a viewer who engages with TOPS sees a TOPS card float ABOVE a higher-feed_score
    BOTTOMS card WITHIN the page — while the last item stays the feed_score-min (valid cursor)."""
    owner = await _user(sm, "+79995000600")
    viewer = await _user(sm, "+79995000601")
    async with sm() as s, s.begin():
        tops = Category(key="TOPS_TSHIRTS", name="Топы", base_price_points=6, group_key="TOPS")
        bottoms = Category(key="BOTTOMS", name="Низ", base_price_points=6, group_key="BOTTOMS")
        s.add_all([tops, bottoms])
        await s.flush()
        tops_id, bottoms_id = tops.id, bottoms.id
    bottoms_a = await _active_item(sm, owner=owner, cid=bottoms_id, feed_score=55.0)
    tops_b = await _active_item(sm, owner=owner, cid=tops_id, feed_score=50.0)
    bottoms_c = await _active_item(sm, owner=owner, cid=bottoms_id, feed_score=10.0)  # cursor tail
    # Build the viewer's TOPS affinity via a favorite on a FAR-district TOPS item (not in the feed).
    tops_far = await _active_item(
        sm, owner=owner, cid=tops_id, district="Казань-Вахитовский", feed_score=1.0
    )
    async with sm() as s, s.begin():
        s.add(Favorite(user_id=viewer, item_id=tops_far))

    r = await api.get("/items/feed", headers=_auth(viewer))
    ids = [it["id"] for it in r.json()]
    assert ids == [tops_b, bottoms_a, bottoms_c]  # TOPS lifted over the pricier BOTTOMS; tail held


async def test_feed_chronological_when_flag_off(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Kill-switch OFF → chronological fallback (newest id first), ignores feed_score. (The default
    # is now ON per the owner directive, so this path is asserted with an explicit override.)
    monkeypatch.setattr(get_settings(), "feed_ranking_enabled", False)
    owner = await _user(sm, "+79995000120")
    viewer = await _user(sm, "+79995000121")
    cid = await _category(sm)
    first = await _active_item(sm, owner=owner, cid=cid, feed_score=99.0)  # high score, old id
    second = await _active_item(sm, owner=owner, cid=cid, feed_score=1.0)  # low score, newer id
    r = await api.get("/items/feed", headers=_auth(viewer))
    assert [it["id"] for it in r.json()] == [second, first]  # newest-first, not by score


async def test_feed_explore_not_duplicated_across_pages(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """QS-H2 (B-65): a page-1 explore item (feed_score below the page tail) must NOT reappear on the
    next keyset page. The shown-explore Valkey set excludes it from every subsequent feed query."""
    monkeypatch.setattr(get_settings(), "feed_explore_epsilon", 0.5)  # limit 2 → 1 explore slot
    owner = await _user(sm, "+79995000410")
    viewer = await _user(sm, "+79995000411")
    cid = await _category(sm)
    hi1 = await _active_item(sm, owner=owner, cid=cid, feed_score=90.0)
    hi2 = await _active_item(sm, owner=owner, cid=cid, feed_score=80.0)
    explore = await _active_item(sm, owner=owner, cid=cid, feed_score=5.0)  # low score, 0 impr
    await _set_signals(sm, hi1, impressions=10, left_count=0)  # ≥ ceiling → not explore-able
    await _set_signals(sm, hi2, impressions=10, left_count=0)

    page1 = await api.get("/items/feed?limit=2", headers=_auth(viewer))
    ids1 = [it["id"] for it in page1.json()]
    assert explore in ids1  # blended onto page 1
    cursor = ids1[-1]  # the guaranteed-ranked tail (hi1)
    page2 = await api.get(f"/items/feed?limit=2&cursor={cursor}", headers=_auth(viewer))
    ids2 = [it["id"] for it in page2.json()]
    assert explore not in ids2  # QS-H2: not re-served on the next page
    assert set(ids1).isdisjoint(ids2)  # no cross-page duplicate at all


def test_season_penalty_off_season_to_tail() -> None:
    """Owner 2026-07-24: сильно несезонное — в конец. Купальник в январе теряет полный
    позитивный бюджет; он же в июле — без штрафа; межсезонных групп штраф не касается."""
    s = get_settings()
    january = datetime(2026, 1, 15, tzinfo=UTC)
    july = datetime(2026, 7, 15, tzinfo=UTC)
    swim_base = _base(now=january, activated_at=january, group_key="SWIMWEAR")
    swim_jan = compute_feed_score(s, **swim_base)  # type: ignore[arg-type]
    swim_jul = compute_feed_score(s, **_base(now=july, activated_at=july, group_key="SWIMWEAR"))  # type: ignore[arg-type]
    tops_jan = compute_feed_score(s, **_base(now=january, activated_at=january, group_key="TOPS"))  # type: ignore[arg-type]
    outer_jul = compute_feed_score(s, **_base(now=july, activated_at=july, group_key="OUTERWEAR"))  # type: ignore[arg-type]
    assert swim_jan == swim_jul - s.feed_w_season  # штраф ровно на вес сезона
    assert tops_jan == swim_jul  # несезонной группе штрафа нет
    assert outer_jul == swim_jul - s.feed_w_season  # пальто в июле — тоже в хвост
    assert swim_jan < 0 < swim_jul  # свежая красивая вещь всё равно уезжает под ноль


def test_kids_outerwear_goes_to_tail_in_summer() -> None:
    """Ф6 (аудит 25.09): детское — одна группа KIDS, и сезон по группе детские пуховики не
    ловил. Детская верхняя одежда в июле — в хвост по атомику; в январе и прочее детское — нет."""
    s = get_settings()
    january = datetime(2026, 1, 15, tzinfo=UTC)
    july = datetime(2026, 7, 15, tzinfo=UTC)

    def score(now: datetime, atom: str) -> float:
        base = _base(now=now, activated_at=now, group_key="KIDS")
        return compute_feed_score(s, **base, category_key=atom)  # type: ignore[arg-type]

    assert score(july, "KIDS_OUTERWEAR") == score(july, "KIDS_TOPS") - s.feed_w_season
    assert score(january, "KIDS_OUTERWEAR") == score(january, "KIDS_TOPS")


async def test_healing_a_clean_catalog_fixes_nothing(sm: async_sessionmaker) -> None:
    """Второй прогон подряд обязан вернуть fixed=0: дрейфа нет, значит и писать нечего. Раньше
    ночной крон переписывал ВСЕ нетерминальные строки каждую ночь и рапортовал их числом
    «counters_healed», по которому невозможно было понять, был ли дрейф (прод-логи 2026-08-29)."""
    owner = await _user(sm, "+79993330077")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner=owner, cid=cid)
    async with sm() as s, s.begin():
        first, scope = await feed_worker.heal_feed_counters(s)
    async with sm() as s, s.begin():
        second, scope_again = await feed_worker.heal_feed_counters(s)
    assert scope == scope_again >= 1  # вещь в проверке участвует оба раза
    assert second == 0, "чистый каталог не должен давать ни одной записи"
    _ = first, item_id
