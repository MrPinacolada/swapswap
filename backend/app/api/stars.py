"""Звёзды: Венера на границе (SWAP 2.0, волна 3, `14-wave3-spec.md` шаг 1). За флагом 2.0; посеву
закрыто префиксом `/stars` (`deps._SEED_FORBIDDEN_PREFIXES`).

Дата и знаки — ПД: в аналитику не уходят, тело запросов не логируется."""

from __future__ import annotations

import logging
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.api.deps import (
    ActiveUser,
    RedisDep,
    SessionDep,
    StorageDep,
    require_new_accent_enabled,
)
from app.core.errors import AppError
from app.core.ratelimit import RateLimited, Window, enforce, enforce_fixed
from app.schemas.style import StarsCardRead
from app.schemas.user import BirthRead, SignKey
from app.services import fit_service, stars, stars_card
from app.services.autopost import zodiac
from app.services.style_dicts import DICTS

_log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/stars", tags=["stars"], dependencies=[Depends(require_new_accent_enabled)]
)


class VenusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sign: SignKey


async def _soft_limit(redis: RedisDep, window: Window) -> None:
    """Потолок «по возможности»: превышение — 429, а упавший Valkey ручку не роняет (гейт tester
    21.10, L-13: превью и Венера отдавали 500)."""
    try:
        await enforce(redis, [window])
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001
        _log.warning("stars rate limit unavailable", exc_info=True)


@router.put("/venus", response_model=BirthRead)
async def choose_venus(
    body: VenusIn, user: ActiveUser, session: SessionDep, redis: RedisDep
) -> BirthRead:
    """Выбор Венеры на границе (Z1″): только один из двух знаков её дня. Без года или вне границы
    выбирать нечего — 422."""
    await _soft_limit(redis, Window(f"rl:birth:{user.id}", 30, 60))
    day, month, year = user.birth_day, user.birth_month, user.birth_year
    pair = stars.signs(day, month, year).venus_candidates if day and month and year else None
    if not pair or body.sign not in pair:
        raise AppError("venus_not_candidate", "Этот знак не подходит к твоей дате.", 422)
    user.venus_sign = body.sign
    await session.commit()
    await stars_card.forget(redis, user.id)
    return fit_service.birth_read(user)


class VenusChoiceRead(BaseModel):
    sign: SignKey
    #: «Венера в Весах».
    title: str
    #: «Пропорции и красивые ткани: клёш, атлас, кружево».
    text: str


class StarsPreviewRead(BaseModel):
    """Живая строка Z1′ «♏︎ Скорпион · Венера в Весах» и выбор на границе Z1″ — расчёт без
    сохранения."""

    sun_sign: SignKey
    venus_sign: SignKey | None
    venus_candidates: list[SignKey] | None
    #: «в Весах» для строки; на границе — `None`.
    venus_prep: str | None
    #: Z1″: «В твой день Венера переходила из Весов в Скорпиона.»; не на границе — `None`.
    boundary_lead: str | None = None
    boundary: list[VenusChoiceRead] | None = None


#: Знак в винительном для «переходила в …»: одушевлённые мужского рода — как родительный.
_VENUS_INTO: dict[str, str] = {
    "aries": "Овна",
    "taurus": "Тельца",
    "gemini": "Близнецов",
    "cancer": "Рака",
    "leo": "Льва",
    "virgo": "Деву",
    "libra": "Весы",
    "scorpio": "Скорпиона",
    "sagittarius": "Стрельца",
    "capricorn": "Козерога",
    "aquarius": "Водолея",
    "pisces": "Рыбы",
}


def _boundary(pair: tuple[str, str]) -> tuple[str, list[VenusChoiceRead]]:
    a, b = (zodiac.require(k) for k in pair)
    lead = f"В твой день Венера переходила из {a.name_gen} в {_VENUS_INTO[b.key]}."
    out: list[VenusChoiceRead] = []
    for key in pair:
        line = DICTS.venus[key]
        out.append(VenusChoiceRead(sign=key, title=f"Венера {line.prep}", text=line.card))
    return lead, out


@router.get("/preview", response_model=StarsPreviewRead)
async def preview(
    user: ActiveUser,
    redis: RedisDep,
    day: Annotated[int, Query(ge=1, le=31)],
    month: Annotated[int, Query(ge=1, le=12)],
    year: Annotated[int | None, Query(ge=1900, le=2100)] = None,
) -> StarsPreviewRead:
    """Знаки по дате, пока она крутит рулетку (Z1′, 1.7): клиент спрашивает, когда рулетка
    остановилась, а не на каждом обороте. Ничего не сохраняется и в лог не пишется."""
    await _soft_limit(redis, Window(f"rl:stars-preview:{user.id}", 60, 60))
    try:
        date(year or 2000, month, day)
    except ValueError as exc:
        raise AppError("bad_birth_date", "Такой даты нет.", 422) from exc
    got = stars.signs(day, month, year)
    line = DICTS.venus.get(got.venus or "")
    lead, choices = _boundary(got.venus_candidates) if got.venus_candidates else (None, None)
    return StarsPreviewRead(
        sun_sign=got.sun,
        venus_sign=got.venus,
        venus_candidates=list(got.venus_candidates) if got.venus_candidates else None,
        venus_prep=line.prep if line is not None else None,
        boundary_lead=lead,
        boundary=choices,
    )


@router.get("/card", response_model=StarsCardRead)
async def card(
    user: ActiveUser, session: SessionDep, redis: RedisDep, storage: StorageDep
) -> StarsCardRead:
    """Карта знака (Z2 / Z2а / Z2б) и ночная карточка вкладки «Стиль». Знака нет — 409
    `no_sign`. Даты в ответе нет. Кэш на сутки с отпечатком (`stars_card`)."""
    try:
        await enforce_fixed(redis, [Window(f"rl:stars-card:{user.id}", 60, 60)])
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001 — лимитер best-effort: Valkey лёг — карта всё равно
        _log.warning("stars card rate-limit skipped: Valkey unavailable")
    if not user.sun_sign:
        raise AppError("no_sign", "Знак ещё не указан.", 409)
    return await stars_card.card(session, redis, storage, user)
