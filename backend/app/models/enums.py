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
