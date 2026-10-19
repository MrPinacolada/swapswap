"""D-139 (draft): инвайты и именные учётки операторов CRM — R-61 из 05-security-design.md.

Что здесь проверяется и почему это не «ещё один CRUD»:
  · гонка accept (R-6) — две учётки на один токен = две личности в журнале;
  · токен нигде не логируется (R-4) — путь/лог уезжают в Loki и выдаются `/admin/logs/dump`;
  · один 404 на четыре невалидных состояния (R-8) и один 401 на три исхода входа с dummy-scrypt
    на неизвестном логине (R-17/R-18) — оракулы существования;
  · гейт enrollment по точному allowlist (R-26) и обязательный ключ независимо от флага (R-28);
  · disable гасит ЖИВУЮ сессию (R-35) — иначе «отключить» — кнопка на 12 часов позже;
  · супер-путь D-87 не тронут — регрессия живёт в test_admin_passkey.py / test_admin_crm.py.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import ops
from app.core.config import get_settings
from app.core.security import create_access_token, create_admin_access_token, dummy_hash
from app.models.admin_account import AdminAccount
from app.models.admin_audit_log import AdminAuditLog
from app.models.admin_invite import AdminInvite
from app.models.admin_passkey import AdminPasskey
from app.models.enums import AdminAuditAction, OpsNotifyTargetKind
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.user import User, is_admin_phone
from app.services import admin_account_service, ops_service
from app.workers import retention

_SUPER_PASSWORD = "test-admin-password-abcdef"  # ≥16 (форма прод-гарда)
_PW = "correct horse battery staple"
_PW2 = "another strong passphrase 42"


# ---- Хелперы --------------------------------------------------------------------------------


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True, name="Владелец")
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Оля")
        s.add(u)
        await s.flush()
        return u.id


async def _super(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, phone: str
) -> tuple[int, dict[str, str]]:
    """Супер-админ = ADMIN_USER_ID; строки в admin_accounts у него нет (R-24)."""
    uid = await _moderator(sm, phone)
    monkeypatch.setattr(get_settings(), "admin_password", _SUPER_PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", uid)
    return uid, {"Authorization": f"Bearer {create_admin_access_token(uid)}"}


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _invite(api: httpx.AsyncClient, super_hdr: dict[str, str], label: str = "Аня") -> dict:
    r = await api.post("/admin/invites", json={"label": label}, headers=super_hdr)
    assert r.status_code == 201, r.text
    return r.json()


def _accept_body(token: str, login: str, password: str = _PW, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "token": token,
        "login": login,
        "display_name": "Аня",
        "password": password,
        "consent": True,
    }
    body.update(over)
    return body


async def _accept(api: httpx.AsyncClient, token: str, login: str, **over: Any) -> httpx.Response:
    return await api.post("/admin/invites/accept", json=_accept_body(token, login, **over))


async def _enroll(
    api: httpx.AsyncClient, super_hdr: dict[str, str], login: str
) -> tuple[int, int, str]:
    """Полный путь: супер создал инвайт → человек принял. Возвращает (user_id, account_id, token
    сессии amr=[pwd])."""
    inv = await _invite(api, super_hdr, label=login)
    r = await _accept(api, inv["token"], login)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["must_enroll_passkey"] is True and body["access_token"]
    me = await api.get("/admin/me", headers=_hdr(body["access_token"]))
    assert me.status_code == 200, me.text
    return me.json()["user_id"], inv["id"], body["access_token"]


async def _account_id(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    async with sm() as s:
        acct = await s.scalar(select(AdminAccount).where(AdminAccount.user_id == user_id))
        assert acct is not None
        return acct.id


async def _key(sm: async_sessionmaker[AsyncSession], user_id: int, tag: bytes) -> int:
    async with sm() as s, s.begin():
        k = AdminPasskey(
            user_id=user_id,
            credential_id=b"cred-" + tag,
            public_key=b"pub-" + tag,
            sign_count=0,
            backed_up=True,
            label="Тестовый ключ",
        )
        s.add(k)
        await s.flush()
        return k.id


async def _login(api: httpx.AsyncClient, login: str, password: str = _PW) -> httpx.Response:
    return await api.post("/admin/login", json={"login": login, "password": password})


async def _audit(
    sm: async_sessionmaker[AsyncSession], action: AdminAuditAction
) -> list[AdminAuditLog]:
    async with sm() as s:
        rows = await s.scalars(
            select(AdminAuditLog).where(AdminAuditLog.action == action).order_by(AdminAuditLog.id)
        )
        return list(rows)


# ---- Инвайты: права, список, токен ------------------------------------------------------------


async def test_invites_are_super_only_and_list_never_returns_token(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-41 + R-2: обычный модератор — 403; в списке нет ни токена, ни хеша."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550001")
    other = await _moderator(sm, "+79995550002")
    r = await api.post(
        "/admin/invites", json={"label": "Аня"}, headers=_hdr(create_admin_access_token(other))
    )
    assert r.status_code == 403 and r.json()["error"] == "forbidden"

    created = await _invite(api, super_hdr)
    assert len(created["token"]) >= 43  # token_urlsafe(32)
    lst = await api.get("/admin/invites", headers=super_hdr)
    assert lst.status_code == 200
    rows = lst.json()
    assert [row["id"] for row in rows] == [created["id"]]
    assert rows[0]["status"] == "pending"
    assert "token" not in rows[0] and "token_hash" not in rows[0]
    assert created["token"] not in lst.text
    # Аудит: ADMIN_INVITE_CREATED с label в reason, без токена.
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_INVITE_CREATED)
    assert row.target_type == "admin_invite" and row.target_id == created["id"]
    assert row.reason == "Аня" and created["token"] not in (row.reason or "")
    # В БД — только sha256.
    async with sm() as s:
        inv = await s.get(AdminInvite, created["id"])
        assert inv is not None and len(inv.token_hash) == 64 and inv.token_hash != created["token"]


async def test_token_never_appears_in_logs(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R-4: создание → preview → accept — ни одна строка лога не содержит токена."""
    caplog.set_level(logging.DEBUG)
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550003")
    created = await _invite(api, super_hdr)
    token = created["token"]
    assert (await api.post("/admin/invites/preview", json={"token": token})).status_code == 200
    assert (await _accept(api, token, "anya")).status_code == 201
    for rec in caplog.records:
        assert token not in rec.getMessage()
        assert token not in str(rec.args)


