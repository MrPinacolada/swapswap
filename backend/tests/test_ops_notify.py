"""D-88: служебные уведомления оператора в Telegram.

Главное здесь — не «сообщение доставилось», а ЧТО в нём. Telegram зарубежный (ст. 12 152-ФЗ),
и инвариант «наружу уходит только факт события» держится сейчас на дисциплине вызывающего.
Тест на белый список полей превращает его в проверяемый: иначе однажды кто-нибудь добавит в
payload имя заявителя, и узнаем мы об этом от РКН, а не от CI.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.enums import OpsNotifyTargetKind, TelegramLinkState
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.services import ops_notify
from app.services.ops_notify import OpsEvent

_PASSWORD = "test-admin-password-abcdef"


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    name: str = "Оператор",
    moderator: bool = False,
    consent: bool = True,
    chat_id: int | None = None,
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=name, is_moderator=moderator, telegram_consent=consent)
        s.add(u)
        await s.flush()
        if chat_id is not None:
            s.add(TelegramLink(user_id=u.id, chat_id=chat_id, state=TelegramLinkState.ACTIVE))
        return u.id


async def _target(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    async with sm() as s, s.begin():
        t = OpsNotifyTarget(kind=OpsNotifyTargetKind.MODERATOR, user_id=user_id)
        s.add(t)
        await s.flush()
        return t.id


# ---- Инвариант: наружу не уходит ПД --------------------------------------------------------

# Всё, что НИКОГДА не должно попасть в сообщение бота. Список намеренно грубый: если строка
# такого вида окажется в тексте, значит вызывающий начал передавать пользовательские данные.
_FORBIDDEN = ("+7", "@", "ул.", "д.", "кв.")


@pytest.mark.parametrize(
    "event,payload",
    [
        (
            OpsEvent.SEED_DEAL_REQUESTED,
            {
                "item_title": "Шерстяное пальто",
                "item_id": 1,
                "seed_name": "Марина",
                "deadline_msk": "14:30",
            },
        ),
        (OpsEvent.SEED_DEAL_MESSAGE, {"deal_id": 7, "seed_name": "Марина"}),
        (OpsEvent.SEED_DEAL_DISPUTED, {"deal_id": 7, "seed_name": "Марина"}),
        (
            OpsEvent.PICKUP_REQUESTED,
            {"public_ref": "PK-2026-0001", "city": "Казань", "items_estimate": "до 5 вещей"},
        ),
        (
            OpsEvent.SHOP_CATALOG_DROP,
            {"connector_key": "admitad_finn_flare", "previous_active": 1200, "active": 400},
        ),
        (OpsEvent.TEST, {}),
    ],
)
def test_message_carries_no_pd(event: OpsEvent, payload: dict[str, object]) -> None:
    text = ops_notify.build_text(event, payload)
    assert text
    for needle in _FORBIDDEN:
        assert needle not in text, f"в сообщении {event.value} оказалось похожее на ПД: {needle}"


def test_request_message_names_the_deadline() -> None:
    """Без дедлайна уведомление не меняет поведение: непонятно, открывать ноутбук сейчас или
    можно утром. А окно на ответ — 12 часов (D-174), после чего сделка сгорает сама."""
    text = ops_notify.build_text(
        OpsEvent.SEED_DEAL_REQUESTED,
        {"item_title": "Пальто", "item_id": 1, "seed_name": "Марина", "deadline_msk": "14:30"},
    )
    assert "14:30" in text and "МСК" in text


def test_deadline_is_moscow_time() -> None:
    created = datetime(2026, 8, 10, 9, 0, tzinfo=UTC)
    assert ops_notify.deadline_msk(created, 6) == "18:00"  # 09:00 UTC + 6ч + 3ч МСК


# ---- Резолв адресатов ----------------------------------------------------------------------


async def test_target_follows_the_moderator_not_the_saved_chat(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Чат резолвится в момент отправки. Иначе сработает правило «последний привязавшийся
    забирает чат» (D-65), и сохранённый chat_id однажды доставится другому человеку."""
    uid = await _user(sm, "+79995550001", moderator=True, chat_id=111)
    await _target(sm, uid)
    async with sm() as session:
        resolved = await ops_notify.resolve_targets(session)
    assert [r.chat_id for r in resolved] == [111]

    # Чат перелинковали к другому аккаунту → привязка умерла → цель молча выключается.
    async with sm() as s, s.begin():
        link = await s.get(TelegramLink, uid)
        assert link is not None
        link.chat_id = None
        link.state = TelegramLinkState.DISABLED
    async with sm() as session:
        assert await ops_notify.resolve_targets(session) == []


