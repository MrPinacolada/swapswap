"""Контракт анкеты «Твой мудборд» v2.4 (D-182, спека `docs/research/mood-2026-10-10/v2-4/`).

Источник правды — здесь; лендинг и CRM зеркалят формы вручную (no shared package). Ответы не
пишутся как есть: каждый раздел проверяется закрытой схемой (ключи, коды вариантов из
`services/moodboard_vocab.py`, длины). Кривой раздел даёт 422 `validation_error` до обработчика и
ничего не сохраняет.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services import moodboard_vocab as vocab
from app.services.acquisition_service import TERM_LIMIT, UTM_LIMIT, clip, normalize_click_id

_TELEGRAM_RE = re.compile(r"^@?[a-zA-Z0-9_]{5,32}$")
# Простая проверка (спека §4): что-то@что-то.что-то, без пробелов. Настоящую проверку делает
# оператор, когда пишет человеку. Security L-4: почта уходит в CRM и в `mailto:` — `?&#`
# подмешали бы в ссылку свои параметры (`?cc=…&body=…`), `<>"` ломают разметку вокруг; вместе
# с ними запрещены пробелы и управляющие символы (NUL Postgres не примет вовсе).
_EMAIL_CHAR = r"[^@\s?&#<>\"\x00-\x1f\x7f]"
_EMAIL_RE = re.compile(rf"^{_EMAIL_CHAR}+@{_EMAIL_CHAR}+\.{_EMAIL_CHAR}+$")

TEXT_MAX = 300
OWN_MAX = 100

#: Слоты фото = `moodboard_vocab.PHOTO_KINDS`: анфас и второй портрет, оба необязательны.
PhotoKind = Literal["front", "second"]


def _db_unsafe(value: Any) -> bool:
    """Строка, которую Postgres не запишет: NUL (`text` и JSONB его не принимают) или одиночный
    суррогат из `\\ud800`-экранирования JSON (asyncpg не закодирует его в UTF-8). Обход по
    вложенным спискам и словарям, ключи тоже проверяются."""
    if isinstance(value, str):
        if "\x00" in value:
            return True
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return True
        return False
    if isinstance(value, dict):
        return any(_db_unsafe(k) or _db_unsafe(v) for k, v in value.items())
    if isinstance(value, list | tuple):
        return any(_db_unsafe(v) for v in value)
    return False


class _DbSafeInput(BaseModel):
    """Входные тела публичных ручек. Tester L1: NUL в любом текстовом поле доезжал до коммита и
    падал там 500 (`invalid byte sequence … 0x00`); теперь это 422 `validation_error` до
    обработчика. Проверка одна на всё тело, `before`: ни одно поле не проскочит мимо, включая
    будущие."""

    @model_validator(mode="before")
    @classmethod
    def _reject_db_unsafe(cls, data: Any) -> Any:
        if _db_unsafe(data):
            raise ValueError("Недопустимый символ в тексте.")
        return data


class _Strict(BaseModel):
    """Разделы ответов: лишний ключ = 422, а не молча сохранённый мусор."""

    model_config = ConfigDict(extra="forbid")


def _clean_text(value: str | None) -> str:
    return (value or "").strip()


def _clean_optional(value: str | None) -> str | None:
    text = _clean_text(value)
    return text or None


def _unique(values: list[Any], what: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"{what}: повтор.")


def _codes(values: list[str], allowed: dict[str, Any] | frozenset[str], what: str) -> list[str]:
    """Коды вариантов: только из справочника, без повторов."""
    if any(v not in allowed for v in values):
        raise ValueError(f"{what}: нет такого варианта.")
    _unique(values, what)
    return values


def _code(value: str | None, allowed: dict[str, Any], what: str) -> str | None:
    if value is not None and value not in allowed:
        raise ValueError(f"{what}: нет такого варианта.")
    return value


# ---- Разделы ответов v2.4 --------------------------------------------------------------------
#
# Любой вопрос можно пропустить (анкета v2.4, правило 1): все поля необязательные. Нормализация
# вместо отказа там, где отказ терял бы ответ из-за хвоста прошлого выбора: уточнение «своё» без
# варианта «своё», контексты при реакции без контекстов и т. п. обнуляются.


class StyleAnswer(_Strict):
    """Шаг 2: реакция на направление, когда так одеваться, что нравится и что нет."""

    n: int = Field(ge=1, le=14)
    reaction: str | None = None
    occasions: list[str] = Field(default_factory=list, max_length=len(vocab.OCCASIONS))
    occasion_other: str | None = Field(default=None, max_length=OWN_MAX)
    wearing: str | None = None
    liked: str = Field(default="", max_length=TEXT_MAX)
    disliked: str = Field(default="", max_length=TEXT_MAX)

    @field_validator("liked", "disliked")
    @classmethod
    def _text(cls, v: str) -> str:
        return _clean_text(v)

    @model_validator(mode="after")
    def _rules(self) -> StyleAnswer:
        _code(self.reaction, vocab.REACTIONS, "Реакция")
        _code(self.wearing, vocab.WEARING, "Ношу ли")
        _codes(self.occasions, vocab.OCCASIONS, "Когда")
        if self.reaction not in vocab.REACTIONS_WITH_OCCASIONS:
            self.occasions = []
        if self.reaction != "self_style":
            self.wearing = None
        self.occasion_other = (
            _clean_optional(self.occasion_other) if "other" in self.occasions else None
        )
        return self


class DetailsAnswers(_Strict):
    """Шаг 2б: форма, фактура, декор."""

    form: str | None = None
    texture: str | None = None
    decor: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> DetailsAnswers:
        for dim, (label, options) in vocab.DETAILS.items():
            _code(getattr(self, dim), options, label)
        return self


class SelfAnswer(_Strict):
    """Один вопрос S1–S7: выбранные коды, «своё», для S2 «где именно», для S7 «что уже слишком»."""

    options: list[str] = Field(default_factory=list, max_length=12)
    own: str | None = Field(default=None, max_length=OWN_MAX)
    where: list[str] = Field(default_factory=list, max_length=len(vocab.S2_WHERE))
    too_much: str | None = Field(default=None, max_length=TEXT_MAX)


class SelfAnswers(_Strict):
    """Шаг 3: семь независимых вопросов. Никаких полюсов и победителей (v2.4, шаг 3)."""

    S1: SelfAnswer | None = None
    S2: SelfAnswer | None = None
    S3: SelfAnswer | None = None
    S4: SelfAnswer | None = None
    S5: SelfAnswer | None = None
    S6: SelfAnswer | None = None
    S7: SelfAnswer | None = None

    @model_validator(mode="after")
    def _rules(self) -> SelfAnswers:
        for key, q in vocab.SELF.items():
            a: SelfAnswer | None = getattr(self, key)
            if a is None:
                continue
            _codes(a.options, q.options, key)
            if q.max_choices is not None and len(a.options) > q.max_choices:
                raise ValueError(f"{key}: не больше {q.max_choices}.")
            if len(a.options) > 1 and q.exclusive & set(a.options):
                raise ValueError(f"{key}: этот вариант выбирается один.")
            a.own = _clean_optional(a.own) if vocab.OWN in a.options else None
            if key == "S2":
                _codes(a.where, vocab.S2_WHERE, "Где именно")
            else:
                a.where = []
            a.too_much = _clean_optional(a.too_much) if key == "S7" else None
        return self


class PlaceAnswer(_Strict):
    """Шаг 4: место со своей разновидностью, смыслом, атмосферой и тем, что в нём главное."""

    space: str
    variety: str | None = None
    own: str | None = Field(default=None, max_length=OWN_MAX)
    relevance: str | None = None
    atmosphere: str | None = None
    atmosphere_own: str | None = Field(default=None, max_length=OWN_MAX)
    main: list[str] = Field(default_factory=list, max_length=len(vocab.PLACE_MAIN))
    main_other: str | None = Field(default=None, max_length=OWN_MAX)

    @model_validator(mode="after")
    def _rules(self) -> PlaceAnswer:
        if self.space not in vocab.SPACES:
            raise ValueError("Нет такого места.")
        varieties = vocab.SPACES[self.space][1]
        if self.variety is not None and self.variety not in varieties and self.variety != vocab.OWN:
            raise ValueError("Нет такой разновидности у этого места.")
        self.own = _clean_optional(self.own) if self.variety == vocab.OWN else None
        _code(self.relevance, vocab.RELEVANCE_PLACE, "Смысл места")
        _code(self.atmosphere, vocab.ATMOSPHERES, "Атмосфера")
        self.atmosphere_own = (
            _clean_optional(self.atmosphere_own) if self.atmosphere == vocab.OWN else None
        )
        _codes(self.main, vocab.PLACE_MAIN, "Что главное")
        self.main_other = _clean_optional(self.main_other) if "other" in self.main else None
        return self


class ColorPick(_Strict):
    """Любимый оттенок: код из палитры или свой текст — одно из двух."""

    slug: str | None = None
    own: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _rules(self) -> ColorPick:
        self.own = _clean_optional(self.own)
        if (self.slug is None) == (self.own is None):
            raise ValueError("Оттенок: код из палитры или свой текст.")
        _code(self.slug, vocab.COLORS, "Оттенок")
        return self


class ComparisonAnswer(_Strict):
    """Быстрое сравнение у лица (v2.3): иллюстрация, не тест на цветотип."""

    id: str
    answer: str | None = None
    noticed: str = Field(default="", max_length=TEXT_MAX)
    confidence: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> ComparisonAnswer:
        _code(self.id, vocab.COMPARISONS, "Сравнение")
        _code(self.answer, vocab.COMPARISON_ANSWERS, "Ответ сравнения")
        _code(self.confidence, vocab.CONFIDENCE, "Уверенность")
        self.noticed = _clean_text(self.noticed)
        return self


class ColorsAnswers(_Strict):
    """Шаг 5: любимые оттенки отдельно от наблюдений у лица (v2.4, шаг 5)."""

    favorite: list[ColorPick] = Field(default_factory=list, max_length=vocab.FAVORITE_COLORS_MAX)
    avoid: str = Field(default="", max_length=TEXT_MAX)
    comparisons: list[ComparisonAnswer] = Field(
        default_factory=list, max_length=len(vocab.COMPARISONS)
    )
    observations: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _rules(self) -> ColorsAnswers:
        _unique([(c.slug, c.own) for c in self.favorite], "Любимые оттенки")
        _unique([c.id for c in self.comparisons], "Сравнения")
        for key, value in self.observations.items():
            if key not in vocab.OBSERVATIONS:
                raise ValueError("Нет такого наблюдения.")
            _code(value, vocab.OBSERVATIONS[key][1], vocab.OBSERVATIONS[key][0])
        self.avoid = _clean_text(self.avoid)
        return self


class PhotoAnswers(_Strict):
    """Шаг 6: разрешение вставить фото в финальный мудборд. Без него фото в пакет не идёт."""

    portrait_use: bool = False


class AnimalPick(_Strict):
    slug: str
    # Тип кошки (код `CAT_TYPES`) или свободный текст уточнения; None — уточнение пропущено.
    type: str | None = Field(default=None, max_length=OWN_MAX)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if v not in vocab.ANIMALS:
            raise ValueError("Нет такого животного.")
        return v

    @field_validator("type")
    @classmethod
    def _type(cls, v: str | None) -> str | None:
        return _clean_optional(v)


class AnimalsAnswers(_Strict):
    """Шаг 7: «Это я» и «Хочу такой образ» до двух, своё животное, «Никого», признаки."""

    me: list[AnimalPick] = Field(default_factory=list, max_length=2)
    wish: list[AnimalPick] = Field(default_factory=list, max_length=2)
    own: str | None = Field(default=None, max_length=60)
    none: bool = False
    features: list[str] = Field(default_factory=list, max_length=3)
    feature_other: str | None = Field(default=None, max_length=OWN_MAX)
    text: str = Field(default="", max_length=TEXT_MAX)

    @field_validator("own", "feature_other")
    @classmethod
    def _optional(cls, v: str | None) -> str | None:
        return _clean_optional(v)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        return _clean_text(v)

    @model_validator(mode="after")
    def _rules(self) -> AnimalsAnswers:
        _codes(self.features, vocab.ANIMAL_FEATURES, "Признаки")
        _unique([p.slug for p in self.me], "«Это я»")
        _unique([p.slug for p in self.wish], "«Хочу такой образ»")
        # Tester M3: одно животное в обоих списках — противоречие. Отказ, а не нормализация:
        # какой из двух выборов верный, знает только человек.
        if {p.slug for p in self.me} & {p.slug for p in self.wish}:
            raise ValueError("Одно животное не может быть и «Это я», и «Хочу такой образ».")
        if self.none and (self.me or self.wish or self.own):
            raise ValueError("«Никого» не выбирается вместе с животными.")
        if "other" not in self.features:
            self.feature_other = None
        return self


class PlantPick(_Strict):
    """Шаг 8: выбранное растение. Смысл задаётся только выбранным (v2.4)."""

    slug: str
    relevance: str | None = None
    refine: list[str] = Field(default_factory=list, max_length=len(vocab.PLANT_REFINE))
    text: str = Field(default="", max_length=TEXT_MAX)

    @model_validator(mode="after")
    def _rules(self) -> PlantPick:
        if self.slug not in vocab.PLANTS:
            raise ValueError("Нет такого растения.")
        _code(self.relevance, vocab.RELEVANCE_PLANT, "Смысл растения")
        _codes(self.refine, vocab.PLANT_REFINE, "Уточнения")
        self.text = _clean_text(self.text)
        return self


class PlantsAnswers(_Strict):
    items: list[PlantPick] = Field(default_factory=list, max_length=len(vocab.PLANTS))
    own: str | None = Field(default=None, max_length=OWN_MAX)
    none: bool = False

    @model_validator(mode="after")
    def _rules(self) -> PlantsAnswers:
        _unique([p.slug for p in self.items], "Растения")
        self.own = _clean_optional(self.own)
        if self.none and (self.items or self.own):
            raise ValueError("«Ни одно» не выбирается вместе с растениями.")
        return self


class FinalAnswers(_Strict):
    """Шаг 9: чего не было в вопросах и одна главная ассоциация."""

    missing: str = Field(default="", max_length=500)
    main_association: str = Field(default="", max_length=TEXT_MAX)

    @field_validator("missing", "main_association")
    @classmethod
    def _text(cls, v: str) -> str:
        return _clean_text(v)


class MoodboardAnswersPatch(_Strict):
    """Разделы, присланные в PATCH; каждый присланный заменяет сохранённый целиком."""

    styles: Annotated[list[StyleAnswer], Field(max_length=14)] | None = None
    details: DetailsAnswers | None = None
    self_answers: SelfAnswers | None = None
    places: Annotated[list[PlaceAnswer], Field(max_length=vocab.PLACES_MAX)] | None = None
    colors: ColorsAnswers | None = None
    photo: PhotoAnswers | None = None
    animals: AnimalsAnswers | None = None
    plants: PlantsAnswers | None = None
    final: FinalAnswers | None = None

    @field_validator("styles")
    @classmethod
    def _styles(cls, v: list[StyleAnswer] | None) -> list[StyleAnswer] | None:
        if v is not None:
            _unique([s.n for s in v], "Направления")
        return v

    @field_validator("places")
    @classmethod
    def _places(cls, v: list[PlaceAnswer] | None) -> list[PlaceAnswer] | None:
        if v is not None:
            _unique([p.space for p in v], "Места")
        return v


# ---- Публичные ручки -------------------------------------------------------------------------


class MoodboardCreateIn(_DbSafeInput):
    telegram: str = Field(max_length=40)
    email: str = Field(max_length=254)
    name: str = Field(max_length=80)
    # Галка «мне есть 18 и согласна» — без неё заявки нет (юр-гейт 10.10).
    consent: Literal[True]

    # --- антиабьюз: honeypot и тайминг (тот же приём, что был у вывоза до 25.10) ---
    captcha_token: str | None = Field(default=None, max_length=4096)
    captcha_unavailable: bool = False
    hp_website: str | None = Field(default=None, max_length=200)
    form_open_ms: int | None = Field(default=None, ge=0)

    # --- метки визита, как у вывоза (D-84, P2.4) ---
    ym_client_id: str | None = Field(default=None, max_length=32)
    utm_source: str | None = Field(default=None, max_length=512)
    utm_medium: str | None = Field(default=None, max_length=512)
    utm_campaign: str | None = Field(default=None, max_length=512)
    utm_content: str | None = Field(default=None, max_length=512)
    utm_term: str | None = Field(default=None, max_length=512)
    click_id: str | None = Field(default=None, max_length=512)
    click_id_kind: str | None = Field(default=None, max_length=64)

    @field_validator("telegram")
    @classmethod
    def _telegram(cls, v: str) -> str:
        text = v.strip()
        if not _TELEGRAM_RE.fullmatch(text):
            raise ValueError("Ник в Telegram: латиница, цифры и «_», от 5 до 32 символов.")
        return text.removeprefix("@").lower()

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        text = v.strip().lower()
        if not _EMAIL_RE.fullmatch(text):
            raise ValueError("Проверь e-mail.")
        return text

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        text = " ".join(v.split())
        if not 2 <= len(text) <= 40 or not text.isprintable():
            raise ValueError("Имя: от 2 до 40 символов.")
        return text

    @field_validator("ym_client_id")
    @classmethod
    def _ym_client_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        text = v.strip()
        return text if text.isdigit() and len(text) <= 32 else None

    @field_validator("utm_source", "utm_medium", "utm_campaign", "utm_content")
    @classmethod
    def _utm(cls, v: str | None) -> str | None:
        return clip(v, UTM_LIMIT)

    @field_validator("utm_term")
    @classmethod
    def _utm_long(cls, v: str | None) -> str | None:
        return clip(v, TERM_LIMIT)

    @model_validator(mode="after")
    def _click_id_pair(self) -> MoodboardCreateIn:
        self.click_id, self.click_id_kind = normalize_click_id(self.click_id, self.click_id_kind)
        return self


class MoodboardEventIn(_Strict):
    kind: Literal["enter", "done"]
    screen: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,40}$")
    at: datetime

    @field_validator("at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        # Tester L1: `0001-01-01T00:00+14:00` и `9999-12-31T23:59-14:00` при переводе в UTC
        # выходят за границы `datetime` — OverflowError мимо pydantic давал 500. Теперь 422.
        # Время вне ±суток от «сейчас» (сбитые часы) не отказ, его отбрасывает `apply_patch`:
        # отказ всего PATCH из-за аналитики терял бы ответы.
        try:
            return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)
        except (OverflowError, ValueError) as exc:
            raise ValueError("Время события вне допустимого диапазона.") from exc


class MoodboardPatchIn(_DbSafeInput, _Strict):
    answers: MoodboardAnswersPatch | None = None
    height_cm: int | None = Field(default=None, ge=140, le=200)
    step: int | None = Field(default=None, ge=1, le=9)
    events: Annotated[list[MoodboardEventIn], Field(max_length=200)] | None = None


class MoodboardSubmitIn(_DbSafeInput):
    captcha_token: str | None = Field(default=None, max_length=4096)
    captcha_unavailable: bool = False


class MoodboardStatusOut(BaseModel):
    enabled: bool


class MoodboardPhotoOut(BaseModel):
    kind: str
    w: int
    h: int


class MoodboardDraftOut(BaseModel):
    step: int
    status: Literal["DRAFT"] = "DRAFT"
    height_cm: int | None
    answers: dict[str, Any]
    photos: list[MoodboardPhotoOut]
    metaphor_order: dict[str, list[str]]


class MoodboardSubmitOut(BaseModel):
    status: Literal["SUBMITTED"] = "SUBMITTED"


# ---- CRM -------------------------------------------------------------------------------------


class AdminMoodboardItem(BaseModel):
    """Строка списка. `name`, `telegram`, `email` — только супер-админу и только до
    анонимизации; модератору null."""

    id: int
    # Версия анкеты: «2.4» — новые, «2.2» — тестовые анкеты до 15.10 (CRM показывает их как есть).
    version: str
    name: str | None
    telegram: str | None
    email: str | None
    status: str
    step: int
    minutes: int | None
    # Tester L5: `minutes` — от первого до последнего события, с перерывами; рядом чистое время
    # на экранах — сумма `funnel` по экранам в минутах, округлённо. Без событий null.
    active_minutes: int | None
    created_at: datetime
    submitted_at: datetime | None
    # Самая ранняя БОЛЕЕ РАННЯЯ заявка с тем же ником или почтой («дубль №N»), иначе null.
    duplicate_of: int | None
    captcha_unavailable: bool
    captcha_unavailable_submit: bool
    anonymized: bool


class AdminMoodboardList(BaseModel):
    items: list[AdminMoodboardItem]
    total: int


class AdminMoodboardPhoto(BaseModel):
    kind: str
    w: int
    h: int
    url: str | None  # presigned на 10 минут; модератору и после анонимизации null


class AdminMoodboardFunnelStep(BaseModel):
    screen: str
    seconds: int


class AdminMoodboardCard(AdminMoodboardItem):
    height_cm: int | None
    answers: dict[str, Any]
    # Анкета v2.4 глазами ChatGPT: тот же `data.json`, что в пакете (подписи и статусы с бэка,
    # третьей копии словаря в CRM нет). У прошлых версий `null`, CRM печатает `answers` как есть.
    readable: dict[str, Any] | None = None
    metaphor_order: dict[str, Any]
    photos: list[AdminMoodboardPhoto]
    funnel: list[AdminMoodboardFunnelStep]
    consent_at: datetime
    consent_version: str


class AdminMoodboardExport(BaseModel):
    """«Скачать JSON»: ответы как есть, без контактов и фото."""

    id: int
    version: str
    answers: dict[str, Any]
    metaphor_order: dict[str, Any]
    minutes: int | None
