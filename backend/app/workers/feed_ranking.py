"""ARQ cron: recompute Item.feed_score for the ranked feed (docs/architecture/feed-algorithm.md).
Runs every 5 minutes. Two steps: (1) drain the Valkey impression buffer into Item.impressions,
(2) rescore every ACTIVE item with the pure `feed_ranking.compute_feed_score`. Single writer of
feed_score — no incremental writes elsewhere, so there's no two-writer race on the column.

Idempotent: the score is a pure function of stable state + `now()`, so a replay (ARQ retry) just
recomputes the same values (modulo clock drift). The impression flush is atomic (RENAME swap), so a
crash mid-flush at worst loses a few minutes of impressions (a non-financial signal — acceptable).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.deal import Deal
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services import feed_ranking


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
            )
            .join(User, User.id == Item.owner_id)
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
            ),
        }
        for row in rows
    ]
    await session.execute(update(Item), updates)  # bulk UPDATE by primary key (one round-trip)
    return len(updates)


async def recompute_feed_scores(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx unused). Flush impressions, then rescore all ACTIVE items."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        flushed = await flush_impressions(session, redis)
        scored = await rescore(session)
    return {"impressions_flushed": flushed, "scored": scored}
