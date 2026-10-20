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
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

# RF cities (D-17 manual fallback set) WITH centroids (B-46: coordinate→city). Insertion order =
# the picker's display order. SUPPORTED_CITIES derives from this — one source of truth. Top-30 by
# population, then Сочи (owner 2026-09-15), then the rest of the top-50 (owner 2026-10-20) — each
# block keeps its population order. The 120 km match radius must not reach an unrelated region
# (Сочи↔Краснодар = 172 km); between two listed cities the nearest wins. Mirror every change in
# mobile `lib/cityCenters.ts` and the case tables (`autopost/wording.py`, mobile `cityCase.ts`).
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
    "Сочи": (43.5855, 39.7231),
    # Топ-50 по населению (владелец 20.10: «может, возьмём топ-50» вместо всех городов РФ) —
    # следующие 20 после нынешних. Спутников Москвы в топ-50 нет; Севастополь не взят: Крым под
    # санкциями сторов, решение за владельцем. Падежи — `autopost/wording.CITY_FORMS` и mobile
    # `cityCase.ts`, пояса — `CITY_TZ` ниже.
    "Новокузнецк": (53.7576, 87.136),
    "Рязань": (54.6292, 39.7364),
    "Астрахань": (46.3479, 48.0336),
    "Пенза": (53.1959, 45.0183),
    "Набережные Челны": (55.7436, 52.3958),
    "Липецк": (52.6031, 39.5708),
    "Тула": (54.1931, 37.6177),
    "Киров": (58.6036, 49.668),
    "Чебоксары": (56.1322, 47.2519),
    "Улан-Удэ": (51.8335, 107.5841),
    "Калининград": (54.7104, 20.4522),
    "Брянск": (53.2434, 34.364),
    "Курск": (51.7373, 36.1874),
    "Иваново": (57.0004, 40.9739),
    "Магнитогорск": (53.4072, 58.9791),
    "Тверь": (56.8587, 35.9176),
    "Ставрополь": (45.0448, 41.9691),
    "Нижний Тагил": (57.9101, 59.9813),
    "Белгород": (50.5997, 36.5983),
    "Архангельск": (64.5393, 40.5187),
}

# Geo-denied MANUAL fallback (D-17): the picker offers top-50 RF cities — a district means nothing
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
#
# Determinism keys off owner_id ALONE. Two earlier iterations both leaked, and the reason is the
# same each time — any input that VARIES between an owner's items yields independent samples, and
# independent samples intersect:
#   · keyed per item_id → offsets point in random directions and AVERAGE OUT to the true point;
#   · keyed per (owner + snapped location) → coincident pins shared one offset, but `PATCH
#     /items/{id}/geo` lets an owner reposition freely, and every distinct grid cell produced a
#     FRESH independent offset. Since `_OFFSET_MIN_M`/`_OFFSET_MAX_M` are public constants, each
#     published circle says «true point lies in a 140-260 m ANNULUS around this centre, never at
#     the centre». Intersecting a handful of annuli collapsed the area: with ~5 items and ±60 m of
#     pin jitter the median error was ~76 m — one or two buildings, not the advertised 400 m
#     (security review 2026-08-19, HIGH).
# Owner-only keying removes the varying input entirely: however many items an owner publishes,
# from however many pins, there is exactly ONE offset vector, so there is nothing to intersect.
#
# Residual, accepted knowingly: a single annulus still bounds the true point to ~15 ha (vs 50 ha
# for the honest 400 m disc), and anyone who learns ONE true point out-of-band (an actual pickup
# meeting) can derive the owner's offset and de-obfuscate her OTHER pins exactly. That trade is
# deliberate — it requires physical contact and mostly reveals what such contact already reveals,
# whereas the triangulation above was passive, scalable and needed nothing but the public API.
#
# HMAC with a server secret keeps the shift unguessable. Computed ON THE FLY (nothing stored, no
# drift). `_DISPLAY_RADIUS_M > _OFFSET_MAX_M` guarantees the true point stays inside with margin.
_DISPLAY_RADIUS_M = 400
_OFFSET_MIN_M = 140  # centre never sits ON the true point (not «almost exact»)
_OFFSET_MAX_M = 260  # ... and never so far the true point escapes the circle
_M_PER_DEG_LAT = 111_320.0


def obfuscate_point(
    secret: str, owner_id: int, true_lat: float, true_lon: float
) -> tuple[float, float, int]:
    """(approx_lat, approx_lon, radius_m) for the public «примерно здесь» circle.

    Stable per OWNER (see the note above): every pin of one owner is shifted by the same vector, so
    her circles carry no information to triangulate against each other. Not reversible without
    `secret`; true point always strictly inside the circle, never centred.
    """
    key = f"{owner_id}"
    digest = hmac.new(secret.encode(), key.encode(), hashlib.sha256).digest()
    theta = (int.from_bytes(digest[0:8], "big") / 2**64) * 2 * math.pi
    span = _OFFSET_MAX_M - _OFFSET_MIN_M
    d = _OFFSET_MIN_M + (int.from_bytes(digest[8:16], "big") / 2**64) * span
    dlat = (d * math.cos(theta)) / _M_PER_DEG_LAT
    dlon = (d * math.sin(theta)) / (_M_PER_DEG_LAT * math.cos(math.radians(true_lat)))
    return round(true_lat + dlat, 6), round(true_lon + dlon, 6), _DISPLAY_RADIUS_M


