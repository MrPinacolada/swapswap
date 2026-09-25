"""Auto-stamp lifecycle timestamps on status transitions (D-32/D-33/D-34 retention +
analytics anchors). ONE `before_flush` listener stamps the anchors whenever a status enters
its target state, so no transition call-site (there are ~16 across deal_service) can forget,
and the retention workers always have a precise, consistent clock:

- `Item.activated_at` — set on the FIRST → ACTIVE (the 72h-liquidity clock; not reset on a
  later re-activation after a fallen-through deal).
- `Item.reactivated_at` — set on EVERY → ACTIVE (L26: окно вливания живой колоды).
- `Item.terminal_at` — set on → HANDED_OVER / REJECTED (photo-purge clock); CLEARED when the
  item leaves a terminal status (e.g. REJECTED → PENDING on resubmit) so it isn't purged.
- `Deal.cancelled_at` — set on → CANCELLED (chat-purge clock).

Imported for its side effect (the listener registration) by models/__init__.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus
from app.models.item import Item
from app.services.feed_ranking import freshness_seed

# WITHDRAWN — терминал: вещи больше нет, держать её фото и точные координаты незачем. Отличие от
# CHARITY_PENDING (который намеренно НЕ терминал, см. докстринг ItemStatus) осознанное: там вещь
# ещё предстоит физически передать партнёру, здесь — хозяйка её просто убрала.
_ITEM_TERMINAL = (ItemStatus.HANDED_OVER, ItemStatus.REJECTED, ItemStatus.WITHDRAWN)


@event.listens_for(Session, "before_flush")
def _stamp_lifecycle(session: Session, flush_context: Any, instances: Any) -> None:
    now = datetime.now(UTC)
    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, Item):
            if not inspect(obj).attrs.status.history.added:
                continue  # status not (re)assigned in this flush
            if obj.status == ItemStatus.ACTIVE:
                if obj.activated_at is None:
                    obj.activated_at = now  # first activation only
                    # Feed ranking (Layer 1): seed a fresh score so a new item ranks high
                    # right away, before the worker's first recompute (freshness = top weight).
                    # presentation_quality (Layer 2) is already set by the neuro pass at this point.
                    obj.feed_score = freshness_seed(
                        get_settings(), obj.condition, obj.presentation_quality
                    )
                # L26: каждый вход в ACTIVE — окно рантайм-вливания колоды его видит.
                obj.reactivated_at = now
                obj.terminal_at = None
            elif obj.status in _ITEM_TERMINAL:
                obj.terminal_at = now
            else:
                obj.terminal_at = None  # PENDING/NEEDS_REVIEW/etc. → not purgeable
        elif isinstance(obj, Deal):
            if not inspect(obj).attrs.status.history.added:
                continue
            if obj.status == DealStatus.CANCELLED and obj.cancelled_at is None:
                obj.cancelled_at = now
