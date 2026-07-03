"""Apply a moderation result to an Item, and the manual-review queue (D-27).

Auto path (`process_item_moderation`): PENDING → ACTIVE (condition + price snapshot, D-02)
/ NEEDS_REVIEW (low confidence or provider-flagged) / REJECTED (reason). Idempotent — acts
only on a PENDING item; the provider call runs OUTSIDE any DB transaction (a real LLM call
must not hold a row lock). EXIF/GPS is stripped upstream (Sprint 2) — this asserts photos
exist but never re-sends anything user-identifying (D-29).

Manual path (`list_review_queue` / `manual_approve` / `manual_reject`): moderator-only
(D-24), idempotent by status under SELECT FOR UPDATE; manual-approve prices via the SAME
`compute_price_points` as the auto path (no drift).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import CONDITION_RANK, ItemCondition, ItemStatus
from app.models.item import Item
from app.services import analytics
from app.services.moderation import (
    REASON_TEXT,
    ModerationProvider,
    ModerationResult,
    RejectionReason,
    moderate_item_text,
)
from app.services.pricing import compute_price_points
from app.ws.manager import manager

# B-05: a user-declared condition more than one rank above the neuro assessment is a material
# overstatement → price at the neuro level (tolerant policy, owner-locked). ≤1 rank → honor the
# declaration (photo lighting reads a level worse; we don't punish plausible estimation error).
_MATERIAL_GAP = 2


def _resolve_effective_condition(
    declared: ItemCondition | None, neuro: ItemCondition
) -> tuple[ItemCondition, str | None]:
    """(effective_condition, conflict). `effective` prices the item (D-02). conflict is None /
    "minor" (1-rank over, declared kept) / "downgraded" (≥2-rank over → neuro priced)."""
    if declared is None:  # legacy / no declaration → neuro is authoritative
        return neuro, None
    gap = CONDITION_RANK[declared] - CONDITION_RANK[neuro]
    if gap >= _MATERIAL_GAP:
        return neuro, "downgraded"
    return declared, ("minor" if gap == 1 else None)


def _needs_review(result: ModerationResult, threshold: float) -> bool:
    """Route to a human when the provider asked, or either axis is below the confidence
    threshold. A None confidence = no signal on that axis (stub-like) → not a trigger."""
    if result.needs_manual_review:
        return True
    cat = result.confidence_category
    cond = result.confidence_condition
    return (cat is not None and cat < threshold) or (cond is not None and cond < threshold)


def _audit_meta(result: ModerationResult) -> dict[str, Any]:
    """Provider verdict + confidences for the audit trail (D-29). `trans_border` is carried
    by the provider's own meta so an audit can prove which photos left РФ."""
    meta = dict(result.meta)
    meta.setdefault("confidence_category", result.confidence_category)
    meta.setdefault("confidence_condition", result.confidence_condition)
    return meta


async def process_item_moderation(
    sm: async_sessionmaker[AsyncSession],
    item_id: int,
    provider: ModerationProvider,
    *,
    threshold: float | None = None,
) -> None:
    if threshold is None:
        threshold = get_settings().moderation_confidence_threshold

    async with sm() as session:
        item = await session.get(Item, item_id)
        if item is None or item.status != ItemStatus.PENDING:
            return
        category_id = item.category_id
        # B-38: pass the category KEY (taxonomy name, e.g. TOPS_BOTTOMS) as the moderation hint —
        # a bare numeric FK meant nothing to the model. Provider stays DB-free; we resolve here.
        category = await session.get(Category, category_id)
        category_key = category.key if category else str(category_id)
        photo_keys = list(item.photos)
        owner_id = item.owner_id
        declared = item.declared_condition
        title = item.title
        description = item.description

    # B-40: cheap Haiku text screen FIRST — prohibited text (banned goods, contacts-to-bypass,
    # selling-for-money, toxic) → REJECT before the pricier vision call. Fail-open in the helper.
    text_result = await moderate_item_text(get_settings(), title=title, description=description)
    if not text_result.approved:
        async with sm() as session, session.begin():
            item = await session.get(Item, item_id, with_for_update=True)
            if item is None or item.status != ItemStatus.PENDING:
                return  # raced / already processed
            item.status = ItemStatus.REJECTED
            reason_text = REASON_TEXT.get(RejectionReason.PROHIBITED)
            item.rejected_reason = reason_text or "Не прошла проверку."
            item.moderation_meta = {**(item.moderation_meta or {}), "text": text_result.meta}
            analytics.emit(session, f"item_moderated:{item.status.value}", item_id=item.id)
            reject_payload = _moderated_payload(item)
        await manager.send_to_user(owner_id, reject_payload)
        return

    result = await provider.moderate(
        item_id=item_id,
        category_id=category_id,
        category_key=category_key,
        declared_condition=declared,
        photo_keys=photo_keys,
    )

    payload: dict[str, Any] | None = None
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.status != ItemStatus.PENDING:
            return  # raced / already processed
        item.moderation_meta = _audit_meta(result)
        item.defect_flags = result.flags or None  # B-05: descriptive defect tags for the card
        if not result.approved:
            item.status = ItemStatus.REJECTED
            reason = REASON_TEXT.get(result.reason) if result.reason else None
            item.rejected_reason = reason or "Не прошла проверку."
        elif result.condition is None or _needs_review(result, threshold):
            # Low confidence (esp. condition → price, D-02) or provider-flagged → manual queue.
            # A material conflict at low neuro confidence lands here too (no shaky auto-downgrade).
            item.status = ItemStatus.NEEDS_REVIEW
        else:
            category = await session.get(Category, result.category_id or item.category_id)
            if category is None:
                item.status = ItemStatus.REJECTED
                item.rejected_reason = "Не прошла проверку."
            else:
                # B-05: effective condition = user-declared, unless the neuro-sanitizer caught a
                # material (≥2-rank) overstatement → downgrade to neuro. Snapshot price from it.
                effective, conflict = _resolve_effective_condition(
                    item.declared_condition, result.condition
                )
                item.category_id = category.id
                item.condition = effective
                item.price_points = compute_price_points(category.base_price_points, effective)
                item.moderation_meta = {
                    **(item.moderation_meta or {}),
                    "declared_condition": (
                        item.declared_condition.value if item.declared_condition else None
                    ),
                    "neuro_condition": result.condition.value,
                    "effective_condition": effective.value,
                    "condition_conflict": conflict,
                }
                item.status = ItemStatus.ACTIVE
        analytics.emit(session, f"item_moderated:{item.status.value}", item_id=item.id)
        payload = _moderated_payload(item)

    # Best-effort WS to the owner (worker is a separate process — single-process dev reaches
    # the socket; multi-process is a no-op until Valkey pub/sub, S8 — mobile reconciles on
    # MyItems focus-refetch). Outside the txn, after commit.
    if payload is not None:
        await manager.send_to_user(owner_id, payload)


