"""«Деньги» → вкладка «Доступ» и лимит НПД (SWAP 2.0, волна 6, `24-wave6-spec.md` 5.5).

Выручка по продуктам, платящие сейчас, доля продливших, маржа тарифа, доход года против лимита
самозанятого. Ручные периоды (`comp`) нигде не считаются ни выручкой, ни «платящими».
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import BigInteger, and_, cast, exists, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.models.enums import PaymentStatus
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.services import access, money_monthly

#: Лимит дохода самозанятого за календарный год (422-ФЗ, ст. 4 ч. 2 п. 8).
NPD_LIMIT_RUB: Final = 2_400_000
#: Пороги предупреждения владельцу (гейт 10): плашка в «Деньгах» с первого, сообщение — на каждом.
NPD_WARN_PCT: Final = (75, 90)
#: Нетто с рубля после НПД 4 % и эквайринга ЮKassa — оценка legal на гейтах 23.10 («≈ 0,925»).
NET_PER_RUB: Final = 0.925
#: «Продлила»: новый срок оплачен не позже чем через 3 дня после конца прежнего (5.5).
RENEW_WINDOW: Final = timedelta(days=3)
#: Окно для маржи: сроки, начавшиеся за последние 90 дней.
MARGIN_WINDOW: Final = timedelta(days=90)

_PAID_SOURCES: Final = ("payment", "upgrade")
_SETTLED: Final = (PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED)


@dataclass(frozen=True)
class ProductRevenue:
    product: str  # basic | pro | packs
    payments: int
    revenue_rub: int
    refunded_rub: int


@dataclass(frozen=True)
class PlanMargin:
    plan: str
    periods: int
    avg_spend_rub: float
    net_price_rub: float
    margin_rub: float


@dataclass(frozen=True)
class AccessMoney:
    month: str
    revenue: list[ProductRevenue]
    live_basic: int
    live_pro: int
    paid_ahead: int
    upgrades: int
    ended: int
    renewed: int
    margins: list[PlanMargin]
    npd_year: int
    npd_income_rub: int
    npd_limit_rub: int
    npd_pct: float


def _product_group(key: str) -> str:
    if access.is_period(key):
        return access.plan_of_product(key)
    return "packs"


async def year_income(session: AsyncSession, year: int) -> int:
    """Доход за календарный год по Москве: все успешные платежи минус возвраты, целыми рублями."""
    start = datetime(year, 1, 1, tzinfo=access.MSK).astimezone(UTC)
    end = datetime(year + 1, 1, 1, tzinfo=access.MSK).astimezone(UTC)
    kop = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount_rub * 100 - Payment.refunded_kop), 0)).where(
            Payment.status.in_(_SETTLED),
            Payment.created_at >= start,
            Payment.created_at < end,
        )
    )
    return int(kop or 0) // 100


def _spend_micro(s: Settings) -> object:
    return func.coalesce(
        FeatureUsage.cost_usd_micro,
        cast(FeatureUsage.credits, BigInteger)
        * literal(int(s.cost_fashn_credit_usd * 1_000_000), BigInteger),
    )


async def report(
    session: AsyncSession, s: Settings, month: str, usd_rub: float, now: datetime | None = None
) -> AccessMoney:
    now = now or datetime.now(UTC)
    start, end = money_monthly.month_bounds_utc(month)

    rows = (
        await session.execute(
            select(
                Payment.product_key,
                func.count(),
                func.coalesce(func.sum(Payment.amount_rub), 0),
                func.coalesce(func.sum(Payment.refunded_kop), 0),
            )
            .where(
                Payment.status.in_(_SETTLED), Payment.created_at >= start, Payment.created_at < end
            )
            .group_by(Payment.product_key)
        )
    ).all()
    grouped: dict[str, list[int]] = {}
    for key, count, rub, refunded_kop in rows:
        agg = grouped.setdefault(_product_group(key), [0, 0, 0])
        agg[0] += int(count)
        agg[1] += int(rub)
        agg[2] += int(refunded_kop) // 100
    revenue = [ProductRevenue(p, *grouped.get(p, [0, 0, 0])) for p in ("basic", "pro", "packs")]

    paid = AccessPeriod.source.in_(_PAID_SOURCES)
    alive = AccessPeriod.revoked_at.is_(None)
    live_rows = (
        await session.execute(
            select(AccessPeriod.plan, func.count())
            .where(paid, alive, AccessPeriod.starts_at <= now, AccessPeriod.ends_at > now)
            .group_by(AccessPeriod.plan)
        )
    ).all()
    live = {plan: int(n) for plan, n in live_rows}
    ahead = await session.scalar(
        select(func.count()).where(paid, alive, AccessPeriod.starts_at > now)
    )
    upgrades = await session.scalar(
        select(func.count()).where(
            AccessPeriod.source == "upgrade",
            AccessPeriod.created_at >= start,
            AccessPeriod.created_at < end,
        )
    )

    # Продлили: сроки, кончившиеся в этом месяце (и уже кончившиеся), после которых в пределах трёх
    # дней оплачен новый (стык вперёд тоже считается). Пересчитанные в Pro и отозванные возвратом —
    # не «кончились», их не считаем.
    nxt = aliased(AccessPeriod)
    renewed_expr = exists().where(
        nxt.user_id == AccessPeriod.user_id,
        nxt.id != AccessPeriod.id,
        nxt.source.in_(_PAID_SOURCES),
        nxt.revoked_at.is_(None),
        nxt.ends_at > AccessPeriod.ends_at,
        nxt.created_at <= AccessPeriod.ends_at + RENEW_WINDOW,
    )
    ended_filter = and_(
        paid,
        alive,
        AccessPeriod.converted_into_id.is_(None),
        AccessPeriod.user_id.is_not(None),
        AccessPeriod.ends_at >= start,
        AccessPeriod.ends_at < min(end, now),
    )
    ended = await session.scalar(select(func.count()).where(ended_filter))
    renewed = await session.scalar(select(func.count()).where(ended_filter, renewed_expr))

    since = now - MARGIN_WINDOW
    period_rows = (
        await session.execute(
            select(AccessPeriod.id, AccessPeriod.plan).where(
                paid, AccessPeriod.starts_at >= since, AccessPeriod.starts_at <= now
            )
        )
    ).all()
    keys = {f"p{pid}": plan for pid, plan in period_rows}
    spend: dict[str, int] = {}
    if keys:
        spent_rows = (
            await session.execute(
                select(FeatureUsage.period_key, func.coalesce(func.sum(_spend_micro(s)), 0))
                .where(FeatureUsage.period_key.in_(tuple(keys)))
                .group_by(FeatureUsage.period_key)
            )
        ).all()
        spend = {str(k): int(v) for k, v in spent_rows}
    margins = []
    for plan in ("basic", "pro"):
        mine = [k for k, p in keys.items() if p == plan]
        avg = (
            (sum(spend.get(k, 0) for k in mine) / len(mine) / 1_000_000 * usd_rub) if mine else 0.0
        )
        net = access.PLAN_PRICE_RUB[plan] * NET_PER_RUB
        margins.append(
            PlanMargin(plan, len(mine), round(avg, 2), round(net, 2), round(net - avg, 2))
        )

    year = now.astimezone(access.MSK).year
    income = await year_income(session, year)
    return AccessMoney(
        month=month,
        revenue=revenue,
        live_basic=live.get("basic", 0),
        live_pro=live.get("pro", 0),
        paid_ahead=int(ahead or 0),
        upgrades=int(upgrades or 0),
        ended=int(ended or 0),
        renewed=int(renewed or 0),
        margins=margins,
        npd_year=year,
        npd_income_rub=income,
        npd_limit_rub=NPD_LIMIT_RUB,
        npd_pct=round(income * 100 / NPD_LIMIT_RUB, 1),
    )
