"""D-151: одноразовые промокоды на баллы.

Что проверяется и почему:
  · баланс остаётся Σ журнала (инвариант №1), PROMO > 0, одна строка на код;
  · ЕДИНЫЙ 400 на все содержательные отказы — иначе ручка оракул существования кода;
  · гонка двух погашений одного кода → ровно одна строка PROMO;
  · пожизненный и суточный лимиты — под локами;
  · попытки: окна, блок после 10 неудач, подсеть;
  · код нигде не хранится открыто, полный код отдаётся один раз;
  · CRM — только супер-админ, аудит без кода.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, create_admin_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import AdminAuditAction, PointsTxType
from app.models.points_transaction import PointsTransaction
from app.models.promo_code import PromoCode
from app.models.user import User
from app.services import points_service, promo_service

_phones = itertools.count(1)
_KEY = "promo-test-hmac-key-0123456789abcdef"
_INVALID = {"error": "promo_invalid", "message": "Промокод недействителен.", "status_code": 400}


@pytest.fixture(autouse=True)
def promo_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "promo_enabled", True)
    monkeypatch.setattr(s, "promo_code_hmac_key", _KEY)
    monkeypatch.setattr(s, "promo_code_max_points", 20)
    monkeypatch.setattr(s, "promo_code_ttl_days", 30)
    monkeypatch.setattr(s, "promo_min_account_age_hours", 1)
    monkeypatch.setattr(s, "promo_user_lifetime_max_points", 100)
    monkeypatch.setattr(s, "promo_daily_emission_max_points", 100)
    monkeypatch.setattr(s, "promo_attempts_user_per_hour", 5)
    monkeypatch.setattr(s, "promo_attempts_user_per_day", 20)
    monkeypatch.setattr(s, "promo_attempts_subnet_per_hour", 20)
    monkeypatch.setattr(s, "promo_fail_block_threshold", 10)
    monkeypatch.setattr(s, "promo_fail_block_hours", 24)


def _loose_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Для тестов, которые гасят много кодов подряд и проверяют НЕ окна попыток."""
    s = get_settings()
    monkeypatch.setattr(s, "promo_attempts_user_per_hour", 1000)
    monkeypatch.setattr(s, "promo_attempts_user_per_day", 1000)
    monkeypatch.setattr(s, "promo_attempts_subnet_per_hour", 1000)
    monkeypatch.setattr(s, "promo_fail_block_threshold", 1000)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    age: timedelta = timedelta(days=3),
    moderator: bool = False,
    name: str = "Оля",
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=name, is_moderator=moderator, created_at=datetime.now(UTC) - age)
        s.add(u)
        await s.flush()
        return u.id


