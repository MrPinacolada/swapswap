"""Domain enums for the SWAP data model."""

from __future__ import annotations

import enum


class PointsTxType(enum.StrEnum):
    """Append-only ledger entry types. Sign convention (D-07):

    SIGNUP_BONUS / RELEASE / CREDIT  > 0
    HOLD                             < 0
    DEBIT  — reserved for admin/penalty, NOT in the MVP success-path.
    """

    SIGNUP_BONUS = "SIGNUP_BONUS"
    HOLD = "HOLD"
    RELEASE = "RELEASE"
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"


class ItemType(enum.StrEnum):
    """GIVEAWAY active in MVP; BARTER/SALE reserved (§10 ТЗ, Этап 3)."""

    GIVEAWAY = "GIVEAWAY"
    BARTER = "BARTER"
    SALE = "SALE"


class ItemStatus(enum.StrEnum):
    """PENDING → ACTIVE → PENDING_ACCEPTANCE → RESERVED → HANDED_OVER / REJECTED (D-18).

    PENDING_ACCEPTANCE — a receiver requested («Хочу забрать»); the item leaves the
    feed while the giver accept-gates. → RESERVED on accept, → ACTIVE on decline/timeout.

    NEEDS_REVIEW — moderation was low-confidence (esp. condition, which sets the price,
    D-02) or the provider flagged it; the item waits in the manual queue (D-27). Not in the
    feed. → ACTIVE / REJECTED on a moderator decision, → PENDING on owner resubmit.
    """

    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PENDING_ACCEPTANCE = "PENDING_ACCEPTANCE"
    RESERVED = "RESERVED"
    HANDED_OVER = "HANDED_OVER"
    REJECTED = "REJECTED"


class ItemCondition(enum.StrEnum):
    """Freshness axis; moves the price (D-02). User-declares at upload, the neuro-sanitizer
    verifies (B-05). Order best→worst: NEW > LIKE_NEW > GOOD > FAIR (see CONDITION_RANK)."""

    NEW = "NEW"
    LIKE_NEW = "LIKE_NEW"  # B-05: надевали пару раз, износа нет
    GOOD = "GOOD"
    FAIR = "FAIR"


# B-05: freshness rank (higher = better) for the user-declared vs neuro-assessed gap check.
# Overstatement = declared rank − neuro rank; ≥2 → material conflict → downgrade (D-02 amendment).
CONDITION_RANK: dict[ItemCondition, int] = {
    ItemCondition.NEW: 3,
    ItemCondition.LIKE_NEW: 2,
    ItemCondition.GOOD: 1,
    ItemCondition.FAIR: 0,
}


class DealStatus(enum.StrEnum):
    """Deal lifecycle (D-19/D-20/D-21). Receiver requests → giver accept-gate →
    two-phase confirm; dispute/timeout branches per deal-flow.md.

    REQUESTED       — receiver tapped «Хочу забрать»; NO hold yet; awaiting giver.
    AGREED          — giver accepted: HOLD placed, item RESERVED, chat open.
    GIVER_CONFIRMED — giver tapped «Я отдала»; awaiting receiver «Я забрала».
    DISPUTED        — «проблема»; timers frozen, manual moderation.
    COMPLETED       — both confirmed / 72h auto-settle. Terminal (CREDIT to giver).
    CANCELLED       — decline / cancel / timeout / dispute-for-receiver. Terminal.
    """

    REQUESTED = "REQUESTED"
    AGREED = "AGREED"
    GIVER_CONFIRMED = "GIVER_CONFIRMED"
    DISPUTED = "DISPUTED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


# A deal that occupies the single-slot and locks the item against owner-deletion (D-26 m-2).
# Single source for deal_service._LIVE, items._LIVE_DEAL, and the Sprint-6 cascade guard.
LIVE_DEAL_STATUSES = (
    DealStatus.REQUESTED,
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
)


class EventStatus(enum.StrEnum):
    """Admin-published offline-swap announcement lifecycle (D-49). No user-generated events.

    DRAFT     — created in the CRM, invisible to users.
    PUBLISHED — visible to users of the event's city until ends_at.
    ENDED     — auto-transition by the worker after ends_at. Terminal.
    CANCELLED — admin withdrew before ends_at. Terminal.

    No reverse transitions — a needed re-run is a fresh DRAFT, not a resurrection (keeps
    EventSeen + the already-sent event:ended WS history coherent).
    """

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ENDED = "ENDED"
    CANCELLED = "CANCELLED"
