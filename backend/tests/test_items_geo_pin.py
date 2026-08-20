"""B-55: Airbnb-style item location.

Four properties, each a security-gate requirement:
  1. obfuscate_point (pure) — stable per item, true point always INSIDE the circle but never at
     its centre, per-ITEM shift (not per-user → no triangulation), secret-dependent.
  2. pin validation on create — both-or-neither, geo-consent gated, own-city only.
  3. ItemRead NEVER serializes the true lat/lon — only the obfuscated circle.
  4. retention purge nulls the private point N days after the item goes terminal.
"""

from __future__ import annotations

import io
import math
from datetime import UTC, datetime, timedelta

import httpx
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.geo import obfuscate_point
from app.workers.retention import purge_precise_geo

# A Moscow-ish true pickup point reused across the pure tests.
_LAT, _LON = 55.7558, 37.6173
_SECRET = "test-item-geo-secret-32-chars-min-len"


def _meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mean_lat = math.radians((lat1 + lat2) / 2)
    dx = math.radians(lon2 - lon1) * math.cos(mean_lat)
    dy = math.radians(lat2 - lat1)
    return 6_371_000.0 * math.hypot(dx, dy)


# ─────────────────────────── obfuscate_point (pure) ───────────────────────────


def test_obfuscate_is_deterministic() -> None:
    assert obfuscate_point(_SECRET, 42, _LAT, _LON) == obfuscate_point(_SECRET, 42, _LAT, _LON)


def test_obfuscate_true_point_inside_circle_never_centred() -> None:
    """The invariant the whole feature rests on: the real point sits strictly inside the shown
    circle (so «примерно здесь» is never a lie) but never at its centre (so the circle never
    doxxes the exact spot). Checked across many items to exercise the full angle/offset range."""
    for item_id in range(1, 300):
        approx_lat, approx_lon, radius = obfuscate_point(_SECRET, item_id, _LAT, _LON)
        assert radius == 400
        d = _meters(_LAT, _LON, approx_lat, approx_lon)
        assert d < radius  # inside, with margin (offset max 260 « radius 400)
        assert d >= 139.0  # never on the centre (offset min 140, minus rounding slack)


def _offset_m(owner: int, lat: float, lon: float) -> tuple[float, float]:
    """Вектор смещения (север, восток) в метрах: сколько опубликованный центр отстоит от правды."""
    a_lat, a_lon, _ = obfuscate_point(_SECRET, owner, lat, lon)
    north = (a_lat - lat) * 111_320.0
    east = (a_lon - lon) * 111_320.0 * math.cos(math.radians(lat))
    return round(north, 3), round(east, 3)


def test_offset_is_identical_across_all_of_an_owners_pins_anti_triangulation() -> None:
    """Security review 2026-08-19 (HIGH) — ядро защиты от триангуляции.

    Обе прошлые схемы текли по одной причине: любой вход, МЕНЯЮЩИЙСЯ между вещами владелицы, даёт
    независимые образцы, а независимые образцы пересекаются. Ключ по item_id → направления
    смещений усредняются в правду. Ключ по (владелец + округлённая точка) → совпадающие пины
    делили одно смещение, но `PATCH /items/{id}/geo` разрешает двигать пин, и каждая новая ячейка
    сетки давала СВЕЖЕЕ смещение. А так как `_OFFSET_MIN_M`/`_OFFSET_MAX_M` — публичные константы,
    каждый круг сообщает «правда в кольце 140-260 м, и точно не в центре». Пересечение нескольких
    колец схлопывало область до ~76 м — это один-два подъезда, а не обещанные 400 м.

    Инвариант, который это закрывает: сколько бы пинов владелица ни поставила и как бы далеко их
    ни двигала, вектор смещения ОДИН. Пересекать нечего.
    """
    pins = [
        (_LAT, _LON),
        (_LAT + 0.0004, _LON - 0.0006),  # подвинула на пару десятков метров
        (_LAT + 0.01, _LON + 0.01),  # другой конец района
        (_LAT - 0.05, _LON + 0.03),  # другой конец города
    ]
    offsets = [_offset_m(5, lat, lon) for lat, lon in pins]
    # Допуск в метр — это округление выдачи до 6 знаков (~6 см по долготе), а не разные смещения.
    # Независимые образцы разошлись бы на сотни метров: диапазон самого смещения — 120 м, а
    # направление свободное, то есть до ~520 м между двумя худшими.
    spread = max(math.dist(a, b) for a in offsets for b in offsets)
    assert spread < 1.0, f"пины дали независимые смещения, разброс {spread:.1f} м: {offsets}"

    # Смещение всё ещё в проектном кольце и всё ещё непредсказуемо для чужого владельца.
    north, east = offsets[0]
    assert 139.0 <= math.hypot(north, east) <= 261.0
    assert math.dist(_offset_m(6, _LAT, _LON), (north, east)) > 1.0  # у другой владелицы своё


