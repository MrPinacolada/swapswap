"""ARQ cron: recompute Item.feed_score for the ranked feed (docs/architecture/feed-algorithm.md).
Runs every 5 minutes. Two steps: (1) drain the Valkey impression buffer into Item.impressions,
(2) rescore every ACTIVE item with the pure `feed_ranking.compute_feed_score`. Single writer of
feed_score — no incremental writes elsewhere, so there's no two-writer race on the column.

Idempotent: the score is a pure function of stable state + `now()`, so a replay (ARQ retry) just
recomputes the same values (modulo clock drift). The impression flush is atomic (RENAME swap), so a
crash mid-flush at worst loses a few minutes of impressions (a non-financial signal — acceptable).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services import feed_ranking
from app.ws.manager import manager


async def flush_impressions(session: AsyncSession, r: Redis) -> int:
    """Atomically swap the pending impression hash aside and add its deltas to Item.impressions.
    Returns the count touched. New impressions accrue in a fresh `pending` while we drain."""
    if not await r.exists(feed_ranking.IMPRESSIONS_PENDING):
        return 0
    await r.rename(feed_ranking.IMPRESSIONS_PENDING, feed_ranking.IMPRESSIONS_FLUSHING)
    counts: dict[str, str] = await r.hgetall(feed_ranking.IMPRESSIONS_FLUSHING)  # type: ignore[misc]
    for item_id, delta in counts.items():
        await session.execute(
            update(Item)
            .where(Item.id == int(item_id))
            .values(impressions=Item.impressions + int(delta))
        )
    await r.delete(feed_ranking.IMPRESSIONS_FLUSHING)
    return len(counts)


async def rescore(session: AsyncSession, *, now: datetime | None = None) -> int:
    """Recompute feed_score for every ACTIVE item. Returns the count scored. Caller commits."""
    settings = get_settings()
    at = now or datetime.now(UTC)
    rows = (
        await session.execute(
            select(
                Item.id,
                Item.condition,
                Item.activated_at,
                Item.favorite_count,
                Item.left_count,
                Item.request_count,
                Item.impressions,
                Item.presentation_quality,
                Item.owner_id,
                User.rating,
                User.banned_until,
                Category.group_key,  # сезонность (owner 2026-07-24)
            )
            .join(User, User.id == Item.owner_id)
            .join(Category, Category.id == Item.category_id)
            .where(Item.status == ItemStatus.ACTIVE)
        )
    ).all()
    if not rows:
        return 0
    owner_ids = {row.owner_id for row in rows}
    # D-13 denominator per owner: deals that reached AGREED (accepted_at set) with them as a party.
    denom_rows = (
        await session.execute(
            select(User.id, func.count(Deal.id))
            .join(
                Deal,
                or_(Deal.giver_id == User.id, Deal.receiver_id == User.id)
                & Deal.accepted_at.isnot(None),
            )
            .where(User.id.in_(owner_ids))
            .group_by(User.id)
        )
    ).all()
    denom = {owner_id: count for owner_id, count in denom_rows}

    updates = [
        {
            "id": row.id,
            "feed_score": feed_ranking.compute_feed_score(
                settings,
                now=at,
                condition=row.condition,
                activated_at=row.activated_at,
                favorite_count=row.favorite_count,
                left_count=row.left_count,
                request_count=row.request_count,
                impressions=row.impressions,
                owner_rating=row.rating,
                owner_deal_denom=denom.get(row.owner_id, 0),
                owner_banned_until=row.banned_until,
                presentation_quality=row.presentation_quality,
                group_key=row.group_key,
            ),
        }
        for row in rows
    ]
    await session.execute(update(Item), updates)  # bulk UPDATE by primary key (one round-trip)
    return len(updates)


async def autohide_rejected(session: AsyncSession, *, settings: Any = None) -> int:
    """§5: the crowd self-moderates junk. Flip ACTIVE items with a high, statistically-sure
    left-rate → NEEDS_REVIEW (out of the deck, into the moderator queue). Gate = impressions ≥ N
    AND Wilson-95% lower bound of the left-rate ≥ threshold AND unique left-swipers ≥ floor
    (`left_count` is deduped 1/user by the SwipeLeft PK). Returns the count hidden. Silent to the
    owner (ux hard-rule §3: never surface «тебя много скипают»). Idempotent — a hidden item isn't
    ACTIVE anymore, so it won't re-trigger."""
    s = settings or get_settings()
    rows = (
        await session.execute(
            select(Item.id, Item.left_count, Item.impressions).where(
                Item.status == ItemStatus.ACTIVE,
                Item.impressions >= s.feed_rej_min_impressions,
                Item.left_count >= s.feed_autohide_min_unique,
            )
        )
    ).all()
    hide_ids = [
        row.id
        for row in rows
        if feed_ranking._wilson_lb(row.left_count, row.impressions) >= s.feed_autohide_wlb
    ]
    if hide_ids:
        await session.execute(
            update(Item).where(Item.id.in_(hide_ids)).values(status=ItemStatus.NEEDS_REVIEW)
        )
    return len(hide_ids)


