# ruff: noqa: S608 — SQL собирается из констант `activity` (источники действий, правило «кого
# считаем»); значения извне идут только параметрами.
"""Возврат по действию и платящие по источнику (SPEC-0-1, 1.2 и 1.3; D-191).

Два вопроса эксперимента, на которые раньше не отвечала ни одна ручка CRM: вернулась ли на 7-й
день (и сама или с пуша) и кто заплатил, откуда пришёл и с какого повода.

Правила:
- люди — `activity.counted_where` (без команды, модераторов, учёток CRM и демо-аккаунта);
- «вернулась» = действие из `activity.ACTIONS` в этот день, а не открытие приложения;
- день — МЕСТНЫЙ день человека (город профиля, без города Москва), когорта — неделя регистрации
  по Москве, с понедельника;
- день N показывается только у созревшей когорты: у последнего пришедшего в неё день N уже
  закончился. Несозревшее — `None`, а не заниженная доля;
- каждая доля идёт с «k из n» и 95 % интервалом Уилсона; срез меньше `SMALL_N` помечается;
- наружу только агрегаты: ни id, ни `actor_id`.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics_event import AnalyticsEvent
from app.models.enums import PaymentStatus
from app.services import activity, analytics, geo

MSK = ZoneInfo(activity.TZ)
#: Срез меньше этого — «мало»: долю читать нельзя, только «k из n».
SMALL_N = 50
#: Срез по источнику или платформе меньше этого — числа скрыты, видно только «сколько людей»: по
#: дате регистрации и источнику модератор узнаёт человека в карточке, а путь человека по D-183
#: доступен только супер-админу (security 17.11, M-1).
MIN_CELL = 5
WEEKS_MAX = 26
#: Окно вокруг 7-го дня: люди возвращаются не ровно через неделю.
WINDOW = (6, 7, 8)
_Z = 1.96


@dataclass(frozen=True)
class Share:
    k: int
    n: int
    #: Границы 95 % интервала Уилсона, доли 0..1.
    low: float
    high: float
    small: bool


def wilson(k: int, n: int) -> Share:
    if n <= 0:
        return Share(0, 0, 0.0, 0.0, True)
    p = k / n
    denom = 1 + _Z**2 / n
    centre = (p + _Z**2 / (2 * n)) / denom
    half = _Z * math.sqrt(p * (1 - p) / n + _Z**2 / (4 * n**2)) / denom
    return Share(k, n, max(0.0, centre - half), min(1.0, centre + half), n < SMALL_N)


@dataclass(frozen=True)
class RetentionRow:
    #: Понедельник недели регистрации (Москва).
    cohort: date
    #: `all` | `source` | `platform`.
    segment: str
    value: str
    n: int
    d1: Share | None
    d7: Share | None
    #: Вернулась в любой из дней 6–8.
    window: Share | None
    #: Из вернувшихся в окне 6–8: в день возврата до этого открыла пуш. `None` — привязки
    #: событий к человеку нет (ключ не задан) или когорта не созрела.
    window_push: Share | None
    #: Срез меньше `MIN_CELL`: доли скрыты.
    hidden: bool = False


@dataclass
class Person:
    uid: int
    created: datetime
    city: str | None
    reg: date
    today: date
    source: str
    platform: str
    #: Местные дни с действием, номером от дня регистрации (0 — день регистрации).
    days: set[int] = field(default_factory=set)
    push_days: set[int] = field(default_factory=set)

    def day_of(self, at: datetime) -> int:
        """Номер местного дня момента `at` от дня регистрации."""
        return (geo.local_day(self.city, at) - self.reg).days

    def lived(self, n_day: int) -> bool:
        """День `n_day` у неё уже закончился."""
        return (self.today - self.reg).days > n_day


@dataclass
class Cohorts:
    since: datetime
    people: dict[int, Person]
    #: `actor_id` → человек; пусто, если ключ привязки событий не задан.
    by_actor: dict[str, int]

    def groups(self) -> list[tuple[tuple[date, str, str], list[Person]]]:
        """Когорта (неделя регистрации) × разрез: все, источник, платформа."""
        out: dict[tuple[date, str, str], list[Person]] = defaultdict(list)
        for p in self.people.values():
            cohort = week_start(p.reg)
            for segment, value in (("all", "all"), ("source", p.source), ("platform", p.platform)):
                out[(cohort, segment, value)].append(p)
        return sorted(out.items())


def hidden(segment: str, members: list[Person]) -> bool:
    """Срез по источнику или платформе слишком мал, чтобы показывать доли."""
    return segment != "all" and len(members) < MIN_CELL


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def matured_share(members: list[Person], n_day: int, hit: set[int]) -> Share | None:
    """Доля с действием в днях `hit`; созрела, когда день `n_day` закончился у каждого, включая
    пришедшую последней."""
    if not all(m.lived(n_day) for m in members):
        return None
    return wilson(sum(1 for m in members if m.days & hit), len(members))


async def load(session: AsyncSession, *, weeks: int, now: datetime) -> Cohorts:
    """Люди когорт за `weeks` недель с их днями действий и днями открытого пуша."""
    weeks = max(1, min(weeks, WEEKS_MAX))
    first = week_start(now.astimezone(MSK).date()) - timedelta(weeks=weeks - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=MSK)

    users = (
        await session.execute(
            text(
                "SELECT u.id, u.created_at, u.city, u.acq_source, u.last_platform FROM users u "
                f"WHERE {activity.counted_where()} AND u.created_at >= :since"
            ),
            {"since": since},
        )
    ).all()
    people = {
        uid: Person(
            uid=uid,
            created=created,
            city=city,
            reg=geo.local_day(city, created),
            today=geo.local_day(city, now),
            source=source or "organic",
            platform=platform or "unknown",
        )
        for uid, created, city, source, platform in users
    }
    if not people:
        return Cohorts(since, {}, {})

    # Действия свёрнуты до часа: пояса городов РФ целые, местный день из часа считается точно,
    # а строк на человека в день не больше 24 (пропусков ленты бывают сотни).
    acts = await session.execute(
        text(
            "SELECT DISTINCT r.uid, date_trunc('hour', r.at) AS at "
            f"FROM ({activity.raw_union_sql(since=':since')}) AS r WHERE r.uid = ANY(:ids)"
        ),
        {"since": since, "ids": list(people)},
    )
    for uid, at in acts:
        p = people[uid]
        p.days.add(p.day_of(at))

    by_actor = {a: uid for uid in people if (a := analytics.actor_id_for(uid)) is not None}
    if by_actor:
        pushes = await session.execute(
            select(AnalyticsEvent.actor_id, AnalyticsEvent.created_at).where(
                AnalyticsEvent.event_type == "client:push_opened",
                AnalyticsEvent.actor_id.in_(list(by_actor)),
                AnalyticsEvent.created_at >= since,
            )
        )
        for actor, at in pushes:
            p = people[by_actor[actor]]
            p.push_days.add(p.day_of(at))
    return Cohorts(since, people, by_actor)


def window_push_share(members: list[Person]) -> Share:
    """Из вернувшихся в окне 6–8: в день возврата до этого открыла пуш."""
    back = [m for m in members if m.days & set(WINDOW)]
    return wilson(sum(1 for m in back if m.days & m.push_days & set(WINDOW)), len(back))


async def retention(
    session: AsyncSession, *, weeks: int, now: datetime | None = None
) -> list[RetentionRow]:
    now = now or datetime.now(UTC)
    data = await load(session, weeks=weeks, now=now)
    rows: list[RetentionRow] = []
    for (cohort, segment, value), members in data.groups():
        if hidden(segment, members):
            rows.append(
                RetentionRow(cohort, segment, value, len(members), None, None, None, None, True)
            )
            continue
        window = matured_share(members, max(WINDOW), set(WINDOW))
        rows.append(
            RetentionRow(
                cohort=cohort,
                segment=segment,
                value=value,
                n=len(members),
                d1=matured_share(members, 1, {1}),
                d7=matured_share(members, 7, {7}),
                window=window,
                window_push=window_push_share(members)
                if window is not None and data.by_actor
                else None,
            )
        )
    return rows


@dataclass(frozen=True)
class PayerRow:
    source: str
    campaign: str
    #: Повод оплаты (`payments.trigger`); платёж без повода — `unknown`.
    trigger: str
    payers: int
    payments: int
    #: Целые рубли, за вычетом возвратов.
    revenue_rub: int


@dataclass(frozen=True)
class PayerSourceRow:
    source: str
    #: Заплатившие за окно из людей этого источника, живых на конец окна.
    share: Share
    revenue_rub: int


@dataclass(frozen=True)
class Payers:
    rows: list[PayerRow]
    sources: list[PayerSourceRow]


async def payers(session: AsyncSession, *, days: int) -> Payers:
    """Платящие и выручка за `days` московских дней: по источнику, кампании и поводу оплаты."""
    since = activity.day_start_sql(max(1, days) - 1)
    paid = f"p.status::text = '{PaymentStatus.SUCCEEDED.value}' AND p.created_at >= {since}"
    net = "sum(p.amount_rub) - sum(p.refunded_kop) / 100"
    rows = (
        await session.execute(
            text(
                "SELECT coalesce(u.acq_source, 'organic'), coalesce(u.acq_campaign, ''), "
                "coalesce(p.trigger, 'unknown'), count(DISTINCT p.user_id), count(*), "
                f"{net} FROM payments p JOIN users u ON u.id = p.user_id "
                f"WHERE {paid} AND {activity.counted_where()} "
                "GROUP BY 1, 2, 3 ORDER BY 6 DESC, 1, 2, 3"
            )
        )
    ).all()
    by_source = (
        await session.execute(
            text(
                "SELECT coalesce(u.acq_source, 'organic'), count(*), count(*) FILTER "
                f"(WHERE EXISTS (SELECT 1 FROM payments p WHERE p.user_id = u.id AND {paid})) "
                f"FROM users u WHERE {activity.counted_where()} AND u.deleted_at IS NULL "
                "GROUP BY 1 ORDER BY 3 DESC, 2 DESC, 1"
            )
        )
    ).all()
    revenue: dict[str, int] = defaultdict(int)
    for s, _c, _t, _k, _m, rub in rows:
        revenue[s] += int(rub)
    return Payers(
        rows=[PayerRow(s, c, t, int(k), int(m), int(rub)) for s, c, t, k, m, rub in rows],
        sources=[PayerSourceRow(s, wilson(int(k), int(n)), revenue[s]) for s, n, k in by_source],
    )
