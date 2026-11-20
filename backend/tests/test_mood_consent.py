"""Мудборд v4, шаг 6 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, D-197): согласие.

Галка ПД входа пишет одной строкой журнала и трансграничную передачу, и «Примерку на моём фото», и
«Моё фото в мудбордах» (`mf-3`, получатель OpenAI). Экран «Мы обновили приложение» после бампа
версии даёт то же, но явного прежнего «без моего фото» не перебивает; форма 0.1.x новые цели не
трогает и переносит текущие флаги в журнал. Отзыв «Моё фото в мудбордах» удаляет её фото мудбордов.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.new_accent import StyleProfile
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services.mood import consts as mood_consts
from app.services.storage import MemoryStorageProvider
from app.workers.mood import BODY_USED

SM = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _skip_sms(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.auth as auth_api

    async def _ok(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(auth_api.SmsService, "verify_code", _ok)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _verify(api: httpx.AsyncClient, phone: str) -> httpx.Response:
    consent = {
        "version": get_settings().consent_version,
        "pd": True,
        "terms": True,
        "platform": "android",
    }
    return await api.post("/auth/verify", json={"phone": phone, "code": "1234", "consent": consent})


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    values: dict[str, Any] = {
        "consent_given_at": datetime.now(UTC),
        "consent_version": "1.0",  # согласилась до бампа
        "trans_border_consent": True,
        "geo_consent": True,
    }
    values.update(kw)
    async with sm() as s, s.begin():
        u = User(phone=phone, **values)
        s.add(u)
        await s.flush()
        return u.id


async def _journal(sm: SM, uid: int) -> list[UserConsent]:
    async with sm() as s:
        q = select(UserConsent).where(UserConsent.user_id == uid).order_by(UserConsent.id)
        return list((await s.scalars(q)).all())


async def _fresh(sm: SM, uid: int) -> User:
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        return u


def _regate(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "version": get_settings().consent_version,
        "phone_pd": True,
        "geo_pd": True,
        "trans_border": True,
        "age18": True,
        "tos": True,
        "platform": "ios",
    }
    body.update(over)
    return body


async def test_entry_box_grants_three_purposes_in_one_row(api: httpx.AsyncClient, sm: SM) -> None:
    r = await _verify(api, "+79990197001")
    assert r.status_code == 200 and r.json()["consent_required"] is False
    async with sm() as s:
        uid = await s.scalar(select(User.id).where(User.phone == "+79990197001"))
    assert uid is not None
    rows = await _journal(sm, uid)
    assert len(rows) == 1
    row = rows[0]
    assert (row.trans_border, row.tryon, row.mood_face) == (True, True, True)
    assert row.mood_face_v == mood_consts.FACE_CONSENT_V == "mf-3"
    u = await _fresh(sm, uid)
    assert u.trans_border_consent and u.tryon_consent and u.mood_face_consent is True


async def test_demo_login_gets_no_photo_purpose(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "demo_login_phone", "+79990197002")
    r = await _verify(api, "+79990197002")
    assert r.status_code == 200
    async with sm() as s:
        u = await s.scalar(select(User).where(User.phone == "+79990197002"))
    assert u is not None and u.mood_face_consent is None
    (row,) = await _journal(sm, u.id)
    assert row.mood_face is False and row.mood_face_v is None


async def test_bump_sends_old_users_to_the_gate_once(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990197003")
    me = await api.get("/users/me", headers=_auth(uid))
    assert me.json()["consent_required"] is True
    r = await api.post(
        "/users/me/consent", json=_regate(tryon=True, mood_face=True), headers=_auth(uid)
    )
    assert r.status_code == 200 and r.json()["consent_required"] is False
    u = await _fresh(sm, uid)
    assert u.tryon_consent and u.mood_face_consent is True
    (row,) = await _journal(sm, uid)
    assert (row.tryon, row.mood_face, row.mood_face_v) == (True, True, "mf-3")


async def test_gate_keeps_an_earlier_no_to_photos(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990197004", mood_face_consent=False)
    r = await api.post(
        "/users/me/consent", json=_regate(tryon=True, mood_face=True), headers=_auth(uid)
    )
    assert r.status_code == 200
    assert (await _fresh(sm, uid)).mood_face_consent is False
    (row,) = await _journal(sm, uid)
    assert row.mood_face is False and row.mood_face_v is None


async def test_old_form_carries_current_purposes_forward(api: httpx.AsyncClient, sm: SM) -> None:
    """Форма 0.1.x новых полей не шлёт: цели не меняются, а журнал не «отзывает» их молча."""
    uid = await _user(
        sm, "+79990197005", tryon_consent=True, telegram_consent=True, mood_face_consent=True
    )
    r = await api.post("/users/me/consent", json=_regate(), headers=_auth(uid))
    assert r.status_code == 200
    u = await _fresh(sm, uid)
    assert u.tryon_consent and u.telegram_consent and u.mood_face_consent is True
    (row,) = await _journal(sm, uid)
    assert (row.tryon, row.telegram, row.mood_face) == (True, True, True)
    assert row.mood_face_v is None  # цель не выдавалась этой строкой


async def test_revoke_deletes_her_moodboard_photos(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(
        sm,
        "+79990197006",
        consent_version=get_settings().consent_version,
        mood_face_consent=True,
    )
    keys = {s: f"mood4/{uid}/{s}-abc.jpg" for s in ("face1", "face2", "body")}
    for k in keys.values():
        await mem_storage.put(k, b"x", "image/jpeg")
    async with sm() as s, s.begin():
        s.add(StyleProfile(user_id=uid, mood_photos={**keys, BODY_USED: keys["body"]}))

    r = await api.delete("/users/me/consents/mood_face", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["mood_face"] is False

    for k in keys.values():
        with pytest.raises(Exception):  # noqa: B017 — объекта нет, тип ошибки у хранилищ разный
            await mem_storage.get(k)
    async with sm() as s:
        photos = await s.scalar(select(StyleProfile.mood_photos).where(StyleProfile.user_id == uid))
    # Отметка о фото для примерки остаётся: та копия живёт по цели примерки.
    assert photos == {BODY_USED: keys["body"]}
    state = await api.get("/style/v4", headers=_auth(uid))
    assert state.status_code == 200 and state.json()["photos"] == {}


async def test_style_screen_no_photo_also_deletes(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Прежний экран «Нарисовать без моего фото» (уходит на шаге 7) удаляет так же."""
    uid = await _user(
        sm,
        "+79990197007",
        consent_version=get_settings().consent_version,
        mood_face_consent=True,
    )
    key = f"mood4/{uid}/face1-abc.jpg"
    await mem_storage.put(key, b"x", "image/jpeg")
    async with sm() as s, s.begin():
        s.add(StyleProfile(user_id=uid, mood_photos={"face1": key}))
    r = await api.post(
        "/users/me/mood-face-consent",
        json={"granted": False, "platform": "ios"},
        headers=_auth(uid),
    )
    assert r.status_code == 200
    with pytest.raises(Exception):  # noqa: B017
        await mem_storage.get(key)
    async with sm() as s:
        assert (
            await s.scalar(select(StyleProfile.mood_photos).where(StyleProfile.user_id == uid))
            is None
        )


async def test_gate_keeps_an_entry3_no_to_tryon(api: httpx.AsyncClient, sm: SM) -> None:
    """Вход 3 спрашивал примерку на своём фото отдельной отметкой: снятая — её «нет»."""
    uid = await _user(sm, "+79990197008", onboarding_state={"flow": 3, "step": "done"})
    r = await api.post(
        "/users/me/consent", json=_regate(tryon=True, mood_face=True), headers=_auth(uid)
    )
    assert r.status_code == 200
    u = await _fresh(sm, uid)
    assert u.tryon_consent is False and u.mood_face_consent is True
    (row,) = await _journal(sm, uid)
    assert row.tryon is False
