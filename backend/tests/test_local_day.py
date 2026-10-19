"""SWAP 2.0, волна 0 (§3.3): «сегодня» — местная дата города человека, не UTC.

Образ дня и суточные потолки 2.0 обязаны начинать новый день в полночь человека: по UTC у
Владивостока «новый день» наступал в 10 утра, у Москвы — в 3 ночи.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from app.services import geo


def test_local_day_moves_with_city_time_zone() -> None:
    late_utc = datetime(2026, 10, 19, 21, 30, tzinfo=UTC)  # 00:30 МСК, 07:30 во Владивостоке
    assert geo.local_day("Москва", late_utc) == date(2026, 10, 20)
    assert geo.local_day("Владивосток", late_utc) == date(2026, 10, 20)
    morning_utc = datetime(2026, 10, 19, 5, 0, tzinfo=UTC)  # 08:00 МСК, 15:00 во Владивостоке
    assert geo.local_day("Москва", morning_utc) == date(2026, 10, 19)
    early_utc = datetime(2026, 10, 19, 13, 0, tzinfo=UTC)  # 23:00 во Владивостоке
    assert geo.local_day("Владивосток", early_utc) == date(2026, 10, 19)
    assert geo.local_day("Владивосток", datetime(2026, 10, 19, 14, 1, tzinfo=UTC)) == date(
        2026, 10, 20
    )


def test_unknown_or_missing_city_falls_back_to_moscow() -> None:
    late_utc = datetime(2026, 10, 19, 21, 30, tzinfo=UTC)
    assert geo.local_day(None, late_utc) == date(2026, 10, 20)
    assert geo.local_day("Атлантида", late_utc) == date(2026, 10, 20)


def test_every_supported_city_has_a_time_zone() -> None:
    assert set(geo.SUPPORTED_CITIES) <= set(geo.CITY_TZ)