def test_obfuscate_same_owner_location_shares_offset_anti_triangulation() -> None:
    """Круг стабилен: один и тот же вход даёт один и тот же ответ (ничего не хранится, дрейфа нет),
    а у разных владельцев на одном адресе круги разные."""
    o5 = obfuscate_point(_SECRET, 5, _LAT, _LON)[:2]
    assert obfuscate_point(_SECRET, 5, _LAT, _LON)[:2] == o5  # детерминизм
    assert obfuscate_point(_SECRET, 6, _LAT, _LON)[:2] != o5  # a different owner differs


def test_obfuscate_is_secret_dependent() -> None:
    a = obfuscate_point("secret-A-secret-A-secret-A-secret", 7, _LAT, _LON)
    b = obfuscate_point("secret-B-secret-B-secret-B-secret", 7, _LAT, _LON)
    assert a[:2] != b[:2]  # item_id is public; without the secret the shift is unguessable


# ─────────────────────────── create-item pin validation ───────────────────────────


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (100, 100, 100)).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _pin_user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    geo_consent: bool = True,
    district: str = "Москва",
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            name="Аня",  # публикация требует имени (owner 2026-07-24)
            district=district,
            city=district,
            geo_consent=geo_consent,
            trans_border_consent=True,  # uploads hit the foreign moderator (D-28/D-29)
        )
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=6)
        s.add(c)
        await s.flush()
        return c.id


async def _post_item(api: httpx.AsyncClient, uid: int, cid: int, **extra: str) -> httpx.Response:
    return await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={
            "category_id": str(cid),
            "title": "Пальто",
            "declared_condition": "GOOD",
            **extra,
        },
        headers=_auth(uid),
    )


