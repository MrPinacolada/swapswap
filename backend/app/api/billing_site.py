"""Страница оплаты на сайте `/pay` (SWAP 2.0, волна 6, `24-wave6-spec.md` шаг 4).

Для тех, кто пришёл сам: с рекламы, из поиска, с iPhone. Три ручки:

- `POST /billing/site/code` — код в привязанный Telegram (основная) или звонком. Ответ один и тот
  же, есть у номера бот или нет: страница не справка «этот номер — пользователь SWAP» (4.8).
- `POST /billing/site/session` — код → токен оплаты (`pay`, 15 минут) и подтверждение аккаунта.
  **Аккаунт не создаётся:** нет его — 409 «сначала зарегистрируйся в приложении».
- `GET /billing/site/me` — то же подтверждение по токену оплаты (после 409 горизонта).

Токен оплаты пускают только ручки кассы (`PayerUser`); на сайте он живёт в памяти, не в
`sessionStorage`, — Метрике и VK-пикселю читать нечего (security M-6).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.auth import _sms_service
from app.api.deps import PayerUser, RedisDep, SessionmakerDep
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, client_ip, enforce, ip_bucket
from app.core.security import create_pay_token
from app.models.enums import CreditWallet
from app.models.user import User, is_admin_phone
from app.schemas.billing_site import (
    SiteAccountOut,
    SiteCodeIn,
    SiteCodeOut,
    SiteSessionIn,
    SiteSessionOut,
)
from app.services import access, analytics, billing_service, tg_bot_service

router = APIRouter(tags=["billing"])
_settings = get_settings()
_log = logging.getLogger("swap.billing_site")


class SiteAccountRequired(AppError):
    def __init__(self) -> None:
        super().__init__(
            "site_account_required",
            "Сначала зарегистрируйся в приложении SWAP, потом здесь можно будет оплатить.",
            409,
        )


def phone_mask(phone: str) -> str:
    """«+7 ··· ··· ·· 45»: две последние цифры, как маска в боте. Больше — уже ПД."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"+{digits[:1]} ··· ··· ·· {digits[-2:]}" if len(digits) >= 3 else "···"


def _cassa_on(s: Settings) -> None:
    if not (s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key):
        raise billing_service.BillingDisabled()


async def account_of(
    session: AsyncSession, sm: async_sessionmaker[AsyncSession], s: Settings, user: User
) -> SiteAccountOut:
    view = await access.view(session, user.id)
    balance = await billing_service.get_balance(sm, s, user.id, CreditWallet.TRYON)
    return SiteAccountOut(
        name=(user.name or "").strip() or None,
        phone_mask=phone_mask(user.phone),
        plan=view.plan,
        period_end=view.ends_at,
        next_plan=view.next_plan,
        next_starts_at=view.next_starts_at,
        next_period_end=view.next_ends_at,
        can_buy_ahead=view.can_buy_ahead,
        tryon_balance=max(0, balance),
    )


async def _deliver_site_code(
    sm: async_sessionmaker[AsyncSession], s: Settings, phone: str, code: str
) -> None:
    try:
        await tg_bot_service.send_site_code(sm, s, phone, code)
    except Exception:  # фоновая задача: падение не должно шуметь трейсом с номером
        _log.warning("billing_site: код в Telegram не доставлен")


@router.post("/billing/site/code", response_model=SiteCodeOut)
async def site_code(
    body: SiteCodeIn,
    request: Request,
    background: BackgroundTasks,
    redis: RedisDep,
    sm: SessionmakerDep,
) -> SiteCodeOut:
    s = _settings
    _cassa_on(s)
    ip = client_ip(request, s)
    # Те же окна, что у кода входа: каждый звонок стоит денег, а пауза по номеру не держит
    # одного хоста, перебирающего чужие номера (QS-M2, money M-3).
    await enforce(
        redis,
        [
            Window(
                f"rl:reqcode:ip:{ip}", s.auth_reqcode_ip_per_window, s.auth_reqcode_ip_window_sec
            ),
            Window(
                f"rl:reqcode:net:{ip_bucket(ip)}",
                s.auth_reqcode_net_per_window,
                s.auth_reqcode_ip_window_sec,
            ),
        ],
    )
    sms = _sms_service(redis)
    phone = body.phone
    if body.via == "telegram":
        # Код пишется всегда, а доставка — в фоне после ответа: ни ответ, ни его время не говорят,
        # есть ли у номера бот (4.8; security волны 6, L-1; tester F5).
        code, resend_in = await sms.issue_code_for_bot(phone)
        if code is not None:
            background.add_task(_deliver_site_code, sm, s, phone, code)
        out = SiteCodeOut(resend_in=resend_in, channel="telegram")
    else:
        code, resend_in = await sms.request_code(phone, slot="pay")
        async with sm() as session, session.begin():
            # D-136: звонок — трата, счётчик по номеру, как у кода входа.
            await session.execute(
                update(User).where(User.phone == phone).values(sms_sent=User.sms_sent + 1)
            )
        if s.sms_provider == "sigma":
            channel = "voice" if s.sigma_primary_channel == "otpcall" else "flashcall"
        else:
            channel = "dev"
        out = SiteCodeOut(
            resend_in=resend_in,
            channel=channel,
            dev_code=code if s.sms_dev_mode else None,
        )
    async with sm() as session, session.begin():
        analytics.emit(session, "site_code_requested", props={"via": body.via})
    return out


@router.post("/billing/site/session", response_model=SiteSessionOut)
async def site_session(
    body: SiteSessionIn, request: Request, redis: RedisDep, sm: SessionmakerDep
) -> SiteSessionOut:
    s = _settings
    _cassa_on(s)
    ip = client_ip(request, s)
    await enforce(
        redis,
        [
            Window(f"rl:verify:ip:{ip}", s.auth_verify_ip_per_window, s.auth_verify_ip_window_sec),
            Window(
                f"rl:verify:net:{ip_bucket(ip)}",
                s.auth_verify_net_per_window,
                s.auth_verify_ip_window_sec,
            ),
        ],
    )
    # Слот оплаты: коды сайта не входят в приложение и не создают аккаунт (security волны 6).
    await _sms_service(redis).verify_code(body.phone, body.code, slot="pay")
    async with sm() as session:
        user = await session.scalar(select(User).where(User.phone == body.phone))
        ready = (
            user is not None
            and user.deleted_at is None
            and user.consent_given_at is not None
            and not is_admin_phone(user.phone)
        )
        account = await account_of(session, sm, s, user) if ready and user else None
    async with sm() as session, session.begin():
        analytics.emit(
            session, "site_session_opened" if account is not None else "site_account_required"
        )
    if user is None or account is None:
        raise SiteAccountRequired()
    return SiteSessionOut(
        pay_token=create_pay_token(user.id, token_version=user.token_version), account=account
    )


@router.get("/billing/site/me", response_model=SiteAccountOut)
async def site_me(user: PayerUser, sm: SessionmakerDep) -> SiteAccountOut:
    async with sm() as session:
        return await account_of(session, sm, _settings, user)
