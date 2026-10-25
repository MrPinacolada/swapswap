"""Возвраты, сверка зависших платежей и ручная коррекция баланса (аудит платёжки 2026-07-30).

Каждый тест здесь соответствует находке отчёта docs/research/payments-audit-2026-07-30.md:
до правок все они были красными, а деньги при этом уже принимались.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.services import billing_service, tg_bot_service
from app.workers.billing_reconcile import reconcile_payments
from app.ws.manager import manager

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


def test_lots_revert_does_not_resurrect_refunded_lot() -> None:
    """Провайдер висел, в это окно оператор вернул деньги, потом провайдер упал.

    SPEND коммитится ДО вызова провайдера, поэтому висящее списание считается потраченным и
    возврат снимает остальное. Пришедший следом SPEND_REVERT не должен воскресить единицу уже
    выкупленного пакета — иначе деньги вернули на 100%, а оплаченная примерка осталась.
    """
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 3, "pay-1"),
            _row(TryonCreditType.SPEND, -1),
            _row(TryonCreditType.REFUND_CLAWBACK, -2, "pay-1"),
            _row(TryonCreditType.SPEND_REVERT, 1),
        ]
    )
    assert remaining == {"pay-1": 0}


def test_lots_revert_after_refund_does_not_inflate_other_payment() -> None:
    """Сгоревшая единица не должна «переехать» в соседний платёж: иначе он вернёт лишнего."""
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 1, "pay-old"),
            _row(TryonCreditType.SPEND, -1),  # съел pay-old
            _row(TryonCreditType.PURCHASE, 2, "pay-new"),
            _row(TryonCreditType.SPEND, -1),  # съел pay-new
            _row(TryonCreditType.REFUND_CLAWBACK, -1, "pay-new"),
            _row(TryonCreditType.SPEND_REVERT, 1),  # реверт последнего спенда (лот pay-new)
        ]
    )
    assert remaining == {"pay-old": 0, "pay-new": 0}


def test_lots_two_empty_lots_are_not_confused() -> None:
    """Лоты сравниваются по идентичности, а не по значению: два пустых списка равны друг другу,
    и наивная проверка «лот уже возвращён» пометила бы оба."""
    remaining = billing_service.allocate_lots(
        [
            _row(TryonCreditType.PURCHASE, 1, "pay-a"),
            _row(TryonCreditType.PURCHASE, 1, "pay-b"),
            _row(TryonCreditType.SPEND, -1),  # съел pay-a
            _row(TryonCreditType.REFUND_CLAWBACK, -1, "pay-b"),
            _row(TryonCreditType.SPEND_REVERT, 1),  # вернуть в pay-a — он НЕ возвращён
        ]
    )
    assert remaining == {"pay-a": 1, "pay-b": 0}


# ---- 2.1: возврат денег снимает примерки -----------------------------------------------------


async def test_webhook_refund_clawbacks_credits(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552001")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits_2_0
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
        assert fresh.refunded_kop == 89000 and fresh.refunded_credits == 50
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
    welcome = get_settings().tryon_welcome_credits_2_0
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
        assert fresh.refunded_credits == 42 and fresh.refunded_kop == 89000


async def test_partial_refund_keeps_payment_succeeded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Частичный возврат: снимаем пропорцию (вниз), статус не терминальный — второй возврат
    того же платежа должен быть возможен и не увести в минус."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552003")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits_2_0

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

    async def boom_payment(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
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

    async def boom(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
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

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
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

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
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

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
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

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "249.00", "currency": "RUB"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    credited = await billing_service.reconcile_pending_payments(sm, get_settings())
    assert credited == [(uid, 10, "tryon_10")]

    welcome = get_settings().tryon_welcome_credits_2_0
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
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995552009", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: коррекция — супер-only
    uid = await _user(sm, "+79995552010")
    welcome = get_settings().tryon_welcome_credits_2_0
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
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995552012", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: коррекция — супер-only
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


# ---- ревью D-76: дефекты, найденные состязательным ревью самих правок ------------------------


async def test_refund_with_kopecks_is_processed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Возврат оформляется на ЛЮБУЮ сумму. Целыми рублями 174.30 ₽ не мерились — вебхук уходил
    в вечный 503, и примерки не снимались никогда."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552015")
    p = await _paid_payment(sm, uid, product="tryon_10", rub=249, credits=10)
    welcome = get_settings().tryon_welcome_credits_2_0

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return {
            "id": refund_id,
            "payment_id": p.yookassa_id,
            "status": "succeeded",
            "amount": {"value": "174.30", "currency": "RUB"},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-kop"}})
    assert r.status_code == 200

    # 17430 коп. из 24900 → floor(10 × 17430 / 24900) = 7 единиц
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 3
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None and fresh.refunded_kop == 17430 and fresh.refunded_credits == 7


async def test_serial_partial_refunds_do_not_lose_units(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Доля считается нарастающим итогом. По отдельности 296+297+297 ₽ с округлением вниз дали
    бы 16+16+16 = 48 единиц из 50 — две примерки бесплатно при полном возврате денег."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552016")
    p = await _paid_payment(sm, uid)  # tryon_50, 890 ₽
    welcome = get_settings().tryon_welcome_credits_2_0
    parts = {"rf-a": "296.00", "rf-b": "297.00", "rf-c": "297.00"}

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return {
            "id": refund_id,
            "payment_id": p.yookassa_id,
            "status": "succeeded",
            "amount": {"value": parts[refund_id], "currency": "RUB"},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    for rid in parts:
        assert (
            await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": rid}})
        ).status_code == 200

    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None
        assert fresh.refunded_credits == 50 and fresh.status == PaymentStatus.REFUNDED


async def test_refund_on_uncredited_payment_blocks_reconcile(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Возврат пришёл по платежу, который мы ещё не зачислили (вебхук оплаты потерян).
    Крон-сверка НЕ должна через пять минут начислить полный пакет за деньги, которых нет."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552017")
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
        await s.execute(
            update(Payment)
            .where(Payment.id == f"pay-{uid}")
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return {
            "id": refund_id,
            "payment_id": f"yk-{uid}",
            "status": "succeeded",
            "amount": {"value": "445.00", "currency": "RUB"},  # ЧАСТИЧНЫЙ возврат
        }

    async def fake_payment(s: Any, yk_id: str, **kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "890.00", "currency": "RUB"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_payment)
    assert (
        await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-pend"}})
    ).status_code == 200

    async with sm() as s:
        fresh = await s.get(Payment, f"pay-{uid}")
        assert fresh is not None and fresh.status == PaymentStatus.REFUNDED

    welcome = get_settings().tryon_welcome_credits_2_0
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == []
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


async def test_webhook_without_event_field_routes_refund(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Тело без поля `event` уводило id возврата в /payments/{id} → 404 → 502 → вечный ретрай:
    ровно тот баг, который D-76 и чинит, только в необслуженной ветке."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552018")
    p = await _paid_payment(sm, uid)

    async def missing_payment(s: Any, yk_id: str, **kw: Any) -> Any:
        return None  # в ЮKassa нет платежа с таким id — это id возврата

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", missing_payment)
    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)
    r = await api.post(WEBHOOK, json={"object": {"id": "rf-noevent"}})
    assert r.status_code == 200
    assert await billing_service.get_balance(sm, get_settings(), uid) == (
        get_settings().tryon_welcome_credits_2_0
    )


async def test_pending_refund_asks_for_retry(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Возврат ещё не succeeded (отставшая реплика) — 200 означал бы «больше не приходи»."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552019")
    p = await _paid_payment(sm, uid)

    async def pending_refund(s: Any, refund_id: str) -> dict[str, Any]:
        body = _refund_body(refund_id, p.yookassa_id or "", 890)
        body["status"] = "pending"
        return body

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", pending_refund)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-pending"}})
    assert r.status_code == 503


async def test_canceled_refund_is_final(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552020")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits_2_0

    async def canceled(s: Any, refund_id: str) -> dict[str, Any]:
        body = _refund_body(refund_id, p.yookassa_id or "", 890)
        body["status"] = "canceled"
        return body

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", canceled)
    r = await api.post(WEBHOOK, json={"event": "refund.succeeded", "object": {"id": "rf-cancel"}})
    assert r.status_code == 200  # окончательно: ретраить нечего
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 50


async def test_old_foreign_payment_is_not_retried_forever(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Счёт, выставленный в кабинете руками, к нам не относится. Сутки 503 с походом в API на
    каждую доставку — не то поведение, которое нужно."""
    _enable_billing(monkeypatch)
    old = (datetime.now(UTC) - timedelta(hours=3)).isoformat().replace("+00:00", "Z")

    async def foreign(s: Any, yk_id: str, **kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "1000.00", "currency": "RUB"},
            "metadata": {},
            "created_at": old,
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", foreign)
    r = await api.post(WEBHOOK, json={"event": "payment.succeeded", "object": {"id": "yk-manual"}})
    assert r.status_code == 200  # чужой и старый → закрываем


