"""Знаки Солнца и Венеры по дате рождения (SWAP 2.0, волна 0, §3.6; README §24).

`astronomy-engine` (MIT, 2.1.19 — гейт лицензий 19.10): офлайн, без сети и без AGPL-эфемерид
(pyswisseph). Долгота — геоцентрическая, по истинной эклиптике даты (тропический зодиак).

Время рождения мы не спрашиваем — считаем на полдень UTC. На дне смены знака это даёт ошибку в
часы; для образов под знак она не важна, а лишний вопрос в анкете дорогой (README §24, «золотая
середина» вопросов).

Без года — только Солнце и по календарю той же рубрики «Звёзды» в канале (`autopost.zodiac`),
чтобы приложение и канал не расходились на границах знаков. Венера без года не считается: за
год она проходит знаки неравномерно.
"""

from __future__ import annotations

from datetime import date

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


def signs(day: int, month: int, year: int | None) -> tuple[str, str | None]:
    """(знак Солнца, знак Венеры или `None` без года)."""
    if year is None:
        # 2000 — високосный: 29 февраля без года тоже даёт знак.
        return zodiac.sign_for(date(2000, month, day)).key, None
    t = astronomy.Time.Make(year, month, day, 12, 0, 0)
    sun = sign_of_longitude(astronomy.SunPosition(t).elon)
    venus_vec = astronomy.GeoVector(astronomy.Body.Venus, t, True)
    venus = sign_of_longitude(astronomy.Ecliptic(venus_vec).elon)
    return sun, venus
