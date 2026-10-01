"""D-110: непрочитанные сообщения в чате сделки — счётчик, отметка прочтения, инварианты.

Регрессия здесь молчит и стоит дорого: жалоба владельца была ровно про то, что входящее сообщение
не даёт НИКАКОГО сигнала. Если счётчик перестанет считать — вернётся исходная беда, но уже
незаметно, потому что поле в ответе останется на месте и будет отдавать ноль.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus
from app.models.item import Item
from app.models.user import User

pytestmark = pytest.mark.asyncio


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="kazan")
        s.add(u)
        await s.flush()
        return u.id


async def _deal(
    sm: async_sessionmaker[AsyncSession],
    *,
    giver: int,
    receiver: int,
    status: DealStatus = DealStatus.AGREED,
) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        item = Item(
            owner_id=giver,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.RESERVED,
        )
        s.add(item)
        await s.flush()
        deal = Deal(item_id=item.id, giver_id=giver, receiver_id=receiver, status=status)
        s.add(deal)
        await s.flush()
        return deal.id


async def _say(
    sm: async_sessionmaker[AsyncSession], deal_id: int, sender_id: int | None, text: str
) -> int:
    async with sm() as s, s.begin():
        msg = ChatMessage(deal_id=deal_id, sender_id=sender_id, text=text)
        s.add(msg)
        await s.flush()
        return msg.id


async def _deals(api: httpx.AsyncClient, uid: int) -> list[dict]:
    r = await api.get("/deals", headers=_auth(uid))
    assert r.status_code == 200
    return r.json()


async def test_unread_counts_partner_messages_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Считаются ТОЛЬКО сообщения партнёра. Свои и системные — нет.

    Системные (`sender_id IS NULL`) исключены не из вкусовщины: их сервер пишет сам в момент
    accept(), и без этого правила счётчик загорался бы у обоих ещё до того, как человек написал
    хоть слово. Свои — защита от «вижу непрочитанное по собственной реплике».
    """
    giver = await _user(sm, "+79995551001")
    receiver = await _user(sm, "+79995551002")
    did = await _deal(sm, giver=giver, receiver=receiver)

    await _say(sm, did, None, "Заявка принята")  # системное
    await _say(sm, did, giver, "Привет, когда заберёшь?")  # партнёр для получателя
    await _say(sm, did, receiver, "Сегодня вечером")  # своё для получателя

    rows = await _deals(api, receiver)
    assert [d["unread_count"] for d in rows] == [1]
    assert rows[0]["last_message_at"] is not None

    # У отдающего непрочитано ровно одно — реплика получателя.
    assert [d["unread_count"] for d in await _deals(api, giver)] == [1]


async def test_mark_read_clears_and_is_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+79995551003")
    receiver = await _user(sm, "+79995551004")
    did = await _deal(sm, giver=giver, receiver=receiver)
    await _say(sm, did, giver, "первое")
    await _say(sm, did, giver, "второе")

    assert (await _deals(api, receiver))[0]["unread_count"] == 2

    r = await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))
    assert r.status_code == 204
    assert (await _deals(api, receiver))[0]["unread_count"] == 0

    # Повтор ничего не ломает и не откатывает знак назад.
    assert (await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))).status_code == 204
    assert (await _deals(api, receiver))[0]["unread_count"] == 0

    # Отметка ОДНОЙ стороны не гасит счётчик другой — знаки независимы.
    assert (await _deals(api, giver))[0]["unread_count"] == 0  # получатель ничего не писал
    await _say(sm, did, receiver, "ответ")
    assert (await _deals(api, giver))[0]["unread_count"] == 1
    assert (await _deals(api, receiver))[0]["unread_count"] == 0


async def test_new_message_after_read_counts_again(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Знак не «залипает»: прочитал — пришло новое — снова непрочитано."""
    giver = await _user(sm, "+79995551005")
    receiver = await _user(sm, "+79995551006")
    did = await _deal(sm, giver=giver, receiver=receiver)
    await _say(sm, did, giver, "раз")
    await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))
    assert (await _deals(api, receiver))[0]["unread_count"] == 0

    await _say(sm, did, giver, "два")
    assert (await _deals(api, receiver))[0]["unread_count"] == 1


async def test_mark_read_on_empty_chat_and_foreign_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Пустой чат — успех и ноль (сдвигать некуда). Чужая сделка — 404, а не молчаливый успех."""
    giver = await _user(sm, "+79995551007")
    receiver = await _user(sm, "+79995551008")
    stranger = await _user(sm, "+79995551009")
    did = await _deal(sm, giver=giver, receiver=receiver)

    assert (await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))).status_code == 204
    assert (await _deals(api, receiver))[0]["unread_count"] == 0

    r = await api.post(f"/deals/{did}/chat/read", headers=_auth(stranger))
    assert r.status_code == 404


