"""Swipe request bodies. Right → favorite, left → skip (D-18) + опциональный сигнальный
довесок (feed-signals.md §4.1/§12.1).

Доктрина §4.1 — «клэмп, не 422»: сигнальные поля — довесок к МУТИРУЮЩЕМУ бизнес-действию,
основное действие важнее телеметрии. Мусорное значение (не число, вне диапазона) не роняет
свайп: числа зажимаются в диапазон, неразборчивое — молча становится None (расходится с
D-60-доктриной «тихий дроп события» по форме, не по духу — вопрос владельцу №4, решено клэмпом).
`item_id` — НЕ телеметрия: на нём валидация обычная, мусор в нём честно 422.

Все поля опциональны — старый APK шлёт голый item_id и работает без единого изменения.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field, field_validator

# Границы из §4.1 (dwell/photo_views) и типа SMALLINT колонок (§12.1: position/session_seq).
_DWELL_MAX = 120_000
_PHOTO_VIEWS_MAX = 20
_POSITION_MAX = 32_767  # SMALLINT-потолок; честных значений столько не бывает — это клэмп мусора


def _clamped_int(v: object, hi: int) -> int | None:
    """Мусор → None, число → в диапазон [0, hi]. bool отсекается отдельно: это подтип int, и
    zoomed=true, случайно попавший в dwell_ms, стал бы «замером» в 1 мс."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return min(max(v, 0), hi)
    if isinstance(v, float):
        # Ревью 2026-08-28: json.loads (внутри Request.json) принимает нестандартные токены
        # NaN/Infinity/1e999 — int(inf) кидал OverflowError (500), int(nan) — ValidationError
        # (422), оба роняли свайп вопреки доктрине выше. Не-конечное — мусор → None.
        if not math.isfinite(v):
            return None
        return min(max(int(v), 0), hi)
    if isinstance(v, str):
        try:
            return min(max(int(v.strip()), 0), hi)
        except ValueError:
            return None
    return None


def clamped_bool(v: object) -> bool | None:
    """Булев довесок по той же доктрине «клэмп, не 422»: 1/0 и "true"/"false" понимаем,
    неразборчивое — None."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return bool(v)
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ("true", "1"):
            return True
        if low in ("false", "0"):
            return False
    return None


class SignalFieldsIn(BaseModel):
    """Сигнальный довесок решения по карточке (§4.1 + §12.1) без id карточки.

    Один источник имён и типов для обеих лент: тело свайпа Даром (`SwipeSignalIn` ниже) и тело
    решений по карточке Shop (`schemas.shop.ShopDecisionIn`, план ленты 25.09 S-LOG) — чтобы
    бэк и мобилка не разошлись в названиях полей между лентами."""

    # Идемпотентность ретраев HTTP-вызова (§3.1): Valkey SET NX EX 48h в feed_signal_service,
    # пространство ключей отдельное от аналитик-дедупа. Кривой id → None (дедупа просто нет).
    interaction_id: str | None = Field(default=None, min_length=8, max_length=64)
    dwell_ms: int | None = Field(default=None, ge=0, le=_DWELL_MAX)
    photo_views: int | None = Field(default=None, ge=0, le=_PHOTO_VIEWS_MAX)
    zoomed: bool | None = None
    # §12.1: позиция ВНУТРИ страницы GET /feed (проставляет FeedScreen картой itemId→index в
    # момент фетча) + сквозной номер карточки в сессии (бакеты усталости COEC).
    position: int | None = Field(default=None, ge=0, le=_POSITION_MAX)
    session_seq: int | None = Field(default=None, ge=0, le=_POSITION_MAX)
    # Внимание (план ленты 25.09, Ф2): открывала ли второй экран карточки (описание) до решения.
    # Необязательное: старые клиенты его не шлют, это норма (NULL, а не «не открывала»).
    info_opened: bool | None = None

    @field_validator("interaction_id", mode="before")
    @classmethod
    def _clamp_interaction_id(cls, v: object) -> str | None:
        if not isinstance(v, str):
            return None
        v = v.strip()
        return v if 8 <= len(v) <= 64 else None

    @field_validator("dwell_ms", mode="before")
    @classmethod
    def _clamp_dwell(cls, v: object) -> int | None:
        return _clamped_int(v, _DWELL_MAX)

    @field_validator("photo_views", mode="before")
    @classmethod
    def _clamp_photo_views(cls, v: object) -> int | None:
        return _clamped_int(v, _PHOTO_VIEWS_MAX)

    @field_validator("position", "session_seq", mode="before")
    @classmethod
    def _clamp_position(cls, v: object) -> int | None:
        return _clamped_int(v, _POSITION_MAX)

    @field_validator("zoomed", "info_opened", mode="before")
    @classmethod
    def _clamp_zoomed(cls, v: object) -> bool | None:
        return clamped_bool(v)


class SwipeSignalIn(SignalFieldsIn):
    """Общее тело right/left: item_id + сигнальный довесок (§4.1 + §12.1)."""

    item_id: int


class SwipeRightIn(SwipeSignalIn):
    pass


class SwipeLeftIn(SwipeSignalIn):
    pass
