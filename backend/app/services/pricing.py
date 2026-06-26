"""Item pricing (D-02). price_points = round(Category.base_price_points × condition_factor),
snapshotted onto the Item at publish (after moderation sets the condition).

Condition factors are kept as exact rationals and rounded half-up with integer-only math —
no float anywhere in the points path (CLAUDE.md note #5).
"""

from __future__ import annotations

from app.models.enums import ItemCondition

# D-02: NEW 1.6 · GOOD 1.15 · FAIR 0.8, as (numerator, denominator).
_CONDITION_FACTOR: dict[ItemCondition, tuple[int, int]] = {
    ItemCondition.NEW: (8, 5),
    ItemCondition.GOOD: (23, 20),
    ItemCondition.FAIR: (4, 5),
}


def compute_price_points(base_price_points: int, condition: ItemCondition) -> int:
    """round(base × factor), half-up, integer-only."""
    num, den = _CONDITION_FACTOR[condition]
    return (2 * base_price_points * num + den) // (2 * den)
