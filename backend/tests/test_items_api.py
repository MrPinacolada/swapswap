"""Items API: create → PENDING + enqueue, upload validation, feed (geo filter, own-exclude,
no lat/lon), re-submit cap, MyItems."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.moderation import StubModerationProvider
from app.services.moderation_service import process_item_moderation


def _jpeg(w: int = 800, h: int = 600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (120, 60, 60)).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    district: str | None = None,
    *,
    trans_border: bool = True,
) -> int:
    # Uploaders need trans-border consent (photos → Gemini, D-28/D-29); default True so the
    # existing upload tests pass. The gate itself is exercised with trans_border=False.
    async with sm() as s, s.begin():
        # name: публикация и «Хочу забрать» требуют имени (owner 2026-07-24) — сам гейт
        # проверяется отдельным тестом с безымянным юзером.
        user = User(
            phone=phone, name="Аня", district=district, trans_border_consent=trans_border
        )
        s.add(user)
        await s.flush()
        return user.id


async def _category(
    sm: async_sessionmaker[AsyncSession],
    key: str = "TOPS_BOTTOMS",
    base: int = 6,
    group_key: str = "",
) -> int:
    async with sm() as s, s.begin():
        category = Category(key=key, name="Верх и низ", base_price_points=base, group_key=group_key)
        s.add(category)
        await s.flush()
        return category.id


async def _active_item(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    category_id: int,
    district: str,
    *,
    condition: ItemCondition = ItemCondition.GOOD,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=condition,
            price_points=7,
            district=district,
        )
        s.add(item)
        await s.flush()
        return item.id


async def _set_status(
    sm: async_sessionmaker[AsyncSession], item_id: int, status: ItemStatus
) -> None:
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        item.status = status


async def test_create_item_pending_and_enqueued(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], enqueued: list[int]
) -> None:
    uid = await _user(sm, "+79990010001", district="Хамовники")
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Вязаная кофта", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "PENDING"
    assert body["condition"] is None and body["price_points"] is None
    assert body["district"] == "Хамовники"  # inherited from the user
    assert body["photos"][0].startswith("memory://")
    assert enqueued == [body["id"]]  # moderation was enqueued exactly once

    # the loop then turns it ACTIVE with a price (stub → GOOD, base 6 → 7)
    await process_item_moderation(sm, body["id"], StubModerationProvider())
    async with sm() as s:
        item = await s.get(Item, body["id"])
        assert item is not None and item.status == ItemStatus.ACTIVE and item.price_points == 7


async def test_create_rejects_too_many_photos(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79990010002")
    cid = await _category(sm)
    files = [("photos", (f"{i}.jpg", _jpeg(), "image/jpeg")) for i in range(6)]
    r = await api.post(
        "/items",
        files=files,
        data={"category_id": str(cid), "title": "Х", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "invalid_photos"


async def test_create_rejects_non_image(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79990010003")
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", b"definitely not an image", "image/jpeg"))],
        data={"category_id": str(cid), "title": "Х", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "invalid_image"


async def test_feed_filters_district_excludes_own_hides_geo(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990010004", district="Хамовники")
    owner = await _user(sm, "+79990010005", district="Хамовники")
    cid = await _category(sm)
    own = await _active_item(sm, owner, cid, "Хамовники")  # own district
    neighbor = await _active_item(sm, owner, cid, "Тверской")  # neighbor (adjacency)
    await _active_item(sm, owner, cid, "Казань-Вахитовский")  # far → excluded
    await _active_item(sm, viewer, cid, "Хамовники")  # viewer's own → excluded
    pending = await _active_item(sm, owner, cid, "Хамовники")
    await _set_status(sm, pending, ItemStatus.PENDING)  # not ACTIVE → excluded

    r = await api.get("/items/feed", headers=_auth(viewer))
    assert r.status_code == 200
    items = r.json()
    ids = {it["id"] for it in items}
    assert ids == {own, neighbor}  # own-district + neighbor only, no far/own/pending
    buckets = {it["id"]: it["distance_bucket"] for it in items}
    assert buckets[own] == "own" and buckets[neighbor] == "neighbor"
    for it in items:  # F-11: no raw coordinates leak
        assert "lat" not in it and "lon" not in it


async def test_resubmit_capped_at_three(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """PR-4 (moderation-rework-spec §5): кап 2 → 3 — recoverable-реджектов стало больше
    (mismatch → quality → resubmit). Счётчик остаётся анти-инъекционным лимитом B-53: 4-я — 422."""
    uid = await _user(sm, "+79990010006")
    cid = await _category(sm)
    item_id = await _active_item(sm, uid, cid, "Хамовники")

    files = [("photos", ("a.jpg", _jpeg(), "image/jpeg"))]
    for attempt in (1, 2, 3):
        await _set_status(sm, item_id, ItemStatus.REJECTED)
        r = await api.post(f"/items/{item_id}/resubmit", files=files, headers=_auth(uid))
        assert r.status_code == 200, attempt
        assert r.json()["status"] == "PENDING"

    await _set_status(sm, item_id, ItemStatus.REJECTED)
    r4 = await api.post(f"/items/{item_id}/resubmit", files=files, headers=_auth(uid))
    assert r4.status_code == 422 and r4.json()["error"] == "resubmit_limit"


async def test_mine_lists_own_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79990010007")
    cid = await _category(sm)
    await _active_item(sm, uid, cid, "Хамовники")
    await _active_item(sm, uid, cid, "Хамовники")
    r = await api.get("/items/mine", headers=_auth(uid))
    assert r.status_code == 200 and len(r.json()) == 2


# --- Sprint 2 carry-over security fixes (delivered in Sprint 3) ------------------------


async def test_get_item_requires_auth(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79990010008")
    cid = await _category(sm)
    item_id = await _active_item(sm, uid, cid, "Хамовники")
    r = await api.get(f"/items/{item_id}")  # no Authorization
    assert r.status_code == 401


async def test_get_item_scopes_visibility(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79990010009")
    other = await _user(sm, "+79990010010")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner, cid, "Хамовники")
    await _set_status(sm, item_id, ItemStatus.PENDING)  # not ACTIVE → owner-only

    r_owner = await api.get(f"/items/{item_id}", headers=_auth(owner))
    assert r_owner.status_code == 200 and r_owner.json()["status"] == "PENDING"
    # a non-owner can't read (or even confirm the existence of) a non-ACTIVE item (IDOR)
    r_other = await api.get(f"/items/{item_id}", headers=_auth(other))
    assert r_other.status_code == 404

    await _set_status(sm, item_id, ItemStatus.ACTIVE)
    r_active = await api.get(f"/items/{item_id}", headers=_auth(other))
    assert r_active.status_code == 200  # ACTIVE is public


async def test_create_rejects_long_description(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79990010011", district="Хамовники")
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={
            "category_id": str(cid),
            "title": "Кофта",
            "description": "я" * 2001,
            "declared_condition": "GOOD",
        },
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "description_too_long"


# --- feed filters: category + condition (D-42) ----------------------------------------


async def _two_categories(sm: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    a = await _category(sm, key="DRESSES", base=9)
    b = await _category(sm, key="FOOTWEAR", base=9)
    return a, b


async def test_feed_filter_by_category(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    viewer = await _user(sm, "+79990020001", district="Хамовники")
    owner = await _user(sm, "+79990020002", district="Хамовники")
    dresses, shoes = await _two_categories(sm)
    d_item = await _active_item(sm, owner, dresses, "Хамовники")
    await _active_item(sm, owner, shoes, "Хамовники")

    r = await api.get("/items/feed", params={"category_ids": [dresses]}, headers=_auth(viewer))
    assert r.status_code == 200
    ids = [it["id"] for it in r.json()]
    assert ids == [d_item]  # only the dress; the shoe is filtered out


async def test_feed_filter_by_condition(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    viewer = await _user(sm, "+79990020011", district="Хамовники")
    owner = await _user(sm, "+79990020012", district="Хамовники")
    cid = await _category(sm)
    new_item = await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.NEW)
    await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.FAIR)

    r = await api.get("/items/feed", params={"conditions": ["NEW"]}, headers=_auth(viewer))
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [new_item]


async def test_feed_filter_multi_select(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    viewer = await _user(sm, "+79990020021", district="Хамовники")
    owner = await _user(sm, "+79990020022", district="Хамовники")
    dresses, shoes = await _two_categories(sm)
    a = await _active_item(sm, owner, dresses, "Хамовники", condition=ItemCondition.NEW)
    b = await _active_item(sm, owner, shoes, "Хамовники", condition=ItemCondition.LIKE_NEW)
    await _active_item(sm, owner, dresses, "Хамовники", condition=ItemCondition.FAIR)  # excluded

    r = await api.get(
        "/items/feed",
        params={"category_ids": [dresses, shoes], "conditions": ["NEW", "LIKE_NEW"]},
        headers=_auth(viewer),
    )
    assert r.status_code == 200
    assert sorted(it["id"] for it in r.json()) == sorted([a, b])


async def test_feed_filter_invalid_condition_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    viewer = await _user(sm, "+79990020031", district="Хамовники")
    r = await api.get("/items/feed", params={"conditions": ["BOGUS"]}, headers=_auth(viewer))
    assert r.status_code == 422  # Pydantic enum coercion, no custom code


async def test_feed_filter_unknown_category_is_empty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    viewer = await _user(sm, "+79990020041", district="Хамовники")
    owner = await _user(sm, "+79990020042", district="Хамовники")
    cid = await _category(sm)
    await _active_item(sm, owner, cid, "Хамовники")
    # A valid-but-unknown category id → empty result, not 422 (no existence check on the hot path).
    r = await api.get("/items/feed", params={"category_ids": [999999]}, headers=_auth(viewer))
    assert r.status_code == 200
    assert r.json() == []


async def test_feed_filter_never_crosses_district(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """FR-4 invariant: a filter is an additive AND — it can never surface a cross-district item."""
    viewer = await _user(sm, "+79990020051", district="Хамовники")
    owner = await _user(sm, "+79990020052", district="Хамовники")
    dresses, _ = await _two_categories(sm)
    here = await _active_item(sm, owner, dresses, "Хамовники", condition=ItemCondition.NEW)
    # Same category + condition, far district → stays hidden even though it matches the filter.
    await _active_item(sm, owner, dresses, "Казань-Вахитовский", condition=ItemCondition.NEW)

    r = await api.get(
        "/items/feed",
        params={"category_ids": [dresses], "conditions": ["NEW"]},
        headers=_auth(viewer),
    )
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [here]


async def test_feed_filter_by_group(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """D-44: ?groups=<group_key> filters the feed by the item's category type-group (the atomic
    picker sends a group, not a 41-atomic id); additive to geo/status; unknown group → empty."""
    viewer = await _user(sm, "+79990020061", district="Хамовники")
    owner = await _user(sm, "+79990020062", district="Хамовники")
    tops = await _category(sm, key="TOPS_TSHIRTS", base=6, group_key="TOPS")
    bottoms = await _category(sm, key="BOTTOMS_JEANS", base=6, group_key="BOTTOMS")
    top_item = await _active_item(sm, owner, tops, "Хамовники")
    await _active_item(sm, owner, bottoms, "Хамовники")  # different group → excluded

    r = await api.get("/items/feed", params={"groups": ["TOPS"]}, headers=_auth(viewer))
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [top_item]

    r2 = await api.get("/items/feed", params={"groups": ["NOPE_GROUP"]}, headers=_auth(viewer))
    assert r2.status_code == 200 and r2.json() == []


async def test_feed_holds_fair_out_when_inventory_thick(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4: FAIR («вещи с историей») is held out of the default deck when fresh inventory is
    healthy; the `include_worn` toggle or an explicit FAIR filter brings it back."""
    monkeypatch.setattr(get_settings(), "feed_fair_blend_min", 1)  # 1 fresh item already «thick»
    viewer = await _user(sm, "+79990020071", district="Хамовники")
    owner = await _user(sm, "+79990020072", district="Хамовники")
    cid = await _category(sm)
    good = await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.GOOD)
    fair = await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.FAIR)

    default = await api.get("/items/feed", headers=_auth(viewer))
    assert [it["id"] for it in default.json()] == [good]  # worn held out

    toggled = await api.get("/items/feed", params={"include_worn": "true"}, headers=_auth(viewer))
    assert sorted(it["id"] for it in toggled.json()) == sorted([good, fair])  # opt-in returns FAIR

    explicit = await api.get("/items/feed", params={"conditions": ["FAIR"]}, headers=_auth(viewer))
    assert [it["id"] for it in explicit.json()] == [fair]  # explicit filter is authoritative