async def _super(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> tuple[int, dict[str, str]]:
    uid = await _user(sm, "+79990000001", moderator=True, name="Владелец")
    monkeypatch.setattr(get_settings(), "admin_password", "test-admin-password-abcdef")
    monkeypatch.setattr(get_settings(), "admin_user_id", uid)
    return uid, {"Authorization": f"Bearer {create_admin_access_token(uid)}"}


async def _mint(
    sm: async_sessionmaker[AsyncSession], points: int = 10, *, creator: int | None = None
) -> tuple[int, str]:
    """Код прямо сервисом (без HTTP) — для тестов погашения."""
    s = get_settings()
    if creator is None:
        async with sm() as ses, ses.begin():
            u = User(phone=f"+7988{next(_phones):07d}", is_moderator=True)
            ses.add(u)
            await ses.flush()
            creator = u.id
    created = await promo_service.create(
        sm, s, points=points, moderator_id=creator, moderator_ip="127.0.0.1"
    )
    return created.code.id, created.display


async def _ledger(sm: async_sessionmaker[AsyncSession], uid: int) -> list[PointsTransaction]:
    async with sm() as s:
        return list(
            await s.scalars(select(PointsTransaction).where(PointsTransaction.user_id == uid))
        )


async def _redeem(api: httpx.AsyncClient, uid: int, code: str) -> httpx.Response:
    return await api.post("/promo/redeem", json={"code": code}, headers=_auth(uid))


# ---- погашение -------------------------------------------------------------------------------


async def test_redeem_success_balance_is_ledger_sum(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79991110001")
    _, code = await _mint(sm, 15)
    r = await _redeem(api, uid, code)
    assert r.status_code == 200, r.text
    assert r.json() == {"points": 15, "balance": 15}
    rows = await _ledger(sm, uid)
    assert [(t.type, t.amount) for t in rows] == [(PointsTxType.PROMO, 15)]
    async with sm() as s:
        assert await points_service.get_balance(s, uid) == sum(t.amount for t in rows) == 15
        pc = await s.scalar(select(PromoCode))
        assert pc is not None and pc.redeemed_by_id == uid and pc.redeemed_at is not None
        ev = await s.scalar(
            select(AnalyticsEvent).where(AnalyticsEvent.event_type == "promo_redeemed")
        )
        assert ev is not None and ev.props == {"points": 15}
    assert rows[0].idempotency_key == f"promo:{pc.id}"


async def test_normalization_dashes_case_spaces(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79991110002")
    _, code = await _mint(sm, 5)
    messy = "  " + code.lower().replace("-", " - ") + " "
    assert len(messy) <= 32
    r = await _redeem(api, uid, messy)
    assert r.status_code == 200, r.text
    assert promo_service.normalize("ab-cd ef–gh") == "ABCDEFGH"


async def test_repeat_and_foreign_redeem_single_400(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79991110003")
    b = await _user(sm, "+79991110004")
    _, code = await _mint(sm, 5)
    assert (await _redeem(api, a, code)).status_code == 200
    again = await _redeem(api, a, code)
    other = await _redeem(api, b, code)
    unknown = await _redeem(api, b, "ZZZZ-ZZZZ-ZZZZ")
    garbage = await _redeem(api, b, "hello")
    for r in (again, other, unknown, garbage):
        assert r.status_code == 400 and r.json() == _INVALID
    assert len(await _ledger(sm, a)) == 1 and await _ledger(sm, b) == []


async def test_expired_and_revoked_single_400(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _loose_limits(monkeypatch)
    uid = await _user(sm, "+79991110005")
    exp_id, expired = await _mint(sm, 5)
    rev_id, revoked = await _mint(sm, 5)
    async with sm() as s, s.begin():
        await s.execute(
            update(PromoCode)
            .where(PromoCode.id == exp_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    await promo_service.revoke(sm, code_id=rev_id, moderator_id=1, moderator_ip=None)
    for code in (expired, revoked):
        r = await _redeem(api, uid, code)
        assert r.status_code == 400 and r.json() == _INVALID
    assert await _ledger(sm, uid) == []


async def test_moderator_cannot_redeem(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79991110006", moderator=True)
    _, code = await _mint(sm, 5)
    r = await _redeem(api, mod, code)
    assert r.status_code == 400 and r.json() == _INVALID
    assert await _ledger(sm, mod) == []


async def test_young_account_rejected(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79991110007", age=timedelta(minutes=30))
    _, code = await _mint(sm, 5)
    r = await _redeem(api, uid, code)
    assert r.status_code == 400 and r.json() == _INVALID
    # тот же код после взросления аккаунта — годен (отказ не сжёг код)
    async with sm() as s, s.begin():
        await s.execute(
            update(User)
            .where(User.id == uid)
            .values(created_at=datetime.now(UTC) - timedelta(hours=2))
        )
    assert (await _redeem(api, uid, code)).status_code == 200


async def test_lifetime_cap(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _loose_limits(monkeypatch)
    monkeypatch.setattr(get_settings(), "promo_user_lifetime_max_points", 30)
    uid = await _user(sm, "+79991110008")
    codes = [(await _mint(sm, 10))[1] for _ in range(4)]
    for c in codes[:3]:
        assert (await _redeem(api, uid, c)).status_code == 200
    r = await _redeem(api, uid, codes[3])
    assert r.status_code == 400 and r.json() == _INVALID
    async with sm() as s:
        assert await points_service.get_balance(s, uid) == 30


async def test_daily_emission_cap_across_users(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _loose_limits(monkeypatch)
    monkeypatch.setattr(get_settings(), "promo_daily_emission_max_points", 25)
    a = await _user(sm, "+79991110009")
    b = await _user(sm, "+79991110010")
    c1, c2, c3 = [(await _mint(sm, 10))[1] for _ in range(3)]
    assert (await _redeem(api, a, c1)).status_code == 200
    assert (await _redeem(api, b, c2)).status_code == 200
    r = await _redeem(api, a, c3)
    assert r.status_code == 400 and r.json() == _INVALID
    async with sm() as s:
        assert await promo_service.today_emitted(s) == 20


async def test_daily_emission_cap_holds_under_race(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Глобальный лок эмиссии: пять параллельных погашений разными людьми при капе 20 и
    номинале 10 → ровно два проходят."""
    monkeypatch.setattr(get_settings(), "promo_daily_emission_max_points", 20)
    users = [await _user(sm, f"+7999222000{i}") for i in range(5)]
    codes = [(await _mint(sm, 10))[1] for _ in range(5)]
    results = await asyncio.gather(
        *(
            promo_service.redeem(sm, get_settings(), user_id=u, raw_code=c)
            for u, c in zip(users, codes, strict=True)
        ),
        return_exceptions=True,
    )
    ok = [r for r in results if isinstance(r, promo_service.Redeemed)]
    assert len(ok) == 2
    assert all(isinstance(r, promo_service.PromoInvalid) for r in results if r not in ok)
    async with sm() as s:
        assert await promo_service.today_emitted(s) == 20


async def test_concurrent_redeem_same_code_one_row(sm: async_sessionmaker[AsyncSession]) -> None:
    a = await _user(sm, "+79991110011")
    b = await _user(sm, "+79991110012")
    _, code = await _mint(sm, 7)
    s = get_settings()
    results = await asyncio.gather(
        promo_service.redeem(sm, s, user_id=a, raw_code=code),
        promo_service.redeem(sm, s, user_id=b, raw_code=code),
        promo_service.redeem(sm, s, user_id=a, raw_code=code),
        return_exceptions=True,
    )
    assert sum(isinstance(r, promo_service.Redeemed) for r in results) == 1
    assert sum(isinstance(r, promo_service.PromoInvalid) for r in results) == 2
    async with sm() as ses:
        n = await ses.scalar(
            select(func.count())
            .select_from(PointsTransaction)
            .where(PointsTransaction.type == PointsTxType.PROMO)
        )
    assert n == 1


# ---- попытки ---------------------------------------------------------------------------------


async def test_rate_limit_per_user_hour(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79991110013")
    for _ in range(5):
        assert (await _redeem(api, uid, "AAAA-AAAA-AAAA")).status_code == 400
    r = await _redeem(api, uid, "AAAA-AAAA-AAAA")
    assert r.status_code == 429
    body = r.json()
    assert body == {
        "error": "rate_limit_exceeded",
        "message": "Слишком много попыток. Попробуй позже.",
        "status_code": 429,
    }
    assert int(r.headers["Retry-After"]) > 0


async def test_rate_limit_holds_under_a_parallel_burst(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Security 24.09 (M-1): пачка одновременных попыток пропускает ровно лимит (5 в час), а не
    все — счётчик увеличивается атомарно, решение по уже увеличенному значению."""
    uid = await _user(sm, "+79991110019")
    results = await asyncio.gather(*(_redeem(api, uid, "AAAA-AAAA-AAAA") for _ in range(30)))
    codes = sorted(r.status_code for r in results)
    assert codes.count(400) == 5 and codes.count(429) == 25, codes


async def test_block_after_ten_failures(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "promo_attempts_user_per_hour", 1000)
    monkeypatch.setattr(s, "promo_attempts_user_per_day", 1000)
    monkeypatch.setattr(s, "promo_attempts_subnet_per_hour", 1000)
    uid = await _user(sm, "+79991110014")
    _, good = await _mint(sm, 5)
    for _ in range(10):
        assert (await _redeem(api, uid, "BBBB-BBBB-BBBB")).status_code == 400
    r = await _redeem(api, uid, good)  # даже верный код — блок
    assert r.status_code == 429 and r.json()["error"] == "rate_limit_exceeded"
    assert int(r.headers["Retry-After"]) > 23 * 3600
    assert await _ledger(sm, uid) == []
    # другой человек не задет
    other = await _user(sm, "+79991110015")
    assert (await _redeem(api, other, good)).status_code == 200


async def test_rate_limit_per_subnet(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "promo_attempts_user_per_hour", 1000)
    monkeypatch.setattr(s, "promo_attempts_user_per_day", 1000)
    monkeypatch.setattr(s, "promo_fail_block_threshold", 1000)
    monkeypatch.setattr(s, "promo_attempts_subnet_per_hour", 3)
    users = [await _user(sm, f"+7999333000{i}") for i in range(4)]
    for u in users[:3]:
        assert (await _redeem(api, u, "CCCC-CCCC-CCCC")).status_code == 400
    assert (await _redeem(api, users[3], "CCCC-CCCC-CCCC")).status_code == 429


async def test_disabled_returns_503(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79991110016")
    _, code = await _mint(sm, 5)
    monkeypatch.setattr(get_settings(), "promo_enabled", False)
    r = await _redeem(api, uid, code)
    assert r.status_code == 503
    assert r.json() == {
        "error": "promo_disabled",
        "message": "Промокоды сейчас не принимаются.",
        "status_code": 503,
    }


async def test_body_length_capped(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79991110017")
    r = await _redeem(api, uid, "A" * 33)
    assert r.status_code == 422


# ---- хранение и логи -------------------------------------------------------------------------


async def test_code_not_stored_or_logged(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    _, h = await _super(sm, monkeypatch)
    r = await api.post("/admin/promo-codes", json={"points": 5}, headers=h)
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    normalized = code.replace("-", "")
    uid = await _user(sm, "+79991110018")
    assert (await _redeem(api, uid, code)).status_code == 200
    assert (await _redeem(api, uid, code)).status_code == 400
    async with sm() as s:
        dump = []
        for table in ("promo_codes", "admin_audit_log", "analytics_events", "points_transactions"):
            rows = (await s.execute(text(f"SELECT * FROM {table}"))).all()  # noqa: S608
            dump.append(repr(rows))
        pc = await s.scalar(select(PromoCode))
    blob = "\n".join(dump)
    assert normalized not in blob and code not in blob
    assert pc is not None and len(pc.code_hash) == 64 and pc.code_last4 == normalized[-4:]
    assert normalized not in caplog.text and code not in caplog.text


# ---- CRM -------------------------------------------------------------------------------------


async def test_admin_non_superadmin_forbidden(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _super(sm, monkeypatch)
    mod = await _user(sm, "+79991110019", moderator=True)
    h = {"Authorization": f"Bearer {create_admin_access_token(mod)}"}
    plain = _auth(await _user(sm, "+79991110020"))
    for hdr in (h, plain):
        assert (
            await api.post("/admin/promo-codes", json={"points": 5}, headers=hdr)
        ).status_code == 403
        assert (await api.get("/admin/promo-codes", headers=hdr)).status_code == 403
        assert (await api.post("/admin/promo-codes/1/revoke", headers=hdr)).status_code == 403


async def test_admin_create_list_revoke_audit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    sid, h = await _super(sm, monkeypatch)
    r = await api.post("/admin/promo-codes", json={"points": 21}, headers=h)
    assert r.status_code == 422
    assert (await api.post("/admin/promo-codes", json={"points": 0}, headers=h)).status_code == 422

    r = await api.post("/admin/promo-codes", json={"points": 12}, headers=h)
    assert r.status_code == 201, r.text
    created = r.json()
    assert set(created) == {"id", "code", "last4", "points", "expires_at", "created_at"}
    code = created["code"]
    # Security 24.09 (M-2): ответ с полным кодом не кэшируется ни браузером, ни прокси.
    assert r.headers["Cache-Control"] == "no-store"
    assert len(code) == 14 and code.count("-") == 2
    assert all(ch in promo_service.ALPHABET for ch in code.replace("-", ""))
    assert created["last4"] == code[-4:] and created["points"] == 12
    exp = datetime.fromisoformat(created["expires_at"])
    assert timedelta(days=29, hours=23) < exp - datetime.now(UTC) <= timedelta(days=30)

    r2 = await api.post("/admin/promo-codes", json={"points": 3}, headers=h)
    second = r2.json()

    lst = await api.get("/admin/promo-codes", headers=h)
    assert lst.status_code == 200
    body = lst.json()
    assert body["total"] == 2 and body["daily_cap"] == 100 and body["enabled"] is True
    assert body["today_emitted"] == 0
    assert code not in lst.text and code.replace("-", "") not in lst.text
    row = next(i for i in body["items"] if i["id"] == created["id"])
    assert row["status"] == "active" and row["created_by_name"] == "Владелец"
    assert "code" not in row

    uid = await _user(sm, "+79991110021", name="Маша")
    assert (await _redeem(api, uid, code)).status_code == 200
    body = (await api.get("/admin/promo-codes?status=redeemed", headers=h)).json()
    assert [i["id"] for i in body["items"]] == [created["id"]]
    assert body["items"][0]["redeemed_by_id"] == uid
    assert body["items"][0]["redeemed_by_name"] == "Маша"
    assert body["today_emitted"] == 12

    # погашенный не отзывается
    r = await api.post(f"/admin/promo-codes/{created['id']}/revoke", headers=h)
    assert r.status_code == 409 and r.json()["status_code"] == 409

    r = await api.post(f"/admin/promo-codes/{second['id']}/revoke", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "revoked" and r.json()["revoked_at"]
    # повтор — тихий, без второй строки журнала
    assert (
        await api.post(f"/admin/promo-codes/{second['id']}/revoke", headers=h)
    ).status_code == 200
    assert (await api.post("/admin/promo-codes/999999/revoke", headers=h)).status_code == 404

    active = (await api.get("/admin/promo-codes?status=active", headers=h)).json()
    assert active["total"] == 0
    revoked = (await api.get("/admin/promo-codes?status=revoked", headers=h)).json()
    assert [i["id"] for i in revoked["items"]] == [second["id"]]
    assert (await api.get("/admin/promo-codes?status=bogus", headers=h)).status_code == 422

    async with sm() as s:
        audit = list(await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id)))
    assert [a.action for a in audit] == [
        AdminAuditAction.PROMO_CODE_CREATED,
        AdminAuditAction.PROMO_CODE_CREATED,
        AdminAuditAction.PROMO_CODE_REVOKED,
    ]
    assert audit[0].moderator_id == sid and audit[0].amount == 12
    assert audit[0].reason == f"last4={created['last4']}" and audit[0].moderator_ip
    assert audit[2].target_id == second["id"]


async def test_admin_list_expired_filter(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, h = await _super(sm, monkeypatch)
    cid = (await api.post("/admin/promo-codes", json={"points": 2}, headers=h)).json()["id"]
    async with sm() as s, s.begin():
        await s.execute(
            update(PromoCode)
            .where(PromoCode.id == cid)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    body = (await api.get("/admin/promo-codes?status=expired", headers=h)).json()
    assert [(i["id"], i["status"]) for i in body["items"]] == [(cid, "expired")]


async def test_list_hidden_when_disabled_flag_reports(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, h = await _super(sm, monkeypatch)
    monkeypatch.setattr(get_settings(), "promo_enabled", False)
    body = (await api.get("/admin/promo-codes", headers=h)).json()
    assert body["enabled"] is False


# ---- конфиг ----------------------------------------------------------------------------------


def _prod(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "item_geo_secret": "y" * 40,
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
        "admin_password": "a-very-long-admin-password",
    }
    base.update(over)
    return base


def test_prod_enabled_without_key_fails() -> None:
    with pytest.raises(ValueError, match="PROMO_CODE_HMAC_KEY"):
        Settings(_env_file=None, **_prod(promo_enabled=True))  # type: ignore[arg-type]


def test_prod_enabled_with_short_key_fails() -> None:
    """Security 24.09 (L-6): короткий ключ ловится так же, как пустой."""
    with pytest.raises(ValueError, match="at least 32"):
        Settings(_env_file=None, **_prod(promo_enabled=True, promo_code_hmac_key="short"))  # type: ignore[arg-type]


def test_prod_disabled_without_key_boots() -> None:
    Settings(_env_file=None, **_prod())  # type: ignore[arg-type]
    Settings(_env_file=None, **_prod(promo_enabled=True, promo_code_hmac_key=_KEY))  # type: ignore[arg-type]
