"""Пуши «снова доступно» и молчащим (SPEC-2, шаг 9; G2, G3; владелец 16.11).

G2: упёрлась в лимит — пуш в первое утро, когда он вернулся (Нить — следующие местные сутки,
примерки — конец 30-дневного окна). Метка ставится в момент упора: отсортированное множество в
Valkey, оценка — момент, когда вернулось. Не чаще раза в 3 дня на человека.

G3: активировалась и замолчала (`last_app_seen_on`) — пуш на 2-й и 7-й день молчания, дальше раз в
неделю, тексты по кругу; тишины нет (владелец 16.11: «всегда пытаемся заманить обратно»).

Окно 10:00–10:59 по городу (после утреннего пуша в 9:00), не больше одного пуша шага в сутки и не в
день утреннего. Согласие и токены держит `push_service.notify`, бан проверяет крон. Метки — только
id и время.
"""

from __future__ import annotations

import contextlib
from datetime import date, datetime
from typing import Final

from redis.asyncio import Redis

#: Пуш шага уходит в этот час по городу: утренний уже ушёл в 9:00.
PUSH_HOUR: Final = 10
#: G2 не чаще раза в столько дней.
BACK_EVERY_DAYS: Final = 3
#: Метка G2 старше этого (вернулось давно, а утра в окне не было) — выбрасываем.
BACK_STALE_SEC: Final = 3 * 86_400
#: G3: первый пуш на этот день молчания, второй на `SILENT_SECOND`, дальше каждые `SILENT_EVERY`.
SILENT_FIRST: Final = 2
SILENT_SECOND: Final = 7
SILENT_EVERY: Final = 7

BACK_EVENTS: Final = {"stylist": "stylist:back", "tryon": "tryon:back"}
#: Круг текстов молчащей после 7-го дня.
SILENT_ROTATION: Final = ("stylist:nudge_item", "stylist:nudge", "today:nudge")


def back_key(part: str) -> str:
    return f"nudge:back:{part}"


def day_key(user_id: int, day: date) -> str:
    return f"nudge:day:{user_id}:{day.isoformat()}"


def back_rate_key(user_id: int) -> str:
    return f"nudge:back_rate:{user_id}"


async def mark_back(redis: Redis, part: str, user_id: int, at: datetime) -> None:
    """Упёрлась в `part`; вернётся в `at`. Ошибка Valkey не роняет отказ."""
    with contextlib.suppress(Exception):
        await redis.zadd(back_key(part), {str(user_id): at.timestamp()})


def silent_event(days: int) -> str | None:
    """Какой пуш молчащей на `days`-й день молчания; `None` — сегодня не её день."""
    if days == SILENT_FIRST:
        return "stylist:nudge"
    if days == SILENT_SECOND:
        return "today:nudge"
    if days > SILENT_SECOND and (days - SILENT_SECOND) % SILENT_EVERY == 0:
        n = (days - SILENT_SECOND) // SILENT_EVERY - 1
        return SILENT_ROTATION[n % len(SILENT_ROTATION)]
    return None
