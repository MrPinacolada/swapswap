"""Liquidity-funnel analytics (D-34). ANONYMIZED first-party events: no raw user_id, no PD
in props (enforced here, fail-loud). City-level geo is allowed. The 72h-liquidity cohort is
computed by SQL over the production tables (see `liquidity_cohort_sql`), not from this stream.

`emit()` inserts one row into the CALLER's transaction — the event is committed iff the
business action commits (no phantom events from a rolled-back swipe/deal).
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics_event import AnalyticsEvent

# Keys that would make an event ПД — forbidden in props (152-ФЗ «обезличенном виде», Цель-6).
_FORBIDDEN_PROP_KEYS = frozenset(
    {"phone", "name", "lat", "lon", "avatar_url", "text", "email", "district", "user_id"}
)


def session_hash(token: str | None) -> str | None:
    """Pseudonymous session id from a bearer token (sha256 prefix) — never the token itself,
    never user_id. Optional; events are usable without it."""
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else None


def emit(
    session: AsyncSession,
    event_type: str,
    *,
    session_id: str | None = None,
    item_id: int | None = None,
    deal_id: int | None = None,
    props: dict[str, Any] | None = None,
) -> None:
    """Stage one analytics row in the caller's transaction. Raises if props carries a PD key."""
    if props:
        leaked = _FORBIDDEN_PROP_KEYS & props.keys()
        if leaked:
            raise ValueError(f"analytics props must not contain PD keys: {sorted(leaked)}")
    session.add(
        AnalyticsEvent(
            event_type=event_type,
            session_id=session_id,
            item_id=item_id,
            deal_id=deal_id,
            props=props,
        )
    )


# 72h-liquidity cohort by city + activation-day (D-34). Read-only; run against the prod DB.
liquidity_cohort_sql = """
SELECT
    u.city,
    date(i.activated_at AT TIME ZONE 'UTC') AS cohort_day,
    count(*) AS items_activated,
    count(*) FILTER (
        WHERE i.status = 'HANDED_OVER'
          AND i.terminal_at <= i.activated_at + interval '72 hours'
    ) AS handed_over_72h,
    round(
        count(*) FILTER (
            WHERE i.status = 'HANDED_OVER'
              AND i.terminal_at <= i.activated_at + interval '72 hours'
        )::numeric / nullif(count(*), 0) * 100, 1
    ) AS liquidity_pct
FROM items i
JOIN users u ON u.id = i.owner_id
WHERE i.activated_at IS NOT NULL
  AND i.activated_at >= now() - interval '14 days'
GROUP BY u.city, cohort_day
ORDER BY cohort_day DESC, liquidity_pct DESC NULLS LAST;
"""
