"""Что человеку положено по тарифу (SWAP 2.0, волна 0, спека §2.2; 05-subscription.md v5.3).

Единственный источник «сколько осталось»: клиент только показывает, ничего не считает. Числа —
константами с пометкой `# 05 v5.3`, без env: они меняются релизом вместе с офертой (волна 6
сверяет их с текстом оферты, как `scripts/check_prices.py` — цены пакетов).

Единицы. Бюджет — в кредитах fashn (balanced = 2 за вызов); счётчики на кнопках — в вызовах
(`credits // credits_for(mode)`). Кошелёк D-55 — в вызовах, он отдельный и тратится ПОСЛЕ
бюджета (`budget.py`).

Периоды (`period_key`): у платных — оплаченный срок из `access_periods`, ключ `p{id}` (волна 6,
`24-wave6-spec.md` 1.4), все части; у бесплатных периода нет — разовые счётчики на всю жизнь
(`life`), кроме Нити (живые ответы за местные сутки, `d<YYYYMMDD>`; до 16.11.2026 — окно 30 дней,
`r30-<n>`) и пересборки мудборда (раз в 90 дней, `r90-<n>`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services import geo

Plan = Literal["free", "basic", "pro"]
Part = Literal["look", "new_item", "tryon", "tryon_sign", "video", "stylist", "mood"]

PAID_PERIOD: Final = timedelta(days=30)
LIFE: Final = "life"


@dataclass(frozen=True)
class PlanLimits:
    """Потолки тарифа за период. `None` — без потолка (только технический)."""

    #: Образ на ней. У бесплатных — предохранитель: стену ведут открытия, не кредиты.
    look_credits: int
    #: Резерв «увидеть новую вещь на себе»; у бесплатных входит в `look`.
    new_item_credits: int
    #: Примерки из магазинов и карты знака.
    tryon_credits: int
    #: Первый образ под знак на себе — отдельная разовая попытка у бесплатных.
    tryon_sign_credits: int
    #: Живые ответы Нити В СУТКИ (чипы бесплатно); `None` — без потолка, техн. 60 в сутки.
    #: Сутки местные (`stylist_day`): по городу, без города — по Москве (владелец 15.11.2026,
    #: спека `audience-demand-2026-11-15/SPEC-0-1.md`, шаг 2). До 16.11 поле значило «за период».
    stylist_answers: int | None
    #: Видео образа недели за период.
    video_per_period: int
    #: Окно лимита сборок коллажа, дней (волна 5: у Pro — недели внутри периода).
    mood_rebuild_days: int
    #: Сборок коллажа с генерацией в окне (волна 5, `21-wave5-spec.md` 5.1, решение 22.10).
    mood_builds_per_window: int
    #: Образов на ней в день по местной дате — кап по счёту, не по кредитам.
    daily_look_cap: int
    queue_priority: bool


LIMITS: Final[dict[str, PlanLimits]] = {
    # SPEC-2, шаг 5 (владелец 15–16.11.2026): образ на своём фото — один в местную неделю (+1 за
    # новую свою вещь, раз в неделю; счёт штуками в `free_grants`, а не кредитами), две примерки из
    # магазина за 30 дней (+1 с третьей своей вещи), образ под знак — разовая попытка, Нить 5 в
    # сутки. До 16.11: 2 утра и 1 примерка на всю жизнь (05 v5.3).
    # `look_credits` у бесплатных — только предохранитель расхода: стену ведёт недельный счёт.
    "free": PlanLimits(
        look_credits=12,
        new_item_credits=0,
        tryon_credits=4,
        tryon_sign_credits=2,
        stylist_answers=5,
        video_per_period=0,
        mood_rebuild_days=90,
        # Мудборд v4 (шаг 5.2, владелец 18.11): тройка входа — грант номера (`free_grants`, вид
        # `mood`), сверх неё одна пересборка за 90 дней от первой регистрации номера.
        mood_builds_per_window=1,
        daily_look_cap=3,
        queue_priority=False,
    ),
    # 05 v5.3: Basic 399 ₽ — 20 образ (≈ 10 новых пар) + 4 резерв новых вещей + 8 (4 примерки),
    # Нить 60 (61-й коротко). Видео недели у Basic нет (владелец 26.10: «каждую неделю только у
    # pro»). Мудборд — ниже, по v4.
    "basic": PlanLimits(
        look_credits=20,
        new_item_credits=4,
        tryon_credits=8,
        tryon_sign_credits=0,
        # 15 в сутки (владелец 15.11.2026): бесплатно 5, и платный не должен получать меньше.
        stylist_answers=15,
        video_per_period=0,
        # Мудборд v4 (шаг 5.3, владелец 18.11): 2 тройки за 30 дней доступа (было 1 в неделю).
        mood_rebuild_days=30,
        mood_builds_per_window=2,
        daily_look_cap=3,
        queue_priority=False,
    ),
    # 05 v5.3: Pro 699 ₽ — 32 + 4 + 20 (10 примерок), Нить без потолка, видео каждую субботу.
    # Мудборд — ниже, по v4. Очередь рендера первой с тарифа
    # снята 26.10 (в коде её нет), признак остаётся выключенным.
    "pro": PlanLimits(
        look_credits=32,
        new_item_credits=4,
        tryon_credits=20,
        tryon_sign_credits=0,
        stylist_answers=None,
        video_per_period=5,
        # Мудборд v4 (шаг 5.3, владелец 18.11): 2 тройки в неделю (было 3 пересборки).
        mood_rebuild_days=7,
        mood_builds_per_window=2,
        daily_look_cap=3,
        queue_priority=False,
    ),
}

#: Части, которые у платных идут темпом по неделям (BA 19.10: темп только у образа на ней —
#: резерв новой вещи и примерки иначе врали бы на кнопке «осталось 2» в первую неделю).
PACED_PARTS: Final = frozenset({"look"})
#: Бесплатные разовые части, которые после первой оплаты не возвращаются (волна 6, 1.4; PM M9).
#: С 16.11.2026 только образ под знак: примерки бесплатных стали окном 30 дней, и бывшая платящая
#: после конца срока возвращается на бесплатный тариф целиком (SPEC-2, шаг 5, D7).
ONE_TIME_FREE_PARTS: Final = frozenset({"tryon_sign"})


@dataclass(frozen=True)
class PlanState:
    plan: Plan
    #: Начало и конец периода у платных; у бесплатных — `None`.
    period_start: datetime | None
    period_end: datetime | None
    budget_period_key: str | None
    #: Платила хоть раз (есть строка в `access_periods`): разовые бесплатные части — 0 (1.4).
    paid_ever: bool = False


async def plan_of(session: AsyncSession, user_id: int, now: datetime | None = None) -> PlanState:
    """Тариф = период из `access_periods`, в который попадает `now` (волна 6, 1.4; security H-2):
    без статусов и кронов, срок кончился — `free` сам. Период, оплаченный вперёд, тарифа не даёт,
    пока не начался. Ключ бюджета — id периода (`p{id}`, security M-4)."""
    from app.services import access

    period = await access.live(session, user_id, now or now_utc())
    if period is None:
        return PlanState(
            "free", None, None, None, paid_ever=await access.paid_ever(session, user_id)
        )
    plan: Plan = "pro" if period.plan == "pro" else "basic"
    return PlanState(
        plan, period.starts_at, period.ends_at, access.budget_key(period), paid_ever=True
    )


def stylist_day(city: str | None, now: datetime) -> date:
    """Местные сутки лимита Нити: по городу профиля, без города — по Москве (`geo.local_day`)."""
    return geo.local_day(city, now)


def stylist_reset_at(city: str | None, now: datetime) -> datetime:
    """Начало следующих местных суток в UTC: «когда Нить снова ответит»."""
    local = geo.local_now(city, now)
    nxt = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.astimezone(UTC)


def period_key(
    state: PlanState,
    part: str,
    *,
    registered_at: datetime,
    now: datetime,
    city: str | None = None,
) -> str:
    """Ключ периода бюджета части: у платных — период подписки, у бесплатных — `life` или
    скользящее окно от регистрации для мудборда (`r90-<n>`). Нить у free и basic — местные сутки
    (`d<YYYYMMDD>`, шаг 2 SPEC-0-1): лимит суточный. У Pro лимита нет, строки идут в период."""
    if part == "stylist" and LIMITS[state.plan].stylist_answers is not None:
        return f"d{stylist_day(city, now):%Y%m%d}"
    if state.plan != "free" and state.budget_period_key:
        return state.budget_period_key
    if part == "stylist":
        return f"d{stylist_day(city, now):%Y%m%d}"
    if part == "mood":
        return f"r90-{_window_index(registered_at, now, 90)}"
    if part == "tryon":
        # Две примерки за 30 дней от регистрации (SPEC-2, шаг 5); до 16.11 — `life`.
        return f"r30-{_window_index(registered_at, now, 30)}"
    return LIFE


def _window_index(registered_at: datetime, now: datetime, days: int) -> int:
    return max(0, (now - registered_at).days // days)


def free_allowance(part: str, *, own_items_added: int, paid_ever: bool = False) -> int:
    """Потолки бесплатного тарифа с ростом от своих вещей (05 §4; BA 19.10). После первой оплаты
    разовые части (примерка, образ под знак) — 0: срок кончился, а бесплатная примерка не
    возвращается (волна 6, 1.4). С 16.11.2026 разовым остался только образ под знак."""
    base = LIMITS["free"]
    if paid_ever and part in ONE_TIME_FREE_PARTS:
        return 0
    if part == "tryon":
        return base.tryon_credits + (2 if own_items_added >= 3 else 0)
    if part == "tryon_sign":
        return base.tryon_sign_credits
    if part == "look":
        return base.look_credits
    return 0


#: Образов на своём фото у бесплатных в местную неделю и наград за новую свою вещь сверху
#: (SPEC-2, шаг 5; владелец 16.11.2026: «делаем один образ»). Счёт — `free_grants.week_look`.
FREE_LOOKS_PER_WEEK: Final = 1
FREE_LOOK_BONUS_PER_WEEK: Final = 1


def look_week(city: str | None, now: datetime) -> str:
    """Метка местной ISO-недели (`2026-W47`): понедельник–воскресенье по городу профиля, без
    города — по Москве. Через `isocalendar`: у 2026 года есть 53-я неделя."""
    return week_of(geo.local_day(city, now))


def week_of(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def look_week_next(city: str | None, now: datetime) -> date:
    """Ближайший местный понедельник: когда у бесплатной снова будет образ на своём фото."""
    today = geo.local_day(city, now)
    return today + timedelta(days=7 - today.weekday())


def tryon_window_end(registered_at: datetime, now: datetime) -> datetime:
    """Конец текущего 30-дневного окна бесплатных примерок (`r30-<n>`): с этого момента они снова
    есть (SPEC-2, шаг 6 — дата на шторке исчерпания)."""
    return registered_at + timedelta(days=30 * (_window_index(registered_at, now, 30) + 1))


def total_credits(state: PlanState, part: str, *, own_items_added: int) -> int:
    """Потолок части в кредитах за период."""
    if state.plan == "free":
        return free_allowance(part, own_items_added=own_items_added, paid_ever=state.paid_ever)
    limits = LIMITS[state.plan]
    return {
        "look": limits.look_credits,
        "new_item": limits.new_item_credits,
        "tryon": limits.tryon_credits,
    }.get(part, 0)


def allowance(
    total: int,
    *,
    part: str,
    state: PlanState,
    now: datetime,
    credits_per_call: int,
) -> int:
    """Допуск на сейчас. У платных образ на ней идёт темпом, чтобы бюджет не сгорел в первые три
    дня и «из любимых» наступало позже (csm). Первая неделя — двойная порция, половина бюджета
    периода, остальное ровно за три недели (волна 6, 1.7, решение владельца 23.10): так «каждое
    утро» работает с первого дня, а итог месяца не растёт. Остальные части и бесплатный тариф —
    весь потолок сразу. Округление вниз до целых вызовов: половина вызова fashn не бывает."""
    value = total
    if state.plan != "free" and part in PACED_PARTS and state.period_start is not None:
        weeks = max(0, (now - state.period_start).days // 7)
        value = min(total, math.ceil(total / 2) + math.ceil(total / 6) * weeks)
    step = max(1, credits_per_call)
    return (value // step) * step


def now_utc() -> datetime:
    return datetime.now(UTC)


def user_registered_at(user: User) -> datetime:
    return user.created_at
