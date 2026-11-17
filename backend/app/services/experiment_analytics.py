# ruff: noqa: S608 — SQL из констант; значения извне идут только параметрами.
"""Страница эксперимента: семь чисел по недельным когортам (SPEC-2, шаг 10; E6; D-196).

Люди, когорты, местные дни и созревание — общие с возвратом (`cohort_analytics.load`), второй
копии правил нет. Здесь только определения чисел:

1. первая ценность — в первые 24 часа готовый образ на себе, ответ Нити или собранный коллаж;
2. активация — в дни 0–2 задала Нити свой вопрос;
3. возврат D1, D7, окно 6–8 и доля «с пуша» — как в `cohort_analytics.retention`;
4. привычка — действия в 3 разных дня или больше из дней 1–7;
5. экран лимита — из упёршихся (`limit_hit`) вернулась действием на следующий местный день и
   заплатила в 7 суток после первого упора; считается по тем, у кого 7 дней после упора прошли;
6. платящие — заплатила до конца 14-го и до конца 30-го дня;
7. расход и выручка на человека за первые 7 суток, расход отдельно у бесплатных и платных
   (платная — заплатила в эти 7 суток).

Наружу только агрегаты.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import PaymentStatus
from app.services import free_guard
from app.services.cohort_analytics import (
    WINDOW,
    Person,
    Share,
    hidden,
    load,
    matured_share,
    wilson,
    window_push_share,
)

FIRST_VALUE: Final = timedelta(hours=24)
#: Дни 0–2.
ACTIVATION_LAST_DAY: Final = 2
HABIT_DAYS: Final = frozenset(range(1, 8))
HABIT_MIN: Final = 3
PAID_BY: Final = (14, 30)
SPEND_SPAN: Final = timedelta(days=7)
LIMIT_SPAN_DAYS: Final = 7
LIMIT_PARTS: Final = ("stylist", "look", "tryon")
STOP_DAYS: Final = 14

_VALUE_SQL: Final = (
    "SELECT v.uid, min(v.at) FROM ("
    "SELECT user_id AS uid, created_at AS at FROM looks WHERE tryon_result_key IS NOT NULL "
    "UNION ALL SELECT user_id, created_at FROM stylist_messages "
    "WHERE author_kind = 'nit' AND status = 'done' "
    "UNION ALL SELECT user_id, created_at FROM mood_builds WHERE status = 'done'"
    ") AS v WHERE v.uid = ANY(:ids) GROUP BY v.uid"
)


@dataclass
class _Extra:
    value_at: datetime | None = None
    ask_days: set[int] = field(default_factory=set)
    #: (момент, рубли за вычетом возврата) успешных платежей.
    payments: list[tuple[datetime, float]] = field(default_factory=list)
    #: Часть → момент первого упора.
    hits: dict[str, datetime] = field(default_factory=dict)
    spend_rub: float = 0.0


@dataclass(frozen=True)
class ExperimentRow:
    cohort: date
    segment: str
    value: str
    n: int
    first_value: Share | None
    activated: Share | None
    d1: Share | None
    d7: Share | None
    window: Share | None
    window_push: Share | None
    habit: Share | None
    #: Из упёршихся (любая часть), у кого 7 дней после упора прошли. `None` — таких нет или
    #: события без человека (ключ привязки не задан).
    limit_back: Share | None
    limit_paid: Share | None
    paid_14: Share | None
    paid_30: Share | None
    #: Рубли на человека за первые 7 суток; `None` — не созрело или в группе никого.
    spend_free_rub: float | None
    spend_paid_rub: float | None
    revenue_rub: float | None
    free_n: int
    paid_n: int
    #: Срез меньше `MIN_CELL`: числа скрыты (security 17.11, M-1).
    hidden: bool = False


@dataclass(frozen=True)
class LimitPartRow:
    part: str
    #: Упёршихся (по серверному `limit_hit`, с человеком).
    hit: int
    back: Share | None
    paid: Share | None
    #: Клиентские события шторки за то же окно, без человека: свой знаменатель.
    shown: int
    wait: int
    open_now: int
    close: int


@dataclass(frozen=True)
class Experiment:
    rows: list[ExperimentRow]
    limits: list[LimitPartRow]
    stop_days: list[free_guard.DaySpend]
    stop_rub: float
    #: Ключ привязки событий к человеку задан: без него лимит и «с пуша» не считаются.
    actor_bound: bool


#: Поля строки, которые прячет малый срез.
_SHARE_FIELDS: Final = (
    "first_value",
    "activated",
    "d1",
    "d7",
    "window",
    "window_push",
    "habit",
    "limit_back",
    "limit_paid",
    "paid_14",
    "paid_30",
    "spend_free_rub",
    "spend_paid_rub",
    "revenue_rub",
)


def _paid_by(p: Person, x: _Extra, last_day: int) -> bool:
    return any(p.day_of(at) <= last_day for at, _ in x.payments)


def _paid_in(x: _Extra, start: datetime, span: timedelta) -> bool:
    return any(start < at <= start + span for at, _ in x.payments)


def _hit_matured(p: Person, at: datetime) -> bool:
    return p.lived(p.day_of(at) + LIMIT_SPAN_DAYS)


def _limit_shares(
    members: list[tuple[Person, _Extra, datetime]],
) -> tuple[Share | None, Share | None]:
    ripe = [(p, x, at) for p, x, at in members if _hit_matured(p, at)]
    if not ripe:
        return None, None
    back = sum(1 for p, _x, at in ripe if p.day_of(at) + 1 in p.days)
    paid = sum(1 for _p, x, at in ripe if _paid_in(x, at, timedelta(days=LIMIT_SPAN_DAYS)))
    return wilson(back, len(ripe)), wilson(paid, len(ripe))


def _avg(total: float, n: int) -> float | None:
    return round(total / n, 2) if n else None


def _row(
    key: tuple[date, str, str], members: list[Person], extra: dict[int, _Extra], bound: bool
) -> ExperimentRow:
    cohort, segment, value = key
    if hidden(segment, members):
        blank = dict.fromkeys(_SHARE_FIELDS)
        return ExperimentRow(
            cohort=cohort,
            segment=segment,
            value=value,
            n=len(members),
            **blank,
            free_n=0,
            paid_n=0,
            hidden=True,
        )
    pairs = [(p, extra[p.uid]) for p in members]
    now_ok = all(p.lived(0) for p in members)  # сутки с регистрации прошли у всех

    first_value = None
    if now_ok:
        first_value = wilson(
            sum(1 for p, x in pairs if x.value_at and x.value_at - p.created <= FIRST_VALUE),
            len(members),
        )
    activated = None
    if all(p.lived(ACTIVATION_LAST_DAY) for p in members):
        activated = wilson(
            sum(1 for _p, x in pairs if x.ask_days & set(range(ACTIVATION_LAST_DAY + 1))),
            len(members),
        )
    habit = None
    if all(p.lived(max(HABIT_DAYS)) for p in members):
        habit = wilson(
            sum(1 for p in members if len(p.days & HABIT_DAYS) >= HABIT_MIN), len(members)
        )
    paid = [
        wilson(sum(1 for p, x in pairs if _paid_by(p, x, d)), len(members))
        if all(p.lived(d) for p in members)
        else None
        for d in PAID_BY
    ]
    hitters = [(p, x, min(x.hits.values())) for p, x in pairs if x.hits]
    limit_back, limit_paid = _limit_shares(hitters)

    spend_free = spend_paid = revenue = None
    free_n = paid_n = 0
    if all(p.lived(SPEND_SPAN.days - 1) for p in members):
        free_total = paid_total = rev_total = 0.0
        for p, x in pairs:
            early = [rub for at, rub in x.payments if at - p.created <= SPEND_SPAN]
            rev_total += sum(early)
            if early:
                paid_n += 1
                paid_total += x.spend_rub
            else:
                free_n += 1
                free_total += x.spend_rub
        spend_free, spend_paid = _avg(free_total, free_n), _avg(paid_total, paid_n)
        revenue = _avg(rev_total, len(members))

    window = matured_share(members, max(WINDOW), set(WINDOW))
    return ExperimentRow(
        cohort=cohort,
        segment=segment,
        value=value,
        n=len(members),
        first_value=first_value,
        activated=activated,
        d1=matured_share(members, 1, {1}),
        d7=matured_share(members, 7, {7}),
        window=window,
        window_push=window_push_share(members) if window is not None and bound else None,
        habit=habit,
        limit_back=limit_back,
        limit_paid=limit_paid,
        paid_14=paid[0],
        paid_30=paid[1],
        spend_free_rub=spend_free,
        spend_paid_rub=spend_paid,
        revenue_rub=revenue,
        free_n=free_n,
        paid_n=paid_n,
    )


async def report(
    session: AsyncSession,
    settings: Settings,
    usd_rub: float,
    *,
    weeks: int,
    now: datetime | None = None,
) -> Experiment:
    now = now or datetime.now(UTC)
    data = await load(session, weeks=weeks, now=now)
    people = data.people
    extra: dict[int, _Extra] = {uid: _Extra() for uid in people}
    params = {"ids": list(people), "since": data.since}

    if people:
        for uid, at in await session.execute(text(_VALUE_SQL), params):
            extra[uid].value_at = at
        asks = await session.execute(
            text(
                "SELECT DISTINCT user_id, date_trunc('hour', created_at) FROM stylist_messages "
                "WHERE author_kind = 'user' AND coalesce(payload->>'auto', '') = '' "
                "AND user_id = ANY(:ids) AND created_at >= :since"
            ),
            params,
        )
        for uid, at in asks:
            extra[uid].ask_days.add(people[uid].day_of(at))
        pays = await session.execute(
            text(
                "SELECT user_id, created_at, amount_rub - refunded_kop / 100.0 FROM payments "
                f"WHERE status::text = '{PaymentStatus.SUCCEEDED.value}' "
                "AND user_id = ANY(:ids) AND created_at >= :since"
            ),
            params,
        )
        for uid, at, rub in pays:
            extra[uid].payments.append((at, float(rub)))
        # Цена строки — как в расходе периода (`access.period_spend`): факт `cost_usd_micro`, у
        # вызовов fashn без него — кредиты по прайсу.
        spend = await session.execute(
            text(
                "SELECT f.user_id, sum(coalesce(f.cost_usd_micro, "
                "f.credits::bigint * CAST(:credit_micro AS bigint))) FROM feature_usage f "
                "JOIN users u ON u.id = f.user_id WHERE f.user_id = ANY(:ids) "
                "AND f.created_at >= u.created_at AND f.created_at < u.created_at + :span "
                "AND (f.cost_usd_micro > 0 OR f.credits > 0) GROUP BY f.user_id"
            ),
            {
                **params,
                "credit_micro": round(settings.cost_fashn_credit_usd * 1_000_000),
                "span": SPEND_SPAN,
            },
        )
        for uid, micro in spend:
            extra[uid].spend_rub = int(micro or 0) / 1_000_000 * usd_rub
        if data.by_actor:
            hits = await session.execute(
                text(
                    "SELECT actor_id, props->>'part', min(created_at) FROM analytics_events "
                    "WHERE event_type = 'limit_hit' AND actor_id = ANY(:actors) "
                    "AND created_at >= :since GROUP BY 1, 2"
                ),
                {"actors": list(data.by_actor), "since": data.since},
            )
            for actor, part, at in hits:
                extra[data.by_actor[actor]].hits[part] = at

    bound = bool(data.by_actor)
    rows = [_row(key, members, extra, bound) for key, members in data.groups()]

    choices: dict[tuple[str, str], int] = defaultdict(int)
    for event, part, choice, n in await session.execute(
        text(
            "SELECT event_type, props->>'part', coalesce(props->>'choice', ''), count(*) "
            "FROM analytics_events WHERE event_type IN "
            "('client:limit_shown', 'client:limit_choice') AND created_at >= :since "
            "GROUP BY 1, 2, 3"
        ),
        {"since": data.since},
    ):
        choices[(part, choice if event == "client:limit_choice" else "shown")] += int(n)
    limits = []
    for part in LIMIT_PARTS:
        hitters = [(people[uid], x, x.hits[part]) for uid, x in extra.items() if part in x.hits]
        back, paid = _limit_shares(hitters)
        limits.append(
            LimitPartRow(
                part=part,
                hit=len(hitters),
                back=back,
                paid=paid,
                shown=choices[(part, "shown")],
                wait=choices[(part, "wait")],
                open_now=choices[(part, "open_now")],
                close=choices[(part, "close")],
            )
        )

    today = free_guard.msk_day(now)
    stop_days = [
        await free_guard.day_spend(session, settings, usd_rub, today - timedelta(days=d))
        for d in range(1, STOP_DAYS + 1)
    ]
    return Experiment(
        rows=rows,
        limits=limits,
        stop_days=stop_days,
        stop_rub=free_guard.STOP_RUB_PER_ACTIVE,
        actor_bound=bound,
    )
