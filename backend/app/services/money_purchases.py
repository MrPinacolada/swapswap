"""«Деньги» → «Покупки» в CRM (владелец 26.10): кто что купил — пакеты примерок и доступ на 30 дней.

Список платежей за месяц (по Москве, как остальные вкладки «Денег»): когда, кто, что, сколько, через
какой канал, статус и возвраты. Человек — id со ссылкой на карточку и маска номера «***45», как в
описании платежа (`billing_service.account_mask`): полного номера в списке нет. Только
супер-админу — суммы по конкретным людям (то же правило, что у сумм доступа в карточке).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import PaymentStatus
from app.models.payment import Payment
from app.models.user import User
from app.services import access, billing_service, money_monthly

Kind = Literal["all", "packs", "access"]
#: Подписи продуктов: пакеты — по кошельку и размеру, доступ — тариф и срок.
_CHANNELS = {"app": "Приложение", "landing": "Сайт", "bot": "Бот"}
_STATUS = {
    PaymentStatus.PENDING: "Ожидает",
    PaymentStatus.SUCCEEDED: "Оплачен",
    PaymentStatus.CANCELED: "Отменён",
    PaymentStatus.REFUNDED: "Возврат",
}


@dataclass(frozen=True)
class PurchaseRow:
    created_at: datetime
    user_id: int
    phone_mask: str
    product_key: str
    product: str
    kind: Literal["pack", "access"]
    amount_rub: int
    refunded_rub: int
    channel: str
    status: str


@dataclass(frozen=True)
class Purchases:
    month: str
    kind: Kind
    paid: int
    paid_rub: int
    refunded_rub: int
    total: int
    rows: list[PurchaseRow]


def product_label(key: str, credits: int) -> str:
    if access.is_period(key):
        plan = str(access.PERIOD_PRODUCTS[key]["plan"])
        days = int(access.PERIOD_PRODUCTS[key]["days"])
        return f"{access.plan_name(plan)} на {days} дней"
    what = "Примерки образа" if key.startswith("look") else "Примерки вещи"
    return f"{what} · {credits}"


def _kind_where(kind: Kind) -> Any:
    periods = list(access.PERIOD_PRODUCTS)
    if kind == "access":
        return Payment.product_key.in_(periods)
    if kind == "packs":
        return Payment.product_key.not_in(periods)
    return None


async def purchases(
    session: AsyncSession, s: Settings, *, month: str, kind: Kind, page: int, limit: int
) -> Purchases:
    start, end = money_monthly.month_bounds_utc(month)
    conds = [Payment.created_at >= start, Payment.created_at < end]
    kw = _kind_where(kind)
    if kw is not None:
        conds.append(kw)
    paid_states = (PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED)
    totals = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Payment.status.in_(paid_states)),
                func.coalesce(
                    func.sum(Payment.amount_rub).filter(Payment.status.in_(paid_states)), 0
                ),
                func.coalesce(func.sum(Payment.refunded_kop), 0),
            ).where(*conds)
        )
    ).one()
    rows = (
        await session.execute(
            select(Payment, User.phone)
            .join(User, User.id == Payment.user_id)
            .where(*conds)
            .order_by(Payment.created_at.desc(), Payment.id)
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).all()
    out = [
        PurchaseRow(
            created_at=p.created_at,
            user_id=p.user_id,
            phone_mask=billing_service.account_mask(phone),
            product_key=p.product_key,
            product=product_label(p.product_key, p.credits),
            kind="access" if access.is_period(p.product_key) else "pack",
            amount_rub=p.amount_rub,
            refunded_rub=int(p.refunded_kop) // 100,
            channel=_CHANNELS.get(p.channel, p.channel),
            status=_STATUS.get(p.status, str(p.status)),
        )
        for p, phone in rows
    ]
    return Purchases(
        month=month,
        kind=kind,
        total=int(totals[0]),
        paid=int(totals[1]),
        paid_rub=int(totals[2]),
        refunded_rub=int(totals[3]) // 100,
        rows=out,
    )


def purchases_csv(p: Purchases) -> bytes:
    from app.services.money_tables import csv_bytes

    headers = [
        "Когда (UTC)",
        "Человек",
        "Номер",
        "Что",
        "Сумма, ₽",
        "Возврат, ₽",
        "Канал",
        "Статус",
    ]
    body = [
        [
            r.created_at.strftime("%Y-%m-%d %H:%M"),
            r.user_id,
            r.phone_mask,
            r.product,
            r.amount_rub,
            r.refunded_rub,
            r.channel,
            r.status,
        ]
        for r in p.rows
    ]
    return csv_bytes(headers, body)
