"""Geo: feed scope + coordinate→city resolution (D-03 / B-46) + справочник всех городов РФ.

Alpha granularity (owner, B-46): the feed is CITY-level. A granted GPS point resolves to the
NEAREST city (no external geocoder — a city-centroid table + planar distance); `User.district`
stores that city name (same field the geo-denied manual picker fills, D-17), so the feed WHERE
`district IN feed_districts(...)` is unchanged. District-level rings (the `_ADJACENCY` binary
below) are prepared but dormant until a later, denser phase.

Города (владелец 20.10.2026: «надо все города РФ»): справочник `app/data/cities.json` — 1117
городов из hflabs/city (CC BY-SA 4.0, атрибуция в `app/data/cities.LICENSE.md`, сборка
`scripts/build_cities.py`). Из него берутся и центроиды 31 популярного города: смешивать
справочник с OSM-центроидами (ODbL) нельзя — share-alike двух лицензий несовместимы
(license-гейт 20.10). Ключ города — его название, ровно как в справочнике.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class City:
    """Строка справочника: название (ключ), регион для подписи, центр, сдвиг UTC, население."""

    name: str
    region: str
    lat: float
    lon: float
    utc_offset: int
    population: int


_CITIES_FILE = Path(__file__).resolve().parent.parent / "data" / "cities.json"
#: Все города РФ, крупные первыми (порядок файла — по населению).
ALL_CITIES: dict[str, City] = {
    row[0]: City(*row) for row in json.loads(_CITIES_FILE.read_text(encoding="utf-8"))
}

# Популярные города: top-30 RF (D-17) + Сочи (owner 2026-09-15). Порядок — порядок шторки без
# поиска. На них держатся падежи в копии (`autopost/wording.CITY_FORMS`, mobile `cityCase.ts`),
# точные пояса `CITY_TZ`, часовая погода и CRM «города магазина»; остальные города справочника
# валидны везде, но без падежей и с погодой реже. Центроиды — из справочника (см. шапку).
_POPULAR: tuple[str, ...] = (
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
    "Сочи",
)
CITY_CENTERS: dict[str, tuple[float, float]] = {
    name: (ALL_CITIES[name].lat, ALL_CITIES[name].lon) for name in _POPULAR
}

# Geo-denied MANUAL fallback (D-17): the picker offers top-30 RF cities — a district means nothing
# to a user who turned geolocation off. PATCH /users/me validates against this set, so a client
# can't self-assign an arbitrary geo. Derived from CITY_CENTERS (no drift).
SUPPORTED_CITIES: list[str] = list(CITY_CENTERS)

# B-46: a point farther than this from every city centre resolves to NO city → the client falls
# back to the manual picker. Со всеми городами РФ ближайший почти всегда рядом; дальше 100 км —
# это море, тайга или заграница, и молча назначать город там нельзя (BA-гейт 20.10).
_CITY_MATCH_KM = 100.0
# Агломерация: точка в 40 км от популярного города — это он, а не ближайший пригород: житель
# Химок или Мытищ видит магазины, события и погоду Москвы, а не пустые «Химки» (20.10).
_METRO_KM = 40.0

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


def _nearest_popular(lat: float, lon: float, within_km: float) -> str | None:
    """Ближайший популярный город в радиусе `within_km` или None."""
    best: str | None = None
    best_km = within_km
    for name, (clat, clon) in CITY_CENTERS.items():
        km = _approx_km(lat, lon, clat, clon)
        if km < best_km:
            best_km, best = km, name
    return best


def resolve_city(lat: float, lon: float) -> str | None:
    """Город для точки GPS: популярный, если точка в его агломерации (`_METRO_KM`), иначе
    ближайший город справочника в пределах `_CITY_MATCH_KM`, иначе None (ручной выбор, D-17)."""
    metro = _nearest_popular(lat, lon, _METRO_KM)
    if metro is not None:
        return metro
    best: str | None = None
    best_km = _CITY_MATCH_KM
    for city in ALL_CITIES.values():
        km = _approx_km(lat, lon, city.lat, city.lon)
        if km < best_km:
            best_km, best = km, city.name
    return best


def is_known_city(name: str | None) -> bool:
    """Город из справочника — его можно выбрать и сохранить."""
    return bool(name) and name in ALL_CITIES


def _norm(s: str) -> str:
    return s.lower().replace("ё", "е").strip()


def search_cities(query: str, *, limit: int = 20) -> list[City]:
    """Поиск для шторки города: сначала названия с начала строки, потом с начала любого слова
    («новгород» → «Нижний Новгород», «Великий Новгород»); внутри — крупные первыми."""
    q = _norm(query)
    if not q:
        return []
    head: list[City] = []
    word: list[City] = []
    for city in ALL_CITIES.values():
        n = _norm(city.name)
        if n.startswith(q):
            head.append(city)
        elif any(part.startswith(q) for part in n.replace("-", " ").replace(",", " ").split()):
            word.append(city)
    return (head + word)[:limit]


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
# Зоны IANA популярных городов `CITY_CENTERS`. Переехали сюда из `shop_saved_push` (окно пушей
# 9–11 «по городу человека»): местная дата нужна и образу дня, и бюджетам 2.0, и тихим часам
# пушей — правило одно, `city_tz`. Остальные города РФ берут сдвиг из справочника. Новый
# популярный город без зоны здесь ушёл бы на сдвиг справочника; тест `test_shop_saved_push`
# держит, чтобы у популярных была точная зона.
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
}
_MSK_FALLBACK = timezone(timedelta(hours=3), "MSK")


def city_tz(city: str | None) -> tzinfo:
    """Пояс города: у 31 популярного — зона IANA, у остальных — сдвиг из справочника (в РФ нет
    перехода на летнее время с 2014-го), у неизвестных и пустых — Москва."""
    zone = CITY_TZ.get(city or "")
    if zone is not None:
        try:
            return ZoneInfo(zone)
        except Exception:  # noqa: BLE001 — tzdata в образе есть; фолбэк — фиксированный UTC+3
            return _MSK_FALLBACK
    known = ALL_CITIES.get(city or "")
    if known is not None:
        return timezone(timedelta(hours=known.utc_offset))
    return _MSK_FALLBACK


def local_now(city: str | None, now: datetime) -> datetime:
    """Местное время человека по его городу. Город неизвестен — Москва."""
    return now.astimezone(city_tz(city))


def local_day(city: str | None, now: datetime) -> date:
    """Местная дата человека: «сегодня» образа дня и суточных потолков 2.0.

    До волны 0 образ дня жил по UTC: у Владивостока «новый день» наступал в 10 утра, у Москвы —
    в 3 ночи. В 00:00–03:00 МСК местная дата обгоняет UTC у всех городов.
    """
    return local_now(city, now).date()
