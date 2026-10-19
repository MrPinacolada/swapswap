"""D-66: wardrobe CRUD API — add own (multipart) / from-feed (idempotent, snapshot), toggle bg &
mini-tag, delete, retry-only-when-FAILED, and the WARDROBE_ENABLED feature gate."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import BgStatus, DealStatus, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (100, 140, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flip the staged-rollout gate on for a test (default is off). monkeypatch auto-reverts, so a
    test that omits this fixture sees WARDROBE_ENABLED=False → routes 404 (the disabled case)."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker, key: str = "DRESSES", group: str = "DRESSES", name: str = "Платья"
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name=name, base_price_points=9, group_key=group)
        s.add(c)
        await s.flush()
        return c.id


async def _feed_item(
    sm: async_sessionmaker,
    storage: MemoryStorageProvider,
    owner_id: int,
    category_id: int,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    key = "items/feedsrc.jpg"
    await storage.put(key, _jpeg(), "image/jpeg")  # the source photo the snapshot copies
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=[key],
            title="Платье",
            status=status,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _complete_give(
    sm: async_sessionmaker, item_id: int, giver_id: int, receiver_id: int
) -> None:
    """Close a give: Item → HANDED_OVER + a COMPLETED Deal (giver→receiver). Drives given_away."""
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = ItemStatus.HANDED_OVER
        s.add(
            Deal(
                item_id=item_id,
                giver_id=giver_id,
                receiver_id=receiver_id,
                status=DealStatus.COMPLETED,
            )
        )


async def test_add_own_item_enqueues_bg_and_lists(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    uid = await _user(sm, "+79995550001")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "title": "Моя футболка"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source_type"] == "OWN"
    assert body["group_key"] == "TOPS"
    assert body["title"] == "Моя футболка"
    assert body["bg_status"] == "PENDING"
    assert body["has_cutout"] is False
    assert bg_enqueued == [body["id"]]

    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.status_code == 200
    assert [i["id"] for i in lr.json()] == [body["id"]]


async def test_add_from_feed_idempotent_snapshots(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    owner = await _user(sm, "+79995550011")
    taker = await _user(sm, "+79995550012")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid)

    r1 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r1.status_code == 201, r1.text
    b1 = r1.json()
    assert b1["source_type"] == "FEED_ITEM"
    assert b1["item_id"] == item
    assert b1["title"] == "Платье"  # snapshot of Item.title
    assert b1["group_key"] == "DRESSES"  # inherited from the source category

    r2 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r2.status_code == 201
    assert r2.json()["id"] == b1["id"]  # idempotent — same row
    assert bg_enqueued == [b1["id"]]  # enqueued once (only on the fresh add)


# --- B-77 этап 2: дефолтное утепление в местах записи --------------------------------------------


async def test_add_from_feed_stamps_default_warmth_from_the_atomic(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    """У импорта из ленты vision-warmth недостижим структурно — дефолт по атомику здесь
    единственный сигнал тепла, и без него юбка из ленты оставалась бы NULL навсегда (B-77)."""
    owner = await _user(sm, "+79995550801")
    taker = await _user(sm, "+79995550802")
    cid = await _category(sm, key="BOTTOMS_SKIRTS", group="BOTTOMS", name="Юбки")
    item = await _feed_item(sm, mem_storage, owner, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 201, r.text
    assert r.json()["warmth"] == "LIGHT"  # дефолт юбок — LIGHT, не MID (см. default_warmth)
    async with sm() as s:
        wi = await s.get(WardrobeItem, r.json()["id"])
        assert wi is not None and wi.category_key == "BOTTOMS_SKIRTS"
        assert wi.warmth is not None and wi.warmth.value == "LIGHT"


async def test_add_own_item_vision_warmth_beats_the_default(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """FR-1.3: живое vision-значение всегда сильнее дефолта — дефолт только затыкает молчание."""
    uid = await _user(sm, "+79995550803")
    await _category(sm, key="BOTTOMS_SKIRTS", group="BOTTOMS", name="Юбки")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "BOTTOMS", "category_key": "BOTTOMS_SKIRTS", "warmth": "WARM"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["warmth"] == "WARM"  # не LIGHT из таблицы дефолтов


async def test_add_own_item_without_warmth_falls_back_to_the_atomic_default(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """П.5.5: vision дал атомик, но промолчал про тепло → дефолт начинает работать и для OWN."""
    uid = await _user(sm, "+79995550804")
    await _category(sm, key="TOPS_SWEATERS", group="TOPS", name="Свитеры")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "category_key": "TOPS_SWEATERS"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["warmth"] == "WARM"
    async with sm() as s:
        wi = await s.get(WardrobeItem, r.json()["id"])
        assert wi is not None and wi.category_key == "TOPS_SWEATERS"


async def test_add_own_item_drops_a_category_from_another_group(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Человек переложил вещь в другую группу руками поверх детекта — атомик роняется молча (он
    подсказка), а не 422: иначе легитимная ручная правка группы ломала бы добавление. Дефолт
    тепла от уроненного атомика тоже не считается — нечестный вход не даёт честного выхода."""
    uid = await _user(sm, "+79995550805")
    await _category(sm, key="BOTTOMS_SKIRTS", group="BOTTOMS", name="Юбки")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "category_key": "BOTTOMS_SKIRTS"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["warmth"] is None
    async with sm() as s:
        wi = await s.get(WardrobeItem, r.json()["id"])
        assert wi is not None and wi.category_key is None and wi.group_key == "TOPS"


