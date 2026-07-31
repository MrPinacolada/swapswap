"""Возвраты, сверка зависших платежей и ручная коррекция баланса (аудит платёжки 2026-07-30).

Каждый тест здесь соответствует находке отчёта docs/research/payments-audit-2026-07-30.md:
до правок все они были красными, а деньги при этом уже принимались.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.services import billing_service
from app.workers.billing_reconcile import reconcile_payments

WEBHOOK = "/billing/webhook/whsec-test-0123456789"


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, moderator: bool = False
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


def _enable_billing(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "billing_webhook_path_secret", "whsec-test-0123456789")


async def _paid_payment(
    sm: async_sessionmaker[AsyncSession],
    uid: int,
    *,
    product: str = "tryon_50",
    rub: int = 890,
    credits: int = 50,
) -> Payment:
    """Уже зачисленный платёж: PURCHASE в журнале + SUCCEEDED в payments."""
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-{uid}",
            user_id=uid,
            product_key=product,
            amount_rub=rub,
            credits=credits,
            channel="app",
            yookassa_id=f"yk-{uid}",
            status=PaymentStatus.SUCCEEDED,
        )
        s.add(p)
        s.add(
            TryonCredit(
                user_id=uid,
                wallet=billing_service.wallet_of(product),
                type=TryonCreditType.PURCHASE,
                amount=credits,
                idempotency_key=f"purchase:pay-{uid}",
                related_payment_id=f"pay-{uid}",
            )
        )
    return p


def _refund_body(refund_id: str, payment_yk_id: str, rub: int) -> dict[str, Any]:
    return {
        "id": refund_id,
        "payment_id": payment_yk_id,
        "status": "succeeded",
        "amount": {"value": f"{rub}.00", "currency": "RUB"},
    }


# ---- 2.6: политика распределения единиц по лотам (чистая функция, без БД) --------------------


def _row(
    tx: TryonCreditType, amount: int, payment_id: str | None = None
) -> tuple[TryonCreditType, int, str | None]:
    return (tx, amount, payment_id)


def test_lots_free_units_are_spent_first() -> None:
    """Оферта п. 4.5: бесплатные тратятся первыми, значит покупка остаётся нетронутой."""
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.WELCOME_GRANT, 3),
            _row(TryonCreditType.PURCHASE, 10, "pay-1"),
            _row(TryonCreditType.SPEND, -3),
        ]
    )
    assert remaining == {"pay-1": 10}


def test_lots_respect_time_order() -> None:
    """Бонус, пришедший ПОСЛЕ того как пакет потрачен, не может задним числом его оплатить —
    иначе возврат раздувается на ровном месте."""
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 10, "pay-1"),
            *[_row(TryonCreditType.SPEND, -1) for _ in range(10)],
            _row(TryonCreditType.BOT_BONUS, 2),
        ]
    )
    assert remaining == {"pay-1": 0}


def test_lots_revert_returns_unit_to_its_own_lot() -> None:
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.WELCOME_GRANT, 1),
            _row(TryonCreditType.PURCHASE, 10, "pay-1"),
            _row(TryonCreditType.SPEND, -1),  # ушла бесплатная
            _row(TryonCreditType.SPEND, -1),  # ушла платная
            _row(TryonCreditType.SPEND_REVERT, 1),  # вернулась платная, а не бесплатная
        ]
    )
    assert remaining == {"pay-1": 10}


def test_lots_fifo_across_two_purchases() -> None:
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 10, "pay-1"),
            _row(TryonCreditType.PURCHASE, 30, "pay-2"),
            *[_row(TryonCreditType.SPEND, -1) for _ in range(12)],
        ]
    )
    assert remaining == {"pay-1": 0, "pay-2": 28}


def test_lots_clawback_hits_its_own_payment() -> None:
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 10, "pay-1"),
            _row(TryonCreditType.PURCHASE, 30, "pay-2"),
            _row(TryonCreditType.REFUND_CLAWBACK, -10, "pay-1"),
        ]
    )
    assert remaining == {"pay-1": 0, "pay-2": 30}


# ---- 2.1: возврат денег снимает примерки -----------------------------------------------------


async def test_webhook_refund_clawbacks_credits(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552001")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 50

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    hook = {"event": "refund.succeeded", "object": {"id": "rf-1"}}
    r1 = await api.post(WEBHOOK, json=hook)
    r2 = await api.post(WEBHOOK, json=hook)  # повторная доставка того же возврата
    assert r1.status_code == 200 and r2.status_code == 200

    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None
        assert fresh.status == PaymentStatus.REFUNDED
        assert fresh.refunded_rub == 890 and fresh.refunded_credits == 50
        rows = (
            await s.execute(
                select(TryonCredit).where(
                    TryonCredit.user_id == uid,
                    TryonCredit.type == TryonCreditType.REFUND_CLAWBACK,
                )
            )
        ).scalars().all()
        assert len(rows) == 1 and rows[0].amount == -50  # ретрай не снял второй раз


async def test_refund_capped_by_unspent_units(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Полный возврат по частично потраченному пакету: снимаем только остаток, в минус не уводим
    (approve PM 2026-07-31, вариант А — за ошибку оператора платит владелец, не пользователь)."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552002")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits
    for i in range(welcome + 8):  # сначала уходят бесплатные, потом 8 платных
        await billing_service.spend(sm, get_settings(), uid, f"req-{i}")

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-2"}})
    assert r.status_code == 200

    assert await billing_service.get_balance(sm, get_settings(), uid) == 0  # не −8
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None
        assert fresh.refunded_credits == 42 and fresh.refunded_rub == 890


async def test_partial_refund_keeps_payment_succeeded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Частичный возврат: снимаем пропорцию (вниз), статус не терминальный — второй возврат
    того же платежа должен быть возможен и не увести в минус."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552003")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 445)  # половина от 890

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-3"}})
    assert r.status_code == 200

    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 25
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None
        assert fresh.status == PaymentStatus.SUCCEEDED and fresh.refunded_credits == 25


async def test_refund_never_calls_payments_endpoint(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """id возврата в /payments/{id} даёт 404 → 502 → ЮKassa сутки ретраит один и тот же
    возврат. Событие обязано уходить в /refunds/{id}."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552004")
    p = await _paid_payment(sm, uid)

    async def boom_payment(s: Any, yk_id: str) -> dict[str, Any]:
        raise AssertionError(f"возврат ушёл в /payments/{yk_id}")

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", boom_payment)
    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-4"}})
    assert r.status_code == 200


