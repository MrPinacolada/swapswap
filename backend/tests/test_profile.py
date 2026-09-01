"""B-04 profile: partial update (name/bio), avatar upload/replace/delete, exposed fields."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


def _png(color: tuple[int, int, int] = (200, 80, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buf, "PNG")
    return buf.getvalue()


async def test_me_exposes_profile_fields(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994440001")
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200
    body = r.json()
    assert body["bio"] is None
    assert body["avatar_url"] is None
    assert body["deals_done"] == 0
    assert body["rating"] == 5.0  # default for a fresh user


async def test_patch_bio_and_name_partial(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994440002", district="Москва")
    r = await api.patch(
        "/users/me", json={"bio": "  Люблю книги  ", "name": "Аня"}, headers=_auth(uid)
    )
    assert r.status_code == 200
    body = r.json()
    assert body["bio"] == "Люблю книги"  # trimmed
    assert body["name"] == "Аня"
    assert body["district"] == "Москва"  # a name/bio patch must not touch geo
    # "" clears the field
    r2 = await api.patch("/users/me", json={"bio": ""}, headers=_auth(uid))
    assert r2.status_code == 200 and r2.json()["bio"] is None


async def test_patch_bio_too_long_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994440003")
    r = await api.patch("/users/me", json={"bio": "я" * 121}, headers=_auth(uid))
    assert r.status_code == 422


async def test_avatar_upload_presigns_and_stores_key(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994440004")
    r = await api.post(
        "/users/me/avatar", files={"file": ("a.png", _png(), "image/png")}, headers=_auth(uid)
    )
    assert r.status_code == 200
    assert r.json()["avatar_url"] is not None  # presigned, not the raw key
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.avatar_url is not None
        assert u.avatar_url.startswith("avatars/")  # opaque server key, not a client name


async def test_avatar_replace_purges_old_object(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79994440005")
    await api.post(
        "/users/me/avatar", files={"file": ("a.png", _png(), "image/png")}, headers=_auth(uid)
    )
    async with sm() as s:
        first = (await s.get(User, uid)).avatar_url  # type: ignore[union-attr]
    await api.post(
        "/users/me/avatar",
        files={"file": ("b.png", _png((10, 20, 30)), "image/png")},
        headers=_auth(uid),
    )
    async with sm() as s:
        second = (await s.get(User, uid)).avatar_url  # type: ignore[union-attr]
    assert first != second
    assert first not in mem_storage.store  # replaced object purged (legal minimization)
    assert second in mem_storage.store


async def test_avatar_delete_removes_object(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79994440006")
    await api.post(
        "/users/me/avatar", files={"file": ("a.png", _png(), "image/png")}, headers=_auth(uid)
    )
    async with sm() as s:
        key = (await s.get(User, uid)).avatar_url  # type: ignore[union-attr]
    r = await api.delete("/users/me/avatar", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["avatar_url"] is None
    assert key not in mem_storage.store


async def test_avatar_rejects_non_image(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994440007")
    r = await api.post(
        "/users/me/avatar",
        files={"file": ("x.png", b"not-an-image", "image/png")},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "invalid_image"


async def test_account_deletion_purges_avatar_and_bio(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79994440008")
    await api.patch("/users/me", json={"bio": "о себе"}, headers=_auth(uid))
    await api.post(
        "/users/me/avatar", files={"file": ("a.png", _png(), "image/png")}, headers=_auth(uid)
    )
    async with sm() as s:
        key = (await s.get(User, uid)).avatar_url  # type: ignore[union-attr]
    r = await api.delete("/users/me", headers=_auth(uid))
    assert r.status_code == 204
    assert key not in mem_storage.store  # S3 object physically purged (legal req 12)
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.avatar_url is None and u.bio is None


async def test_me_reports_whether_worn_filter_is_supported(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Тумблер «Показывать и вещи с историей» осмыслен ровно там, где сервер честно держит FAIR
    вне ленты. В колоде (feed-deck-spec §4) `include_worn` принимается и игнорируется, а при
    `feed_fair_blend_min = 0` гейта нет вовсе — в обоих случаях мобилка убирает мёртвую ручку.

    Настройки правим МУТАЦИЕЙ синглтона `get_settings()` (приём conftest'а и test_feed_deck), а не
    `cache_clear()` — он стёр бы оверрайды соседних тестов вместе со своим."""
    uid = await _user(sm, "+79994440009")
    s = get_settings()

    monkeypatch.setattr(s, "feed_deck_enabled", False)
    monkeypatch.setattr(s, "feed_fair_blend_min", 12)
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200
    assert r.json()["feed_worn_filter_supported"] is True

    # Флип флага виден уже на СЛЕДУЮЩЕМ запросе: значение читается живым get_settings(), а не
    # снимком уровня модуля, — иначе владелец включил бы колоду, а тумблер висел бы до деплоя.
    monkeypatch.setattr(s, "feed_deck_enabled", True)
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.json()["feed_worn_filter_supported"] is False

    # Второй способ обезоружить тумблер — выключенный FAIR-гейт в самой legacy-ветке.
    monkeypatch.setattr(s, "feed_deck_enabled", False)
    monkeypatch.setattr(s, "feed_fair_blend_min", 0)
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.json()["feed_worn_filter_supported"] is False
