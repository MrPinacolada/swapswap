"""QA-прогон эпика «Деньги + инвайты + /analytics» (2026-09-07) — краевые случаи сверх R-61/AC.

Что здесь заперто и почему это не дубли соседних файлов:

1. **Граница месяца видна из Сводки, а не только из сетки** — `2026-08-31T21:30Z` попадает в
   сентябрьскую сводку и отсутствует в августовской; дата строки расходов — календарная, без tz.
2. **Ноль активных при ненулевом расходе** — источник без человека (`sms_sent`) даёт рубли, а
   делить не на кого: `per_active` и весь прогноз — `null`, ручка отвечает 200.
3. **Годовая 1000 → 83 в месяц** доезжает и до Сводки (`fixed_rub`), не только до строки.
4. **Часы: `handed_14d=0` ≠ `null`** — ноль закрывает pending и даёт прочерк; «последний месяц с
   переданными» при всех нулях — `null`, Сводка не падает.
5. **Логин в верхнем регистре и с пробелами** входит в ту же учётку, и окно на логин у `ANYA` /
   `anya` / ` Anya ` общее — иначе перебор обходил бы лимит регистром.
6. **Супер-путь с явным `login: null`** — прежний ответ, `tv` в токене, без `must_enroll`.
7. **Приглашённый с ключом на супер-ручках** — 403 `forbidden` на чтение и запись (AC-24, бэк).
8. **Учётка CRM не «активна за 30 дней»** в отчёте о себестоимости (AC-25; с D-183 шаг 3а —
   `services/activity.py`, прежний `money._active_30d` удалён).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token, create_admin_access_token
from app.models.acquisition_spend import AcquisitionSpend
from app.models.admin_passkey import AdminPasskey
from app.models.analytics_event import AnalyticsEvent
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import money, money_monthly
from app.services.fx import FxRate

RATE = FxRate(rate=100.0, source="override", at=None, markup_pct=0.0)
NOW = datetime(2026, 9, 7, 9, 0, tzinfo=UTC)  # 7 сентября 12:00 MSK
_SUPER_PASSWORD = "test-admin-password-abcdef"
_PW = "correct horse battery staple"


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _super(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, phone: str
) -> tuple[int, dict[str, str]]:
    uid = await _user(sm, phone, is_moderator=True, name="Владелец")
    monkeypatch.setattr(get_settings(), "admin_password", _SUPER_PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", uid)
    return uid, _hdr(create_admin_access_token(uid))


async def _enroll(api: httpx.AsyncClient, super_hdr: dict[str, str], login: str) -> tuple[int, str]:
    inv = await api.post("/admin/invites", json={"label": login}, headers=super_hdr)
    assert inv.status_code == 201, inv.text
    r = await api.post(
        "/admin/invites/accept",
        json={
            "token": inv.json()["token"],
            "login": login,
            "display_name": "Аня",
            "password": _PW,
            "consent": True,
        },
    )
    assert r.status_code == 201, r.text
    me = await api.get("/admin/me", headers=_hdr(r.json()["access_token"]))
    return me.json()["user_id"], r.json()["access_token"]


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


async def _tryon(sm: async_sessionmaker, uid: int, at: datetime) -> None:
    """Примерка как в проде: строка результата (расход fashn) и списание из журнала (по нему —
    «активный», D-183 шаг 3а)."""
    from app.models.enums import CreditWallet, TryonCreditType
    from app.models.tryon_credit import TryonCredit

    async with sm() as s, s.begin():
        key = f"t/{at.timestamp()}"
        s.add(TryOnResult(user_id=uid, item_id=None, result_key=key, created_at=at))
        s.add(
            TryonCredit(
                user_id=uid,
                wallet=CreditWallet.TRYON,
                type=TryonCreditType.SPEND,
                amount=-1,
                idempotency_key=f"edges-{uid}-{key}",
                created_at=at,
            )
        )


# ── 1. граница месяца в Сводке ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_граница_месяца_доезжает_до_сводки(sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79990000301")
    await _tryon(sm, uid, datetime(2026, 8, 31, 21, 30, tzinfo=UTC))  # 1 сентября 00:30 MSK
    async with sm() as s, s.begin():
        s.add(AcquisitionSpend(spent_on=date(2026, 8, 31), channel="vk_ads", money_rub=700))
        s.add(AcquisitionSpend(spent_on=date(2026, 9, 1), channel="vk_ads", money_rub=300))
    async with sm() as s:
        aug = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        sep = await money_monthly.summary(s, get_settings(), RATE, month="2026-09", now=NOW)
    assert aug.month_now["active_users"] == 0 and aug.month_now["variable_rub"] == 0.0
    assert sep.month_now["active_users"] == 1
    # Вызов примерки — кредиты режима (balanced = 2), волна 0 SWAP 2.0.
    assert sep.month_now["variable_rub"] == pytest.approx(sep.rates.tryon_call_rub, abs=0.02)
    assert sep.top_feature is not None and sep.top_feature["key"] == "tryon_feed"
    # Дата строки расходов — календарная: 31.08 в августе, 01.09 — в сентябре.
    assert aug.month_now["acq_rub"] == 700 and sep.month_now["acq_rub"] == 300


# ── 2. ноль активных при ненулевом расходе ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_расход_без_активных_не_делится(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    mod = await _user(sm, "+79990000302", is_moderator=True)
    async with sm() as s, s.begin():
        for _ in range(3):
            s.add(
                AnalyticsEvent(
                    event_type="sms_sent", created_at=datetime(2026, 8, 10, 12, tzinfo=UTC)
                )
            )
    r = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "2026-08"})
    assert r.status_code == 200, r.text
    m = r.json()["month_now"]
    assert m["active_users"] == 0
    assert m["variable_rub"] > 0 and m["total_rub"] > 0
    assert m["per_active_rub"] is None and m["variable_per_active_rub"] is None
    assert m["fixed_share_pct"] is not None  # делитель — всего в месяц, он есть
    for row in r.json()["forecast"]:
        assert row["active_users"] == 0
        assert row["variable_rub"] is None and row["total_rub"] is None
        assert row["per_active_rub"] is None
    top = r.json()["top_feature"]
    assert top is not None and top["key"] == "login_code" and top["calls"] == 3
    # Капитал не задан → срок жизни — прочерк, а не ошибка.
    assert r.json()["runway"]["runway_months"] is None


# ── 3. годовая 1000 → 83 ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_годовая_тысяча_это_83_в_месяц_и_в_сводке(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    mod = await _user(sm, "+79990000303", is_moderator=True)
    r = await api.post(
        "/admin/money/fixed-costs",
        headers=_auth(mod),
        json={"title": "Домен", "period": "yearly", "amount_rub": 1000},
    )
    assert r.status_code == 201 and r.json()["monthly_rub"] == 83
    lst = (await api.get("/admin/money/fixed-costs", headers=_auth(mod))).json()
    assert lst["monthly_total_rub"] == 83 and lst["empty"] is False
    s = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "2026-08"})
    assert s.status_code == 200
    assert s.json()["month_now"]["fixed_rub"] == 83
    assert s.json()["month_now"]["fixed_costs_empty"] is False


# ── 4. часы: 0 ≠ null ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_часы_ноль_и_пусто_различаются(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    mod = await _user(sm, "+79990000304", is_moderator=True)
    old = (datetime.now(UTC).date() - timedelta(days=20)).isoformat()
    zero = await api.post(
        "/admin/money/hours",
        headers=_auth(mod),
        json={"worked_on": old, "activity": "pickup_trip", "hours": 2, "handed_14d": 0},
    )
    empty = await api.post(
        "/admin/money/hours",
        headers=_auth(mod),
        json={"worked_on": old, "activity": "moderation", "hours": 1},
    )
    assert zero.status_code == 201 and empty.status_code == 201
    assert zero.json()["pending"] is False and zero.json()["hours_per_handed"] is None
    assert empty.json()["pending"] is True and empty.json()["hours_per_handed"] is None
    lst = (await api.get("/admin/money/hours", headers=_auth(mod))).json()
    assert lst["totals"]["pending_rows"] == 1
    assert lst["totals"]["handed_14d"] == 0 and lst["totals"]["hours_per_handed"] is None
    # Сводка: «переданных > 0» нет ни в одном месяце → last_month — прочерк, ручка живая.
    s = await api.get("/admin/money/summary", headers=_auth(mod))
    assert s.status_code == 200, s.text
    h = s.json()["hours"]
    assert h["pending_rows"] == 1 and h["hours_per_handed"] is None
    assert h["hours_per_handed_last_month"] is None and h["last_month_with_handed"] is None
    # CSV «Часы» — те же прочерки пустыми ячейками, ноль — нулём.
    csv = (await api.get("/admin/money/hours/export.csv", headers=_auth(mod))).content.decode(
        "utf-8-sig"
    )
    lines = csv.split("\r\n")
    assert any(";0;" in ln for ln in lines[1:3]) and any(";;" in ln for ln in lines[1:3])


# ── 5. логин: регистр и пробелы ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_логин_в_верхнем_регистре_это_та_же_учётка(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550101")
    uid, _tok = await _enroll(api, super_hdr, "anya")
    r = await api.post("/admin/login", json={"login": "  ANYA ", "password": _PW})
    assert r.status_code == 200, r.text
    assert r.json()["must_enroll_passkey"] is True and r.json()["access_token"]
    me = (await api.get("/admin/me", headers=_hdr(r.json()["access_token"]))).json()
    assert me["user_id"] == uid and me["login"] == "anya"
    # Окно на логин общее для всех написаний — регистр не обходит лимит (R-19).
    monkeypatch.setattr(get_settings(), "admin_login_ip_per_window", 100)
    monkeypatch.setattr(get_settings(), "admin_login_login_per_window", 3)
    codes = [
        (await api.post("/admin/login", json={"login": v, "password": "wrong " * 3})).status_code
        for v in ("ANYA", " Anya ", "anya")
    ]
    assert codes == [401, 401, 429], codes


# ── 6. супер-путь с явным login: null ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_супер_с_явным_login_null(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    import jwt as pyjwt

    sid, _ = await _super(sm, monkeypatch, "+79995550102")
    r = await api.post("/admin/login", json={"login": None, "password": _SUPER_PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mfa_required"] is False and body["must_enroll_passkey"] is False
    assert body["pending_token"] is None and body["access_token"]
    payload = pyjwt.decode(body["access_token"], options={"verify_signature": False})
    assert payload["tv"] == 0 and int(payload["sub"]) == sid
    # Пустая строка логина — это НЕ супер-путь, а именная учётка «», и она не существует → 401.
    e = await api.post("/admin/login", json={"login": "", "password": _SUPER_PASSWORD})
    assert e.status_code == 401 and e.json()["error"] == "invalid_credentials"


# ── 7. приглашённый с ключом на супер-ручках ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_приглашённый_с_ключом_не_супер(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sid, super_hdr = await _super(sm, monkeypatch, "+79995550103")
    uid, _tok = await _enroll(api, super_hdr, "anya")
    await _key(sm, uid, b"a")
    hdr = _hdr(create_admin_access_token(uid, with_passkey=True))
    # Обычные модераторские ручки — открыты.
    assert (await api.get("/admin/deals", headers=hdr)).status_code == 200
    assert (await api.get("/admin/money/summary", headers=hdr)).status_code == 200
    for method, path in (
        ("GET", "/admin/accounts"),
        ("GET", "/admin/invites"),
        ("POST", "/admin/invites"),
        ("POST", "/admin/accounts/1/enable"),
        ("POST", "/admin/accounts/1/reset"),
    ):
        r = await api.request(method, path, headers=hdr, json={"label": "x"})
        assert r.status_code == 403 and r.json()["error"] == "forbidden", (path, r.text)


# ── 8. учётка CRM не активна за 30 дней в отчёте себестоимости ──────────────────────────────


@pytest.mark.asyncio
async def test_учётка_crm_не_активна_за_30_дней(sm: async_sessionmaker) -> None:
    """D-183, шаг 3а: «активный» здесь — общее правило `services/activity.py` (примерка в нём —
    списание из журнала, его пишет `_tryon`)."""
    human = await _user(sm, "+79990000305")
    crm = await _user(sm, "admin:anya", is_moderator=True)
    recent = datetime.now(UTC) - timedelta(days=2)
    await _tryon(sm, human, recent)
    await _tryon(sm, crm, recent)
    async with sm() as s:
        rep = await money.report(s, get_settings(), RATE)
        withseed = await money.report(s, get_settings(), RATE, include_seed=True)
    assert rep.active_users_30d == 1 and withseed.active_users_30d == 1
    assert crm not in [r.user_id for r in withseed.rows]
