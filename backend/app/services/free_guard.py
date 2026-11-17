# ruff: noqa: S608 — SQL из констант `activity`; значения идут параметрами.
"""Суточный предохранитель бесплатных вызовов fashn (SPEC-2, шаг 8; D6, F4; владелец 16.11).

Личные счета бесплатной (неделя образа, 30-дневные примерки) не держат общий расход: в день выката
все, кто упёрся в старые разовые выдачи, вернутся разом, а ферма номеров множит бесплатное. Поэтому
есть общий счётчик кредитов fashn, потраченных за московские сутки на бесплатных, и потолок.

- Считает воркер по строке журнала расхода (`look_tryon._record_usage`): бесплатная — `plan='free'`
  или без бюджета с `funding='free'`. Платных, пакеты D-55 и вход (свой журнал) не считает.
- Проверяют до вызова провайдера: `tryon_saved._budget_ctx` (примерки, знак), `on_me._funding`,
  `today_service` (образ на фото). Небольшой перебор за счёт запусков, уже стоящих в очереди,
  допустим: это предохранитель, а не касса.
- Valkey недоступен — не паузим: личные потолки держат каждого, а отказ всем бесплатным из-за
  сбоя кэша дороже.
- `FREE_FASHN_ENABLED=false` — потолок ноль (рычаг стоп-правила F4).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings

_log = logging.getLogger(__name__)

#: Потолок кредитов fashn на всех бесплатных за московские сутки (владелец 16.11: «ок», ≈ 1 200 ₽).
#: Ожидаемый расход 300–500 человек — 200–800 ₽ в сутки: срабатывает только на всплеск.
CAP_CREDITS_PER_DAY: Final = 200
MSK: Final = ZoneInfo("Europe/Moscow")
_TTL: Final = 3 * 86_400


def msk_day(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(MSK).date()


def _key(day: date) -> str:
    return f"free_guard:{day.isoformat()}"


def _notified_key(day: date) -> str:
    return f"free_guard:notified:{day.isoformat()}"


def resumes_at(now: datetime | None = None) -> date:
    """Когда бесплатное снова пойдёт: следующие московские сутки."""
    return msk_day(now) + timedelta(days=1)


async def spent(redis: Redis, day: date) -> int:
    try:
        raw = await redis.get(_key(day))
    except Exception:  # noqa: BLE001
        return 0
    return int(raw or 0)


async def paused(redis: Redis, settings: Settings, now: datetime | None = None) -> bool:
    """Стоят ли сейчас бесплатные вызовы fashn: выключатель или потолок суток."""
    if not settings.free_fashn_enabled:
        return True
    return await spent(redis, msk_day(now)) >= CAP_CREDITS_PER_DAY


async def add(redis: Redis, settings: Settings, credits: int, now: datetime | None = None) -> None:
    """Учесть потраченные кредиты. Первое пересечение потолка за сутки — сигнал владельцу."""
    if credits <= 0:
        return
    day = msk_day(now)
    try:
        pipe = redis.pipeline(transaction=True)
        pipe.incrby(_key(day), credits)
        pipe.expire(_key(day), _TTL)
        total = int((await pipe.execute())[0])
    except Exception:  # noqa: BLE001
        _log.warning("free_guard: счётчик не обновлён (+%s)", credits)
        return
    if total < CAP_CREDITS_PER_DAY or total - credits >= CAP_CREDITS_PER_DAY:
        return
    try:
        first = await redis.set(_notified_key(day), "1", nx=True, ex=_TTL)
    except Exception:  # noqa: BLE001
        return
    if first:
        from app.services import tg_bot_service

        try:
            await tg_bot_service.notify_ops(
                settings,
                f"Предохранитель: бесплатные образы и примерки на паузе до полуночи по Москве, "
                f"за сутки потрачено {total} кредитов fashn (потолок {CAP_CREDITS_PER_DAY}).",
            )
        except Exception:  # noqa: BLE001
            _log.warning("free_guard: сигнал владельцу не ушёл")


#: Части расхода вне предохранителя: их не выключает `FREE_FASHN_ENABLED` — вход (свой журнал,
#: D-194), видео входа и пэкшоты вещей. Иначе ~33 регистрации за сутки выбирали бы потолок и
#: ставили паузу всем бесплатным (security и tester 17.11).
UNGUARDED_PARTS: Final = ("onboarding", "video", "packshot")


def is_free_spend(plan: str | None, funding: str | None, part: str | None = None) -> bool:
    """Строка журнала — бесплатный вызов под предохранителем: тариф бесплатный или прогон без
    бюджета на `free`, и часть не из `UNGUARDED_PARTS`."""
    if part in UNGUARDED_PARTS:
        return False
    return plan == "free" or (plan is None and funding == "free")


# ── Стоп-правило (F4): сигнал владельцу о вчерашнем расходе ───────────────────────────────────

#: Порог: вчерашний расход fashn на бесплатного активного, ₽ (владелец 16.11: «ок»).
STOP_RUB_PER_ACTIVE: Final = 10.0


@dataclass(frozen=True)
class DaySpend:
    day: date
    credits: int
    rub: float
    actives: int

    @property
    def per_active(self) -> float:
        return self.rub / self.actives if self.actives else 0.0


async def day_spend(
    session: AsyncSession, settings: Settings, usd_rub: float, day: date
) -> DaySpend:
    """Расход fashn на бесплатных за московские сутки `day` и сколько бесплатных было активно.
    Бесплатный — без срока доступа на момент вызова (для активных — на эти сутки); люди — правило
    `activity.counted_where`. Возвраты не вычитаются: оценка сверху."""
    from app.services import activity, fashn_credits

    start = datetime.combine(day, datetime.min.time(), tzinfo=MSK)
    end = start + timedelta(days=1)
    no_period_at = (
        "NOT EXISTS (SELECT 1 FROM access_periods p WHERE p.user_id = {uid} "
        "AND p.starts_at <= {at} AND p.ends_at > {at})"
    )
    credits = await session.scalar(
        text(
            "SELECT coalesce(sum(f.credits), 0) FROM feature_usage f "
            "JOIN users u ON u.id = f.user_id "
            "WHERE f.provider = 'fashn' AND f.credits > 0 "
            "AND f.created_at >= :start AND f.created_at < :end "
            "AND (f.plan = 'free' OR (f.plan IS NULL AND f.funding = 'free')) "
            "AND coalesce(f.part, '') NOT IN ('onboarding', 'video', 'packshot') "
            f"AND {activity.counted_where()} "
            f"AND {no_period_at.format(uid='f.user_id', at='f.created_at')}"
        ),
        {"start": start, "end": end},
    )
    actives = await session.scalar(
        text(
            "SELECT count(DISTINCT a.uid) FROM "
            f"({activity.actions_sql(since=':start')}) AS a WHERE a.at < :end "
            "AND NOT EXISTS (SELECT 1 FROM access_periods p WHERE p.user_id = a.uid "
            "AND p.starts_at < :end AND p.ends_at > :start)"
        ),
        {"start": start, "end": end},
    )
    n = int(credits or 0)
    rub = fashn_credits.cost_usd_micro(n, settings) / 1_000_000 * usd_rub if n else 0.0
    return DaySpend(day, n, round(rub, 2), int(actives or 0))


def stop_text(d: DaySpend) -> str | None:
    """Текст сигнала, если вчерашний бесплатный активный стоил дороже порога; иначе `None`."""
    if d.actives == 0 or d.per_active <= STOP_RUB_PER_ACTIVE:
        return None
    return (
        f"Стоп-правило: {d.day:%d.%m} бесплатный активный стоил {d.per_active:.1f} ₽ "
        f"(порог {STOP_RUB_PER_ACTIVE:.0f} ₽): {d.rub:.0f} ₽ на {d.actives} чел., "
        f"{d.credits} кредитов fashn. Выключатель — FREE_FASHN_ENABLED=false в backend и worker."
    )
