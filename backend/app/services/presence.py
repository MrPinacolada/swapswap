"""«Приложение открыто сейчас» (SWAP 2.0, волна 3, 5.5): пуш о готовой примерке не шлём, пока она
смотрит в приложение — карточка и так придёт в ленту.

WS-сокет приложения живёт и в фоне (Android держит JS после сворачивания), поэтому открытый
сокет — не признак. Признак — пинг `{"type": "fg"}`, который клиент шлёт по сокету только пока
он на переднем плане (раз в 30 с). Ключ `presence:{uid}` живёт 75 с: два пропущенных пинга —
и она уже не «здесь». Закрыла сокет — ключ снимается сразу. Старые клиенты пинга не шлют, и пуши
им идут как раньше.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Final

from redis.asyncio import Redis

_log = logging.getLogger(__name__)

TTL_SEC: Final = 75
FG_MESSAGE: Final = "fg"


def key(user_id: int) -> str:
    return f"presence:{user_id}"


async def mark(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.set(key(user_id), "1", ex=TTL_SEC)
    except Exception:  # noqa: BLE001 — признак, не правда
        _log.debug("presence mark failed", exc_info=True)


async def clear(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.delete(key(user_id))
    except Exception:  # noqa: BLE001
        _log.debug("presence clear failed", exc_info=True)


async def active(redis: Redis | None, user_ids: Iterable[int]) -> set[int]:
    """Кто из перечисленных сейчас в приложении. Valkey недоступен — никто: лучше лишний пуш,
    чем потерянный."""
    ids = list(user_ids)
    if redis is None or not ids:
        return set()
    try:
        values = await redis.mget([key(u) for u in ids])
    except Exception:  # noqa: BLE001
        return set()
    return {u for u, v in zip(ids, values, strict=True) if v is not None}


# ── Волна 4 (`18-wave4-spec.md` 1.6): «она на экране Нити» ─────────────────────────────────────
# `presence` знает только «приложение открыто», а не какой экран (блокер 7 гейта). Клиент шлёт
# `stylist_view` по сокету при входе на экран Нити и раз в 30 с, пока он открыт; `stylist_leave` —
# ушла. Ключ живёт 45 с. Готовый ответ при нём не даёт ни пуша, ни тоста — она и так видит ответ.

STYLIST_VIEW_TTL_SEC: Final = 45
STYLIST_VIEW_MESSAGE: Final = "stylist_view"
STYLIST_LEAVE_MESSAGE: Final = "stylist_leave"


def stylist_view_key(user_id: int) -> str:
    return f"stylist:view:{user_id}"


async def mark_stylist_view(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.set(stylist_view_key(user_id), "1", ex=STYLIST_VIEW_TTL_SEC)
    except Exception:  # noqa: BLE001 — признак, не правда
        _log.debug("stylist view mark failed", exc_info=True)


async def clear_stylist_view(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.delete(stylist_view_key(user_id))
    except Exception:  # noqa: BLE001
        _log.debug("stylist view clear failed", exc_info=True)


# ── Волна 5 (`21-wave5-spec.md` 9.1): «она на экране сборки коллажа» ───────────────────────────
# Тот же приём, что у Нити: `mood_view` при входе на M10 и раз в 30 с, `mood_leave` — ушла. Готовый
# коллаж при нём не даёт пуша: она и так его видит.

MOOD_VIEW_MESSAGE: Final = "mood_view"
MOOD_LEAVE_MESSAGE: Final = "mood_leave"


def mood_view_key(user_id: int) -> str:
    return f"mood:view:{user_id}"


async def mark_mood_view(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.set(mood_view_key(user_id), "1", ex=STYLIST_VIEW_TTL_SEC)
    except Exception:  # noqa: BLE001 — признак, не правда
        _log.debug("mood view mark failed", exc_info=True)


async def clear_mood_view(redis: Redis | None, user_id: int) -> None:
    if redis is None:
        return
    try:
        await redis.delete(mood_view_key(user_id))
    except Exception:  # noqa: BLE001
        _log.debug("mood view clear failed", exc_info=True)
