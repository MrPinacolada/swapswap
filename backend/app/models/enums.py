"""Domain enums. More land with their models (Item/Interest/Deal in later sprints)."""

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
    """PENDING (on moderation) → ACTIVE → RESERVED → HANDED_OVER / REJECTED."""

    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    RESERVED = "RESERVED"
    HANDED_OVER = "HANDED_OVER"
    REJECTED = "REJECTED"


class ItemCondition(enum.StrEnum):
    """Set by the moderation provider; moves the price (D-02)."""

    NEW = "NEW"
    GOOD = "GOOD"
    FAIR = "FAIR"


class InterestStatus(enum.StrEnum):
    """A right-swipe «беру». ACTIVE holds points; CANCELLED/REJECTED release them.

    ACTIVE   — points held, awaiting the giver's choice.
    CHOSEN   — giver picked this user (→ Deal, Sprint 4).
    REJECTED — giver picked someone else (hold released, Sprint 4).
    CANCELLED — user withdrew (hold released).
    EXPIRED is reserved for the Sprint 6 expiry worker (D-08); not created yet.
    """

    ACTIVE = "ACTIVE"
    CHOSEN = "CHOSEN"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
