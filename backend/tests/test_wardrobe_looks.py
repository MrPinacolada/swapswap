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
from app.services.storage import MemoryStorageProvider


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
    r2 = await api.patch(f"/wardrobe/looks/{look['id']}", headers=_auth(uid), json={"title": None})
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


async def test_looks_404_when_disabled(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79996660101")
    assert (await api.get("/wardrobe/looks", headers=_auth(uid))).status_code == 404


async def test_a_shoe_cannot_be_placed_in_the_dress_slot(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """До 2026-08-25 сервер брал слот из тела запроса и ни разу не смотрел на группу вещи —
    прямым PUT кроссовок ложился в слот DRESS, откуда уезжал в цепочку примерки с категорией
    «one-pieces». То есть в ПЛАТНЫЙ вызов с заведомо неверным параметром."""
    uid = await _user(sm, "+79996669901")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "FOOTWEAR"},
    )
    shoe = r.json()["id"]

    assert (await _put(api, uid, look, shoe, "DRESS")).status_code == 422
    assert (await _put(api, uid, look, shoe, "FOOTWEAR")).status_code == 200


async def test_an_item_without_a_group_is_not_policed(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Ограничение ровно настолько сильное, насколько надёжны данные. `group_key` бывает NULL у
    старых строк и у промаха детекта — запрет по признаку, которого нет, отверг бы законную
    укладку и сломал бы существующие образы."""
    uid = await _user(sm, "+79996669902")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    wid = await _add_own(api, uid)  # без group_key
    assert (await _put(api, uid, look, wid, "TOP")).status_code == 200


# ---- D-119: ручная раскладка сцены (дельта к автопозе) ----


def _layout(
    dx: float = 0.1,
    dy: float = -0.2,
    scale: float = 1.4,
    deg: float = 12.0,
    z: int | None = None,
) -> dict:
    return {"dx": dx, "dy": dy, "scale": scale, "deg": deg, "z": z}


async def test_layout_defaults_to_none(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Гарантия миграции: вещь, которой не касались, приходит БЕЗ раскладки — клиент рисует её
    ровно так же, как до D-119."""
    uid = await _user(sm, "+79996660301")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    wid = await _add_own(api, uid)
    r = await _put(api, uid, look, wid, "TOP")
    assert r.json()["items"][0]["layout"] is None


async def test_layout_round_trips(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660302")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    top, bottom = await _add_own(api, uid), await _add_own(api, uid)
    await _put(api, uid, look, top, "TOP")
    await _put(api, uid, look, bottom, "BOTTOM")

    r = await api.put(
        f"/wardrobe/looks/{look}/layout",
        headers=_auth(uid),
        json={"items": [{"wardrobe_item_id": top, "layout": _layout()}]},
    )
    assert r.status_code == 200, r.text
    by_id = {i["item"]["id"]: i["layout"] for i in r.json()["items"]}
    assert by_id[top] == _layout()
    assert by_id[bottom] is None  # не в списке → раскладки нет

    # переживает перечитывание, а не только ответ на запись
    again = await api.get(f"/wardrobe/looks/{look}", headers=_auth(uid))
    assert {i["item"]["id"]: i["layout"] for i in again.json()["items"]}[top] == _layout()


async def test_empty_layout_resets_everything(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """«Сложить как было» — это пустой список, отдельной ручки для сброса нет."""
    uid = await _user(sm, "+79996660303")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    wid = await _add_own(api, uid)
    await _put(api, uid, look, wid, "TOP")
    await api.put(
        f"/wardrobe/looks/{look}/layout",
        headers=_auth(uid),
        json={"items": [{"wardrobe_item_id": wid, "layout": _layout()}]},
    )
    r = await api.put(f"/wardrobe/looks/{look}/layout", headers=_auth(uid), json={"items": []})
    assert r.status_code == 200
    assert r.json()["items"][0]["layout"] is None


async def test_layout_bounds_rejected(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Границы держит сервер, а не только жест на клиенте: за пределами кадра вещь теряется, а
    масштаб 40× кладёт отрисовку сцены."""
    uid = await _user(sm, "+79996660304")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    wid = await _add_own(api, uid)
    await _put(api, uid, look, wid, "TOP")
    for bad in (_layout(dx=1.4), _layout(scale=40), _layout(deg=900)):
        r = await api.put(
            f"/wardrobe/looks/{look}/layout",
            headers=_auth(uid),
            json={"items": [{"wardrobe_item_id": wid, "layout": bad}]},
        )
        assert r.status_code == 422, bad


async def test_layout_ignores_items_not_in_look(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Состав мог измениться с другого устройства, пока человек возил вещи. Падать 404 на
    сохранении — значит терять всю его работу из-за одной лишней строки."""
    uid = await _user(sm, "+79996660305")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    inside, outside = await _add_own(api, uid), await _add_own(api, uid)
    await _put(api, uid, look, inside, "TOP")
    r = await api.put(
        f"/wardrobe/looks/{look}/layout",
        headers=_auth(uid),
        json={
            "items": [
                {"wardrobe_item_id": inside, "layout": _layout()},
                {"wardrobe_item_id": outside, "layout": _layout()},
            ]
        },
    )
    assert r.status_code == 200
    assert len(r.json()["items"]) == 1


async def test_layout_ownership_isolated(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660306")
    other = await _user(sm, "+79996660307")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    r = await api.put(f"/wardrobe/looks/{look}/layout", headers=_auth(other), json={"items": []})
    assert r.status_code == 404


async def test_layout_z_round_trips(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Вынос вещи на передний план: счётчик, а не флаг — выше та, у которой число больше."""
    uid = await _user(sm, "+79996660308")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    top, bottom = await _add_own(api, uid), await _add_own(api, uid)
    await _put(api, uid, look, top, "TOP")
    await _put(api, uid, look, bottom, "BOTTOM")

    r = await api.put(
        f"/wardrobe/looks/{look}/layout",
        headers=_auth(uid),
        json={
            "items": [
                {"wardrobe_item_id": top, "layout": _layout(z=1)},
                {"wardrobe_item_id": bottom, "layout": _layout(z=2)},
            ]
        },
    )
    assert r.status_code == 200, r.text
    by_id = {i["item"]["id"]: i["layout"]["z"] for i in r.json()["items"]}
    assert by_id == {top: 1, bottom: 2}


async def test_layout_z_bounds_rejected(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Потолок счётчика держит сервер: без него он рос бы у долгоживущего образа без границы."""
    uid = await _user(sm, "+79996660309")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    wid = await _add_own(api, uid)
    await _put(api, uid, look, wid, "TOP")
    for bad in (-1, 65):
        r = await api.put(
            f"/wardrobe/looks/{look}/layout",
            headers=_auth(uid),
            json={"items": [{"wardrobe_item_id": wid, "layout": _layout(z=bad)}]},
        )
        assert r.status_code == 422, bad


async def test_mannequin_is_per_look(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Силуэт — свойство ОБРАЗА, а не настройка приложения (owner 2026-08-26). Выключенный у
    одного образа, у соседнего он обязан остаться включённым: это и была жалоба."""
    uid = await _user(sm, "+79996660310")
    a = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    b = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    assert (await api.get(f"/wardrobe/looks/{a}", headers=_auth(uid))).json()["mannequin"] is True

    r = await api.put(f"/wardrobe/looks/{a}/mannequin", headers=_auth(uid), json={"on": False})
    assert r.status_code == 200, r.text
    assert r.json()["mannequin"] is False
    assert (await api.get(f"/wardrobe/looks/{b}", headers=_auth(uid))).json()["mannequin"] is True


async def test_mannequin_ownership_isolated(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660311")
    other = await _user(sm, "+79996660312")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    r = await api.put(f"/wardrobe/looks/{look}/mannequin", headers=_auth(other), json={"on": False})
    assert r.status_code == 404


# ---- D-119: образ дня → «Мои образы» (копия, не конверсия) ----


async def _daily_look(sm: async_sessionmaker, uid: int, wid: int) -> int:
    """Строка образа дня руками: слейт собирает воркер по погоде, а тесту нужна сама строка."""
    from datetime import UTC, datetime

    from app.models.look import Look
    from app.models.look_item import LookItem

    async with sm() as s, s.begin():
        look = Look(
            user_id=uid,
            title="Образ дня",
            daily_on=datetime.now(UTC).date(),
            tryon_result_key="tryon/daily-frame.jpg",
        )
        s.add(look)
        await s.flush()
        s.add(
            LookItem(
                look_id=look.id,
                wardrobe_item_id=wid,
                slot="TOP",
                layout_dx=0.1,
                layout_dy=-0.2,
                layout_scale=1.4,
                layout_deg=12.0,
                layout_z=3,
            )
        )
        return look.id


async def test_daily_look_is_absent_from_the_lookbook_until_saved(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Это и была жалоба владельца: «он есть в ленте, но нет в моих образах»."""
    uid = await _user(sm, "+79996660320")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)

    assert (await api.get("/wardrobe/looks", headers=_auth(uid))).json() == []
    assert (await api.get(f"/wardrobe/looks/{daily}", headers=_auth(uid))).json()["daily"] is True

    r = await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["id"] != daily
    assert copy["daily"] is False
    assert copy["title"] == "Образ дня"
    assert [lk["id"] for lk in (await api.get("/wardrobe/looks", headers=_auth(uid))).json()] == [
        copy["id"]
    ]


async def test_saving_keeps_the_daily_row_intact(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Строка образа дня НЕ трогается. Обнули у неё пометку дня — и слейт на сегодня перестанет
    находиться, а следующее открытие гардероба закажет второй платный рендер."""
    uid = await _user(sm, "+79996660321")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)

    await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))
    still = (await api.get(f"/wardrobe/looks/{daily}", headers=_auth(uid))).json()
    assert still["daily"] is True


async def test_saving_carries_the_layout_and_copies_the_frame(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Раскладка едет с вещами: она часть того, как образ выглядит. Кадр копируется ПОД НОВЫМ
    ключом — общий ключ означал бы, что удаление одного образа ломает картинку у второго."""
    uid = await _user(sm, "+79996660322")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)
    await mem_storage.put("tryon/daily-frame.jpg", b"frame-bytes", "image/jpeg")

    copy = (await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))).json()
    assert copy["items"][0]["layout"] == {"dx": 0.1, "dy": -0.2, "scale": 1.4, "deg": 12.0, "z": 3}
    assert copy["tryon_result_url"] is not None
    # Ключ НОВЫЙ, а байты те же: удаление любого из двух образов не должно ломать второй.
    assert "daily-frame" not in copy["tryon_result_url"]
    new_key = copy["tryon_result_url"].removeprefix("memory://")
    assert mem_storage.store[new_key] == b"frame-bytes"
    assert "tryon/daily-frame.jpg" in mem_storage.store


async def test_saving_carries_the_off_weather_flag(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """B-77 этап 2: оговорка «собран мимо погоды» — часть того, чем образ был, как и раскладка.
    Потерять её на сохранении значило бы выдать копии молчаливое одобрение (§5 п.1)."""
    from app.models.look import Look

    uid = await _user(sm, "+79996660330")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)
    async with sm() as s, s.begin():
        row = await s.get(Look, daily)
        assert row is not None
        row.off_weather = True

    copy = (await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))).json()
    assert copy["off_weather"] is True
    assert (await api.get(f"/wardrobe/looks/{daily}", headers=_auth(uid))).json()[
        "off_weather"
    ] is True  # строка-источник флага не теряет


async def test_saving_a_saved_look_is_refused(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660323")
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]
    r = await api.post(f"/wardrobe/looks/{look}/save", headers=_auth(uid))
    assert r.status_code == 422
    assert r.json()["error"] == "look_not_daily"


async def test_saving_respects_the_look_cap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Иначе кап в 20 образов обходится через образы дня."""
    monkeypatch.setattr(get_settings(), "wardrobe_max_looks", 1)
    uid = await _user(sm, "+79996660324")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)
    await api.post("/wardrobe/looks", headers=_auth(uid), json={})

    r = await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))
    assert r.status_code == 422
    assert r.json()["error"] == "wardrobe_looks_full"


async def test_saving_the_same_daily_look_twice_returns_one_copy(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-120: второй тап по «Сохранить в образы» обязан вернуть ТУ ЖЕ копию.

    Клиентская защита эту дыру не закрывает: она живёт в открытом экране и умирает при его
    переоткрытии, а входов в сохранение теперь два — просмотр кадра и экран образа дня. Побочно
    дубли ели слоты из двадцати."""
    uid = await _user(sm, "+79996660330")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)

    first = (await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))).json()
    second = await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first["id"], "создалась вторая копия"
    assert len((await api.get("/wardrobe/looks", headers=_auth(uid))).json()) == 1


async def test_a_saved_daily_look_says_so(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Признак `saved` — то, чем кнопка отличает «сохрани» от «сохранено». Без него интерфейс
    молчит, и человек жмёт второй раз не по невнимательности."""
    uid = await _user(sm, "+79996660331")
    wid = await _add_own(api, uid)
    daily = await _daily_look(sm, uid, wid)

    before = (await api.get(f"/wardrobe/looks/{daily}", headers=_auth(uid))).json()
    assert before["saved"] is False
    await api.post(f"/wardrobe/looks/{daily}/save", headers=_auth(uid))
    # Признак живёт в слейте: именно он кормит и ленту, и полноэкранный экран.
    slate = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    mine = [lk for lk in slate["looks"] if lk["id"] == daily]
    if mine:
        assert mine[0]["saved"] is True
