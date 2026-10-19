"""Refresh-token flow (B-07): rotation + reuse-detection + token_version revocation + guards."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token, create_refresh_token, decode_refresh_token
from app.models.user import User


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def test_refresh_rotates_and_returns_new_tokens(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996660001")
    rt = create_refresh_token(uid, token_version=0)
    r = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access_token"]
    assert body["refresh_token"] and body["refresh_token"] != rt  # rotated
    assert "is_new_user" not in body and "consent_required" not in body  # login-only facts
    assert decode_refresh_token(body["refresh_token"]).jti != decode_refresh_token(rt).jti


async def test_refresh_reuse_revokes_family(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996660002")
    rt = create_refresh_token(uid, token_version=0)
    new_rt = (await api.post("/auth/refresh", json={"refresh_token": rt})).json()["refresh_token"]
    # Replay the OLD (already-rotated) token → reuse detected → 401 + token_version bumped.
    reuse = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert reuse.status_code == 401 and reuse.json()["error"] == "token_reuse"
    # The legit NEW token is now also dead (family revoked: tv mismatch).
    assert (await api.post("/auth/refresh", json={"refresh_token": new_rt})).status_code == 401
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.token_version == 1


async def test_replaying_a_token_from_a_revoked_family_does_not_kill_the_live_one(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """HR5 2026-10-19 (M-1): старый токен уже отозванной семьи (tv=0 при user.tv=1) повторяют
    сколько угодно — версия не растёт, живая сессия человека не выбивается."""
    uid = await _user(sm, "+79996660012")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.token_version = 1
    stale = create_refresh_token(uid, token_version=0)
    live = create_refresh_token(uid, token_version=1)
    for _ in range(3):
        r = await api.post("/auth/refresh", json={"refresh_token": stale})
        assert r.status_code == 401
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.token_version == 1
    assert (await api.post("/auth/refresh", json={"refresh_token": live})).status_code == 200


async def test_refresh_token_version_mismatch_401(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996660003")
    rt = create_refresh_token(uid, token_version=5)  # user.token_version is 0
    r = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert r.status_code == 401 and r.json()["error"] == "unauthorized"


async def test_refresh_deleted_account_403(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996660004")
    rt = create_refresh_token(uid, token_version=0)
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC)
    r = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert r.status_code == 403 and r.json()["error"] == "account_deleted"


async def test_refresh_rejects_access_token_401(api: httpx.AsyncClient) -> None:
    r = await api.post("/auth/refresh", json={"refresh_token": create_access_token(999)})
    assert r.status_code == 401


async def test_refresh_rejects_garbage_401(api: httpx.AsyncClient) -> None:
    r = await api.post("/auth/refresh", json={"refresh_token": "not.a.jwt"})
    assert r.status_code == 401


async def test_access_token_revoked_by_token_version_bump(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """QS-L1 (B-65): bumping User.token_version (logout-all / theft) revokes outstanding ACCESS
    tokens too, not only refresh — an access token with a stale `tv` is refused before its TTL."""
    uid = await _user(sm, "+79996660010")
    stale = {"Authorization": f"Bearer {create_access_token(uid, token_version=0)}"}
    assert (await api.get("/users/me", headers=stale)).status_code == 200  # tv matches → ok
    async with sm() as s, s.begin():  # logout-all / theft response
        u = await s.get(User, uid)
        assert u is not None
        u.token_version = 1
    revoked = await api.get("/users/me", headers=stale)  # stale tv=0 now refused
    assert revoked.status_code == 401 and revoked.json()["error"] == "unauthorized"
    fresh = {"Authorization": f"Bearer {create_access_token(uid, token_version=1)}"}
    assert (await api.get("/users/me", headers=fresh)).status_code == 200  # new tv works
