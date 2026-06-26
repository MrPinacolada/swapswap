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

# Geo-denied MANUAL fallback is city-level (D-17, owner): the picker offers top-30 RF cities,
# not districts (a district means nothing to a user who turned geolocation off). The geo
# TRACKER still yields a district → hyperlocal neighbor-ring feed (D-03) stays intact; a city
# just has no neighbor ring, so its feed is the whole city. PATCH /users/me validates against
# this set, so a client can't self-assign an arbitrary geo.
SUPPORTED_CITIES: list[str] = [
    "Москва",
    "Санкт-Петербург",
    "Новосибирск",
    "Екатеринбург",
    "Казань",
    "Нижний Новгород",
    "Челябинск",
    "Красноярск",
    "Самара",
    "Уфа",
    "Ростов-на-Дону",
    "Краснодар",
    "Омск",
    "Воронеж",
    "Пермь",
    "Волгоград",
    "Саратов",
    "Тюмень",
    "Тольятти",
    "Барнаул",
    "Ижевск",
    "Ульяновск",
    "Иркутск",
    "Хабаровск",
    "Махачкала",
    "Ярославль",
    "Владивосток",
    "Оренбург",
    "Томск",
    "Кемерово",
]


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
