"""§12.2 (feed-signals.md) — ТРАНСПОРТ визуальных осей в гардероб (волна 1).

Что проверяется и почему именно это:
- эхо клиента на POST /wardrobe/items — НЕДОВЕРЕННЫЙ вход (прецедент category_key): блок обязан
  пройти тот же `parse_visual_attrs`, что валидирует ответы моделей — мусор режется по-осево,
  и никакой мусор не роняет создание вещи (доктрина «клэмп, не 422», §4.1);
- пустой/невалидный блок хранится как NULL, не {} — «оси не заполнились» и «блока не было»
  различает уже запись (прецедент audit_meta модерации);
- импорт из ленты снапшотит `item.moderation_meta['visual_attrs']` тем же движением, что фото
  и заголовок, и тоже через перевалидацию (легаси-meta переживает форматы годами).

Сам парсер и оба нейро-вызова покрыты в test_visual_attrs.py — здесь только дорога до колонки.
"""

from __future__ import annotations

import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider

# Полный валидный блок — тот же «синие широкие джинсы», что в test_visual_attrs.py.
_FULL: dict[str, Any] = {
    "color_primary": "BLUE",
    "color_secondary": "WHITE",
    "print": "CHECK",
    "fit": "LOOSE",
    "length": "LONG",
    "silhouette": "WIDE",
    "material_look": "DENIM",
    "style_tags": ["CASUAL", "MINIMAL"],
    "attrs_confidence": 0.8,
}


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (60, 90, 140)).save(buf, "JPEG")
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


async def _category(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        return c.id


async def _feed_item(
    sm: async_sessionmaker,
    storage: MemoryStorageProvider,
    owner_id: int,
    category_id: int,
    moderation_meta: dict[str, Any] | None,
) -> int:
    key = "items/attrsrc.jpg"
    await storage.put(key, _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=[key],
            title="Платье",
            status=ItemStatus.ACTIVE,
            district="Хамовники",
            moderation_meta=moderation_meta,
        )
        s.add(it)
        await s.flush()
        return it.id


async def _stored_attrs(sm: async_sessionmaker, wardrobe_id: int) -> dict[str, Any] | None:
    async with sm() as s:
        wi = await s.scalar(select(WardrobeItem).where(WardrobeItem.id == wardrobe_id))
        assert wi is not None
        return wi.visual_attrs


async def _post_own(
    api: httpx.AsyncClient, uid: int, visual_attrs: str | None
) -> httpx.Response:
    data: dict[str, str] = {"group_key": "BOTTOMS", "title": "Джинсы"}
    if visual_attrs is not None:
        data["visual_attrs"] = visual_attrs
    return await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data=data,
    )


# ── OWN: эхо детекта ─────────────────────────────────────────────────────────────────────────


