"""ARQ task: run neuromoderation for one item + the stuck-PENDING sweeper (B-53)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import SessionFactory
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.services import analytics
from app.services.moderation import ModerationProvider
from app.services.moderation_service import process_item_moderation

_STUCK_PENDING_HOURS = 2


async def moderate_item(ctx: dict[str, Any], item_id: int) -> None:
    provider: ModerationProvider = ctx["moderation_provider"]
    await process_item_moderation(SessionFactory, item_id, provider)


async def process_report_recheck(
    sm: async_sessionmaker[AsyncSession], item_id: int, provider: ModerationProvider
) -> str | None:
    """§6: report-triggered re-check of an ACTIVE item. One vision pass; DEMOTE only on a clear
    verdict (prohibited / not-clothing → REJECTED, borderline → NEEDS_REVIEW). Never re-prices and
    never hides a clean item — an unfounded report can't yank it (no «смотритель» drama). A
    transient provider failure leaves the item ACTIVE (a later report re-triggers). Returns outcome
    (`rejected` / `manual` / `kept`) or None when there was nothing to re-check."""
    async with sm() as session:
        row = (
            await session.execute(
                select(Item, Category.key)
                .join(Category, Category.id == Item.category_id)
                .where(Item.id == item_id)
            )
        ).first()
    if row is None or row[0].status != ItemStatus.ACTIVE:
        return None  # already gone / already demoted since the report
    item, category_key = row
    try:
        result = await provider.moderate(
            item_id=item.id,
            category_id=item.category_id,
            category_key=category_key,
            declared_condition=item.declared_condition,
            photo_keys=item.photos,
        )
    except Exception:  # noqa: BLE001 — transient neuro blip → leave ACTIVE, a later report re-tries
        return None
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.status != ItemStatus.ACTIVE:
            return None
        meta = dict(item.moderation_meta or {})
        if not result.approved:
            item.status = ItemStatus.REJECTED
            item.rejected_reason = "Вещь снята после повторной проверки по жалобам."
            outcome = "rejected"
        elif result.needs_manual_review:
            item.status = ItemStatus.NEEDS_REVIEW
            outcome = "manual"
        else:
            outcome = "kept"  # unfounded report — item stays in the deck
        meta["reported_recheck"] = outcome
        item.moderation_meta = meta
        analytics.emit(session, f"item_reported_recheck:{outcome}", item_id=item.id)
    return outcome


async def remoderate_item(ctx: dict[str, Any], item_id: int) -> None:
    provider: ModerationProvider = ctx["moderation_provider"]
    await process_report_recheck(SessionFactory, item_id, provider)


async def sweep_stuck_pending(ctx: dict[str, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """B-53 backstop: a PENDING item whose moderation job died (job_timeout / worker crash) would
    hang invisible forever — after N hours it goes to the human queue (fail-to-HUMAN: exhausting
    the pipeline must never fail-open). Keyed off meta.pending_since (stamped at create/resubmit),
    NOT created_at — an old item resubmitted today must not be swept mid-run."""
    cutoff = datetime.now(UTC) - timedelta(hours=_STUCK_PENDING_HOURS)
    swept = 0
    async with SessionFactory() as session, session.begin():
        # QS-L17 (B-65): FOR UPDATE (skip_locked) — without a row lock the sweep could overwrite a
        # verdict that flipped PENDING→ACTIVE between this SELECT and the UPDATE (lost update). With
        # the lock, a row a concurrent _apply_verdict committed is excluded by the WHERE, and one
        # it's mid-flight on is skipped (retried next run) rather than clobbered.
        rows = await session.scalars(
            select(Item)
            .where(Item.status == ItemStatus.PENDING)
            .with_for_update(skip_locked=True)
        )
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
