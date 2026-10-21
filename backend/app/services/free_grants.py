"""Маркер бесплатных грантов по номеру (SWAP 2.0, волна 0, §3.5; BA 19.10).

Зачем. «Один раз на номер» в проекте держался на `SIGNUP_BONUS`, а тот идемпотентен по
`user_id`: удалил аккаунт, через 30 дней номер псевдонимизирован (D-32) — и перерегистрация
получает новый `user_id`, а с ним снова всё бесплатное. С закрытием Даром бонуса нет, а
бесплатное 2.0 (вау на входе, утра на ней, примерка, сборка мудборда) стоит ≈ 120 ₽ на новичка —
главная статья расхода по 05 §5.

Ключ — HMAC номера на ключе, ВЫВЕДЕННОМ из `PHONE_HASH_SALT` (соль обязательна в проде): маркер
переживает и удаление, и псевдонимизацию, но не совпадает с псевдонимом номера в `users.phone`, а
аккаунта в строке нет вовсе — через 12 месяцев (D-32) связь «аккаунт ↔ номер» не остаётся и здесь
(подпись волны 0, security M-1).
Ключ рефералки здесь не годится: пустой `REFERRAL_PHONE_HMAC_KEY` выключает рефералку, а маркер
выключаться не должен. Тексты юр-доков о хранении маркера — владелец, в конце 2.0.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.new_accent import FreeGrant

_log = logging.getLogger(__name__)

#: Что выдаётся номеру бесплатно один раз за всю жизнь номера.
GrantKind = Literal["onboarding", "openings", "tryon", "tryon_sign", "mood"]


#: Метка выведения ключа маркера из соли (подпись волны 0, security M-1): маркер не равен
#: псевдониму удалённого аккаунта в `users.phone`, и их нельзя свести друг с другом.
_DERIVE = b"swap/free-grants/v1"


def phone_marker(phone: str, settings: Settings) -> str | None:
    """HMAC номера на ключе, выведенном из соли; без соли (дев) — `None`, маркер не ведётся."""
    salt = settings.phone_hash_salt
    if not salt:
        return None
    key = hmac.new(salt.encode(), _DERIVE, hashlib.sha256).digest()
    return hmac.new(key, phone.encode(), hashlib.sha256).hexdigest()


async def claim(
    session: AsyncSession,
    settings: Settings,
    *,
    phone: str,
    kind: GrantKind,
) -> bool:
    """Выдать грант `kind` номеру, если он его ещё не получал. `True` — выдан сейчас.

    Под блокировкой строки маркера (`FOR UPDATE` после upsert): два параллельных первых входа с
    одного номера не получат грант дважды. Без соли (дев) — всегда `True`: маркер не ведётся.
    """
    marker = phone_marker(phone, settings)
    if marker is None:
        return True
    await session.execute(
        pg_insert(FreeGrant)
        .values(phone_hmac=marker, granted={})
        .on_conflict_do_nothing(index_elements=["phone_hmac"])
    )
    row = await session.scalar(
        select(FreeGrant).where(FreeGrant.phone_hmac == marker).with_for_update()
    )
    if row is None:  # недостижимо после upsert; сужение типа
        return False
    if kind in (row.granted or {}):
        return False
    row.granted = {**(row.granted or {}), kind: datetime.now(UTC).isoformat()}
    return True


async def was_granted(
    session: AsyncSession, settings: Settings, *, phone: str, kind: GrantKind
) -> bool:
    """Получал ли номер грант `kind` (без выдачи)."""
    marker = phone_marker(phone, settings)
    if marker is None:
        return False
    granted = await session.scalar(select(FreeGrant.granted).where(FreeGrant.phone_hmac == marker))
    return granted is not None and kind in granted


#: Счётчики, которые живут по номеру (а не по аккаунту) и растут, а не выдаются разово.
CounterName = Literal["openings_used"]


async def bump(
    session: AsyncSession,
    settings: Settings,
    *,
    phone: str,
    name: CounterName,
) -> int:
    """+1 к счётчику номера под блокировкой строки маркера; возвращает новое значение.

    `openings_used` — утра «образ на ней» у бесплатных (05 §4): лимит по номеру, иначе
    перерегистрация возвращала бы стене свежие утра. Без соли (дев) — 0, счётчик не ведётся.
    """
    marker = phone_marker(phone, settings)
    if marker is None:
        return 0
    await session.execute(
        pg_insert(FreeGrant)
        .values(phone_hmac=marker, granted={})
        .on_conflict_do_nothing(index_elements=["phone_hmac"])
    )
    row = await session.scalar(
        select(FreeGrant).where(FreeGrant.phone_hmac == marker).with_for_update()
    )
    if row is None:  # недостижимо после upsert
        return 0
    value = int((row.granted or {}).get(name, 0)) + 1
    row.granted = {**(row.granted or {}), name: value}
    return value


async def counter(
    session: AsyncSession, settings: Settings, *, phone: str, name: CounterName
) -> int:
    marker = phone_marker(phone, settings)
    if marker is None:
        return 0
    granted = await session.scalar(select(FreeGrant.granted).where(FreeGrant.phone_hmac == marker))
    return int((granted or {}).get(name, 0))


async def release(
    session: AsyncSession,
    settings: Settings,
    *,
    phone: str,
    kind: GrantKind,
) -> None:
    """Вернуть грант `kind`, выданный, но не потраченный (SWAP 2.0, волна 1, §2.4 п. 7): примерка
    входа сорвалась ДО вызова провайдера — отозванное согласие, ошибка постановки, ни одной
    вещи. Без возврата сбой нашей очереди сжигал бы человеку бесплатный вход навсегда."""
    marker = phone_marker(phone, settings)
    if marker is None:
        return
    row = await session.scalar(
        select(FreeGrant).where(FreeGrant.phone_hmac == marker).with_for_update()
    )
    if row is None or kind not in (row.granted or {}):
        return
    row.granted = {k: v for k, v in (row.granted or {}).items() if k != kind}


async def bump_opening(
    session: AsyncSession,
    settings: Settings,
    *,
    phone: str,
    day: str,
) -> int:
    """Засчитать утро «образ на ней» за день `day` (ISO) — один раз на день (волна 1, §5.2).

    Засчитывает воркер по ГОТОВОМУ кадру: упавший рендер утро не тратит, а повтор после истёкшей
    метки не тратит второе (BA 14, architect 9). Возвращает `openings_used` после засчёта. Без
    соли (дев) — 0, счётчик не ведётся."""
    marker = phone_marker(phone, settings)
    if marker is None:
        return 0
    await session.execute(
        pg_insert(FreeGrant)
        .values(phone_hmac=marker, granted={})
        .on_conflict_do_nothing(index_elements=["phone_hmac"])
    )
    row = await session.scalar(
        select(FreeGrant).where(FreeGrant.phone_hmac == marker).with_for_update()
    )
    if row is None:  # недостижимо после upsert
        return 0
    granted = dict(row.granted or {})
    days = [str(d) for d in granted.get("openings_days", [])]
    used = int(granted.get("openings_used", 0))
    if day in days:
        return used
    # Хвост из последних дат: идемпотентности нужен только недавний день, а журнал не растёт.
    granted["openings_days"] = [*days, day][-14:]
    granted["openings_used"] = used + 1
    row.granted = granted
    return used + 1


async def release_capped(
    session: AsyncSession,
    settings: Settings,
    *,
    phone: str,
    kind: GrantKind,
    cap: int,
) -> bool:
    """Вернуть грант после сбоя провайдера, но не больше `cap` раз за жизнь номера (волна 3, 5.3:
    бесплатная под знак не должна гореть на чужом сбое, но и не должна стать бесконечной). Счёт
    возвратов — в том же маркере (`<kind>_refunds`). `True` — вернули."""
    marker = phone_marker(phone, settings)
    if marker is None:
        return False
    row = await session.scalar(
        select(FreeGrant).where(FreeGrant.phone_hmac == marker).with_for_update()
    )
    if row is None or kind not in (row.granted or {}):
        return False
    counter_key = f"{kind}_refunds"
    used = int((row.granted or {}).get(counter_key, 0))
    if used >= cap:
        return False
    granted = {k: v for k, v in (row.granted or {}).items() if k != kind}
    granted[counter_key] = used + 1
    row.granted = granted
    return True