async def test_create_with_valid_pin_stores_private_point_exposes_circle(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _pin_user(sm, "+79995550001")
    cid = await _category(sm)
    r = await _post_item(api, uid, cid, pin_lat="55.7601", pin_lon="37.6210")
    assert r.status_code == 201, r.text
    body = r.json()
    # the response never carries the true point ...
    assert "lat" not in body and "lon" not in body
    assert body["has_precise_location"] is True
    assert body["approx_radius_m"] == 400
    # ... and the exposed circle is genuinely shifted off the truth (obfuscated, not the raw pin)
    assert (body["approx_lat"], body["approx_lon"]) != (55.7601, 37.6210)
    # the true point is stored privately for logistics
    async with sm() as s:
        item = await s.get(Item, body["id"])
        assert item is not None
        assert item.geo_pinned is True and item.lat == 55.7601 and item.lon == 37.6210


async def test_create_without_pin_has_no_precise_location(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _pin_user(sm, "+79995550002")
    cid = await _category(sm)
    r = await _post_item(api, uid, cid)  # no pin
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["has_precise_location"] is False
    assert body["approx_lat"] is None and body["approx_radius_m"] is None
    async with sm() as s:
        item = await s.get(Item, body["id"])
        assert item is not None and item.geo_pinned is False


async def test_create_pin_incomplete_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _pin_user(sm, "+79995550003")
    cid = await _category(sm)
    r = await _post_item(api, uid, cid, pin_lat="55.76")  # lon missing
    assert r.status_code == 422 and r.json()["error"] == "geo_pin_incomplete"


async def test_create_pin_without_consent_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _pin_user(sm, "+79995550004", geo_consent=False)
    cid = await _category(sm)
    r = await _post_item(api, uid, cid, pin_lat="55.7601", pin_lon="37.6210")
    assert r.status_code == 422 and r.json()["error"] == "geo_consent_required"


async def test_create_pin_out_of_city_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """A Moscow user can't drop a pin in Petersburg (no seeding another city's feed)."""
    uid = await _pin_user(sm, "+79995550005", district="Москва")
    cid = await _category(sm)
    r = await _post_item(api, uid, cid, pin_lat="59.9391", pin_lon="30.3159")  # SPb
    assert r.status_code == 422 and r.json()["error"] == "geo_pin_out_of_city"


# ─────────────────────────── ItemRead never leaks the true point ───────────────────────────


async def _active_pinned_item(
    sm: async_sessionmaker[AsyncSession], owner_id: int, cid: int, lat: float, lon: float
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Стул",
            status=ItemStatus.ACTIVE,
            price_points=7,
            district="Москва",
            lat=lat,
            lon=lon,
            geo_pinned=True,
        )
        s.add(item)
        await s.flush()
        return item.id


async def test_get_item_exposes_only_the_obfuscated_circle(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _pin_user(sm, "+79995550006")
    other = await _pin_user(sm, "+79995550007")
    cid = await _category(sm)
    iid = await _active_pinned_item(sm, owner, cid, 55.7601, 37.6210)

    r = await api.get(f"/items/{iid}", headers=_auth(other))
    assert r.status_code == 200
    body = r.json()
    assert "lat" not in body and "lon" not in body  # the true point never crosses the wire
    assert body["has_precise_location"] is True
    # the served circle matches the server's own deterministic obfuscation (stable across requests)
    secret = get_settings().item_geo_secret
    exp_lat, exp_lon, exp_r = obfuscate_point(secret, owner, 55.7601, 37.6210)
    assert body["approx_lat"] == exp_lat
    assert body["approx_lon"] == exp_lon
    assert body["approx_radius_m"] == exp_r


# ─────────────────────────── retention purge of the private point ───────────────────────────


async def _pinned_item(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    cid: int,
    *,
    status: ItemStatus,
    terminal_days_ago: int | None,
) -> int:
    """Create a pinned item, then (for terminal ones) back-date terminal_at WITHOUT re-touching
    status — the lifecycle listener auto-stamps terminal_at=now on insert, and only re-stamps when
    status is (re)assigned, so a plain terminal_at update sticks."""
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=cid,
            photos=[],
            title="t",
            status=status,
            district="Москва",
            lat=55.76,
            lon=37.62,
            geo_pinned=True,
        )
        s.add(item)
        await s.flush()
        iid = item.id
    if terminal_days_ago is not None:
        async with sm() as s, s.begin():
            item = await s.get(Item, iid)
            assert item is not None
            item.terminal_at = datetime.now(UTC) - timedelta(days=terminal_days_ago)
    return iid


async def test_purge_precise_geo_only_old_terminal_items(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    owner = await _pin_user(sm, "+79995550008")
    cid = await _category(sm)
    old = await _pinned_item(sm, owner, cid, status=ItemStatus.HANDED_OVER, terminal_days_ago=30)
    recent = await _pinned_item(sm, owner, cid, status=ItemStatus.HANDED_OVER, terminal_days_ago=1)
    active = await _pinned_item(sm, owner, cid, status=ItemStatus.ACTIVE, terminal_days_ago=None)

    n = await purge_precise_geo(sm, days=7)
    assert n == 1  # only the old terminal one

    async with sm() as s:
        o = await s.get(Item, old)
        assert o is not None and o.lat is None and o.lon is None and o.geo_pinned is False
        rec = await s.get(Item, recent)
        assert rec is not None and rec.lat == 55.76 and rec.geo_pinned is True
        act = await s.get(Item, active)
        assert act is not None and act.lat == 55.76 and act.geo_pinned is True

    # idempotent: a second pass purges nothing new
    assert await purge_precise_geo(sm, days=7) == 0


# ─────────────────────── PATCH /items/{id}/geo — точка ПОСЛЕ публикации ───────────────────────
# D-86: посевной аккаунт заводится с гео-фолбэком по городу («точку владелец ставит потом сам»),
# а `POST /items` принимает пин только в момент публикации. Ручка закрывает этот разрыв и обязана
# переиспользовать ровно ту же валидацию — иначе появится «при публикации нельзя, а правкой можно».


async def _unpinned_item(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    cid: int,
    *,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Пальто",
            status=status,
            price_points=7,
            district="Москва",
            lat=55.7558,  # грубые координаты, унаследованные от владельца
            lon=37.6173,
            geo_pinned=False,
        )
        s.add(item)
        await s.flush()
        return item.id


async def test_patch_geo_pins_an_already_published_item(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Основной сценарий посева: вещь уже в ленте с координатами города — ставим точный адрес."""
    owner = await _pin_user(sm, "+79995550010")
    cid = await _category(sm)
    iid = await _unpinned_item(sm, owner, cid)

    r = await api.patch(
        f"/items/{iid}/geo", json={"lat": 55.7601, "lon": 37.6210}, headers=_auth(owner)
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "lat" not in body and "lon" not in body  # правка не открывает точку в ответе
    assert body["has_precise_location"] is True and body["approx_radius_m"] == 400

    async with sm() as s:
        item = await s.get(Item, iid)
        assert item is not None
        assert item.geo_pinned is True and item.lat == 55.7601 and item.lon == 37.6210
        assert item.district == "Москва"  # район не поехал — вещь осталась в своей ленте


async def test_patch_geo_null_clears_pin_back_to_owner_coords(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Снятие точки не должно оставлять точный адрес лежать в строке: круг с карточки пропал бы,
    а ПД остались бы в базе — их бы уже никто не показывал и никто не удалил осознанно."""
    owner = await _pin_user(sm, "+79995550011")
    async with sm() as s, s.begin():
        u = await s.get(User, owner)
        assert u is not None
        u.lat, u.lon = 55.7000, 37.5000  # грубая точка владельца, к которой возвращаемся
    cid = await _category(sm)
    iid = await _active_pinned_item(sm, owner, cid, 55.7601, 37.6210)

    r = await api.patch(f"/items/{iid}/geo", json={"lat": None, "lon": None}, headers=_auth(owner))
    assert r.status_code == 200, r.text
    assert r.json()["has_precise_location"] is False

    async with sm() as s:
        item = await s.get(Item, iid)
        assert item is not None
        assert item.geo_pinned is False
        assert item.lat == 55.7000 and item.lon == 37.5000  # точный адрес затёрт, не осиротел


async def test_patch_geo_on_someone_elses_item_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """404, а не 403: перебором id нельзя подтвердить, что вещь существует."""
    owner = await _pin_user(sm, "+79995550012")
    other = await _pin_user(sm, "+79995550013")
    cid = await _category(sm)
    iid = await _unpinned_item(sm, owner, cid)

    r = await api.patch(
        f"/items/{iid}/geo", json={"lat": 55.7601, "lon": 37.6210}, headers=_auth(other)
    )
    assert r.status_code == 404 and r.json()["error"] == "not_found"

    async with sm() as s:
        item = await s.get(Item, iid)
        assert item is not None and item.geo_pinned is False  # чужая правка не прошла


async def test_patch_geo_blocked_while_a_deal_is_live(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """По забронированной вещи уже есть договорённость с живым человеком — молчаливый перенос
    места встречи увёл бы его по старому адресу."""
    owner = await _pin_user(sm, "+79995550014")
    cid = await _category(sm)
    iid = await _unpinned_item(sm, owner, cid, status=ItemStatus.RESERVED)

    r = await api.patch(
        f"/items/{iid}/geo", json={"lat": 55.7601, "lon": 37.6210}, headers=_auth(owner)
    )
    assert r.status_code == 409 and r.json()["error"] == "geo_locked"


async def test_patch_geo_reuses_create_validation(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Те же три правила, что на публикации: обе координаты, согласие на гео, только свой город.
    Проверяем, что правка не стала обходным путём вокруг них."""
    owner = await _pin_user(sm, "+79995550015", district="Москва")
    cid = await _category(sm)
    iid = await _unpinned_item(sm, owner, cid)

    half = await api.patch(f"/items/{iid}/geo", json={"lat": 55.76}, headers=_auth(owner))
    assert half.status_code == 422 and half.json()["error"] == "geo_pin_incomplete"

    spb = await api.patch(
        f"/items/{iid}/geo", json={"lat": 59.9391, "lon": 30.3159}, headers=_auth(owner)
    )
    assert spb.status_code == 422 and spb.json()["error"] == "geo_pin_out_of_city"

    no_consent_owner = await _pin_user(sm, "+79995550016", geo_consent=False)
    theirs = await _unpinned_item(sm, no_consent_owner, cid)
    r = await api.patch(
        f"/items/{theirs}/geo",
        json={"lat": 55.7601, "lon": 37.6210},
        headers=_auth(no_consent_owner),
    )
    assert r.status_code == 422 and r.json()["error"] == "geo_consent_required"