async def test_unknown_event_is_ignored_without_api_call(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)

    async def boom(s: Any, yk_id: str) -> dict[str, Any]:
        raise AssertionError("чужое событие не должно ходить в API ЮKassa")

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", boom)
    monkeypatch.setattr(billing_service, "_yk_fetch_refund", boom)
    r = await api.post(WEBHOOK, json={"event": "payout.succeeded", "object": {"id": "po-1"}})
    assert r.status_code == 200


# ---- 2.2: потерянный вебхук ------------------------------------------------------------------


async def test_webhook_unknown_payment_asks_for_retry(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """200 на «платёж не найден» глушил ретраи ЮKassa и хоронил платёж в PENDING навсегда."""
    _enable_billing(monkeypatch)

    async def fake_fetch(s: Any, yk_id: str) -> dict[str, Any]:
        return {"id": yk_id, "status": "succeeded", "amount": {"value": "249.00"}, "metadata": {}}

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(WEBHOOK, json={"event": "payment.succeeded", "object": {"id": "yk-ghost"}})
    assert r.status_code == 503 and r.json()["error"] == "webhook_retry"


async def test_webhook_amount_mismatch_asks_for_retry(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552005")
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=f"pay-{uid}",
                user_id=uid,
                product_key="tryon_10",
                amount_rub=249,
                credits=10,
                channel="app",
                yookassa_id=f"yk-{uid}",
            )
        )

    async def fake_fetch(s: Any, yk_id: str) -> dict[str, Any]:
        return {"id": yk_id, "status": "succeeded", "amount": {"value": "1.00"}, "metadata": {}}

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(WEBHOOK, json={"event": "payment.succeeded", "object": {"id": f"yk-{uid}"}})
    assert r.status_code == 503
    async with sm() as s:
        fresh = await s.get(Payment, f"pay-{uid}")
        assert fresh is not None and fresh.status == PaymentStatus.PENDING


