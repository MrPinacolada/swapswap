"""Refresh-token flow (B-07): rotation + reuse-detection + token_version revocation + guards."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token, create_refresh_token, decode_refresh_token
from app.models.user import User
from app.services import auth_service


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


async def _close_grace(rt: str) -> None:
    """Окно повтора истекло: ключ живёт 30 с, тест не ждёт, а снимает его сам."""
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await client.delete(f"rt:grace:{decode_refresh_token(rt).jti}")
    finally:
        await client.aclose()


async def _tv(sm: async_sessionmaker[AsyncSession], uid: int) -> int:
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        return u.token_version


async def test_refresh_reuse_revokes_family(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996660002")
    rt = create_refresh_token(uid, token_version=0)
    new_rt = (await api.post("/auth/refresh", json={"refresh_token": rt})).json()["refresh_token"]
    await _close_grace(rt)
    # Replay the OLD (already-rotated) token → reuse detected → 401 + token_version bumped.
    reuse = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert reuse.status_code == 401 and reuse.json()["error"] == "token_reuse"
    # The legit NEW token is now also dead (family revoked: tv mismatch).
    assert (await api.post("/auth/refresh", json={"refresh_token": new_rt})).status_code == 401
    assert await _tv(sm, uid) == 1


async def test_replay_in_grace_window_keeps_the_session(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-188, прод 30.10, 03.11, 04.11: ответ на ротацию не дожил до хранилища (перезапуск OTA),
    следующий запуск через секунду предъявил прежний токен. Это не кража: новая пара, отзыва нет."""
    uid = await _user(sm, "+79996660020")
    rt = create_refresh_token(uid, token_version=0)
    lost = (await api.post("/auth/refresh", json={"refresh_token": rt})).json()["refresh_token"]
    replay = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert replay.status_code == 200, replay.text
    assert await _tv(sm, uid) == 0
    fresh = replay.json()["refresh_token"]
    assert fresh != lost
    assert (await api.post("/auth/refresh", json={"refresh_token": fresh})).status_code == 200


