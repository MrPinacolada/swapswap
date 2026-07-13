"""Feed ranking (docs/architecture/feed-algorithm.md, Layer 1): the pure scoring model, the
denormalized signal counters (+ self-favorite fix), the recompute/impression worker, the lifecycle
seed, and the ranked read-path (behind feed_ranking_enabled)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction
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