async def test_lost_refund_is_picked_up_by_reconcile(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Уведомление о возврате не доехало вовсе. Сверка по PENDING такое не видит — платёж
    SUCCEEDED. Нужна отдельная сверка возвратов, иначе деньги у пользователя и примерки тоже."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552021")
    p = await _paid_payment(sm, uid)
    welcome = get_settings().tryon_welcome_credits_2_0

    async def fake_list(s: Any, since: Any, limit: int = 100) -> list[dict[str, Any]]:
        return [{"id": "rf-lost", "status": "succeeded"}]

    async def fake_refund(s: Any, refund_id: str) -> dict[str, Any]:
        return _refund_body(refund_id, p.yookassa_id or "", 890)

    monkeypatch.setattr(billing_service, "_yk_list_refunds", fake_list)
    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fake_refund)

    done = await billing_service.reconcile_refunds(sm, get_settings())
    assert len(done) == 1 and done[0].credits == 50
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome
    # Повторный прогон: возврат уже в журнале — второй раз не снимаем.
    assert await billing_service.reconcile_refunds(sm, get_settings()) == []
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


async def test_admin_adjust_same_ticket_two_users(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Один номер обращения может закрывать коррекцию нескольким людям. Глобально уникальный
    ключ применял бы только первую, молча отвечая 200 на остальные (ревью D-76)."""
    mod = await _user(sm, "+79995552022", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: коррекция — супер-only
    a = await _user(sm, "+79995552023")
    b = await _user(sm, "+79995552024")
    welcome = get_settings().tryon_welcome_credits_2_0

    for uid in (a, b):
        r = await api.post(
            "/admin/billing/adjust",
            json={"user_id": uid, "amount": 1, "ticket": "SUP-77"},
            headers=_auth(mod),
        )
        assert r.status_code == 200 and r.json()["balance"] == welcome + 1


async def test_admin_adjust_two_moderators_one_ticket_credit_once(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """…и наоборот: два модератора, разбирающие ОДНО обращение, не должны начислить дважды.

    После R-42 ручка супер-only, и супер один (`ADMIN_USER_ID`); проверяем прежний инвариант —
    id оператора в ключ идемпотентности не входит — переключая, кто сейчас супер."""
    mod1 = await _user(sm, "+79995552025", moderator=True)
    mod2 = await _user(sm, "+79995552026", moderator=True)
    uid = await _user(sm, "+79995552027")
    welcome = get_settings().tryon_welcome_credits_2_0
    body = {"user_id": uid, "amount": 5, "ticket": "SUP-88"}

    monkeypatch.setattr(get_settings(), "admin_user_id", mod1)
    r1 = await api.post("/admin/billing/adjust", json=body, headers=_auth(mod1))
    monkeypatch.setattr(get_settings(), "admin_user_id", mod2)
    r2 = await api.post("/admin/billing/adjust", json=body, headers=_auth(mod2))
    assert r1.json()["balance"] == welcome + 5 and r2.json()["balance"] == welcome + 5


async def test_settle_refuses_payment_with_refund(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пакет не зачисляется, если по платежу уже возвращали деньги — иначе выдаём товар за
    деньги, которых нет."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552028")
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-{uid}",
            user_id=uid,
            product_key="tryon_10",
            amount_rub=249,
            credits=10,
            channel="app",
            yookassa_id=f"yk-{uid}",
            refunded_kop=12450,
        )
        s.add(p)
        await s.execute(
            update(Payment)
            .where(Payment.id == f"pay-{uid}")
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "249.00", "currency": "RUB"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == []
    assert await billing_service.get_balance(sm, get_settings(), uid) == (
        get_settings().tryon_welcome_credits_2_0
    )


async def test_failed_credit_notification_does_not_abort_the_batch(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review 2026-08-19: кредитный цикл сверки не был обёрнут, а соседний цикл
    возвратов — был.

    Зачисление к моменту уведомления УЖЕ закоммичено, отменять нечего. Но необёрнутое исключение
    рвало сам ЦИКЛ: первый сбойный WS/Telegram означал, что все ОСТАЛЬНЫЕ плательщики батча
    остаются молча неуведомлёнными — и навсегда, потому что на повторном прогоне их платёж уже
    SUCCEEDED и сверка его не подхватит. Это тот самый воркер, чья работа — держать обещание
    «зачисление не позднее часа».
    """
    _enable_billing(monkeypatch)
    credited = [(101, 10, "tryon_10"), (102, 50, "tryon_50"), (103, 10, "tryon_10")]
    notified: list[int] = []

    async def fake_reconcile(*_a: Any, **_kw: Any) -> list[tuple[int, int, str]]:
        return credited

    async def no_refunds(*_a: Any, **_kw: Any) -> list[Any]:
        return []

    async def fake_balance(*_a: Any, **_kw: Any) -> int:
        return 42

    async def flaky_ws(user_id: int, _payload: dict[str, Any]) -> None:
        if user_id == 101:  # первый в батче падает
            raise RuntimeError("сокет отвалился")
        notified.append(user_id)

    async def dead_tg(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("telegram 502")

    monkeypatch.setattr(billing_service, "reconcile_pending_payments", fake_reconcile)
    monkeypatch.setattr(billing_service, "reconcile_refunds", no_refunds)
    monkeypatch.setattr(billing_service, "get_balance", fake_balance)
    monkeypatch.setattr(manager, "send_to_user", flaky_ws)
    monkeypatch.setattr(tg_bot_service, "notify_credited", dead_tg)

    assert await reconcile_payments({}) == len(credited)
    # Сбой на первом не съел остальных: 102 и 103 уведомлены, несмотря на всегда падающий Telegram.
    assert notified == [102, 103]


async def test_reconcile_refuses_payment_yookassa_reports_as_refunded(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review 2026-08-19 (MED-1): единственная находка ревью, способная стоить денег.

    Сценарий детерминирован, а не гоночный. Оба вебхука потеряны (ротация секрета, лежащий бэк),
    оператор вернул деньги в кабинете. На восстановлении крон запускает `reconcile_pending_payments`
    РАНЬШЕ `reconcile_refunds` (см. порядок в `workers/billing_reconcile.py`). Платёж в ЮKassa —
    `succeeded`, локальный `refunded_kop` ещё 0, потому что наш обработчик возвратов не отрабатывал.
    Старый код видел «всё в порядке», зачислял пакет и слал «Зачислено ✅» — за деньги, которых уже
    нет. Клавбек приезжал следом и был ограничен НЕПОТРАЧЕННЫМ остатком, так что всё, что человек
    успевал сжечь в этом окне, оставалось бесплатным навсегда.

    Лечится тем, что источником правды становится ответ ЮKassa (`refunded_amount`), а не наш
    локальный счётчик, который к этому моменту заведомо мог отстать.
    """
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552031")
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
        await s.execute(
            update(Payment)
            .where(Payment.id == f"pay-{uid}")
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )

    async def fetch_succeeded_but_refunded(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",  # ЮKassa НЕ меняет статус на refunded — платёж прошёл
            "amount": {"value": "890.00", "currency": "RUB"},
            "refunded_amount": {"value": "890.00", "currency": "RUB"},  # ...но деньги вернули
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fetch_succeeded_but_refunded)

    welcome = get_settings().tryon_welcome_credits_2_0
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == []
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome, (
        "зачислили пакет за возвращённые деньги"
    )

    # Платёж уходит в терминальный REFUNDED — иначе сверка дёргала бы его каждый прогон вечно.
    async with sm() as s:
        p = await s.get(Payment, f"pay-{uid}")
        assert p is not None and p.status is PaymentStatus.REFUNDED


async def test_reconcile_still_credits_a_clean_payment(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Контроль к тесту выше: `refunded_amount` отсутствует / нулевой — зачисляем как обычно.
    Без этого «починка» могла бы просто перестать зачислять вообще, и тест выше был бы зелёным."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552032")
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
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )

    async def fetch_clean(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "249.00", "currency": "RUB"},
            "refunded_amount": {"value": "0.00", "currency": "RUB"},  # нулевой — не помеха
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fetch_clean)
    welcome = get_settings().tryon_welcome_credits_2_0
    assert await billing_service.reconcile_pending_payments(sm, get_settings()) == [
        (uid, 10, "tryon_10")
    ]
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome + 10


@pytest.mark.parametrize(
    "bad_id",
    ["../../me", "..", "yk 1", "yk/1", "yk?x=1", "a" * 65, "", "yk\n1"],
)
async def test_webhook_rejects_malformed_object_id(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, bad_id: str
) -> None:
    """Security review 2026-08-19 (M-2): `object.id` приходит из ТЕЛА запроса и дальше
    подставляется в путь исходящего вызова — `f"{api_url}/payments/{yk_id}"`.

    `httpx` нормализует `..` в пути, поэтому id вида `../../me` уводил АУТЕНТИФИЦИРОВАННЫЙ запрос
    (с merchant-кредами в заголовке) на произвольный эндпоинт кабинета ЮKassa — слепой SSRF внутрь
    платёжного API. Проверяем, что до исходящего вызова дело вообще не доходит.
    """
    _enable_billing(monkeypatch)
    called: list[str] = []

    async def spy_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        called.append(yk_id)
        return {"id": yk_id, "status": "succeeded", "amount": {"value": "1.00"}}

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", spy_fetch)
    monkeypatch.setattr(billing_service, "_yk_fetch_refund", spy_fetch)

    out = await billing_service.process_webhook(
        sm, get_settings(), {"event": "payment.succeeded", "object": {"id": bad_id}}
    )
    assert out is None
    assert called == [], f"кривой id {bad_id!r} доехал до исходящего запроса"


async def test_webhook_still_accepts_a_normal_object_id(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Контроль: настоящий UUID-подобный id ЮKassa проверку проходит — иначе «защита» просто
    выключила бы вебхук целиком, и тест выше был бы зелёным по неправильной причине."""
    _enable_billing(monkeypatch)
    called: list[str] = []

    async def spy_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        called.append(yk_id)
        return {"id": yk_id, "status": "pending", "amount": {"value": "1.00"}}

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", spy_fetch)
    real_id = "2c8f4a3b-000f-5000-9000-1b68e7b15f3b"
    await billing_service.process_webhook(
        sm, get_settings(), {"event": "payment.succeeded", "object": {"id": real_id}}
    )
    assert called == [real_id]


async def test_fallback_webhook_persists_yookassa_id_so_refunds_can_find_it(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review правок 2026-08-20 (H-1): регресс, внесённый фиксом MED-1.

    Путь: вебхук `payment.succeeded` обгоняет наш собственный UPDATE `yookassa_id` (гонка, ради
    которой fallback по `metadata.payment_id` и написан). `process_webhook` находит платёж по
    метаданным и присваивает `payment.yookassa_id = obj_id` — в памяти, БЕЗ флаша, потому что
    сессия создана с `autoflush=False`.

    Дальше `_settle_payment` делает `session.refresh(payment, with_for_update=True)` — и refresh
    МОЛЧА выбрасывает незафлашенное присвоение. Платёж коммитился SUCCEEDED с `yookassa_id = NULL`.

    Цена именно этого поля максимальная: `_process_refund` ищет платёж ЕДИНСТВЕННЫМ лукапом по
    `Payment.yookassa_id`. Возврат денег не нашёл бы цели ни через вебхук, ни через
    `reconcile_refunds` — клавбека не было бы никогда, и человек остался бы с полным пакетом за
    возвращённые деньги. Ровно то, что MED-1 закрывал.
    """
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552041")
    yk_id = f"yk-race-{uid}"
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=f"pay-{uid}",
                user_id=uid,
                product_key="tryon_10",
                amount_rub=249,
                credits=10,
                channel="app",
                yookassa_id=None,  # наш UPDATE ещё не прошёл — вебхук его обогнал
            )
        )

    async def fetch(s_: Any, _yk: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "249.00", "currency": "RUB"},
            "metadata": {"payment_id": f"pay-{uid}"},  # fallback-путь
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fetch)
    out = await billing_service.process_webhook(
        sm, get_settings(), {"event": "payment.succeeded", "object": {"id": yk_id}}
    )
    assert out is not None and out.credited is not None

    async with sm() as s:
        p = await s.get(Payment, f"pay-{uid}")
        assert p is not None and p.status is PaymentStatus.SUCCEEDED
        assert p.yookassa_id == yk_id, "yookassa_id потерян — возврат по этому платежу невозможен"

    # И главное: возврат ДЕЙСТВИТЕЛЬНО находит платёж по этому id.
    async def fetch_refund(s_: Any, _rid: str, **_kw: Any) -> dict[str, Any]:
        return {
            "id": "ref-1",
            "status": "succeeded",
            "payment_id": yk_id,
            "amount": {"value": "249.00", "currency": "RUB"},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_refund", fetch_refund)
    res = await billing_service.process_webhook(
        sm, get_settings(), {"event": "refund.succeeded", "object": {"id": "ref-1"}}
    )
    assert res is not None and res.refunded is not None, "возврат не нашёл платёж"
    assert res.refunded.user_id == uid


async def _wait_for_billing_lock_waiter(
    sm: async_sessionmaker[AsyncSession], user_id: int, wait_sec: float = 10.0
) -> bool:
    """Ждёт, пока КТО-ТО реально встанет в очередь за billing-локом этого пользователя.

    Не `sleep` наугад: спрашиваем сам Postgres. Ungranted-запись в `pg_locks` — это факт
    «бэкенд стоит и ждёт», а не догадка по таймингу, поэтому тест не становится флейким под
    нагрузкой (медленная машина = дольше поллим, а не другой вердикт).

    Ключ двухаргументного `pg_advisory_xact_lock(int4, int4)` виден как пара (classid, objid),
    так что сверяем ИМЕННО наш `_LOCK_CLASS` и наш user_id, а не «какой-нибудь advisory-лок».
    """
    q = text(
        "SELECT classid, objid FROM pg_locks "
        "WHERE locktype = 'advisory' AND NOT granted "
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    want = (billing_service._LOCK_CLASS, user_id)
    deadline = time.monotonic() + wait_sec
    async with sm() as probe:
        while time.monotonic() < deadline:
            rows = (await probe.execute(q)).all()
            if want in {(int(c), int(o)) for c, o in rows}:
                return True
            await probe.rollback()
            await asyncio.sleep(0.05)
    return False


async def test_settle_takes_the_user_lock_before_reading_its_guards(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ревью правок 2026-08-20: вторая половина фикса MED-1, не покрытая НИЧЕМ.

    Фикс состоял из двух частей. Первую — «источник правды по возврату это ответ ЮKassa, а не
    наш счётчик» — ловит `test_reconcile_refuses_to_credit_a_payment_yookassa_says_was_refunded`.
    Вторую — «advisory-лок берётся ДО чтения guard'ов, и строка платежа перечитывается под ним»
    — не ловило ничего: `_lock` + `refresh(with_for_update=True)` можно было вырезать из
    `_settle_payment` целиком, и все 997 тестов оставались зелёными.

    Сценарий ровно тот, из-за которого правка и появилась, и он НЕ гипотетический — обе
    половинки живые и идут разными путями (вебхук зачисления / вебхук возврата, а то и вовсе
    крон-сверка в другом воркере):

    1. Приходит `payment.succeeded`. Мы спрашиваем ЮKassa — «succeeded, возвратов нет». Снимок
       честный: на тот момент их и правда не было.
    2. Ровно в это окно оператор возвращает деньги в кабинете. Обработчик возврата берёт
       billing-лок пользователя, проставляет платежу терминальный REFUNDED и коммитит.
    3. Зачисление просыпается. Его guard'ы (`payment.status`, `payment.refunded_kop`) читались
       бы из снимка, взятого на шаге 1 — то есть из «PENDING, ничего не возвращено». Пакет
       ложится ПОВЕРХ возврата: человек получает 50 примерок за деньги, которых уже нет, и
       клавбек этого уже не догонит (он ограничен непотраченным остатком).

    Держим лок руками, как `test_deal_lock_order` держит строку вещи: `_process_refund` берёт
    этот же лок самым первым шагом, поэтому holder — его честный дублёр, зато интерливинг задан
    жёстко и без гонки за то, кто успеет первым.

    Тест с зубами по обеим половинкам:
    · убрать `await _lock(...)` → зачисление никуда не встаёт, ждать в `pg_locks` некого →
      падает `assert await _wait_for_billing_lock_waiter(...)`;
    · убрать `await session.refresh(payment, with_for_update=True)` → встать-то встанет, но
      проснётся со старым снимком PENDING и зачислит → падает `assert out is None`.
    """
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995552042")
    pid, yk_id = f"pay-{uid}", f"yk-lock-{uid}"
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=pid,
                user_id=uid,
                product_key="tryon_50",
                amount_rub=890,
                credits=50,
                channel="app",
                yookassa_id=yk_id,
            )
        )

    async def fetch(_s: Any, _yk: str, **_kw: Any) -> dict[str, Any]:
        # Ответ снят ДО возврата — поэтому проверка `refunded_amount` (первая половина MED-1)
        # здесь честно пропускает платёж, и всё держится ровно на локе.
        return {
            "id": yk_id,
            "status": "succeeded",
            "amount": {"value": "890.00", "currency": "RUB"},
            "refunded_amount": {"value": "0.00", "currency": "RUB"},
            "metadata": {},
        }

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fetch)

    async with sm() as holder, holder.begin():
        # holder = обработчик возврата на своём первом шаге.
        await billing_service._lock(holder, uid)

        task = asyncio.create_task(
            billing_service.process_webhook(
                sm, get_settings(), {"event": "payment.succeeded", "object": {"id": yk_id}}
            )
        )
        assert await _wait_for_billing_lock_waiter(sm, uid), (
            "зачисление не встало в очередь за billing-локом пользователя — значит guard'ы "
            "читаются без лока и обработчик возврата вклинится между проверкой и начислением "
            "(MED-1)"
        )
        assert not task.done(), "зачисление проехало мимо лока"

        # Возврат дописывает то же, что пишет `_process_refund` по НЕЗАЧИСЛЕННОМУ платежу:
        # деньги вернули целиком, снимать пока нечего, статус — терминальный.
        await holder.execute(
            update(Payment)
            .where(Payment.id == pid)
            .values(status=PaymentStatus.REFUNDED, refunded_kop=890 * 100)
        )
    # Выход из holder.begin() = коммит и освобождение лока → зачисление просыпается.

    out = await asyncio.wait_for(task, timeout=15)
    assert out is None, "пакет зачислен поверх уже возвращённого платежа"

    welcome = get_settings().tryon_welcome_credits_2_0
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome, (
        "примерки за возвращённые деньги"
    )
    async with sm() as s:
        p = await s.get(Payment, pid)
        assert p is not None and p.status is PaymentStatus.REFUNDED, (
            "терминальный REFUNDED затёрт зачислением"
        )
