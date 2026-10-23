"""SWAP 2.0, волна 6: доступ на 30 дней через кассу D-55 (`24-wave6-spec.md` 1.9).

Период — отдельный продукт кассы: оплата даёт ровно один период и ни одной строки примерок
(security H-1); тариф — по времени (H-2); стык, горизонт в один срок вперёд, переход на Pro с
пересчётом дней по цене, отзыв возвратом с возвратом пересчитанного Basic; удалённому — без срока.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import PaymentStatus
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.services import access, billing_service, entitlements

SM = async_sessionmaker[AsyncSession]
WH = "whsec-test-0123456789"


@pytest.fixture(autouse=True)
def _cassa(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "access_periods_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "billing_webhook_path_secret", WH)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def _payment(sm: SM, uid: int, key: str, n: int = 1) -> Payment:
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-{uid}-{key}-{n}",
            user_id=uid,
            product_key=key,
            amount_rub=int(access.PERIOD_PRODUCTS[key]["price_rub"]),
            credits=0,
            channel="app",
            yookassa_id=f"yk-{uid}-{key.replace('_', '')}-{n}",  # id ЮKassa — без «_»
            confirmation_url="https://yoomoney.ru/checkout/x",
        )
        s.add(p)
    return p


def _api_ok(monkeypatch: pytest.MonkeyPatch, captured: datetime | None = None) -> None:
    async def fetch(_s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        async with _SM_HOLDER[0]() as s:
            p = await s.scalar(select(Payment).where(Payment.yookassa_id == yk_id))
        rub = p.amount_rub if p else 0
        data: dict[str, Any] = {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": f"{rub}.00", "currency": "RUB"},
            "metadata": {},
        }
        if captured is not None:
            data["captured_at"] = captured.isoformat().replace("+00:00", "Z")
        return data

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fetch)


_SM_HOLDER: list[SM] = []


@pytest.fixture(autouse=True)
def _hold_sm(sm: SM) -> None:
    _SM_HOLDER.clear()
    _SM_HOLDER.append(sm)


async def _settle(sm: SM, p: Payment) -> billing_service.WebhookOutcome | None:
    hook = {"event": "payment.succeeded", "object": {"id": p.yookassa_id}}
    return await billing_service.process_webhook(sm, get_settings(), hook)


async def _periods(sm: SM, uid: int) -> list[AccessPeriod]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(AccessPeriod)
                    .where(AccessPeriod.user_id == uid)
                    .order_by(AccessPeriod.starts_at, AccessPeriod.id)
                )
            ).all()
        )


async def _plan(sm: SM, uid: int, now: datetime | None = None) -> entitlements.PlanState:
    async with sm() as s:
        return await entitlements.plan_of(s, uid, now)


def _close(a: datetime, b: datetime, sec: float = 5) -> bool:
    return abs((a - b).total_seconds()) <= sec


# ── выдача ───────────────────────────────────────────────────────────────────────────────────


async def test_basic_payment_gives_a_period_and_no_tryon_credits(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660001")
    p = await _payment(sm, uid, "basic_30")
    paid_at = datetime.now(UTC) - timedelta(minutes=2)
    _api_ok(monkeypatch, paid_at)
    out = await _settle(sm, p)
    assert out is not None and out.access is not None and out.credited is None
    [period] = await _periods(sm, uid)
    assert (period.plan, period.source, period.payment_id) == ("basic", "payment", p.id)
    assert _close(period.starts_at, paid_at) and period.ends_at - period.starts_at == access.PERIOD
    state = await _plan(sm, uid)
    assert state.plan == "basic" and state.budget_period_key == f"p{period.id}"
    async with sm() as s:
        # H-1: оплата периода не создаёт ни одной строки журнала примерок.
        rows = await s.scalar(
            select(func.count()).select_from(TryonCredit).where(TryonCredit.user_id == uid)
        )
        assert rows == 0
        assert (await s.get(Payment, p.id)).status == PaymentStatus.SUCCEEDED  # type: ignore[union-attr]


async def test_webhook_retries_and_reconcile_give_exactly_one_period(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660002")
    p = await _payment(sm, uid, "pro_30")
    async with sm() as s, s.begin():
        await s.execute(
            Payment.__table__.update()
            .where(Payment.id == p.id)
            .values(created_at=datetime.now(UTC) - timedelta(minutes=10))
        )
    _api_ok(monkeypatch)
    for _ in range(5):
        await _settle(sm, p)
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == []
    assert len(await _periods(sm, uid)) == 1


async def test_same_plan_stacks_and_basic_after_pro_waits(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660003")
    _api_ok(monkeypatch)
    await _settle(sm, await _payment(sm, uid, "pro_30"))
    await _settle(sm, await _payment(sm, uid, "basic_30"))
    pro, basic = await _periods(sm, uid)
    assert (pro.plan, basic.plan) == ("pro", "basic")
    assert basic.starts_at == pro.ends_at  # стык без нахлёста, ничего не сгорает
    assert (await _plan(sm, uid)).plan == "pro"  # будущий срок тарифа не даёт
    assert (await _plan(sm, uid, basic.starts_at + timedelta(hours=1))).plan == "basic"
    assert (await _plan(sm, uid, basic.ends_at + timedelta(seconds=1))).plan == "free"


async def test_horizon_is_one_term_ahead(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660004")
    _api_ok(monkeypatch)
    await _settle(sm, await _payment(sm, uid, "basic_30", 1))
    await _settle(sm, await _payment(sm, uid, "basic_30", 2))  # один вперёд — можно

    async def fake_create(_s: Any, idem: str, _body: dict[str, Any]) -> dict[str, Any]:
        return {"id": f"yk-{idem[:8]}", "confirmation": {"confirmation_url": "https://y/x"}}

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    r = await api.post(
        "/billing/payments", json={"product_key": "basic_30", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 409 and r.json()["error"] == "access_paid_ahead"
    assert "until" in r.json()["details"]
    # Переход на Pro горизонтом не закрыт: он пересчитывает очередь, а не встаёт в неё.
    r = await api.post(
        "/billing/payments", json={"product_key": "pro_30", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    # Оплатили два срока вперёд в обход (сайт и бот одновременно) — третьего не выдаём.
    out = await _settle(sm, await _payment(sm, uid, "basic_30", 3))
    assert out is not None and out.refused is not None and out.refused.reason == "paid_ahead"
    assert len(await _periods(sm, uid)) == 2


async def test_upgrade_converts_current_and_paid_ahead_basic_by_price(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660005")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add_all(
            [
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now - timedelta(days=20),
                    ends_at=now + timedelta(days=10),
                    source="payment",
                ),
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now + timedelta(days=10),
                    ends_at=now + timedelta(days=40),
                    source="payment",
                ),
            ]
        )
    _api_ok(monkeypatch, now)
    out = await _settle(sm, await _payment(sm, uid, "pro_30"))
    assert out is not None and out.access is not None and out.access.upgrade
    cur, pro, future = await _periods(sm, uid)
    assert pro.plan == "pro" and pro.source == "upgrade"
    # 10 дней текущего + 30 оплаченного вперёд → 40 × 399 / 699 ≈ 22,8 дня Pro сверху.
    extra = pro.ends_at - now - access.PERIOD
    assert abs(extra.total_seconds() / 86400 - 40 * 399 / 699) < 0.05
    assert _close(cur.ends_at, now) and cur.converted_into_id == pro.id
    assert cur.ends_at_original is not None and _close(
        cur.ends_at_original, now + timedelta(days=10)
    )
    assert future.revoke_reason == "converted" and future.converted_into_id == pro.id
    assert (await _plan(sm, uid)).plan == "pro"


# ── возврат ──────────────────────────────────────────────────────────────────────────────────


def _refund_api(monkeypatch: pytest.MonkeyPatch, yk_payment: str, rub: int) -> None:
    async def fetch_refund(_s: Any, refund_id: str) -> dict[str, Any]:
        return {
            "id": refund_id,
            "status": "succeeded",
            "payment_id": yk_payment,
            "amount": {"value": f"{rub}.00", "currency": "RUB"},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fetch_refund)


async def test_refund_revokes_once_and_reconcile_skips_it(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660006")
    p = await _payment(sm, uid, "basic_30")
    _api_ok(monkeypatch)
    await _settle(sm, p)
    _refund_api(monkeypatch, p.yookassa_id or "", 100)  # частичный — тоже отзывает
    hook = {"event": "refund.succeeded", "object": {"id": "rf-1"}}
    out = await billing_service.process_webhook(sm, get_settings(), hook)
    assert out is not None and out.revoked is not None and out.revoked.plan == "basic"
    assert await billing_service.process_webhook(sm, get_settings(), hook) is None  # повтор
    [period] = await _periods(sm, uid)
    assert period.revoked_at is not None and period.revoke_reason == "refund"
    assert (await _plan(sm, uid)).plan == "free"

    async def listed(*_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [{"id": "rf-1", "status": "succeeded"}]

    monkeypatch.setattr(billing_service, "_yk_list_refunds", listed)
    assert await billing_service.reconcile_refunds(sm, get_settings()) == []  # маркер есть


async def test_refund_before_settle_gives_no_period(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660007")
    p = await _payment(sm, uid, "basic_30")
    _refund_api(monkeypatch, p.yookassa_id or "", 399)
    await billing_service.process_webhook(
        sm, get_settings(), {"event": "refund.succeeded", "object": {"id": "rf-2"}}
    )
    _api_ok(monkeypatch)
    await _settle(sm, p)
    assert await _periods(sm, uid) == []


async def test_refunding_upgrade_pro_restores_both_basics(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996660008")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add_all(
            [
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now - timedelta(days=5),
                    ends_at=now + timedelta(days=25),
                    source="payment",
                ),
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now + timedelta(days=25),
                    ends_at=now + timedelta(days=55),
                    source="payment",
                ),
            ]
        )
    p = await _payment(sm, uid, "pro_30")
    _api_ok(monkeypatch, now)
    await _settle(sm, p)
    _refund_api(monkeypatch, p.yookassa_id or "", 699)
    await billing_service.process_webhook(
        sm, get_settings(), {"event": "refund.succeeded", "object": {"id": "rf-3"}}
    )
    cur, pro, future = await _periods(sm, uid)
    assert pro.revoke_reason == "refund"
    assert _close(cur.ends_at, now + timedelta(days=25)) and cur.ends_at_original is None
    assert future.revoked_at is None and future.converted_into_id is None
    assert (await _plan(sm, uid)).plan == "basic"


async def test_deleted_account_gets_no_period(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = await _user(sm, "+79996660009")
    p = await _payment(sm, uid, "basic_30")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC)
    _api_ok(monkeypatch)
    out = await _settle(sm, p)
    assert out is not None and out.refused is not None and out.refused.reason == "deleted"
    assert await _periods(sm, uid) == []
    assert await billing_service.period_payments_unmatched(sm) == 1  # /health/deep видит


# ── тариф по времени, бесплатное после оплаты, касса ─────────────────────────────────────────


async def test_free_one_time_tryon_does_not_return_after_paying(sm: SM) -> None:
    uid = await _user(sm, "+79996660010")
    assert (await _plan(sm, uid)).paid_ever is False
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="basic",
                starts_at=now - timedelta(days=40),
                ends_at=now - timedelta(days=10),
                source="payment",
            )
        )
    state = await _plan(sm, uid)
    assert state.plan == "free" and state.paid_ever is True  # срок кончился — `free` сам
    assert entitlements.total_credits(state, "tryon", own_items_added=5) == 0
    assert entitlements.total_credits(state, "tryon_sign", own_items_added=0) == 0


async def test_period_payment_body_never_saves_a_card(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []

    async def fake_create(_s: Any, idem: str, body: dict[str, Any]) -> dict[str, Any]:
        sent.append(body)
        return {"id": f"yk-{idem[:8]}", "confirmation": {"confirmation_url": "https://y/x"}}

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    uid = await _user(sm, "+79996660011")
    r = await api.post(
        "/billing/payments", json={"product_key": "pro_30", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    body = sent[0]
    assert "save_payment_method" not in body and "payment_method_id" not in body
    assert body["amount"]["value"] == "699.00"
    assert body["description"] == "Доступ SWAP Pro на 30 дней, аккаунт ***11"
    async with sm() as s:
        p = await s.scalar(select(Payment).where(Payment.user_id == uid))
        assert p is not None and p.credits == 0 and p.amount_rub == 699


async def test_flag_off_hides_periods_and_refuses_them(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "access_periods_enabled", False)
    uid = await _user(sm, "+79996660012")
    assert (await api.get("/billing/products")).json()["periods"] == []
    assert (await api.get("/billing/config", headers=_auth(uid))).json()["periods"] == []
    r = await api.post(
        "/billing/payments", json={"product_key": "basic_30", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 503 and r.json()["error"] == "access_disabled"
    keys = {p["key"] for p in (await api.get("/billing/products")).json()["products"]}
    assert any(k.startswith("look_") for k in keys)  # без флага витрина прежняя
    monkeypatch.setattr(get_settings(), "access_periods_enabled", True)
    body = (await api.get("/billing/products")).json()
    assert {p["key"] for p in body["periods"]} == {"basic_30", "pro_30"}
    assert not any(p["key"].startswith("look_") for p in body["products"])  # 1.2


def test_includes_match_the_plan_limits() -> None:
    """3.1: «что входит» — реальные числа из LIMITS; оферта и экраны берут эти же строки."""
    basic, pro = entitlements.LIMITS["basic"], entitlements.LIMITS["pro"]
    b, p = access.PLAN_INCLUDES["basic"], access.PLAN_INCLUDES["pro"]
    assert f"около {basic.look_credits // 2} новых" in b[0]
    assert b[1].startswith(f"{basic.tryon_credits // 2} примерки")
    assert f"{basic.stylist_answers} ответов" in b[2]
    assert b[3].endswith(f": {basic.video_per_period}")
    assert f"{basic.mood_builds_per_window} пересборок" in b[4]
    assert f"Около {pro.look_credits // 2} новых" in p[0]
    assert p[1].startswith(f"{pro.tryon_credits // 2} примерок")
    assert pro.stylist_answers is None and "60 ответов в день" in p[2]
    assert (
        f"{pro.mood_builds_per_window} пересборок в неделю" in p[4] and pro.mood_rebuild_days == 7
    )
    assert pro.queue_priority and "первыми" in p[5]
    for line in (*b, *p):
        assert "—" not in line and "без потолка" not in line
