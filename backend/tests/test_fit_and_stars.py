"""SWAP 2.0, волна 0 (§3.6): мерки, дата рождения и знаки."""

from __future__ import annotations

from datetime import date

import pytest

from app.core.errors import AppError
from app.models.user import User
from app.services import fit_service, stars

TODAY = date(2026, 10, 19)


def test_sun_sign_without_year_follows_the_channel_calendar() -> None:
    assert stars.signs(23, 10, None) == stars.Signs("scorpio", None, None)
    assert stars.signs(22, 10, None) == stars.Signs("libra", None, None)
    assert stars.signs(29, 2, None).sun == "pisces"


def test_venus_with_year_from_ephemeris() -> None:
    s = stars.signs(15, 6, 1990)
    assert s.sun == "gemini"
    # Венера 15.06.1990 — около 49° эклиптики, Телец (проверено по эфемеридам).
    assert (s.venus, s.venus_candidates) == ("taurus", None)
    assert stars.sign_of_longitude(359.9) == "pisces" and stars.sign_of_longitude(0) == "aries"


def test_birth_rules() -> None:
    u = User(phone="+7")
    fit_service.set_birth(u, day=15, month=6, year=1990, today=TODAY)
    assert (u.birth_day, u.birth_month, u.birth_year, u.sun_sign, u.venus_sign) == (
        15,
        6,
        1990,
        "gemini",
        "taurus",
    )
    fresh = User(phone="+7")
    with pytest.raises(AppError) as exc:
        fit_service.set_birth(fresh, day=1, month=1, year=2010, today=TODAY)
    assert exc.value.error == "too_young"
    assert fresh.birth_year is None and fresh.birth_day is None  # младше 18 — не сохраняем
    with pytest.raises(AppError):
        fit_service.set_birth(fresh, day=31, month=2, year=None, today=TODAY)
    fit_service.set_birth(fresh, day=23, month=10, year=None, today=TODAY)
    assert (fresh.sun_sign, fresh.venus_sign) == ("scorpio", None)


def test_fit_validates_scale_codes_and_unknown() -> None:
    u = User(phone="+7")
    fit_service.set_fit(
        u,
        figure="hourglass",
        height_cm=168,
        size_top="APPAREL_44",
        size_bottom="unknown",
        size_shoe=None,
    )
    assert (u.size_top, u.size_bottom, u.size_shoe) == ("APPAREL_44", "unknown", None)
    with pytest.raises(AppError):
        fit_service.set_fit(
            u, figure="hips", height_cm=168, size_top="44", size_bottom=None, size_shoe=None
        )
    with pytest.raises(AppError):
        fit_service.set_fit(
            u, figure="m", height_cm=168, size_top=None, size_bottom=None, size_shoe=None
        )
