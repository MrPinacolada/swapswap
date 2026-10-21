"""SWAP 2.0, волна 3, шаг 1 (`14-wave3-spec.md`): одно правило Солнца, Венера на границе, дата
целиком с нейтральным отказом по возрасту."""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.user import User
from app.services import fit_service, stars
from app.services.autopost import zodiac

SM = async_sessionmaker[AsyncSession]
TODAY = date(2026, 10, 20)
#: Граница Венеры: 30.05.1990 она переходила из Овна в Тельца.
BOUNDARY = (30, 5, 1990)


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


def test_sun_is_the_same_with_and_without_year_on_every_boundary() -> None:
    """Одно правило Солнца: в день смены знака приложение, канал и строка на телефоне не
    расходятся (раньше с годом считала эфемерида)."""
    edges: list[tuple[int, int]] = []
    for p in zodiac.PROFILES.signs:
        edges.extend((p.starts, p.ends))
    for year in range(1950, 2021):
        for m, d in edges:
            for shift in (-1, 0, 1):
                day = date(2000, m, d) + timedelta(days=shift)
                if (day.month, day.day) == (2, 29) and year % 4:
                    continue
                with_year = stars.signs(day.day, day.month, year).sun
                assert with_year == stars.signs(day.day, day.month, None).sun


def test_client_table_matches_the_server_calendar() -> None:
    """Живая строка на Z1 считается по `mobile/src/lib/zodiac.ts`: границы те же, что у сервера."""
    ts = Path(__file__).resolve().parents[2] / "mobile/src/lib/zodiac.ts"
    if not ts.exists():
        pytest.skip("mobile/ рядом нет")
    rows = re.findall(
        r"key: '(\w+)'.*?starts: \[(\d+), (\d+)\], ends: \[(\d+), (\d+)\]", ts.read_text()
    )
    client = {k: ((int(a), int(b)), (int(c), int(e))) for k, a, b, c, e in rows}
    server = {p.key: (p.starts, p.ends) for p in zodiac.PROFILES.signs}
    assert client == server


def test_venus_boundary_gives_two_candidates() -> None:
    s = stars.signs(*BOUNDARY)
    assert s.sun == "gemini" and s.venus is None
    assert s.venus_candidates == ("aries", "taurus")
    assert stars.signs(15, 6, 1990).venus_candidates is None


def test_venus_choice_survives_the_same_date_only() -> None:
    u = User(phone="+7")
    fit_service.set_birth(u, day=BOUNDARY[0], month=BOUNDARY[1], year=BOUNDARY[2], today=TODAY)
    assert u.venus_sign is None
    u.venus_sign = "taurus"  # выбрала на Z1″
    fit_service.set_birth(u, day=BOUNDARY[0], month=BOUNDARY[1], year=BOUNDARY[2], today=TODAY)
    assert u.venus_sign == "taurus"
    fit_service.set_birth(u, day=15, month=6, year=1990, today=TODAY)
    assert u.venus_sign == "taurus"  # однозначная Венера той даты
    fit_service.set_birth(u, day=BOUNDARY[0], month=BOUNDARY[1], year=BOUNDARY[2], today=TODAY)
    assert u.venus_sign is None  # другая дата — выбор не переносится


def test_february_29() -> None:
    u = User(phone="+7")
    fit_service.set_birth(u, day=29, month=2, year=None, today=TODAY)
    assert u.sun_sign == "pisces"
    with pytest.raises(AppError) as exc:
        fit_service.set_birth(u, day=29, month=2, year=1990, today=TODAY)
    assert exc.value.error == "bad_birth_date" and "29 февраля" in exc.value.message
    fit_service.set_birth(u, day=29, month=2, year=1992, today=TODAY)
    assert (u.sun_sign, u.birth_year) == ("pisces", 1992)


async def test_boundary_choice_over_api(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990093001")
    h = _auth(uid)
    day, month, year = BOUNDARY
    r = await api.put("/users/me/birth", headers=h, json={"day": day, "month": month, "year": year})
    body = r.json()
    assert (body["venus_sign"], body["venus_candidates"], body["source"]) == (
        None,
        ["aries", "taurus"],
        "date",
    )
    bad = await api.put("/stars/venus", headers=h, json={"sign": "leo"})
    assert bad.status_code == 422 and bad.json()["error"] == "venus_not_candidate"
    ok = await api.put("/stars/venus", headers=h, json={"sign": "taurus"})
    assert ok.status_code == 200
    assert (ok.json()["venus_sign"], ok.json()["venus_candidates"]) == ("taurus", None)
    me = (await api.get("/users/me", headers=h)).json()
    assert me["birth"]["venus_sign"] == "taurus"


async def test_no_boundary_nothing_to_choose(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990093002")
    h = _auth(uid)
    await api.put("/users/me/birth", headers=h, json={"day": 15, "month": 6, "year": 1990})
    r = await api.put("/stars/venus", headers=h, json={"sign": "taurus"})
    assert r.status_code == 422  # Венера однозначна, выбирать нечего
    await api.put("/users/me/birth", headers=h, json={"sun_sign": "leo"})
    assert (await api.put("/stars/venus", headers=h, json={"sign": "leo"})).status_code == 422


async def test_too_young_is_neutral_and_keeps_the_old_date(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990093003")
    h = _auth(uid)
    await api.put("/users/me/birth", headers=h, json={"day": 15, "month": 6, "year": 1990})
    r = await api.put("/users/me/birth", headers=h, json={"day": 1, "month": 1, "year": 2012})
    assert r.status_code == 422 and r.json()["error"] == "too_young"
    assert "18" not in r.json()["message"]  # без слова о возрасте (legal 20.10)
    me = (await api.get("/users/me", headers=h)).json()
    assert (me["birth"]["year"], me["birth"]["sun_sign"]) == (1990, "gemini")


async def test_stars_closed_outside_2_0(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990093004")
    r = await api.put("/stars/venus", headers=_auth(uid), json={"sign": "leo"})
    assert r.status_code == 404


async def test_preview_computes_without_saving(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990093901")
    r = await api.get(
        "/stars/preview", params={"day": 5, "month": 11, "year": 1994}, headers=_auth(uid)
    )
    assert r.status_code == 200
    got = r.json()
    assert got["sun_sign"] == "scorpio" and (got["venus_sign"] or got["venus_candidates"])
    no_year = (
        await api.get("/stars/preview", params={"day": 5, "month": 11}, headers=_auth(uid))
    ).json()
    assert no_year["venus_sign"] is None and no_year["venus_prep"] is None
    bad = await api.get(
        "/stars/preview", params={"day": 30, "month": 2, "year": 1994}, headers=_auth(uid)
    )
    assert bad.status_code == 422
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.sun_sign is None and u.birth_day is None  # ничего не сохранено
