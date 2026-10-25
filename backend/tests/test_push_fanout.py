"""Проводка пушей релиза 1 (D-129 §3): кто получает пуш на каждое событие, и гарды фанаута.

Главный вопрос здесь ровно один и он не про транспорт: КОМУ уходит уведомление. До этого
релиза `push_service.notify` звали три HTTP-хендлера и ни один воркер — то есть пуш существовал
там, где приложение и так открыто, и отсутствовал там, где оно закрыто. Половина тестов ниже
проверяет именно воркерные ветки.

Провайдер ставится ЯВНО через тестовый шов `push_service.set_test_provider`. Раньше фикстура
полагалась на то, что `push_provider="live"` без кред падает в noop, который отчитывается
«доставлено», — то есть вся сюита цементировала ровно тот дефект прода, из-за которого каждый
iOS-пуш в полуконфигурации считался отправленным.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.device_token import DeviceToken
from app.models.user import User
from app.services import push_service
from app.services.push import NoopPushProvider


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    consent: bool = True,
    token: str | None = None,
    platform: str = "fcm",
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            name="Аня",
            city="Москва",
            district="Хамовники",
            trans_border_consent=consent,
        )
        s.add(u)
        await s.flush()
        if token is not None:
            s.add(DeviceToken(user_id=u.id, token=token, platform=platform))
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья")
        s.add(c)
        await s.flush()
        return c.id


@pytest.fixture
def push_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[NoopPushProvider]:
    monkeypatch.setattr(get_settings(), "push_provider", "live")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: False)
    provider = NoopPushProvider()
    push_service.set_test_provider(provider)
    yield provider
    push_service.set_test_provider(None)


def _events(provider: NoopPushProvider) -> list[tuple[str, str]]:
    """(токен, event_type) — токен однозначно называет получателя в этих тестах."""
    return [(tok, payload.event_type) for tok, _platform, payload in provider.sent]


async def _counter(sm: async_sessionmaker[AsyncSession], event: str) -> int:
    async with sm() as s:
        return int(
            await s.scalar(
                text("SELECT count(*) FROM analytics_events WHERE event_type = :e"), {"e": event}
            )
            or 0
        )


# ─────────────────────────── гарды фанаута ───────────────────────────


async def test_kill_switch_sends_nothing(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "push_provider", "noop")
    provider = NoopPushProvider()
    push_service.set_test_provider(provider)
    try:
        uid = await _user(sm, "+79995552001", token="tok-a")
        await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
        assert provider.sent == []
        assert await _counter(sm, "push_send:disabled") == 1
    finally:
        push_service.set_test_provider(None)


async def test_no_consent_no_delivery(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """Согласие читается В МОМЕНТ отправки, а не снимком при постановке задачи (D-122): токен
    живой, устройство есть, доставки нет."""
    uid = await _user(sm, "+79995552002", consent=False, token="tok-a")
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert push_on.sent == []
    assert await _counter(sm, "push_send:no_consent") == 1


async def test_revoked_consent_stops_delivery_immediately(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """Согласие снято уже ПОСЛЕ того, как токен зарегистрирован: доставка обязана прекратиться на
    ближайшем же пуше, потому что флаг читается в момент отправки, а не при постановке задачи."""
    uid = await _user(sm, "+79995552003", token="tok-a")
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(trans_border_consent=False))
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert push_on.sent == []


async def test_transborder_consent_alone_is_enough(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """D-129 (owner 2026-08-31): галка ОДНА. У человека стоит трансграничное согласие и НЕ стоит
    мёртвая колонка `push_transborder_consent` — доставка обязана идти.

    Тест запирает ровно то, ради чего объединение и делалось: пока фанаут читал отдельный флаг, у
    всей живой базы он был `false`, и на проде 31.08 не доехал ни один пуш при двух живых токенах
    (`push_send:no_consent` ×10). Если кто-нибудь вернёт сюда чтение отдельной колонки, тест
    покраснеет здесь, а не через месяц в логах."""
    uid = await _user(sm, "+79995552013", token="tok-solo")
    async with sm() as s, s.begin():
        await s.execute(
            update(User).where(User.id == uid).values(push_transborder_consent=False)
        )
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert len(push_on.sent) == 1
    assert await _counter(sm, "push_send:no_consent") == 0


async def test_deleted_account_gets_nothing(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    uid = await _user(sm, "+79995552004", token="tok-a")
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(deleted_at=datetime.now(UTC)))
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert push_on.sent == []
    # Молча: удалённый аккаунт — не «отказ доставки», считать его в воронке нечего.
    assert await _counter(sm, "push_send:no_consent") == 0


async def test_no_token_is_counted(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    uid = await _user(sm, "+79995552005")
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    assert push_on.sent == []
    assert await _counter(sm, "push_send:no_token") == 1


async def test_fanout_is_idempotent(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """Повтор идемпотентного действия не должен слать второе уведомление."""
    uid = await _user(sm, "+79995552006", token="tok-a")
    for _ in range(3):
        await push_service.notify(sm, user_ids=[uid], event_type="deal:completed", entity_id=42)
    assert len(push_on.sent) == 1
    assert await _counter(sm, "push_send:duplicate") == 2


async def test_dedup_discriminator_allows_distinct_pushes(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """Одна сущность законно порождает несколько разных пушей: у напоминаний это timepoint, у
    чата — id сообщения. Без дискриминатора второе сообщение в сделке не уведомило бы никогда."""
    uid = await _user(sm, "+79995552007", token="tok-a")
    await push_service.notify(
        sm, user_ids=[uid], event_type="deal:reminder", entity_id=9, dedup="4"
    )
    await push_service.notify(
        sm, user_ids=[uid], event_type="deal:reminder", entity_id=9, dedup="71"
    )
    assert len(push_on.sent) == 2


async def test_chat_rate_limit_one_per_minute(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    uid = await _user(sm, "+79995552008", token="tok-a")
    for msg_id in (1, 2, 3):
        await push_service.notify(
            sm,
            user_ids=[uid],
            event_type="deal:message",
            entity_id=5,
            dedup=str(msg_id),
            rate_limit=True,
        )
    assert len(push_on.sent) == 1
    assert await _counter(sm, "push_send:rate_limited") == 2


async def test_dead_token_is_pruned_and_network_error_is_not(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FCM `UNREGISTERED` / APNs `410` возвращают ЗНАЧЕНИЕ токена, а не user_id — ради этого в
    D-129 и появился UNIQUE(token). Сетевой сбой токен трогать не должен."""
    from app.services.push import PushOutcome, PushResult

    dead = await _user(sm, "+79995552009", token="tok-dead")
    alive = await _user(sm, "+79995552010", token="tok-alive")

    async def _send(*, token: str, platform: str, payload: object) -> PushResult:
        if token == "tok-dead":
            return PushResult(PushOutcome.INVALID_TOKEN, status=410, reason="Unregistered")
        return PushResult(PushOutcome.ERROR, status=503, reason="ServiceUnavailable")

    monkeypatch.setattr(push_on, "send", _send)
    await push_service.notify(sm, user_ids=[dead, alive], event_type="deal:accepted", entity_id=1)
    async with sm() as s:
        left = list(await s.scalars(text("SELECT token FROM device_tokens ORDER BY token")))
    assert left == ["tok-alive"]
    assert await _counter(sm, "push_token:pruned") == 1
    assert await _counter(sm, "push_send:provider_error") == 1


