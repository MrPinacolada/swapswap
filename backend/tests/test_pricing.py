"""D-02 pricing: round(base ×3 × condition_factor), half-up, integer-only."""

from __future__ import annotations

import pytest

from app.models.enums import ItemCondition
from app.services.pricing import compute_price_points

NEW, GOOD, FAIR = ItemCondition.NEW, ItemCondition.GOOD, ItemCondition.FAIR


@pytest.mark.parametrize(
    ("base", "condition", "expected"),
    [
        (3, NEW, 5), (3, GOOD, 3), (3, FAIR, 2),       # ACCESSORIES
        (6, NEW, 10), (6, GOOD, 7), (6, FAIR, 5),      # TOPS_BOTTOMS / KIDSWEAR
        (9, NEW, 14), (9, GOOD, 10), (9, FAIR, 7),     # DRESSES / FOOTWEAR / BAGS
        (12, NEW, 19), (12, GOOD, 14), (12, FAIR, 10),  # OUTERWEAR
    ],
)
def test_compute_price_points(base: int, condition: ItemCondition, expected: int) -> None:
    result = compute_price_points(base, condition)
    assert result == expected
    assert isinstance(result, int)