async def test_foreign_currency_is_not_credited(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """890 USD — не 890 ₽ (аудит 2.11): валюта сверяется, иначе сумма «сходится»."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552006")
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=f"pay-{uid}",
                user_id=uid,
                product_key="tryon_50",
                amount_rub=890,
                credits=50,
                channel="app",
                yookassa_id=f"yk-{uid}",
            )
        )

    async def fake_fetch(s: Any, yk_id: str) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "890.00", "currency": "USD"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(WEBHOOK, json={"event": "payment.succeeded", "object": {"id": f"yk-{uid}"}})
    assert r.status_code == 503  # не зачисляем и просим разобраться
    async with sm() as s:
        fresh = await s.get(Payment, f"pay-{uid}")
        assert fresh is not None and fresh.status == PaymentStatus.PENDING


async def test_pending_payment_picked_up_by_reconcile(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Вебхук не доехал вовсе — крон-сверка обязана зачислить пакет сама."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552007")
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=f"pay-{uid}",
                user_id=uid,
                product_key="tryon_10",
                amount_rub=249,
                credits=10,
                channel="app",
                yookassa_id=f"yk-{uid}",
            )
        )
        # Платёж должен быть старше окна «только что создан» (крон не гонится за свежими).
        await s.execute(
            update(Payment)
            .where(Payment.id == f"pay-{uid}")
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )

    async def fake_fetch(s: Any, yk_id: str) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "249.00", "currency": "RUB"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    credited = await billing_service.reconcile_pending_payments(sm, get_settings())
    assert credited == [(uid, 10, "tryon_10")]

    welcome = get_settings().tryon_welcome_credits
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 10
    # Повторный прогон крона (и опоздавший вебхук) баланс не двигают.
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == []
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 10
    assert await billing_service.stale_pending_count(sm) == 0


async def test_reconcile_worker_is_noop_when_billing_off(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Касса выключена — крон не ходит в ЮKassa вообще (иначе шумит в проде без магазина)."""
    assert await reconcile_payments({}) == 0


async def test_stale_pending_count_sees_hung_payment(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid = await _user(sm, "+79995552008")
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=f"pay-{uid}",
                user_id=uid,
                product_key="tryon_10",
                amount_rub=249,
                credits=10,
                channel="app",
                yookassa_id=f"yk-{uid}",
            )
        )
        await s.execute(
            update(Payment)
            .where(Payment.id == f"pay-{uid}")
            .values(created_at=datetime.now(UTC) - timedelta(hours=2))
        )
    assert await billing_service.stale_pending_count(sm) == 1


# ---- 2.7: ручная коррекция баланса -----------------------------------------------------------


async def test_admin_adjust_is_idempotent_by_ticket(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995552009", moderator=True)
    uid = await _user(sm, "+79995552010")
    welcome = get_settings().tryon_welcome_credits
    body = {"user_id": uid, "amount": 1, "ticket": "SUP-42", "wallet": "tryon"}

    r1 = await api.post("/admin/billing/adjust", json=body, headers=_auth(mod))
    r2 = await api.post("/admin/billing/adjust", json=body, headers=_auth(mod))
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["balance"] == welcome + 1 and r2.json()["balance"] == welcome + 1

    async with sm() as s:
        rows = (
            await s.execute(
                select(TryonCredit).where(
                    TryonCredit.user_id == uid, TryonCredit.type == TryonCreditType.ADMIN_ADJUST
                )
            )
        ).scalars().all()
        assert len(rows) == 1


async def test_admin_adjust_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995552011")
    r = await api.post(
        "/admin/billing/adjust",
        json={"user_id": uid, "amount": 100, "ticket": "self-service"},
        headers=_auth(uid),
    )
    assert r.status_code == 403


async def test_admin_adjust_cannot_push_balance_negative(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995552012", moderator=True)
    uid = await _user(sm, "+79995552013")
    r = await api.post(
        "/admin/billing/adjust",
        json={"user_id": uid, "amount": -999, "ticket": "SUP-43", "wallet": "look"},
        headers=_auth(mod),
    )
    assert r.status_code == 402  # овердрафт-гейт держит и для админа


# ---- цены: код = оферта ----------------------------------------------------------------------


def test_billing_products_match_oferta_prices() -> None:
    """Оферта — потребительский договор, а не витрина: расхождение цены = либо мы врём в
    договоре, либо берём не те деньги. Тот же контроль есть в scripts/preflight.sh, здесь он
    нужен, чтобы правку поймал ещё и CI."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "app" / "legal" / "oferta.md").read_text(
        encoding="utf-8"
    )
    wallet = ""
    from_oferta: set[tuple[str, int, int]] = set()
    for line in text.splitlines():
        low = line.lower()
        if "**примерки вещи" in low:
            wallet = "tryon"
        elif "**примерки образа" in low:
            wallet = "look"
        m = re.match(r"^\|\s*[^|]+\|\s*(\d+)\s*\|\s*(\d+)\s*₽\s*\|", line)
        if m and wallet:
            from_oferta.add((wallet, int(m.group(1)), int(m.group(2))))

    from_code = {
        (key.split("_")[0], value["credits"], value["price_rub"])
        for key, value in get_settings().billing_products.items()
    }
    assert from_oferta == from_code


async def test_look_wallet_untouched_by_tryon_refund(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Возврат по пакету примерок не должен трогать кошелёк образов (кошельки независимы)."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552014")
    p = await _paid_payment(sm, uid)
    async with sm() as s, s.begin():
        s.add(
            TryonCredit(
                user_id=uid,
                wallet=CreditWallet.LOOK,
                type=TryonCreditType.PURCHASE,
                amount=5,
                idempotency_key=f"purchase:look-{uid}",
            )
        )

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    assert (await api.post(WEBHOOK, json={
        "event": "refund.succeeded", "object": {"id": "rf-5"}
    })).status_code == 200

    assert await billing_service.get_balance(sm, get_settings(), uid, CreditWallet.LOOK) == 5
