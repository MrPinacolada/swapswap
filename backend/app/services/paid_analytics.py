"""Платные функции в CRM (owner 2026-09-26): «в какую сторону двигать платное».

Два кошелька (D-55): примерка вещи (`TRYON`, пакеты tryon_*) и примерка образа (`LOOK`,
пакеты look_*). По каждому — три слоя, и у каждого свой источник:

1. **Люди, за всё время** — по боевым таблицам, связь по человеку там законна (как метрика №1):
   журнал `tryon_credits` (бесплатное: WELCOME_GRANT и BOT_BONUS; траты SPEND без парного
   SPEND_REVERT; покупки PURCHASE) и платежи `payments`. У образа бесплатный лук живёт вне
   журнала — счётчиком `users.wardrobe_tryon_used` (D-66). Разрез по платформе — по
   `users.last_platform` (последний батч аналитики, owner 2026-08-27).
2. **События за окно** (7д / 30д / всё) — анонимный поток `analytics_events`: примерки
   (серверные `tryon_*` / `look_tryon_*`), «Оплатить» (`tryon_purchase_initiated`, пакет и канал)
   и касса глазами приложения (`client:paywall`, D-60 амендмент 2026-09-26): только клиент знает,
   что на Android показал кассу, а на iOS — экран «примерки закончились» без неё.
3. **Пакеты** — что берут и на сколько.

Почему не одна воронка «увидел кассу → купил» по людям: клиентские события анонимны (D-60,
`user_id` в них запрещён), склеить показ кассы с покупкой конкретного человека нечем. Поэтому
люди считаются по таблицам, а касса — счётчиком событий; сравнивать их можно как порядок
величин, делить одно на другое — нет. Пометка едет в ответе, а не только здесь.

Люди и деньги считаются только по людям в счёте (`activity.counted_where`, D-183, шаг 3а):
без учёток CRM (D-138), модераторов, номеров команды и демо-аккаунта — тестовая
покупка из CRM или своего аккаунта не должна рисовать выручку.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit as TC
from app.models.user import User
from app.services import activity

WINDOWS: tuple[int | None, ...] = (7, 30, None)
PLATFORMS: tuple[str, ...] = ("all", "android", "ios", "unknown")


@dataclass(frozen=True)
class WalletSpec:
    key: str  # tryon | look — префикс ключа пакета и `props.wallet` клиентских событий
    title: str
    wallet: CreditWallet
    started: str
    succeeded: tuple[str, ...]
    failed: str
    no_credits: str
    # Образ: воркер обслуживает и нажатие «Примерить образ», и «образ дня» (система). Итоги
    # прогонов считаем только по нажатиям — `props.source` ∈ paid | free (с 2026-09-26; прежние
    # события метки не несут и в «готово/ошибка» не попадают).
    user_runs_only: bool = False
    #: SWAP 2.0: примерка вещи — фоновая (`client:tryon_bg_start` → серверное `tryon_bg_done` с
    #: `outcome`). Считается вместе с событиями 1.x, чтобы окно «всё время» не обрывалось
    #: (сверка 26.10, раздел E).
    bg_started: str | None = None
    bg_done: str | None = None


WALLETS: tuple[WalletSpec, ...] = (
    WalletSpec(
        key="tryon",
        title="Примерка вещи",
        wallet=CreditWallet.TRYON,
        started="tryon_started",
        succeeded=("tryon_succeeded",),
        failed="tryon_failed",
        no_credits="tryon_no_credits",
        bg_started="client:tryon_bg_start",
        bg_done="tryon_bg_done",
    ),
    WalletSpec(
        key="look",
        title="Примерка образа",
        wallet=CreditWallet.LOOK,
        started="look_tryon_started",
        # Частичный образ (часть вещей не легла) — результат показан и оплачен: успех.
        succeeded=("look_tryon_succeeded", "look_tryon_partial"),
        failed="look_tryon_failed",
        no_credits="look_tryon_no_credits",
        user_runs_only=True,
    ),
)


def _real_users() -> Any:
    """id людей, которых считаем: `activity.counted_where` (D-183, шаг 3а — одно правило на все
    ручки CRM). Удалённых не выбрасывает: их покупки и примерки были на самом деле."""
    return activity.counted_user_ids()


def _since(days: int | None) -> datetime | None:
    return datetime.now(UTC) - timedelta(days=days) if days is not None else None


def _platform_expr() -> Any:
    return func.coalesce(User.last_platform, "unknown")


# ── 1. люди ──────────────────────────────────────────────────────────────────────────────────


async def _people(
    session: AsyncSession, spec: WalletSpec, s: Settings
) -> tuple[list[dict[str, Any]], float | None]:
    """Воронка людей по платформам + медиана дней от первого бесплатного до первой покупки."""
    free_types = (TryonCreditType.WELCOME_GRANT, TryonCreditType.BOT_BONUS)
    ledger = (
        select(
            TC.user_id.label("uid"),
            func.coalesce(func.sum(case((TC.type.in_(free_types), TC.amount), else_=0)), 0).label(
                "free_units"
            ),
            (
                func.count().filter(TC.type == TryonCreditType.SPEND)
                - func.count().filter(TC.type == TryonCreditType.SPEND_REVERT)
            ).label("spent"),
            func.count().filter(TC.type == TryonCreditType.PURCHASE).label("purchases"),
            func.coalesce(func.sum(TC.amount), 0).label("balance"),
        )
        .where(TC.wallet == spec.wallet, TC.user_id.in_(_real_users()))
        .group_by(TC.user_id)
        .subquery()
    )

    if spec.wallet is CreditWallet.TRYON:
        # Бесплатное — в журнале. Бесплатные единицы тратятся первыми (оферта §4), поэтому
        # «израсходовал бесплатное» = потратил не меньше, чем получил даром.
        base = (
            select(
                _platform_expr().label("platform"),
                ledger.c.free_units,
                ledger.c.spent,
                ledger.c.purchases,
                ledger.c.balance,
            )
            .select_from(ledger)
            .join(User, User.id == ledger.c.uid)
        ).subquery()
        granted = base.c.free_units > 0
        used_free = and_(granted, base.c.spent > 0)
        exhausted = and_(granted, base.c.spent >= base.c.free_units)
        on_zero = and_(exhausted, base.c.balance <= 0)
    else:
        # Бесплатный лук — счётчик `users.wardrobe_tryon_used` (есть у каждого), платные — журнал.
        free = s.wardrobe_tryon_free_looks
        base = (
            select(
                _platform_expr().label("platform"),
                User.wardrobe_tryon_used.label("free_used"),
                func.coalesce(ledger.c.purchases, 0).label("purchases"),
                func.coalesce(ledger.c.balance, 0).label("balance"),
                func.coalesce(ledger.c.spent, 0).label("spent"),
            )
            .select_from(User)
            .outerjoin(ledger, ledger.c.uid == User.id)
            .where(User.id.in_(_real_users()))
        ).subquery()
        granted = true()  # бесплатный лук есть у каждого

        used_free = base.c.free_used > 0
        exhausted = base.c.free_used >= free
        on_zero = and_(exhausted, base.c.balance <= 0)

    bought = base.c.purchases > 0
    rows = (
        await session.execute(
            select(
                base.c.platform,
                func.count().filter(granted).label("granted_free"),
                func.count().filter(used_free).label("used_free"),
                func.count().filter(exhausted).label("exhausted_free"),
                func.count().filter(on_zero).label("on_zero_now"),
                func.count().filter(bought).label("bought"),
                func.count().filter(and_(exhausted, bought)).label("exhausted_and_bought"),
                func.count().filter(base.c.purchases >= 2).label("repeat_buyers"),
            ).group_by(base.c.platform)
        )
    ).all()
    by_platform = {r.platform: r._mapping for r in rows}
    keys = (
        "granted_free",
        "used_free",
        "exhausted_free",
        "on_zero_now",
        "bought",
        "exhausted_and_bought",
        "repeat_buyers",
    )
    people: list[dict[str, Any]] = []
    for platform in PLATFORMS:
        if platform == "all":
            vals = {k: sum(int(m[k]) for m in by_platform.values()) for k in keys}
        else:
            m = by_platform.get(platform)
            vals = {k: int(m[k]) if m is not None else 0 for k in keys}
        people.append({"platform": platform, **vals})

    # Медиана дней: первое бесплатное (грант) → первая покупка. У образа гранта в журнале нет —
    # точкой отсчёта берём регистрацию (бесплатный лук даётся сразу).
    first_purchase = (
        select(TC.user_id.label("uid"), func.min(TC.created_at).label("at"))
        .where(
            TC.wallet == spec.wallet,
            TC.type == TryonCreditType.PURCHASE,
            TC.user_id.in_(_real_users()),
        )
        .group_by(TC.user_id)
        .subquery()
    )
    if spec.wallet is CreditWallet.TRYON:
        start = (
            select(TC.user_id.label("uid"), func.min(TC.created_at).label("at"))
            .where(TC.wallet == spec.wallet, TC.type == TryonCreditType.WELCOME_GRANT)
            .group_by(TC.user_id)
            .subquery()
        )
        start_at, start_uid = start.c.at, start.c.uid
        median_q = select(
            func.percentile_cont(0.5).within_group(
                func.extract("epoch", first_purchase.c.at - start_at) / 86400.0
            )
        ).select_from(first_purchase.join(start, start_uid == first_purchase.c.uid))
    else:
        median_q = select(
            func.percentile_cont(0.5).within_group(
                func.extract("epoch", first_purchase.c.at - User.created_at) / 86400.0
            )
        ).select_from(first_purchase.join(User, User.id == first_purchase.c.uid))
    median = await session.scalar(median_q)
    return people, (round(float(median), 1) if median is not None else None)


# ── 2. события за окно ───────────────────────────────────────────────────────────────────────


async def _events(
    session: AsyncSession, types: tuple[str, ...], since: datetime | None, *where: Any
) -> int:
    conds: list[Any] = [func.lower(AnalyticsEvent.event_type).in_(types), *where]
    if since is not None:
        conds.append(AnalyticsEvent.created_at >= since)
    return int(await session.scalar(select(func.count()).where(*conds)) or 0)


def _prop(key: str) -> Any:
    return AnalyticsEvent.props[key].astext


async def _window(session: AsyncSession, spec: WalletSpec, days: int | None) -> dict[str, Any]:
    since = _since(days)
    paywall = ("client:paywall",)
    of_wallet = _prop("wallet") == spec.key

    def paywall_where(event: str, platform: str | None = None) -> list[Any]:
        w = [of_wallet, _prop("event") == event]
        if platform is not None:
            w.append(_prop("platform") == platform)
        return w

    # Траты по журналу (у образа — только платные: бесплатный лук вне журнала).
    spend_conds: list[Any] = [TC.wallet == spec.wallet, TC.user_id.in_(_real_users())]
    if since is not None:
        spend_conds.append(TC.created_at >= since)
    spend_row = (
        await session.execute(
            select(
                (
                    func.count().filter(TC.type == TryonCreditType.SPEND)
                    - func.count().filter(TC.type == TryonCreditType.SPEND_REVERT)
                ).label("spends"),
                func.count(func.distinct(TC.user_id))
                .filter(TC.type == TryonCreditType.SPEND)
                .label("spenders"),
            ).where(*spend_conds)
        )
    ).one()

    pay_taps = {
        ch: await _events(
            session,
            ("tryon_purchase_initiated",),
            since,
            _prop("product_key").like(f"{spec.key}\\_%"),
            _prop("channel") == ch,
        )
        for ch in ("app", "landing", "bot")
    }

    pay_conds: list[Any] = [
        Payment.product_key.like(f"{spec.key}\\_%"),
        Payment.user_id.in_(_real_users()),
    ]
    if since is not None:
        pay_conds.append(Payment.created_at >= since)
    paid_ok = Payment.status.in_((PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED))
    pay = (
        await session.execute(
            select(
                func.count().label("created"),
                func.count().filter(paid_ok).label("succeeded"),
                func.count().filter(Payment.status == PaymentStatus.CANCELED).label("canceled"),
                func.coalesce(
                    func.sum(
                        case((paid_ok, Payment.amount_rub * 100 - Payment.refunded_kop), else_=0)
                    ),
                    0,
                ).label("revenue_kop"),
                func.count(func.distinct(Payment.user_id)).filter(paid_ok).label("payers"),
            ).where(*pay_conds)
        )
    ).one()
    revenue_rub = int(pay.revenue_kop) // 100
    succeeded = int(pay.succeeded)
    runs: list[Any] = [_prop("source").in_(("paid", "free"))] if spec.user_runs_only else []

    started = await _events(session, (spec.started,), since)
    succeeded_runs = await _events(session, spec.succeeded, since, *runs)
    failed_runs = await _events(session, (spec.failed,), since, *runs)
    if spec.bg_started and spec.bg_done:
        started += await _events(session, (spec.bg_started,), since)
        succeeded_runs += await _events(session, (spec.bg_done,), since, _prop("outcome") == "ok")
        failed_runs += await _events(
            session, (spec.bg_done,), since, _prop("outcome").in_(("fail", "refunded"))
        )

    return {
        "days": days,
        "started": started,
        "succeeded": succeeded_runs,
        "failed": failed_runs,
        "spends": int(spend_row.spends),
        "spenders": int(spend_row.spenders),
        "no_credits_api": await _events(session, (spec.no_credits,), since),
        "paywall_shown_android": await _events(
            session, paywall, since, *paywall_where("shown", "android")
        ),
        # Касса с пакетами на экране (`cassa`): при выключенной кассе Android видит «появятся
        # позже», и это не касса. Булево в JSONB читается текстом 'true'.
        "paywall_with_cassa": await _events(
            session, paywall, since, *paywall_where("shown"), _prop("cassa") == "true"
        ),
        "zero_screen_ios": await _events(session, paywall, since, *paywall_where("shown", "ios")),
        "pack_selected": await _events(session, paywall, since, *paywall_where("pack_selected")),
        "paywall_closed": await _events(session, paywall, since, *paywall_where("closed")),
        "pay_taps_app": pay_taps["app"],
        "pay_taps_landing": pay_taps["landing"],
        "pay_taps_bot": pay_taps["bot"],
        "payments_created": int(pay.created),
        "payments_succeeded": succeeded,
        "payments_canceled": int(pay.canceled),
        "revenue_rub": revenue_rub,
        "payers": int(pay.payers),
        "avg_check_rub": revenue_rub // succeeded if succeeded else None,
    }


# ── 3. пакеты ────────────────────────────────────────────────────────────────────────────────


async def _packs(session: AsyncSession, spec: WalletSpec, s: Settings) -> list[dict[str, Any]]:
    """Пакеты кошелька за всё время: нажали «Оплатить» → оплачено → выручка."""
    out: list[dict[str, Any]] = []
    paid_ok = Payment.status.in_((PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED))
    for key, p in s.billing_products.items():
        if not key.startswith(f"{spec.key}_"):
            continue
        row = (
            await session.execute(
                select(
                    func.count().filter(paid_ok).label("paid"),
                    func.coalesce(
                        func.sum(
                            case(
                                (paid_ok, Payment.amount_rub * 100 - Payment.refunded_kop),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("revenue_kop"),
                ).where(Payment.product_key == key, Payment.user_id.in_(_real_users()))
            )
        ).one()
        out.append(
            {
                "product_key": key,
                "credits": int(p["credits"]),
                "price_rub": int(p["price_rub"]),
                "pay_taps": await _events(
                    session, ("tryon_purchase_initiated",), None, _prop("product_key") == key
                ),
                "paid": int(row.paid),
                "revenue_rub": int(row.revenue_kop) // 100,
            }
        )
    return out


# ── сборка ───────────────────────────────────────────────────────────────────────────────────


async def paid_report(session: AsyncSession, s: Settings) -> list[dict[str, Any]]:
    """Все кошельки: люди по платформам, окна 7/30/всё, пакеты, правила бесплатного."""
    out: list[dict[str, Any]] = []
    for spec in WALLETS:
        people, median = await _people(session, spec, s)
        out.append(
            {
                "key": spec.key,
                "title": spec.title,
                "free_rule": (
                    # D-171: бонус за бота не начисляется на Android.
                    f"{s.tryon_welcome_credits_2_0} на старте"
                    f" + {s.tryon_bot_bonus_credits} за бота (кроме Android)"
                    if spec.wallet is CreditWallet.TRYON
                    else f"{s.wardrobe_tryon_free_looks} бесплатный образ у каждого"
                ),
                "people": people,
                "median_days_to_first_purchase": median,
                "windows": [await _window(session, spec, d) for d in WINDOWS],
                "packs": await _packs(session, spec, s),
            }
        )
    return out
