"""#41 public participant profile — GET /users/{id}/public + /users/{id}/items.

Properties: strict whitelist (no phone/bio/city/geo/consent), only ACTIVE items, anti-enumeration
404 for hidden (opt-out) AND non-existent ids, deleted-account tombstone, and the public_hidden
opt-out toggle via PATCH /users/me actually hiding the profile from other viewers.
B-83: плюс «уже в моём гардеробе» на карточках этого профиля — строка «В гардероб» в шторке.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemSize, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.storage import MemoryStorageProvider


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _viewer(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79991110000", district="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _owner_with_items(
    sm: async_sessionmaker[AsyncSession],
    *,
    phone: str,
    active: int = 2,
    hidden: bool = False,
    deleted: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone, name="Лена", bio="секрет о себе", city="Москва", district="Хамовники",
            lat=55.7, lon=37.6, public_hidden=hidden,
        )
        if deleted:  # D-33 soft-delete already nulls name/avatar in the DB
            u.deleted_at = datetime.now(UTC)
            u.name = None
            u.avatar_url = None
        s.add(u)
        await s.flush()
        c = Category(key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        for i in range(active):
            s.add(Item(owner_id=u.id, category_id=c.id, photos=["a.jpg"], title=f"Вещь {i}",
                       status=ItemStatus.ACTIVE, price_points=9, district="Хамовники",
                       size=ItemSize.APPAREL_46, photo_blurhashes=["LEHV6nWB2yk8"]))
        # a non-ACTIVE item that must NOT surface in the public list
        s.add(Item(owner_id=u.id, category_id=c.id, photos=["b.jpg"], title="Черновик",
                   status=ItemStatus.PENDING, district="Хамовники"))
        return u.id


async def test_public_profile_whitelist(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220001", active=2)
    r = await api.get(f"/users/{owner}/public", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == owner and body["name"] == "Лена"
    assert body["deal_count"] == 0 and body["is_deleted"] is False
    assert body["items_count"] == 2  # only ACTIVE counted
    # 152-ФЗ minimisation — none of these may ever cross the wire on a public profile
    leaks = ("phone", "bio", "city", "district", "lat", "lon", "tryon_consent", "public_hidden")
    for leaked in leaks:
        assert leaked not in body, f"{leaked} leaked into the public profile"


async def test_public_items_only_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220002", active=3)
    r = await api.get(f"/users/{owner}/items", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    items = r.json()
    assert len(items) == 3  # the PENDING draft is excluded
    assert all("distance_bucket" in it and "rejected_reason" not in it for it in items)
    # B-80: размер (D-52) отдаётся и здесь. Поле в `FeedItemRead` было с самого начала, а ручка
    # профиля его просто не заполняла — и в шторке вещи из чужого профиля размера не было, хотя на
    # карточке ленты он есть. Одна и та же карточка обязана нести одно и то же.
    assert all(it["size"] == "APPAREL_46" for it in items)
    # D-64: блёрхеш-плейсхолдеры — тот же класс промаха, что `size` выше. Редизайн карточки
    # (B-88) рисует размытую заглушку ИЗ ЭТОГО ПОЛЯ, а `FeedCard` живёт ровно в этом гриде;
    # ручка его не заполняла, дефолт `None` — и на проде был бы серый прямоугольник.
    assert all(it["photo_blurhashes"] == ["LEHV6nWB2yk8"] for it in items)


async def test_hidden_profile_is_404_both_endpoints(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220003", hidden=True)
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 404
    assert (await api.get(f"/users/{owner}/items", headers=_auth(viewer))).status_code == 404


async def test_nonexistent_profile_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    assert (await api.get("/users/999999/public", headers=_auth(viewer))).status_code == 404


async def test_deleted_profile_tombstone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220004", deleted=True, active=0)
    r = await api.get(f"/users/{owner}/public", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_deleted"] is True and body["name"] is None and body["avatar_url"] is None


async def test_optout_toggle_hides_profile(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220005")
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 200
    patch = await api.patch("/users/me", json={"public_hidden": True}, headers=_auth(owner))
    assert patch.status_code == 200 and patch.json()["public_hidden"] is True
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 404


# --- B-83: «уже в гардеробе» на карточках чужого профиля ---------------------------------------


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мастер-флаг гардероба (D-66) выключен по умолчанию."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _second_viewer(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79991110001", district="Москва")
        s.add(u)
        await s.flush()
        return u.id


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (140, 120, 100)).save(buf, "JPEG")
    return buf.getvalue()


async def _owner_with_real_photos(
    sm: async_sessionmaker[AsyncSession],
    storage: MemoryStorageProvider,
    *,
    phone: str,
    count: int = 2,
) -> tuple[int, list[int]]:
    """Владелец + `count` ACTIVE-вещей с НАСТОЯЩИМИ кадрами в хранилище: без них снимок в
    гардероб («from-feed») не сделать — ручка читает и пережимает исходное фото."""
    ids: list[int] = []
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Лена", city="Москва", district="Хамовники")
        s.add(u)
        await s.flush()
        c = Category(key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        for i in range(count):
            key = f"items/profile-{phone}-{i}.jpg"
            await storage.put(key, _jpeg(), "image/jpeg")
            it = Item(
                owner_id=u.id, category_id=c.id, photos=[key], title=f"Вещь {i}",
                status=ItemStatus.ACTIVE, price_points=9, district="Хамовники",
                size=ItemSize.APPAREL_46,
            )
            s.add(it)
            await s.flush()
            ids.append(it.id)
        return u.id, ids


async def test_profile_items_know_they_are_already_in_my_wardrobe(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """B-83 (owner 2026-08-29): «нет возможности добавить в гардероб как из избранного».

    Кнопку добавили — значит шторке нужен тот же серверный факт, что и шторке избранного (B-80).
    Без него «уже добавлено» снова жило бы локальным стейтом и умирало вместе со шторкой: закрыл,
    открыл ту же вещь — и добавить предлагается второй раз.
    """
    viewer = await _viewer(sm)
    owner, items = await _owner_with_real_photos(sm, mem_storage, phone="+79992230001")
    saved, untouched = items

    before = {
        it["id"]: it["in_wardrobe"]
        for it in (await api.get(f"/users/{owner}/items", headers=_auth(viewer))).json()
    }
    assert before == {saved: False, untouched: False}

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(viewer), json={"item_id": saved})
    assert r.status_code == 201, r.text

    after = {
        it["id"]: it["in_wardrobe"]
        for it in (await api.get(f"/users/{owner}/items", headers=_auth(viewer))).json()
    }
    assert after[saved] is True, "вещь в гардеробе, а шторка снова предложит её добавить"
    assert after[untouched] is False, (
        "флаг протёк на соседнюю вещь — кнопка исчезнет там, где нужна"
    )

    # Чужой гардероб на мой ответ не влияет: флаг про СМОТРЯЩЕГО, а не про вещь.
    other = await _second_viewer(sm)
    mine_only = {
        it["id"]: it["in_wardrobe"]
        for it in (await api.get(f"/users/{owner}/items", headers=_auth(other))).json()
    }
    assert mine_only == {saved: False, untouched: False}


async def test_profile_asks_the_wardrobe_once_per_page(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Один запрос на страницу, а не подзапрос на карточку.

    Проверяется прямо — перехватом SQL, — потому что косвенно («поле правильное») пер-элементный
    вариант выглядит так же и тихо превращает страницу профиля в N обращений к `wardrobe_items`.
    """
    viewer = await _viewer(sm)
    owner, _ = await _owner_with_real_photos(sm, mem_storage, phone="+79992230002", count=4)

    statements: list[str] = []

    def _spy(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        statements.append(statement)

    engine = sm.kw["bind"]
    event.listen(engine.sync_engine, "before_cursor_execute", _spy)
    try:
        r = await api.get(f"/users/{owner}/items", headers=_auth(viewer))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _spy)

    assert r.status_code == 200, r.text
    assert len(r.json()) == 4
    assert statements, "перехватчик не поймал ни одного запроса — тест ничего не проверил"
    assert len([q for q in statements if "wardrobe_items" in q]) == 1


