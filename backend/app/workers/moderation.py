"""ARQ task: run neuromoderation for one item + the stuck-PENDING sweeper (B-53)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import SessionFactory
from app.models.category import Category
from app.models.enums import BgStatus, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, consent_gate
from app.services.moderation import ModerationProvider
from app.services.moderation_service import process_item_moderation

_STUCK_PENDING_HOURS = 2
# D-66 (tester LOW-1): bg-removal PENDING без живой джобы (воркер упал / enqueue потерян) —
# вечный скелетон «убираем фон…» без выхода (retry 409 разрешён только из FAILED). Ключ — по
# updated_at: ручной ретрай снова ставит PENDING и бампает updated_at → свежий ретрай не свипнется.
_STUCK_BG_MINUTES = 30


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
    async with sm() as session:
        owner = await session.get(User, item.owner_id)
    if not consent_gate.foreign_allowed(owner, "vision"):
        # Волна 7 (M-6): без согласия владельца модель не зовём, а жалобы разбирает человек —
        # иначе отзыв согласия защищал бы вещь от жалоб (tester №2, security L4).
        async with sm() as session, session.begin():
            item = await session.get(Item, item_id, with_for_update=True)
            if item is None or item.status != ItemStatus.ACTIVE:
                return None
            item.status = ItemStatus.NEEDS_REVIEW
            item.moderation_meta = {
                **(item.moderation_meta or {}),
                "reported_recheck": "manual",
                "fallback": "no_consent",
            }
            analytics.emit(session, "item_reported_recheck:manual", item_id=item.id)
        return "manual"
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
            select(Item).where(Item.status == ItemStatus.PENDING).with_for_update(skip_locked=True)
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

    bg_swept = await sweep_stuck_wardrobe_bg(SessionFactory, minutes=_STUCK_BG_MINUTES)
    return {"swept": swept, "wardrobe_bg": bg_swept}


async def run_wardrobe_bg_sweep(ctx: dict[str, Any], *_args: Any, **_kwargs: Any) -> int:
    """Свип зависших вырезок фона — своим кроном, без привязки к Даром (tester 19.10 N-1): в 2.0
    Даром выключен, а вещи в Шкаф переносит и сервер (вход, рост Шкафа). Идемпотентен, повтор
    рядом с `sweep_stuck_pending` безвреден."""
    return await sweep_stuck_wardrobe_bg(SessionFactory, minutes=_STUCK_BG_MINUTES)


async def sweep_stuck_wardrobe_bg(sm: async_sessionmaker[AsyncSession], *, minutes: int) -> int:
    """Гардероб (D-66): застрявший bg-removal → FAILED, чтобы у юзера появился «Повторить»
    вместо вечного скелетона. Тот же fail-closed-принцип, что и вещи в sweep_stuck_pending."""
    cutoff = datetime.now(UTC) - timedelta(minutes=minutes)
    swept = 0
    async with sm() as session, session.begin():
        rows = await session.scalars(
            select(WardrobeItem)
            .where(WardrobeItem.bg_status == BgStatus.PENDING, WardrobeItem.updated_at < cutoff)
            .with_for_update(skip_locked=True)  # не клоббер живой джобы, дорабатывающей рядом
        )
        for wi in rows:
            wi.bg_status = BgStatus.FAILED
            swept += 1
    return swept
