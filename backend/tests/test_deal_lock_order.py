"""MED-4 (security review 2026-08-19): единый порядок локов Item → Deal во всём deal_service.

Почему это отдельный файл, а не пара строк в test_deal_confirm: проверяемое свойство —
не поведение одной функции, а ИНВАРИАНТ МОДУЛЯ. Пятое место с обратным порядком, добавленное
через полгода, не сломает ни один функциональный тест — оно просто вернёт дедлок.

Что было: семейство confirm (accept / receiver_confirm / admin_resolve / _timeout_agreed) брало
локи Deal-first, а семейство withdraw/cancel/cascade_delete_item — Item-first (их развернул QS-L8).
Пара «хозяйка снимает вещь» ↔ «получатель жмёт „я забрала“» — обе кнопки живые, обе на экране, —
образовывала цикл. Postgres такое разрывает, убивая одну транзакцию: журналу ничего не грозит
(откат целиком, холд остаётся замороженным), но человек получает 500 на самом ответственном тапе.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.user import User
from app.services import deal_service
from app.services.points_service import apply_ledger_entry, atomic

pytestmark = pytest.mark.asyncio


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _ready_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> tuple[int, int, int, int]:
    """Сделка, доведённая до GIVER_CONFIRMED: остался ровно тап «я забрала». (deal, item, giver,
    receiver)."""
    async with sm() as s, s.begin():
        giver = User(phone="+79995558001", name="Лена", district="Хамовники")
        receiver = User(phone="+79995558002", name="Аня", district="Хамовники")
        cat = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add_all([giver, receiver, cat])
        await s.flush()
        item = Item(
            owner_id=giver.id,
            category_id=cat.id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(item)
        await s.flush()
        gid, rid, iid = giver.id, receiver.id, item.id

    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=rid, tx_type=PointsTxType.SIGNUP_BONUS, amount=50, idempotency_key=f"s:{rid}"
        )

    r = await api.post(f"/items/{iid}/request", headers=_auth(rid))
    assert r.status_code in (200, 201), r.text
    did = r.json()["id"]
    assert (await api.post(f"/deals/{did}/accept", headers=_auth(gid))).status_code == 200
    assert (
        await api.post(f"/deals/{did}/giver-confirm", headers=_auth(gid))
    ).status_code == 200
    return did, iid, gid, rid


async def test_confirm_does_not_deadlock_against_a_holder_of_the_item_lock(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Детерминированное воспроизведение MED-4.

    Сессия `holder` играет роль `cascade_delete_item` («хозяйка снимает вещь»): она уже держит
    строку ВЕЩИ и следом просит строку СДЕЛКИ. Параллельно идёт `receiver_confirm`.

    · Старый порядок (Deal-first): confirm успевает захватить сделку и встаёт в очередь за вещью,
      holder держит вещь и встаёт в очередь за сделкой → цикл, Postgres убивает одну транзакцию.
    · Новый порядок (Item-first): confirm первым делом упирается в вещь и НИЧЕГО не держит,
      поэтому holder спокойно берёт сделку. Цикла нет — только ожидание.

    Никаких sleep-гаданий о победителе: holder захватывает вещь ДО старта задачи, так что
    интерливинг задан жёстко.
    """
    did, iid, _gid, rid = await _ready_deal(api, sm)

    async with sm() as holder, holder.begin():
        # 1. holder держит ВЕЩЬ (как cascade_delete_item на своём первом шаге).
        await holder.execute(select(Item).where(Item.id == iid).with_for_update())

        # 2. confirm стартует и упирается в первый свой лок.
        task = asyncio.create_task(
            deal_service.receiver_confirm(sm, receiver_id=rid, deal_id=did)
        )
        await asyncio.sleep(0.5)  # дать задаче дойти до блокировки
        assert not task.done(), "confirm не заблокировался — тест ничего не проверяет"

        # 3. holder просит СДЕЛКУ. На старом порядке здесь (или в задаче) прилетал дедлок.
        #    deadlock_timeout у Postgres — 1s, поэтому 8s с запасом покрывают детект.
        await asyncio.wait_for(
            holder.execute(select(Deal).where(Deal.id == did).with_for_update()), timeout=8
        )
        # holder закрывает транзакцию → confirm продолжается.

    view = await asyncio.wait_for(task, timeout=15)
    assert view.status.value == "COMPLETED"


async def test_every_dual_lock_site_takes_the_item_first() -> None:
    """Структурная проверка инварианта: в каждой функции, лочащей ОБЕ строки, вещь идёт первой.

    Функциональные тесты этого не поймают: новое место с обратным порядком проходит их все и
    возвращает дедлок молча. Здесь же регрессия видна сразу и с именем функции.
    """
    import inspect
    import re

    src = inspect.getsource(deal_service)
    # Границы функций верхнего уровня.
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"\n(?:async )?def (\w+)\(", src)]
    offenders: list[str] = []
    for i, (pos, name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(src)
        body = src[pos:end]
        # Лок вещи бывает ЯВНЫЙ (`get(Item, …, with_for_update=True)`) и НЕЯВНЫЙ — присваивание
        # `item.<attr> = …`, которое всё равно возьмёт лок строки при флаше. Первая версия теста
        # искала только явный и потому пропустила `decline` и `_timeout_request`: там вещь
        # читалась без лока, но писалась — фактический порядок был Deal→Item (ревью правок
        # 2026-08-20, M-1). Учитываем обе формы, иначе тест снова даст ложное «всё хорошо».
        item_lock = re.search(
            r"get\(\s*Item[^)]*with_for_update=True|select\(\s*Item\b[^;]*?with_for_update\(\)"
            r"|^\s*item\.\w+\s*=",
            body,
            re.S | re.M,
        )
        deal_lock = re.search(
            r"get\(\s*Deal[^)]*with_for_update=True"
            r"|refresh\(\s*deal,\s*with_for_update=True"
            r"|select\(\s*Deal\b[^;]*?with_for_update\(\)",
            body,
            re.S,
        )
        if item_lock and deal_lock and deal_lock.start() < item_lock.start():
            offenders.append(name)

    assert offenders == [], (
        "Deal-row лочится раньше Item-row — это цикл с семейством withdraw/cancel "
        f"(см. «ПОРЯДОК ЛОКОВ» в шапке deal_service): {offenders}"
    )