# §8 counter-healing (nightly): recompute the denormalized signal counters from the source tables so
# any drift in the fast-path increments is bounded to a day. Scoped to non-terminal items (the only
# ones the feed/score touch). The favorite recompute folds in the §5 dampener: a favorite from a
# brand-new AND unproven account (younger than cutoff AND with no accepted deal) counts `:damp`
# (fake-farm guard — an aged account, or a new one that completed a real deal, counts full); round()
# keeps favorite_count an integer. left_count/request_count are plain source counts.
_HEAL_LEFT_SQL = text(
    "UPDATE items i SET left_count = COALESCE("
    "(SELECT count(*) FROM swipe_lefts sl WHERE sl.item_id = i.id), 0) "
    "WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')"
)
_HEAL_REQUEST_SQL = text(
    "UPDATE items i SET request_count = COALESCE("
    "(SELECT count(*) FROM deals d WHERE d.item_id = i.id), 0) "
    "WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')"
)
_HEAL_FAVORITE_SQL = text(
    "UPDATE items i SET favorite_count = COALESCE((SELECT round(sum(CASE "
    "WHEN u.created_at > :cutoff AND NOT EXISTS ("
    "SELECT 1 FROM deals d WHERE (d.giver_id = u.id OR d.receiver_id = u.id) "
    "AND d.accepted_at IS NOT NULL) THEN :damp ELSE 1.0 END)) "
    "FROM favorites f JOIN users u ON u.id = f.user_id WHERE f.item_id = i.id), 0) "
    "WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')"
)


async def heal_feed_counters(
    session: AsyncSession, *, now: datetime | None = None, settings: Any = None
) -> int:
    """§8: set-based recompute of favorite/left/request counters from source, so the fast-path +1s
    can stay dumb. Returns the count of non-terminal items in scope. Idempotent (pure recompute)."""
    s = settings or get_settings()
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(hours=s.feed_heal_young_hours)
    await session.execute(_HEAL_LEFT_SQL)
    await session.execute(_HEAL_REQUEST_SQL)
    await session.execute(
        _HEAL_FAVORITE_SQL, {"cutoff": cutoff, "damp": s.feed_favorite_young_damp}
    )
    scope = await session.scalar(
        select(func.count())
        .select_from(Item)
        .where(Item.status.in_([ItemStatus.ACTIVE, ItemStatus.NEEDS_REVIEW]))
    )
    return scope or 0


async def heal_feed_counters_cron(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Nightly cron entry (ctx unused). Bounds counter drift to 24h + applies the §5 dampener."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        healed = await heal_feed_counters(session)
    return {"counters_healed": healed}


# §6 off-ramp (D-51): the copy version the owner sees at offer-time. Stored on the item so the
# future real-transfer epic can prove WHICH offer text an owner acted on. Bump on any copy change.
HANDOFF_OFFER_VERSION = "v1"


async def offer_handoff(
    session: AsyncSession, *, now: datetime | None = None, settings: Any = None
) -> list[tuple[int, int]]:
    """§6 off-ramp: flag unclaimed items so the owner can be offered the charity/keep/remove choice.
    Eligible = ACTIVE, zero response (favorite_count == 0 AND request_count == 0 — both monotonic,
    never decremented below a real signal), no live offer, under the re-ask cap, and a full
    `handoff_offer_days` window elapsed since the LATER of activation / last offer (cooldown). Only
    FLAGS + stamps (never removes — that's the owner's explicit tap). Returns (item_id, owner_id)
    for the best-effort WS fan-out. Durable idempotency: re-runs only re-flag rows still false."""
    s = settings or get_settings()
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(days=s.handoff_offer_days)
    rows = (
        await session.execute(
            select(Item.id, Item.owner_id).where(
                Item.status == ItemStatus.ACTIVE,
                Item.favorite_count == 0,
                Item.request_count == 0,
                Item.needs_handoff.is_(False),
                Item.handoff_offer_count < s.handoff_offer_max_count,
                Item.activated_at.isnot(None),
                # cooldown anchored to max(activated_at, handoff_offered_at) (offered ≥ activated)
                func.coalesce(Item.handoff_offered_at, Item.activated_at) <= cutoff,
            )
        )
    ).all()
    if rows:
        await session.execute(
            update(Item)
            .where(Item.id.in_([row.id for row in rows]))
            .values(
                needs_handoff=True,
                handoff_offered_at=at,
                handoff_offer_count=Item.handoff_offer_count + 1,
                handoff_offer_version=HANDOFF_OFFER_VERSION,
            )
        )
    return [(row.id, row.owner_id) for row in rows]


async def offer_handoff_cron(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Nightly cron entry (ctx unused). Flag eligible items, then best-effort WS to each owner."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        offers = await offer_handoff(session)
    for item_id, owner_id in offers:
        await manager.send_to_user(owner_id, {"type": "item:handoff_offer", "item_id": item_id})
    return {"handoff_offered": len(offers)}


async def recompute_feed_scores(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx unused). Flush impressions → auto-hide crowd-rejected → rescore the rest.
    Order matters: flush first so the auto-hide gate sees current impressions; hide before rescore
    so we don't waste a score on an item leaving the deck this tick."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        flushed = await flush_impressions(session, redis)
        hidden = await autohide_rejected(session)
        scored = await rescore(session)
    return {"impressions_flushed": flushed, "auto_hidden": hidden, "scored": scored}
