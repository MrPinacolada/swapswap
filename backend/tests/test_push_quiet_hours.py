"""Тихие часы 22:00–09:00 (D-129 п.3).

Окно применяется В ОДНОМ месте — `push_service.notify`, по каждому получателю, перед вызовом
провайдера. Не в провайдере (иначе FCM и APNs разъедутся в политике) и не в вызывающих (точек
фанаута два десятка, одна забытая = пуш в три часа ночи).

Попавший в окно пуш ОТБРАСЫВАЕТСЯ, а не откладывается. Причина в тесте
`test_quiet_hours_do_not_touch_the_db_transition`: заявка, пришедшая в 01:00, сгорает в 05:00
(окно ответа течёт, заморозка — не в этом релизе), и отложенный до 09:00 пуш «Тебя просят
отдать вещь» приехал бы через четыре часа после того, как заявки не стало. Это хуже молчания.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.device_token import DeviceToken
from app.models.user import User
from app.services import geo, push_service
from app.services.push import NoopPushProvider


def _msk(hour: int, minute: int = 0) -> datetime:
    """Момент, который в Europe/Moscow (UTC+3) даёт ровно этот час."""
    return datetime(2026, 8, 31, hour, minute, tzinfo=UTC).replace(hour=(hour - 3) % 24)


@pytest.mark.parametrize(
    ("hour", "quiet"),
    [
        (21, False),  # 21:59 ещё можно
        (22, True),  # 22:00 — уже нельзя
        (2, True),  # окно пересекает полночь
        (8, True),  # 08:59 ещё нельзя
        (9, False),  # 09:00 — снова можно
        (15, False),
    ],
)
def test_quiet_window_boundaries(hour: int, quiet: bool) -> None:
    s = get_settings()
    assert push_service.is_quiet(s, "Москва", now=_msk(hour)) is quiet


def test_unknown_city_falls_back_to_moscow() -> None:
    s = get_settings()
    # Все три города MVP — UTC+3, но час считается через zoneinfo ЯВНО: совпадение офсетов
    # свойство сегодняшнего списка городов, а не закон природы.
    assert push_service.is_quiet(s, None, now=_msk(23)) is True
    assert push_service.is_quiet(s, "Казань", now=_msk(23)) is True
    assert push_service.is_quiet(s, "Тьмутаракань", now=_msk(23)) is True


def test_quiet_hours_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "push_quiet_enabled", False)
    assert push_service.is_quiet(s, "Москва", now=_msk(3)) is False


def test_local_hour_survives_missing_tzdata(monkeypatch: pytest.MonkeyPatch) -> None:
    """Фолбэк теоретический (tzdata в зависимостях), но молчаливая ошибка здесь означала бы
    «пуши всю ночь» — а это хуже приблизительного часа."""

    class _Boom:
        def __init__(self, *_a: object, **_kw: object) -> None:
            raise KeyError("no tzdata")

    # Пояс считает общий `geo.city_tz` (20.10): подменяем там.
    monkeypatch.setattr(geo, "ZoneInfo", _Boom)
    assert push_service.local_hour("Москва", now=_msk(23)) == 23


# ── сквозь фанаут ────────────────────────────────────────────────────────────────────────────


async def _receiver(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Москва", trans_border_consent=True)
        s.add(u)
        await s.flush()
        s.add(DeviceToken(user_id=u.id, token=f"tok{phone}", platform="fcm"))
        return u.id


@pytest.fixture
def push_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[NoopPushProvider]:
    monkeypatch.setattr(get_settings(), "push_provider", "live")
    provider = NoopPushProvider()
    push_service.set_test_provider(provider)
    yield provider
    push_service.set_test_provider(None)


async def test_quiet_hours_drop_the_send(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _receiver(sm, "+79995551001")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: True)
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert push_on.sent == []


async def test_quiet_hours_are_counted_with_platform(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Счётчик обязателен: именно по нему в релизе 2 решается открытый вопрос D-129 п.3 —
    морозить окно ответа или строить очередь отложенной доставки."""
    uid = await _receiver(sm, "+79995551002")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: True)
    await push_service.notify(sm, user_ids=[uid], event_type="deal:requested", entity_id=1)
    async with sm() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT props FROM analytics_events WHERE event_type = 'push_send:quiet_hours'"
                )
            )
        ).all()
    assert len(rows) == 1
    assert rows[0][0] == {"event_type": "deal:requested", "platform": "fcm"}


async def test_outside_quiet_hours_it_delivers(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _receiver(sm, "+79995551003")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: False)
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert len(push_on.sent) == 1


async def test_quiet_hours_do_not_touch_the_db_transition(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Отброшенный пуш не влияет ни на что другое: WS-фанаут, переходы статусов, счётчики
    непрочитанного и Telegram идут как шли. Тихие часы касаются ТОЛЬКО доставки пуша."""
    uid = await _receiver(sm, "+79995551004")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: True)
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.name = "Изменено в той же транзакции"
    await push_service.notify(sm, user_ids=[uid], event_type="deal:requested", entity_id=1)
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.name == "Изменено в той же транзакции"
