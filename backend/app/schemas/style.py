"""Контракт вкладки «Стиль»: мудборд-анкета и стиль-профиль (SWAP 2.0, волна 3, `14-wave3-spec.md`
шаги 2–3). Источник правды для TS-зеркала `mobile/src/types/style.ts`."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.shop import ShopProductCard

BoardVerdict = Literal["like", "no", "unsure"]
BoardStatus = Literal["me", "want", "pretty"]
MehReason = Literal["colors", "mood", "common", "items", "other"]


class StyleRefineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plant: str | None = Field(default=None, max_length=24)
    place: list[str] | None = Field(default=None, max_length=2)


class StyleAnswersIn(BaseModel):
    """Раздел ответов приходит целиком; доски и статусы сливаются по ключу доски, чтобы ответы
    с двух устройств не затирали друг друга."""

    model_config = ConfigDict(extra="forbid")

    boards: dict[str, BoardVerdict] | None = None
    status: dict[str, BoardStatus] | None = None
    words: list[str] | None = Field(default=None, max_length=3)
    avoid: list[str] | None = Field(default=None, max_length=8)
    colors: list[str] | None = Field(default=None, max_length=3)
    animal: str | None = Field(default=None, max_length=24)
    refine: StyleRefineIn | None = None
    reaction: Literal["like", "meh"] | None = None
    meh: list[MehReason] | None = Field(default=None, max_length=5)
    words_override: dict[Literal["1", "2", "3"], str] | None = None


class StylePaletteRead(BaseModel):
    hex: str
    name: str


class StyleBoardRead(BaseModel):
    n: int
    title: str
    img: str
    #: Первые три цвета паспорта доски — полоска «Пока вижу …» растёт на клиенте (M1).
    palette: list[StylePaletteRead] = []


class StyleOptionRead(BaseModel):
    key: str
    label: str
    img: str | None = None
    hex: str | None = None


class StyleChipRead(BaseModel):
    key: str
    label: str
    #: `attr` — узнаём надёжно; `stem` — по названию, «стараюсь не предлагать».
    detect: Literal["attr", "stem"]


class StyleProfileRead(BaseModel):
    words: list[str]
    palette: list[StylePaletteRead]
    avoid: list[StyleChipRead]
    reaction: Literal["like", "meh"] | None = None
    #: Плитки слота коллажа до волны 5: её понравившиеся доски (заглушка, решение 20.10).
    boards: list[StyleBoardRead]
    #: M11б «Вместо …»: варианты для каждого из трёх слов («1», «2», «3») — слова её досок,
    #: настроения её стиля, имена её палитры. Без текущего слова.
    alternatives: dict[str, list[str]] = {}


class StyleRead(BaseModel):
    stage: Literal["empty", "partial", "built"]
    seen: int
    total: int
    deck: list[StyleBoardRead]
    refine_deck: list[StyleBoardRead]
    words: list[StyleOptionRead]
    avoid: list[StyleChipRead]
    colors: list[StyleOptionRead]
    #: Предзаполнение веера по её вещам и сердечкам (ключи цветов, не больше двух).
    prefill_colors: list[str]
    animals: list[StyleOptionRead]
    plants: list[StyleOptionRead]
    places: list[StyleOptionRead]
    answers: dict[str, Any]
    rev: int
    profile: StyleProfileRead | None = None


class StyleNitPrefRead(BaseModel):
    axis: str
    value: str
    polarity: Literal["like", "dislike"]
    #: «не предлагаю: каблуки», «люблю: зелёный».
    label: str


StyleTasteKey = Literal["likes", "skips", "today", "shelf", "tryons", "outs"]


class StyleTasteRowRead(BaseModel):
    key: StyleTasteKey
    title: str
    words: list[str]


class StyleExplainRead(BaseModel):
    """«Что учитываю в образах» (10г, `14-wave3-spec.md` 4.4). Пустое — строка скрыта. Даты
    рождения здесь нет никогда: только знак словами."""

    palette: list[StylePaletteRead]
    #: Три слова мудборда; пусто — мудборд не собран.
    words: list[str]
    #: «Скорпион, Венера в Весах» или «Скорпион»; `None` — знака нет.
    sign: str | None
    #: Её «не хочу»; `detect=stem` — «стараюсь не предлагать».
    avoid: list[StyleChipRead]
    saved: int
    hidden: int
    own_items: int
    #: Подпись размера верха («44»), если указан.
    size: str | None
    has_photo: bool
    city: str | None
    #: Волна 4, 7.5: «Из разговоров с Нитью» — сказанное о вкусе, свежее первым.
    nit: list[StyleNitPrefRead] = []
    #: Волна 4, 7.3: что ещё знает подбор и видит Нить (`services/taste_context.py`). Пустая
    #: строка не приходит.
    taste: list[StyleTasteRowRead] = []


class StarsItemRead(BaseModel):
    """Вещь «Из твоего, как любит …»: своя — с меткой «Твоя», добавленная из магазина — без."""

    id: int
    image: str
    own: bool


class StarsMissingRead(BaseModel):
    """«Не хватает кожаной юбки · Есть в магазинах-партнёрах»: герой из каталога."""

    caption: str
    product: ShopProductCard


class StarsCardRead(BaseModel):
    """Карта знака (Z2 / Z2а / Z2б, `14-wave3-spec.md` 1.6). Даты рождения нет: только знак."""

    sign: str
    glyph: str
    name: str
    #: «Скорпиона» — «Покажу, что в ней от Скорпиона» (Z2а).
    name_gen: str
    #: «С 23 октября по 21 ноября» — даты знака, не её.
    dates: str
    #: «Венера в Весах»; `None` — без года или выбор на границе не сделан.
    venus: str | None
    archetype: str
    venus_line: str | None
    palette: list[str]
    palette_words: str
    items: list[StarsItemRead]
    #: Z2а — в Шкафу нет вещей вовсе; Z2б — вещи есть, под знак ничего (`items` пуст).
    wardrobe_empty: bool
    missing: StarsMissingRead | None
    #: «Примерить на себе» (шаг 5): кнопка видна, только если примерка героя доступна.
    can_tryon: bool
    #: Волна 4, шаг 8: только в Z2б — её своя вещь с лучшим счётом под знак, если он не ниже
    #: порога `near` («ближе всего, но не совсем»). Иначе `None`.
    closest: StarsItemRead | None = None


class StyleShopRead(BaseModel):
    """«Вещи в твоём направлении · из магазинов ›» на результате мудборда: две тихие плитки."""

    items: list[ShopProductCard]
