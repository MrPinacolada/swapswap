"""billing_service — D-55: пакеты примерок за деньги. Единственная точка мутаций баланса примерок.

Инварианты (зеркало points_service, инвариант №1):
  1. balance(user) = SUM(TryonCredit.amount); журнал append-only, поле-баланса нет.
  2. Каждая мутация — в одной транзакции: advisory-lock (СВОЁ пространство ключей, не
     пересекается с баллами) → пересчёт под локом → overdraft-reject → append
     ON CONFLICT(idempotency_key) DO NOTHING.
  3. Списание — HOLD/RELEASE-форма без лишней строки: SPEND −1 пишется в БЫСТРОЙ транзакции
     ДО вызова провайдера (лок держится миллисекунды, не 60-секундный HTTP); фейл провайдера →
     SPEND_REVERT +1 отдельной быстрой транзакцией. Не-revert'нутый SPEND и есть списание.
  4. Webhook ЮKassa доверяет ТОЛЬКО платежу, перечитанному из их API (spoof-POST без
     реального платежа ничего не зачислит); сумма сверяется со снапшотом Payment.
  5. Деньги ↔ баллы изолированы полностью (юр. инвариант D-14/D-55).

Welcome-грант — lifetime, начисляется лениво при первом обращении к балансу (существующим
юзерам зачислен бэкфилл-миграцией); ON CONFLICT делает грант идемпотентным навсегда.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit as TC
from app.services import analytics

_log = logging.getLogger("swap.billing")

# Два-аргументное advisory-lock пространство (int4, int4) — НЕ пересекается с однимаргументным
# int8-локом points_service. user_id как int4 хватает до 2.1 млрд аккаунтов.
_LOCK_CLASS = 0x55D  # 1373 ≈ «D-55»
_YK_TIMEOUT = 15.0


class BillingDisabled(AppError):
    def __init__(self) -> None:
        super().__init__("billing_disabled", "Покупка примерок сейчас недоступна.", 503)


class UnknownProduct(AppError):
    def __init__(self) -> None:
        super().__init__("unknown_product", "Такого пакета нет.", 422)


class NoCredits(AppError):
    """402 — отличим от consent-гейта (403) и дневного анти-абьюз капа (429). Код зависит от
    кошелька: клиенты открывают paywall с пакетами СВОЕГО кошелька."""

    def __init__(self, wallet: CreditWallet = CreditWallet.TRYON) -> None:
        if wallet == CreditWallet.LOOK:
            super().__init__("look_no_credits", "Примерки образов закончились.", 402)
        else:
            super().__init__("tryon_no_credits", "Примерки закончились.", 402)


class YookassaUnavailable(AppError):
    def __init__(self) -> None:
        super().__init__("payment_provider_unavailable", "Платёжный сервис недоступен.", 502)


class WebhookRetry(AppError):
    """5xx в ответ ЮKassa = «доставь ещё раз» (аудит 2.2).

    Раньше нерешённые случаи (платёж не найден, сумма не сошлась) отвечали 200: ЮKassa считала
    уведомление доставленным и больше не ретраила, а платёж навсегда оставался PENDING —
    деньги списаны, примерки не начислены. 200 допустим ТОЛЬКО когда решение окончательное.
    """

    def __init__(self, reason: str) -> None:
        super().__init__("webhook_retry", "Уведомление принято не полностью.", 503)
        self.reason = reason


def wallet_of(product_key: str) -> CreditWallet:
    """Кошелёк продукта — по префиксу ключа (tryon_* | look_*)."""
    return CreditWallet.LOOK if product_key.startswith("look_") else CreditWallet.TRYON


async def _lock(session: AsyncSession, user_id: int) -> None:
    # Один лок на юзера покрывает ОБА кошелька — мутации сериализуются, балансы раздельны.
    await session.execute(select(func.pg_advisory_xact_lock(_LOCK_CLASS, user_id)))


async def _balance(
    session: AsyncSession, user_id: int, wallet: CreditWallet = CreditWallet.TRYON
) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(TC.amount), 0)).where(
            TC.user_id == user_id, TC.wallet == wallet
        )
    )
    return int(total or 0)


async def _ensure_welcome(session: AsyncSession, s: Settings, user_id: int) -> None:
    """Идемпотентный lifetime-грант — ТОЛЬКО кошелёк TRYON (вызывать под _lock). Ключ
    welcome:{uid} совпадает с бэкфилл-миграцией — второго гранта не будет никогда. У LOOK
    welcome-гранта в журнале нет: бесплатный 1 лук живёт счётчиком users.wardrobe_tryon_used
    (промо-механика D-66, вне ledger'а)."""
    await session.execute(
        pg_insert(TC)
        .values(
            user_id=user_id,
            wallet=CreditWallet.TRYON,
            type=TryonCreditType.WELCOME_GRANT,
            amount=s.tryon_welcome_credits,
            idempotency_key=f"welcome:{user_id}",
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
    )


async def _apply(
    session: AsyncSession,
    *,
    user_id: int,
    tx_type: TryonCreditType,
    amount: int,
    idempotency_key: str,
    wallet: CreditWallet = CreditWallet.TRYON,
    related_payment_id: str | None = None,
) -> tuple[int, bool]:
    """(balance_after, applied). Вызывать под _lock в открытой транзакции."""
    existing = await session.scalar(select(TC.id).where(TC.idempotency_key == idempotency_key))
    if existing is not None:
        return await _balance(session, user_id, wallet), False
    balance = await _balance(session, user_id, wallet)
    if balance + amount < 0:
        raise NoCredits(wallet)
    inserted = await session.scalar(
        pg_insert(TC)
        .values(
            user_id=user_id,
            wallet=wallet,
            type=tx_type,
            amount=amount,
            idempotency_key=idempotency_key,
            related_payment_id=related_payment_id,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(TC.id)
    )
    applied = inserted is not None
    return (balance + amount if applied else balance), applied


_FREE_TYPES = frozenset(
    {TryonCreditType.WELCOME_GRANT, TryonCreditType.BOT_BONUS, TryonCreditType.ADMIN_ADJUST}
)


def allocate_lots(rows: Sequence[tuple[TryonCreditType, int, str | None]]) -> dict[str, int]:
    """Сколько единиц КАЖДОГО платежа осталось неиспользованными.

    Зачем: оферта п. 4.2 считает возврат как «цена пакета × неиспользованные единицы ЭТОГО
    пакета ÷ размер пакета», а п. 4.5 обещает, что бесплатные единицы тратятся первыми и в
    возврат не входят. В журнале SPEND −1 пишется «в общую кучу» и не помнит, из какого
    начисления списан, поэтому принадлежность восстанавливаем проигрыванием журнала.
    Политика — approve PM 2026-07-31: бесплатные лоты первыми, дальше покупки FIFO.

    Проигрывать нужно ПОСЛЕДОВАТЕЛЬНО, а не раскладывать итоговую сумму списаний: списание
    может уйти только в лот, который на тот момент уже существовал. Иначе бонус, пришедший
    ПОСЛЕ того как пакет был потрачен, задним числом «оплатил» те списания и раздул возврат.

    rows — (type, amount, related_payment_id) в порядке created_at, id. Функция чистая:
    вся политика возвратов тестируется без БД.
    """
    free: list[list[int]] = []  # [[остаток], ...] — бесплатные лоты в порядке появления
    paid: list[tuple[str, list[int]]] = []  # (payment_id, [остаток]) — покупки, FIFO
    # Куда ушла каждая списанная единица: SPEND_REVERT возвращает её в тот же лот (LIFO),
    # иначе реверт мог бы «перекинуть» единицу из платного лота в бесплатный и наоборот.
    consumed: list[list[int]] = []

    def _take(units: int) -> None:
        for _ in range(units):
            lot = next((slot for slot in free if slot[0] > 0), None)
            if lot is None:
                lot = next((slot for _pid, slot in paid if slot[0] > 0), None)
            if lot is None:
                return  # списание сверх начислений — овердрафт-гейт такого не пропускает
            lot[0] -= 1
            consumed.append(lot)

    def _give_back(units: int) -> None:
        for _ in range(units):
            if consumed:
                consumed.pop()[0] += 1

    for tx_type, amount, payment_id in rows:
        if amount == 0:
            continue
        if amount > 0:
            if tx_type == TryonCreditType.SPEND_REVERT:
                _give_back(amount)
            elif tx_type == TryonCreditType.PURCHASE and payment_id:
                paid.append((payment_id, [amount]))
            elif tx_type in _FREE_TYPES:
                free.append([amount])
            else:  # неизвестный положительный тип — считаем бесплатным, возврату не подлежит
                free.append([amount])
        elif tx_type == TryonCreditType.REFUND_CLAWBACK and payment_id:
            # Возврат бьёт по СВОЕМУ платежу, а не по общей очереди.
            lot = next((slot for pid, slot in paid if pid == payment_id), None)
            if lot is not None:
                lot[0] = max(0, lot[0] + amount)
        else:  # SPEND, ADMIN_ADJUST со знаком минус, прочие списания
            _take(-amount)

    return {payment_id: slot[0] for payment_id, slot in paid}


async def unspent_by_payment(
    session: AsyncSession, user_id: int, wallet: CreditWallet
) -> dict[str, int]:
    """Остатки по платежам из журнала (вызывать под _lock, если результат влияет на запись)."""
    rows = (
        await session.execute(
            select(TC.type, TC.amount, TC.related_payment_id)
            .where(TC.user_id == user_id, TC.wallet == wallet)
            .order_by(TC.created_at, TC.id)
        )
    ).all()
    return allocate_lots([(r[0], r[1], r[2]) for r in rows])


async def get_balance(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> int:
    """Баланс кошелька; для TRYON — с ленивым welcome-грантом (первое обращение = грант)."""
    async with sm() as session, session.begin():
        await _lock(session, user_id)
        if wallet == CreditWallet.TRYON:
            await _ensure_welcome(session, s, user_id)
        return await _balance(session, user_id, wallet)


async def get_balances(
    sm: async_sessionmaker[AsyncSession], s: Settings, user_id: int
) -> tuple[int, int]:
    """(tryon, look) одной транзакцией — для /billing/config|balance."""
    async with sm() as session, session.begin():
        await _lock(session, user_id)
        await _ensure_welcome(session, s, user_id)
        return (
            await _balance(session, user_id, CreditWallet.TRYON),
            await _balance(session, user_id, CreditWallet.LOOK),
        )


async def spend(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    request_key: str,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> int:
    """SPEND −1 в быстрой транзакции ДО вызова провайдера. Возвращает баланс после.
    0 на балансе → NoCredits(wallet) (402)."""
    async with sm() as session, session.begin():
        await _lock(session, user_id)
        if wallet == CreditWallet.TRYON:
            await _ensure_welcome(session, s, user_id)
        balance, _ = await _apply(
            session,
            user_id=user_id,
            wallet=wallet,
            tx_type=TryonCreditType.SPEND,
            amount=-1,
            idempotency_key=f"spend:{request_key}",
        )
        return balance


async def revert_spend(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    request_key: str,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> None:
    """SPEND_REVERT +1 после фейла провайдера (тем же request_key + суффикс — идемпотентно).
    Никогда не роняет вызывающий флоу: неудача реверта = потерянная примерка юзера, это
    лог-и-чини, а не 500 поверх ошибки провайдера."""
    try:
        async with sm() as session, session.begin():
            await _lock(session, user_id)
            await _apply(
                session,
                user_id=user_id,
                wallet=wallet,
                tx_type=TryonCreditType.SPEND_REVERT,
                amount=1,
                idempotency_key=f"spend:{request_key}:revert",
            )
    except Exception:  # noqa: BLE001
        _log.exception("billing: SPEND_REVERT failed user=%s key=%s", user_id, request_key)


async def grant_bot_bonus(session: AsyncSession, s: Settings, user_id: int) -> bool:
    """BOT_BONUS +N внутри ОТКРЫТОЙ транзакции линковки (PR-B2). Один раз на юзера — ключ
    botbonus:{uid}; «один раз на tg-аккаунт» обеспечивает TgBonusChat в tg_bot_service.
    True = бонус реально начислен (не идемпотентный повтор)."""
    await _lock(session, user_id)
    await _ensure_welcome(session, s, user_id)
    _, applied = await _apply(
        session,
        user_id=user_id,
        tx_type=TryonCreditType.BOT_BONUS,
        amount=s.tryon_bot_bonus_credits,
        idempotency_key=f"botbonus:{user_id}",
    )
    return applied


def products_out(s: Settings) -> list[dict[str, int | str]]:
    """Каталог для /billing/config (клиент цены НЕ хардкодит — их нет в бандле, D-55 §9).
    wallet — по префиксу ключа: клиенты группируют секции «Примерки» / «Луки»."""
    return [
        {
            "key": key,
            "credits": p["credits"],
            "price_rub": p["price_rub"],
            "wallet": wallet_of(key).value.lower(),
        }
        for key, p in s.billing_products.items()
    ]


def _yk_auth(s: Settings) -> tuple[str, str]:
    return (s.yookassa_shop_id, s.yookassa_secret_key)


async def create_payment(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    user_id: int,
    user_phone: str,
    product_key: str,
    channel: str,
) -> Payment:
    """PENDING-платёж у нас → платёж в ЮKassa (Idempotence-Key = наш id) → confirmation_url.

    Анти-дабл-сабмит (BA gap 11): живой PENDING того же user+product моложе
    billing_pending_reuse_min с готовым confirmation_url возвращается повторно вместо
    создания нового.
    """
    if not (s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key):
        raise BillingDisabled()
    product = s.billing_products.get(product_key)
    if product is None:
        raise UnknownProduct()

    async with sm() as session, session.begin():
        reuse_after = datetime.now(UTC) - timedelta(minutes=s.billing_pending_reuse_min)
        existing = await session.scalar(
            select(Payment)
            .where(
                Payment.user_id == user_id,
                Payment.product_key == product_key,
                Payment.status == PaymentStatus.PENDING,
                Payment.confirmation_url.is_not(None),
                Payment.created_at > reuse_after,
            )
            .order_by(Payment.created_at.desc())
            .limit(1)
        )
        if existing is not None:
            return existing

        payment = Payment(
            id=str(uuid.uuid4()),
            user_id=user_id,
            product_key=product_key,
            amount_rub=product["price_rub"],
            credits=product["credits"],
            channel=channel,
        )
        session.add(payment)
        payment_id, amount_rub, credits = payment.id, payment.amount_rub, payment.credits

    # HTTP к ЮKassa — ВНЕ БД-транзакции (никогда не держим лок через сеть).
    body: dict[str, Any] = {
        "amount": {"value": f"{amount_rub}.00", "currency": "RUB"},
        "capture": True,
        "confirmation": {"type": "redirect", "return_url": s.billing_return_url},
        "description": f"Пакет виртуальных примерок SWAP: {credits} шт.",
        "metadata": {"payment_id": payment_id},
    }
    # Фискальный чек через ЮKassa нужен только при ККТ. Режим владельца — НПД (2026-07-30), а
    # плательщик НПД от ККТ освобождён (54-ФЗ ст. 2 п. 2.2) и формирует чек в «Мой налог».
    # Флаг off по умолчанию: магазину без подключённых «Чеков» лишний receipt ломает создание
    # платежа. Появится касса — один флип YOOKASSA_SEND_RECEIPT=true, код уже готов.
    if s.yookassa_send_receipt:
        body["receipt"] = {
            "customer": {"phone": user_phone},
            "items": [
                {
                    "description": f"Виртуальная примерка одежды, пакет {credits} шт.",
                    "quantity": "1.00",
                    "amount": {"value": f"{amount_rub}.00", "currency": "RUB"},
                    "vat_code": 1,  # «без НДС» — верно и для НПД, и для УСН
                    "payment_subject": "service",
                    "payment_mode": "full_payment",
                }
            ],
        }
    data = await _yk_create(s, payment_id, body)
    yk_id = data.get("id")
    confirmation_url = (data.get("confirmation") or {}).get("confirmation_url")
    if not yk_id or not confirmation_url:
        _log.warning("billing: yookassa create response missing id/confirmation_url")
        raise YookassaUnavailable()

    async with sm() as session, session.begin():
        await session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .values(yookassa_id=yk_id, confirmation_url=confirmation_url)
        )
        fresh = await session.get(Payment, payment_id)
        if fresh is None:  # свой же INSERT из первой транзакции — исчезнуть не может
            raise YookassaUnavailable()
        return fresh


async def _yk_create(s: Settings, idem_key: str, body: dict[str, Any]) -> dict[str, Any]:
    """POST /payments в ЮKassa (Idempotence-Key = наш Payment.id). Отдельной функцией — точка
    подмены в тестах (сетевой вызов, как _yk_fetch_payment)."""
    try:
        async with httpx.AsyncClient(timeout=_YK_TIMEOUT) as client:
            resp = await client.post(
                f"{s.yookassa_api_url}/payments",
                json=body,
                auth=_yk_auth(s),
                headers={"Idempotence-Key": idem_key},
            )
    except httpx.HTTPError as exc:
        _log.warning("billing: yookassa create failed: %s", type(exc).__name__)
        raise YookassaUnavailable() from exc
    if resp.status_code not in (200, 201):
        _log.warning("billing: yookassa create http %s body=%.300s", resp.status_code, resp.text)
        raise YookassaUnavailable()
    data = resp.json()
    return data if isinstance(data, dict) else {}


async def _yk_fetch_payment(s: Settings, yk_id: str) -> dict[str, Any]:
    """Перечитать платёж из API ЮKassa — единственный источник истины для webhook'а."""
    try:
        async with httpx.AsyncClient(timeout=_YK_TIMEOUT) as client:
            resp = await client.get(f"{s.yookassa_api_url}/payments/{yk_id}", auth=_yk_auth(s))
    except httpx.HTTPError as exc:
        raise YookassaUnavailable() from exc
    if resp.status_code != 200:
        _log.warning("billing: yookassa fetch %s → http %s", yk_id, resp.status_code)
        raise YookassaUnavailable()
    data = resp.json()
    return data if isinstance(data, dict) else {}


async def _yk_fetch_refund(s: Settings, refund_id: str) -> dict[str, Any]:
    """Перечитать ВОЗВРАТ из API ЮKassa. Отдельный эндпоинт: id возврата в /payments/{id} даёт
    404, и вебхук уходил в бесконечный ретрай (аудит 2.1)."""
    try:
        async with httpx.AsyncClient(timeout=_YK_TIMEOUT) as client:
            resp = await client.get(f"{s.yookassa_api_url}/refunds/{refund_id}", auth=_yk_auth(s))
    except httpx.HTTPError as exc:
        raise YookassaUnavailable() from exc
    if resp.status_code != 200:
        _log.warning("billing: yookassa refund fetch %s → http %s", refund_id, resp.status_code)
        raise YookassaUnavailable()
    data = resp.json()
    return data if isinstance(data, dict) else {}


def _amount_rub(data: dict[str, Any]) -> int | None:
    """Целые рубли из объекта ЮKassa. Валюта сверяется явно: считать 890 USD за 890 ₽ — не то,
    на чём стоит экономить проверку (аудит 2.11)."""
    amount = data.get("amount") or {}
    if amount.get("currency") not in (None, "RUB"):
        return None
    try:
        value = Decimal(str(amount.get("value")))
    except (InvalidOperation, TypeError):
        return None
    return int(value) if value == value.to_integral_value() else None


async def _settle_payment(
    session: AsyncSession, s: Settings, payment: Payment, data: dict[str, Any]
) -> tuple[int, int, str] | None:
    """Довести платёж до конца по данным из API ЮKassa. Вызывать в ОТКРЫТОЙ транзакции.

    Общий код вебхука и сверки-крона: единственная точка зачисления не должна существовать в
    двух экземплярах, которые разъедутся.
    """
    status = data.get("status")
    if status == "canceled":
        if payment.status == PaymentStatus.PENDING:
            payment.status = PaymentStatus.CANCELED
        return None
    if status != "succeeded":
        return None  # waiting_for_capture/pending — не наш случай (capture: true)
    if payment.status in (PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED):
        return None  # идемпотентный no-op
    api_rub = _amount_rub(data)
    if api_rub != payment.amount_rub:
        _log.error(
            "billing: amount mismatch payment=%s api=%s snapshot=%s",
            payment.id, api_rub, payment.amount_rub,
        )
        # Не зачисляем и просим доставить ещё раз: молчаливое 200 хоронило платёж в PENDING.
        raise WebhookRetry(f"amount mismatch payment={payment.id}")
    payment.status = PaymentStatus.SUCCEEDED
    wallet = wallet_of(payment.product_key)
    await _lock(session, payment.user_id)
    await _ensure_welcome(session, s, payment.user_id)
    _, applied = await _apply(
        session,
        user_id=payment.user_id,
        wallet=wallet,
        tx_type=TryonCreditType.PURCHASE,
        amount=payment.credits,
        idempotency_key=f"purchase:{payment.id}",
        related_payment_id=payment.id,
    )
    if applied:
        analytics.emit(
            session,
            "tryon_purchase_completed",
            props={"channel": payment.channel, "product_key": payment.product_key},
        )
        return payment.user_id, payment.credits, payment.product_key
    return None


async def _process_refund(
    sm: async_sessionmaker[AsyncSession], s: Settings, refund_id: str
) -> None:
    """Возврат денег снимает соответствующие примерки с баланса (аудит 2.1).

    До этого возврат в кабинете ЮKassa оставлял пользователю весь пакет: тип REFUND_CLAWBACK
    был объявлен и не писался ни одной строкой. Снимаем пропорцию возвращённой суммы, но не
    больше НЕИСПОЛЬЗОВАННОГО остатка этого платежа (approve PM 2026-07-31, вариант А): полный
    возврат по уже потраченному пакету — ошибка оператора, и платит за неё владелец, а не
    пользователь отрицательным балансом и блокировкой.
    """
    data = await _yk_fetch_refund(s, refund_id)
    if data.get("status") != "succeeded":
        return
    payment_yk_id = data.get("payment_id")
    if not isinstance(payment_yk_id, str) or not payment_yk_id:
        _log.error("billing: refund %s without payment_id", refund_id)
        return
    rub = _amount_rub(data)
    if rub is None:
        _log.error("billing: refund %s with unusable amount %s", refund_id, data.get("amount"))
        raise WebhookRetry(f"refund amount unusable {refund_id}")

    async with sm() as session, session.begin():
        payment = await session.scalar(
            select(Payment).where(Payment.yookassa_id == payment_yk_id)
        )
        if payment is None:
            _log.error("billing: refund %s for unknown payment %s", refund_id, payment_yk_id)
            raise WebhookRetry(f"refund for unknown payment {payment_yk_id}")

        wallet = wallet_of(payment.product_key)
        await _lock(session, payment.user_id)
        # Пропорция округляется ВНИЗ: снять лишнюю единицу хуже, чем оставить (оферта считает
        # деньги в пользу пользователя, единицы — тем же принципом).
        share = (payment.credits * rub) // payment.amount_rub if payment.amount_rub else 0
        unspent = (await unspent_by_payment(session, payment.user_id, wallet)).get(payment.id, 0)
        balance = await _balance(session, payment.user_id, wallet)
        clawback = max(0, min(share, unspent, balance))
        if clawback < share:
            _log.warning(
                "billing: refund %s снимает %s из %s (потрачено раньше возврата) payment=%s",
                refund_id, clawback, share, payment.id,
            )
        _, applied = await _apply(
            session,
            user_id=payment.user_id,
            wallet=wallet,
            tx_type=TryonCreditType.REFUND_CLAWBACK,
            amount=-clawback,  # 0 — тоже пишем: строка = отметка «этот возврат обработан»
            idempotency_key=f"refund:{refund_id}",
            related_payment_id=payment.id,
        )
        if not applied:
            return  # повторная доставка того же возврата
        payment.refunded_rub += rub
        payment.refunded_credits += clawback
        if payment.refunded_rub >= payment.amount_rub:
            payment.status = PaymentStatus.REFUNDED
        analytics.emit(
            session,
            "tryon_purchase_refunded",
            props={"product_key": payment.product_key, "credits": clawback},
        )
        _log.info(
            "billing: refund %s payment=%s %s ₽ → −%s ед.", refund_id, payment.id, rub, clawback
        )


async def process_webhook(
    sm: async_sessionmaker[AsyncSession], s: Settings, body: dict[str, Any]
) -> tuple[int, int, str] | None:
    """Обработать вебхук ЮKassa. Возвращает (user_id, credits, product_key) при НОВОМ зачислении
    (для WS/бота/аналитики), иначе None. Идемпотентно: повторный webhook по SUCCEEDED — no-op.

    Транзиентный сбой API ЮKassa → YookassaUnavailable (502) → ЮKassa ретраит вебхук сама.
    """
    obj_id = ((body.get("object") or {}).get("id")) if isinstance(body, dict) else None
    if not isinstance(obj_id, str) or not obj_id:
        return None
    event = body.get("event")
    if isinstance(event, str):
        if event.startswith("refund."):
            await _process_refund(sm, s, obj_id)
            return None
        if not event.startswith("payment."):
            # payout.*, deal.* и прочее — не наши. Молча 200 и БЕЗ похода в API: иначе один
            # чужой тип события заставляет ЮKassa сутки ретраить наш же 502.
            _log.info("billing: ignoring webhook event %s", event)
            return None
    data = await _yk_fetch_payment(s, obj_id)

    async with sm() as session, session.begin():
        payment = await session.scalar(select(Payment).where(Payment.yookassa_id == obj_id))
        if payment is None:
            # Fallback по metadata (платёж создался в ЮKassa, но наш UPDATE yookassa_id не успел).
            meta_id = (data.get("metadata") or {}).get("payment_id")
            if isinstance(meta_id, str):
                payment = await session.get(Payment, meta_id)
            if payment is None:
                if data.get("status") not in ("succeeded", "canceled"):
                    return None  # промежуточный статус чужого/недосозданного платежа — не наш
                _log.error("billing: webhook for unknown payment %s", obj_id)
                # Гонка «вебхук обогнал наш UPDATE yookassa_id» реальна, поэтому просим повтор,
                # а не хороним платёж (крон-сверка добьёт, если повторы не помогут).
                raise WebhookRetry(f"unknown payment {obj_id}")
            payment.yookassa_id = obj_id
        return await _settle_payment(session, s, payment, data)


async def reconcile_pending_payments(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    settle_after_sec: int = 120,
    max_age_days: int = 3,
    limit: int = 50,
) -> list[tuple[int, int, str]]:
    """Добрать платежи, по которым вебхук не доехал (аудит 2.2).

    Вебхук был ЕДИНСТВЕННОЙ точкой зачисления: ротация секрета без обновления URL в кабинете,
    лежащий бэкенд или недоступный api.yookassa.ru дольше окна ретраев — и деньги списаны, а
    примерки нет, навсегда и молча. Зачисление идемпотентно по purchase:{payment_id}, поэтому
    крон и вебхук друг другу не мешают.

    Возвращает зачисленные (user_id, credits, product_key) — вызывающий шлёт WS и бота.
    """
    now = datetime.now(UTC)
    async with sm() as session:
        stale = (
            await session.scalars(
                select(Payment)
                .where(
                    Payment.status == PaymentStatus.PENDING,
                    Payment.yookassa_id.is_not(None),
                    Payment.created_at < now - timedelta(seconds=settle_after_sec),
                    Payment.created_at > now - timedelta(days=max_age_days),
                )
                .order_by(Payment.created_at)
                .limit(limit)
            )
        ).all()
        pending_ids = [(p.id, p.yookassa_id or "") for p in stale]

    credited: list[tuple[int, int, str]] = []
    for payment_id, yk_id in pending_ids:
        try:
            data = await _yk_fetch_payment(s, yk_id)
        except AppError:
            continue  # ЮKassa недоступна — следующий прогон крона попробует снова
        try:
            async with sm() as session, session.begin():
                payment = await session.get(Payment, payment_id)
                if payment is None:
                    continue
                result = await _settle_payment(session, s, payment, data)
        except WebhookRetry:
            continue  # рассинхрон суммы уже залогирован как error — чинится руками
        if result is not None:
            _log.warning("billing: платёж %s дозачислен сверкой (вебхук не доехал)", payment_id)
            credited.append(result)
    return credited


async def stale_pending_count(
    sm: async_sessionmaker[AsyncSession], older_than_min: int = 30
) -> int:
    """Сколько платежей висит в PENDING дольше нормы — метрика для /health/deep."""
    cutoff = datetime.now(UTC) - timedelta(minutes=older_than_min)
    async with sm() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(
                    Payment.status == PaymentStatus.PENDING,
                    Payment.yookassa_id.is_not(None),
                    Payment.created_at < cutoff,
                    Payment.created_at > cutoff - timedelta(days=3),
                )
            )
            or 0
        )


async def admin_adjust(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    user_id: int,
    amount: int,
    ticket: str,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> int:
    """Ручная коррекция баланса модератором (аудит 2.7). Возвращает баланс после.

    Без неё оферта п. 5.2 («изображение с дефектом → единица восстанавливается») и п. 2.10
    неисполнимы: единственная кредитующая операция кроме покупки — revert_spend, а он привязан
    к request_key, который живёт только внутри HTTP-запроса и нигде не сохраняется.
    Идемпотентность — по номеру обращения: повтор с тем же ticket ничего не меняет.
    """
    async with sm() as session, session.begin():
        await _lock(session, user_id)
        if wallet == CreditWallet.TRYON:
            await _ensure_welcome(session, s, user_id)
        balance, applied = await _apply(
            session,
            user_id=user_id,
            wallet=wallet,
            tx_type=TryonCreditType.ADMIN_ADJUST,
            amount=amount,
            idempotency_key=f"adjust:{ticket}",
        )
        if applied:
            _log.info("billing: ADMIN_ADJUST user=%s %+d ticket=%s", user_id, amount, ticket)
        return balance
