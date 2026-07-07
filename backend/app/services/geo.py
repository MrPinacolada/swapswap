"""Geo: feed scope + coordinate→city resolution (D-03 / B-46).

Alpha granularity (owner, B-46): the feed is CITY-level. A granted GPS point resolves to the
NEAREST supported city (no external geocoder — a small city-centroid table + planar distance);
`User.district` stores that city name (same field the geo-denied manual picker fills, D-17), so
the feed WHERE `district IN feed_districts(...)` is unchanged. District-level rings (the
`_ADJACENCY` binary below) are prepared but dormant until a later, denser phase.

City centroids are © OpenStreetMap contributors (ODbL) — reference points for nearest-match, not
precise geometry. `_CITY_MATCH_KM` guards against matching a point that's far from every city.
"""

from __future__ import annotations

import hashlib
import hmac
import math

# Top-30 RF cities (D-17 manual fallback set) WITH centroids (B-46: coordinate→city). Insertion
# order = the picker's display order. SUPPORTED_CITIES derives from this — one source of truth.
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "Москва": (55.7558, 37.6173),
    "Санкт-Петербург": (59.9391, 30.3159),
    "Новосибирск": (55.0084, 82.9357),
    "Екатеринбург": (56.8389, 60.6057),
    "Казань": (55.7963, 49.1088),
    "Нижний Новгород": (56.3269, 44.0059),
    "Челябинск": (55.1644, 61.4368),
    "Красноярск": (56.0153, 92.8932),
    "Самара": (53.1959, 50.1002),
    "Уфа": (54.7388, 55.9721),
    "Ростов-на-Дону": (47.2357, 39.7015),
    "Краснодар": (45.0355, 38.9753),
    "Омск": (54.9885, 73.3242),
    "Воронеж": (51.6608, 39.2003),
    "Пермь": (58.0105, 56.2502),
    "Волгоград": (48.7080, 44.5133),
    "Саратов": (51.5336, 46.0343),
    "Тюмень": (57.1522, 65.5272),
    "Тольятти": (53.5078, 49.4204),
    "Барнаул": (53.3481, 83.7798),
    "Ижевск": (56.8527, 53.2118),
    "Ульяновск": (54.3142, 48.4031),
    "Иркутск": (52.2870, 104.2890),
    "Хабаровск": (48.4802, 135.0719),
    "Махачкала": (42.9849, 47.5047),
    "Ярославль": (57.6261, 39.8845),
    "Владивосток": (43.1155, 131.8855),
    "Оренбург": (51.7682, 55.0969),
    "Томск": (56.4847, 84.9482),
    "Кемерово": (55.3547, 86.0873),
}

# Geo-denied MANUAL fallback (D-17): the picker offers top-30 RF cities — a district means nothing
# to a user who turned geolocation off. PATCH /users/me validates against this set, so a client
# can't self-assign an arbitrary geo. Derived from CITY_CENTERS (no drift).
SUPPORTED_CITIES: list[str] = list(CITY_CENTERS)

# B-46: a point farther than this from every city centre resolves to NO city (outside our launch
# geography) → the client falls back to the manual picker. 120 km covers metro sprawl without
# reaching an unrelated region (RF cities are far enough apart).
_CITY_MATCH_KM = 120.0

_ADJACENCY: dict[str, list[str]] = {
    # District rings — DORMANT at alpha (city-level feed, B-46). Kept as the D-03 target shape;
    # a Moscow sample so the binary stays exercisable when district-level lands.
    "Хамовники": ["Тверской"],
    "Тверской": ["Хамовники", "Пресненский"],
    "Пресненский": ["Тверской"],
}


def _approx_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Equirectangular distance — <1% error at city scale, cheap, no external calls."""
    mean_lat = math.radians((lat1 + lat2) / 2)
    dx = math.radians(lon2 - lon1) * math.cos(mean_lat)
    dy = math.radians(lat2 - lat1)
    return 6371.0 * math.hypot(dx, dy)


def resolve_city(lat: float, lon: float) -> str | None:
    """Nearest supported city to a GPS point, or None if the point is far from all of them
    (outside our launch geography → manual picker fallback, D-17). Alpha city-level (B-46)."""
    best: str | None = None
    best_km = _CITY_MATCH_KM
    for name, (clat, clon) in CITY_CENTERS.items():
        km = _approx_km(lat, lon, clat, clon)
        if km < best_km:
            best_km, best = km, name
    return best


def neighbor_districts(district: str | None) -> list[str]:
    if not district:
        return []
    return _ADJACENCY.get(district, [])


def feed_districts(district: str | None) -> list[str]:
    """Own district + its neighbors (for the feed WHERE district IN (...)). At city-level a city
    name has no neighbor ring, so this is just [city] — the whole-city feed."""
    if not district:
        return []
    return [district, *neighbor_districts(district)]


def distance_bucket(viewer_district: str | None, item_district: str | None) -> str:
    """What the feed card shows instead of raw coordinates (privacy, D-03 / 152-ФЗ)."""
    if viewer_district and item_district and viewer_district == item_district:
        return "own"
    return "neighbor"


# ── B-55: Airbnb-style location obfuscation ──────────────────────────────────────────────────
# The true pickup point is PRIVATE (never leaves the server). Others see a circle whose centre is
# shifted a STABLE amount from the truth — true point always inside the circle, never at its centre.
# Determinism keys off (owner_id + SNAPPED true location), NOT item_id (security-audit fix): keying
# per-item gave each of an owner's items an INDEPENDENT offset, whose directions AVERAGE OUT to the
# true point across items at the same home — the exact triangulation the legal gate flagged. Keying
# on the snapped location makes all items at one true point share ONE offset (mean of coincident
# circles = point+offset, never the point), while distinct points still differ. HMAC with a server
# secret keeps the shift unguessable. Computed ON THE FLY (nothing stored, no drift).
# `_DISPLAY_RADIUS_M > _OFFSET_MAX_M` guarantees the true point stays inside with margin.
_DISPLAY_RADIUS_M = 400
_OFFSET_MIN_M = 140  # centre never sits ON the true point (not «almost exact»)
_OFFSET_MAX_M = 260  # ... and never so far the true point escapes the circle
_M_PER_DEG_LAT = 111_320.0
# ~111 m grid: coincident «same home» pins bucket together (one shared offset), so an owner's items
# can't be averaged back to the true point; distinct homes fall in distinct buckets.
_SNAP_DECIMALS = 3


def obfuscate_point(
    secret: str, owner_id: int, true_lat: float, true_lon: float
) -> tuple[float, float, int]:
    """(approx_lat, approx_lon, radius_m) for the public «примерно здесь» circle. Stable per
    (owner, snapped location) so an owner's coincident items can't be triangulated by averaging; not
    reversible without `secret`; true point always strictly inside the circle, never centred."""
    key = f"{owner_id}:{round(true_lat, _SNAP_DECIMALS)}:{round(true_lon, _SNAP_DECIMALS)}"
    digest = hmac.new(secret.encode(), key.encode(), hashlib.sha256).digest()
    theta = (int.from_bytes(digest[0:8], "big") / 2**64) * 2 * math.pi
    span = _OFFSET_MAX_M - _OFFSET_MIN_M
    d = _OFFSET_MIN_M + (int.from_bytes(digest[8:16], "big") / 2**64) * span
    dlat = (d * math.cos(theta)) / _M_PER_DEG_LAT
    dlon = (d * math.sin(theta)) / (_M_PER_DEG_LAT * math.cos(math.radians(true_lat)))
    return round(true_lat + dlat, 6), round(true_lon + dlon, 6), _DISPLAY_RADIUS_M
