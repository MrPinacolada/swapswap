"""Мерки и дата рождения (SWAP 2.0, волна 0, §3.6). Ручки — волна 1.

ПД: в аналитику не уходят (`analytics._FORBIDDEN_PROP_KEYS`), в зарубежные модели — тоже,
обнуляются при удалении аккаунта (`account_service`). Младше 18 дату не сохраняем вовсе — 422
`too_young` (пользователи только взрослые).
"""

from __future__ import annotations

from datetime import date

from app.core.errors import AppError
from app.models.enums import ItemSize
from app.models.user import User
from app.schemas.user import BirthRead
from app.services import stars

UNKNOWN = "unknown"
#: Форма фигуры — пять силуэтов экрана «Пока примеряю» (README §15, волна 1 §3), названия по
#: пропорциям, без оценки и без «фруктов»: плечи шире бёдер, бёдра шире плеч, равны с заметной
#: талией, равны с мягкой талией, округлая линия в талии. «Не знаю» — `unknown`. Это НЕ готовые
#: фигуры примерки (`model_presets`): те про размер стоковой модели, а здесь — про пропорции.
FIGURES: tuple[str, ...] = ("shoulders", "hips", "hourglass", "straight", "round")
_FIGURES = frozenset((*FIGURES, UNKNOWN))
_SIZES = frozenset(s.value for s in ItemSize)


def _size(value: str | None, field: str) -> str | None:
    """Код шкалы D-52, `unknown` («не знаю») или `None` (не заполнено)."""
    if value is None or value == UNKNOWN:
        return value
    if value not in _SIZES:
        raise AppError("bad_size", "Неизвестный размер.", 422, details={"field": field})
    return value


def set_fit(
    user: User,
    *,
    figure: str | None,
    height_cm: int | None,
    size_top: str | None,
    size_bottom: str | None,
    size_shoe: str | None,
) -> None:
    if figure is not None and figure not in _FIGURES:
        raise AppError("bad_figure", "Неизвестная фигура.", 422)
    if height_cm is not None and not 120 <= height_cm <= 220:
        raise AppError("bad_height", "Рост — от 120 до 220 см.", 422)
    user.figure = figure
    user.height_cm = height_cm
    user.size_top = _size(size_top, "size_top")
    user.size_bottom = _size(size_bottom, "size_bottom")
    user.size_shoe = _size(size_shoe, "size_shoe")


def _age(born: date, today: date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def set_birth(user: User, *, day: int, month: int, year: int | None, today: date) -> None:
    """Дата рождения и знаки. Год необязателен (без него — только Солнце).

    Младше 18 — 422 `too_young` с нейтральным текстом и без сохранения: клиент ведёт это как «не
    указывать», вход не блокируется (18+ подтверждено при входе, legal 20.10). Выбор Венеры на
    границе (`14-wave3-spec.md` 1.3) переживает повтор той же даты — и только её."""
    try:
        born = date(year or 2000, month, day)
    except ValueError as exc:
        leap_day = (day, month) == (29, 2)
        raise AppError(
            "bad_birth_date", "В этом году нет 29 февраля." if leap_day else "Такой даты нет.", 422
        ) from exc
    if year is not None:
        if year < 1900 or born > today:
            raise AppError("bad_birth_date", "Такой даты нет.", 422)
        if _age(born, today) < 18:
            raise AppError("too_young", "Не получилось сохранить.", 422)
    same = (user.birth_day, user.birth_month, user.birth_year) == (day, month, year)
    chosen = user.venus_sign if same else None
    s = stars.signs(day, month, year)
    user.birth_day, user.birth_month, user.birth_year = day, month, year
    user.sun_sign = s.sun
    if s.venus is not None:
        user.venus_sign = s.venus
    else:
        user.venus_sign = chosen if s.venus_candidates and chosen in s.venus_candidates else None


def birth_read(user: object) -> BirthRead:
    """Дата и знаки для неё самой: `/users/me`, `/users/me/birth`, `/stars/venus`."""
    day = getattr(user, "birth_day", None)
    month = getattr(user, "birth_month", None)
    year = getattr(user, "birth_year", None)
    sun = getattr(user, "sun_sign", None)
    venus = getattr(user, "venus_sign", None)
    candidates: list[str] | None = None
    if venus is None and day is not None and month is not None and year is not None:
        # Кандидаты не хранятся — считаются из даты на лету (две точки эфемерид).
        pair = stars.signs(day, month, year).venus_candidates
        candidates = list(pair) if pair else None
    return BirthRead(
        day=day,
        month=month,
        year=year,
        sun_sign=sun,
        venus_sign=venus,
        venus_candidates=candidates,
        source="date" if day is not None else ("sign" if sun is not None else None),
    )