async def test_profile_does_not_count_the_wardrobe_when_the_flag_is_off(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Выключенный `WARDROBE_ENABLED` — не «нет», а «не считали» (`null`).

    Роутер `/wardrobe/*` в этом режиме отвечает 404 целиком, строки на клиенте нет, и врать ей
    «не добавлено» не за чем: `False` — это утверждение о факте, которого мы не проверяли.
    """
    viewer = await _viewer(sm)
    owner, _ = await _owner_with_real_photos(sm, mem_storage, phone="+79992230003")

    statements: list[str] = []

    def _spy(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        statements.append(statement)

    engine = sm.kw["bind"]
    event.listen(engine.sync_engine, "before_cursor_execute", _spy)
    try:
        r = await api.get(f"/users/{owner}/items", headers=_auth(viewer))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _spy)

    assert r.status_code == 200, r.text
    assert all(it["in_wardrobe"] is None for it in r.json())
    assert not [q for q in statements if "wardrobe_items" in q]


# --- B-85: вещи удалённого участника ------------------------------------------------------------


async def test_deleted_owner_stops_giving_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85: под надгробием «Участник удалён» не должно висеть сетки кликабельных карточек.

    Ручка фильтровала только по `owner_id` + `status == ACTIVE` и про `deleted_at` не знала. Забрать
    такую вещь невозможно в принципе: владелец больше не войдёт (403 в `deps`), принять заявку
    некому — заявитель просто досидел бы до таймаута, держа резерв цены (D-97). Сам профиль при
    этом остаётся надгробием (D-33), 404 здесь был бы регрессией.

    ACTIVE-вещи в фикстуре — не выдумка ради теста: `delete_account` закрывает открытые вещи
    (BA-gap-фикс D-45), но это разовая подчистка в момент удаления, а не инвариант — мимо неё
    проходят и строки, удалённые до той правки, и `moderator_restore_item` (D-103) после удаления.
    """
    viewer = await _viewer(sm)
    ghost = await _owner_with_items(sm, phone="+79992240001", deleted=True, active=3)

    items = await api.get(f"/users/{ghost}/items", headers=_auth(viewer))
    assert items.status_code == 200, items.text
    assert items.json() == []

    profile = await api.get(f"/users/{ghost}/public", headers=_auth(viewer))
    assert profile.status_code == 200, profile.text
    body = profile.json()
    # Надгробие на месте, но без числа вещей: «3 вещи» над пустой сеткой — та же ложь, что и сетка.
    assert body["is_deleted"] is True and body["items_count"] == 0


async def test_live_owner_still_gives_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85, обратная сторона: живой участник отдаёт вещи ровно как раньше — фильтр по `deleted_at`
    не должен зацепить никого лишнего."""
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992240002", active=3)

    items = await api.get(f"/users/{owner}/items", headers=_auth(viewer))
    assert items.status_code == 200, items.text
    assert len(items.json()) == 3  # PENDING-черновик по-прежнему вне списка

    profile = await api.get(f"/users/{owner}/public", headers=_auth(viewer))
    assert profile.json()["items_count"] == 3
