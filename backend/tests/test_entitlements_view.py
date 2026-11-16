"""SWAP 2.0, волна 0 (§2.2): блок `Features` — что положено и сколько осталось.

Ручка за гейтом 2.0; в `/users/me` блок приходит только тем, кому 2.0 открыт. Счётчики — у
бесплатной стена ведётся открытиями по НОМЕРУ (переживает перерегистрацию), у платной — темп.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.new_accent import AccessPeriod
from app.models.user import User
from app.services import entitlements, free_grants, geo


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


def _h(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def test_route_answers_and_me_carries_features(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79995550801")
    r = await api.get("/me/entitlements", headers=_h(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan"] == "free"
    # SPEC-2, шаг 5: один образ на своём фото в неделю, две примерки за 30 дней.
    assert body["on_me_openings_left"] == 1 and body["wall"] is False
    assert body["look_on_me_next_at"] is None
    # SPEC-2, шаг 6: награда недели не взята, примерки есть — даты возврата нет.
    assert body["look_bonus_open"] is True and body["tryon_next_at"] is None
    assert body["tryon_total"] == 2 and body["tryon_left"] == 2
    assert body["tryon_sign_left"] == 1 and body["stylist_left"] == 5
    assert (await api.get("/users/me", headers=_h(uid))).json()["features"]["plan"] == "free"


async def test_free_week_look_counts_by_phone_and_never_walls(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "phone_hash_salt", "salt-for-wall-test")
    uid = await _user(sm, "+79995550802")
    now = entitlements.now_utc()
    week = entitlements.look_week(None, now)
    day = geo.local_day(None, now)
    async with sm() as session, session.begin():
        await free_grants.bump_week_look(
            session, s, phone="+79995550802", week=week, day=day.isoformat()
        )
        # Тот же день второй раз не считается: повтор воркера неделю не тратит дважды.
        await free_grants.bump_week_look(
            session, s, phone="+79995550802", week=week, day=day.isoformat()
        )
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    # Образ на фото на этой неделе был: стены нет, есть день возврата — местный понедельник.
    assert (body["on_me_openings_left"], body["wall"], body["wall_tomorrow"]) == (0, False, False)
    nxt = date.fromisoformat(body["look_on_me_next_at"])
    assert nxt.weekday() == 0 and 0 < (nxt - day).days <= 7
    # Награда за новую свою вещь: ещё один образ на этой неделе, но не больше одной награды.
    async with sm() as session, session.begin():
        assert await free_grants.grant_week_bonus(session, s, phone="+79995550802", week=week)
        assert not await free_grants.grant_week_bonus(session, s, phone="+79995550802", week=week)
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    assert body["on_me_openings_left"] == 1 and body["look_on_me_next_at"] is None
    assert body["look_bonus_open"] is False  # награда этой недели взята: «Снять вещь» не зовём
    # Новая неделя начинается с нуля: прошлая запись её не занимает.
    async with sm() as session:
        assert await free_grants.week_look(session, s, phone="+79995550802", week="2099-W01") == (
            0,
            0,
        )


def test_tryon_window_end_is_the_next_30_day_boundary() -> None:
    reg = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
    assert entitlements.tryon_window_end(reg, reg) == reg + timedelta(days=30)
    late = reg + timedelta(days=30)  # ровно на границе уже новое окно
    assert entitlements.tryon_window_end(reg, late) == reg + timedelta(days=60)
    assert entitlements.tryon_window_end(reg, late - timedelta(seconds=1)) == late


async def test_free_tryons_out_report_when_they_return(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Шторка исчерпания (SPEC-2, шаг 6) пишет дату возврата из `tryon_next_at`."""
    from app.services import entitlements_view

    reg = datetime.now(UTC) - timedelta(days=40)
    async with sm() as s, s.begin():
        u = User(phone="+79995550809", created_at=reg)
        s.add(u)
        await s.flush()
        uid = u.id
    real = entitlements_view.budget.spent

    async def spent(redis, sm_, *, user_id, period_key, part):  # type: ignore[no-untyped-def]
        if part == "tryon":
            return 100
        return await real(redis, sm_, user_id=user_id, period_key=period_key, part=part)

    monkeypatch.setattr(entitlements_view.budget, "spent", spent)
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    assert body["tryon_left"] == 0
    nxt = datetime.fromisoformat(body["tryon_next_at"])
    assert nxt == reg + timedelta(days=60)


async def test_paid_plan_paces_look_and_reports_next_step(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79995550803")
    start = datetime.now(UTC) - timedelta(days=1)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="basic",
                starts_at=start,
                ends_at=start + timedelta(days=30),
                source="payment",
            )
        )
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    assert body["plan"] == "basic" and body["on_me_openings_left"] is None
    # Волна 6 (1.7): первая неделя — половина бюджета, 10 кредитов → 5 вызовов balanced
    assert body["look_left"] == 5
    assert body["next_plan"] is None and body["access_ends_soon"] is False
    assert body["can_buy_ahead"] is True and body["tryon_wallet"] == 0
    assert body["tryon_total"] == 4 and body["tryon_left"] == 4  # примерки — сразу целиком
    assert body["stylist_left"] == 15 and body["stylist_total"] == 15
    assert body["stylist_reset_at"] is not None
    assert body["video_left"] == 0  # видео недели только у Pro