async def test_data_mode_sends_an_empty_envelope(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Режим «буква инварианта»: в конверте только код события и номер объекта.

    Режим рабочий, но НЕ дефолтный (владелец, 2026-08-31): в нём человек не видит ни одного
    уведомления ни на одной платформе — см. соседний тест про дефолт. Тест держит сам конверт,
    чтобы возврат к «data» оставался осознанным выбором, а не сюрпризом.
    """
    monkeypatch.setattr(get_settings(), "push_copy_mode", "data")
    uid = await _user(sm, "+79995552011", token="tok-a")
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=3)
    payload = push_on.sent[0][2]
    assert payload.title is None and payload.body is None
    assert payload.model_dump(exclude_none=True) == {"event_type": "deal:accepted", "entity_id": 3}


async def test_default_copy_mode_is_alert_so_a_push_is_actually_visible(
    sm: async_sessionmaker[AsyncSession], push_on: NoopPushProvider
) -> None:
    """Дефолт обязан совпадать с тем, как система работает на самом деле.

    В «data» доставка проходит и пишет `sent`, а уведомления не видит никто: Android в фоне не
    будит JS и рисует баннер только при непустом title/text, iOS отдаёт пустой конверт фоновой
    задаче expo-task-manager, которой у нас нет. Тихий отказ фичи с зелёными метриками —
    ровно тот класс, на котором мы уже теряли недели. Если кто-то вернёт дефолт в «data»,
    краснеет этот тест, а не прод через две недели.
    """
    from app.services import push_copy

    uid = await _user(sm, "+79995552013", token="tok-a")
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=3)
    payload = push_on.sent[0][2]
    # Сверяемся с реестром, а не с копипастой строки: тест про режим доставки («в шторке что-то
    # видно»), а не про формулировку — иначе он краснеет на каждой правке копирайта и его чинят
    # подгонкой литерала, теряя смысл. Ключ проверяется тоже: взяли копию ИМЕННО этого события.
    assert payload.title == push_copy.copy_for("deal:accepted").title
    assert payload.title and payload.body  # непустые — иначе баннера не будет ни на одной ОС


async def test_alert_mode_uses_constant_copy_only(
    sm: async_sessionmaker[AsyncSession],
    push_on: NoopPushProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Вариант B §0: константа, выбранная по event_type, без единой подстановки. Имени
    пользователя и названия вещи в тексте нет и быть не может."""
    from app.services import push_copy

    monkeypatch.setattr(get_settings(), "push_copy_mode", "alert")
    uid = await _user(sm, "+79995552012", token="tok-a")
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=3)
    payload = push_on.sent[0][2]
    assert payload.title == push_copy.copy_for("deal:accepted").title
    assert payload.body and "Аня" not in payload.body and "Платье" not in payload.body


