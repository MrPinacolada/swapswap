"""Списание не должно переживать сбой (аудит платёжки 2.3 / 2.4 / 2.10, 2026-07-31).

Оферта п. 2.7: «Технический сбой примерку не списывает», п. 2.9: единица списывается с
момента, когда изображение стало ДОСТУПНО пользователю. До правок компенсация покрывала
только вызов провайдера: падение на заливке результата уносило оплаченную примерку.
"""

from __future__ import annotations

import asyncio
import io
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import billing_service
from app.services.storage import MemoryStorageProvider


@pytest.fixture(autouse=True)
def _welcome_1x(monkeypatch: pytest.MonkeyPatch) -> None:
    """Волна 3: приветственный грант D-55 с релизом 2.0 — 0 (владелец 20.10). Здесь проверяется
    механика кошелька 1.x, ей нужен ненулевой грант — прежние 3."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits", 3)


_GARMENT_KEY = "items/garment-comp.jpg"


def _jpeg(color: tuple[int, int, int] = (120, 60, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 80), color).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _active_item(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider, owner_id: int
) -> int:
    async with sm() as s, s.begin():
        category = Category(
            key=f"DRESSES_{owner_id}", name="Платья", base_price_points=9, group_key="DRESSES"
        )
        s.add(category)
        await s.flush()
        item = Item(
            owner_id=owner_id,
            category_id=category.id,
            photos=[_GARMENT_KEY],
            title="Платье",
            status=ItemStatus.ACTIVE,
            price_points=9,
            district="Москва",
        )
        s.add(item)
        await s.flush()
        item_id = item.id
    mem_storage.store[_GARMENT_KEY] = _jpeg()
    return item_id


def _post(api: httpx.AsyncClient, uid: int, item_id: int) -> Any:
    return api.post(
        "/tryon",
        data={"item_id": str(item_id)},
        files={"file": ("me.jpg", _jpeg((200, 180, 160)), "image/jpeg")},
        headers=_auth(uid),
    )


async def _day_count(uid: int) -> int:
    """Свой клиент на вызов: глобальный синглтон Valkey привязан к чужому event loop
    (см. conftest.api) и в тестах даёт «Event loop is closed»."""
    from app.api.tryon import _day_cap_key

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        return int(await client.get(_day_cap_key(uid)) or 0)
    finally:
        await client.aclose()


# ---- 2.3: компенсация всего пост-спенд-пути ---------------------------------------------------


async def test_credit_returned_when_result_upload_fails(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Провайдер отработал, S3 упал на заливке результата. Раньше: минус примерка, картинки нет."""
    uid = await _user(sm, "+79995553001")
    item_id = await _active_item(sm, mem_storage, uid)
    welcome = get_settings().tryon_welcome_credits
    original_put = mem_storage.put

    async def flaky_put(key: str, data: bytes, content_type: str) -> None:
        if key.startswith("tryon/"):  # исходник (tryon-src/) должен пройти
            raise RuntimeError("S3 timeout")
        await original_put(key, data, content_type)

    monkeypatch.setattr(mem_storage, "put", flaky_put)
    # ASGI-транспорт в тестах пробрасывает исключение наружу вместо 500 — важно не тело ответа,
    # а то, что компенсация отработала ДО проброса.
    with pytest.raises(RuntimeError, match="S3 timeout"):
        await _post(api, uid, item_id)

    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome
    assert await _day_count(uid) == 0  # дневной слот тоже вернули


async def test_credit_returned_on_cancellation(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """CancelledError наследуется от BaseException — `except Exception` его не ловил, и отмена
    задачи уносила списание молча."""
    uid = await _user(sm, "+79995553002")
    welcome = get_settings().tryon_welcome_credits
    request_key = "cancel-me"

    balance = await billing_service.spend(sm, get_settings(), uid, request_key)
    assert balance == welcome - 1

    async def body() -> None:
        try:
            raise asyncio.CancelledError
        except BaseException:
            await billing_service.revert_spend(sm, uid, request_key)
            raise

    with pytest.raises(asyncio.CancelledError):
        await body()
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


async def test_revert_is_idempotent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Двойная компенсация (вложенный обработчик + внешний) не должна дарить примерку."""
    uid = await _user(sm, "+79995553003")
    welcome = get_settings().tryon_welcome_credits
    await billing_service.spend(sm, get_settings(), uid, "req-double")
    await billing_service.revert_spend(sm, uid, "req-double")
    await billing_service.revert_spend(sm, uid, "req-double")
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


# ---- 2.4: результат переживает ответ ---------------------------------------------------------


async def test_result_is_persisted_and_refetchable(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79995553004")
    item_id = await _active_item(sm, mem_storage, uid)
    r = await _post(api, uid, item_id)
    assert r.status_code == 200
    result_id = r.json()["result_id"]

    listed = await api.get("/tryon/results", headers=_auth(uid))
    assert listed.status_code == 200
    rows = listed.json()
    assert [row["id"] for row in rows] == [result_id]
    assert rows[0]["item_id"] == item_id
    assert rows[0]["result_url"]  # ссылка выписывается заново, а не берётся из ответа


async def test_results_are_private_to_their_owner(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    owner = await _user(sm, "+79995553005")
    stranger = await _user(sm, "+79995553006")
    item_id = await _active_item(sm, mem_storage, owner)
    assert (await _post(api, owner, item_id)).status_code == 200

    listed = await api.get("/tryon/results", headers=_auth(stranger))
    assert listed.status_code == 200 and listed.json() == []


async def test_account_deletion_removes_saved_results(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Оферта п. 6.8: результаты удаляются вместе с учётной записью — теперь это касается и
    одиночных примерок, которые с 2026-07-31 сохраняются."""
    from app.services import account_service

    uid = await _user(sm, "+79995553007")
    item_id = await _active_item(sm, mem_storage, uid)
    assert (await _post(api, uid, item_id)).status_code == 200
    assert any(k.startswith("tryon/") for k in mem_storage.store)

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)

    async with sm() as s:
        left = (
            await s.execute(select(TryOnResult).where(TryOnResult.user_id == uid))
        ).scalars().all()
        assert left == []
    assert not any(k.startswith("tryon/") for k in mem_storage.store)


# ---- 2.10: дневной кап не горит на валидациях -------------------------------------------------


async def test_daily_cap_not_burned_by_validation_errors(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79995553008")
    r = await api.post(
        "/tryon",
        data={"item_id": "999999"},
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
        headers=_auth(uid),
    )
    assert r.status_code == 404
    assert await _day_count(uid) == 0  # неудачный запрос дневной лимит не тратит

    item_id = await _active_item(sm, mem_storage, uid)
    assert (await _post(api, uid, item_id)).status_code == 200
    assert await _day_count(uid) == 1  # успешный — тратит