async def test_own_echo_is_revalidated_axis_by_axis(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Смесь валидного и мусора: мусор умирает ПО СВОЕЙ оси, соседи выживают, off-list теги
    выпадают, третий тег режется, confidence клэмпится — ровно поведение parse_visual_attrs.
    Клиент мог прислать что угодно; доверять эхо = дать переписать ленте вкус чужими руками."""
    uid = await _user(sm, "+79996660001")
    echoed = {
        **_FULL,
        "print": "NOT_A_PRINT",  # мусорная ось → None, остальные не трогает
        "style_tags": ["CASUAL", "HACK_ME", "CASUAL", "BOLD", "SPORTY"],  # чужое/дубль/третий
        "attrs_confidence": 3.7,  # клэмп в [0..1]
    }
    r = await _post_own(api, uid, json.dumps(echoed))
    assert r.status_code == 201, r.text
    stored = await _stored_attrs(sm, r.json()["id"])
    assert stored is not None
    assert stored["color_primary"] == "BLUE"
    assert stored["print"] is None
    assert stored["style_tags"] == ["CASUAL", "BOLD"]
    assert stored["attrs_confidence"] == 1.0


async def test_own_garbage_json_is_silently_dropped_item_created(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Не-JSON в form-поле — довесок, а не причина 422: вещь создаётся, блок NULL."""
    uid = await _user(sm, "+79996660002")
    r = await _post_own(api, uid, "{not json!!")
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


async def test_own_non_object_json_is_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79996660003")
    r = await _post_own(api, uid, json.dumps(["BLUE", "CHECK"]))
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


async def test_own_deeply_nested_echo_is_dropped_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Ревью 2026-08-28: '['×2000 укладывается в потолок 4096 и на py3.12 (прод-образ) валит
    рекурсивный спуск json-парсера RecursionError'ом, который пролетал мимо `except ValueError`
    и ронял создание вещи 500-кой. Контракт: глубокая вложенность = тот же мусор → NULL, вещь
    создаётся. (Новые интерпретаторы с большим C-стеком роняют тот же вход как ValueError —
    обе дороги обязаны вести в None.)"""
    uid = await _user(sm, "+79996660007")
    r = await _post_own(api, uid, "[" * 2000)
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


def test_decode_visual_attrs_catches_recursion_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Прямая проверка except-ветки: на локальном 3.13 глубина ≤4096 не добивает C-лимит стека,
    поэтому RecursionError прод-интерпретатора имитируется подменой json.loads."""
    from app.api import wardrobe

    def _boom(_raw: str) -> None:
        raise RecursionError

    monkeypatch.setattr(wardrobe.json, "loads", _boom)
    assert wardrobe._decode_visual_attrs('{"color_primary": "BLUE"}') is None


async def test_own_oversize_echo_is_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Потолок строки: настоящий блок ~300 символов, мегабайтный JSON не парсим вовсе."""
    uid = await _user(sm, "+79996660004")
    huge = json.dumps({"color_primary": "BLUE", "junk": "x" * 5000})
    r = await _post_own(api, uid, huge)
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


async def test_own_junk_only_block_stores_null_not_empty_dict(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Все оси мусорные → parse отдаёт {} → пишем NULL: «спросили и не разглядела» и «блока не
    было» — разные события, и различать их обязана запись (прецедент audit_meta)."""
    uid = await _user(sm, "+79996660005")
    r = await _post_own(api, uid, json.dumps({"color_primary": "PAISLEY_RAINBOW", "fit": 7}))
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


async def test_own_without_field_stays_null(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Старый клиент поля не шлёт — поведение ровно как до §12.2."""
    uid = await _user(sm, "+79996660006")
    r = await _post_own(api, uid, None)
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None


# ── FEED_ITEM: снапшот из moderation_meta ────────────────────────────────────────────────────


async def test_feed_import_snapshots_moderation_attrs(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Импорт из ленты забирает блок из item.moderation_meta['visual_attrs'] — тем же движением,
    что фото и заголовок (снимок, независимый от судьбы исходной вещи)."""
    owner = await _user(sm, "+79996660011")
    taker = await _user(sm, "+79996660012")
    cid = await _category(sm)
    item = await _feed_item(
        sm, mem_storage, owner, cid, {"gender": "female", "visual_attrs": _FULL}
    )
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 201, r.text
    stored = await _stored_attrs(sm, r.json()["id"])
    assert stored is not None
    assert stored["color_primary"] == "BLUE"
    assert stored["style_tags"] == ["CASUAL", "MINIMAL"]


async def test_feed_import_revalidates_legacy_meta(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """meta переживает форматы вердиктов годами — легаси-мусор в блоке не протекает в колонку:
    снапшот идёт через тот же parse_visual_attrs, мусорная ось умирает своя, валидная едет."""
    owner = await _user(sm, "+79996660013")
    taker = await _user(sm, "+79996660014")
    cid = await _category(sm)
    item = await _feed_item(
        sm,
        mem_storage,
        owner,
        cid,
        {"visual_attrs": {"color_primary": "BLUE", "length": "EXTRA_GALACTIC"}},
    )
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 201, r.text
    stored = await _stored_attrs(sm, r.json()["id"])
    assert stored is not None
    assert stored["color_primary"] == "BLUE"
    assert stored["length"] is None


async def test_feed_import_without_attrs_stays_null(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Вещь до §12.2 (meta без блока / meta нет вовсе) импортируется как раньше, блок NULL."""
    owner = await _user(sm, "+79996660015")
    taker = await _user(sm, "+79996660016")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid, None)
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 201, r.text
    assert await _stored_attrs(sm, r.json()["id"]) is None
