"""SWAP 2.0, волна 6: страница оплаты на сайте и CRM (`24-wave6-spec.md` 4.6, 5.6).

Сайт: код в Telegram не выдаёт, есть ли у номера бот; аккаунт не создаётся; токен оплаты пускают
только ручки кассы. CRM: сроки видит модератор, суммы и кнопки — супер-админ; ручной период
стыкуется и не идёт в выручку; оплаченный отзывается только возвратом; формула возврата 1.6.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.enums import AdminAuditAction, PaymentStatus, TelegramLinkState
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.services import billing_service, fx, tg_bot_service

SM = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "access_periods_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "tg_bot_token", "test:token")
    monkeypatch.setattr(s, "tg_bot_username", "swap_test_bot")
    monkeypatch.setattr(s, "tg_webhook_path_secret", "pathsec")
    monkeypatch.setattr(s, "tg_webhook_header_secret", "headsec")
    monkeypatch.setattr(s, "sms_provider", "dev")
    monkeypatch.setattr(s, "sms_dev_mode", True)


@pytest.fixture
def tg_sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    async def fake_api(_s: Any, method: str, payload: dict[str, Any]) -> int:
        if method == "sendMessage":
            out.append(payload)
        return 200

    monkeypatch.setattr(tg_bot_service, "_api", fake_api)
    return out


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: SM,
    phone: str,
    *,
    chat: int | None = None,
    consented: bool = True,
    mod: bool = False,
    tg_consent: bool = True,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            name="Аня",
            is_moderator=mod,
            consent_given_at=datetime.now(UTC) if consented else None,
            telegram_consent=tg_consent,
        )
        s.add(u)
        await s.flush()
        if chat is not None:
            s.add(
                TelegramLink(
                    user_id=u.id,
                    chat_id=chat,
                    state=TelegramLinkState.ACTIVE,
                    linked_at=datetime.now(UTC),
                )
            )
        return u.id


# ── сайт: код ────────────────────────────────────────────────────────────────────────────────


async def test_telegram_code_does_not_reveal_whether_the_number_has_a_bot(
    api: httpx.AsyncClient, sm: SM, tg_sent: list[dict[str, Any]]
) -> None:
    await _user(sm, "+79996680001", chat=8001)
    await _user(sm, "+79996680003", chat=8003, tg_consent=False)
    r1 = await api.post("/billing/site/code", json={"phone": "+79996680001", "via": "telegram"})
    r2 = await api.post("/billing/site/code", json={"phone": "+79996680002", "via": "telegram"})
    r3 = await api.post("/billing/site/code", json={"phone": "+79996680003", "via": "telegram"})
    assert r1.status_code == r2.status_code == r3.status_code == 200
    assert (
        r1.json()
        == r2.json()
        == r3.json()
        == {
            "resend_in": 60,
            "channel": "telegram",
            "dev_code": None,
        }
    )
    # Сообщение ушло только привязанному с согласием (security L-2: отозвала — не пишем).
    [msg] = tg_sent
    assert msg["chat_id"] == 8001 and msg["text"].startswith("Код для оплаты на сайте SWAP: ")
    code = msg["text"].split(": ")[1].split()[0]
    ok = await api.post("/billing/site/session", json={"phone": "+79996680001", "code": code})
    assert ok.status_code == 200, ok.text
    # Неверный код отвечает одинаково, есть бот или нет (tester F5): код записан и у номера без
    # бота, догадка встречает живой код, попытки и локаут те же.
    wrong = "0000" if code != "0000" else "1111"
    for phone in ("+79996680002", "+79996680003"):
        r = await api.post("/billing/site/session", json={"phone": phone, "code": wrong})
        assert r.status_code == 400 and r.json()["error"] == "invalid_code", r.text
    # Свой кулдаун у Telegram; звонок после него не блокирован.
    again = await api.post("/billing/site/code", json={"phone": "+79996680002", "via": "telegram"})
    assert again.status_code == 429
    call = await api.post("/billing/site/code", json={"phone": "+79996680002", "via": "call"})
    assert call.status_code == 200 and call.json()["channel"] == "dev"


async def test_site_codes_have_their_own_slot_and_never_log_in(
    api: httpx.AsyncClient, sm: SM, tg_sent: list[dict[str, Any]]
) -> None:
    """Security и tester волны 6. Коды сайта — свой слот: кап на оба канала сайта общий (M-B:
    15 догадок, а не 40), но вход в приложение они не тратят и не перезаписывают, а код оплаты не
    принимает `/auth/verify` — перебором не войти и не создать аккаунт."""
    phone = "+79996680004"
    await _user(sm, phone, chat=8004)
    cap = get_settings().sms_max_requests_per_day
    login = await api.post("/auth/request-code", json={"phone": phone})
    assert login.status_code == 200, login.text
    login_code = login.json()["dev_code"]
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        for i in range(cap):
            via = "telegram" if i % 2 == 0 else "call"
            await redis.delete(f"sms:paycd:{phone}", f"sms:paycdtg:{phone}")  # не про кулдаун
            r = await api.post("/billing/site/code", json={"phone": phone, "via": via})
            assert r.status_code == 200, (i, r.text)
        await redis.delete(f"sms:paycd:{phone}", f"sms:paycdtg:{phone}")
        over = await api.post("/billing/site/code", json={"phone": phone, "via": "telegram"})
        assert over.status_code == 429
    finally:
        await redis.aclose()
    pay_code = tg_sent[-1]["text"].split(": ")[1].split()[0]
    if pay_code != login_code:
        r = await api.post("/auth/verify", json={"phone": phone, "code": pay_code})
        assert r.status_code == 400, r.text  # код оплаты не входит
    # Код входа пережил три кода сайта: не перезаписан и не съеден их капом.
    r = await api.post("/auth/verify", json={"phone": phone, "code": login_code})
    assert r.status_code == 200, r.text


async def test_session_never_creates_an_account(api: httpx.AsyncClient, sm: SM) -> None:
    r = await api.post("/billing/site/code", json={"phone": "+79996680011", "via": "call"})
    code = r.json()["dev_code"]
    r = await api.post("/billing/site/session", json={"phone": "+79996680011", "code": code})
    assert r.status_code == 409 and r.json()["error"] == "site_account_required"
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(User)) == 0

    await _user(sm, "+79996680012", consented=False)  # регистрация не закончена
    code = (
        await api.post("/billing/site/code", json={"phone": "+79996680012", "via": "call"})
    ).json()["dev_code"]
    r = await api.post("/billing/site/session", json={"phone": "+79996680012", "code": code})
    assert r.status_code == 409


async def _pay_token(api: httpx.AsyncClient, phone: str) -> dict[str, Any]:
    code = (await api.post("/billing/site/code", json={"phone": phone, "via": "call"})).json()[
        "dev_code"
    ]
    r = await api.post("/billing/site/session", json={"phone": phone, "code": code})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_pay_token_opens_only_the_cassa(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996680021")
    body = await _pay_token(api, "+79996680021")
    acc = body["account"]
    assert (acc["name"], acc["phone_mask"], acc["plan"]) == ("Аня", "+7 ··· ··· ·· 21", "free")
    h = {"Authorization": f"Bearer {body['pay_token']}"}

    async def fake_create(_s: Any, idem: str, _b: dict[str, Any]) -> dict[str, Any]:
        return {"id": f"yk-{idem[:8]}", "confirmation": {"confirmation_url": "https://y/x"}}

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    assert (await api.get("/billing/config", headers=h)).status_code == 200
    assert (await api.get("/billing/site/me", headers=h)).status_code == 200
    r = await api.post(
        "/billing/payments", json={"product_key": "basic_30", "channel": "landing"}, headers=h
    )
    assert r.status_code == 200, r.text
    # Ни одна обычная ручка токен оплаты не принимает.
    for path in ("/users/me", "/me/entitlements", "/billing/balance"):
        assert (await api.get(path, headers=h)).status_code == 401, path
    # «Выйти везде» гасит и токен оплаты.
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.token_version += 1
    assert (await api.get("/billing/site/me", headers=h)).status_code == 401


# ── CRM ──────────────────────────────────────────────────────────────────────────────────────


async def _paid_period(sm: SM, uid: int, *, days_ago: float = 10) -> int:
    start = datetime.now(UTC) - timedelta(days=days_ago)
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-crm-{uid}",
            user_id=uid,
            product_key="basic_30",
            amount_rub=399,
            credits=0,
            channel="app",
            status=PaymentStatus.SUCCEEDED,
            yookassa_id=f"yk-crm-{uid}",
        )
        s.add(p)
        await s.flush()
        period = AccessPeriod(
            user_id=uid,
            payment_id=p.id,
            plan="basic",
            starts_at=start,
            ends_at=start + timedelta(days=30),
            source="payment",
        )
        s.add(period)
        await s.flush()
        return period.id


@pytest.fixture
def usd(monkeypatch: pytest.MonkeyPatch) -> None:
    async def rate(*_a: Any, **_kw: Any) -> fx.FxRate:
        return fx.FxRate(rate=100.0, source="override", at=None, markup_pct=0.0)

    monkeypatch.setattr(fx, "usd_rub", rate)


async def test_moderator_sees_terms_superadmin_sees_money(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, usd: None
) -> None:
    her = await _user(sm, "+79996680031")
    await _paid_period(sm, her)
    mod = await _user(sm, "+79996680032", mod=True)
    boss = await _user(sm, "+79996680033", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)

    seen = (await api.get(f"/admin/users/{her}/access", headers=_auth(mod))).json()
    assert seen["plan"] == "basic" and seen["can_manage"] is False
    assert seen["periods"][0]["amount_rub"] is None and seen["periods"][0]["yookassa_id"] is None
    assert seen["usage"]["paid_calls"] is None and seen["usage"]["spent_rub"] is None
    boss_view = (await api.get(f"/admin/users/{her}/access", headers=_auth(boss))).json()
    assert boss_view["can_manage"] is True and boss_view["periods"][0]["amount_rub"] == 399
    assert boss_view["periods"][0]["yookassa_id"] == f"yk-crm-{her}"


async def test_comp_period_stacks_is_idempotent_and_only_comp_is_revocable(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    her = await _user(sm, "+79996680041")
    paid = await _paid_period(sm, her)
    boss = await _user(sm, "+79996680042", mod=True)
    mod = await _user(sm, "+79996680043", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)
    body = {"user_id": her, "plan": "pro", "days": 7, "ticket": "T-100", "reason": "store_review"}
    assert (await api.post("/admin/access/comp", json=body, headers=_auth(mod))).status_code == 403
    r1 = await api.post("/admin/access/comp", json=body, headers=_auth(boss))
    r2 = await api.post("/admin/access/comp", json=body, headers=_auth(boss))
    assert r1.status_code == 200 and r1.json()["id"] == r2.json()["id"]
    assert r1.json()["state"] == "ahead"  # стыкуется после оплаченного Basic
    async with sm() as s:
        audits = await s.scalar(
            select(func.count())
            .select_from(AdminAuditLog)
            .where(AdminAuditLog.action == AdminAuditAction.ACCESS_COMP_GRANTED)
        )
        assert audits == 1
    r = await api.post(f"/admin/access/{paid}/revoke", headers=_auth(boss))
    assert r.status_code == 403 and r.json()["error"] == "access_paid_period"
    r = await api.post(f"/admin/access/{r1.json()['id']}/revoke", headers=_auth(boss))
    assert r.status_code == 204
    # Ручной отзыв пишет то же событие, что возврат (сверка 26.10, раздел E); повтор — нет.
    r = await api.post(f"/admin/access/{r1.json()['id']}/revoke", headers=_auth(boss))
    assert r.status_code == 204
    from app.models.analytics_event import AnalyticsEvent

    async with sm() as s:
        revoked = (
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "access_period_revoked")
            )
        ).all()
    assert [e.props for e in revoked] == [{"reason": "manual"}]


async def test_refund_quote_formula(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, usd: None
) -> None:
    her = await _user(sm, "+79996680051")
    pid = await _paid_period(sm, her, days_ago=10)
    boss = await _user(sm, "+79996680052", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)
    q = (await api.get(f"/admin/access/{pid}/refund-quote", headers=_auth(boss))).json()
    assert q["full"] is True and q["amount_rub"] == 399 and q["paid_calls"] == 0
    assert q["yookassa_id"] == f"yk-crm-{her}"
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="tryon",
                user_id=her,
                part="tryon",
                period_key=f"p{pid}",
                cost_usd_micro=500_000,  # 0,5 $ × 100 ₽ = 50 ₽
            )
        )
    q = (await api.get(f"/admin/access/{pid}/refund-quote", headers=_auth(boss))).json()
    # 399 × 20 / 30 − 50 = 216, вниз до рубля: прошедшие секунды дают 215.
    assert q["full"] is False and q["spent_rub"] == 50.0 and q["amount_rub"] in (215, 216)
    assert q["converted_into_id"] is None

    # Расход больше остатка — 0, не минус (5.6).
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="tryon",
                user_id=her,
                part="tryon",
                period_key=f"p{pid}",
                cost_usd_micro=3_000_000,  # ещё 300 ₽
            )
        )
    q = (await api.get(f"/admin/access/{pid}/refund-quote", headers=_auth(boss))).json()
    assert q["amount_rub"] == 0 and q["full"] is False


async def test_refund_quote_on_the_last_day(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, usd: None
) -> None:
    """5.6: последний день — к возврату почти ничего, если вызовы были; без вызовов — полный."""
    her = await _user(sm, "+79996680053")
    pid = await _paid_period(sm, her, days_ago=29.9)
    boss = await _user(sm, "+79996680054", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)
    q = (await api.get(f"/admin/access/{pid}/refund-quote", headers=_auth(boss))).json()
    assert q["full"] is True and q["amount_rub"] == 399
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="tryon", user_id=her, part="tryon", period_key=f"p{pid}", cost_usd_micro=1
            )
        )
    q = (await api.get(f"/admin/access/{pid}/refund-quote", headers=_auth(boss))).json()
    # 399 × 0,1 / 30 ≈ 1,33 ₽ минус копейки расхода — вниз до рубля.
    assert q["full"] is False and q["days_left"] <= 0.1 and q["amount_rub"] in (0, 1)


async def test_money_access_tab_counts_paid_not_comp(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, usd: None
) -> None:
    her = await _user(sm, "+79996680061")
    await _paid_period(sm, her)
    other = await _user(sm, "+79996680062")
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=other,
                plan="pro",
                starts_at=datetime.now(UTC) - timedelta(days=1),
                ends_at=datetime.now(UTC) + timedelta(days=6),
                source="comp",
                ticket="T-1",
            )
        )
    mod = await _user(sm, "+79996680063", mod=True)
    body = (await api.get("/admin/money/access", headers=_auth(mod))).json()
    basic = next(x for x in body["revenue"] if x["product"] == "basic")
    assert basic["payments"] == 1 and basic["revenue_rub"] == 399
    assert body["live_basic"] == 1 and body["live_pro"] == 0  # ручной Pro — не «платящий»
    assert body["npd_income_rub"] == 399 and body["npd_limit_rub"] == 2_400_000


async def test_money_purchases_lists_packs_and_access_for_super_admin_only(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Владелец 26.10: «Деньги» → «Покупки» — кто что купил. Номер маской, суммы — супер-админу."""
    her = await _user(sm, "+79996680071")
    other = await _user(sm, "+79996680072")
    boss = await _user(sm, "+79996680073", mod=True)
    mod = await _user(sm, "+79996680074", mod=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)
    async with sm() as s, s.begin():
        s.add_all(
            [
                Payment(
                    id="pp-1",
                    user_id=her,
                    product_key="tryon_10",
                    amount_rub=249,
                    credits=10,
                    channel="bot",
                    status=PaymentStatus.SUCCEEDED,
                ),
                Payment(
                    id="pp-2",
                    user_id=her,
                    product_key="pro_30",
                    amount_rub=699,
                    credits=0,
                    channel="landing",
                    status=PaymentStatus.REFUNDED,
                    refunded_kop=69_900,
                ),
                Payment(
                    id="pp-3",
                    user_id=other,
                    product_key="tryon_1",
                    amount_rub=49,
                    credits=1,
                    channel="app",
                    status=PaymentStatus.PENDING,
                ),
            ]
        )

    r = await api.get("/admin/money/purchases", headers=_auth(mod))
    assert r.status_code == 403  # обычному модератору — нет

    body = (await api.get("/admin/money/purchases", headers=_auth(boss))).json()
    assert (body["total"], body["paid"], body["paid_rub"], body["refunded_rub"]) == (3, 2, 948, 699)
    by_id = {(x["product_key"]): x for x in body["rows"]}
    assert by_id["tryon_10"]["product"] == "Примерки вещи · 10"
    assert by_id["tryon_10"]["channel"] == "Бот" and by_id["tryon_10"]["phone_mask"] == "***71"
    assert by_id["pro_30"]["product"] == "Pro на 30 дней" and by_id["pro_30"]["status"] == "Возврат"
    assert by_id["tryon_1"]["status"] == "Ожидает"

    packs = (await api.get("/admin/money/purchases?kind=packs", headers=_auth(boss))).json()
    assert {x["kind"] for x in packs["rows"]} == {"pack"} and packs["total"] == 2
    acc = (await api.get("/admin/money/purchases?kind=access", headers=_auth(boss))).json()
    assert [x["product_key"] for x in acc["rows"]] == ["pro_30"]

    csv = await api.get("/admin/money/purchases/export.csv", headers=_auth(boss))
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert csv.content.startswith(b"\xef\xbb\xbf") and b"***71" in csv.content
    assert b"+7999" not in csv.content  # полного номера нет
