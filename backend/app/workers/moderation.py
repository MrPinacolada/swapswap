"""ARQ task: run neuromoderation for one item + the stuck-PENDING sweeper (B-53)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.db import SessionFactory
from app.models.enums import ItemStatus
from app.models.item import Item
from app.services import analytics
from app.services.moderation import ModerationProvider
from app.services.moderation_service import process_item_moderation

_STUCK_PENDING_HOURS = 2


async def moderate_item(ctx: dict[str, Any], item_id: int) -> None:
    provider: ModerationProvider = ctx["moderation_provider"]
    await process_item_moderation(SessionFactory, item_id, provider)


async def sweep_stuck_pending(ctx: dict[str, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """B-53 backstop: a PENDING item whose moderation job died (job_timeout / worker crash) would
    hang invisible forever — after N hours it goes to the human queue (fail-to-HUMAN: exhausting
    the pipeline must never fail-open). Keyed off meta.pending_since (stamped at create/resubmit),
    NOT created_at — an old item resubmitted today must not be swept mid-run."""
    cutoff = datetime.now(UTC) - timedelta(hours=_STUCK_PENDING_HOURS)
    swept = 0
    async with SessionFactory() as session, session.begin():
        rows = await session.scalars(select(Item).where(Item.status == ItemStatus.PENDING))
        for item in rows:
            meta = dict(item.moderation_meta or {})
            since_raw = meta.get("pending_since")
            since: datetime | None = None
            if isinstance(since_raw, str):
                try:
                    since = datetime.fromisoformat(since_raw)
                except ValueError:
                    since = None
            started = since or item.created_at
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            if started is not None and started < cutoff:
                item.status = ItemStatus.NEEDS_REVIEW
                item.moderation_meta = {**meta, "fallback": "stuck_pending_swept"}
                analytics.emit(session, "item_moderated:needs_review", item_id=item.id)
                swept += 1
    return {"swept": swept}
