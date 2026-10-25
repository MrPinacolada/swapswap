"""D-66: wardrobe CRUD API — add own (multipart) / from-feed (idempotent, snapshot), toggle bg &
mini-tag, delete, retry-only-when-FAILED, and the WARDROBE_ENABLED feature gate."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem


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
        c = Category(key=key, name=name, group_key=group)
        s.add(c)
        await s.flush()
        return c.id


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


# --- B-77 этап 2: дефолтное утепление в местах записи --------------------------------------------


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


async def test_drawer_order_d95(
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


async def test_wardrobe_routes_404_when_disabled(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79995550061")
    # no enable_wardrobe fixture → WARDROBE_ENABLED default False → the whole feature is invisible
    assert (await api.get("/wardrobe/items", headers=_auth(uid))).status_code == 404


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
    # Часть вещей переставлена руками — именно смешанный порядок и ломал наивный курсор. Ручку
    # перестановки 1.x сняли 25.10, а `sort_order` у старых шкафов остался: ставим его напрямую.
    async with sm() as s, s.begin():
        for pos, wid in enumerate(ids[:2]):
            await s.execute(
                update(WardrobeItem).where(WardrobeItem.id == wid).values(sort_order=pos)
            )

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