def _moderated_payload(item: Item) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "item:moderated",
        "item_id": item.id,
        "status": item.status.value,
    }
    if item.status == ItemStatus.ACTIVE:
        payload["price_points"] = item.price_points
        payload["condition"] = item.condition.value if item.condition else None
    elif item.status == ItemStatus.REJECTED:
        payload["rejected_reason"] = item.rejected_reason
    return payload


# ───────────────────────────── manual review queue (D-27) ─────────────────────────────


@dataclass(frozen=True)
class QueueItemView:
    id: int
    title: str
    category_id: int
    photos: list[str]  # S3 keys; the router maps to presigned URLs
    declared_condition: ItemCondition | None  # B-05: what the user claimed (moderator context)
    confidence_category: float | None
    confidence_condition: float | None
    moderation_meta: dict[str, Any] | None
    resubmit_count: int
    created_at: datetime


async def list_review_queue(
    sm: async_sessionmaker[AsyncSession], *, limit: int, offset: int
) -> list[QueueItemView]:
    """FIFO (oldest first) page of NEEDS_REVIEW items for a moderator."""
    async with sm() as session:
        rows = await session.scalars(
            select(Item)
            .where(Item.status == ItemStatus.NEEDS_REVIEW)
            .order_by(Item.created_at.asc(), Item.id.asc())
            .offset(offset)
            .limit(limit)
        )
        items = list(rows)
    out: list[QueueItemView] = []
    for it in items:
        meta = it.moderation_meta or {}
        out.append(
            QueueItemView(
                id=it.id,
                title=it.title,
                category_id=it.category_id,
                photos=list(it.photos),
                declared_condition=it.declared_condition,
                confidence_category=_meta_float(meta, "confidence_category"),
                confidence_condition=_meta_float(meta, "confidence_condition"),
                moderation_meta=it.moderation_meta,
                resubmit_count=it.resubmit_count,
                created_at=it.created_at,
            )
        )
    return out


def _meta_float(meta: dict[str, Any], key: str) -> float | None:
    value = meta.get(key)
    return float(value) if isinstance(value, (int, float)) else None


async def manual_approve(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    moderator_id: int,
    condition: ItemCondition,
    category_id: int,
) -> tuple[int, dict[str, Any]]:
    """Moderator approves a NEEDS_REVIEW item: set condition + (possibly corrected) category,
    snapshot the price (D-02, same `compute_price_points`), → ACTIVE. Idempotent by status
    (FOR UPDATE re-check): a second call on an already-resolved item → 422. Returns the WS
    payload (owner notify) for the router to fan out."""
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.NEEDS_REVIEW:
            raise AppError("not_in_review", "Вещь уже обработана.", 422)
        category = await session.get(Category, category_id)
        if category is None:
            raise AppError("category_not_found", "Категория не найдена.", 422)
        item.category_id = category.id
        item.condition = condition
        item.price_points = compute_price_points(category.base_price_points, condition)
        item.status = ItemStatus.ACTIVE
        item.rejected_reason = None
        item.moderation_meta = {
            **(item.moderation_meta or {}),
            "manual_approve": True,
            "moderator_id": moderator_id,
        }
        payload = _moderated_payload(item)
        owner_id = item.owner_id
    return owner_id, payload


async def manual_reject(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    moderator_id: int,
    reason: RejectionReason,
) -> tuple[int, dict[str, Any]]:
    """Moderator rejects a NEEDS_REVIEW item → REJECTED with an enumerated reason. No ledger
    write (the item never priced, never held). Idempotent by status. Returns the WS payload."""
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.NEEDS_REVIEW:
            raise AppError("not_in_review", "Вещь уже обработана.", 422)
        item.status = ItemStatus.REJECTED
        item.rejected_reason = REASON_TEXT[reason]
        item.moderation_meta = {
            **(item.moderation_meta or {}),
            "manual_reject": True,
            "moderator_id": moderator_id,
            "reason": reason.value,
        }
        payload = _moderated_payload(item)
        owner_id = item.owner_id
    return owner_id, payload
