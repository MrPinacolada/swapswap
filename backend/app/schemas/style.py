"""Контракт вкладки «Стиль»: мудборд-анкета и стиль-профиль (SWAP 2.0, волна 3, `14-wave3-spec.md`
шаги 2–3). Источник правды для TS-зеркала `mobile/src/types/style.ts`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.shop import ShopProductCard

BoardVerdict = Literal["like", "no", "unsure"]
BoardStatus = Literal["me", "want", "pretty"]
MehReason = Literal["colors", "mood", "common", "items", "not_me", "other"]


class StyleRefineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plant: str | None = Field(default=None, max_length=24)
    place: list[str] | None = Field(default=None, max_length=2)
    #: Своя фраза (M9, волна 5): до 60 знаков; в генерацию — только образами (2.2).
    phrase: str | None = Field(default=None, max_length=60)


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


# ── Волна 5: коллаж мудборда (`21-wave5-spec.md` шаги 1, 5, 8, 9) ──────────────────────────────

#: `try` — «Ещё три направления» (текст 2 теста 4, мудборд v4).
CollageTrigger = Literal["first", "rebuild", "meh", "refine", "try"]
CollageReason = Literal[
    "colors",
    "mood",
    "common",
    "not_me",
    "other",
    "plant",
    "place",
    "phrase",
    "boards",
    "face",
    "no_face",
]


class StyleCollageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Ключ повтора с клиента: тот же — та же сборка (200), без второй генерации.
    req_id: str = Field(min_length=8, max_length=36, pattern=r"^[A-Za-z0-9-]+$")
    trigger: CollageTrigger
    reason: CollageReason | None = None


class MoodBoardRead(BaseModel):
    """Мудборд тройки v4: по порядку, название и строка — из замысла."""

    n: int
    status: Literal["pending", "done", "failed"]
    title: str | None = None
    line: str | None = None
    #: Подписанная ссылка — у готового мудборда.
    image_url: str | None = None
    width: int | None = None
    height: int | None = None


class StyleCollageRead(BaseModel):
    build_id: int
    status: Literal["queued", "building", "done", "failed"]
    step: Literal["prompt", "plan", "draw", "check"] | None = None
    #: Готовый коллаж — подписанная ссылка.
    image_url: str | None = None
    width: int | None = None
    height: int | None = None
    #: Коллаж рисовали с её фото (согласие `mood_face`).
    face: bool = False
    #: Согласие было, но фото не ушло: `child` / `many` / `none` — проверка снимка (2.5).
    face_skip: str | None = None
    #: Метка ИИ — коллаж всегда сгенерирован (шаг 2.9).
    ai: bool = True
    #: Ответы поменялись после старта сборки.
    stale: bool = False
    #: Есть прежняя готовая сборка — «Вернуть прежний».
    has_prev: bool = False
    #: v4: тройка мудбордов (пусто у прежних коллажей).
    boards: list[MoodBoardRead] = Field(default_factory=list)
    #: v4: вердикт по каждому её фото (`ok` / `not_alone` / `minor` / `no_face` / `no_figure` /
    #: `unclear`) — «фото N не подошло, замени».
    photos: dict[str, str] = Field(default_factory=dict)
    error: str | None = None
    gen_left: int | None = None
    gen_next_at: datetime | None = None


class StyleCollageFailRead(BaseModel):
    build_id: int
    error: str | None = None


class StyleCollageStateRead(BaseModel):
    """`GET /style/collage`: живая сборка, иначе последняя готовая, иначе `null`; плюс решение
    по её фото (`face_consent`: `null` — ещё не решала, экран M10⁰) и запас сборок."""

    collage: StyleCollageRead | None = None
    face_consent: bool | None = None
    has_body_photo: bool = False
    gen_left: int | None = None
    gen_next_at: datetime | None = None
    #: Последняя неудачная сборка — M10 по ней узнаёт причину своего сбоя, когда `collage` уже
    #: прежний готовый (пауза сервиса — не общий «Не собрался», tester 22.10 L-9).
    last_failed: StyleCollageFailRead | None = None


class StyleShareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["mood", "stars"]


class StyleShareRead(BaseModel):
    url: str
    expires_in: int
    #: На картинке её лицо — клиент показывает предупреждение (гейт legal 22.10).
    face: bool = False


class MoodReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    build_id: int
    reason: Literal["not_me", "indecent", "someone_else", "other"]
    comment: str | None = Field(default=None, max_length=300)


class MoodFaceConsentIn(BaseModel):
    """Экран M10⁰ и переключатель на M11: `granted` — «Разрешить» / «Без моего фото»."""

    model_config = ConfigDict(extra="forbid")

    granted: bool
    #: Была галочкой «на фото я одна»; с 22.10 галочки на экране нет (владелец), поле принимается
    #: и не проверяется — что на снимке один взрослый, проверяет `body_check` перед отправкой.
    only_me: bool = False
    platform: Literal["android", "ios", "web"] | None = None


class AdminMoodReportItem(BaseModel):
    id: int
    created_at: datetime
    build_id: int
    reason: str
    comment: str | None
    image_url: str | None
    #: На коллаже её лицо, а смотрит не супер-админ: ссылки нет (владелец 23.10, как D-182).
    image_hidden: bool = False
    face_used: bool
    model: str | None
    status: str
    reviewed_at: datetime | None
    note: str | None


class AdminMoodReportList(BaseModel):
    items: list[AdminMoodReportItem]
    total: int
    page: int
    limit: int


class AdminMoodReportResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["reviewed", "actioned"]
    note: str | None = Field(default=None, max_length=500)


# ── Анкета v4 (тест 4, SPEC мудборда v4 шаг 1) ────────────────────────────────────────────────


class StyleV4StyleRead(BaseModel):
    id: str
    core: bool
    name: str
    words: list[str]
    pal: list[str]
    #: Картинка «четыре образа» 1000×~520 (публичный `style4/` на S3).
    img: str


class StyleV4QuestionRead(BaseModel):
    id: str
    text: str
    max: int
    options: list[str]


class StyleV4ColorRead(BaseModel):
    name: str
    hex: str


class StyleV4CatalogRead(BaseModel):
    react: list[StyleOptionRead]
    styles: list[StyleV4StyleRead]
    questions: list[StyleV4QuestionRead]
    lengths: list[str]
    heel: list[str]
    metal: list[str]
    colors: list[StyleV4ColorRead]


class StyleV4Read(BaseModel):
    catalog: StyleV4CatalogRead
    answers: dict[str, Any]
    #: Первый неотвеченный стиль по её порядку — куда вернуть после закрытия приложения.
    next_style: str | None
    styles_done: bool
    rev: int
    profile: StyleProfileRead | None = None


class StyleV4AnswersIn(BaseModel):
    """Частичное сохранение шага. Ключи и значения проверяет `style_v4.merge` по каталогу; здесь —
    только потолки размера (иначе тысячи ключей копились бы в JSONB, гейт 21.10 M-3)."""

    model_config = ConfigDict(extra="forbid")

    order: list[str] | None = Field(default=None, max_length=28)
    r: dict[str, str | None] | None = Field(default=None, max_length=28)
    tok: dict[str, dict[str, str | None]] | None = Field(default=None, max_length=28)
    q: dict[str, list[str]] | None = Field(default=None, max_length=7)
    open: str | None = Field(default=None, max_length=300)
    lim: dict[str, Any] | None = Field(default=None, max_length=8)
