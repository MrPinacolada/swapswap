"""D-66: wardrobe looks — create/list/rename/delete, slot assignment (single-slot eviction, garment
dedup on move), DRESS ⟂ TOP/BOTTOM, accessory cap, ownership, and the WARDROBE_ENABLED gate."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (100, 140, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _add_own(api: httpx.AsyncClient, uid: int) -> int:
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _put(api: httpx.AsyncClient, uid: int, look: int, wid: int, slot: str) -> httpx.Response:
    return await api.put(
        f"/wardrobe/looks/{look}/items",
        headers=_auth(uid),
        json={"wardrobe_item_id": wid, "slot": slot},
    )


async def test_create_and_list_looks(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660001")
    r = await api.post("/wardrobe/looks", headers=_auth(uid), json={"title": "На выход"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "На выход"
    assert body["items"] == []

    lr = await api.get("/wardrobe/looks", headers=_auth(uid))
    assert lr.status_code == 200
    assert [look["id"] for look in lr.json()] == [body["id"]]


async def test_looks_cap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_max_looks", 2)
    uid = await _user(sm, "+79996660011")
    for _ in range(2):
        assert (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).status_code == 201
    r = await api.post("/wardrobe/looks", headers=_auth(uid), json={})
    assert r.status_code == 422
    assert r.json()["error"] == "wardrobe_looks_full"


async def test_single_slot_evicts_previous(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660021")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    a, b = await _add_own(api, uid), await _add_own(api, uid)

    assert (await _put(api, uid, look, a, "TOP")).status_code == 200
    r = await _put(api, uid, look, b, "TOP")  # same slot, different garment → a evicted
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["slot"] == "TOP"
    assert items[0]["item"]["id"] == b


async def test_move_garment_dedups(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660031")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    a = await _add_own(api, uid)

    await _put(api, uid, look, a, "TOP")
    r = await _put(api, uid, look, a, "BOTTOM")  # move — must not duplicate the garment
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["slot"] == "BOTTOM"


async def test_dress_layers_with_top_and_bottom(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-98 (owner 2026-08-16): платье уживается с верхом и низом — слоистые образы легальны
    (платье поверх водолазки, поверх юбки). Прежнее взаимоисключение было инженерным дефолтом
    и снято; регрессия — если 422 look_dress_conflict вернётся."""
    uid = await _user(sm, "+79996660041")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    top = await _add_own(api, uid)
    dress = await _add_own(api, uid)
    bottom = await _add_own(api, uid)

    await _put(api, uid, look, top, "TOP")
    r = await _put(api, uid, look, dress, "DRESS")
    assert r.status_code == 200, r.text
    r = await _put(api, uid, look, bottom, "BOTTOM")
    assert r.status_code == 200, r.text
    slots = {i["slot"] for i in r.json()["items"]}
    assert slots == {"TOP", "DRESS", "BOTTOM"}  # все три слоя живут в одном образе

    # обратный порядок: сначала платье, потом верх — тоже без конфликта
    look2 = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    await _put(api, uid, look2, dress, "DRESS")
    r2 = await _put(api, uid, look2, top, "TOP")
    assert r2.status_code == 200, r2.text
    assert len(r2.json()["items"]) == 2


async def test_accessory_cap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_max_accessories_per_look", 2)
    uid = await _user(sm, "+79996660051")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]

    for _ in range(2):
        wid = await _add_own(api, uid)
        assert (await _put(api, uid, look, wid, "ACCESSORY")).status_code == 200
    third = await _add_own(api, uid)
    r = await _put(api, uid, look, third, "ACCESSORY")
    assert r.status_code == 422 and r.json()["error"] == "look_accessories_full"


async def test_remove_item(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660061")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    a = await _add_own(api, uid)
    await _put(api, uid, look, a, "TOP")

    r = await api.delete(f"/wardrobe/looks/{look}/items/{a}", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["items"] == []
    # removing again → not in the look anymore
    assert (
        await api.delete(f"/wardrobe/looks/{look}/items/{a}", headers=_auth(uid))
    ).status_code == 404


async def test_rename_look(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660071")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={"title": "Старое"})).json()
    r = await api.patch(
        f"/wardrobe/looks/{look['id']}", headers=_auth(uid), json={"title": "Новое"}
    )
    assert r.status_code == 200 and r.json()["title"] == "Новое"
    # null clears the title
    r2 = await api.patch(
        f"/wardrobe/looks/{look['id']}", headers=_auth(uid), json={"title": None}
    )
    assert r2.status_code == 200 and r2.json()["title"] is None


async def test_delete_look_keeps_wardrobe_items(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660081")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    a = await _add_own(api, uid)
    await _put(api, uid, look, a, "TOP")

    assert (await api.delete(f"/wardrobe/looks/{look}", headers=_auth(uid))).status_code == 204
    assert (await api.get("/wardrobe/looks", headers=_auth(uid))).json() == []
    # LookItem CASCADE frees the slot but the garment itself survives
    items = (await api.get("/wardrobe/items", headers=_auth(uid))).json()
    assert [i["id"] for i in items] == [a]


async def test_ownership_isolated(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    owner = await _user(sm, "+79996660091")
    other = await _user(sm, "+79996660092")
    look = (await api.post("/wardrobe/looks", headers=_auth(owner), json={})).json()["id"]
    owner_item = await _add_own(api, owner)
    other_item = await _add_own(api, other)

    # a stranger can't read the look
    assert (await api.get(f"/wardrobe/looks/{look}", headers=_auth(other))).status_code == 404
    # the owner can't slot someone else's garment into their look
    assert (await _put(api, owner, look, other_item, "TOP")).status_code == 404
    # sanity: the owner's own garment slots fine
    assert (await _put(api, owner, look, owner_item, "TOP")).status_code == 200


async def test_looks_404_when_disabled(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996660101")
    assert (await api.get("/wardrobe/looks", headers=_auth(uid))).status_code == 404
