"""SWAP 2.0, волна 1, шаг 3: мерки и дата рождения (`08-wave1-spec.md` §3).

Каждый ответ экрана «Пока примеряю» сохраняется сразу — `PATCH` по присланным полям. Дата — либо
полная (знаки пересчитываются), либо знак без даты. Младше 18 — не сохраняем. Удалить можно сразу.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань")
        s.add(u)
        await s.flush()
        return u.id


async def test_closed_outside_2_0(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990090001")
    r = await api.patch("/users/me/fit", headers=_auth(uid), json={"height_cm": 165})
    assert r.status_code == 404
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["fit"] is None and me["birth"] is None


async def test_fit_saves_each_answer_separately(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990090002")
    h = _auth(uid)
    assert (await api.patch("/users/me/fit", headers=h, json={"figure": "hips"})).status_code == 200
    r = await api.patch("/users/me/fit", headers=h, json={"height_cm": 168})
    assert r.json()["figure"] == "hips"  # прошлый ответ не стёрт
    r = await api.patch(
        "/users/me/fit", headers=h, json={"size_top": "APPAREL_44", "size_bottom": "unknown"}
    )
    assert r.json() == {
        "figure": "hips",
        "height_cm": 168,
        "size_top": "APPAREL_44",
        "size_bottom": "unknown",
        "size_shoe": None,
    }
    me = (await api.get("/users/me", headers=h)).json()
    assert me["fit"]["height_cm"] == 168


@pytest.mark.parametrize(
    "body",
    [{"figure": "m"}, {"height_cm": 300}, {"size_top": "44"}, {"waist": 70}],
)
async def test_fit_rejects_unknown_values(
    api: httpx.AsyncClient, sm: SM, accent_on: None, body: dict[str, object]
) -> None:
    uid = await _user(sm, "+79990090003")
    r = await api.patch("/users/me/fit", headers=_auth(uid), json=body)
    assert r.status_code == 422


async def test_birth_date_sign_and_delete(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990090004")
    h = _auth(uid)
    r = await api.put("/users/me/birth", headers=h, json={"day": 1, "month": 11})
    assert r.status_code == 200 and r.json()["sun_sign"] == "scorpio"
    r = await api.put("/users/me/birth", headers=h, json={"sun_sign": "leo"})
    assert r.json() == {
        "day": None,
        "month": None,
        "year": None,
        "sun_sign": "leo",
        "venus_sign": None,
        "venus_candidates": None,
        "source": "sign",
    }
    assert (await api.delete("/users/me/birth", headers=h)).status_code == 204
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and (u.birth_day, u.sun_sign, u.venus_sign) == (None, None, None)


async def test_under_18_is_not_saved(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990090005")
    r = await api.put(
        "/users/me/birth", headers=_auth(uid), json={"day": 1, "month": 1, "year": 2015}
    )
    assert r.status_code == 422 and r.json()["error"] == "too_young"
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.birth_year is None and u.sun_sign is None


@pytest.mark.parametrize(
    "body",
    [{}, {"day": 1}, {"day": 1, "month": 2, "sun_sign": "leo"}, {"sun_sign": "dragon"}],
)
async def test_birth_needs_date_or_sign(
    api: httpx.AsyncClient, sm: SM, accent_on: None, body: dict[str, object]
) -> None:
    uid = await _user(sm, "+79990090006")
    assert (await api.put("/users/me/birth", headers=_auth(uid), json=body)).status_code == 422