async def test_feed_blends_fair_when_inventory_thin(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4: thin fresh inventory (alpha districts) auto-blends FAIR back in — soft-degradation
    before the viewer hits an empty deck, no toggle needed."""
    monkeypatch.setattr(get_settings(), "feed_fair_blend_min", 5)  # need 5 fresh to hold FAIR out
    viewer = await _user(sm, "+79990020081", district="Хамовники")
    owner = await _user(sm, "+79990020082", district="Хамовники")
    cid = await _category(sm)
    good = await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.GOOD)
    fair = await _active_item(sm, owner, cid, "Хамовники", condition=ItemCondition.FAIR)

    r = await api.get("/items/feed", headers=_auth(viewer))  # only 1 fresh < 5 → thin → blend
    assert sorted(it["id"] for it in r.json()) == sorted([good, fair])


async def test_stranger_view_scrubs_recovery_meta(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """P3 (QA-gate, QS-L9): рекавери-поля модерации — owner-only. Чужой просмотр ACTIVE-вещи
    с реджект-историей в meta получает нули (история попыток/подсказки — приватность владельца)."""
    owner = await _user(sm, "+79990010777")
    stranger = await _user(sm, "+79990010778")
    cid = await _category(sm)
    item_id = await _active_item(sm, owner, cid, "Хамовники")
    async with sm() as s, s.begin():  # leftover meta от прошлого mismatch-реджекта
        item = await s.get(Item, item_id)
        assert item is not None
        item.moderation_meta = {
            "reason_code": None,
            "mismatch_kind": "zero_match",
            "suggested_group": "BOTTOMS",
            "suggested_category_key": "BOTTOMS_SHORTS",
            "photo_issues": ["too_dark"],
        }
        # Гейт-прогон 2026-08-30: СВОБОДНЫЙ ТЕКСТ причины отказа. Вычищался только машинный
        # `..._code`, а сам текст модератора ехал как есть.
        item.rejected_reason = "Фото из интернета, снимите свою вещь."
    own = await api.get(f"/items/{item_id}", headers=_auth(owner))
    assert own.status_code == 200
    assert own.json()["suggested_category_key"] == "BOTTOMS_SHORTS"  # владелец видит
    assert own.json()["rejected_reason"] == "Фото из интернета, снимите свою вещь."

    other = await api.get(f"/items/{item_id}", headers=_auth(stranger))
    assert other.status_code == 200
    body = other.json()
    assert body["suggested_group"] is None
    assert body["suggested_category_key"] is None
    assert body["mismatch_kind"] is None
    assert body["photo_issues"] == []
    assert body["resubmits_left"] is None
    assert body["rejected_reason"] is None


async def test_feed_default_excludes_kids_kids_mode_returns_them(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """D-58: детское НЕ замешано в общую ленту (у него режим SWAP Kids = groups=KIDS);
    любой явный groups-фильтр задаёт охват сам."""
    viewer = await _user(sm, "+79990021001", district="Хамовники")
    owner = await _user(sm, "+79990021002", district="Хамовники")
    tops = await _category(sm, key="TOPS_TEST_D58", group_key="TOPS")
    kids = await _category(sm, key="KIDS_TEST_D58", group_key="KIDS")
    top_item = await _active_item(sm, owner, tops, "Хамовники")
    kids_item = await _active_item(sm, owner, kids, "Хамовники")

    # Общая лента: детского нет.
    r = await api.get("/items/feed", headers=_auth(viewer))
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [top_item]

    # Kids-режим: только детское.
    r = await api.get("/items/feed", params={"groups": ["KIDS"]}, headers=_auth(viewer))
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [kids_item]

    # Явный взрослый group-фильтр — исключение не дублируется и не мешает.
    r = await api.get("/items/feed", params={"groups": ["TOPS"]}, headers=_auth(viewer))
    assert r.status_code == 200
    assert [it["id"] for it in r.json()] == [top_item]


@pytest.mark.asyncio
async def test_create_item_requires_profile_name(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Owner 2026-07-24: публикация — социальное действие, безымянный профиль не пускаем;
    мобилка ловит код profile_name_required и ведёт в профиль."""
    async with sm() as s, s.begin():
        u = User(phone="+79990009901", trans_border_consent=True)  # БЕЗ имени
        s.add(u)
        await s.flush()
        uid = u.id
    cid = await _category(sm)
    r = await api.post(
        "/items",
        headers=_auth(uid),
        data={"category_id": str(cid), "title": "Свитер", "declared_condition": "GOOD"},
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
    )
    assert r.status_code == 403
    assert r.json()["error"] == "profile_name_required"


@pytest.mark.asyncio
async def test_request_item_requires_profile_name(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+79990009902")
    cid = await _category(sm)
    item_id = await _active_item(sm, giver, cid, "Хамовники")
    async with sm() as s, s.begin():
        u = User(phone="+79990009903", trans_border_consent=True)  # БЕЗ имени
        s.add(u)
        await s.flush()
        nameless = u.id
    r = await api.post(f"/items/{item_id}/request", headers=_auth(nameless))
    assert r.status_code == 403
    assert r.json()["error"] == "profile_name_required"


# --- B-85 (хвост): лента и карточка не отдают вещь ушедшего владельца ---------------------------


async def _delete_user(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """Только маркер удаления. НЕ `delete_account`: он попутно закрывает вещи, и тест перестал бы
    проверять то, ради чего написан — бэклог и гонку, где вещь ACTIVE, а владельца уже нет."""
    async with sm() as s, s.begin():
        u = await s.get(User, user_id)
        assert u is not None
        u.deleted_at = datetime.now(UTC)


async def _deal(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    giver: int,
    receiver: int,
    status: DealStatus,
) -> int:
    """Сделка строкой в базе, без прохода по API: гейт чтения карточки смотрит именно на строку,
    а поднимать ради него баланс, холд и accept — значит проверять чужие инварианты."""
    async with sm() as s, s.begin():
        deal = Deal(item_id=item_id, giver_id=giver, receiver_id=receiver, status=status)
        s.add(deal)
        await s.flush()
        return deal.id


async def test_feed_hides_items_of_deleted_owner(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85: вещь ушедшего владельца не должна попадать в ленту. Забрать её нельзя в принципе —
    хозяйка больше не войдёт (403 в `deps`), принять заявку некому, и заявитель досидел бы до
    T1c-таймаута, всё это время держа резерв цены (D-97)."""
    viewer = await _user(sm, "+79990085001", district="Хамовники")
    ghost = await _user(sm, "+79990085002", district="Хамовники")
    alive = await _user(sm, "+79990085003", district="Хамовники")
    cid = await _category(sm)
    await _active_item(sm, ghost, cid, "Хамовники")
    await _active_item(sm, ghost, cid, "Хамовники")
    kept = await _active_item(sm, alive, cid, "Хамовники")
    await _delete_user(sm, ghost)

    r = await api.get("/items/feed", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    assert [it["id"] for it in r.json()] == [kept]  # живой владелец не задет


async def test_get_item_404_when_owner_deleted(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85: карточка достижима по прямой ссылке из ленты/избранного/чужого профиля — фильтра
    в ленте мало, ручка обязана быть верной сама по себе. 404, а не 403: ветки видимости здесь
    неразличимы снаружи (анти-энумерация Sprint-2)."""
    viewer = await _user(sm, "+79990085004", district="Хамовники")
    ghost = await _user(sm, "+79990085005", district="Хамовники")
    cid = await _category(sm)
    item_id = await _active_item(sm, ghost, cid, "Хамовники")

    before = await api.get(f"/items/{item_id}", headers=_auth(viewer))
    assert before.status_code == 200, before.text

    await _delete_user(sm, ghost)
    after = await api.get(f"/items/{item_id}", headers=_auth(viewer))
    assert after.status_code == 404 and after.json()["error"] == "not_found"


# --- B-87: участник сделки читает вещь своей сделки ---------------------------------------------


@pytest.mark.parametrize(
    ("item_status", "deal_status"),
    [
        (ItemStatus.PENDING_ACCEPTANCE, DealStatus.REQUESTED),
        (ItemStatus.RESERVED, DealStatus.AGREED),
        (ItemStatus.HANDED_OVER, DealStatus.COMPLETED),
    ],
)
async def test_deal_receiver_reads_item_of_own_deal(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    item_status: ItemStatus,
    deal_status: DealStatus,
) -> None:
    """B-87 (найдено разбором B-84): после «Хочу забрать» вещь уходит из ACTIVE, и правило
    «не-ACTIVE видно владельцу» отрезало ПОЛУЧАТЕЛЯ от карточки вещи, которую он ждёт — шторка
    его собственной сделки вырождалась в одну строку без фактов."""
    giver = await _user(sm, "+79990087001", district="Хамовники")
    receiver = await _user(sm, "+79990087002", district="Хамовники")
    cid = await _category(sm)
    item_id = await _active_item(sm, giver, cid, "Хамовники")
    await _deal(sm, item_id=item_id, giver=giver, receiver=receiver, status=deal_status)
    await _set_status(sm, item_id, item_status)

    r = await api.get(f"/items/{item_id}", headers=_auth(receiver))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == item_id and body["status"] == item_status.value
    # Owner-only восстановительная мета получателю не достаётся — гейт расширен, а не снят.
    assert body["resubmits_left"] is None and body["photo_issues"] == []
    # И свободный текст причины отказа тоже (гейт-прогон 2026-08-30): вещь в сделке может быть
    # снята модератором или закрыта удалением владельца, и формулировка — не дело получателя.
    assert body["rejected_reason"] is None

    owner_view = await api.get(f"/items/{item_id}", headers=_auth(giver))
    assert owner_view.status_code == 200  # владелец — как раньше


async def test_non_party_still_404_on_non_active_item(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-87 не должен быть щелью: посторонний и участник ОТМЕНЁННОЙ сделки по-прежнему получают
    404. Иначе достаточно один раз попросить вещь и отменить, чтобы навсегда получить окно в
    её карточку."""
    giver = await _user(sm, "+79990087003", district="Хамовники")
    receiver = await _user(sm, "+79990087004", district="Хамовники")
    stranger = await _user(sm, "+79990087005", district="Хамовники")
    cid = await _category(sm)
    item_id = await _active_item(sm, giver, cid, "Хамовники")
    await _deal(sm, item_id=item_id, giver=giver, receiver=receiver, status=DealStatus.CANCELLED)
    await _set_status(sm, item_id, ItemStatus.PENDING)

    for uid in (receiver, stranger):
        r = await api.get(f"/items/{item_id}", headers=_auth(uid))
        assert r.status_code == 404, uid


async def test_deal_party_reads_item_even_if_owner_left(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Границы двух правил не должны схлопнуться: фильтр «владелец ушёл» стоит на ПУБЛИЧНОЙ
    ветке (ACTIVE), а вещь внутри моей сделки — часть моей истории и обязана остаться читаемой
    мне, даже если хозяйка ушла между заявкой и передачей."""
    giver = await _user(sm, "+79990087006", district="Хамовники")
    receiver = await _user(sm, "+79990087007", district="Хамовники")
    cid = await _category(sm)
    item_id = await _active_item(sm, giver, cid, "Хамовники")
    await _deal(sm, item_id=item_id, giver=giver, receiver=receiver, status=DealStatus.COMPLETED)
    await _set_status(sm, item_id, ItemStatus.HANDED_OVER)
    await _delete_user(sm, giver)

    r = await api.get(f"/items/{item_id}", headers=_auth(receiver))
    assert r.status_code == 200, r.text
