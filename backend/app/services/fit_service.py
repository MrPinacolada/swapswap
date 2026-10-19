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
    """Дата рождения и знаки. Год необязателен (без него — только Солнце)."""
    try:
        born = date(year or 2000, month, day)
    except ValueError as exc:
        raise AppError("bad_birth_date", "Такой даты нет.", 422) from exc
    if year is not None:
        if year < 1900 or born > today:
            raise AppError("bad_birth_date", "Такой даты нет.", 422)
        if _age(born, today) < 18:
            raise AppError("too_young", "SWAP — для тех, кому есть 18.", 422)
    user.birth_day, user.birth_month, user.birth_year = day, month, year
    user.sun_sign, user.venus_sign = stars.signs(day, month, year)