async def test_grace_window_is_not_extended_by_replays(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Окно считается от первого обмена: повторами его не растянуть до срока жизни токена."""
    uid = await _user(sm, "+79996660021")
    rt = create_refresh_token(uid, token_version=0)
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    key = f"rt:grace:{decode_refresh_token(rt).jti}"
    try:
        assert (await api.post("/auth/refresh", json={"refresh_token": rt})).status_code == 200
        await client.expire(key, 5)
        assert (await api.post("/auth/refresh", json={"refresh_token": rt})).status_code == 200
        assert 0 < await client.ttl(key) <= 5
    finally:
        await client.aclose()


async def test_replay_from_another_network_is_theft(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """D-188: окно не для чужой сети. Повтор из другой подсети отзывает семью сразу."""
    uid = await _user(sm, "+79996660022")
    rt = create_refresh_token(uid, token_version=0)
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await auth_service.rotate_refresh(sm, client, rt, client_net="203.0.113.0")
        with pytest.raises(AppError) as err:
            await auth_service.rotate_refresh(sm, client, rt, client_net="198.51.100.0")
    finally:
        await client.aclose()
    assert err.value.error == "token_reuse"
    assert await _tv(sm, uid) == 1


async def test_grace_does_not_revive_logged_out_or_revoked_tokens(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-188: «Выйти» и «Выйти на всех устройствах» в первые секунды после обмена работают: окно не
    обходит ни метку выхода, ни версию семьи."""
    uid = await _user(sm, "+79996660023")
    rt = create_refresh_token(uid, token_version=0)
    assert (await api.post("/auth/refresh", json={"refresh_token": rt})).status_code == 200
    assert (await api.post("/auth/logout", json={"refresh_token": rt})).status_code == 204
    out = await api.post("/auth/refresh", json={"refresh_token": rt})
    assert out.status_code == 401 and out.json()["error"] == "unauthorized"
    assert await _tv(sm, uid) == 0

    uid2 = await _user(sm, "+79996660024")
    rt2 = create_refresh_token(uid2, token_version=0)
    assert (await api.post("/auth/refresh", json={"refresh_token": rt2})).status_code == 200
    async with sm() as s, s.begin():
        u = await s.get(User, uid2)
        assert u is not None
        u.token_version = 1
    revoked = await api.post("/auth/refresh", json={"refresh_token": rt2})
    assert revoked.status_code == 401 and revoked.json()["error"] == "unauthorized"
    assert await _tv(sm, uid2) == 1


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


async def test_logout_kills_this_refresh_only_and_all_kills_every_session(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Гейт 26.10, security M-1: «Выйти» гасит этот refresh (без отзыва других устройств), «Выйти
    на всех устройствах» — все сессии; чужой или битый токен — тот же 204."""
    uid = await _user(sm, "+79996660011")
    phone_a = create_refresh_token(uid, token_version=0)
    phone_b = create_refresh_token(uid, token_version=0)
    r = await api.post("/auth/logout", json={"refresh_token": phone_a})
    assert r.status_code == 204
    gone = await api.post("/auth/refresh", json={"refresh_token": phone_a})
    assert gone.status_code == 401 and gone.json()["error"] == "unauthorized"  # не «кража»
    alive = await api.post("/auth/refresh", json={"refresh_token": phone_b})
    assert alive.status_code == 200  # второе устройство живо
    phone_b2 = alive.json()["refresh_token"]

    assert (await api.post("/auth/logout", json={"refresh_token": "junk"})).status_code == 204
    r = await api.post("/auth/logout", json={"refresh_token": phone_b2, "all": True})
    assert r.status_code == 204
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.token_version == 1
    stale_access = create_access_token(uid, token_version=0)
    me = await api.get("/users/me", headers={"Authorization": f"Bearer {stale_access}"})
    assert me.status_code == 401


async def test_huge_json_body_is_413_before_parsing(api: httpx.AsyncClient) -> None:
    """Гейт 26.10, security M-2: тело больше потолка не разбирается — 413 сразу."""
    from app.core.body_limit import JSON_BODY_MAX_BYTES

    big = '{"refresh_token": "' + "a" * (JSON_BODY_MAX_BYTES + 10) + '"}'
    r = await api.post("/auth/refresh", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"] == "body_too_large"


async def test_multipart_header_does_not_bypass_the_body_limit(api: httpx.AsyncClient) -> None:
    """Перепроверка 26.10: заголовок `multipart/` на ручке с JSON-телом обходил потолок, а FastAPI
    всё равно читал тело целиком. У multipart свой потолок — кадр плюс поля формы."""
    from app.core.body_limit import MULTIPART_OVERHEAD_BYTES
    from app.core.config import get_settings

    size = get_settings().max_photo_bytes + MULTIPART_OVERHEAD_BYTES + 10
    r = await api.post(
        "/auth/refresh",
        content=b"a" * size,
        headers={"Content-Type": "multipart/form-data; boundary=zzz"},
    )
    assert r.status_code == 413 and r.json()["error"] == "body_too_large"


async def test_logout_everywhere_closes_open_sockets_once(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Перепроверка 26.10, L-b: открытые сокеты закрываются вместе с отзывом сессий. Повтор тем же
    (уже отозванным) токеном ничего не отзывает и сокеты не трогает."""
    from app.ws.manager import manager

    closed: list[int] = []

    async def fake_close(user_id: int) -> None:
        closed.append(user_id)

    monkeypatch.setattr(manager, "close_user", fake_close)
    uid = await _user(sm, "+79996660012")
    rt = create_refresh_token(uid, token_version=0)
    assert (await api.post("/auth/logout", json={"refresh_token": rt})).status_code == 204
    assert closed == []  # выход на одном устройстве сокеты других не трогает
    for _ in range(2):
        r = await api.post("/auth/logout", json={"refresh_token": rt, "all": True})
        assert r.status_code == 204
    assert closed == [uid]
