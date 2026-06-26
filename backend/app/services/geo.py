"""Geo: district-binary feed scope (D-03) — current district + 1 neighbor ring.

The adjacency is a PLACEHOLDER pending the definitive launch district list (UX gate
open-Q #1). Unknown districts fall back to own-district-only.
"""

from __future__ import annotations

_ADJACENCY: dict[str, list[str]] = {
    # Moscow sample so the feed binary is exercisable; expand with the real list.
    "Хамовники": ["Тверской"],
    "Тверской": ["Хамовники", "Пресненский"],
    "Пресненский": ["Тверской"],
}


def neighbor_districts(district: str | None) -> list[str]:
    if not district:
        return []
    return _ADJACENCY.get(district, [])


def feed_districts(district: str | None) -> list[str]:
    """Own district + its neighbors (for the feed WHERE district IN (...))."""
    if not district:
        return []
    return [district, *neighbor_districts(district)]


def distance_bucket(viewer_district: str | None, item_district: str | None) -> str:
    """What the feed card shows instead of raw coordinates (privacy, D-03 / 152-ФЗ)."""
    if viewer_district and item_district and viewer_district == item_district:
        return "own"
    return "neighbor"
