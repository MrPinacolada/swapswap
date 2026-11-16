"""billing_service — D-55: пакеты примерок за деньги. Единственная точка мутаций баланса примерок.

Инварианты (append-only журнал):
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
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError, QuotaHit
from app.models.enums import (
    AdminAuditAction,
    CreditWallet,
    PaymentStatus,
    TryonCreditType,
)
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit as TC
from app.services import access, analytics, audit_service

_log = logging.getLogger("swap.billing")

# Два-аргументное advisory-lock пространство (int4, int4) — НЕ пересекается с однимаргументным
# int8-локом прежнего сервиса баллов. user_id как int4 хватает до 2.1 млрд аккаунтов.
_LOCK_CLASS = 0x55D  # 1373 ≈ «D-55»
_YK_TIMEOUT = 15.0
# Старше этого возраста объект ЮKassa, которого нет в нашей БД, считается ЧУЖИМ (счёт из
# кабинета, другая интеграция), а не гонкой с нашим же INSERT'ом — и не ретраится.
_FOREIGN_OBJECT_MIN = 15.0
# Допустимая форма id платежа/возврата ЮKassa (UUID-подобный). Единственная защита от того, что
# значение из ТЕЛА вебхука попадёт в путь исходящего запроса как есть — см. `process_webhook`.
# Точки в классе НЕТ намеренно: с ней сегмент `..` остался бы допустимым, а весь смысл проверки в
# том, чтобы обход пути был невозможен по построению, а не «маловероятен».
_YK_ID_RE = re.compile(r"[A-Za-z0-9-]{1,64}")


class RefundResult(NamedTuple):
    """Что сообщить клиенту после клавбека: баланс в приложении обязан упасть сразу, иначе
    человек видит примерки, которых у него уже нет (ревью D-76)."""

    user_id: int
    wallet: CreditWallet
    credits: int
    balance: int


class Credited(NamedTuple):
    """Пакет зачислен. Кортеж (user_id, credits, product_key): равен прежнему tuple-ответу."""

    user_id: int
    credits: int
    product_key: str


#: Итог доведения платежа: пакет, выданный период, отказ в периоде (деньги есть, срока нет).
Settled = Credited | access.Granted | access.Refused


class WebhookOutcome(NamedTuple):
    """Итог вебхука для роутера: что именно случилось и кого уведомлять."""

    credited: tuple[int, int, str] | None = None  # (user_id, credits, product_key)
    refunded: RefundResult | None = None
    #: Волна 6: период выдан / не выдан (оператору — возврат) / отозван возвратом.
    access: access.Granted | None = None
    refused: access.Refused | None = None
    revoked: access.Revoked | None = None


def outcome_of(settled: Settled | None) -> WebhookOutcome | None:
    if settled is None:
        return None
    if isinstance(settled, access.Granted):
        return WebhookOutcome(access=settled)
    if isinstance(settled, access.Refused):
        return WebhookOutcome(refused=settled)
    return WebhookOutcome(credited=settled)


class BillingDisabled(AppError):
    def __init__(self) -> None:
        super().__init__("billing_disabled", "Покупка примерок сейчас недоступна.", 503)


class UnknownProduct(AppError):
    def __init__(self) -> None:
        super().__init__("unknown_product", "Такого пакета нет.", 422)


class NoCredits(QuotaHit):
    """402 — отличим от consent-гейта (403) и дневного анти-абьюз капа (429). Код зависит от
    кошелька: клиенты открывают paywall с пакетами СВОЕГО кошелька.

    D-138 (draft): это и есть «упёрлись в пожизненную квоту» — `feature` по кошельку
    (`tryon_feed` / `tryon_look_credits`), `user_id` передаёт вызывающий, дальше журнал ведёт
    обработчик ошибок."""

    def __init__(
        self, wallet: CreditWallet = CreditWallet.TRYON, *, user_id: int | None = None
    ) -> None:
        if wallet == CreditWallet.LOOK:
            super().__init__(
                "look_no_credits",
                "Примерки образов закончились.",
                402,
                user_id=user_id,
                feature="tryon_look_credits",
            )
        else:
            super().__init__(
                "tryon_no_credits",
                "Примерки закончились.",
                402,
                user_id=user_id,
                feature="tryon_feed",
            )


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
    """Кошелёк продукта — по префиксу ключа (tryon_* | look_*). Периоды (`access.is_period`)
    кошелька не имеют: их ветка в кассе идёт раньше любого обращения к кошельку (security H-1)."""
    return CreditWallet.LOOK if product_key.startswith("look_") else CreditWallet.TRYON


def visible_products(s: Settings) -> dict[str, dict[str, int]]:
    """Пакеты на витрине. С доступом на 30 дней пакеты `look_*` уходят из витрины (1.2): образ на
    ней после бюджета — «из любимых», а не трата кошелька LOOK. Ключи остаются в каталоге, чтобы
    зачислились платежи, которые уже в полёте; остатки кошелька не трогаем."""
    if not s.access_periods_enabled:
        return dict(s.billing_products)
    return {k: p for k, p in s.billing_products.items() if not k.startswith("look_")}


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
    # 2.0: бесплатная примерка живёт в тарифе, подарка в кошельке нет.
    await session.execute(
        pg_insert(TC)
        .values(
            user_id=user_id,
            wallet=CreditWallet.TRYON,
            type=TryonCreditType.WELCOME_GRANT,
            amount=s.tryon_welcome_credits_2_0,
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
        # Без `user_id`: «упёрлись в лимит» пишет только `spend()` (ниже). Через `_apply` идёт
        # и ADMIN_ADJUST — модератор, списавший больше баланса, получал бы 402, а человеку в
        # сетку «Упёрлись» ложилась строка про paywall, в который он не упирался (ревью 14 W-5).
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
                # Списание сверх начислений: овердрафт-гейт `_apply` такого не пропускает, так
                # что сюда можно попасть только при рассинхроне журнала — молчать нельзя.
                _log.error("billing: списание без свободного лота — журнал рассинхронизирован")
                return
            lot[0] -= 1
            consumed.append(lot)

    def _give_back(units: int) -> None:
        for _ in range(units):
            if not consumed:
                return
            lot = consumed.pop()
            if id(lot) in refunded:
                # За этот лот деньги уже вернули. Единица НЕ возвращается ни сюда (иначе
                # воскреснет то, что выкуплено, и следующий возврат снимет её повторно), ни в
                # соседний лот (иначе раздуется остаток чужого платежа и он вернёт лишнего).
                # Она просто сгорает — оплачена и возвращена (ревью D-76, CRITICAL).
                #
                # Сценарий, который это ловит: SPEND коммитится ДО вызова провайдера, провайдер
                # висит, в это окно оператор делает полный возврат (висящий спенд считается
                # потраченным), провайдер падает → SPEND_REVERT возвращает единицу в уже
                # выкупленный лот. Для кошелька LOOK окно измеряется минутами.
                continue
            lot[0] += 1

    # id лотов, по которым деньги уже вернули. Именно id, а не сами списки: `x in [[0]]`
    # сравнивает ПО ЗНАЧЕНИЮ, и два разных пустых лота оказались бы «одним и тем же».
    refunded: set[int] = set()

    for tx_type, amount, payment_id in rows:
        if amount == 0:
            continue
        if amount > 0:
            if tx_type == TryonCreditType.SPEND_REVERT:
                _give_back(amount)
            elif tx_type == TryonCreditType.PURCHASE and payment_id:
                paid.append((payment_id, [amount]))
            else:
                # WELCOME_GRANT / BOT_BONUS / ADMIN_ADJUST и любой будущий положительный тип —
                # бесплатный лот: возврату денег не подлежит, тратится первым.
                free.append([amount])
        elif tx_type == TryonCreditType.REFUND_CLAWBACK and payment_id:
            # Возврат бьёт по СВОЕМУ платежу, а не по общей очереди.
            lot = next((slot for pid, slot in paid if pid == payment_id), None)
            if lot is not None:
                lot[0] = max(0, lot[0] + amount)
                refunded.add(id(lot))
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
            # ТОЛЬКО по id: created_at = now() = время НАЧАЛА транзакции, а порядок стартов не
            # совпадает с порядком, в котором advisory-lock реально сериализовал вставки —
            # перестановка ломает проигрывание лотов (ревью D-76). id (bigserial) отражает факт.
            .order_by(TC.id)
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
        try:
            balance, _ = await _apply(
                session,
                user_id=user_id,
                wallet=wallet,
                tx_type=TryonCreditType.SPEND,
                amount=-1,
                idempotency_key=f"spend:{request_key}",
            )
        except NoCredits as exc:
            # D-138: только здесь отказ — это человек, упёршийся в paywall; обработчик ошибок
            # запишет «упёрлись» (`tryon_feed` / `tryon_look_credits`) по `user_id`.
            exc.user_id = user_id
            raise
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
        for key, p in visible_products(s).items()
    ]


def _yk_auth(s: Settings) -> tuple[str, str]:
    return (s.yookassa_shop_id, s.yookassa_secret_key)


def account_mask(phone: str | None) -> str:
    """Маркер аккаунта в платёжных сообщениях и в описании платежа: «***45» — последние две цифры
    номера. Человек видит, за какой аккаунт платит: так ссылка привязки бота от чужого аккаунта
    не уводит её оплату незаметно (security 23.10, H-3). Больше двух цифр не показываем — это ПД."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"***{digits[-2:]}" if len(digits) >= 2 else "***"


