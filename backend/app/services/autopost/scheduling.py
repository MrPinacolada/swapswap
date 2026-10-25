"""Когда одобренный пост уходит в канал (спека tg-autopost §5). Чистые функции.

- окно публикаций 09:00–21:00 МСК; одобрен вне окна → в начало следующего окна;
- между любыми двумя автопостами не меньше 2 часов; посты, которые люди публикуют руками, не
  учитываются (мы о них не знаем);
- образ дня идёт первым в своём дне: пока образ дня D не ушёл (черновик или одобрен), пост
  рубрики этого дня встаёт не раньше слота образа + интервал. Образ без одобрения держит слот
  09:00;
- в момент отправки пост рубрики ждёт неушедший образ своего дня только до 15:00 МСК
  (`LOOK_PRIORITY_UNTIL_HOUR`): дальше образ, который так и не одобрили, канал не держит.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

MSK = timedelta(hours=3)
#: До этого часа МСК пост рубрики в момент отправки уступает неушедшему образу своего дня.
LOOK_PRIORITY_UNTIL_HOUR = 15


@dataclass(frozen=True)
class Window:
    start_hour: int = 9
    end_hour: int = 21
    gap: timedelta = timedelta(hours=2)


def msk_date(at: datetime) -> date:
    return (at.astimezone(UTC) + MSK).date()


def msk_at(d: date, hour: int, minute: int = 0) -> datetime:
    """Момент `d hh:mm` по Москве в UTC."""
    return datetime.combine(d, time(0, 0), tzinfo=UTC) + timedelta(hours=hour, minutes=minute) - MSK


def _into_window(t: datetime, w: Window) -> datetime:
    d = msk_date(t)
    start = msk_at(d, w.start_hour)
    end = msk_at(d, w.end_hour)
    if t < start:
        return start
    if t > end:
        return msk_at(d + timedelta(days=1), w.start_hour)
    return t


def yields_to_look(now: datetime, *, look_pending: bool) -> bool:
    """Пост рубрики в момент отправки ждёт образ своего дня: он ещё не ушёл (черновик или
    одобрен) и по Москве раньше 15:00. После 15:00 рубрика идёт без оглядки на образ."""
    msk = now.astimezone(UTC) + MSK
    return look_pending and msk.hour < LOOK_PRIORITY_UNTIL_HOUR


def look_priority_cutoff(d: date) -> datetime:
    """15:00 МСК дня `d` — после этого момента пост рубрики не ждёт образ."""
    return msk_at(d, LOOK_PRIORITY_UNTIL_HOUR)


def slot(
    *,
    now: datetime,
    taken: Iterable[datetime],
    w: Window,
    earliest: datetime | None = None,
    look_hold: dict[date, datetime] | None = None,
) -> datetime:
    """Ближайший момент ≥ `now` (и ≥ `earliest`) в окне, отстоящий от каждого из `taken` не
    меньше чем на `w.gap`.

    `look_hold` — день → момент, который держит образ дня этого дня (его `scheduled_for`, а у
    неодобренного — начало окна). Пост в такой день встаёт не раньше этого момента + интервал.
    """
    busy = sorted(taken)
    t = max(now, earliest) if earliest is not None else now
    t = t.replace(second=0, microsecond=0) + (
        timedelta(minutes=1) if t.second or t.microsecond else timedelta(0)
    )
    # Потолок итераций: каждый шаг сдвигает t вперёд минимум на минуту; 2000 шагов — это
    # недели вперёд, до них при живых данных дело не доходит.
    for _ in range(2000):
        t = _into_window(t, w)
        if look_hold:
            hold = look_hold.get(msk_date(t))
            if hold is not None and t < hold + w.gap:
                t = hold + w.gap
                continue
        clash = next((b for b in busy if abs(t - b) < w.gap), None)
        if clash is None:
            return t
        t = clash + w.gap
    return t
