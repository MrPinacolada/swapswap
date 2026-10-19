"""Мерки и дата рождения (SWAP 2.0, волна 1, `08-wave1-spec.md` §3). За флагом 2.0; посеву закрыто
префиксами `/users/me/fit` и `/users/me/birth` (`deps._SEED_FORBIDDEN_PREFIXES`).

ПД: в аналитику не уходят (денилист `analytics`), тело запросов не логируется (access-лог пишет
только путь). Каждый ответ экрана «Пока примеряю» сохраняется сразу, поэтому мерки — `PATCH` по
присланным полям, а не замена целиком.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, Self

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import ActiveUser, RedisDep, SessionDep, require_new_accent_enabled
from app.core.ratelimit import Window, enforce
from app.schemas.user import BirthRead, FitRead
from app.services import fit_service, geo

router = APIRouter(tags=["fit"], dependencies=[Depends(require_new_accent_enabled)])

Sign = Literal[
    "aries",
    "taurus",
    "gemini",
    "cancer",
    "leo",
    "virgo",
    "libra",
    "scorpio",
    "sagittarius",
    "capricorn",
    "aquarius",
    "pisces",
]


class FitPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figure: str | None = Field(default=None, max_length=16)
    height_cm: int | None = Field(default=None, ge=120, le=220)
    size_top: str | None = Field(default=None, max_length=16)
    size_bottom: str | None = Field(default=None, max_length=16)
    size_shoe: str | None = Field(default=None, max_length=16)


class BirthIn(BaseModel):
    """Либо дата (`day`, `month`, `year?`), либо знак без даты («Знаю знак, выберу сама»)."""

    model_config = ConfigDict(extra="forbid")

    day: int | None = Field(default=None, ge=1, le=31)
    month: int | None = Field(default=None, ge=1, le=12)
    year: int | None = Field(default=None, ge=1900, le=2100)
    sun_sign: Sign | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        has_date = self.day is not None and self.month is not None
        if has_date == (self.sun_sign is not None):
            raise ValueError("Нужна либо дата, либо знак.")
        if not has_date and (self.day is not None or self.month is not None or self.year):
            raise ValueError("Нужна либо дата, либо знак.")
        return self


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _fit_read(user: object) -> FitRead:
    return FitRead.model_validate(user, from_attributes=True)


def _birth_read(user: object) -> BirthRead:
    return BirthRead(
        day=getattr(user, "birth_day", None),
        month=getattr(user, "birth_month", None),
        year=getattr(user, "birth_year", None),
        sun_sign=getattr(user, "sun_sign", None),
    )


@router.patch("/users/me/fit", response_model=FitRead)
async def patch_fit(
    body: FitPatchIn, user: ActiveUser, session: SessionDep, redis: RedisDep
) -> FitRead:
    await enforce(redis, [Window(f"rl:fit:{user.id}", 60, 60)])
    sent = body.model_fields_set
    current = {
        "figure": user.figure,
        "height_cm": user.height_cm,
        "size_top": user.size_top,
        "size_bottom": user.size_bottom,
        "size_shoe": user.size_shoe,
    }

    def pick(name: str, cur: object) -> object:
        return getattr(body, name) if name in sent else cur

    height = pick("height_cm", current["height_cm"])
    fit_service.set_fit(
        user,
        figure=_str(pick("figure", current["figure"])),
        height_cm=height if isinstance(height, int) else None,
        size_top=_str(pick("size_top", current["size_top"])),
        size_bottom=_str(pick("size_bottom", current["size_bottom"])),
        size_shoe=_str(pick("size_shoe", current["size_shoe"])),
    )
    await session.commit()
    return _fit_read(user)


@router.put("/users/me/birth", response_model=BirthRead)
async def put_birth(
    body: BirthIn, user: ActiveUser, session: SessionDep, redis: RedisDep
) -> BirthRead:
    """Дата пересчитывает знаки; знак без даты стирает дату. Младше 18 — 422 `too_young`, дата не
    сохраняется (клиент ведёт это как «не указывать», вход не блокирует — владелец 19.10)."""
    await enforce(redis, [Window(f"rl:birth:{user.id}", 30, 60)])
    if body.sun_sign is not None:
        user.birth_day = user.birth_month = user.birth_year = None
        user.sun_sign, user.venus_sign = body.sun_sign, None
    elif body.day is not None and body.month is not None:  # иначе отбил бы валидатор
        fit_service.set_birth(
            user,
            day=body.day,
            month=body.month,
            year=body.year,
            today=geo.local_day(user.city, datetime.now(UTC)),
        )
    await session.commit()
    return _birth_read(user)


@router.delete("/users/me/birth", status_code=204, response_class=Response)
async def delete_birth(user: ActiveUser, session: SessionDep) -> Response:
    """«Удалить можно в Данных и приватности» — обещано на экране 6б, поэтому ручка сейчас, а не в
    волне 7 (legal 19.10)."""
    user.birth_day = user.birth_month = user.birth_year = None
    user.sun_sign = user.venus_sign = None
    await session.commit()
    return Response(status_code=204)