async def create_payment(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    user_id: int,
    user_phone: str,
    product_key: str,
    channel: str,
    trigger: str | None = None,
) -> Payment:
    """PENDING-платёж у нас → платёж в ЮKassa (Idempotence-Key = наш id) → confirmation_url.

    Анти-дабл-сабмит (BA gap 11): живой PENDING того же user+product моложе
    billing_pending_reuse_min с готовым confirmation_url возвращается повторно вместо
    создания нового.
    """
    if not (s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key):
        raise BillingDisabled()
    is_period = access.is_period(product_key)
    if is_period:
        # Волна 6: доступ на 30 дней — продукт той же кассы, но без кошелька (security H-1).
        if not s.access_periods_enabled:
            raise access.AccessDisabled()
        price_rub, credits = int(access.PERIOD_PRODUCTS[product_key]["price_rub"]), 0
    else:
        # Только с витрины (security волны 6, L-5): `look_*`, убранные из неё при доступе на 30
        # дней, иначе покупались бы прямым `POST /billing/payments` или кнопкой бота `buy:look_*`.
        # Платежи, которые уже в полёте, зачисляются: зачисление смотрит каталог, а не витрину.
        product = visible_products(s).get(product_key)
        if product is None:
            raise UnknownProduct()
        price_rub, credits = product["price_rub"], product["credits"]

    async with sm() as session, session.begin():
        if is_period:
            # Горизонт — до живого PENDING: устаревший незаплаченный платёж не должен обходить 409.
            await access.ensure_can_buy(session, user_id, product_key)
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
            amount_rub=price_rub,
            credits=credits,
            channel=channel,
            # Только известный повод: колонка читается отчётами, мусор туда не пускаем.
            trigger=trigger if trigger in access.OFFER_TRIGGERS else None,
        )
        session.add(payment)
        payment_id, amount_rub, credits = payment.id, payment.amount_rub, payment.credits

    # HTTP к ЮKassa — ВНЕ БД-транзакции (никогда не держим лок через сеть).
    if is_period:
        name = access.plan_name(access.plan_of_product(product_key))
        description = f"Доступ SWAP {name} на 30 дней, аккаунт {account_mask(user_phone)}"
        item = f"Доступ к сервису SWAP {name} на 30 дней"
    else:
        description = (
            f"Пакет виртуальных примерок SWAP: {credits} шт., аккаунт {account_mask(user_phone)}"
        )
        item = f"Виртуальная примерка одежды, пакет {credits} шт."
    # Рекуррента нет (решение владельца 23.10): `save_payment_method` в теле не бывает никогда —
    # карта не сохраняется и не списывается повторно (тест-замок).
    body: dict[str, Any] = {
        "amount": {"value": f"{amount_rub}.00", "currency": "RUB"},
        "capture": True,
        "confirmation": {"type": "redirect", "return_url": s.billing_return_url},
        "description": description,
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
                    "description": item,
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


async def _yk_fetch_payment(
    s: Settings, yk_id: str, *, missing_ok: bool = False
) -> dict[str, Any] | Any:
    """Перечитать платёж из API ЮKassa — единственный источник истины для webhook'а.

    `missing_ok=True` → 404 отдаётся как None вместо 502: 404 означает «такого платежа нет», и
    ретраить его бессмысленно (а вот отличить его от недоступного API — важно).
    """
    try:
        async with httpx.AsyncClient(timeout=_YK_TIMEOUT) as client:
            resp = await client.get(f"{s.yookassa_api_url}/payments/{yk_id}", auth=_yk_auth(s))
    except httpx.HTTPError as exc:
        raise YookassaUnavailable() from exc
    if resp.status_code == 404 and missing_ok:
        return None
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
    на чём стоит экономить проверку (аудит 2.11). Только для ПЛАТЕЖЕЙ: их суммы задаём мы сами
    и они всегда целые, поэтому дробная сумма здесь — сигнал, что платёж не наш."""
    kop = _amount_kop(data)
    if kop is None or kop % 100:
        return None
    return kop // 100


def _amount_kop(data: dict[str, Any]) -> int | None:
    """Сумма в КОПЕЙКАХ. Возвраты оформляются на любую сумму («вернуть 174.30 ₽»), и мерить их
    целыми рублями нельзя — дробная сумма превращалась в вечный 503 (ревью D-76)."""
    amount = data.get("amount") or {}
    if amount.get("currency") not in (None, "RUB"):
        return None
    try:
        value = Decimal(str(amount.get("value"))) * 100
    except (InvalidOperation, TypeError):
        return None
    if value != value.to_integral_value() or value < 0:
        return None  # доли копейки не бывает — это не сумма ЮKassa
    return int(value)


def _minutes_since(created_at: Any) -> float:
    """Возраст объекта ЮKassa в минутах. Нужен, чтобы отличить ГОНКУ (вебхук обогнал наш UPDATE,
    разрешается за миллисекунды) от постоянного состояния (счёт выставлен в кабинете руками,
    платёж другой интеграции): гонку ретраим, чужой объект — нет, иначе сутки 503 и походов в
    API на каждую доставку (ревью D-76)."""
    if not isinstance(created_at, str):
        return 0.0  # без метки считаем свежим — лучше лишний ретрай, чем потерянный платёж
    try:
        stamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return (datetime.now(UTC) - stamp).total_seconds() / 60


def _ts(value: Any) -> datetime | None:
    """Метка времени ЮKassa (`captured_at`, `created_at`) или None."""
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


async def _settle_period(
    session: AsyncSession, payment: Payment, data: dict[str, Any]
) -> access.Granted | access.Refused | None:
    """Период вместо строк `tryon_credits` (security H-1): тот же лок и та же транзакция, что
    `SUCCEEDED`. Срок — с момента оплаты (`captured_at`), а не с прихода вебхука или сверки."""
    result = await access.grant_for_payment(session, payment, _ts(data.get("captured_at")))
    if isinstance(result, access.Granted):
        analytics.emit(
            session,
            "access_period_granted",
            props={
                "plan": result.plan,
                "source": "upgrade" if result.upgrade else "payment",
                "stacked": result.stacked,
                **({"trigger": payment.trigger} if payment.trigger else {}),
            },
            actor=payment.user_id,  # D-183: оплата — действие человека, хоть и доезжает вебхуком
        )
    elif isinstance(result, access.Refused):
        # Деньги списаны, срок не выдан (удалённый аккаунт или два срока вперёд): оператору —
        # возврат в кабинете ЮKassa. Роутер шлёт ему служебное сообщение после коммита.
        _log.error(
            "billing: платёж-период %s оплачен, период не выдан (%s) — нужен возврат",
            payment.id,
            result.reason,
        )
        analytics.emit(session, "access_period_refused", props={"reason": result.reason})
    return result


async def _settle_payment(
    session: AsyncSession, s: Settings, payment: Payment, data: dict[str, Any]
) -> Settled | None:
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
    # Сама ЮKassa говорит, что по платежу уже есть возврат. Это авторитетнее локальных счётчиков:
    # `refunded_kop` заполняет НАШ обработчик возвратов, а он мог ещё не отработать — вебхуки
    # теряются, и крон-сверка запускает `reconcile_pending_payments` РАНЬШЕ `reconcile_refunds`
    # (workers/billing_reconcile.py). В этом окне платёж выглядел как «succeeded, локально ничего
    # не возвращено» → зачисляли пакет и слали «Зачислено ✅» за деньги, которых уже нет; клавбек
    # приезжал секундами позже и был ограничен НЕПОТРАЧЕННЫМ остатком, так что всё сожжённое в
    # этом окне оставалось бесплатным (security review 2026-08-19, MED-1).
    # Сравниваем СУММУ, а не наличие ключа: ЮKassa присылает `refunded_amount` и при нулевом
    # возврате, а непустой словарь истинный — по факту наличия мы бы отказывали в зачислении
    # исправным платежам (поймано контрольным тестом `..._still_credits_a_clean_payment`).
    refunded = _amount_kop({"amount": data.get("refunded_amount") or {}})
    if refunded:
        _log.error(
            "billing: платёж %s зачислению не подлежит — ЮKassa сообщает о возврате %s коп.",
            payment.id,
            refunded,
        )
        payment.status = PaymentStatus.REFUNDED
        return None
    # Лок ДО чтения счётчиков и перечитать строку под ним — тот же порядок, что в `_process_refund`
    # (см. комментарий там). Без этого guard'ы ниже сверялись со снимком, взятым ДО всякого лока:
    # обработчик возврата успевал вклиниться между чтением и `_apply`, и мы зачисляли пакет поверх
    # уже терминального REFUNDED.
    await _lock(session, payment.user_id)
    await session.refresh(payment, with_for_update=True)
    if payment.status in (PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED):
        return None  # идемпотентный no-op
    if payment.refunded_kop:
        # Деньги по этому платежу уже возвращали, а пакет ещё не зачислен. Зачислить его сейчас
        # значит выдать товар за деньги, которых нет (ревью D-76). Статус ставим терминальный.
        _log.error(
            "billing: платёж %s зачислению не подлежит — по нему уже возвращено %s коп.",
            payment.id,
            payment.refunded_kop,
        )
        payment.status = PaymentStatus.REFUNDED
        return None
    api_rub = _amount_rub(data)
    if api_rub != payment.amount_rub:
        _log.error(
            "billing: amount mismatch payment=%s api=%s snapshot=%s",
            payment.id,
            api_rub,
            payment.amount_rub,
        )
        # Не зачисляем и просим доставить ещё раз: молчаливое 200 хоронило платёж в PENDING.
        raise WebhookRetry(f"amount mismatch payment={payment.id}")
    payment.status = PaymentStatus.SUCCEEDED
    if access.is_period(payment.product_key):
        return await _settle_period(session, payment, data)
    wallet = wallet_of(payment.product_key)
    # Лок уже взят выше, до чтения guard'ов. `pg_advisory_xact_lock` реентерабелен, повторный
    # вызов был бы безвреден — но убран, чтобы порядок «лок → проверки → запись» читался одним
    # куском и следующий редактор не решил, что до этой строки лока нет.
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
            props={
                "channel": payment.channel,
                "product_key": payment.product_key,
                **({"trigger": payment.trigger} if payment.trigger else {}),
            },
            # D-183: покупка — действие человека, хоть и доезжает вебхуком/сверкой. Возврат
            # (`tryon_purchase_refunded`) делает оператор в кабинете — он без человека.
            actor=payment.user_id,
        )
        return Credited(payment.user_id, payment.credits, payment.product_key)
    return None


async def _refund_period(
    session: AsyncSession, payment: Payment, refund_id: str, kop: int
) -> access.Revoked | None:
    """Любой возврат по платежу-периоду отзывает период (1.6), частичный тоже. Маркер «возврат
    обработан» — та же нулевая строка `refund:{id}` в журнале примерок, что у пакетов: сверка
    возвратов узнаёт обработанные по ней и не перебирает их трое суток (security M-2)."""
    _, applied = await _apply(
        session,
        user_id=payment.user_id,
        wallet=CreditWallet.TRYON,
        tx_type=TryonCreditType.REFUND_CLAWBACK,
        amount=0,
        idempotency_key=f"refund:{refund_id}",
        related_payment_id=payment.id,
    )
    if not applied:
        return None  # повторная доставка того же возврата
    payment.refunded_kop += kop
    if payment.status == PaymentStatus.PENDING or payment.refunded_kop >= payment.amount_rub * 100:
        # PENDING: деньги вернули до зачисления — периода не будет (сверка его не выдаст).
        payment.status = PaymentStatus.REFUNDED
    revoked = await access.revoke_for_payment(session, payment.id)
    if revoked is not None:  # возврат пакета или уже отозванного периода — отзывать нечего
        analytics.emit(session, "access_period_revoked", props={"reason": "refund"})
    _log.info("billing: refund %s payment=%s %s коп. → период отозван", refund_id, payment.id, kop)
    return revoked


async def _process_refund(
    sm: async_sessionmaker[AsyncSession], s: Settings, refund_id: str
) -> RefundResult | access.Revoked | None:
    """Возврат денег снимает соответствующие примерки с баланса (аудит 2.1).

    До этого возврат в кабинете ЮKassa оставлял пользователю весь пакет: тип REFUND_CLAWBACK
    был объявлен и не писался ни одной строкой. Снимаем пропорцию возвращённой суммы, но не
    больше НЕИСПОЛЬЗОВАННОГО остатка этого платежа (approve PM 2026-07-31, вариант А): полный
    возврат по уже потраченному пакету — ошибка оператора, и платит за неё владелец, а не
    пользователь отрицательным балансом и блокировкой.

    Возвращает данные для уведомления клиента (баланс в приложении обязан упасть сразу) либо
    None, если снимать нечего.
    """
    data = await _yk_fetch_refund(s, refund_id)
    status = data.get("status")
    if status == "canceled":
        _log.info("billing: refund %s отменён на стороне ЮKassa — ничего не снимаем", refund_id)
        return None
    if status != "succeeded":
        # pending / отставшая реплика. 200 здесь означал бы «больше не приходи», а сверки по
        # возвратам на тот момент ещё нет — просим доставить повторно (ревью D-76).
        raise WebhookRetry(f"refund {refund_id} status={status}")
    payment_yk_id = data.get("payment_id")
    if not isinstance(payment_yk_id, str) or not payment_yk_id:
        _log.error("billing: refund %s without payment_id", refund_id)
        return None
    # Возвраты в кабинете оформляются НА ЛЮБУЮ сумму, включая копейки (174.30 ₽), — целыми
    # рублями их мерить нельзя: `_amount_rub` вернул бы None и вебхук ушёл бы в вечный 503,
    # а клавбек не случился бы никогда (ревью D-76, HIGH).
    kop = _amount_kop(data)
    if kop is None:
        _log.error("billing: refund %s with unusable amount %s", refund_id, data.get("amount"))
        return None  # чужая валюта или мусор — ретраить бессмысленно, это не транзиентно

    async with sm() as session, session.begin():
        found = await session.scalar(select(Payment).where(Payment.yookassa_id == payment_yk_id))
        if found is None:
            _log.error("billing: refund %s for unknown payment %s", refund_id, payment_yk_id)
            if _minutes_since(data.get("created_at")) > _FOREIGN_OBJECT_MIN:
                return None  # чужой платёж/другая интеграция — ретраить нечего
            raise WebhookRetry(f"refund for unknown payment {payment_yk_id}")

        # Лок берём ДО чтения счётчиков и перечитываем строку под ним: два РАЗНЫХ возврата
        # одного платежа в двух воркерах иначе прочитали бы refunded_kop=0 и второй затёр бы
        # первый (ревью D-76).
        await _lock(session, found.user_id)
        payment = await session.scalar(
            select(Payment).where(Payment.id == found.id).with_for_update()
        )
        if payment is None:  # строка исчезнуть не может; сужение типа
            return None
        if access.is_period(payment.product_key):
            return await _refund_period(session, payment, refund_id, kop)
        wallet = wallet_of(payment.product_key)
        amount_kop = payment.amount_rub * 100

        # Доля считается НАРАСТАЮЩИМ ИТОГОМ, а не по каждому возврату отдельно: три возврата
        # по 296+297+297 ₽ с округлением вниз каждый дали бы 48 единиц из 50 — две примерки
        # бесплатно при полном возврате денег (ревью D-76).
        total_kop = min(payment.refunded_kop + kop, amount_kop)
        total_share = (payment.credits * total_kop) // amount_kop if amount_kop else 0
        share = max(0, total_share - payment.refunded_credits)
        unspent = (await unspent_by_payment(session, payment.user_id, wallet)).get(payment.id, 0)
        balance = await _balance(session, payment.user_id, wallet)
        clawback = max(0, min(share, unspent, balance))
        if clawback < share:
            _log.warning(
                "billing: refund %s снимает %s из %s (потрачено раньше возврата) payment=%s",
                refund_id,
                clawback,
                share,
                payment.id,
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
            return None  # повторная доставка того же возврата
        payment.refunded_kop += kop
        payment.refunded_credits += clawback
        if payment.status == PaymentStatus.PENDING:
            # Деньги вернули по платежу, который мы ещё не зачислили. Оставить PENDING нельзя:
            # крон-сверка через пять минут начислит ПОЛНЫЙ пакет за деньги, которых уже нет
            # (ревью D-76, HIGH). Помечаем терминально; если возврат был частичным, остаток
            # выдаётся вручную через /admin/billing/adjust — это видно по логу.
            _log.error(
                "billing: возврат %s пришёл по НЕЗАЧИСЛЕННОМУ платежу %s (%s из %s коп.) — "
                "пакет не начисляем, разбирать вручную",
                refund_id,
                payment.id,
                payment.refunded_kop,
                amount_kop,
            )
            payment.status = PaymentStatus.REFUNDED
        elif payment.refunded_kop >= amount_kop:
            payment.status = PaymentStatus.REFUNDED
        analytics.emit(
            session,
            "tryon_purchase_refunded",
            props={"product_key": payment.product_key, "credits": clawback},
        )
        _log.info(
            "billing: refund %s payment=%s %s коп. → −%s ед.", refund_id, payment.id, kop, clawback
        )
        if clawback == 0:
            return None
        return RefundResult(
            user_id=payment.user_id,
            wallet=wallet,
            credits=clawback,
            balance=balance - clawback,
        )


def _refund_outcome(result: RefundResult | access.Revoked | None) -> WebhookOutcome | None:
    if isinstance(result, access.Revoked):
        return WebhookOutcome(revoked=result)
    if isinstance(result, RefundResult):
        return WebhookOutcome(refunded=result)
    return None


async def process_webhook(
    sm: async_sessionmaker[AsyncSession], s: Settings, body: dict[str, Any]
) -> WebhookOutcome | None:
    """Обработать вебхук ЮKassa. Возвращает, что случилось (зачисление или снятие по возврату) —
    роутер по этому шлёт WS и бота; None = делать нечего. Идемпотентно: повторный webhook по
    SUCCEEDED — no-op.

    Транзиентный сбой API ЮKassa → YookassaUnavailable (502) → ЮKassa ретраит вебхук сама.
    """
    obj_id = ((body.get("object") or {}).get("id")) if isinstance(body, dict) else None
    if not isinstance(obj_id, str) or not _YK_ID_RE.fullmatch(obj_id):
        # Формат сверяем ДО любого использования: `obj_id` приходит из ТЕЛА запроса и дальше
        # подставляется в путь исходящего вызова — `f"{api_url}/payments/{yk_id}"`. `httpx`
        # нормализует `..` в пути, поэтому id вида `../../me` уводил аутентифицированный запрос
        # (с нашими merchant-кредами) на произвольный эндпоинт кабинета — слепой SSRF внутрь
        # платёжного API (security review 2026-08-19, M-2). Реальные id ЮKassa — UUID-подобные.
        return None
    event = body.get("event")
    if isinstance(event, str):
        if event.startswith("refund."):
            return _refund_outcome(await _process_refund(sm, s, obj_id))
        if not event.startswith("payment."):
            # payout.*, deal.* и прочее — не наши. Молча 200 и БЕЗ похода в API: иначе один
            # чужой тип события заставляет ЮKassa сутки ретраить наш же 502.
            _log.info("billing: ignoring webhook event %s", event)
            return None
    data = await _yk_fetch_payment(s, obj_id, missing_ok=True)
    if data is None:
        # Платежа с таким id в ЮKassa нет. Единственный правдоподобный вариант — это id ВОЗВРАТА
        # в теле без поля `event` (ревью D-76): раньше такой запрос уходил в /payments/{id},
        # получал 404 → 502 → бесконечный ретрай, то есть ровно тот баг, который D-76 и чинит.
        return _refund_outcome(await _process_refund(sm, s, obj_id))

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
                if _minutes_since(data.get("created_at")) > _FOREIGN_OBJECT_MIN:
                    return None  # счёт из кабинета / другая интеграция — ретраить нечего
                # Гонка «вебхук обогнал наш UPDATE yookassa_id» реальна, поэтому просим повтор,
                # а не хороним платёж (крон-сверка добьёт, если повторы не помогут).
                raise WebhookRetry(f"unknown payment {obj_id}")
            if payment.yookassa_id not in (None, obj_id):
                # Security 10-19 L-3: платёж уже привязан к другому id ЮKassa. Затереть его — и
                # возврат по старому id (`_process_refund` ищет только по `yookassa_id`) потеряет
                # цель. Второй платёж с нашей `metadata` из нашего кода не создать
                # (`Idempotence-Key = payment_id`), так что это чужое — не трогаем.
                _log.error(
                    "billing: payment %s already bound to %s, webhook for %s ignored",
                    payment.id,
                    payment.yookassa_id,
                    obj_id,
                )
                return None
            payment.yookassa_id = obj_id
            # ФЛАШ ОБЯЗАТЕЛЕН (security review правок 2026-08-20, H-1). Сессия создаётся с
            # `autoflush=False` (core/db.py), а `_settle_payment` ниже делает
            # `session.refresh(payment, with_for_update=True)` — refresh истекает состояние объекта
            # и перечитывает строку из БД, МОЛЧА выбрасывая незафлашенное присвоение.
            #
            # Цена потери именно этого поля максимальная: платёж коммитится SUCCEEDED с
            # `yookassa_id = NULL`, а `_process_refund` ищет платёж ЕДИНСТВЕННЫМ лукапом по
            # `Payment.yookassa_id`. Возврат денег такому платежу не найдёт цели ни через вебхук,
            # ни через `reconcile_refunds` — клавбека не будет никогда, и человек останется с
            # полным пакетом примерок за возвращённые деньги. Ровно тот исход, который правка
            # MED-1 и закрывала.
            await session.flush()
        return outcome_of(await _settle_payment(session, s, payment, data))


async def reconcile_pending_payments(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    settle_after_sec: int = 120,
    max_age_days: int = 3,
    limit: int = 50,
) -> list[Settled]:
    """Добрать платежи, по которым вебхук не доехал (аудит 2.2).

    Вебхук был ЕДИНСТВЕННОЙ точкой зачисления: ротация секрета без обновления URL в кабинете,
    лежащий бэкенд или недоступный api.yookassa.ru дольше окна ретраев — и деньги списаны, а
    примерки нет, навсегда и молча. Зачисление идемпотентно по purchase:{payment_id}, поэтому
    крон и вебхук друг другу не мешают.

    Возвращает доведённые: пакеты — `Credited` (равен кортежу (user_id, credits, product_key)),
    периоды — `access.Granted` / `access.Refused`. Вызывающий шлёт WS, бота и сигнал оператору.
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

    credited: list[Settled] = []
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


async def _yk_list_refunds(s: Settings, since: datetime, limit: int = 100) -> list[dict[str, Any]]:
    """Возвраты, созданные после `since`. Список — единственный способ узнать о возврате, чьё
    уведомление до нас не доехало."""
    params = {"created_at.gte": since.isoformat().replace("+00:00", "Z"), "limit": str(limit)}
    try:
        async with httpx.AsyncClient(timeout=_YK_TIMEOUT) as client:
            resp = await client.get(
                f"{s.yookassa_api_url}/refunds", params=params, auth=_yk_auth(s)
            )
    except httpx.HTTPError as exc:
        raise YookassaUnavailable() from exc
    if resp.status_code != 200:
        _log.warning("billing: yookassa refunds list → http %s", resp.status_code)
        raise YookassaUnavailable()
    data = resp.json()
    items = data.get("items") if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


async def reconcile_refunds(
    sm: async_sessionmaker[AsyncSession], s: Settings, *, max_age_days: int = 3
) -> list[RefundResult | access.Revoked]:
    """Добрать возвраты, по которым не доехало уведомление (ревью D-76).

    У возврата ровно та же топология отказа, что у зачисления: протухший path-secret, лежащий
    бэкенд, недоступный API. Но последствие зеркальное и опаснее — деньги ушли пользователю, а
    примерки остались у него же, и в нашей БД об этом нет ни следа. Сверка по PENDING-платежам
    такое не ловит: платёж-то SUCCEEDED.
    """
    since = datetime.now(UTC) - timedelta(days=max_age_days)
    try:
        items = await _yk_list_refunds(s, since)
    except AppError:
        return []  # ЮKassa недоступна — следующий прогон попробует снова
    done: list[RefundResult | access.Revoked] = []
    for item in items:
        refund_id = item.get("id")
        if not isinstance(refund_id, str) or item.get("status") != "succeeded":
            continue
        async with sm() as session:
            seen = await session.scalar(
                select(TC.id).where(TC.idempotency_key == f"refund:{refund_id}")
            )
        if seen is not None:
            continue  # уже обработан вебхуком
        _log.warning("billing: возврат %s подобран сверкой (уведомление не доехало)", refund_id)
        try:
            result = await _process_refund(sm, s, refund_id)
        except AppError:
            continue
        if result is not None:
            done.append(result)
    return done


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
    moderator_id: int | None = None,
    moderator_ip: str | None = None,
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
            # Кошелёк и пользователь — часть ключа: один номер обращения может закрывать
            # несколько корректировок, и без них вторая молча не применилась бы (ревью D-76).
            idempotency_key=f"adjust:{ticket}:{user_id}:{wallet.value}",
        )
        if applied:
            _log.info("billing: ADMIN_ADJUST user=%s %+d ticket=%s", user_id, amount, ticket)
            # D-113: единственное место, где модератор двигает ЧУЖИЕ деньги. Баланс до/после —
            # требование гейта legal-advisor: одна дельта не даёт проверить, что не было двойной
            # коррекции, а сам баланс всё равно выводится из append-only журнала кредитов.
            # Пишем только при `applied`: повтор по тому же обращению баланс не двигает, и вторая
            # строка в журнале означала бы действие, которого не было.
            audit_service.record(
                session,
                AdminAuditAction.BILLING_ADJUST,
                moderator_id=moderator_id,
                moderator_ip=moderator_ip,
                target_type="user",
                target_id=user_id,
                reason=f"ticket:{ticket} wallet:{wallet.value}",
                amount=amount,
                balance_before=balance - amount,
                balance_after=balance,
            )
        return balance


async def period_payments_unmatched(sm: async_sessionmaker[AsyncSession], days: int = 30) -> int:
    """Успешные платежи-периоды без выданного периода — метрика `/health/deep` (6.5). Ноль, кроме
    отказов (удалённый аккаунт, два срока вперёд): их оператор возвращает в кабинете ЮKassa, и
    платёж уходит в REFUNDED."""
    from app.models.new_accent import AccessPeriod

    since = datetime.now(UTC) - timedelta(days=days)
    async with sm() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(Payment)
                .where(
                    Payment.product_key.in_(tuple(access.PERIOD_PRODUCTS)),
                    Payment.status == PaymentStatus.SUCCEEDED,
                    Payment.created_at > since,
                    ~select(AccessPeriod.id).where(AccessPeriod.payment_id == Payment.id).exists(),
                )
            )
            or 0
        )
