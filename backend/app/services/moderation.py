"""Neuromoderation behind a swappable interface (D-05). MVP = StubModerationProvider
(auto-approve, assigns GOOD so the points-reveal UX is testable from the first upload).
A real (possibly foreign) LLM/vision provider lands in Sprint 7 behind this same interface.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import Settings
from app.models.enums import ItemCondition


class RejectionReason(enum.StrEnum):
    PHOTO_UNCLEAR = "photo_unclear"
    WRONG_CATEGORY = "wrong_category"
    PROHIBITED = "prohibited"


# User-facing reason copy (UX gate §5).
REASON_TEXT: dict[RejectionReason, str] = {
    RejectionReason.PHOTO_UNCLEAR: "Фото не показывает вещь. Попробуй снять при хорошем освещении.",
    RejectionReason.WRONG_CATEGORY: "Это не похоже на одежду. В SWAP только гардероб.",
    RejectionReason.PROHIBITED: "Фотография нарушает правила.",
}


@dataclass(frozen=True)
class ModerationResult:
    approved: bool
    condition: ItemCondition | None = None
    category_id: int | None = None  # confirmed/corrected category (None = keep submitted)
    reason: RejectionReason | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class ModerationProvider(Protocol):
    async def moderate(
        self, *, item_id: int, category_id: int, photo_keys: list[str]
    ) -> ModerationResult: ...


class StubModerationProvider:
    """Auto-approve every valid upload as GOOD, keep the submitted category."""

    async def moderate(
        self, *, item_id: int, category_id: int, photo_keys: list[str]
    ) -> ModerationResult:
        return ModerationResult(
            approved=True,
            condition=ItemCondition.GOOD,
            category_id=category_id,
            meta={"provider": "stub", "auto_approved": True},
        )


def make_moderation_provider(settings: Settings) -> ModerationProvider:
    # Only the stub for now; real RF-resident / foreign provider selection lands in Sprint 7.
    return StubModerationProvider()