async def test_target_dies_when_role_is_revoked(sm: async_sessionmaker[AsyncSession]) -> None:
    """Роль перечитывается на КАЖДОЙ отправке: снятый is_moderator обязан гасить цель, а не
    «работать, потому что когда-то была добавлена»."""
    uid = await _user(sm, "+79995550002", moderator=True, chat_id=222)
    await _target(sm, uid)
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.is_moderator = False
    async with sm() as session:
        assert await ops_notify.resolve_targets(session) == []


async def test_target_dies_when_consent_is_withdrawn(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid = await _user(sm, "+79995550003", moderator=True, chat_id=333)
    await _target(sm, uid)
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.telegram_consent = False
    async with sm() as session:
        assert await ops_notify.resolve_targets(session) == []


async def test_disabled_target_is_skipped(sm: async_sessionmaker[AsyncSession]) -> None:
    uid = await _user(sm, "+79995550004", moderator=True, chat_id=444)
    target_id = await _target(sm, uid)
    async with sm() as s, s.begin():
        t = await s.get(OpsNotifyTarget, target_id)
        assert t is not None
        t.enabled = False
    async with sm() as session:
        assert await ops_notify.resolve_targets(session) == []


# ---- Отправка ------------------------------------------------------------------------------


async def test_send_is_off_by_default(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Рубильник выключен, пока адресат не настроен: слать некуда, а молчащий канал лучше
    сообщений в никуда. Redis сюда даже не доходит — проверка флага стоит первой."""
    monkeypatch.setattr(get_settings(), "seed_notify_enabled", False)
    sent = await ops_notify.send(
        sm,
        cast("Redis", None),
        get_settings(),
        event=OpsEvent.TEST,
        entity_id=0,
        payload={},
    )
    assert sent == 0


# ---- Пикер в CRM ---------------------------------------------------------------------------


async def test_candidates_show_non_moderators_but_forbid_adding(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Не-модератора видно в поиске (иначе «я же знаю, что он привязал бота» читается как
    поломка), но добавить нельзя: человек привязывал бота под свои коды входа, а не под
    операционку платформы."""
    mod = await _user(sm, "+79995550010", name="Влад", moderator=True, chat_id=555)
    plain = await _user(sm, "+79995550011", name="Гость", chat_id=666)
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    login = await api.post("/admin/login", json={"password": _PASSWORD})
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}

    found = await api.get("/admin/notify-targets/candidates", headers=h)
    assert found.status_code == 200, found.text
    by_id = {c["user_id"]: c for c in found.json()}
    assert by_id[mod]["can_add"] is True
    assert by_id[plain]["can_add"] is False

    bad = await api.post("/admin/notify-targets", headers=h, json={"user_id": plain})
    assert bad.status_code == 403 and bad.json()["error"] == "target_not_moderator"

    ok = await api.post("/admin/notify-targets", headers=h, json={"user_id": mod})
    assert ok.status_code == 201, ok.text
    assert ok.json()["deliverable"] is True


async def test_candidates_search_by_name(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995550020", name="Марина", moderator=True, chat_id=777)
    await _user(sm, "+79995550021", name="Пётр", chat_id=888)
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    login = await api.post("/admin/login", json={"password": _PASSWORD})
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}

    r = await api.get("/admin/notify-targets/candidates", headers=h, params={"q": "мар"})
    assert r.status_code == 200, r.text
    assert [c["name"] for c in r.json()] == ["Марина"]


async def test_target_list_reports_broken_delivery(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Недоставка обязана быть ВИДНА: молчащий канал читается как «событий не было», и владелец
    перестаёт открывать CRM ровно тогда, когда уведомления перестали доходить."""
    mod = await _user(sm, "+79995550030", moderator=True, chat_id=999)
    await _target(sm, mod)
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    login = await api.post("/admin/login", json={"password": _PASSWORD})
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}

    async with sm() as s, s.begin():
        link = await s.get(TelegramLink, mod)
        assert link is not None
        link.state = TelegramLinkState.BLOCKED

    r = await api.get("/admin/notify-targets", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()[0]["deliverable"] is False