# ── Местное время по городу (SWAP 2.0, волна 0, §3.3) ───────────────────────────────────────
# Часовые пояса городов `CITY_CENTERS`. Переехали сюда из `shop_saved_push` (окно пушей 9–11
# «по городу человека»): местная дата нужна теперь и образу дня, и бюджетам 2.0, и тихим часам
# пушей — правило одно, `city_tz`. Новый город в `CITY_CENTERS` без
# пояса здесь уходит в Москву; тест `test_shop_saved_push` держит, чтобы такого не было.
CITY_TZ: dict[str, str] = {
    "Москва": "Europe/Moscow",
    "Санкт-Петербург": "Europe/Moscow",
    "Казань": "Europe/Moscow",
    "Нижний Новгород": "Europe/Moscow",
    "Ростов-на-Дону": "Europe/Moscow",
    "Краснодар": "Europe/Moscow",
    "Воронеж": "Europe/Moscow",
    "Ярославль": "Europe/Moscow",
    "Махачкала": "Europe/Moscow",
    "Сочи": "Europe/Moscow",
    "Волгоград": "Europe/Volgograd",
    "Саратов": "Europe/Saratov",
    "Самара": "Europe/Samara",
    "Тольятти": "Europe/Samara",
    "Ижевск": "Europe/Samara",
    "Ульяновск": "Europe/Ulyanovsk",
    "Уфа": "Asia/Yekaterinburg",
    "Екатеринбург": "Asia/Yekaterinburg",
    "Челябинск": "Asia/Yekaterinburg",
    "Пермь": "Asia/Yekaterinburg",
    "Тюмень": "Asia/Yekaterinburg",
    "Оренбург": "Asia/Yekaterinburg",
    "Омск": "Asia/Omsk",
    "Новосибирск": "Asia/Novosibirsk",
    "Томск": "Asia/Tomsk",
    "Барнаул": "Asia/Barnaul",
    "Кемерово": "Asia/Novokuznetsk",
    "Красноярск": "Asia/Krasnoyarsk",
    "Иркутск": "Asia/Irkutsk",
    "Хабаровск": "Asia/Vladivostok",
    "Владивосток": "Asia/Vladivostok",
    "Новокузнецк": "Asia/Novokuznetsk",
    "Рязань": "Europe/Moscow",
    "Астрахань": "Europe/Astrakhan",
    "Пенза": "Europe/Moscow",
    "Набережные Челны": "Europe/Moscow",
    "Липецк": "Europe/Moscow",
    "Тула": "Europe/Moscow",
    "Киров": "Europe/Kirov",
    "Чебоксары": "Europe/Moscow",
    "Улан-Удэ": "Asia/Irkutsk",
    "Калининград": "Europe/Kaliningrad",
    "Брянск": "Europe/Moscow",
    "Курск": "Europe/Moscow",
    "Иваново": "Europe/Moscow",
    "Магнитогорск": "Asia/Yekaterinburg",
    "Тверь": "Europe/Moscow",
    "Ставрополь": "Europe/Moscow",
    "Нижний Тагил": "Asia/Yekaterinburg",
    "Белгород": "Europe/Moscow",
    "Архангельск": "Europe/Moscow",
}
_MSK_FALLBACK = timezone(timedelta(hours=3), "MSK")


def city_tz(city: str | None) -> tzinfo:
    """Пояс города по `CITY_TZ`; город не из списка — Москва. Одно правило для местной даты,
    окна пушей и тихих часов (`push_service`)."""
    try:
        return ZoneInfo(CITY_TZ.get(city or "", "Europe/Moscow"))
    except Exception:  # noqa: BLE001 — tzdata в образе есть; фолбэк — фиксированный UTC+3
        return _MSK_FALLBACK


def local_now(city: str | None, now: datetime) -> datetime:
    """Местное время человека по его городу. Город не из списка — Москва."""
    return now.astimezone(city_tz(city))


def local_day(city: str | None, now: datetime) -> date:
    """Местная дата человека: «сегодня» образа дня и суточных потолков 2.0.

    До волны 0 образ дня жил по UTC: у Владивостока «новый день» наступал в 10 утра, у Москвы —
    в 3 ночи. В 00:00–03:00 МСК местная дата обгоняет UTC у всех городов.
    """
    return local_now(city, now).date()
