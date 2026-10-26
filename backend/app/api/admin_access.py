"""CRM: доступ на 30 дней (SWAP 2.0, волна 6, `24-wave6-spec.md` шаг 5).

- `GET /admin/users/{id}/access` — блок «Доступ» в карточке: сроки видит любой модератор (нужно
  поддержке), суммы, расход в рублях и кнопки — только супер-админ.
- `POST /admin/access/comp`, `POST /admin/access/{id}/revoke` — ручной период и его отзыв (только
  `comp`; оплаченный отзывается только возвратом), супер-админ, аудит.
- `GET /admin/access/{id}/refund-quote` — сумма возврата по формуле 1.6 и номер платежа ЮKassa.
  **Сам возврат — в кабинете ЮKassa** (решение владельца 5.8): период отзовёт вебхук или сверка.
- `GET /admin/money/access` — вкладка «Доступ» в «Деньгах», с лимитом НПД.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, select

from app.api.deps import ModeratorUser, RedisDep, SessionDep, SessionmakerDep, SuperAdminUser
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.models.enums import AdminAuditAction, CreditWallet
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.user import User
from app.models.user_consent import UserConsent
from app.schemas.admin_access import (
    AccessMarginOut,
    AccessMoneyOut,
    AccessRevenueOut,
    AdminAccessOut,
    AdminCompIn,
    AdminConsentRowOut,
    AdminPeriodOut,
    AdminRefundQuoteOut,
    AdminUsageOut,
    BudgetPartOut,
    BudgetPlanOut,
    BudgetsOut,
    PurchaseRowOut,
    PurchasesOut,
)
from app.services import (
    access,
    access_budgets,
    access_money,
    admin_account_service,
    analytics,
    audit_service,
    billing_service,
    entitlements,
    fx,
    money_monthly,
    money_purchases,
)

router = APIRouter(tags=["admin"])


def _state(p: AccessPeriod, now: datetime) -> str:
    if p.revoked_at is not None:
        return "revoked"
    if p.starts_at > now:
        return "ahead"
    return "live" if p.ends_at > now else "ended"


async def _usage(
    session: SessionDep, user: User, period: AccessPeriod, superadmin: bool, usd_rub: float
) -> AdminUsageOut:
    key = access.budget_key(period)
    rows = (
        await session.execute(
            select(FeatureUsage.part, func.coalesce(func.sum(FeatureUsage.calls), 0))
            .where(FeatureUsage.user_id == user.id, FeatureUsage.period_key == key)
            .group_by(FeatureUsage.part)
        )
    ).all()
    used = {str(part): int(n) for part, n in rows if part}
    state = entitlements.PlanState(
        "pro" if period.plan == "pro" else "basic", period.starts_at, period.ends_at, key
    )
    s = get_settings()
    limits = entitlements.LIMITS[state.plan]
    out = AdminUsageOut(
        look=used.get("look", 0),
        look_total=limits.look_credits // 2,
        tryon=used.get("tryon", 0),
        tryon_total=limits.tryon_credits // 2,
        stylist=used.get("stylist", 0),
        video=used.get("video", 0),
        mood=used.get("mood", 0),
    )
    if superadmin:
        calls, spent = await access.period_spend(session, s, period, usd_rub)
        out.paid_calls, out.spent_rub = calls, spent
    return out


@router.get("/admin/users/{user_id}/access", response_model=AdminAccessOut)
async def user_access(
    user_id: int, mod: ModeratorUser, session: SessionDep, sm: SessionmakerDep, redis: RedisDep
) -> AdminAccessOut:
    s = get_settings()
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("not_found", "Пользователь не найден.", 404)
    superadmin = admin_account_service.is_superadmin(mod, s)
    now = datetime.now(UTC)
    rows = (
        await session.scalars(
            select(AccessPeriod)
            .where(AccessPeriod.user_id == user_id)
            .order_by(AccessPeriod.starts_at.desc(), AccessPeriod.id.desc())
        )
    ).all()
    payments = {}
    if superadmin:
        ids = [p.payment_id for p in rows if p.payment_id]
        if ids:
            payments = {
                p.id: p for p in (await session.scalars(select(Payment).where(Payment.id.in_(ids))))
            }
    periods = [
        AdminPeriodOut(
            id=p.id,
            plan="pro" if p.plan == "pro" else "basic",
            starts_at=p.starts_at,
            ends_at=p.ends_at,
            ends_at_original=p.ends_at_original,
            source=p.source,
            state=_state(p, now),
            revoke_reason=p.revoke_reason,
            ticket=p.ticket,
            amount_rub=payments[p.payment_id].amount_rub
            if superadmin and p.payment_id in payments
            else None,
            yookassa_id=payments[p.payment_id].yookassa_id
            if superadmin and p.payment_id in payments
            else None,
        )
        for p in rows
    ]
    view = await access.view(session, user_id, now)
    live = await access.live(session, user_id, now)
    usd = (await fx.usd_rub(redis, s)).rate if superadmin else 0.0
    usage = await _usage(session, user, live, superadmin, usd) if live is not None else None
    wallet = await billing_service.get_balance(sm, s, user_id, CreditWallet.TRYON)
    return AdminAccessOut(
        user_id=user_id,
        plan=view.plan,
        period_end=view.ends_at,
        next_plan=view.next_plan,
        next_period_end=view.next_ends_at,
        tryon_wallet=max(0, wallet),
        periods=periods,
        usage=usage,
        can_manage=superadmin,
    )


@router.post("/admin/access/comp", response_model=AdminPeriodOut)
async def grant_comp(
    body: AdminCompIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> AdminPeriodOut:
    """Ручной период (5.4): стыкуется как оплата, в выручку не идёт. Повтор с тем же номером
    обращения — тот же период, без второй строки аудита."""
    user = await session.get(User, body.user_id, with_for_update=True)
    if user is None or user.deleted_at is not None:
        raise AppError("not_found", "Пользователь не найден.", 404)
    # Тот же лок, что у зачисления оплаты (security волны 6, L-7): иначе ручной период и
    # одновременная оплата увидели бы одну очередь и встали бы внахлёст.
    await billing_service._lock(session, user.id)
    period, created = await access.grant_comp(
        session, user_id=user.id, plan=body.plan, days=body.days, ticket=body.ticket
    )
    if created:
        audit_service.record(
            session,
            AdminAuditAction.ACCESS_COMP_GRANTED,
            moderator_id=mod.id,
            moderator_ip=client_ip(request, get_settings()),
            target_type="user",
            target_id=user.id,
            reason=f"ticket:{body.ticket} plan:{body.plan} why:{body.reason}",
            amount=body.days,
        )
    await session.commit()
    now = datetime.now(UTC)
    return AdminPeriodOut(
        id=period.id,
        plan=body.plan,
        starts_at=period.starts_at,
        ends_at=period.ends_at,
        ends_at_original=None,
        source="comp",
        state=_state(period, now),
        revoke_reason=None,
        ticket=period.ticket,
    )


@router.post("/admin/access/{period_id}/revoke", status_code=204)
async def revoke_comp(
    period_id: int, mod: SuperAdminUser, session: SessionDep, request: Request
) -> None:
    # Под локом строки: два одновременных отзыва дали бы две строки аудита и два события (L-3).
    period = await session.get(AccessPeriod, period_id, with_for_update=True)
    if period is None:
        raise AppError("not_found", "Период не найден.", 404)
    if period.source != "comp":
        raise AppError(
            "access_paid_period",
            "Оплаченный период отзывается только возвратом в кабинете ЮKassa.",
            403,  # запрет, а не конфликт состояний (сверка 26.10, раздел F)
        )
    was_live = period.revoked_at is None
    await access.revoke_comp(session, period_id)
    if was_live:
        # Ручной отзыв из CRM — то же событие, что у возврата (сверка 26.10, раздел E).
        analytics.emit(session, "access_period_revoked", props={"reason": "manual"})
        audit_service.record(
            session,
            AdminAuditAction.ACCESS_COMP_REVOKED,
            moderator_id=mod.id,
            moderator_ip=client_ip(request, get_settings()),
            target_type="user",
            target_id=period.user_id,
            reason=f"period:{period.id} ticket:{period.ticket}",
        )
    await session.commit()


@router.get("/admin/access/{period_id}/refund-quote", response_model=AdminRefundQuoteOut)
async def refund_quote(
    period_id: int, _mod: SuperAdminUser, session: SessionDep, redis: RedisDep
) -> AdminRefundQuoteOut:
    s = get_settings()
    period = await session.get(AccessPeriod, period_id)
    if period is None or period.payment_id is None:
        raise AppError("not_found", "Оплаченный период не найден.", 404)
    usd = (await fx.usd_rub(redis, s)).rate
    quote = await access.refund_quote(session, s, period, usd)
    if quote is None:
        raise AppError("not_found", "Платёж не найден.", 404)
    payment = await session.get(Payment, period.payment_id)
    return AdminRefundQuoteOut(
        period_id=quote.period_id,
        yookassa_id=payment.yookassa_id if payment else None,
        price_rub=quote.price_rub,
        already_refunded_rub=quote.already_refunded_rub,
        days_left=quote.days_left,
        paid_calls=quote.paid_calls,
        spent_rub=quote.spent_rub,
        amount_rub=quote.amount_rub,
        full=quote.full,
        converted_into_id=quote.converted_into_id,
    )


@router.get("/admin/money/access", response_model=AccessMoneyOut)
async def money_access(
    _mod: ModeratorUser,
    session: SessionDep,
    redis: RedisDep,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
) -> AccessMoneyOut:
    s = get_settings()
    key = month or money_monthly.current_month()
    usd = (await fx.usd_rub(redis, s)).rate
    r = await access_money.report(session, s, key, usd)
    return AccessMoneyOut(
        month=r.month,
        revenue=[AccessRevenueOut(**vars(x)) for x in r.revenue],
        live_basic=r.live_basic,
        live_pro=r.live_pro,
        paid_ahead=r.paid_ahead,
        upgrades=r.upgrades,
        ended=r.ended,
        renewed=r.renewed,
        margins=[AccessMarginOut(**vars(m)) for m in r.margins],
        npd_year=r.npd_year,
        npd_income_rub=r.npd_income_rub,
        npd_limit_rub=r.npd_limit_rub,
        npd_pct=r.npd_pct,
    )


_PURCHASE_KIND = Query(default="all", pattern="^(all|packs|access)$")


async def _purchases(
    session: SessionDep, month: str | None, kind: str, page: int, limit: int
) -> money_purchases.Purchases:
    return await money_purchases.purchases(
        session,
        get_settings(),
        month=month or money_monthly.current_month(),
        kind=cast("money_purchases.Kind", kind),
        page=page,
        limit=limit,
    )


@router.get("/admin/money/purchases", response_model=PurchasesOut)
async def money_purchases_list(
    _boss: SuperAdminUser,
    session: SessionDep,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    kind: str = _PURCHASE_KIND,
    page: int = Query(default=1, ge=1, le=1000),
    limit: int = Query(default=50, ge=1, le=200),
) -> PurchasesOut:
    """«Деньги» → «Покупки» (владелец 26.10): платежи за пакеты и доступ по людям за месяц.
    Суммы по конкретным людям — только супер-админу."""
    r = await _purchases(session, month, kind, page, limit)
    return PurchasesOut(
        month=r.month,
        kind=r.kind,
        total=r.total,
        paid=r.paid,
        paid_rub=r.paid_rub,
        refunded_rub=r.refunded_rub,
        page=page,
        limit=limit,
        rows=[PurchaseRowOut(**vars(x)) for x in r.rows],
    )


@router.get("/admin/money/purchases/export.csv")
async def money_purchases_csv(
    _boss: SuperAdminUser,
    session: SessionDep,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    kind: str = _PURCHASE_KIND,
) -> Response:
    r = await _purchases(session, month, kind, 1, 10_000)
    return Response(
        content=money_purchases.purchases_csv(r),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="swap-purchases-{r.month}.csv"'},
    )


@router.get("/admin/money/budgets", response_model=BudgetsOut)
async def money_budgets(
    _mod: ModeratorUser,
    session: SessionDep,
    redis: RedisDep,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
) -> BudgetsOut:
    """Волна 7 (4.3): сколько тарифы тратят против заложенного — агрегат без ПД, как «Фичи»."""
    s = get_settings()
    key = month or money_monthly.current_month()
    usd = (await fx.usd_rub(redis, s)).rate
    plans = await access_budgets.report(session, s, key, usd)
    return BudgetsOut(
        month=key,
        usd_rub=usd,
        plans=[
            BudgetPlanOut(
                plan=p.plan,
                people=p.people,
                price_rub=p.price_rub,
                cost_per_person_rub=p.cost_per_person_rub,
                margin_rub=p.margin_rub,
                parts=[BudgetPartOut(**vars(x)) for x in p.parts],
            )
            for p in plans
        ],
    )


@router.get("/admin/users/{user_id}/consents", response_model=list[AdminConsentRowOut])
async def user_consents(
    user_id: int, _mod: ModeratorUser, session: SessionDep
) -> list[AdminConsentRowOut]:
    """Волна 7 (4.4): журнал согласий человека по целям — чтобы ответить на обращение о данных и
    разобрать спор о согласии. Только чтение; журнал append-only."""
    rows = await session.scalars(
        select(UserConsent)
        .where(UserConsent.user_id == user_id)
        .order_by(UserConsent.created_at.desc(), UserConsent.id.desc())
        .limit(200)
    )
    return [
        AdminConsentRowOut(
            created_at=r.created_at,
            consent_version=r.consent_version,
            platform=r.platform,
            trans_border=bool(r.trans_border),
            geo=bool(r.geo_pd),
            telegram=bool(r.telegram),
            mood_face=bool(r.mood_face),
            tryon=bool(r.tryon),
        )
        for r in rows.all()
    ]
