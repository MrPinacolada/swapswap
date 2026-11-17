"""Что человеку положено и сколько осталось (SWAP 2.0, волна 0, спека §2.2).

Зеркалится TS-типом `Features` в мобилке (`mobile/src/types/features.ts`); менять парой. Клиент
только показывает: числа считает сервер (`services/entitlements_view.py`).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class Features(BaseModel):
    plan: Literal["free", "basic", "pro"]
    #: Конец оплаченного периода; у бесплатных — `None`.
    period_end: datetime | None = None
    #: Образ на ней: осталось вызовов в текущем допуске (у платных — темпом по неделям).
    look_left: int
    #: Когда допуск образа снова вырастет («покажу на тебе с…»); `None` — не ждёт.
    look_next_at: datetime | None = None
    #: Бесплатные утра «образ на ней» (стена — на нуле); у платных — `None`.
    on_me_openings_left: int | None = None
    #: Когда у бесплатной снова будет образ на своём фото (местный понедельник); есть, только
    #: когда на этой неделе он уже был (SPEC-2, шаг 5).
    look_on_me_next_at: date | None = None
    #: Бесплатная ещё не взяла награду недели: новая своя вещь даст образ на фото на этой неделе
    #: (ссылка «Снять вещь» на шторке исчерпания, SPEC-2, шаг 6). У платных всегда `false`.
    look_bonus_open: bool = False
    #: Когда у бесплатной снова будут примерки (конец 30-дневного окна, UTC); есть, только когда
    #: в окне их не осталось (SPEC-2, шаг 6).
    tryon_next_at: datetime | None = None
    #: Бесплатные образы на фото и примерки сегодня на паузе у всех: суточный предохранитель или
    #: выключатель (SPEC-2, шаг 8). Шторка исчерпания говорит «завтра снова будут».
    free_paused: bool = False
    #: Пора показать стену: бесплатные утра кончились.
    wall: bool = False
    #: Последнее бесплатное утро — вечером накануне закрываемое предупреждение.
    wall_tomorrow: bool = False
    #: Счётчик на кнопке примерки (вызовы): осталось из всего за период.
    tryon_left: int
    tryon_total: int
    #: Первая бесплатная попытка «образ под знак на себе»; у платных — `None` (входит в примерки).
    tryon_sign_left: int | None = None
    #: Живые ответы Нити: осталось на сегодня (местные сутки); `None` — без потолка (Pro).
    stylist_left: int | None = None
    #: Сколько живых ответов даётся в сутки; `None` — без потолка (Pro).
    stylist_total: int | None = None
    #: Когда лимит Нити обновится (UTC); `None` — лимита нет.
    stylist_reset_at: datetime | None = None
    video_left: int = 0
    #: Когда можно пересобрать мудборд; `None` — ещё не собран или уже можно.
    mood_rebuild_at: datetime | None = None
    queue_priority: bool = False
    #: Волна 6 (2.2): оплаченный вперёд срок — тариф и границы; денег и цен здесь нет (M-7).
    next_plan: Literal["basic", "pro"] | None = None
    next_starts_at: datetime | None = None
    next_period_end: datetime | None = None
    #: До конца ≤ 3 дней и следующий срок не оплачен — плашка «Basic до 12 ноября».
    access_ends_soon: bool = False
    #: Можно ли оплатить ещё срок вперёд (горизонт — один срок); переход на Pro — всегда.
    can_buy_ahead: bool = True
    #: Остаток пакетов примерок D-55 в вызовах: остаток на экране = бюджет + пакеты (BA).
    tryon_wallet: int = 0
    #: Старый остаток пакетов образов: ими ещё можно примерить образ (D-189).
    look_wallet: int = 0
    #: Доступ сейчас продаётся (флаг и касса): показывать ли кнопки доступа. Без цен — для iOS тоже.
    access_on: bool = False
    #: Бесплатный Шкаф заполнен (D-189): новая вещь сразу открывает экран доступа, без съёмки.
    wardrobe_full: bool = False
    #: Срок кончился за последние сутки, нового нет — строка «Доступ Basic закончился» на «Сегодня».
    ended_plan: Literal["basic", "pro"] | None = None
    #: SWAP 2.0, волна 1 (§2.1): пройти онбординг 2.0 (`users.onboarding_version` < 3).
    onboarding2_required: bool = False
