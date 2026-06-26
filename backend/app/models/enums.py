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
