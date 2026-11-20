"""Доступ на 30 дней: Basic и Pro без рекуррента (SWAP 2.0, волна 6, `24-wave6-spec.md` шаги 1, 5).

Касса остаётся на НПД (решение владельца 23.10): период — ещё один продукт кассы D-55, оплата за
30 дней, без карты на файле и без автосписания. Тариф человека — период из `access_periods`, в
который попадает `now` (security H-2): ни статусов, ни кронов, срок кончился — тариф `free` сам.

Правила выдачи (1.5) живут здесь одним местом, касса только зовёт `grant_for_payment` под своим
локом пользователя в транзакции зачисления:

1. ничего не оплачено — период с момента оплаты;
2. тот же тариф или Basic при живом Pro — стык с концом последнего периода, ничего не сгорает;
3. Pro при живом Basic — переход: Basic (и текущий, и оплаченный вперёд) пересчитывается в дни
   Pro по цене, доплаты «по дням» нет;
4. вперёд — не больше одного срока (решение 23.10); переход на Pro этим правилом не закрыт;
5. удалённому аккаунту период не выдаётся.

Цены, сроки и потолки — константы (решение 23.10 «в env только окружение»);
`scripts/check_prices.py` сверяет `PERIOD_PRODUCTS` с офертой.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import BigInteger, cast, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import PaymentStatus, WardrobeSourceType
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas import billing as billing_schemas
from app.services import consent_gate

AccessPlan = Literal["basic", "pro"]

#: Каталог периодов (1.2). Ключ — `Payment.product_key`, цена — снимок в `Payment.amount_rub`.
PERIOD_PRODUCTS: Final[dict[str, dict[str, int | str]]] = {
    "basic_30": {"plan": "basic", "days": 30, "price_rub": 399},
    "pro_30": {"plan": "pro", "days": 30, "price_rub": 699},
}
PLAN_PRICE_RUB: Final[dict[str, int]] = {"basic": 399, "pro": 699}
#: Что входит — реальными числами из `entitlements.LIMITS` (3.1; legal: «без потолка» не пишем).
#: Одни и те же строки на экране оплаты, на сайте, в боте и в оферте; тест сверяет числа с LIMITS.
PLAN_INCLUDES: Final[dict[str, tuple[str, ...]]] = {
    # Коротко, по пункту в строку, число первым (владелец 23.10: «слишком длинно»).
    # Владелец 26.10: видео недели — только у Pro (у Basic одно видео входа, оно бесплатное у всех);
    # «Примерка целого образа» и «первыми в очереди» сняты — их нет в коде.
    # SPEC-2, шаг 7 (оферта 2.2): образ одним запросом стоит одну единицу объёма — «до» числа
    # единиц; строка про Шкаф по юр-гейту 16.11 (без «без потолка», с оговоркой о лимите).
    # Только литералы: `scripts/check_prices.py` читает словарь через `ast.literal_eval`.
    "basic": (
        "До 20 новых образов на твоём фото",
        "4 примерки",
        "15 ответов Нити в день",
        "2 раза по три мудборда за 30 дней",
        "Шкаф без ограничения числа вещей (с суточным лимитом добавления)",
    ),
    "pro": (
        "До 32 новых образов на твоём фото",
        "10 примерок",
        "До 60 ответов Нити в день",
        "Видео образа недели по субботам",
        "2 раза по три мудборда в неделю",
        "Шкаф без ограничения числа вещей (с суточным лимитом добавления)",
    ),
}
#: Поводы, по которым бот присылает тарифы (2.4). Список один, в `schemas/billing.py`.
OFFER_TRIGGERS: Final = billing_schemas.OFFER_TRIGGERS
#: Своих вещей («Мои») на бесплатном тарифе (владелец 04.11, D-189). Сердечки и вещи внутри образов
#: не считаются; у кого больше, ничего не удаляем, только нельзя добавить.
FREE_OWN_ITEMS_MAX: Final = 5
PERIOD: Final = timedelta(days=30)
#: Сколько сроков можно оплатить вперёд, кроме текущего (решение 23.10).
AHEAD_MAX: Final = 1
#: «Скоро конец»: плашка в приложении и напоминание за 3 дня (2.6).
ENDING_SOON: Final = timedelta(days=3)
#: Короткий адрес оферты в сообщениях бота и на сайте (редирект `/oferta` на лендинге).
OFERTA_URL: Final = "swapswap.ru/oferta"
MSK: Final = ZoneInfo("Europe/Moscow")

_MONTHS_GEN: Final = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


class AccessDisabled(AppError):
    def __init__(self) -> None:
        super().__init__("access_disabled", "Доступ на 30 дней сейчас не продаётся.", 503)


class AccessPaidAhead(AppError):
    """409 при создании платежа: следующий срок уже оплачен (горизонт 1.5, п. 4)."""

    def __init__(self, until: datetime) -> None:
        super().__init__(
            "access_paid_ahead",
            f"Уже оплачено до {day_month(until)}. Следующий срок можно оплатить позже.",
            409,
            details={"until": until.isoformat()},
        )


def is_period(product_key: str) -> bool:
    return product_key in PERIOD_PRODUCTS


def plan_of_product(product_key: str) -> AccessPlan:
    return "pro" if PERIOD_PRODUCTS[product_key]["plan"] == "pro" else "basic"


def plan_name(plan: str) -> str:
    return "Pro" if plan == "pro" else "Basic"


def catalog_out(s: Settings) -> list[dict[str, Any]]:
    """Периоды для `/billing/config` и публичного каталога; при выключенном флаге — пусто."""
    if not s.access_periods_enabled:
        return []
    return [
        {
            "key": key,
            "plan": p["plan"],
            "days": p["days"],
            "price_rub": p["price_rub"],
            "includes": list(PLAN_INCLUDES[str(p["plan"])]),
        }
        for key, p in PERIOD_PRODUCTS.items()
    ]


def day_month(dt: datetime) -> str:
    """«12 ноября» по Москве: так дата выглядит в боте, тостах и на сайте."""
    local = dt.astimezone(MSK)
    return f"{local.day} {_MONTHS_GEN[local.month - 1]}"


def budget_key(period: AccessPeriod) -> str:
    """Ключ бюджета — id периода (security M-4): новый период — новый бюджет, и только он."""
    return f"p{period.id}"


def _now() -> datetime:
    return datetime.now(UTC)


# ── чтение ───────────────────────────────────────────────────────────────────────────────────


async def live(
    session: AsyncSession, user_id: int, now: datetime | None = None
) -> AccessPeriod | None:
    """Период, в который попадает `now`. Пересечений нет по построению (стык и обрезка при
    переходе), но на всякий случай берётся самый поздний по началу."""
    now = now or _now()
    period: AccessPeriod | None = await session.scalar(
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.starts_at <= now,
            AccessPeriod.ends_at > now,
            AccessPeriod.revoked_at.is_(None),
        )
        .order_by(AccessPeriod.starts_at.desc(), AccessPeriod.id.desc())
        .limit(1)
    )
    return period


async def upcoming(
    session: AsyncSession, user_id: int, now: datetime | None = None
) -> list[AccessPeriod]:
    """Оплаченные вперёд: ещё не начались и не отозваны (оплата заранее тарифа не даёт)."""
    now = now or _now()
    rows = await session.scalars(
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.starts_at > now,
            AccessPeriod.revoked_at.is_(None),
        )
        .order_by(AccessPeriod.starts_at)
    )
    return list(rows.all())


async def paid_ever(session: AsyncSession, user_id: int) -> bool:
    """Платила хоть раз: разовые бесплатные счётчики после этого не возвращаются (1.4, PM M9)."""
    found = await session.scalar(
        select(AccessPeriod.id).where(AccessPeriod.user_id == user_id).limit(1)
    )
    return found is not None


#: Сколько стена молчит после создания платежа-периода (2.2, ux): только что оплатившая не должна
#: видеть «оплати», пока вебхук в пути.
PENDING_WALL_QUIET: Final = timedelta(minutes=30)


async def period_payment_pending(session: AsyncSession, user_id: int, now: datetime) -> bool:
    """Платёж за период создан недавно и ещё не зачислен. Смотрят оба места, где решается стена:
    `features.wall` и `/today` (стену рисует он, а не DTO)."""
    found = await session.scalar(
        select(Payment.id)
        .where(
            Payment.user_id == user_id,
            Payment.product_key.in_(tuple(PERIOD_PRODUCTS)),
            Payment.status == PaymentStatus.PENDING,
            Payment.created_at > now - PENDING_WALL_QUIET,
        )
        .limit(1)
    )
    return found is not None


@dataclass(frozen=True)
class AccessView:
    """Состояние доступа без денег — для `features`, профиля, бота и сайта (2.2)."""

    plan: Literal["free", "basic", "pro"]
    ends_at: datetime | None
    next_plan: AccessPlan | None
    next_starts_at: datetime | None
    next_ends_at: datetime | None
    ends_soon: bool
    can_buy_ahead: bool
    #: Срок кончился за последние сутки и нового нет — строка «Доступ Basic закончился» (E1).
    ended_plan: AccessPlan | None = None


#: Сколько после конца срока «Сегодня» говорит, что доступ закончился (E1, первое утро).
ENDED_NOTICE: Final = timedelta(days=1)


def _can_buy(cur: AccessPeriod | None, ahead: list[AccessPeriod], product_key: str) -> bool:
    if plan_of_product(product_key) == "pro" and cur is not None and cur.plan == "basic":
        return True  # переход на Pro пересчитывает очередь, а не встаёт в неё
    return len(ahead) < AHEAD_MAX


async def view(session: AsyncSession, user_id: int, now: datetime | None = None) -> AccessView:
    now = now or _now()
    cur = await live(session, user_id, now)
    ahead = await upcoming(session, user_id, now)
    nxt = ahead[0] if ahead else None
    plan: Literal["free", "basic", "pro"] = "free"
    ended_plan: AccessPlan | None = None
    if cur is not None:
        plan = "pro" if cur.plan == "pro" else "basic"
    elif nxt is None:
        last = await session.scalar(
            select(AccessPeriod)
            .where(
                AccessPeriod.user_id == user_id,
                AccessPeriod.revoked_at.is_(None),
                AccessPeriod.converted_into_id.is_(None),
                AccessPeriod.ends_at <= now,
                AccessPeriod.ends_at > now - ENDED_NOTICE,
            )
            .order_by(AccessPeriod.ends_at.desc())
            .limit(1)
        )
        ended_plan = _plan(last.plan) if last is not None else None
    return AccessView(
        plan=plan,
        ends_at=cur.ends_at if cur else None,
        next_plan=("pro" if nxt.plan == "pro" else "basic") if nxt else None,
        next_starts_at=nxt.starts_at if nxt else None,
        next_ends_at=nxt.ends_at if nxt else None,
        ends_soon=cur is not None and nxt is None and cur.ends_at - now <= ENDING_SOON,
        can_buy_ahead=len(ahead) < AHEAD_MAX,
        ended_plan=ended_plan,
    )


def selling(s: Settings) -> bool:
    """Доступ сейчас продаётся: флаг и касса. Без цен — годится и для iOS (`features.access_on`)."""
    return bool(s.access_periods_enabled and s.billing_enabled and s.yookassa_shop_id)


async def wardrobe_full(session: AsyncSession, s: Settings, user: User) -> bool:
    """Шкаф заполнен: бесплатный тариф и уже `FREE_OWN_ITEMS_MAX` своих вещей. Когда доступ не
    продаётся (касса выключена, демо-логин сторов), вести некуда, и лимита нет: иначе тупик."""
    if not selling(s) or consent_gate.is_demo_2_0(user):
        return False
    if await live(session, user.id) is not None:
        return False
    own = await session.scalar(
        select(func.count())
        .select_from(WardrobeItem)
        .where(WardrobeItem.user_id == user.id, WardrobeItem.source_type == WardrobeSourceType.OWN)
    )
    return int(own or 0) >= FREE_OWN_ITEMS_MAX


async def ensure_wardrobe_room(session: AsyncSession, s: Settings, user: User) -> None:
    """402 `wardrobe_limit`, клиент открывает экран доступа. Зовётся ДО заливки фото и платной
    работы. Без лока: партия фото идёт по одному, а лишняя вещь от параллельных запросов дешевле,
    чем держать лок пользователя на время заливки."""
    if await wardrobe_full(session, s, user):
        raise AppError("wardrobe_limit", "Больше вещей в Шкафу с Basic или Pro.", 402)


async def ensure_can_buy(
    session: AsyncSession, user_id: int, product_key: str, now: datetime | None = None
) -> None:
    """Горизонт при создании платежа (1.5, п. 4): сверх одного срока вперёд — 409."""
    now = now or _now()
    cur = await live(session, user_id, now)
    ahead = await upcoming(session, user_id, now)
    if not _can_buy(cur, ahead, product_key):
        raise AccessPaidAhead(ahead[-1].ends_at)


async def offer_keys(
    session: AsyncSession, user_id: int, trigger: str, now: datetime | None = None
) -> list[str]:
    """Какие периоды предложить по поводу (таблица 2.4); пакеты примерок добавляет бот."""
    now = now or _now()
    cur = await live(session, user_id, now)
    ahead = await upcoming(session, user_id, now)
    plan = cur.plan if cur else "free"
    if trigger in ("video", "tryon_out", "mood", "stylist", "wardrobe"):
        wanted = {"free": ["basic_30", "pro_30"], "basic": ["pro_30"], "pro": []}[plan]
    else:  # wall, ending, profile
        wanted = {
            "free": ["basic_30", "pro_30"],
            "basic": ["basic_30", "pro_30"],
            "pro": ["pro_30"],
        }[plan]
    return [k for k in wanted if _can_buy(cur, ahead, k)]


# ── выдача (под локом кассы, в транзакции зачисления) ────────────────────────────────────────


@dataclass(frozen=True)
class Granted:
    user_id: int
    period_id: int
    plan: AccessPlan
    starts_at: datetime
    ends_at: datetime
    stacked: bool
    upgrade: bool


@dataclass(frozen=True)
class Refused:
    """Деньги пришли, период не выдан: оператору — возврат в кабинете ЮKassa."""

    user_id: int
    payment_id: str
    reason: Literal["deleted", "paid_ahead"]


@dataclass(frozen=True)
class Revoked:
    user_id: int
    period_id: int
    plan: AccessPlan


def _round_hour(delta: timedelta) -> timedelta:
    hours = round(delta.total_seconds() / 3600)
    return timedelta(hours=max(0, hours))


def _plan(value: str) -> AccessPlan:
    return "pro" if value == "pro" else "basic"


async def grant_for_payment(
    session: AsyncSession, payment: Payment, now: datetime | None = None
) -> Granted | Refused | None:
    """Выдать период по успешному платежу. Вызывать под `billing_service._lock` пользователя и
    `FOR UPDATE` платежа, в той же транзакции, что `SUCCEEDED` (security H-1). Повтор — `None`.

    `now` — момент оплаты (`captured_at`): с него начинается срок, если стыковать не с чем. Очередь
    (живой срок, оплаченные вперёд, переход на Pro) — на момент зачисления (tester волны 6, F3):
    вебхуки двух оплат приходят не в том порядке, в каком платили, и ранняя оплата увидела бы
    позднюю «вперёд» и получила бы отказ горизонта за законный срок."""
    paid_at = now or _now()
    now = max(paid_at, _now())
    if await session.scalar(select(AccessPeriod.id).where(AccessPeriod.payment_id == payment.id)):
        return None
    user = await session.get(User, payment.user_id)
    if user is None or user.deleted_at is not None:
        return Refused(payment.user_id, payment.id, "deleted")
    plan = plan_of_product(payment.product_key)
    cur = await live(session, user.id, now)
    ahead = await upcoming(session, user.id, now)

    if plan == "pro" and cur is not None and cur.plan == "basic":
        period = AccessPeriod(
            user_id=user.id,
            payment_id=payment.id,
            plan="pro",
            starts_at=now,
            ends_at=now + PERIOD,
            source="upgrade",
        )
        session.add(period)
        await session.flush()  # нужен id для `converted_into_id`
        left = cur.ends_at - now
        cur.ends_at_original = cur.ends_at
        cur.ends_at = now
        cur.converted_into_id = period.id
        for future in ahead:
            if future.plan != "basic":
                continue  # Pro вперёд при живом Basic не бывает: такой Pro и есть переход
            left += future.ends_at - future.starts_at
            future.revoked_at = now
            future.revoke_reason = "converted"
            future.converted_into_id = period.id
        extra = left * PLAN_PRICE_RUB["basic"] / PLAN_PRICE_RUB["pro"]
        period.ends_at = now + PERIOD + _round_hour(extra)
        await session.flush()
        return Granted(user.id, period.id, "pro", now, period.ends_at, False, True)

    if len(ahead) >= AHEAD_MAX:
        return Refused(user.id, payment.id, "paid_ahead")
    # Стык и с тем, что закончилось между оплатой и зачислением: оплаченное время не перекрывается.
    ended_since = await session.scalars(
        select(AccessPeriod.ends_at).where(
            AccessPeriod.user_id == user.id,
            AccessPeriod.revoked_at.is_(None),
            AccessPeriod.ends_at > paid_at,
            AccessPeriod.ends_at <= now,
        )
    )
    ends = [p.ends_at for p in [cur, *ahead] if p is not None] + list(ended_since.all())
    start = max([paid_at, *ends])
    period = AccessPeriod(
        user_id=user.id,
        payment_id=payment.id,
        plan=plan,
        starts_at=start,
        ends_at=start + PERIOD,
        source="payment",
    )
    session.add(period)
    await session.flush()
    return Granted(user.id, period.id, plan, start, period.ends_at, start > now, False)


async def revoke_for_payment(
    session: AsyncSession, payment_id: str, now: datetime | None = None
) -> Revoked | None:
    """Возврат по платежу-периоду отзывает период (1.6). Отзыв Pro, выданного переходом,
    возвращает пересчитанный Basic: обрезанному — прежний конец, если он ещё впереди; отозванному
    будущему — жизнь, если его начало ещё впереди. Будущие сроки не сдвигаются. Повтор — `None`.

    Возврат по Basic, чьи дни ушли в Pro (security волны 6, M-A): Basic отзывается навсегда, а Pro
    теряет его долю. Иначе деньги вернулись, а дни остались в Pro, и возврат Pro потом оживил бы
    Basic, за который деньги уже вернули."""
    now = now or _now()
    period = await session.scalar(
        select(AccessPeriod).where(AccessPeriod.payment_id == payment_id).with_for_update()
    )
    if period is None:
        return None
    if period.revoked_at is not None and period.revoke_reason != "converted":
        return None
    into_pro = period.converted_into_id is not None
    if into_pro:
        await _cut_converted_share(session, period, now)
    period.revoked_at = period.revoked_at or now
    period.revoke_reason = "refund"
    if into_pro:
        # Pro живёт дальше, только короче: «Доступ закрыт» тут неправда — без уведомления.
        await session.flush()
        return None
    if period.source == "upgrade":
        converted = await session.scalars(
            select(AccessPeriod)
            .where(AccessPeriod.converted_into_id == period.id)
            .with_for_update()
        )
        for basic in converted.all():
            if basic.revoke_reason == "refund":
                continue  # деньги за этот Basic уже вернули — не оживляем
            if basic.revoke_reason == "converted":
                if basic.starts_at > now:
                    basic.revoked_at = None
                    basic.revoke_reason = None
                    basic.converted_into_id = None
            elif basic.ends_at_original is not None and basic.ends_at_original > now:
                basic.ends_at = basic.ends_at_original
                basic.ends_at_original = None
                basic.converted_into_id = None
    await session.flush()
    if period.user_id is None:
        return None
    return Revoked(period.user_id, period.id, _plan(period.plan))


def converted_span(period: AccessPeriod) -> timedelta:
    """Сколько времени Basic ушло в Pro при переходе: у обрезанного живого — от точки перехода до
    прежнего конца, у отозванного будущего — весь срок."""
    if period.converted_into_id is None:
        return timedelta(0)
    if period.ends_at_original is not None:
        return max(timedelta(0), period.ends_at_original - period.ends_at)
    return max(timedelta(0), period.ends_at - period.starts_at)


def _share(basic: AccessPeriod) -> timedelta:
    """Доля Basic в Pro по формуле перехода (время Pro)."""
    return _round_hour(converted_span(basic) * PLAN_PRICE_RUB["basic"] / PLAN_PRICE_RUB["pro"])


def _cuttable(
    basic: AccessPeriod,
    pro: AccessPeriod | None,
    now: datetime,
    reserved: timedelta = timedelta(0),
) -> timedelta:
    """Сколько из доли этого Basic ещё можно срезать с Pro (время Pro): доля по формуле перехода,
    но не больше непрожитого хвоста сверх собственных 30 дней Pro (security волны 6, остаток M-A:
    прожитые в Pro дни Basic уже не вернуть, и возврат за них — подарок). `reserved` — хвост,
    который приходится на другие невозвращённые Basic того же Pro (для расчёта в CRM)."""
    if pro is None or pro.revoked_at is not None:
        return timedelta(0)
    tail = max(timedelta(0), pro.ends_at - max(now, pro.starts_at + PERIOD) - reserved)
    return min(_share(basic), tail)


async def _cut_converted_share(session: AsyncSession, basic: AccessPeriod, now: datetime) -> None:
    """Срезать с Pro долю этого Basic — только непрожитый хвост; свои 30 дней Pro не трогаем."""
    pro = await session.get(AccessPeriod, basic.converted_into_id, with_for_update=True)
    if pro is not None:
        pro.ends_at -= _cuttable(basic, pro, now)


# ── ручной период (CRM, супер-админ) ─────────────────────────────────────────────────────────


async def grant_comp(
    session: AsyncSession,
    *,
    user_id: int,
    plan: AccessPlan,
    days: int,
    ticket: str,
    now: datetime | None = None,
) -> tuple[AccessPeriod, bool]:
    """Ручной период (5.4): стыкуется как оплата, в выручку не идёт. Идемпотентно по номеру
    обращения: повтор возвращает тот же период и `False`."""
    now = now or _now()
    existing = await session.scalar(
        select(AccessPeriod).where(
            AccessPeriod.user_id == user_id,
            AccessPeriod.source == "comp",
            AccessPeriod.ticket == ticket,
        )
    )
    if existing is not None:
        return existing, False
    cur = await live(session, user_id, now)
    ahead = await upcoming(session, user_id, now)
    start = max([now, *(p.ends_at for p in [cur, *ahead] if p is not None)])
    period = AccessPeriod(
        user_id=user_id,
        plan=plan,
        starts_at=start,
        ends_at=start + timedelta(days=days),
        source="comp",
        ticket=ticket,
    )
    session.add(period)
    await session.flush()
    return period, True


async def revoke_comp(
    session: AsyncSession, period_id: int, now: datetime | None = None
) -> AccessPeriod | None:
    """Отозвать можно только ручной период; оплаченный отзывается только возвратом."""
    now = now or _now()
    period = await session.get(AccessPeriod, period_id, with_for_update=True)
    if period is None or period.source != "comp":
        return None
    if period.revoked_at is None:
        period.revoked_at = now
        period.revoke_reason = "manual"
        await session.flush()
    return period


# ── возврат: расчёт для CRM (деньги возвращают в кабинете ЮKassa, решение 5.8) ─────────────


@dataclass(frozen=True)
class RefundQuote:
    period_id: int
    price_rub: int
    already_refunded_rub: int
    days_left: float
    paid_calls: int
    spent_rub: float
    amount_rub: int
    full: bool
    # Дни этого Basic ушли в Pro: возврат по нему срежет их с Pro (`revoke_for_payment`).
    converted_into_id: int | None = None


async def period_spend(
    session: AsyncSession, s: Settings, period: AccessPeriod, usd_rub: float
) -> tuple[int, float]:
    """(платных вызовов, расход ₽) в периоде: `cost_usd_micro`, а у вызовов fashn без него —
    кредиты по тарифу (как `money.py`)."""
    row = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(
                        func.coalesce(
                            FeatureUsage.cost_usd_micro,
                            # BIGINT явно: `credits` — SMALLINT, и цена кредита в микродолларах
                            # переполняла бы его при связывании.
                            cast(FeatureUsage.credits, BigInteger)
                            * literal(int(s.cost_fashn_credit_usd * 1_000_000), BigInteger),
                        )
                    ),
                    0,
                ),
            ).where(
                FeatureUsage.user_id == period.user_id,
                FeatureUsage.period_key == budget_key(period),
                or_(FeatureUsage.cost_usd_micro > 0, FeatureUsage.credits > 0),
            )
        )
    ).one()
    calls, micro = int(row[0] or 0), int(row[1] or 0)
    return calls, round(micro / 1_000_000 * usd_rub, 2)


async def refund_quote(
    session: AsyncSession,
    s: Settings,
    period: AccessPeriod,
    usd_rub: float,
    now: datetime | None = None,
) -> RefundQuote | None:
    """Формула 1.6: полный возврат, если платных вызовов не было; иначе `цена × оставшиеся дни /
    30 − расход`, не меньше 0 и не больше цены, целыми рублями, за вычетом уже возвращённого.

    Оставшиеся дни — только собственные 30 дней периода (security волны 6, M-A): у Pro после
    перехода дни, пересчитанные из Basic, возвращаются по своему Basic, а не по Pro. У Basic, чьи
    дни ушли в Pro, оставшиеся — это ушедшие дни: возврат по нему срежет их с Pro."""
    now = now or _now()
    if period.payment_id is None:
        return None
    payment = await session.get(Payment, period.payment_id)
    if payment is None:
        return None
    already = payment.refunded_kop // 100
    calls, spent = await period_spend(session, s, period, usd_rub)
    converted = period.converted_into_id is not None and period.revoke_reason != "refund"
    if converted:
        # Только то, что ещё срежется с Pro, обратно в дни Basic: прожитое в Pro не возвращаем.
        pro = await session.get(AccessPeriod, period.converted_into_id)
        # Хвост Pro делят все невозвращённые Basic, ушедшие в него (security волны 6, LOW): иначе
        # два расчёта до первого возврата оба обещали бы полный, хотя хвоста хватает на один.
        others = await session.scalars(
            select(AccessPeriod).where(
                AccessPeriod.converted_into_id == period.converted_into_id,
                AccessPeriod.id != period.id,
                or_(AccessPeriod.revoke_reason.is_(None), AccessPeriod.revoke_reason != "refund"),
            )
        )
        reserved = sum((_share(o) for o in others.all()), timedelta(0))
        cut = _cuttable(period, pro, now, reserved)
        left = cut * PLAN_PRICE_RUB["pro"] / PLAN_PRICE_RUB["basic"]
        whole = left >= converted_span(period) - timedelta(hours=1)  # час — округление доли
    else:
        own_end = min(period.ends_at, period.starts_at + PERIOD)
        # Сгорел при удалении аккаунта: остаток считаем на день удаления, а не на день обращения
        # за возвратом (tester №7 волны 7) — дни после удаления она не прожила.
        at = period.revoked_at if period.revoke_reason == "deleted" and period.revoked_at else now
        left = own_end - max(at, period.starts_at)
        whole = True
    days_left = max(0.0, left.total_seconds() / 86400)
    if calls == 0 and whole:
        amount = payment.amount_rub
        full = True
    else:
        amount = max(0, math.floor(payment.amount_rub * days_left / 30 - spent))
        full = False
    amount = min(amount, payment.amount_rub)
    return RefundQuote(
        period_id=period.id,
        price_rub=payment.amount_rub,
        already_refunded_rub=already,
        days_left=round(days_left, 1),
        paid_calls=calls,
        spent_rub=spent,
        amount_rub=max(0, amount - already),
        full=full,
        converted_into_id=period.converted_into_id if converted else None,
    )
