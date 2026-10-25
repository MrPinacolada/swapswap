"""Сигнальный довесок к решению по карточке ленты Shop (feed-signals.md §4.1/§12.1).

Доктрина §4.1 — «клэмп, не 422»: сигнальные поля — довесок к МУТИРУЮЩЕМУ бизнес-действию,
основное действие важнее телеметрии. Мусорное значение (не число, вне диапазона) не роняет
решение: числа зажимаются в диапазон, неразборчивое — молча становится None.

Все поля опциональны.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field, field_validator

# Границы из §4.1 (dwell/photo_views) и типа SMALLINT колонок (§12.1: position/session_seq).
_DWELL_MAX = 120_000
_PHOTO_VIEWS_MAX = 20
_POSITION_MAX = 32_767  # SMALLINT-потолок; честных значений столько не бывает — это клэмп мусора


def clamped_int(v: object, hi: int) -> int | None:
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
    """Сигнальный довесок решения по карточке Shop (§4.1 + §12.1) без id карточки: тело решений
    `schemas.shop.ShopDecisionIn` (план ленты 25.09 S-LOG)."""

    # Идемпотентность ретраев HTTP-вызова (§3.1): Valkey SET NX EX 48h,
    # пространство ключей отдельное от аналитик-дедупа. Кривой id → None (дедупа просто нет).
    interaction_id: str | None = Field(default=None, min_length=8, max_length=64)
    dwell_ms: int | None = Field(default=None, ge=0, le=_DWELL_MAX)
    photo_views: int | None = Field(default=None, ge=0, le=_PHOTO_VIEWS_MAX)
    zoomed: bool | None = None
    # §12.1: позиция ВНУТРИ страницы ленты + сквозной номер карточки в сессии (бакеты усталости
    # COEC).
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
        return clamped_int(v, _DWELL_MAX)

    @field_validator("photo_views", mode="before")
    @classmethod
    def _clamp_photo_views(cls, v: object) -> int | None:
        return clamped_int(v, _PHOTO_VIEWS_MAX)

    @field_validator("position", "session_seq", mode="before")
    @classmethod
    def _clamp_position(cls, v: object) -> int | None:
        return clamped_int(v, _POSITION_MAX)

    @field_validator("zoomed", "info_opened", mode="before")
    @classmethod
    def _clamp_zoomed(cls, v: object) -> bool | None:
        return clamped_bool(v)
