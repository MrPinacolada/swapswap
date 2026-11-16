"""Billing routes (D-55): конфиг кассы, создание платежа, баланс, вебхук ЮKassa.

Тонкий слой — вся логика в services/billing_service. Вебхук за секрет-сегментом пути
(mismatch → 404, анти-энумерация, паттерн D-73); подлинность платежа сервис подтверждает
перечитыванием из API ЮKassa, телу вебхука не верит.
"""

from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Request, Response

from app.api.deps import CurrentUser, PayerUser, RedisDep, SessionDep, SessionmakerDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, enforce
from app.models.enums import CreditWallet
from app.schemas.billing import (
    BalanceOut,
    BillingCatalogOut,
    BillingConfigOut,
    BillingProductOut,
    BotOfferIn,
    BotOfferOut,
    NudgeIn,
    PaymentCreateIn,
    PaymentCreateOut,
    PeriodProductOut,
)
from app.services import access, access_notify, analytics, billing_service, tg_bot_service
from app.ws.manager import manager

router = APIRouter(tags=["billing"])
_settings = get_settings()
_log = logging.getLogger("swap.billing")


@router.get("/billing/products", response_model=BillingCatalogOut)
async def billing_catalog() -> BillingCatalogOut:
    """ПУБЛИЧНАЯ витрина цен (без auth, без баланса → без ПД): её читает /pricing на лендинге.
    Требование ЮKassa — цены видны до авторизации; единственный источник прайса — config бэка."""
    s = _settings
    return BillingCatalogOut(
        enabled=bool(s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key),
        products=[BillingProductOut(**p) for p in billing_service.products_out(s)],
        free_tryon_credits=s.tryon_welcome_credits_2_0,
        free_look_credits=s.wardrobe_tryon_free_looks,
        periods=[PeriodProductOut(**p) for p in access.catalog_out(s)],
    )


@router.get("/billing/config", response_model=BillingConfigOut)
async def billing_config(user: PayerUser, sm: SessionmakerDep) -> BillingConfigOut:
    s = _settings
    balance, look_balance = await billing_service.get_balances(sm, s, user.id)
    enabled = bool(s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key)
    return BillingConfigOut(
        enabled=enabled,
        products=[BillingProductOut(**p) for p in billing_service.products_out(s)],
        balance=balance,
        look_balance=look_balance,
        periods=[PeriodProductOut(**p) for p in access.catalog_out(s)],
    )


@router.get("/billing/balance", response_model=BalanceOut)
async def billing_balance(user: CurrentUser, sm: SessionmakerDep) -> BalanceOut:
    balance, look_balance = await billing_service.get_balances(sm, _settings, user.id)
    return BalanceOut(balance=balance, look_balance=look_balance)


@router.post("/billing/nudge", status_code=204, response_class=Response)
async def billing_nudge(
    body: NudgeIn, user: CurrentUser, sm: SessionmakerDep, redis: RedisDep
) -> Response:
    """Клиент показал зеро-экран → просим бота написать (owner 2026-07-30).

    Зачем отдельная ручка: на iOS покупки в приложении нет, и раньше нудж рождался только как
    побочный эффект отказа примерки — то есть ПОСЛЕ того, как человек выбрал и загрузил фото.
    Теперь сообщение уходит в момент, когда человек упёрся, а не когда потратил минуту впустую.

    Ничего не продаёт и не двигает деньги: вся защита внутри notify_no_credits (нужна активная
    привязка + согласие + включённая касса + не чаще раза в сутки на кошелёк). Ответ ВСЕГДА 204 —
    привязан юзер или нет, наружу не сообщаем.
    """
    await enforce(redis, [Window(f"rl:nudge:{user.id}", 20, 3600)])
    wallet = CreditWallet.LOOK if body.wallet == "look" else CreditWallet.TRYON
    await tg_bot_service.notify_no_credits(sm, redis, _settings, user.id, wallet)
    return Response(status_code=204)


