"""Знаки Солнца и Венеры по дате рождения (SWAP 2.0, волна 0, §3.6; README §24).

`astronomy-engine` (MIT, 2.1.19 — гейт лицензий 19.10): офлайн, без сети и без AGPL-эфемерид
(pyswisseph). Долгота — геоцентрическая, по истинной эклиптике даты (тропический зодиак).

Солнце — всегда по календарю той же рубрики «Звёзды» в канале (`autopost.zodiac`), с годом и без
(волна 3, `14-wave3-spec.md` 1.2): иначе в день смены знака приложение, канал и живая строка на
телефоне расходились на сутки. Эфемерида считает только Венеру, и только с годом — за год она
проходит знаки неравномерно.

Время рождения мы не спрашиваем, поэтому Венера берётся в начале и в конце её дня (00:00 и 24:00
UTC). Знак один — он и есть; два — граница (1.3): без времени точнее не сказать, выбирает она.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import astronomy

from app.services.autopost import zodiac

#: Знаки по порядку от 0° эклиптики — ключи те же, что у профилей рубрики.
SIGN_KEYS: tuple[str, ...] = (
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
)


def sign_of_longitude(lon: float) -> str:
    return SIGN_KEYS[int((lon % 360.0) // 30.0)]


@dataclass(frozen=True, slots=True)
class Signs:
    sun: str
    #: Однозначная Венера; `None` без года или на границе.
    venus: str | None
    #: Граница: два знака её дня, по порядку времени. `None`, если граница не про неё.
    venus_candidates: tuple[str, str] | None


def sun_sign(day: int, month: int) -> str:
    # 2000 — високосный: 29 февраля без года тоже даёт знак.
    return zodiac.sign_for(date(2000, month, day)).key


def _venus_at(d: date) -> str:
    t = astronomy.Time.Make(d.year, d.month, d.day, 0, 0, 0)
    vec = astronomy.GeoVector(astronomy.Body.Venus, t, True)
    return sign_of_longitude(astronomy.Ecliptic(vec).elon)


def venus_signs(day: int, month: int, year: int) -> tuple[str] | tuple[str, str]:
    """Знак Венеры в начале и в конце дня: один — однозначно, два — граница."""
    born = date(year, month, day)
    start, end = _venus_at(born), _venus_at(born + timedelta(days=1))
    return (start,) if start == end else (start, end)


def signs(day: int, month: int, year: int | None) -> Signs:
    sun = sun_sign(day, month)
    if year is None:
        return Signs(sun, None, None)
    venus = venus_signs(day, month, year)
    if len(venus) == 1:
        return Signs(sun, venus[0], None)
    return Signs(sun, None, (venus[0], venus[1]))
