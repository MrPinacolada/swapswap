"""Контракт CRM «Мода» (спека tg-autopost §17.6, D-181). Оси и значения — коды словарей разметки
в верхнем регистре (`MIDI`, `SATIN`, `LIGHT_BLUE`), как хранит `shop_product_features`. Чисел
Wordstat здесь нет: только классы по источникам и итоговый индекс (license-гейт §17.8)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

AxisLit = Literal["color", "print", "fit", "silhouette", "length", "material_look", "style"]
ClsLit = Literal["up", "flat", "down"]
ModeLit = Literal["off", "on"]
SourceLit = Literal["wordstat", "dataforseo", "audience", "supply"]
StatusLit = Literal["ok", "error", "no_key", "disabled", "pending", "running"]


class GuideOut(BaseModel):
    id: int
    text: str
    updated_at: datetime
    #: Имя учётки CRM, как у шаблонов автопостинга.
    updated_by: str | None


class GuideHistoryOut(BaseModel):
    id: int
    updated_at: datetime
    updated_by: str | None
    preview: str


class GuideIn(BaseModel):
    #: Пустой (после обрезки пробелов) — 422 в сервисе, единым конвертом с `message`.
    text: str = Field(max_length=20_000)


class AxisValueOut(BaseModel):
    axis: str
    value: str


class WeekItemOut(BaseModel):
    axis: str
    value: str
    cls: ClsLit
    score: float
    #: Класс по каждому источнику: ru, msk, spb, kzn, global, audience, supply.
    signals: dict[str, ClsLit | None]
    catalog_count: int
    override: ModeLit | None
    in_payload: bool


class WeekOut(BaseModel):
    week: str
    built_at: datetime
    items: list[WeekItemOut]
    out: list[AxisValueOut]
    #: Только блок `trends`, который уходит стилисту (без фильтра погоды дня). `None` — пусто.
    payload: dict[str, Any] | None


class SourceOut(BaseModel):
    source: SourceLit
    last_run_at: datetime | None
    status: StatusLit
    message: str | None


class LookItemOut(BaseModel):
    title: str
    category: str


class LookOut(BaseModel):
    post_id: int
    for_date: date | None
    items: list[LookItemOut]
    accents: list[AxisValueOut]
    why: str | None
    mood: str | None


class FashionPageOut(BaseModel):
    guide: GuideOut | None
    guide_history: list[GuideHistoryOut]
    week: WeekOut | None
    sources: list[SourceOut]
    looks: list[LookOut]
    enabled: bool


class OverrideIn(BaseModel):
    axis: AxisLit
    value: str = Field(min_length=1, max_length=16)
    mode: ModeLit | None


class OkOut(BaseModel):
    ok: bool = True


def _clean_global(v: Any) -> dict[str, str]:
    if not isinstance(v, dict):
        raise ValueError("phrases_global: ожидается объект {страна: фраза}")
    out: dict[str, str] = {}
    for k, phrase in v.items():
        code = str(k).strip().upper()
        if len(code) != 2 or not code.isalpha():
            raise ValueError("phrases_global: ключ — двухбуквенный код страны")
        if not isinstance(phrase, str):
            raise ValueError("phrases_global: фраза — строка")
        text = " ".join(phrase.split())
        if len(text) > 120:
            raise ValueError("phrases_global: фраза длиннее 120 символов")
        if text:
            out[code] = text
    return out


def _clean_phrase(v: Any) -> Any:
    return " ".join(v.split()).lower() if isinstance(v, str) else v


class PhraseOut(BaseModel):
    id: int
    axis: str
    value: str
    category_key: str | None
    phrase_ru: str
    baseline_ru: str | None
    phrases_global: dict[str, str]
    enabled: bool


class PhraseListOut(BaseModel):
    items: list[PhraseOut]
    total: int


class PhraseIn(BaseModel):
    axis: AxisLit
    value: str = Field(min_length=1, max_length=16)
    category_key: str | None = Field(default=None, max_length=40)
    phrase_ru: str = Field(min_length=2, max_length=120)
    baseline_ru: str | None = Field(default=None, max_length=120)
    phrases_global: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True

    _norm_phrase = field_validator("phrase_ru", "baseline_ru", mode="before")(_clean_phrase)
    _norm_global = field_validator("phrases_global", mode="before")(_clean_global)

    @field_validator("baseline_ru", "category_key")
    @classmethod
    def _empty_none(cls, v: str | None) -> str | None:
        return v or None


class PhrasePatchIn(BaseModel):
    axis: AxisLit | None = None
    value: str | None = Field(default=None, min_length=1, max_length=16)
    category_key: str | None = Field(default=None, max_length=40)
    phrase_ru: str | None = Field(default=None, min_length=2, max_length=120)
    baseline_ru: str | None = Field(default=None, max_length=120)
    phrases_global: dict[str, str] | None = None
    enabled: bool | None = None

    _norm_phrase = field_validator("phrase_ru", "baseline_ru", mode="before")(_clean_phrase)

    @field_validator("phrases_global", mode="before")
    @classmethod
    def _norm_global(cls, v: Any) -> Any:
        return None if v is None else _clean_global(v)

    @field_validator("baseline_ru", "category_key")
    @classmethod
    def _empty_none(cls, v: str | None) -> str | None:
        return v or None
