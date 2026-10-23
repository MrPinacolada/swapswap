"""SWAP 2.0, волна 0 (§2.2): блок `Features` — что положено и сколько осталось.

Ручка за гейтом 2.0; в `/users/me` блок приходит только тем, кому 2.0 открыт. Счётчики — у
бесплатной стена ведётся открытиями по НОМЕРУ (переживает перерегистрацию), у платной — темп.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.new_accent import AccessPeriod
from app.models.user import User
from app.services import free_grants


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


def _h(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def test_route_is_behind_the_2_0_gate_and_me_carries_features_only_for_insiders(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79995550801")
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", False)
    assert (await api.get("/me/entitlements", headers=_h(uid))).status_code == 404
    assert (await api.get("/users/me", headers=_h(uid))).json()["features"] is None
    monkeypatch.setattr(s, "_new_accent_ids", frozenset({uid}))
    r = await api.get("/me/entitlements", headers=_h(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan"] == "free"
    assert body["on_me_openings_left"] == 2 and body["wall"] is False
    assert body["tryon_total"] == 1 and body["tryon_left"] == 1  # одна примерка на всю жизнь
    assert body["tryon_sign_left"] == 1 and body["stylist_left"] == 5
    assert (await api.get("/users/me", headers=_h(uid))).json()["features"]["plan"] == "free"


async def test_free_wall_counts_openings_by_phone(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", True)
    monkeypatch.setattr(s, "phone_hash_salt", "salt-for-wall-test")
    uid = await _user(sm, "+79995550802")
    async with sm() as session, session.begin():
        await free_grants.bump(session, s, phone="+79995550802", name="openings_used")
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    assert (body["on_me_openings_left"], body["wall"], body["wall_tomorrow"]) == (1, False, True)
    async with sm() as session, session.begin():
        await free_grants.bump(session, s, phone="+79995550802", name="openings_used")
    body = (await api.get("/me/entitlements", headers=_h(uid))).json()
    assert (body["on_me_openings_left"], body["wall"]) == (0, True)


async def test_paid_plan_paces_look_and_reports_next_step(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)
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
    assert body["stylist_left"] == 60 and body["video_left"] == 1
