"""ARQ cron: auto-end published events past their ends_at (D-49). Runs every 5 minutes.

The DB flip PUBLISHED→ENDED is the reliable deliverable — GET /events/active already double-
filters on ends_at, so a lagging sweep never leaks a past event; this just keeps the status clean
for the CRM and drops the banner from open sessions. WS fanout here is BEST-EFFORT (the worker is a
separate process; delivery rides the Valkey channel), same as deal_timeout.
"""

from __future__ import annotations

from typing import Any

from app.core.db import SessionFactory
from app.services import event_service
from app.ws.manager import manager


async def run_event_sweep(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx unused). Flips due events to ENDED and nudges anyone who saw them."""
    _ = ctx
    async with SessionFactory() as session:
        ended = await event_service.sweep_ended(session)
        await session.commit()
    for event_id, seen_ids in ended:
        for uid in seen_ids:
            await manager.send_to_user(uid, {"type": "event:ended", "event_id": event_id})
    return {"events_ended": len(ended)}