@router.post("/billing/bot-offer", response_model=BotOfferOut)
async def bot_offer(
    body: BotOfferIn, user: CurrentUser, sm: SessionmakerDep, redis: RedisDep
) -> BotOfferOut:
    """Волна 6 (2.4): на iOS вместо экрана оплаты — бот. Бот привязан и согласие есть — тарифы
    уходят в Telegram (`sent`); бота нет — ссылка привязки, и тарифы придут сразу после неё.
    Ни цен, ни ссылок на оплату в ответе нет."""
    await enforce(redis, [Window(f"rl:botoffer:{user.id}", 20, 3600)])
    outcome, deep_link = await tg_bot_service.bot_offer(sm, redis, _settings, user, body.trigger)
    async with sm() as session, session.begin():
        # Канал бота — без человека (D-183): повод и исход, для воронки «экран → оплата».
        analytics.emit(session, f"bot_offer:{outcome}", props={"trigger": body.trigger})
    return BotOfferOut(outcome=outcome, deep_link=deep_link)


@router.post("/billing/payments", response_model=PaymentCreateOut)
async def create_payment(
    body: PaymentCreateIn,
    user: PayerUser,  # приложение или токен оплаты сайта (волна 6, 4.4); бан — 403
    sm: SessionmakerDep,
    session: SessionDep,
    redis: RedisDep,
) -> PaymentCreateOut:
    # Лёгкий per-user лимит: платящий столько не жмёт, скрипт — да (PENDING-мусор + шум в ЮKassa).
    await enforce(redis, [Window(f"rl:billing:{user.id}", 10, 3600)])
    payment = await billing_service.create_payment(
        sm,
        _settings,
        user_id=user.id,
        user_phone=user.phone,
        product_key=body.product_key,
        channel=body.channel,
        trigger=body.trigger,
    )
    analytics.emit(
        session,
        "access_payment_created"
        if access.is_period(body.product_key)
        else "tryon_purchase_initiated",
        props={
            "channel": body.channel,
            "product_key": body.product_key,
            **({"trigger": body.trigger} if body.trigger else {}),
        },
        actor=user.id,  # D-183
    )
    await session.commit()
    if payment.confirmation_url is None:  # невозможно после create_payment; страховка типов
        raise billing_service.YookassaUnavailable()
    return PaymentCreateOut(payment_id=payment.id, confirmation_url=payment.confirmation_url)


@router.post("/billing/webhook/{path_secret}")
async def billing_webhook(
    path_secret: str, request: Request, sm: SessionmakerDep
) -> dict[str, bool]:
    s = _settings
    # Байты, а не строки (security 10-19 L-1): не-ASCII путь давал `TypeError` и 500 вместо 404.
    if not (
        s.billing_webhook_path_secret
        and hmac.compare_digest(path_secret.encode(), s.billing_webhook_path_secret.encode())
    ):
        raise AppError("not_found", "Не найдено.", 404)  # не раскрываем существование вебхука
    try:
        body = await request.json()
    except ValueError:
        return {"ok": True}
    if not isinstance(body, dict):
        return {"ok": True}
    outcome = await billing_service.process_webhook(sm, s, body)
    if outcome is None:
        return {"ok": True}
    # Волна 6: период выдан / не выдан / отозван — свои каналы (`access_notify`).
    await access_notify.dispatch(sm, s, outcome)
    if outcome.credited is not None:
        user_id, credits, product_key = outcome.credited
        wallet = billing_service.wallet_of(product_key)
        balance = await billing_service.get_balance(sm, s, user_id, wallet)
        # Баланс обновляется в приложении без рефреша + бот пишет «Зачислено ✅» (событие №2).
        await manager.send_to_user(
            user_id,
            {
                "type": "billing:credited",
                "credits": credits,
                "balance": balance,
                "wallet": wallet.value.lower(),
            },
        )
        await tg_bot_service.notify_credited(sm, s, user_id, credits, balance, wallet)
    if outcome.refunded is not None:
        # Снятие по возврату обязано доехать до экрана так же, как зачисление: иначе человек
        # видит примерки, которых у него уже нет, и упрётся в 402 на ровном месте (ревью D-76).
        # Бота не трогаем: «мы забрали ваши примерки» — сообщение, которое владелец должен
        # написать сам, вместе с объяснением возврата.
        r = outcome.refunded
        await manager.send_to_user(
            r.user_id,
            {
                "type": "billing:refunded",
                "credits": r.credits,
                "balance": r.balance,
                "wallet": r.wallet.value.lower(),
            },
        )
    return {"ok": True}
