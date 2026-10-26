"""Контракт «Сегодня» SWAP 2.0 (волна 1, `08-wave1-spec.md` §5). Источник правды для TS-зеркала
`mobile/src/types/today.ts`."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.shop import ShopProductCard
from app.schemas.wardrobe import LookRead

TodayScreen = Literal[
    "first_day",
    "first_day_meh",
    "no_photo",
    "no_photo_later",
    "day",
    "week",
    "wall",
    # Платная, бюджет «образа на ней» на неделю выбран: из любимых (или вещами), без кассы.
    "liked",
    "empty",
]


class TodayWeather(BaseModel):
    temp_c: float
    condition: str


class TodayShopSlot(BaseModel):
    """Вещь магазина в образе (§27): «Не хватает» или «к образу». Магазин, цена и «Реклама · erid»
    — в шторке по тапу; на экране только пэкшот и подпись."""

    role: Literal["missing", "to_look"]
    group_key: str | None
    product: ShopProductCard
    #: Подпись строки в «В образе». Без города (владелец 20.10): партнёры — интернет-магазины с
    #: доставкой, «в магазинах Москвы» обещало бы местный магазин, которого может не быть.
    where: str = "в магазинах"


class TodayLook(BaseModel):
    kind: Literal["onboarding", "daily", "week"]
    look: LookRead
    #: Подпись полосы «Что на тебе ›»: «3 твои · не хватает обуви», «1 твоя · 2 из отмеченного».
    composition: str
    #: Строка «почему так»: погода, что сверху и откуда вещи (`today_service.why_line`).
    why: str | None
    #: Состав словами для 9д: «Пальто, свитер и джинсы» (холст `TodayLoading`). `None` — слов нет.
    items_line: str | None = None
    tryon: Literal["ready", "pending", "failed", "none", "wall"]
    video_url: str | None = None
    reaction: Literal["like", "meh"] | None = None
    shop_slot: TodayShopSlot | None = None


class TodayWall(BaseModel):
    """Стена без кассы (§5.3): любимый образ на ней из кэша, каждый один раз."""

    hero_look_id: int | None
    hero_url: str | None
    hero_date: date | None
    #: Новая своя вещь ещё даст утро на ней (+1, до 2 сверху): только тогда стена зовёт «Сними свою
    #: вещь, и я примерю её на тебе» — иначе обещание было бы ложным (ux 19.10).
    can_earn: bool = False
    #: Чья героиня: любимый образ («Из любимых», «Ты выбрала его…») или образ входа, который она не
    #: выбирала («Твой первый образ», подпись только датой).
    hero_kind: Literal["liked", "onboarding"] | None = None
    #: Экран `liked`: с какого дня образы на ней вернутся (новая неделя бюджета). `None` — в этом
    #: сроке уже нет.
    next_at: date | None = None


class TodayOut(BaseModel):
    date: date
    city: str | None
    weather: TodayWeather | None
    screen: TodayScreen
    source: Literal["fresh", "favorite", "flatlay"]
    look: TodayLook | None
    #: Первое открытие дня с готовым кадром: проявление 600 мс, кнопки через 400 мс.
    reveal: bool
    #: Показать строку П4 «Утренний образ пушем?».
    push_row: bool
    #: Последнее бесплатное утро: строка «В следующий раз образ на тебе станет подпиской».
    wall_hint: bool
    wall: TodayWall | None = None


class TodayAlternative(BaseModel):
    look: LookRead


class PushRowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["shown", "dismissed", "enabled"]