# ---- Accept: счастливый путь, состояние БД, аудит ----------------------------------------------


async def test_accept_creates_admin_user_and_account(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    sid, super_hdr = await _super(sm, monkeypatch, "+79995550004")
    created = await _invite(api, super_hdr, label="Аня")
    prev = await api.post("/admin/invites/preview", json={"token": created["token"]})
    assert prev.status_code == 200
    assert set(prev.json()) == {"label", "expires_at", "login", "consent_version"}
    assert prev.json()["label"] == "Аня" and prev.json()["login"] is None

    r = await _accept(api, created["token"], "Anya.K")  # регистр приводится к нижнему (R-16)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mfa_required"] is False and body["must_enroll_passkey"] is True

    async with sm() as s:
        user = await s.scalar(select(User).where(User.phone == "admin:anya.k"))
        assert user is not None and is_admin_phone(user.phone)
        assert user.is_moderator and not user.is_seed and user.public_hidden
        assert user.name == "Аня" and user.deleted_at is None
        assert not (
            user.trans_border_consent
            or user.geo_consent
            or user.tryon_consent
            or user.telegram_consent
        )
        assert user.city is None and user.lat is None
        acct = await s.scalar(select(AdminAccount).where(AdminAccount.user_id == user.id))
        assert acct is not None
        assert acct.login == "anya.k" and acct.display_name == "Аня"
        assert acct.invited_by == sid and acct.invite_id == created["id"]
        assert acct.consent_version == get_settings().admin_consent_version
        assert (
            acct.consent_at is not None
            and acct.password_hash
            and acct.password_hash.startswith("scrypt$")
        )
        inv = await s.get(AdminInvite, created["id"])
        assert inv is not None and inv.used_at is not None and inv.used_by_account_id == acct.id
    # Аудит: действие совершил ПРИНЯВШИЙ, связка с приглашающим — через invite:{id}.
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_ACCOUNT_CREATED)
    assert row.moderator_id == user.id and row.target_type == "admin_account"
    assert row.target_id == user.id and row.reason == f"invite:{created['id']}"
    # Список инвайтов: used.
    lst = await api.get("/admin/invites", headers=super_hdr)
    assert lst.json()[0]["status"] == "used" and lst.json()[0]["used_by_account_id"] == acct.id


async def test_accept_requires_explicit_consent_and_valid_login(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legal 03 п. 1 (чекбокс не преддефолтный) + R-16 (формат, цифры, резерв) + R-14."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550005")
    created = await _invite(api, super_hdr)
    t = created["token"]
    for body in (
        _accept_body(t, "anya", consent=False),
        {k: v for k, v in _accept_body(t, "anya").items() if k != "consent"},
        _accept_body(t, "79991234567"),  # одни цифры
        _accept_body(t, "ab"),  # короткий
        _accept_body(t, "admin"),  # зарезервирован
        _accept_body(t, "anya", password="short"),  # политика
        _accept_body(t, "anya", password="my anya password"),  # содержит логин
    ):
        r = await api.post("/admin/invites/accept", json=body)
        assert r.status_code == 422, (body, r.text)
    # Инвайт после отказов валидации всё ещё живой.
    assert (await api.post("/admin/invites/preview", json={"token": t})).status_code == 200


async def test_login_taken_409_does_not_consume_invite(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-20: занятый логин → 409, и транзакция откатывается целиком — инвайт остаётся pending."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550006")
    await _enroll(api, super_hdr, "anya")
    second = await _invite(api, super_hdr, label="Аня 2")
    r = await _accept(api, second["token"], "ANYA")
    assert r.status_code == 409 and r.json()["error"] == "login_taken"
    lst = await api.get("/admin/invites", headers=super_hdr)
    by_id = {row["id"]: row for row in lst.json()}
    assert by_id[second["id"]]["status"] == "pending"
    async with sm() as s:
        assert await s.scalar(select(AdminAccount.id).where(AdminAccount.login == "anya"))
        n = len(list(await s.scalars(select(AdminAccount.id))))
        assert n == 1


