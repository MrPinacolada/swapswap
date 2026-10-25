"""D-55 PR-B1: инварианты биллинга примерок — уровень test_points_service.

Welcome-грант идемпотентен навсегда; SPEND/REVERT retry-safe; webhook зачисляет ровно один
раз и верит ТОЛЬКО платежу, перечитанному из API ЮKassa (spoof-тело / подмена суммы не
зачисляют); анти-дабл-сабмит переиспользует живой PENDING; дневной кап поверх кредитов.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import func as safunc
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.services import billing_service, tg_bot_service


@pytest.fixture(autouse=True)
def _welcome_1x(monkeypatch: pytest.MonkeyPatch) -> None:
    """Волна 3: приветственный грант D-55 с релизом 2.0 — 0 (владелец 20.10). Здесь проверяется
    механика кошелька 1.x, ей нужен ненулевой грант — прежние 3."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits_2_0", 3)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def _ledger_sum(sm: async_sessionmaker[AsyncSession], uid: int) -> int:
    async with sm() as s:
        total = await s.scalar(
            select(safunc.coalesce(safunc.sum(TryonCredit.amount), 0)).where(
                TryonCredit.user_id == uid
            )
        )
        return int(total or 0)


def _enable_billing(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "billing_webhook_path_secret", "whsec-test-0123456789")


# --- welcome-грант + баланс ------------------------------------------------------------------


async def test_welcome_grant_lazy_and_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551001")
    r1 = await api.get("/billing/balance", headers=_auth(uid))
    r2 = await api.get("/billing/balance", headers=_auth(uid))
    welcome = get_settings().tryon_welcome_credits_2_0
    assert r1.json()["balance"] == welcome and r2.json()["balance"] == welcome
    async with sm() as s:
        grants = (
            await s.execute(
                select(TryonCredit).where(
                    TryonCredit.user_id == uid,
                    TryonCredit.type == TryonCreditType.WELCOME_GRANT,
                )
            )
        ).scalars().all()
        assert len(grants) == 1  # второго гранта не бывает никогда