async def test_add_own_item_rejects_an_unknown_category(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Whitelist по живой таблице Category и ДО заливки фото — мусорный атомик не персистится и
    не оставляет сироту в S3 (тот же паттерн, что у group_key)."""
    uid = await _user(sm, "+79995550806")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "category_key": "NOT_A_CATEGORY"},
    )
    assert r.status_code == 422
    assert r.json()["error"] == "bad_category"


async def test_add_from_feed_rejects_hidden_item(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Security review 2026-08-19 (H-1): чужая ещё не одобренная вещь — 404 (не видна вообще),
    не 422 (это код «вижу, но пока нельзя») — иначе сам факт существования id утекает."""
    owner = await _user(sm, "+79995550021")
    taker = await _user(sm, "+79995550022")
    cid = await _category(sm)
    pending = await _feed_item(sm, mem_storage, owner, cid, status=ItemStatus.PENDING)
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": pending})
    assert r.status_code == 404
    assert r.json()["error"] == "item_not_found"


async def test_add_from_feed_owner_pending_item_is_422(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Владелец СВОЮ ещё не одобренную вещь видит (иначе не дошёл бы до этой проверки) — но
    добавить в гардероб рано, категория/состояние ещё не подтверждены модерацией."""
    owner = await _user(sm, "+79995550023")
    cid = await _category(sm)
    pending = await _feed_item(sm, mem_storage, owner, cid, status=ItemStatus.PENDING)
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(owner), json={"item_id": pending})
    assert r.status_code == 422
    assert r.json()["error"] == "item_not_addable"


async def test_add_from_feed_rejects_withdrawn_item_even_for_owner(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Security review 2026-08-19 (H-1): WITHDRAWN раньше не входил ни в один из фильтров —
    посторонний перебором item_id мог утащить фото+заголовок снятой вещи. 404 ВСЕМ, включая
    владельца — тот же инвариант, что и в GET /items/{id} (items.py)."""
    owner = await _user(sm, "+79995550024")
    stranger = await _user(sm, "+79995550025")
    cid = await _category(sm)
    withdrawn = await _feed_item(sm, mem_storage, owner, cid, status=ItemStatus.WITHDRAWN)
    for uid in (owner, stranger):
        r = await api.post(
            "/wardrobe/items/from-feed", headers=_auth(uid), json={"item_id": withdrawn}
        )
        assert r.status_code == 404
        assert r.json()["error"] == "item_not_found"


async def test_add_from_feed_rejects_strangers_reserved_item(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Security review 2026-08-19 (H-1): RESERVED/HANDED_OVER/CHARITY_PENDING чужой вещи —
    404 для постороннего, но сам владелец добавить может (это не модерационный статус)."""
    owner = await _user(sm, "+79995550026")
    stranger = await _user(sm, "+79995550027")
    cid = await _category(sm)
    reserved = await _feed_item(sm, mem_storage, owner, cid, status=ItemStatus.RESERVED)
    r = await api.post(
        "/wardrobe/items/from-feed", headers=_auth(stranger), json={"item_id": reserved}
    )
    assert r.status_code == 404
    assert r.json()["error"] == "item_not_found"
    r_owner = await api.post(
        "/wardrobe/items/from-feed", headers=_auth(owner), json={"item_id": reserved}
    )
    assert r_owner.status_code == 201, r_owner.text


async def test_add_from_feed_unreadable_photo_is_422_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    # Source item references a photo key that was never uploaded (bad/purged key, or a legacy
    # external URL that can't be fetched) → snapshot read fails → graceful 422, never a 500.
    owner = await _user(sm, "+79995550101")
    taker = await _user(sm, "+79995550102")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/never-uploaded.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item = it.id
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 422
    assert r.json()["error"] == "item_not_addable"


async def test_toggle_display_and_group(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550031")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    dr = await api.patch(
        f"/wardrobe/items/{wid}/display-mode",
        headers=_auth(uid),
        json={"display_mode": "ORIGINAL"},
    )
    assert dr.status_code == 200 and dr.json()["display_mode"] == "ORIGINAL"

    gr = await api.patch(
        f"/wardrobe/items/{wid}/group", headers=_auth(uid), json={"group_key": "BOTTOMS"}
    )
    assert gr.status_code == 200 and gr.json()["group_key"] == "BOTTOMS"


async def test_set_title(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550042")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    tr = await api.patch(
        f"/wardrobe/items/{wid}/title",
        headers=_auth(uid),
        json={"title": "  Горчичная юбка  "},
    )
    assert tr.status_code == 200 and tr.json()["title"] == "Горчичная юбка"

    # Пустая строка/пробелы = стереть название.
    cr = await api.patch(
        f"/wardrobe/items/{wid}/title", headers=_auth(uid), json={"title": "   "}
    )
    assert cr.status_code == 200 and cr.json()["title"] is None

    # Чужую вещь не переименовать.
    other = await _user(sm, "+79995550043")
    fr = await api.patch(
        f"/wardrobe/items/{wid}/title", headers=_auth(other), json={"title": "не моё"}
    )
    assert fr.status_code == 404


async def test_custom_categories_d94(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550044")

    # Создание с нормализацией (NFKC + whitelist + trim); «!» вычищается.
    r = await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "  Сумки!  "})
    assert r.status_code == 200 and r.json()["name"] == "Сумки"
    cid = r.json()["id"]
    # Идемпотентный дубль без регистра — возвращает существующую.
    r2 = await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "сумки"})
    assert r2.json()["id"] == cid
    lr = await api.get("/wardrobe/categories", headers=_auth(uid))
    assert [c["id"] for c in lr.json()] == [cid]

    # Rename (гейт: cap без правки — билет в один конец) + 409 на дубль.
    rr = await api.patch(
        f"/wardrobe/categories/{cid}", headers=_auth(uid), json={"name": "Пляж"}
    )
    assert rr.status_code == 200 and rr.json()["name"] == "Пляж"
    await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "Спорт"})
    dr = await api.patch(
        f"/wardrobe/categories/{cid}", headers=_auth(uid), json={"name": "спорт"}
    )
    assert dr.status_code == 409

    # Вещь на полку и обратно в бакет.
    ir = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = ir.json()["id"]
    pr = await api.patch(
        f"/wardrobe/items/{wid}/custom-category",
        headers=_auth(uid),
        json={"custom_category_id": cid},
    )
    assert pr.status_code == 200 and pr.json()["custom_category_id"] == cid
    gr = await api.patch(
        f"/wardrobe/items/{wid}/group", headers=_auth(uid), json={"group_key": "TOPS"}
    )
    assert gr.json()["custom_category_id"] is None  # бакет снимает с полки

    # Мусорный group_key теперь отбивается (гейт BA).
    bg = await api.patch(
        f"/wardrobe/items/{wid}/group", headers=_auth(uid), json={"group_key": "HACK"}
    )
    assert bg.status_code == 422

    # Чужая/несуществующая полка → 404; чужой юзер не видит мои полки.
    fr = await api.patch(
        f"/wardrobe/items/{wid}/custom-category",
        headers=_auth(uid),
        json={"custom_category_id": 999999},
    )
    assert fr.status_code == 404
    other = await _user(sm, "+79995550045")
    ol = await api.get("/wardrobe/categories", headers=_auth(other))
    assert ol.json() == []

    # Добавление вещи сразу с полкой (форма).
    ar = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("y.jpg", _jpeg(), "image/jpeg")},
        data={"custom_category_id": str(cid)},
    )
    assert ar.status_code == 201 and ar.json()["custom_category_id"] == cid

    # Мусорный/переросший group_key отбивается и на СОЗДАНИИ (ревью: раньше персистился, а >32
    # символов ронял 500 после заливки фото — сирота в S3).
    for bad in ("HACKED_GROUP", "X" * 40):
        br = await api.post(
            "/wardrobe/items",
            headers=_auth(uid),
            files={"photo": ("z.jpg", _jpeg(), "image/jpeg")},
            data={"group_key": bad},
        )
        assert br.status_code == 422

    # Нормализация: вычищенный junk-символ между словами не оставляет двойной пробел —
    # визуально неотличимые имена дедуплицируются (ревью).
    n1 = await api.post(
        "/wardrobe/categories", headers=_auth(uid), json={"name": "Сумки ✨ лето"}
    )
    n2 = await api.post(
        "/wardrobe/categories", headers=_auth(uid), json={"name": "Сумки лето"}
    )
    assert n1.json()["name"] == "Сумки лето" and n2.json()["id"] == n1.json()["id"]


async def test_drawer_prefs_and_delete_d95(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550047")

    # Порядок: мусор фильтруется, дубли схлопываются, валидное сохраняется и читается обратно.
    pr = await api.put(
        "/wardrobe/drawer-order",
        headers=_auth(uid),
        json={"order": ["BOTTOMS", "TOPS", "BOTTOMS", "HACK", "c12", "x" * 40]},
    )
    assert pr.status_code == 200 and pr.json()["order"] == ["BOTTOMS", "TOPS", "c12"]
    gr = await api.get("/wardrobe/drawer-order", headers=_auth(uid))
    assert gr.json()["order"] == ["BOTTOMS", "TOPS", "c12"]

    # D-99 «Цвет шкафа»: словарь целиком, мусорные ключи и кривые расцветки отсеиваются,
    # валидное читается обратно. Строка настроек уже есть (порядок сохранён выше).
    cr_colors = await api.put(
        "/wardrobe/drawer-colors",
        headers=_auth(uid),
        json={
            "colors": {
                "TOPS": "mauve",
                "c12": "sage",
                "HACK": "mauve",  # не ящик
                "BOTTOMS": "Ярко-Розовый!",  # не формат расцветки
            }
        },
    )
    assert cr_colors.status_code == 200
    assert cr_colors.json()["colors"] == {"TOPS": "mauve", "c12": "sage"}
    gc = await api.get("/wardrobe/drawer-colors", headers=_auth(uid))
    assert gc.json()["colors"] == {"TOPS": "mauve", "c12": "sage"}
    # Порядок ящиков расцветками не затронут — это одна строка настроек, но независимые поля.
    assert (await api.get("/wardrobe/drawer-order", headers=_auth(uid))).json()["order"] == [
        "BOTTOMS",
        "TOPS",
        "c12",
    ]

    # Удаление полки удаляет и ВСЕ её вещи (owner: пере-решение поверх SET NULL); вещи вне полки
    # остаются нетронутыми.
    cr = await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "Пляж"})
    cid = cr.json()["id"]
    ir = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"custom_category_id": str(cid), "group_key": "TOPS"},
    )
    assert ir.json()["custom_category_id"] == cid
    keep = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("k.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    dr = await api.delete(f"/wardrobe/categories/{cid}", headers=_auth(uid))
    assert dr.status_code == 204
    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert [w["id"] for w in lr.json()] == [keep.json()["id"]]
    assert (await api.get("/wardrobe/categories", headers=_auth(uid))).json() == []

    # Чужую полку не удалить.
    other = await _user(sm, "+79995550048")
    oc = await api.post("/wardrobe/categories", headers=_auth(other), json={"name": "Своя"})
    fr = await api.delete(f"/wardrobe/categories/{oc.json()['id']}", headers=_auth(uid))
    assert fr.status_code == 404


async def test_items_order_d95(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550049")
    ids = []
    for n in range(3):
        r = await api.post(
            "/wardrobe/items",
            headers=_auth(uid),
            files={"photo": (f"{n}.jpg", _jpeg(), "image/jpeg")},
        )
        ids.append(r.json()["id"])
    a, b, c = ids
    # Дефолт: новизна (id desc).
    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert [w["id"] for w in lr.json()] == [c, b, a]
    # Ручной порядок двух вещей: непереставленная (b) — первой по новизне, затем ручной порядок.
    pr = await api.put(
        "/wardrobe/items-order", headers=_auth(uid), json={"ids": [a, c, 999999]}
    )
    assert pr.status_code == 204  # чужие/битые id тихо игнорируются
    lr2 = await api.get("/wardrobe/items", headers=_auth(uid))
    assert [w["id"] for w in lr2.json()] == [b, a, c]


async def test_custom_category_cap(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550046")
    for i in range(8):
        r = await api.post(
            "/wardrobe/categories", headers=_auth(uid), json={"name": f"Полка {i}"}
        )
        assert r.status_code == 200
    over = await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "Лишняя"})
    assert over.status_code == 422


async def test_delete_item(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550041")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    wid = r.json()["id"]

    assert (await api.delete(f"/wardrobe/items/{wid}", headers=_auth(uid))).status_code == 204
    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.json() == []
    # SWAP 2.0 (§3.6): счётчик своих вещей монотонный — удаление его не уменьшает, иначе «удалил
    # и добавил ту же» давало бы ещё одно бесплатное утро на ней.
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.own_items_added == 1
    # Вещь без распознанной группы («Другое») бесплатного утра не даёт (§5.2, BA 19).
    await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("y.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "OTHER"},
    )
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.own_items_added == 1


async def test_retry_bg_only_when_failed(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550051")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    # PENDING → retry rejected (nothing failed yet)
    assert (
        await api.post(f"/wardrobe/items/{wid}/retry-bg-removal", headers=_auth(uid))
    ).status_code == 409

    # force FAILED, then a retry re-queues it → back to PENDING, one retry consumed
    async with sm() as s, s.begin():
        wi = await s.get(WardrobeItem, wid)
        assert wi is not None
        wi.bg_status = BgStatus.FAILED

    rr = await api.post(f"/wardrobe/items/{wid}/retry-bg-removal", headers=_auth(uid))
    assert rr.status_code == 200 and rr.json()["bg_status"] == "PENDING"
    async with sm() as s:
        wi = await s.get(WardrobeItem, wid)
        assert wi is not None and wi.bg_retry_count == 1


async def test_wardrobe_routes_404_when_disabled(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79995550061")
    # no enable_wardrobe fixture → WARDROBE_ENABLED default False → the whole feature is invisible
    assert (await api.get("/wardrobe/items", headers=_auth(uid))).status_code == 404


async def test_given_away_true_when_owner_was_giver(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # A owns the item, adds it to their own wardrobe as a FEED_ITEM, then gives it to B.
    giver = await _user(sm, "+79995550071")
    receiver = await _user(sm, "+79995550072")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r.status_code == 201, r.text
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    lr = await api.get("/wardrobe/items", headers=_auth(giver))
    assert lr.status_code == 200
    row = next(i for i in lr.json() if i["item_id"] == item)
    assert row["given_away"] is True  # A was giver + Item HANDED_OVER → grey «Отдана»


async def test_given_away_on_from_feed_readd_response(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # The idempotent from-feed RESPONSE must also carry given_away, not just GET /items — else a
    # re-add after the give contradicts the grid (review finding).
    giver = await _user(sm, "+79995550073")
    receiver = await _user(sm, "+79995550074")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r.status_code == 201 and r.json()["given_away"] is False  # not given yet
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    r2 = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r2.status_code == 201
    assert r2.json()["given_away"] is True  # re-add response reflects the completed give


async def test_given_away_false_for_receiver(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # A gives the item to B; B adds it to their wardrobe. B held it → never painted.
    giver = await _user(sm, "+79995550081")
    receiver = await _user(sm, "+79995550082")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(receiver), json={"item_id": item})
    assert r.status_code == 201, r.text
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    lr = await api.get("/wardrobe/items", headers=_auth(receiver))
    assert lr.status_code == 200
    row = next(i for i in lr.json() if i["item_id"] == item)
    assert row["given_away"] is False  # B was receiver, not giver → normal


async def test_given_away_false_for_own(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    # An OWN item has no source Item (item_id None) → can never be a completed give.
    uid = await _user(sm, "+79995550091")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 201
    assert r.json()["given_away"] is False

    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.json()[0]["given_away"] is False


async def test_drawer_colors_without_saved_order(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-99: юзер перекрасил ящик, ни разу не переставляя их — строки настроек ещё нет.
    Заводим её с пустым порядком (клиент читает пустой как «раскладка по умолчанию»)."""
    uid = await _user(sm, "+79995550052")
    r = await api.put(
        "/wardrobe/drawer-colors", headers=_auth(uid), json={"colors": {"FOOTWEAR": "clay"}}
    )
    assert r.status_code == 200 and r.json()["colors"] == {"FOOTWEAR": "clay"}
    assert (await api.get("/wardrobe/drawer-order", headers=_auth(uid))).json()["order"] == []
    # Повторный PUT заменяет словарь целиком (whole-map контракт, как у порядка).
    r2 = await api.put(
        "/wardrobe/drawer-colors", headers=_auth(uid), json={"colors": {"TOPS": "sage"}}
    )
    assert r2.json()["colors"] == {"TOPS": "sage"}


async def test_drawer_colors_isolated_per_user(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Анти-IDOR: расцветки — строго свои (строка настроек ключуется user_id)."""
    a = await _user(sm, "+79995550053")
    b = await _user(sm, "+79995550054")
    await api.put("/wardrobe/drawer-colors", headers=_auth(a), json={"colors": {"TOPS": "sage"}})
    assert (await api.get("/wardrobe/drawer-colors", headers=_auth(b))).json()["colors"] == {}


async def test_items_envelope_counts_d106(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """§4.7: список отдаёт энвелоп с СЕРВЕРНЫМИ счётчиками.

    Проверяем главный инвариант разбивки (D-94): вещь считается ровно один раз — на своей полке,
    если она есть, иначе в группе. Значит Σ by_group + Σ by_category == total, а Σ by_group сам
    по себе меньше total. Именно это ломается молча, когда счётчики считает клиент по странице.
    """
    uid = await _user(sm, "+79995550060")
    tops = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("b.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "BOTTOMS"},
    )
    assert tops.status_code == 201
    cr = await api.post("/wardrobe/categories", headers=_auth(uid), json={"name": "Спорт"})
    cid = cr.json()["id"]
    # Третья вещь уезжает на полку — из группы она обязана ИСЧЕЗНУТЬ, а не задвоиться.
    shelved = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("c.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "custom_category_id": str(cid)},
    )
    assert shelved.status_code == 201

    body = (await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))).json()
    assert body["total"] == 3
    assert body["own_total"] == 3
    assert body["counts"]["by_group"] == {"TOPS": 1, "BOTTOMS": 1}
    assert body["counts"]["by_category"] == {str(cid): 1}
    grouped = sum(body["counts"]["by_group"].values())
    shelf = sum(body["counts"]["by_category"].values())
    assert grouped + shelf == body["total"]
    # Без `limit` курсора нет — прежнее поведение для всех сборок до OTA (D-142).
    assert body["next_cursor"] is None
    # D-142: потолка размера шкафа нет вовсе, поле снято — оставлять число, которое ничего не
    # ограничивает, значило бы врать клиенту.
    assert "max_items" not in body["limits"]


async def test_items_envelope_ungrouped_uses_empty_key(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Вещь без группы едет под ключом "" — клиент сводит его в OTHER тем же collapseToBucket,
    что и null. Без этого ключа безгруппная вещь выпала бы из разбивки, и сумма перестала бы
    сходиться с total."""
    uid = await _user(sm, "+79995550061")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("a.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 201 and r.json()["group_key"] is None
    body = (await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))).json()
    assert body["counts"]["by_group"] == {"": 1}
    assert body["total"] == 1


async def test_wardrobe_has_no_size_cap_anymore(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142 (owner-directed): потолков РАЗМЕРА шкафа больше нет ни на импорт, ни на свои фото.
    Темп держат суточные квоты, размер ответа — пагинация. Раньше здесь стоял кап D-106 на 200
    вещей всего и D-66 на 50 своих; оба сняты, код `wardrobe_full` сервер больше не возвращает.
    """
    uid = await _user(sm, "+79995550062")
    owner = await _user(sm, "+79995550063")
    cat = await _category(sm)
    items = [await _feed_item(sm, mem_storage, owner, cat) for _ in range(4)]

    for item_id in items:
        r = await api.post(
            "/wardrobe/items/from-feed", headers=_auth(uid), json={"item_id": item_id}
        )
        assert r.status_code == 201, r.text
    for _ in range(3):
        own = await api.post(
            "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
        )
        assert own.status_code == 201, own.text

    body = (await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))).json()
    assert body["total"] == 7
    assert body["own_total"] == 3


async def test_idempotent_re_add_survives_a_double_tap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Advisory-лок в `add_feed_item` брался ради снятого потолка. D-142 поднял его ВЫШЕ
    идемпотентной проверки: без лока два одновременных запроса читают «строки нет» и второй падает
    в IntegrityError-500 на партиал-юнике вместо повторного 201."""
    uid = await _user(sm, "+79995550064")
    owner = await _user(sm, "+79995550065")
    cat = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cat)

    first = await api.post("/wardrobe/items/from-feed", headers=_auth(uid), json={"item_id": item})
    again = await api.post("/wardrobe/items/from-feed", headers=_auth(uid), json={"item_id": item})
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]


async def test_deleting_an_account_purges_its_copies_from_other_wardrobes(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142: снимок из «Избранного» — копия ЧУЖОГО фото, лежащая под чужим `user_id`. Прежняя
    зачистка искала строки удаляющегося и такие копии не видела вовсе: фото человека, удалившего
    аккаунт, жило в чужих шкафах бессрочно, вопреки обещанию «файл не живёт дольше своей ссылки».

    Исключение — тот, кто вещь реально ПОЛУЧИЛ: она у него на руках и больше не чужая, гасить ей
    фото значило бы стереть человеку его же гардероб за поступок постороннего."""
    from app.services import account_service

    owner = await _user(sm, "+79995550096")
    saver = await _user(sm, "+79995550097")
    receiver = await _user(sm, "+79995550098")
    cid = await _category(sm)
    saved_item = await _feed_item(sm, mem_storage, owner, cid)
    given_item = await _feed_item(sm, mem_storage, owner, cid)

    kept_by_saver = (
        await api.post(
            "/wardrobe/items/from-feed", headers=_auth(saver), json={"item_id": saved_item}
        )
    ).json()["id"]
    kept_by_receiver = (
        await api.post(
            "/wardrobe/items/from-feed", headers=_auth(receiver), json={"item_id": given_item}
        )
    ).json()["id"]
    await _complete_give(sm, given_item, owner, receiver)

    async with sm() as s:
        row = await s.get(WardrobeItem, kept_by_saver)
        assert row is not None
        purged_key = row.original_photo_key
    assert purged_key in mem_storage.store

    await account_service.delete_account(sm, user_id=owner, storage=mem_storage)

    async with sm() as s:
        gone = await s.get(WardrobeItem, kept_by_saver)
        assert gone is None, "копия чужого фото пережила удаление аккаунта"
        assert await s.get(WardrobeItem, kept_by_receiver) is not None, "у получателя вещь на руках"
    assert purged_key not in mem_storage.store, "файл остался в хранилище без своей ссылки"


async def test_pagination_walks_the_whole_wardrobe_without_gaps(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-142: keyset-курсор обязан обойти шкаф ровно один раз. Наивный кортежный курсор по
    разнонаправленному порядку (`sort_order` ASC, `id` DESC) не падает — он тихо пропускает и
    повторяет вещи в середине скролла, и замечают это как «вещь пропала из шкафа»."""
    uid = await _user(sm, "+79995550091")
    ids = []
    for _ in range(5):
        r = await api.post(
            "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
        )
        assert r.status_code == 201
        ids.append(r.json()["id"])
    # Часть вещей переставлена руками — именно смешанный порядок и ломал наивный курсор.
    order = await api.put("/wardrobe/items-order", headers=_auth(uid), json={"ids": ids[:2]})
    assert order.status_code == 204

    whole = (await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))).json()
    expected = [i["id"] for i in whole["items"]]

    seen: list[int] = []
    cursor = None
    for _ in range(10):  # с запасом; настоящих страниц три
        url = "/wardrobe/items?envelope=1&limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = (await api.get(url, headers=_auth(uid))).json()
        seen.extend(i["id"] for i in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == expected  # ни пропусков, ни повторов, порядок тот же


async def test_page_counters_describe_the_wardrobe_not_the_page(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Счётчики считаются SQL-агрегатом по всему шкафу. Считай их по отданным строкам — и человек
    увидел бы на чипах размер страницы вместо размера шкафа."""
    uid = await _user(sm, "+79995550092")
    for group in ("TOPS", "TOPS", "BOTTOMS"):
        r = await api.post(
            "/wardrobe/items",
            headers=_auth(uid),
            files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
            data={"group_key": group},
        )
        assert r.status_code == 201

    page = (await api.get("/wardrobe/items?envelope=1&limit=1", headers=_auth(uid))).json()
    assert len(page["items"]) == 1  # страница короткая
    assert page["total"] == 3  # а счётчики — про весь шкаф
    assert page["own_total"] == 3
    assert page["counts"]["by_group"] == {"TOPS": 2, "BOTTOMS": 1}
    assert page["next_cursor"] is not None


async def test_unknown_cursor_starts_from_the_beginning(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Курсор приходит от клиента, который мог не обновиться. Ронять ему шкаф из-за устаревшей
    закладки нечем — начинаем сначала."""
    uid = await _user(sm, "+79995550093")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 201
    page = (
        await api.get("/wardrobe/items?envelope=1&limit=5&cursor=999999", headers=_auth(uid))
    ).json()
    assert [i["id"] for i in page["items"]] == [r.json()["id"]]


async def test_get_one_item_is_404_for_a_stranger(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-142: одна вещь по id — там, где клиент раньше искал её в полном списке. Со страницами
    такой поиск находил бы вещь через раз."""
    owner = await _user(sm, "+79995550094")
    stranger = await _user(sm, "+79995550095")
    r = await api.post(
        "/wardrobe/items", headers=_auth(owner), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    mine = await api.get(f"/wardrobe/items/{wid}", headers=_auth(owner))
    assert mine.status_code == 200 and mine.json()["id"] == wid
    assert (await api.get(f"/wardrobe/items/{wid}", headers=_auth(stranger))).status_code == 404
    assert (await api.get("/wardrobe/items/999999", headers=_auth(owner))).status_code == 404


async def test_items_bare_array_without_envelope_flag_d106(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Ремень безопасности окна выката: клиент, который НЕ просил энвелоп, получает ровно тот
    голый массив, что и до D-106.

    Без этого деплой бэка ронял бы экран у всех, кто ещё не получил OTA — а её не получает тот,
    кто просто не открывал приложение. Тест умрёт вместе с флагом, когда таких сборок не останется.
    """
    uid = await _user(sm, "+79995550064")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert r.status_code == 201

    bare = await api.get("/wardrobe/items", headers=_auth(uid))
    assert bare.status_code == 200
    assert isinstance(bare.json(), list)
    assert [i["id"] for i in bare.json()] == [r.json()["id"]]

    wrapped = await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))
    assert isinstance(wrapped.json(), dict)
    # Обе формы несут ОДИН И ТОТ ЖЕ список — иначе окно выката давало бы два разных гардероба.
    assert wrapped.json()["items"] == bare.json()


async def test_banned_user_cannot_drive_bg_removal(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Security review 2026-08-19 (M-7): `POST /wardrobe/items` ставит в очередь self-host
    ONNX-инференс (удаление фона) — дорогую работу на общем воркере. Ручка сидела на
    `CurrentUser`, так что временно забаненный (D-22) продолжал её драйвить, хотя оба входа
    примерки от него уже закрыты. Одно слово в сигнатуре, поэтому регрессия сюда тихая.
    """
    from datetime import UTC, datetime, timedelta

    uid = await _user(sm, "+79995550071")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.banned_until = datetime.now(UTC) + timedelta(days=7)

    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert r.status_code == 403
    assert r.json()["error"] == "account_banned"


async def test_expired_ban_can_upload_again(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Контроль: бан ВРЕМЕННЫЙ. Истёк — доступ вернулся, иначе гейт стал бы вечным."""
    from datetime import UTC, datetime, timedelta

    uid = await _user(sm, "+79995550072")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.banned_until = datetime.now(UTC) - timedelta(days=1)  # уже прошёл

    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert r.status_code == 201, r.text


async def test_banned_user_cannot_import_from_feed(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    """Добор M-7 (гейт security по гардеробу, 2026-09-08): импорт из ленты — тот же платный путь,
    что и своё фото, а гейт бана стоял только на своём. Проверяем не только код ответа, но и что
    ONNX-задача НЕ поставлена: иначе тест пройдёт и на ручке, которая отказывает уже после enqueue.
    """
    from datetime import UTC, datetime, timedelta

    owner = await _user(sm, "+79995550073")
    taker = await _user(sm, "+79995550074")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid)
    async with sm() as s, s.begin():
        u = await s.get(User, taker)
        assert u is not None
        u.banned_until = datetime.now(UTC) + timedelta(days=7)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 403
    assert r.json()["error"] == "account_banned"
    assert bg_enqueued == []


async def test_expired_ban_can_import_from_feed_again(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Контроль к предыдущему: бан временный, истёк — импорт вернулся."""
    from datetime import UTC, datetime, timedelta

    owner = await _user(sm, "+79995550075")
    taker = await _user(sm, "+79995550076")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid)
    async with sm() as s, s.begin():
        u = await s.get(User, taker)
        assert u is not None
        u.banned_until = datetime.now(UTC) - timedelta(days=1)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 201, r.text


async def test_banned_user_cannot_retry_bg_removal(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    """Вторая ручка того же класса: она затем и существует, чтобы поставить вырезку заново.
    Потолок попыток на вещь входа забаненному не закрывал."""
    from datetime import UTC, datetime, timedelta

    uid = await _user(sm, "+79995550077")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.banned_until = datetime.now(UTC) + timedelta(days=7)

    r = await api.post("/wardrobe/items/1/retry-bg-removal", headers=_auth(uid))
    assert r.status_code == 403  # бан бьёт РАНЬШЕ 404 по несуществующей вещи
    assert r.json()["error"] == "account_banned"
    assert bg_enqueued == []


async def test_upload_has_a_daily_ceiling(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch,
    enable_wardrobe: None,
) -> None:
    """Security review 2026-08-19 (H-4): ручку не метрировало НИЧТО.

    Потолки шкафа (50 своих / 200 всего) — про РАЗМЕР, не про темп: DELETE освобождает место
    мгновенно, поэтому цикл «загрузил 8 МБ → удалил» гонял `remove_background` (self-host ONNX)
    без всякой границы. Очередь ARQ одна и общая с `moderate_item`, воркер один, семафор фона — 1,
    так что шторм загрузок останавливал публикацию вещей у ВСЕХ пользователей платформы.
    """
    monkeypatch.setattr(get_settings(), "wardrobe_own_uploads_max_per_day", 2)
    uid = await _user(sm, "+79995550081")

    codes = []
    for _ in range(3):
        r = await api.post(
            "/wardrobe/items",
            headers=_auth(uid),
            files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
            data={"group_key": "TOPS"},
        )
        codes.append(r.status_code)
    assert codes == [201, 201, 429], codes

    # Отказ бюджета не тратит и чужую квоту не трогает — обычный контракт `enforce`.
    other = await _user(sm, "+79995550082")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(other),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert r.status_code == 201, r.text


async def test_feed_import_has_its_own_daily_ceiling(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    enable_wardrobe: None,
) -> None:
    """D-142: у импорта из ленты своя квота. До неё ручку не метрировало вообще ничто, хотя платит
    она столько же, сколько своё фото."""
    monkeypatch.setattr(get_settings(), "wardrobe_feed_adds_max_per_day", 1)
    owner = await _user(sm, "+79995550083")
    taker = await _user(sm, "+79995550084")
    cid = await _category(sm)
    first = await _feed_item(sm, mem_storage, owner, cid)
    second = await _feed_item(sm, mem_storage, owner, cid)

    r1 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": first})
    assert r1.status_code == 201, r1.text
    r2 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": second})
    assert r2.status_code == 429
    assert r2.json()["error"] == "wardrobe_feed_quota_exceeded"


async def test_feed_quota_is_not_spent_on_an_idempotent_re_add(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    enable_wardrobe: None,
) -> None:
    """Повтор той же вещи не создаёт строку и ничего не ставит в очередь — значит и бюджета не
    тратит. Иначе ретрай на таймауте стоил бы человеку места в дневной квоте."""
    monkeypatch.setattr(get_settings(), "wardrobe_feed_adds_max_per_day", 1)
    owner = await _user(sm, "+79995550085")
    taker = await _user(sm, "+79995550086")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid)

    for _ in range(3):
        r = await api.post(
            "/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item}
        )
        assert r.status_code == 201, r.text


async def test_feed_and_own_quotas_do_not_share_a_bucket(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    enable_wardrobe: None,
) -> None:
    """Смысл разделения D-142: упёршись в один источник, человек продолжает пользоваться другим."""
    monkeypatch.setattr(get_settings(), "wardrobe_feed_adds_max_per_day", 1)
    monkeypatch.setattr(get_settings(), "wardrobe_own_uploads_max_per_day", 5)
    owner = await _user(sm, "+79995550087")
    taker = await _user(sm, "+79995550088")
    cid = await _category(sm)
    first = await _feed_item(sm, mem_storage, owner, cid)
    second = await _feed_item(sm, mem_storage, owner, cid)

    assert (
        await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": first})
    ).status_code == 201
    assert (
        await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": second})
    ).status_code == 429

    own = await api.post(
        "/wardrobe/items",
        headers=_auth(taker),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert own.status_code == 201, own.text