# ---- R-8: четыре невалидных состояния = один ответ ----------------------------------------------


async def test_invalid_invite_states_are_indistinguishable(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550007")
    unknown = "A" * 43
    expired = await _invite(api, super_hdr, label="истёк")
    revoked = await _invite(api, super_hdr, label="отозван")
    used = await _invite(api, super_hdr, label="использован")
    async with sm() as s, s.begin():
        await s.execute(
            update(AdminInvite)
            .where(AdminInvite.id == expired["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    rv = await api.post(f"/admin/invites/{revoked['id']}/revoke", headers=super_hdr)
    assert rv.status_code == 200 and rv.json()["status"] == "revoked"
    assert (await _accept(api, used["token"], "used.one")).status_code == 201

    bodies = set()
    for token in (unknown, expired["token"], revoked["token"], used["token"]):
        p = await api.post("/admin/invites/preview", json={"token": token})
        a = await _accept(api, token, "whoever")
        assert p.status_code == 404 and a.status_code == 404
        bodies.add(p.text)
        bodies.add(a.text)
    assert len(bodies) == 1, bodies
    assert next(iter(bodies)) and '"invite_invalid"' in next(iter(bodies))
    # Список честно показывает состояния — но только суперу.
    lst = await api.get("/admin/invites", headers=super_hdr)
    statuses = {row["label"]: row["status"] for row in lst.json()}
    assert statuses == {"истёк": "expired", "отозван": "revoked", "использован": "used"}
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_INVITE_REVOKED)
    assert row.target_id == revoked["id"]
    # Использованный отозвать нельзя — он уже учётка.
    r = await api.post(f"/admin/invites/{used['id']}/revoke", headers=super_hdr)
    assert r.status_code == 409 and r.json()["error"] == "invite_used"


# ---- R-6: гонка accept --------------------------------------------------------------------------


async def test_concurrent_accepts_create_exactly_one_account(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550008")
    created = await _invite(api, super_hdr)
    n = 8
    results = await asyncio.gather(*(_accept(api, created["token"], f"racer{i}") for i in range(n)))
    codes = sorted(r.status_code for r in results)
    assert codes == [201] + [404] * (n - 1), codes
    async with sm() as s:
        accounts = list(await s.scalars(select(AdminAccount)))
        assert len(accounts) == 1
        users = list(await s.scalars(select(User).where(User.phone.like("admin:%"))))
        assert len(users) == 1
    assert len(await _audit(sm, AdminAuditAction.ADMIN_ACCOUNT_CREATED)) == 1


# ---- Вход: один 401, dummy-scrypt, окно на логин, лог без логина -------------------------------


async def test_login_failures_are_identical_and_scrypt_always_runs(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R-17/R-18: нет логина / неверный пароль / отключена → один ответ; scrypt считается во всех
    трёх случаях (на неизвестном — над dummy-хешем)."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550009")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    seen: list[str | None] = []
    real = admin_account_service.verify_password_async

    async def spy(pw: str, stored: str | None) -> bool:
        seen.append(stored)
        return await real(pw, stored)

    monkeypatch.setattr(admin_account_service, "verify_password_async", spy)
    caplog.set_level(logging.INFO, logger="swap.admin")

    unknown = await _login(api, "nobody")
    wrong = await _login(api, "anya", "definitely not the password")
    acct_id = await _account_id(sm, uid)
    assert (
        await api.post(f"/admin/accounts/{acct_id}/disable", headers=super_hdr)
    ).status_code == 200
    disabled = await _login(api, "anya", _PW)  # верный пароль, но учётка выключена

    assert unknown.status_code == wrong.status_code == disabled.status_code == 401
    assert unknown.text == wrong.text == disabled.text
    assert unknown.json()["error"] == "invalid_credentials"
    assert len(seen) == 3 and seen[0] == dummy_hash() and seen[1] == seen[2]
    assert seen[1] is not None and seen[1].startswith("scrypt$")
    # R-46: лог — без полного логина и без пароля.
    msgs = [r.getMessage() for r in caplog.records if r.name == "swap.admin"]
    outcomes = [m for m in msgs if "admin login" in m]
    assert len(outcomes) == 3 and all("outcome=bad_credentials" in m for m in outcomes)
    assert all("anya" not in m and "nobody" not in m and _PW not in m for m in outcomes)


async def test_per_login_window_counts_unknown_logins_too(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-19: 429 приходит по окну ЛОГИНА и для несуществующего логина — иначе 429 vs 401 сам
    становится оракулом. Окно IP шире, чтобы сработало именно логин-окно."""
    await _super(sm, monkeypatch, "+79995550010")
    monkeypatch.setattr(get_settings(), "admin_login_ip_per_window", 100)
    monkeypatch.setattr(get_settings(), "admin_login_login_per_window", 2)
    codes = [(await _login(api, "ghost", "x" * 20)).status_code for _ in range(3)]
    assert codes == [401, 401, 429]
    # Другой логин — своё окно.
    assert (await _login(api, "ghost2", "x" * 20)).status_code == 401


async def test_super_password_path_is_unchanged_and_carries_tv(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Регрессия D-87/D-49: тело без `login` — прежний путь. Плюс R-34: `tv` в токене, и bump
    гасит сессию супера тоже."""
    import jwt as pyjwt

    sid, _hdr_ = await _super(sm, monkeypatch, "+79995550011")
    r = await api.post("/admin/login", json={"password": _SUPER_PASSWORD})
    assert r.status_code == 200 and r.json()["mfa_required"] is False
    assert r.json()["must_enroll_passkey"] is False
    payload = pyjwt.decode(r.json()["access_token"], options={"verify_signature": False})
    assert payload["tv"] == 0 and payload["amr"] == ["pwd"]
    bad = await api.post("/admin/login", json={"password": "nope"})
    assert bad.status_code == 401 and bad.json()["error"] == "invalid_password"
    me = await api.get("/admin/me", headers=_hdr(r.json()["access_token"]))
    assert me.status_code == 200
    assert me.json()["is_superadmin"] is True and me.json()["login"] is None
    assert me.json()["mfa_required"] is False and me.json()["must_enroll_passkey"] is False
    # Bump tv (как при disable) → живая сессия супера тоже гаснет.
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == sid).values(token_version=1))
    assert (await api.get("/admin/me", headers=_hdr(r.json()["access_token"]))).status_code == 401


# ---- R-26: гейт enrollment ---------------------------------------------------------------------


async def test_gate_without_keys_allows_only_enrollment(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """(а) токен amr=[pwd] без ключей — 403 на всё вне allowlist; (б) проходит на register/begin."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550012")
    _uid, _inv, token = await _enroll(api, super_hdr, "anya")
    hdr = _hdr(token)
    for method, path in (
        ("GET", "/admin/logs/dump"),
        ("POST", "/admin/seed-accounts/1/token"),
        ("GET", "/admin/deals"),
        ("GET", "/admin/invites"),
        ("POST", "/admin/passkeys/1/disable"),
    ):
        r = await api.request(method, path, headers=hdr)
        assert r.status_code == 403 and r.json()["error"] == "passkey_enrollment_required", (
            path,
            r.text,
        )
    assert (await api.get("/admin/passkeys", headers=hdr)).status_code == 200
    assert (await api.post("/admin/passkeys/register/begin", headers=hdr)).status_code == 200
    me = (await api.get("/admin/me", headers=hdr)).json()
    assert me["must_enroll_passkey"] is True and me["mfa_required"] is True
    assert me["is_superadmin"] is False and me["login"] == "anya" and me["amr"] == ["pwd"]
    assert me["passkeys_enabled_count"] == 0
    # Вход тем же логином без ключей — снова сессия enrollment, не pending.
    r = await _login(api, "anya")
    assert r.status_code == 200 and r.json()["must_enroll_passkey"] is True
    assert r.json()["pending_token"] is None


async def test_gate_with_keys_requires_webauthn_regardless_of_flag(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """(в) после первого ключа тот же токен получает 401 везде, кроме allowlist — при
    `webauthn_required=False` (прод-дефолт). Ключевой токен проходит."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550013")
    uid, _inv, token = await _enroll(api, super_hdr, "anya")
    await _key(sm, uid, b"a")
    assert get_settings().webauthn_required is False
    hdr = _hdr(token)
    r = await api.get("/admin/deals", headers=hdr)
    assert r.status_code == 401 and r.json()["error"] == "passkey_required"
    assert (await api.get("/admin/me", headers=hdr)).status_code == 200
    assert (await api.post("/admin/logout", headers=hdr)).status_code == 204
    ok = await api.get(
        "/admin/deals", headers=_hdr(create_admin_access_token(uid, with_passkey=True))
    )
    assert ok.status_code == 200, ok.text
    # Логин с ключами → pending-токен, не сессия.
    r = await _login(api, "anya")
    assert r.status_code == 200 and r.json()["mfa_required"] is True and r.json()["pending_token"]
    assert (
        await api.post("/admin/passkeys/verify/begin", headers=_hdr(r.json()["pending_token"]))
    ).status_code == 200


async def test_super_path_d87_unchanged_with_zero_keys(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """(г) супер при нуле ключей ходит везде даже с включённым флагом — D-87 не тронут."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550014")
    monkeypatch.setattr(get_settings(), "webauthn_required", True)
    assert (await api.get("/admin/deals", headers=super_hdr)).status_code == 200
    assert (await api.get("/admin/accounts", headers=super_hdr)).status_code == 200
    # И у супера нет строки в admin_accounts (R-24) — список пуст.
    assert (await api.get("/admin/accounts", headers=super_hdr)).json() == []


# ---- R-42: супер-only ручки ---------------------------------------------------------------------


async def test_r42_super_only_routes_forbid_invited_with_passkey(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-42 (амендмент D-139, владелец 2026-09-07): дамп/список логов, снос посевного аккаунта,
    удаление адресата ops-алертов и коррекция баланса — только супер. Приглашённый С ключом
    (полноценная сессия, amr=[webauthn]) получает 403 `forbidden`, супер проходит. Выдача
    seed-токена (`SEED_TOKEN_ISSUED`) у приглашённого остаётся."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550016")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    await _key(sm, uid, b"a")
    inv_hdr = _hdr(create_admin_access_token(uid, with_passkey=True))
    victim = await _user(sm, "+79995550017")

    # Loki не трогаем — в тестах живой сети нет; нам важен только гейт.
    async def ready(s: object) -> None:
        return None

    async def labels(s: object, frm: object, to: object) -> list[str]:
        return ["postgres"]

    async def page(s: object, query: str, start_ns: int, end_ns: int) -> list[tuple[int, str, str]]:
        return []

    monkeypatch.setattr(ops_service, "loki_ready", ready)
    monkeypatch.setattr(ops_service, "list_log_services", labels)
    monkeypatch.setattr(ops_service, "_loki_page", page)

    created = await api.post(
        "/admin/seed-accounts",
        headers=super_hdr,
        json={"slug": "r42seed", "name": "Марина", "city": "Казань"},
    )
    assert created.status_code == 201, created.text
    seed_id = int(created.json()["id"])
    # Второй ВКЛЮЧЁННЫЙ адресат обязателен: последнего гард удалить не даёт (409, не 204).
    async with sm() as s, s.begin():
        doomed = OpsNotifyTarget(kind=OpsNotifyTargetKind.MODERATOR, user_id=uid)
        keeper = OpsNotifyTarget(kind=OpsNotifyTargetKind.MODERATOR, user_id=_sid)
        s.add_all([doomed, keeper])
        await s.flush()
        target_id, keeper_id = doomed.id, keeper.id
    adjust = {"user_id": victim, "amount": 1, "ticket": "SUP-R42", "wallet": "tryon"}

    routes: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/admin/logs/dump", None),
        ("GET", "/admin/logs/services", None),
        ("DELETE", f"/admin/seed-accounts/{seed_id}", None),
        # HR5 2026-10-19 (M-4): выключение адресата — как удаление, только супер-админ.
        ("PATCH", f"/admin/notify-targets/{target_id}", {"enabled": False}),
        ("DELETE", f"/admin/notify-targets/{target_id}", None),
        ("POST", "/admin/billing/adjust", adjust),
    ]
    for method, path, body in routes:
        r = await api.request(method, path, headers=inv_hdr, json=body)
        assert r.status_code == 403 and r.json()["error"] == "forbidden", (path, r.text)

    # Приглашённый с ключом по-прежнему выдаёт seed-токен — это не в R-42.
    tok = await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=inv_hdr)
    assert tok.status_code == 200, tok.text

    for method, path, body in routes:
        r = await api.request(method, path, headers=super_hdr, json=body)
        assert r.status_code in (200, 204), (path, r.text)
    # Выключение адресата оставляет след в аудите: кто, какого, в какую сторону.
    async with sm() as s:
        toggled = (
            await s.scalars(
                select(AdminAuditLog).where(
                    AdminAuditLog.action == AdminAuditAction.NOTIFY_TARGET_TOGGLED
                )
            )
        ).all()
    assert [(a.target_type, a.target_id, a.reason) for a in toggled] == [
        ("notify_target", target_id, "off")
    ]
    # …и последнего включённого не выключает даже супер-админ (тот же гард, что на DELETE).
    r = await api.patch(
        f"/admin/notify-targets/{keeper_id}", headers=super_hdr, json={"enabled": False}
    )
    assert r.status_code == 409 and r.json()["error"] == "notify_target_last_one"


# ---- R-29: последний ключ приглашённого -------------------------------------------------------


async def test_invited_cannot_disable_or_delete_last_key(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550015")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    k1 = await _key(sm, uid, b"a")
    hdr = _hdr(create_admin_access_token(uid, with_passkey=True))
    r = await api.post(f"/admin/passkeys/{k1}/disable", headers=hdr)
    assert r.status_code == 409 and r.json()["error"] == "passkey_last_one"
    r = await api.delete(f"/admin/passkeys/{k1}", headers=hdr)
    assert r.status_code == 409 and r.json()["error"] == "passkey_last_one"
    k2 = await _key(sm, uid, b"b")
    assert (await api.post(f"/admin/passkeys/{k1}/disable", headers=hdr)).status_code == 200
    # Теперь k2 — последний рабочий: его тоже нельзя.
    r = await api.post(f"/admin/passkeys/{k2}/disable", headers=hdr)
    assert r.status_code == 409
    # Удаление — по прежнему правилу `delete_key` (H-5): пока рабочий ключ один, не удаляется
    # НИЧЕГО, даже выключенный. Для приглашённой учётки это строже, чем нужно, но безопасно.
    assert (await api.delete(f"/admin/passkeys/{k1}", headers=hdr)).status_code == 409
    k3 = await _key(sm, uid, b"c")
    assert (await api.delete(f"/admin/passkeys/{k1}", headers=hdr)).status_code == 204
    assert k3 > 0


# ---- R-35: disable гасит живую сессию; enable; reset ------------------------------------------


async def test_disable_kills_live_session_and_enable_restores_login(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550016")
    uid, _inv, token = await _enroll(api, super_hdr, "anya")
    acct_id = await _account_id(sm, uid)
    hdr = _hdr(token)
    assert (await api.get("/admin/me", headers=hdr)).status_code == 200

    r = await api.post(f"/admin/accounts/{acct_id}/disable", headers=super_hdr)
    assert r.status_code == 200 and r.json()["disabled_at"] is not None
    # Живая сессия гаснет на следующем же запросе (bump tv + belt-and-braces disabled_at).
    assert (await api.get("/admin/me", headers=hdr)).status_code == 401
    assert (await _login(api, "anya")).status_code == 401
    # `/health/deep`-предикат тоже отказывает (R-33): stale tv и отключённая учётка.
    assert await ops._is_moderator(sm, token) is False
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.token_version == 1 and u.deleted_at is None  # R-21
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_ACCOUNT_DISABLED)
    assert row.target_type == "admin_account" and row.target_id == uid

    r = await api.post(f"/admin/accounts/{acct_id}/enable", headers=super_hdr)
    assert r.status_code == 200 and r.json()["disabled_at"] is None
    assert (await api.get("/admin/me", headers=hdr)).status_code == 401  # старая сессия мертва
    fresh = await _login(api, "anya")
    assert fresh.status_code == 200 and fresh.json()["access_token"]
    assert (
        await api.get("/admin/me", headers=_hdr(fresh.json()["access_token"]))
    ).status_code == 200
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_ACCOUNT_ENABLED)
    assert row.target_id == uid
    # Не-супер на управление учётками — 403 `forbidden` (R-41). Ключ заведён и токен ключевой с
    # текущей tv (=1 после disable) — так запрос проходит гейт R-26 и упирается именно в
    # супер-предикат, а не в enrollment.
    await _key(sm, uid, b"z")
    r = await api.post(
        f"/admin/accounts/{acct_id}/disable",
        headers=_hdr(create_admin_access_token(uid, token_version=1, with_passkey=True)),
    )
    assert r.status_code == 403 and r.json()["error"] == "forbidden"


async def test_pending_token_path_checks_disabled_at(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-32: отключение в окне pending-токена не даёт сессии."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550017")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    await _key(sm, uid, b"a")
    pending = (await _login(api, "anya")).json()["pending_token"]
    acct_id = await _account_id(sm, uid)
    assert (
        await api.post(f"/admin/accounts/{acct_id}/disable", headers=super_hdr)
    ).status_code == 200
    r = await api.post("/admin/passkeys/verify/begin", headers=_hdr(pending))
    assert r.status_code == 401
    bad = {"credential": {"id": "x", "rawId": "eA", "response": {}, "type": "public-key"}}
    r = await api.post("/admin/passkeys/verify/finish", headers=_hdr(pending), json=bad)
    assert r.status_code == 401


async def test_reset_disables_keys_clears_password_and_reenrolls_same_user(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-30/R-31: reset → ключи off, пароль NULL, tv bump, инвайт с account_id; повторный accept
    задаёт новый пароль на ТУ ЖЕ учётку (логин фиксирован), user_id не меняется."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550018")
    uid, _inv, token = await _enroll(api, super_hdr, "anya")
    k1 = await _key(sm, uid, b"a")
    acct_id = await _account_id(sm, uid)

    r = await api.post(f"/admin/accounts/{acct_id}/reset", headers=super_hdr)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["account"]["password_set"] is False and body["account"]["disabled_at"]
    assert body["account"]["passkeys_enabled_count"] == 0
    assert body["invite"]["account_id"] == acct_id and body["invite"]["token"]
    new_token = body["invite"]["token"]
    assert (await api.get("/admin/me", headers=_hdr(token))).status_code == 401
    assert (await _login(api, "anya")).status_code == 401
    async with sm() as s:
        k = await s.get(AdminPasskey, k1)
        assert k is not None and k.disabled_at is not None
        acct = await s.get(AdminAccount, acct_id)
        assert acct is not None and acct.password_hash is None
    (row,) = await _audit(sm, AdminAuditAction.ADMIN_ACCOUNT_RESET)
    assert row.target_id == uid
    # Токен reset-инвайта в списке не виден.
    assert new_token not in (await api.get("/admin/invites", headers=super_hdr)).text

    prev = await api.post("/admin/invites/preview", json={"token": new_token})
    assert prev.status_code == 200 and prev.json()["login"] == "anya"
    # Чужой логин на re-enroll — 409, инвайт не сгорает.
    r = await _accept(api, new_token, "someone", password=_PW2)
    assert r.status_code == 409 and r.json()["error"] == "login_mismatch"
    r = await _accept(api, new_token, "anya", password=_PW2)
    assert r.status_code == 201, r.text
    me = (await api.get("/admin/me", headers=_hdr(r.json()["access_token"]))).json()
    assert me["user_id"] == uid and me["must_enroll_passkey"] is True
    assert (await _login(api, "anya", _PW)).status_code == 401  # старый пароль
    assert (await _login(api, "anya", _PW2)).status_code == 200
    async with sm() as s:
        accounts = list(await s.scalars(select(AdminAccount)))
        assert len(accounts) == 1 and accounts[0].disabled_at is None
        users = list(await s.scalars(select(User).where(User.phone.like("admin:%"))))
        assert len(users) == 1
    lst = (await api.get("/admin/accounts", headers=super_hdr)).json()
    assert len(lst) == 1 and lst[0]["password_set"] is True and lst[0]["no_passkey_since"]
    assert lst[0]["last_login_at"] is not None and lst[0]["last_login_ip"]


# ---- Периферия: псевдонимизация, публичный профиль, «Люди», event loop -----------------------


async def test_pseudonymize_phones_skips_admin_rows(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """R-21: даже с выставленным deleted_at (сервис так не делает — это страховка) строка
    оператора не переписывается в pseudo:… и не теряет имя."""
    from app.core.config import Settings

    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            User(
                phone="admin:anya",
                name="Аня",
                is_moderator=True,
                deleted_at=now - timedelta(days=31),
            )
        )
        s.add(User(phone="+79995550019", name="Оля", deleted_at=now - timedelta(days=31)))
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        phone_hash_salt="test-salt",
        phone_pseudonymize_days=30,
        phone_hash_ttl_days=365,
    )
    assert await retention.pseudonymize_phones(sm, settings=settings) == 1
    async with sm() as s:
        admin = await s.scalar(select(User).where(User.phone == "admin:anya"))
        assert admin is not None and admin.name == "Аня"
        assert await s.scalar(select(User).where(User.phone == "+79995550019")) is None


async def test_public_profile_and_items_404_for_admin_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-56: админ-строка не перечисляется через публичный профиль (тот же 404, что и opt-out)."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550020")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    viewer = await _user(sm, "+79995550021")
    other = await _user(sm, "+79995550022")
    hdr = _hdr(create_access_token(viewer))
    missing = await api.get("/users/999999/public", headers=hdr)
    for path in (f"/users/{uid}/public", f"/users/{uid}/items"):
        r = await api.get(path, headers=hdr)
        assert r.status_code == 404 and r.text == missing.text, path
    assert (await api.get(f"/users/{other}/public", headers=hdr)).status_code == 200


async def test_public_profile_visible_for_moderator_with_real_phone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Ревью 14 C-1 / прод-линия 16 H-2: критерий «учётка CRM» — префикс `admin:`, а НЕ флаг
    `is_moderator`. Владелец раздаёт вещи с личного аккаунта, у которого флаг стоит; по флагу
    его профиль уходил в «Профиль недоступен» у всех живых юзеров. Реальный телефон +
    `public_hidden=False` → 200 и на профиле, и на вещах."""
    owner = await _moderator(sm, "+79995550030")  # is_moderator=True, обычный номер
    viewer = await _user(sm, "+79995550031")
    hdr = _hdr(create_access_token(viewer))
    assert not is_admin_phone("+79995550030")
    profile = await api.get(f"/users/{owner}/public", headers=hdr)
    assert profile.status_code == 200, profile.text
    assert profile.json()["id"] == owner
    assert (await api.get(f"/users/{owner}/items", headers=hdr)).status_code == 200


async def test_liquidity_cohort_counts_neither_owner_moderator_nor_admin_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Главная метрика MVP (% вещей, нашедших хозяина за 72 ч) считает только вещи людей в
    счёте (`activity.counted_where`). Решение владельца 12.10 №4 (D-183, шаг 3а): модераторы
    пользователями не считаются нигде, поэтому вещь владельца-модератора с реальным телефоном
    выпадает так же, как вещь учётки CRM (до 3а — ревью 14 W-1 её оставляло)."""
    from app.models.category import Category
    from app.models.enums import ItemStatus
    from app.models.item import Item

    sid, super_hdr = await _super(sm, monkeypatch, "+79995550035")
    crm_uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    plain_uid = await _user(sm, "+79995550036")
    async with sm() as s, s.begin():
        cat = Category(key="LIQ_ADMIN_TEST", name="Куртки", base_price_points=10)
        s.add(cat)
        await s.flush()
        for uid in (sid, crm_uid, plain_uid):
            u = await s.get(User, uid)
            assert u is not None
            u.city = "moscow"
            s.add(
                Item(
                    owner_id=uid,
                    category_id=cat.id,
                    title="Куртка",
                    price_points=10,
                    photos=["k.jpg"],
                    status=ItemStatus.ACTIVE,
                    activated_at=datetime.now(UTC),
                )
            )
    r = await api.get("/admin/analytics/liquidity", headers=super_hdr)
    assert r.status_code == 200, r.text
    assert sum(row["items_activated"] for row in r.json()) == 1


async def test_crm_token_is_refused_outside_admin(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security M-3 (R-60 в TECHDEBT T-13): токен именной учётки — только в `/admin/*`. Вне —
    403 `forbidden`: иначе `DELETE /users/me` ставил бы `deleted_at` на строку оператора, и
    учётка умирала бы навсегда. Супер-админ (обычный телефон) под гард не попадает."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550032")
    uid, _inv, tok = await _enroll(api, super_hdr, "anya")
    hdr = _hdr(tok)
    gone = await api.delete("/users/me", headers=hdr)
    assert gone.status_code == 403 and gone.json()["error"] == "forbidden", gone.text
    assert (await api.get("/users/me", headers=hdr)).status_code == 403
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.deleted_at is None
    # В админке та же сессия живёт (allowlist enrollment).
    assert (await api.get("/admin/me", headers=hdr)).status_code == 200
    # Владелец с реальным телефоном — по-прежнему и в приложении, и в CRM.
    assert (await api.get("/users/me", headers=super_hdr)).status_code == 200


async def test_first_passkey_kills_password_session(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ревью 14 W-2 / security L-1 (R-27 серверно): первый рабочий ключ приглашённой учётки
    бампает `tv` в той же транзакции — сессия одного пароля не заводит второй ключ. У супера
    (D-87) сессия после ключа жива, как была."""
    from app.api import admin as admin_api

    sid, super_hdr = await _super(sm, monkeypatch, "+79995550033")
    _uid, _inv, tok = await _enroll(api, super_hdr, "anya")
    hdr = _hdr(tok)
    tags = iter((b"one", b"two", b"three"))

    async def fake_finish(
        session: AsyncSession, _redis: Any, _s: Any, *, user_id: int, credential: Any, label: str
    ) -> AdminPasskey:
        tag = next(tags)
        key = AdminPasskey(
            user_id=user_id,
            credential_id=b"cred-" + tag,
            public_key=b"pub-" + tag,
            sign_count=0,
            backed_up=True,
            label=label,
        )
        session.add(key)
        await session.flush()
        return key

    monkeypatch.setattr(admin_api.passkey_service, "register_finish", fake_finish)
    body = {"label": "Ключ", "credential": {}}
    done = await api.post("/admin/passkeys/register/finish", json=body, headers=hdr)
    assert done.status_code == 201, done.text
    # Старый pwd-токен мёртв везде, включая enrollment-allowlist.
    assert (await api.post("/admin/passkeys/register/begin", headers=hdr)).status_code == 401
    assert (await api.get("/admin/me", headers=hdr)).status_code == 401
    # Супер-путь не тронут: ключ заведён, сессия жива.
    assert (
        await api.post("/admin/passkeys/register/finish", json=body, headers=super_hdr)
    ).status_code == 201
    assert (await api.get("/admin/me", headers=super_hdr)).status_code == 200
    async with sm() as s:
        assert (await s.get(User, sid)) is not None


async def test_invite_label_rejects_contacts(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-10 / security L-3: подпись живёт в `admin_audit_log.reason` три года — телефон/почта
    туда не попадают (422), имя человека — проходит."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550034")
    for bad in ("+7 999 123-45-67", "anya@example.com", "Аня 89991234567"):
        r = await api.post("/admin/invites", json={"label": bad}, headers=super_hdr)
        assert r.status_code == 422, (bad, r.text)
    ok = await api.post("/admin/invites", json={"label": "Аня из 3-й группы"}, headers=super_hdr)
    assert ok.status_code == 201, ok.text


async def test_people_list_hides_admin_rows_by_default(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-59 (минимум): в «Людях» операторы спрятаны, как посевные; тумблер возвращает."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550023")
    uid, _inv, _tok = await _enroll(api, super_hdr, "anya")
    await _user(sm, "+79995550024")
    rows = (await api.get("/admin/users", headers=super_hdr)).json()
    assert uid not in {row["id"] for row in rows}
    rows = (await api.get("/admin/users", params={"seed": "true"}, headers=super_hdr)).json()
    assert uid in {row["id"] for row in rows}


async def test_event_loop_stays_responsive_under_login_storm(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-11: 20 параллельных входов с неверным паролем — scrypt в потоках под семафором,
    `GET /health` тем временем отвечает быстро; `asyncio.to_thread` вызван на каждый вход."""
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550025")
    await _enroll(api, super_hdr, "anya")
    monkeypatch.setattr(get_settings(), "admin_login_ip_per_window", 1000)
    monkeypatch.setattr(get_settings(), "admin_login_login_per_window", 1000)
    calls = 0
    real = asyncio.to_thread

    async def spy(fn: Any, /, *args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return await real(fn, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", spy)
    storm = [asyncio.create_task(_login(api, "anya", "wrong password here")) for _ in range(20)]
    await asyncio.sleep(0.05)  # шторм уже в работе
    t = time.perf_counter()
    h = await api.get("/health")
    health_latency = time.perf_counter() - t
    results = await asyncio.gather(*storm)
    assert h.status_code == 200
    assert all(r.status_code == 401 for r in results)
    assert calls == 20
    # 20 × ~150 мс scrypt при 4 потоках ≈ 0.75 с работы; health не должен ждать её конца.
    # Порог — ×4 от локального (0.5 с), чтобы не флапать на CI-раннере (ревью 14 N-10): смысл
    # проверки — «loop не заблокирован на всё время шторма», а не точная задержка.
    assert health_latency < 2.0, f"/health took {health_latency:.3f}s during the login storm"