async def test_billing_config_shape_and_disabled_default(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551002")
    r = await api.get("/billing/config", headers=_auth(uid))
    body = r.json()
    assert r.status_code == 200
    assert body["enabled"] is False  # kill-switch по умолчанию выключен
    keys = {p["key"] for p in body["products"]}
    assert keys == set(get_settings().billing_products)
    assert all(p["credits"] > 0 and p["price_rub"] > 0 for p in body["products"])
    assert body["balance"] == get_settings().tryon_welcome_credits_2_0


async def test_create_payment_disabled_503(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551003")
    r = await api.post(
        "/billing/payments",
        json={"product_key": "tryon_10", "channel": "app"},
        headers=_auth(uid),
    )
    assert r.status_code == 503 and r.json()["error"] == "billing_disabled"


# --- создание платежа ------------------------------------------------------------------------


async def test_create_payment_and_pending_reuse(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Платёж создаётся в ЮKassa (Idempotence-Key = наш id); повторный сабмит того же продукта
    в окне возвращает ТОТ ЖЕ payment (анти-дабл-сабмит, BA gap 11)."""
    _enable_billing(monkeypatch)
    calls: list[dict[str, Any]] = []

    async def fake_create(s: Any, idem_key: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append({"idem": idem_key, "body": body})
        return {
            "id": f"yk-{idem_key[:8]}",
            "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout/x"},
        }

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    monkeypatch.setattr(get_settings(), "yookassa_send_receipt", True)  # проверяем формат чека
    uid = await _user(sm, "+79995551004")
    r1 = await api.post(
        "/billing/payments",
        json={"product_key": "tryon_10", "channel": "landing"},
        headers=_auth(uid),
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["confirmation_url"].startswith("https://")
    # при включённой ККТ чек уходит с телефоном покупателя и суммой снапшота
    receipt = calls[0]["body"]["receipt"]
    price = get_settings().billing_products["tryon_10"]["price_rub"]
    assert receipt["customer"]["phone"] == "+79995551004"
    assert receipt["items"][0]["vat_code"] == 1  # «без НДС» — верно и для НПД, и для УСН
    assert calls[0]["body"]["amount"]["value"] == f"{price}.00"

    r2 = await api.post(
        "/billing/payments",
        json={"product_key": "tryon_10", "channel": "landing"},
        headers=_auth(uid),
    )
    assert r2.json()["payment_id"] == body1["payment_id"]  # переиспользован живой PENDING
    assert len(calls) == 1  # второго платежа в ЮKassa не создавали


async def test_create_payment_unknown_product_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551005")
    r = await api.post(
        "/billing/payments",
        json={"product_key": "tryon_9000", "channel": "app"},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "unknown_product"


# --- webhook ---------------------------------------------------------------------------------


async def _pending_payment(
    sm: async_sessionmaker[AsyncSession], uid: int, *, rub: int = 249, credits: int = 10
) -> Payment:
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-{uid}",
            user_id=uid,
            product_key="tryon_10",
            amount_rub=rub,
            credits=credits,
            channel="app",
            yookassa_id=f"yk-{uid}",
            confirmation_url="https://yoomoney.ru/checkout/x",
        )
        s.add(p)
    return p


def _api_payment(yk_id: str, *, status: str = "succeeded", rub: int = 249) -> dict[str, Any]:
    return {
        "id": yk_id,
        "status": status,
        "amount": {"value": f"{rub}.00", "currency": "RUB"},
        "metadata": {},
    }


async def test_webhook_credits_exactly_once(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551006")
    p = await _pending_payment(sm, uid)

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return _api_payment(yk_id)

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    hook = {"event": "payment.succeeded", "object": {"id": p.yookassa_id}}
    r1 = await api.post("/billing/webhook/whsec-test-0123456789", json=hook)
    r2 = await api.post("/billing/webhook/whsec-test-0123456789", json=hook)  # ретрай ЮKassa
    assert r1.status_code == 200 and r2.status_code == 200
    # welcome (10) + пакет (10) — покупка зачислена ровно один раз
    assert await _ledger_sum(sm, uid) == get_settings().tryon_welcome_credits_2_0 + 10
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None and fresh.status == PaymentStatus.SUCCEEDED


async def test_webhook_wrong_secret_404(api: httpx.AsyncClient) -> None:
    r = await api.post("/billing/webhook/wrong", json={"object": {"id": "yk-x"}})
    assert r.status_code == 404


async def test_webhook_trusts_api_not_body(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spoof-POST «succeeded» при реальном статусе pending в API — ничего не зачисляет."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551007")
    p = await _pending_payment(sm, uid)

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return _api_payment(yk_id, status="pending")

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(
        "/billing/webhook/whsec-test-0123456789",
        json={"event": "payment.succeeded", "object": {"id": p.yookassa_id, "status": "succeeded"}},
    )
    assert r.status_code == 200
    assert await _ledger_sum(sm, uid) == 0  # даже welcome не трогали
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None and fresh.status == PaymentStatus.PENDING


async def test_webhook_amount_mismatch_refuses_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Аудит 2.2: раньше отвечали 200 и платёж навсегда оставался PENDING — ЮKassa считала
    уведомление доставленным и больше не ретраила. Теперь 503 = «доставь ещё раз»."""
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551008")
    p = await _pending_payment(sm, uid, rub=249)

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return _api_payment(yk_id, rub=1)  # сумма из API не сошлась со снапшотом

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(
        "/billing/webhook/whsec-test-0123456789",
        json={"object": {"id": p.yookassa_id}},
    )
    assert r.status_code == 503 and r.json()["error"] == "webhook_retry"
    assert await _ledger_sum(sm, uid) == 0
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None and fresh.status == PaymentStatus.PENDING


async def test_webhook_canceled_marks_payment(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551009")
    p = await _pending_payment(sm, uid)

    async def fake_fetch(s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return _api_payment(yk_id, status="canceled")

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(
        "/billing/webhook/whsec-test-0123456789", json={"object": {"id": p.yookassa_id}}
    )
    assert r.status_code == 200
    async with sm() as s:
        fresh = await s.get(Payment, p.id)
        assert fresh is not None and fresh.status == PaymentStatus.CANCELED
    assert await _ledger_sum(sm, uid) == 0


# --- spend / revert --------------------------------------------------------------------------


async def test_spend_and_revert_idempotent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    s = get_settings()
    uid = await _user(sm, "+79995551010")
    balance = await billing_service.spend(sm, s, uid, "req-1")
    assert balance == s.tryon_welcome_credits_2_0 - 1
    # реверт retry-safe: две попытки — одна строка
    await billing_service.revert_spend(sm, uid, "req-1")
    await billing_service.revert_spend(sm, uid, "req-1")
    assert await _ledger_sum(sm, uid) == s.tryon_welcome_credits_2_0


async def test_spend_overdraft_raises(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits_2_0", 1)
    uid = await _user(sm, "+79995551011")
    await billing_service.spend(sm, get_settings(), uid, "req-a")
    with pytest.raises(billing_service.NoCredits):
        await billing_service.spend(sm, get_settings(), uid, "req-b")


async def test_webhook_look_purchase_credits_look_wallet_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-55 амендмент: кошельки независимы — покупка пакета ОБРАЗОВ не трогает баланс примерок."""
    from app.models.enums import CreditWallet

    _enable_billing(monkeypatch)
    uid = await _user(sm, "+79995551012")
    async with sm() as s, s.begin():
        p = Payment(
            id=f"pay-look-{uid}",
            user_id=uid,
            product_key="look_5",
            amount_rub=399,
            credits=5,
            channel="landing",
            yookassa_id=f"yk-look-{uid}",
            confirmation_url="https://yoomoney.ru/checkout/x",
        )
        s.add(p)

    async def fake_fetch(st: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        return _api_payment(yk_id, rub=399)

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    r = await api.post(
        "/billing/webhook/whsec-test-0123456789", json={"object": {"id": f"yk-look-{uid}"}}
    )
    assert r.status_code == 200
    tryon_b, look_b = await billing_service.get_balances(sm, get_settings(), uid)
    assert look_b == 5
    assert tryon_b == get_settings().tryon_welcome_credits_2_0  # только ленивый welcome, без пакета
    # и наоборот: SPEND из TRYON не видит LOOK-баланс
    await billing_service.spend(sm, get_settings(), uid, "iso-1", CreditWallet.TRYON)
    _, look_after = await billing_service.get_balances(sm, get_settings(), uid)
    assert look_after == 5


async def test_balance_endpoint_returns_both_wallets(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551013")
    r = await api.get("/billing/balance", headers=_auth(uid))
    body = r.json()
    assert body["balance"] == get_settings().tryon_welcome_credits_2_0
    assert body["look_balance"] == 0


async def test_public_catalog_no_auth_shows_prices(api: httpx.AsyncClient) -> None:
    """Витрина цен для /pricing: ЮKassa требует видимый прайс БЕЗ авторизации, и он должен
    работать даже при выключенной кассе (цены есть, кнопки оплаты нет)."""
    r = await api.get("/billing/products")  # без Authorization
    assert r.status_code == 200, r.text
    body = r.json()
    s = get_settings()
    assert body["enabled"] is False  # kill-switch выключен по умолчанию
    assert {p["key"] for p in body["products"]} == set(s.billing_products)
    wallets = {p["wallet"] for p in body["products"]}
    assert wallets == {"tryon", "look"}  # оба кошелька на витрине
    assert body["free_tryon_credits"] == s.tryon_welcome_credits_2_0
    assert body["free_look_credits"] == s.wardrobe_tryon_free_looks
    assert "balance" not in body  # публичная ручка не отдаёт ничего пользовательского


async def test_no_receipt_by_default_npd_regime(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Режим владельца — НПД: плательщик НПД от ККТ освобождён (54-ФЗ ст. 2 п. 2.2) и формирует
    чек в «Мой налог». Магазину без подключённых «Чеков» лишний receipt ломает создание платежа,
    поэтому по умолчанию его НЕ отправляем."""
    _enable_billing(monkeypatch)
    calls: list[dict[str, Any]] = []

    async def fake_create(s: Any, idem_key: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append(body)
        return {"id": "yk-npd", "confirmation": {"confirmation_url": "https://yoomoney.ru/c/x"}}

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    uid = await _user(sm, "+79995551014")
    r = await api.post(
        "/billing/payments", json={"product_key": "look_1", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    assert "receipt" not in calls[0]
    assert calls[0]["amount"]["value"] == "99.00"  # сумма всё равно снапшот прайса


@pytest.mark.asyncio
async def test_nudge_endpoint_asks_bot_and_hides_link_state(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /billing/nudge — единственный выход для iOS: кассы в приложении нет, поэтому
    сообщение уходит ВНЕ приложения. Ручка всегда 204 (привязан юзер или нет — не наше дело
    сообщать клиенту) и передаёт кошелёк, который реально опустел."""
    calls: list[object] = []

    async def fake_notify(sm_: object, redis: object, s: object, user_id: int,
                          wallet: object = None) -> bool:
        calls.append(wallet)
        return False  # не привязан — ручка всё равно обязана ответить 204

    monkeypatch.setattr(tg_bot_service, "notify_no_credits", fake_notify)

    uid = await _user(sm, "+79993334455")
    r = await api.post("/billing/nudge", json={"wallet": "look"}, headers=_auth(uid))
    assert r.status_code == 204, r.text
    assert calls == [CreditWallet.LOOK]

    r = await api.post("/billing/nudge", json={}, headers=_auth(uid))
    assert r.status_code == 204  # по умолчанию — кошелёк примерок
    assert calls[-1] == CreditWallet.TRYON


@pytest.mark.asyncio
async def test_balance_endpoint_carries_no_prices(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """iOS читает ТОЛЬКО эту ручку: в ответе не должно быть ни продуктов, ни цен —
    иначе прайс приедет в iOS-бандл окольным путём (Apple 3.1.1(a))."""
    uid = await _user(sm, "+79993334456")
    r = await api.get("/billing/balance", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"balance", "look_balance"}
