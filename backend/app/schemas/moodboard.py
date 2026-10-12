"""Контракт анкеты «Твой мудборд» (D-182): `docs/research/mood-2026-10-10/contract.md`.

Источник правды — здесь; лендинг и CRM зеркалят формы вручную (no shared package). Ответы не
пишутся как есть: каждый раздел проверяется закрытой схемой (ключи, слаги из
`services/moodboard_vocab.py`, буквы, длины). Кривой раздел даёт 422 `validation_error` до
обработчика и ничего не сохраняет.

Нормализация вместо отказа там, где отказ терял бы ответ из-за хвоста прошлого выбора: пустые
чипы выбрасываются, повторы схлопываются, `feature_other` без признака «другое» и `own` у
разновидности не «своё» обнуляются.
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
CHIP_MAX = 60
CHIPS_MAX = 20

Mark = Literal["love", "meh", "no"]
#: Слоты фото = `moodboard_vocab.PHOTO_KINDS`: три обязательных и два любимых.
PhotoKind = Literal["front", "profile", "full", "fav1", "fav2"]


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


def _clean_chips(chips: list[str]) -> list[str]:
    out: list[str] = []
    for chip in chips:
        text = chip.strip()
        if len(text) > CHIP_MAX:
            raise ValueError(f"Чип длиннее {CHIP_MAX} символов.")
        if text and text not in out:
            out.append(text)
    return out


def _require_comment(mark: str, chips: list[str], text: str) -> None:
    """Ранбук 4: после «Нравится» и «Нейтрально» комментарий обязателен — хотя бы один чип или
    3 символа текста; после «Не моё» необязателен."""
    if mark in ("love", "meh") and not chips and len(text) < 3:
        raise ValueError("После «Нравится» и «Нейтрально» нужен чип или пара слов.")


def _unique(values: list[str], what: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"{what}: повтор.")


# ---- Разделы ответов --------------------------------------------------------------------------


class DirectionAnswer(_Strict):
    n: int = Field(ge=1, le=14)
    mark: Mark
    chips: list[str] = Field(default_factory=list, max_length=CHIPS_MAX)
    text: str = Field(default="", max_length=TEXT_MAX)

    @field_validator("chips")
    @classmethod
    def _chips(cls, v: list[str]) -> list[str]:
        return _clean_chips(v)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        return _clean_text(v)

    @model_validator(mode="after")
    def _comment(self) -> DirectionAnswer:
        _require_comment(self.mark, self.chips, self.text)
        return self


class DrapingAnswers(_Strict):
    """Драпинг, ранбук 3. Поля необязательные: экран на вопрос, раздел копится по ответу."""

    q1: Literal["silver", "gold", "unknown"] | None = None
    q2: Literal["fresh", "dull", "unknown"] | None = None
    q3: Literal["fits", "tired", "unknown"] | None = None
    q4: Literal["lively", "kills", "unknown"] | None = None


class AnimalPick(_Strict):
    slug: str
    # Тип кошки (слаг `CAT_TYPES`) или свободный текст уточнения; None — уточнение пропущено.
    type: str | None = Field(default=None, max_length=100)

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
    me: list[AnimalPick] = Field(default_factory=list, max_length=2)
    wish: list[AnimalPick] = Field(default_factory=list, max_length=2)
    own: str | None = Field(default=None, max_length=60)
    features: list[str] = Field(default_factory=list, max_length=3)
    feature_other: str | None = Field(default=None, max_length=100)
    text: str = Field(default="", max_length=TEXT_MAX)

    @field_validator("features")
    @classmethod
    def _features(cls, v: list[str]) -> list[str]:
        bad = [f for f in v if f not in vocab.ANIMAL_FEATURES]
        if bad:
            raise ValueError("Нет такого признака.")
        _unique(v, "Признаки")
        return v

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
        _unique([p.slug for p in self.me], "«Это я»")
        _unique([p.slug for p in self.wish], "«Хочу такой образ»")
        # Tester M3: одно животное в обоих списках — противоречие, мост посчитал бы его голос
        # дважды с разным смыслом. Отказ, а не нормализация: какой из двух выборов верный, знает
        # только человек.
        if {p.slug for p in self.me} & {p.slug for p in self.wish}:
            raise ValueError("Одно животное не может быть и «Это я», и «Хочу такой образ».")
        if "other" not in self.features:
            self.feature_other = None
        return self


class PlantAnswer(_Strict):
    slug: str
    mark: Mark
    chips: list[str] = Field(default_factory=list, max_length=CHIPS_MAX)
    text: str = Field(default="", max_length=TEXT_MAX)
    aspiration: Literal["me", "wish"] | None = None

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if v not in vocab.PLANTS:
            raise ValueError("Нет такого растения.")
        return v

    @field_validator("chips")
    @classmethod
    def _chips(cls, v: list[str]) -> list[str]:
        return _clean_chips(v)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        return _clean_text(v)

    @model_validator(mode="after")
    def _rules(self) -> PlantAnswer:
        _require_comment(self.mark, self.chips, self.text)
        if self.aspiration is not None and self.mark != "love":
            raise ValueError("Вопрос «это ты или хотела бы» бывает только после «Нравится».")
        return self


class EnvSpace(_Strict):
    space: str
    # None — разновидность ещё не выбрана (второй экран среды); к отправке нужна.
    variety: str | None = None
    own: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _rules(self) -> EnvSpace:
        if self.space not in vocab.SPACES:
            raise ValueError("Нет такого пространства.")
        varieties = vocab.SPACES[self.space][1]
        if self.variety is not None and self.variety not in varieties:
            if self.variety != vocab.OWN_VARIETY:
                raise ValueError("Нет такой разновидности у этого пространства.")
        if self.variety == vocab.OWN_VARIETY:
            self.own = _clean_optional(self.own)
            if self.own is None:
                raise ValueError("Для «своё» напиши, какое место.")
        else:
            self.own = None
        return self


class EnvAnswers(_Strict):
    spaces: list[EnvSpace] = Field(min_length=1, max_length=2)
    atmosphere: str | None = None

    @field_validator("atmosphere")
    @classmethod
    def _atmosphere(cls, v: str | None) -> str | None:
        if v is not None and v not in vocab.ATMOSPHERES:
            raise ValueError("Нет такой атмосферы.")
        return v

    @model_validator(mode="after")
    def _rules(self) -> EnvAnswers:
        _unique([s.space for s in self.spaces], "Пространства")
        return self


def _check_questions(v: dict[str, list[str]]) -> dict[str, list[str]]:
    """Ранбук 4.2: 4, 5, 6 — ровно одна буква; 1, 2, 3 — хотя бы одна; 7 — сколько угодно."""
    for key, letters in v.items():
        if key not in vocab.QUESTION_KEYS:
            raise ValueError("Нет такого вопроса.")
        if any(letter not in vocab.QUESTION_LETTERS for letter in letters):
            raise ValueError("Буквы ответа: а, б, в, г, д.")
        _unique(letters, f"Вопрос {key}")
        if key in vocab.QUESTIONS_SINGLE and len(letters) != 1:
            raise ValueError(f"В вопросе {key} один ответ.")
        if key in vocab.QUESTIONS_MULTI_REQUIRED and not letters:
            raise ValueError(f"В вопросе {key} нужен хотя бы один ответ.")
    return v


class MoodboardAnswersPatch(_Strict):
    """Разделы, присланные в PATCH; каждый присланный заменяет сохранённый целиком."""

    directions: Annotated[list[DirectionAnswer], Field(max_length=14)] | None = None
    draping: DrapingAnswers | None = None
    animals: AnimalsAnswers | None = None
    plants: Annotated[list[PlantAnswer], Field(max_length=10)] | None = None
    questions: dict[str, Annotated[list[str], Field(max_length=5)]] | None = None
    env: EnvAnswers | None = None

    @field_validator("directions")
    @classmethod
    def _directions(cls, v: list[DirectionAnswer] | None) -> list[DirectionAnswer] | None:
        if v is not None and len({d.n for d in v}) != len(v):
            raise ValueError("Направления: повтор.")
        return v

    @field_validator("plants")
    @classmethod
    def _plants(cls, v: list[PlantAnswer] | None) -> list[PlantAnswer] | None:
        if v is not None:
            _unique([p.slug for p in v], "Растения")
        return v

    @field_validator("questions")
    @classmethod
    def _questions(cls, v: dict[str, list[str]] | None) -> dict[str, list[str]] | None:
        return None if v is None else _check_questions(v)


# ---- Публичные ручки -------------------------------------------------------------------------


class MoodboardCreateIn(_DbSafeInput):
    telegram: str = Field(max_length=40)
    email: str = Field(max_length=254)
    name: str = Field(max_length=80)
    # Галка «мне есть 18 и согласна» — без неё заявки нет (юр-гейт 10.10).
    consent: Literal[True]

    # --- антиабьюз, как у вывоза (api/pickup.py) ---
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
    step: int | None = Field(default=None, ge=1, le=8)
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
    metaphor_order: dict[str, Any]
    photos: list[AdminMoodboardPhoto]
    funnel: list[AdminMoodboardFunnelStep]
    consent_at: datetime
    consent_version: str


class MoodboardBridgeNames(BaseModel):
    """Русские имена для `bridge.py`: все 12 животных и 10 растений в порядке показа заявки
    (слаг → имя), среда — ключи `VOTES['env']` выбранных разновидностей («своё» не идёт),
    атмосфера — имя из `ENV_ATMOSPHERES` (tester L2) или null, если не выбрана."""

    animals: dict[str, str]
    plants: dict[str, str]
    env: list[str]
    atmosphere: str | None


class AdminMoodboardExport(BaseModel):
    id: int
    height_cm: int | None
    answers: dict[str, Any]
    metaphor_order: dict[str, Any]
    bridge_names: MoodboardBridgeNames
    minutes: int | None
