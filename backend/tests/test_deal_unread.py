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


async def _deal(sm: async_sessionmaker[AsyncSession], *, giver: int, receiver: int) -> int:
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
        deal = Deal(
            item_id=item.id, giver_id=giver, receiver_id=receiver, status=DealStatus.AGREED
        )
        s.add(deal)
        await s.flush()
        return deal.id


async def _say(
    sm: async_sessionmaker[AsyncSession], deal_id: int, sender_id: int | None, text: str
) -> None:
    async with sm() as s, s.begin():
        s.add(ChatMessage(deal_id=deal_id, sender_id=sender_id, text=text))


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

    sent = await api.post(
        f"/deals/{did}/chat", headers=_auth(receiver), json={"text": "и тебе"}
    )
    assert sent.status_code == 201
    assert "unread_count" not in sent.json()  # ChatMessageRead, а не DealRead — счётчика там нет