# ─────────────────────────── проводка: сделки (REST) ───────────────────────────


# ─────────────────────────── проводка: чат ───────────────────────────


# ─────────────────────────── проводка: воркеры ───────────────────────────


async def _run_timeouts(
    monkeypatch: pytest.MonkeyPatch, sm: async_sessionmaker[AsyncSession]
) -> dict[str, int]:
    """Крон таймаутов на тестовой инфраструктуре.

    Подменяются ОБА модульных синглтона: фабрика сессий (иначе воркер пойдёт в боевую базу) и
    клиент Valkey (глобальный async-клиент не переживает смену event loop между тестами — та же
    причина, по которой фикстура `api` заводит себе отдельный).
    """
    from redis.asyncio import Redis

    from app.workers import deal_timeout

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(deal_timeout, "SessionFactory", sm)
    monkeypatch.setattr(deal_timeout, "redis", client)
    try:
        return await deal_timeout.run_deal_timeouts({})
    finally:
        await client.aclose()


# ─────────────────────────── проводка: модерация ───────────────────────────


# ─────────────────────────── тексты ───────────────────────────


def test_copy_registry_covers_every_live_event() -> None:
    from app.services import push_copy

    for event in (
        "feedback:replied",
        "look:tryon_done",
        "today:ready",
        "stylist:answered",
        "mood:ready",
        "access:granted",
        "shop:price_drop",
    ):
        assert push_copy.copy_for(event) is not push_copy.copy_for("нет такого события")
    # Пуши линии Даром сняты вместе с ней (25.10): в реестре их нет, такой тип получил бы общий
    # запасной текст.
    assert not any(k.startswith(("deal:", "item:")) for k in push_copy.known_event_types())


def test_copy_never_says_neighbours() -> None:
    """Запрет владельца: «сосед», «рядом», «в твоём районе» в текстах пушей не бывает."""
    from app.services import push_copy

    for event in push_copy.known_event_types():
        copy = push_copy.copy_for(event)
        text = (copy.title + copy.body).lower()
        for word in ("сосед", "рядом", "в твоём районе"):
            assert word not in text, (event, word)


def test_copy_has_no_interpolation_placeholders() -> None:
    """Подстановка = персонализация = нарушение D-129 п.2. Констант должно хватать."""
    from app.services import push_copy

    for event in push_copy.known_event_types():
        copy = push_copy.copy_for(event)
        assert "{" not in copy.title + copy.body, event
        assert len(copy.title) <= 30 and len(copy.body) <= 90, event
