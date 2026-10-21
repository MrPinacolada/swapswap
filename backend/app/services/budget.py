"""Бюджеты тарифов в Valkey (SWAP 2.0, волна 0, спека §2.3).

Ключ `budget:{user_id}:{period_key}:{part}` — потрачено кредитов fashn за период. Списание —
в воркере, пошагово: после того как вещь прочитана и перед вызовом провайдера (шаг, не дошедший
до провайдера, бюджет не тратит; упавший у провайдера — тратит, решение владельца 12).

Правила (architect + security 19.10):
1. Ключа нет (истёк, Valkey перезапущен) — пересборка из Postgres: `SUM(credits)` строк журнала
   с `funding='budget'` (вызовы, оплаченные пакетами D-55, бюджет не съедают) → `SET NX`. Гонка
   двух процессов даёт одну сумму.
2. Списание — `INCRBY` + `EXPIREAT` в одной транзакции MULTI. Перебор — откат своим `DECRBY` и,
   один раз, пересчёт из Postgres с `SET` (закрывает «висящий» `INCRBY` процесса, умершего между
   списанием и откатом), затем повтор. Не влезло и после пересчёта — `BudgetExceeded`.
3. Fail-closed: Valkey недоступен — `BudgetUnavailable` (503), а не «пропустить». Технические
   капы (`ratelimit`) стоят раньше бюджета всегда, бюджет никогда не единственный замок.
"""

from __future__ import annotations

from datetime import datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError, WatchError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.feature_usage import FeatureUsage


class BudgetExceeded(Exception):  # noqa: N818 — доменное «нельзя», не сбой
    """Часть бюджета исчерпана: дальше кошелёк D-55 или деградация, решает вызывающий."""

    def __init__(self, part: str) -> None:
        super().__init__(part)
        self.part = part


class BudgetUnavailable(AppError):
    def __init__(self) -> None:
        super().__init__("budget_unavailable", "Сервис перегружен, попробуй через минуту.", 503)


def budget_key(user_id: int, period_key: str, part: str) -> str:
    return f"budget:{user_id}:{period_key}:{part}"


async def spent_in_db(session: AsyncSession, *, user_id: int, period_key: str, part: str) -> int:
    """Потрачено из бюджета по журналу — источник правды для пересборки ключа."""
    total = await session.scalar(
        select(func.coalesce(func.sum(FeatureUsage.credits), 0)).where(
            FeatureUsage.user_id == user_id,
            FeatureUsage.period_key == period_key,
            FeatureUsage.part == part,
            FeatureUsage.funding == "budget",
        )
    )
    return int(total or 0)


async def _rebuild(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    key: str,
    *,
    user_id: int,
    period_key: str,
    part: str,
    force: bool,
) -> None:
    if not force:
        async with sm() as session:
            used = await spent_in_db(session, user_id=user_id, period_key=period_key, part=part)
        await redis.set(key, used, nx=True)
        return
    # Перезапись поверх ключа (security L-1 волны 0): только если ключ не тронули, пока мы
    # считали журнал. Иначе `SET` стёр бы `INCRBY` параллельной цепочки, ещё не легший в журнал, и
    # бюджет ушёл бы в перерасход на шаг. `WATCH` → журнал → `MULTI SET`: чужое списание между
    # ними обрывает `EXEC`, и мы ничего не переписываем (висящий `INCRBY` умершего процесса
    # дождётся следующей попытки). Списания одного человека к тому же идут по одной: цепочка
    # 2.0 одна на человека (`look_tryon:slate:{uid}`), и сам журнал пишется до вызова провайдера.
    async with redis.pipeline(transaction=True) as pipe:
        try:
            await pipe.watch(key)
            async with sm() as session:
                used = await spent_in_db(
                    session, user_id=user_id, period_key=period_key, part=part
                )
            pipe.multi()  # type: ignore[no-untyped-call]
            pipe.set(key, used)
            await pipe.execute()
        except WatchError:
            return


async def give_back(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    period_key: str,
    part: str,
    credits: int,
) -> None:
    """Вернуть списанное из бюджета (полный сбой провайдера, волна 3, 5.3): компенсирующая строка
    журнала уже записана вызывающим; здесь — счётчик. `DECRBY` не ниже журнала: ключа нет —
    пересоберётся из журнала с компенсацией при следующем `take`."""
    key = budget_key(user_id, period_key, part)
    try:
        if await redis.exists(key):
            await redis.decrby(key, credits)
    except RedisError:
        return


async def take(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    period_key: str,
    part: str,
    credits: int,
    allowance: int,
    expire_at: datetime,
) -> int:
    """Списать `credits` из бюджета части. Возвращает потрачено после списания.

    `BudgetExceeded` — не влезло (ничего не списано); `BudgetUnavailable` — Valkey недоступен.
    """
    key = budget_key(user_id, period_key, part)
    try:
        if not await redis.exists(key):
            await _rebuild(
                redis, sm, key, user_id=user_id, period_key=period_key, part=part, force=False
            )
        for attempt in range(2):
            pipe = redis.pipeline(transaction=True)
            pipe.incrby(key, credits)
            pipe.expireat(key, int(expire_at.timestamp()))
            value = int((await pipe.execute())[0])
            if value <= allowance:
                return value
            await redis.decrby(key, credits)
            if attempt == 0:
                await _rebuild(
                    redis, sm, key, user_id=user_id, period_key=period_key, part=part, force=True
                )
    except RedisError as exc:
        raise BudgetUnavailable() from exc
    raise BudgetExceeded(part)


async def spent(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    period_key: str,
    part: str,
) -> int:
    """Потрачено сейчас — для счётчиков на кнопках. Без ключа — из журнала, ключ не создаём."""
    try:
        raw = await redis.get(budget_key(user_id, period_key, part))
    except RedisError:
        raw = None
    if raw is not None:
        return int(raw)
    async with sm() as session:
        return await spent_in_db(session, user_id=user_id, period_key=period_key, part=part)
