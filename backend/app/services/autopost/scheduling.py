"""Когда одобренный пост уходит в канал (спека tg-autopost §5). Чистые функции.

- окно публикаций 09:00–21:00 МСК; одобрен вне окна → в начало следующего окна;
- между любыми двумя автопостами (образ и сделки вместе) не меньше 2 часов; посты, которые люди
  публикуют руками, не учитываются (мы о них не знаем);
- образ дня идёт первым в своём дне: сделка дня D не встаёт раньше начала окна + интервал
  (11:00 МСК: 09:00 за образом), даже если образа ещё нет; пока образ дня D не ушёл (черновик
  или одобрен), сделка этого дня встаёт не раньше слота образа + интервал. Образ без одобрения
  держит слот 09:00;
- в момент отправки сделка ждёт неушедший образ своего дня только до 15:00 МСК
  (`LOOK_PRIORITY_UNTIL_HOUR`): дальше образ, который так и не одобрили, канал не держит.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

MSK = timedelta(hours=3)
#: До этого часа МСК сделка в момент отправки уступает неушедшему образу своего дня (tester M-2).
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


def day_start(d: date, w: Window, *, deal: bool = False) -> datetime:
    """Самый ранний момент дня `d` для поста. У сделки — начало окна + интервал: первый слот
    дня (09:00) держится за образом дня, есть он уже или ещё нет."""
    start = msk_at(d, w.start_hour)
    return start + w.gap if deal else start


def _into_window(t: datetime, w: Window, deal: bool) -> datetime:
    d = msk_date(t)
    start = day_start(d, w, deal=deal)
    end = msk_at(d, w.end_hour)
    if t < start:
        return start if start <= end else day_start(d + timedelta(days=1), w, deal=deal)
    if t > end:
        return day_start(d + timedelta(days=1), w, deal=deal)
    return t


def deal_yields_to_look(now: datetime, *, look_pending: bool) -> bool:
    """Сделка в момент отправки ждёт образ своего дня: он ещё не ушёл (черновик или одобрен) и
    по Москве раньше 15:00. После 15:00 сделки идут без оглядки на образ."""
    msk = now.astimezone(UTC) + MSK
    return look_pending and msk.hour < LOOK_PRIORITY_UNTIL_HOUR


def look_priority_cutoff(d: date) -> datetime:
    """15:00 МСК дня `d` — после этого момента сделка дня не ждёт образ."""
    return msk_at(d, LOOK_PRIORITY_UNTIL_HOUR)


def slot(
    *,
    now: datetime,
    taken: Iterable[datetime],
    w: Window,
    earliest: datetime | None = None,
    look_hold: dict[date, datetime] | None = None,
    deal: bool = False,
) -> datetime:
    """Ближайший момент ≥ `now` (и ≥ `earliest`) в окне, отстоящий от каждого из `taken` не
    меньше чем на `w.gap`.

    `look_hold` — для сделок: день → момент, который держит образ дня этого дня (его
    `scheduled_for`, а у неодобренного — начало окна). Сделка в такой день встаёт не раньше
    этого момента + интервал.

    `deal` — пост о сделке: день начинается с начала окна + интервал (`day_start`).
    """
    busy = sorted(taken)
    t = max(now, earliest) if earliest is not None else now
    t = t.replace(second=0, microsecond=0) + (
        timedelta(minutes=1) if t.second or t.microsecond else timedelta(0)
    )
    # Потолок итераций: каждый шаг сдвигает t вперёд минимум на минуту; 2000 шагов — это
    # недели вперёд, до них при живых данных дело не доходит.
    for _ in range(2000):
        t = _into_window(t, w, deal)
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
