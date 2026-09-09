"""D-103: снятие ОПУБЛИКОВАННОЙ вещи модератором.

Проверяем не «ручка отвечает 200», а три инварианта, которые ломаются молча:
* холд получательницы возвращается ровно один раз, и фоновые свипы не дописывают второй
  (журнал append-only — напечатанные баллы оттуда не убрать);
* рейтинг не проседает НИ У КОГО: административное решение — не поступок сторон;
* пересдача после снятия закрыта, а обратный ход у модератора есть.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealCancelReason,
    DealStatus,
    ItemCondition,
    ItemStatus,
    PointsTxType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services import deal_service
from app.services.moderation import StubModerationProvider
from app.services.moderation_service import process_item_moderation
from app.services.points_service import apply_ledger_entry, atomic, get_balance

pytestmark = pytest.mark.asyncio

_REASON = {
    "reason": "prohibited_item",
    "reason_text": "Косметика — по правилам её отдавать нельзя.",
}


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    category_id: int,
    *,
    price: int = 7,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=status,
            condition=ItemCondition.GOOD,
            price_points=price,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker[AsyncSession], user_id: int, amount: int) -> None:
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"seed:{user_id}",
        )


async def _held_deal(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    giver_id: int,
    receiver_id: int,
    price: int,
    status: DealStatus = DealStatus.AGREED,
) -> int:
    """Сделка с РЕАЛЬНЫМ холдом в журнале — иначе проверка возврата ничего не проверяет."""
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=receiver_id,
            tx_type=PointsTxType.HOLD,
            amount=-price,
            idempotency_key=f"hold:test:{item_id}:{receiver_id}",
            related_item_id=item_id,
        )
        now = datetime.now(UTC)
        deal = Deal(
            item_id=item_id,
            giver_id=giver_id,
            receiver_id=receiver_id,
            status=status,
            accepted_at=now,
            giver_confirmed_at=now if status == DealStatus.GIVER_CONFIRMED else None,
        )
        s.add(deal)
        item = await s.get(Item, item_id)
        assert item is not None
        item.status = ItemStatus.RESERVED
        await s.flush()
        return deal.id


async def _completed_history(
    sm: async_sessionmaker[AsyncSession],
    *,
    giver_id: int,
    receiver_id: int,
    category_id: int,
    n: int,
) -> None:
    """N успешно завершённых сделок между теми же двумя. Нужны, чтобы рейтинг вообще ЗАГОВОРИЛ:
    ниже трёх сделок (D-13) он у всех нейтральные 4.0 независимо от исходов, и на таком фоне
    амнистия неотличима от штрафа."""
    async with sm() as s, s.begin():
        now = datetime.now(UTC)
        for i in range(n):
            item = Item(
                owner_id=giver_id,
                category_id=category_id,
                photos=["items/x.jpg"],
                title=f"Прошлая вещь {i}",
                status=ItemStatus.HANDED_OVER,
                condition=ItemCondition.GOOD,
                price_points=7,
            )
            s.add(item)
            await s.flush()
            s.add(
                Deal(
                    item_id=item.id,
                    giver_id=giver_id,
                    receiver_id=receiver_id,
                    status=DealStatus.COMPLETED,
                    accepted_at=now,
                )
            )


async def _releases(sm: async_sessionmaker[AsyncSession], user_id: int) -> list[int]:
    async with sm() as s:
        rows = await s.scalars(
            select(PT.amount).where(PT.user_id == user_id, PT.type == PointsTxType.RELEASE)
        )
        return list(rows)


async def test_takedown_active_item_rejects_with_moderator_text(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79992220001")
    owner = await _user(sm, "+79992220002")
    item_id = await _item(sm, owner, await _category(sm))

    r = await api.post(
        f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED"
    assert r.json()["cancelled_deals"] == 0 and r.json()["released_points"] == 0

    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.REJECTED
        # Текст модератора виден пользователю дословно — это и есть смысл фичи.
        assert item.rejected_reason == _REASON["reason_text"]
        meta = item.moderation_meta or {}
        # Ключ ИМЕННО reason_code: на него смотрят и WS-payload, и REST — по нему мобильная
        # карточка понимает, что вещь снята, и прячет «Исправить и отправить снова».
        assert meta["reason_code"] == "moderator_takedown"
        assert meta["manual_takedown"] is True
        assert meta["takedown_reason"] == "prohibited_item"
        assert meta["takedown_from_status"] == "ACTIVE"
        # Ретеншн-якорь ставит листенер жизненного цикла, руками его никто не трогает.
        assert item.terminal_at is not None


async def test_takedown_releases_hold_and_spares_both_ratings(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Ядро D-103: получательница получает баллы назад, и рейтинг не падает ни у кого.

    Рейтинг проверяем ЧИСЛОМ, а не косвенно: общий предикат амнистии требует
    `cancelled_by IS NOT NULL`, и без отдельной ветки под MODERATOR_TAKEDOWN обе стороны
    получили бы просадку за решение администрации.
    """
    mod = await _moderator(sm, "+79992220010")
    owner = await _user(sm, "+79992220011")
    receiver = await _user(sm, "+79992220012")
    cid = await _category(sm)
    await _completed_history(sm, giver_id=owner, receiver_id=receiver, category_id=cid, n=3)
    item_id = await _item(sm, owner, cid, price=7)
    await _grant(sm, receiver, 9)
    deal_id = await _held_deal(sm, item_id=item_id, giver_id=owner, receiver_id=receiver, price=7)
    assert await _balance(sm, receiver) == 2  # 9 − 7 в холде

    r = await api.post(
        f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    assert r.json()["released_points"] == 7 and r.json()["cancelled_deals"] == 1

    assert await _balance(sm, receiver) == 9  # холд вернулся полностью
    assert await _releases(sm, receiver) == [7]  # ровно один RELEASE, не два

    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        assert deal is not None
        assert deal.status == DealStatus.CANCELLED
        assert deal.cancel_reason == DealCancelReason.MODERATOR_TAKEDOWN
        # Инициатор — не сторона сделки, поэтому квоту честных отмен takedown не тратит никому.
        assert deal.cancelled_by is None
        assert deal.cancelled_at is not None
        # 3 завершённых из 3 в знаменателе = ★5.0. Не будь у MODERATOR_TAKEDOWN своей ветки
        # амнистии, снятая сделка попала бы в знаменатель четвёртой, и обе стороны получили бы
        # 5 × 3/4 = ★3.75 за решение, которое приняли не они.
        for uid in (owner, receiver):
            user = await s.get(User, uid)
            assert user is not None and user.rating == 5.0


async def test_timeout_sweep_does_not_double_release_after_takedown(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Авто-зачёт T6 идёт по своему ключу CREDIT, а takedown уже вернул холд по `:takedown` —
    дедуп журнала тут не спасает, защищает только проверка статуса вещи. Была бы она сравнением
    с одним WITHDRAWN, takedown прошёл бы мимо неё: снятой вещи дописали бы CREDIT хозяйке и
    HANDED_OVER. (До D-141 то же самое проверялось на свипе T5; его больше нет.)"""
    mod = await _moderator(sm, "+79992220020")
    owner = await _user(sm, "+79992220021")
    receiver = await _user(sm, "+79992220022")
    item_id = await _item(sm, owner, await _category(sm), price=7)
    await _grant(sm, receiver, 9)
    deal_id = await _held_deal(sm, item_id=item_id, giver_id=owner, receiver_id=receiver, price=7)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 200

    # Свип видит сделку «просроченной» и попытался бы закрыть её в пользу хозяйки.
    async with sm() as s, s.begin():
        deal = await s.get(Deal, deal_id)
        assert deal is not None
        deal.status = DealStatus.GIVER_CONFIRMED
        deal.giver_confirmed_at = datetime.now(UTC) - timedelta(days=30)
    assert (
        await deal_service._timeout_giver_confirmed(
            sm, deal_id, datetime.now(UTC) - timedelta(hours=72)
        )
        is None
    )
    assert await _releases(sm, receiver) == [7]
    assert await _balance(sm, receiver) == 9
    assert await _balance(sm, owner) == 0


async def test_takedown_blocked_on_dispute_and_handed_over(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79992220030")
    owner = await _user(sm, "+79992220031")
    receiver = await _user(sm, "+79992220032")
    cid = await _category(sm)

    disputed_item = await _item(sm, owner, cid, price=7)
    await _grant(sm, receiver, 9)
    await _held_deal(
        sm,
        item_id=disputed_item,
        giver_id=owner,
        receiver_id=receiver,
        price=7,
        status=DealStatus.DISPUTED,
    )
    r = await api.post(
        f"/admin/moderation/items/{disputed_item}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 423 and r.json()["error"] == "item_locked"
    # Ничего не тронуто: спор разбирают отдельным флоу, а не снятием.
    assert await _releases(sm, receiver) == []

    given = await _item(sm, owner, cid, status=ItemStatus.HANDED_OVER)
    r = await api.post(
        f"/admin/moderation/items/{given}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 409 and r.json()["error"] == "item_handed_over"


@pytest.mark.parametrize(
    "status", [ItemStatus.PENDING, ItemStatus.NEEDS_REVIEW, ItemStatus.CHARITY_PENDING]
)
async def test_takedown_only_touches_published_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], status: ItemStatus
) -> None:
    """Разрешён СПИСОК статусов, а не «всё, кроме перечисленного». PENDING ещё разбирает
    автомодерация, у NEEDS_REVIEW своя очередь, CHARITY_PENDING уже обещана партнёру."""
    mod = await _moderator(sm, f"+7999222{status.value[:4]}")
    owner = await _user(sm, f"+7999223{status.value[:4]}")
    item_id = await _item(sm, owner, await _category(sm), status=status)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
    )
    assert r.status_code == 422 and r.json()["error"] == "item_not_live"


async def test_takedown_is_idempotent_and_clears_favorites(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79992220040")
    owner = await _user(sm, "+79992220041")
    fan = await _user(sm, "+79992220042")
    item_id = await _item(sm, owner, await _category(sm))
    async with sm() as s, s.begin():
        s.add(Favorite(user_id=fan, item_id=item_id))

    path = f"/admin/moderation/items/{item_id}/takedown"
    assert (await api.post(path, json=_REASON, headers=_auth(mod))).status_code == 200
    # Ссылка в «Сохранённых» на снятую вещь показала бы человеку «её уже отдали» — прямую ложь.
    async with sm() as s:
        rows = await s.scalars(select(Favorite.user_id).where(Favorite.item_id == item_id))
        assert list(rows) == []
    second = await api.post(path, json=_REASON, headers=_auth(mod))
    assert second.status_code == 422 and second.json()["error"] == "item_not_live"


async def test_resubmit_after_takedown_goes_to_human_not_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Последнее слово по снятой вещи остаётся за человеком.

    Запрещать пересдачу нельзя: карточка отказа на мобиле общая, и её кнопка «Исправить и
    отправить снова» превратилась бы в вечную ошибку. Поэтому вещь пересдаётся, но попадает
    в ручную очередь, а не обратно в ленту."""
    mod = await _moderator(sm, "+79992220050")
    owner = await _user(sm, "+79992220051")
    cid = await _category(sm)
    item_id = await _item(sm, owner, cid)
    assert (
        await api.post(
            f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
        )
    ).status_code == 200

    # Пересдача РАЗРЕШЕНА (кнопка на общей карточке отказа никуда не денется), но вещь после
    # неё обязана уйти К ЧЕЛОВЕКУ, а не в ленту: иначе автомодерация, уже одобрявшая эту вещь
    # однажды, отменит решение модератора в три тапа.
    async with sm() as s, s.begin():
        user = await s.get(User, owner)
        assert user is not None
        user.trans_border_consent = True  # D-28 гейтит пересдачу раньше нашей логики
        item = await s.get(Item, item_id)
        assert item is not None
        item.status = ItemStatus.PENDING  # ровно то, что делает resubmit перед вердиктом
    # Провайдер, который вещь ОДОБРЯЕТ, — иначе тест не про то: он должен доказать, что даже
    # уверенное «всё в порядке» от машины не возвращает снятую вещь в ленту.
    await process_item_moderation(sm, item_id, StubModerationProvider())
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.NEEDS_REVIEW
        assert (item.moderation_meta or {})["fallback"] == "after_takedown"

    # Ручное одобрение гасит метку — иначе вещь падала бы в очередь вечно.
    r = await api.post(
        f"/admin/moderation/items/{item_id}/approve",
        json={"condition": "GOOD", "category_id": cid},
        headers=_auth(mod),
    )
    assert r.status_code == 200, r.text
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert (item.moderation_meta or {})["manual_takedown"] is False


async def test_restore_returns_item_to_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Дверь назад у модератора: снял по ошибке или удовлетворил обжалование — вернул сам,
    не прогоняя вещь через автомодерацию заново."""
    mod = await _moderator(sm, "+79992220055")
    owner = await _user(sm, "+79992220056")
    item_id = await _item(sm, owner, await _category(sm))
    assert (
        await api.post(
            f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
        )
    ).status_code == 200

    r = await api.post(f"/admin/moderation/items/{item_id}/restore", headers=_auth(mod))
    assert r.status_code == 200 and r.json()["status"] == "ACTIVE"
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE and item.rejected_reason is None
        # reason_code обязан уйти: иначе карточка на мобиле снова ветвится как «снята».
        assert "reason_code" not in (item.moderation_meta or {})
        assert item.terminal_at is None  # ретеншн-часы остановлены


async def test_restore_refuses_ordinary_reject_and_purged_photos(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Восстанавливать можно только снятое модератором. У обычного реджекта может не быть ни
    состояния, ни цены — в ленте он оказался бы с NULL, и это ломает свайп и холд."""
    mod = await _moderator(sm, "+79992220060")
    owner = await _user(sm, "+79992220061")
    cid = await _category(sm)
    plain = await _item(sm, owner, cid, status=ItemStatus.REJECTED)
    r = await api.post(f"/admin/moderation/items/{plain}/restore", headers=_auth(mod))
    assert r.status_code == 422 and r.json()["error"] == "not_taken_down"

    purged = await _item(sm, owner, cid)
    assert (
        await api.post(
            f"/admin/moderation/items/{purged}/takedown", json=_REASON, headers=_auth(mod)
        )
    ).status_code == 200
    async with sm() as s, s.begin():  # ретеншн уже унёс кадры (7 дней после терминала)
        item = await s.get(Item, purged)
        assert item is not None
        item.photos = []
    r = await api.post(f"/admin/moderation/items/{purged}/restore", headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "photos_purged"


async def test_live_list_shows_price_of_the_decision(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Список показывает не только вещь, но и последствия снятия: сколько сделок оборвётся и
    отметила ли хозяйка передачу (тогда CREDIT ей не будет — G-4)."""
    mod = await _moderator(sm, "+79992220070")
    owner = await _user(sm, "+79992220071")
    receiver = await _user(sm, "+79992220072")
    cid = await _category(sm)
    await _item(sm, owner, cid, status=ItemStatus.REJECTED)  # вне ленты — в списке не место
    live = await _item(sm, owner, cid, price=7)
    await _grant(sm, receiver, 9)
    await _held_deal(
        sm,
        item_id=live,
        giver_id=owner,
        receiver_id=receiver,
        price=7,
        status=DealStatus.GIVER_CONFIRMED,
    )

    r = await api.get("/admin/moderation/live", headers=_auth(mod))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [row["id"] for row in rows] == [live]
    assert rows[0]["live_deals"] == 1 and rows[0]["giver_confirmed"] is True

    # Поиск по названию и по номеру — два способа, которыми вещь ищут в жизни.
    async def _find(q: str) -> list[int]:
        got = await api.get(f"/admin/moderation/live?q={q}", headers=_auth(mod))
        return [x["id"] for x in got.json()]

    assert await _find("плать") == [live]
    assert await _find(str(live)) == [live]
    assert await _find("пуховик") == []


async def test_taken_down_mode_finds_items_for_appeal(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Без этого режима обжалование неисполнимо: на разбор 14 дней, а снятая вещь уходит из
    списка живых сразу. Обычный отказ автомодерации сюда попадать НЕ должен — у него может не
    быть цены, и восстанавливать его некуда."""
    mod = await _moderator(sm, "+79992220090")
    owner = await _user(sm, "+79992220091")
    cid = await _category(sm)
    await _item(sm, owner, cid, status=ItemStatus.REJECTED)  # обычный отказ — не наш случай
    item_id = await _item(sm, owner, cid)
    assert (
        await api.post(
            f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
        )
    ).status_code == 200

    live = await api.get("/admin/moderation/live", headers=_auth(mod))
    assert [x["id"] for x in live.json()] == []  # из живых ушла
    down = await api.get("/admin/moderation/live?taken_down=true", headers=_auth(mod))
    assert [x["id"] for x in down.json()] == [item_id]


async def test_takedown_requires_moderator_and_real_reason(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79992220080")
    plain = await _user(sm, "+79992220081")
    item_id = await _item(sm, plain, await _category(sm))
    assert (
        await api.post(
            f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(plain)
        )
    ).status_code == 403
    assert (await api.get("/admin/moderation/live", headers=_auth(plain))).status_code == 403
    # «нет» вместо причины — это не причина: человек прочитает её как издевательство.
    short = await api.post(
        f"/admin/moderation/items/{item_id}/takedown",
        json={"reason": "other", "reason_text": "нет"},
        headers=_auth(mod),
    )
    assert short.status_code == 422


async def _balance(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    async with sm() as s:
        return await get_balance(s, user_id)


async def test_restore_refuses_when_the_owner_deleted_her_account(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85: единственный живой путь появления ACTIVE-вещи без владельца — обратный ход модератора.

    `delete_account` открытые вещи закрывает, но СНЯТУЮ (уже REJECTED) не трогает — она терминальна.
    Восстановление вернуло бы её в ленту без хозяйки: заявку по ней принять некому (вход удалённой
    закрыт, 403 в `deps`), и заявитель досидел бы до T1c-таймаута, всё это время держа резерв цены
    (D-97). Вещь обязана остаться снятой."""
    mod = await _moderator(sm, "+79992220070")
    owner = await _user(sm, "+79992220071")
    item_id = await _item(sm, owner, await _category(sm))
    assert (
        await api.post(
            f"/admin/moderation/items/{item_id}/takedown", json=_REASON, headers=_auth(mod)
        )
    ).status_code == 200
    async with sm() as s, s.begin():  # хозяйка ушла уже после снятия
        user = await s.get(User, owner)
        assert user is not None
        user.deleted_at = datetime.now(UTC)

    r = await api.post(f"/admin/moderation/items/{item_id}/restore", headers=_auth(mod))
    assert r.status_code == 422 and r.json()["error"] == "owner_deleted"
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.REJECTED