async def test_unread_absent_on_action_responses(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """`unread_count` заполняет ТОЛЬКО списочный эндпоинт — как `item_title` (schemas/deal.py).

    Ответы действий контекст вещи и так не несут; если счётчик начнёт приезжать и там, клиент
    получит два источника правды с разной свежестью.
    """
    giver = await _user(sm, "+79995551010")
    receiver = await _user(sm, "+79995551011")
    did = await _deal(sm, giver=giver, receiver=receiver)
    await _say(sm, did, giver, "привет")

    sent = await api.post(f"/deals/{did}/chat", headers=_auth(receiver), json={"text": "и тебе"})
    assert sent.status_code == 201
    assert "unread_count" not in sent.json()  # ChatMessageRead, а не DealRead — счётчика там нет
    # D-174: только что родившееся сообщение прочитанным быть не может.
    assert sent.json()["read_by_partner"] is False


# ── D-174: галки прочтения ─────────────────────────────────────────────────────────────────────


async def _chat_flags(api: httpx.AsyncClient, did: int, uid: int) -> dict[int, bool]:
    r = await api.get(f"/deals/{did}/chat", headers=_auth(uid))
    assert r.status_code == 200
    return {m["id"]: m["read_by_partner"] for m in r.json()}


def _ws_recorder(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, dict[str, object]]]:
    from app.ws.manager import manager

    sent: list[tuple[int, dict[str, object]]] = []

    async def _record(user_id: int, payload: dict[str, object]) -> None:
        sent.append((user_id, payload))

    monkeypatch.setattr(manager, "send_to_user", _record)
    return sent


async def test_history_marks_only_my_messages_the_partner_read(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Флаг стоит у МОИХ сообщений до знака партнёра. Чужие и системные — никогда: галка
    рисуется только в своём пузыре, и флаг у чужого сообщения означал бы, что клиент гадает."""
    giver = await _user(sm, "+79995551012")
    receiver = await _user(sm, "+79995551013")
    did = await _deal(sm, giver=giver, receiver=receiver)
    system = await _say(sm, did, None, "Договоритесь о встрече")
    first = await _say(sm, did, giver, "раз")
    second = await _say(sm, did, giver, "два")
    await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))
    third = await _say(sm, did, giver, "три")
    answer = await _say(sm, did, receiver, "ответ")

    giver_view = await _chat_flags(api, did, giver)
    assert giver_view == {system: False, first: True, second: True, third: False, answer: False}
    # У получателя своё «ответ» отдающая ещё не открывала; чужие флагов не несут.
    assert not any((await _chat_flags(api, did, receiver)).values())


async def test_up_to_caps_the_mark_at_what_was_rendered(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Блокер BA: знак встаёт по ОТРИСОВАННОМУ сообщению. Пришедшее после отрисовки не получает
    галку и остаётся в счётчике непрочитанного. `up_to` больше последнего id — не беда: знак
    встаёт на настоящее последнее сообщение, а не на выдуманный id."""
    giver = await _user(sm, "+79995551014")
    receiver = await _user(sm, "+79995551015")
    did = await _deal(sm, giver=giver, receiver=receiver)
    seen = await _say(sm, did, giver, "увидела")
    late = await _say(sm, did, giver, "прилетело позже")

    r = await api.post(f"/deals/{did}/chat/read?up_to={seen}", headers=_auth(receiver))
    assert r.status_code == 204
    assert await _chat_flags(api, did, giver) == {seen: True, late: False}
    assert (await _deals(api, receiver))[0]["unread_count"] == 1

    await api.post(f"/deals/{did}/chat/read?up_to={late + 1000}", headers=_auth(receiver))
    assert await _chat_flags(api, did, giver) == {seen: True, late: True}
    async with sm() as s:
        assert (await s.get(Deal, did)).receiver_read_up_to == late  # type: ignore[union-attr]


async def test_read_event_goes_to_partner_only_and_only_on_move(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`deal:read` — второй стороне и только при реальном сдвиге. Повтор, откат `up_to` назад и
    пустой чат молчат: иначе каждое открытие экрана дёргало бы клиент собеседника впустую."""
    sent = _ws_recorder(monkeypatch)
    giver = await _user(sm, "+79995551016")
    receiver = await _user(sm, "+79995551017")
    did = await _deal(sm, giver=giver, receiver=receiver)

    await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))  # пустой чат
    assert sent == []

    first = await _say(sm, did, giver, "раз")
    second = await _say(sm, did, giver, "два")
    await api.post(f"/deals/{did}/chat/read?up_to={second}", headers=_auth(receiver))
    assert sent == [(giver, {"type": "deal:read", "deal_id": did, "read_up_to": second})]

    sent.clear()
    await api.post(f"/deals/{did}/chat/read?up_to={second}", headers=_auth(receiver))
    await api.post(f"/deals/{did}/chat/read?up_to={first}", headers=_auth(receiver))
    await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))
    assert sent == []


async def test_cancelled_deal_shows_no_receipts(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legal-гейт: после отмены отметку о прочтении не показываем — как и профиль (D-40). Сам
    знак при этом двигается: счётчик непрочитанного живёт в любом статусе."""
    sent = _ws_recorder(monkeypatch)
    giver = await _user(sm, "+79995551018")
    receiver = await _user(sm, "+79995551019")
    did = await _deal(sm, giver=giver, receiver=receiver, status=DealStatus.CANCELLED)
    msg = await _say(sm, did, giver, "жаль")

    assert (await api.post(f"/deals/{did}/chat/read", headers=_auth(receiver))).status_code == 204
    assert sent == []
    assert await _chat_flags(api, did, giver) == {msg: False}
    async with sm() as s:
        assert (await s.get(Deal, did)).receiver_read_up_to == msg  # type: ignore[union-attr]
