"""«Корешок» — заявка «Хочу забрать» прямо из ленты после свайпа вправо (2026-09-03).

Серверный контракт под мобильный корешок: структурные `details` в конверте ошибок
(`insufficient_points` → need/free/committed, `already_requested` → mine), advisory-лок
получателя под овер-коммит-гардом D-97 (два параллельных request'а больше не проскакивают
оба), серверный флаг первой заявки `request_hint_seen` и событие `client:claim_stub` в
allowlist'е аналитики. Потолка числа заявок НЕТ (owner: «замок это баллы»).

Форма конверта у ВСЕХ прочих ошибок не меняется (CLAUDE.md п.12) — это тоже проверяется.
"""

from __future__ import annotations

import asyncio

import httpx
from sqlalchemy import func, select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.user import User
from app.services.points_service import apply_ledger_entry, atomic

_ENVELOPE_KEYS = {"error", "message", "status_code"}


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(sm: async_sessionmaker, owner_id: int, category_id: int, *, price: int = 7) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=price,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker, user_id: int, amount: int, *, key: str = "seed") -> None:
    """`key` — второй грант тому же человеку должен идти под ДРУГИМ ключом, иначе журнал
    честно примет его за ретрай первого и ничего не начислит."""
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"{key}:{user_id}",
        )


async def _request(
    api: httpx.AsyncClient, item_id: int, user_id: int, *, source: str | None = None
) -> httpx.Response:
    url = f"/items/{item_id}/request" + (f"?source={source}" if source is not None else "")
    return await api.post(url, headers=_auth(user_id))


async def _live_requested(sm: async_sessionmaker, receiver_id: int) -> int:
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(Deal)
            .where(Deal.receiver_id == receiver_id, Deal.status == DealStatus.REQUESTED)
        )
        return int(n or 0)


# --- конверт: `details` только там, где он есть ----------------------------------------------


async def test_plain_errors_keep_the_bare_envelope(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """У доменной ошибки без `details`, у 404 и у ошибки валидации ключа `details` НЕТ —
    форма `{error, message, status_code}` зафиксирована клиентом и CLAUDE.md п.12."""
    owner = await _user(sm, "+79991100001")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)

    r = await _request(api, item, owner)  # self_request — AppError без details
    assert r.status_code == 422 and r.json()["error"] == "self_request"
    assert set(r.json()) == _ENVELOPE_KEYS

    r = await _request(api, 999_999, owner)  # not_found
    assert r.status_code == 404 and set(r.json()) == _ENVELOPE_KEYS

    r = await api.post("/auth/request-code", json={"phone": 79995551234})  # validation_error
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    assert set(r.json()) == _ENVELOPE_KEYS


async def test_insufficient_points_carries_numbers(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """422 insufficient_points → details {need, free, committed}; текст НЕ меняется (на него
    завязаны старые тесты и фолбэк-разбор регуляркой в mobile/src/lib/claimStub.ts)."""
    giver = await _user(sm, "+79991100011")
    taker = await _user(sm, "+79991100012")
    cid = await _category(sm)
    item_a = await _item(sm, giver, cid, price=7)
    item_b = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 3)

    r = await _request(api, item_a, taker)
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"
    assert r.json()["details"] == {"need": 7, "free": 3, "committed": 0}
    assert r.json()["message"] == "Нужно 7 баллов, у тебя 3."

    # D-97: с живой заявкой `free` — эффективный остаток, `committed` — занятое заявками.
    await _grant(sm, taker, 7, key="topup")  # итого 10: хватает на одну, не на две
    assert (await _request(api, item_a, taker)).status_code == 200
    r = await _request(api, item_b, taker)
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"
    assert r.json()["details"] == {"need": 7, "free": 3, "committed": 7}
    assert r.json()["message"] == "Нужно 7 баллов, у тебя 3 свободно (7 в других заявках)."


async def test_already_requested_mine_flag(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Повторный тап автора → mine=true (ждём хозяйку); третий человек → mine=false (опередили).
    До «Корешка» автор получал `item_not_available` «кто-то опередил» — про собственную заявку."""
    giver = await _user(sm, "+79991100021")
    a = await _user(sm, "+79991100022")
    b = await _user(sm, "+79991100023")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    await _grant(sm, b, 9)

    assert (await _request(api, item, a)).status_code == 200
    r = await _request(api, item, a)
    assert r.status_code == 409 and r.json()["error"] == "already_requested"
    assert r.json()["details"] == {"mine": True}
    assert r.json()["message"] == "Эту вещь уже кто-то попросил."

    r = await _request(api, item, b)
    assert r.status_code == 409 and r.json()["error"] == "already_requested"
    assert r.json()["details"] == {"mine": False}
    assert await _live_requested(sm, a) == 1  # вторая строка не появилась


async def test_already_requested_mine_after_unique_backstop(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Путь через IntegrityError (uq_deal_live_item шире пре-чека: ловит и COMPLETED). После
    отката savepoint'а сделка-блокер ДОЧИТЫВАЕТСЯ, и `mine` честный, а не константа."""
    g = await _user(sm, "+79991100031")
    r1 = await _user(sm, "+79991100032")
    r2 = await _user(sm, "+79991100033")
    cid = await _category(sm)
    item = await _item(sm, g, cid)  # ACTIVE
    await _grant(sm, r1, 9)
    await _grant(sm, r2, 9)
    async with sm() as s, s.begin():
        s.add(Deal(item_id=item, giver_id=g, receiver_id=r1, status=DealStatus.COMPLETED))

    r = await _request(api, item, r1)
    assert r.status_code == 409 and r.json()["error"] == "already_requested", r.text
    assert r.json()["details"] == {"mine": True}
    r = await _request(api, item, r2)
    assert r.status_code == 409 and r.json()["error"] == "already_requested", r.text
    assert r.json()["details"] == {"mine": False}
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # транзакция откатилась целиком


# --- гард D-97 под advisory-локом получателя ----------------------------------------------------


async def test_overcommit_guard_holds_under_concurrency(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Две параллельные заявки при балансе на ОДНУ вещь: до «Корешка» гард D-97 шёл без лока,
    и обе видели committed=0 — проскакивали обе (TOCTOU, признанный в комментарии). Теперь
    advisory-лок получателя сериализует их: ровно одна проходит, вторая получает честный
    insufficient_points с committed = цена первой."""
    giver = await _user(sm, "+79991100061")
    taker = await _user(sm, "+79991100062")
    cid = await _category(sm)
    item_a = await _item(sm, giver, cid, price=7)
    item_b = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 10)  # хватает на одну, не на две

    rs = await asyncio.gather(_request(api, item_a, taker), _request(api, item_b, taker))
    assert sorted(r.status_code for r in rs) == [200, 422], [r.text for r in rs]
    loser = next(r for r in rs if r.status_code == 422)
    assert loser.json()["error"] == "insufficient_points"
    assert loser.json()["details"] == {"need": 7, "free": 3, "committed": 7}
    assert await _live_requested(sm, taker) == 1
    async with sm() as s:
        statuses = sorted(
            (await s.scalars(select(Item.status).where(Item.id.in_((item_a, item_b))))).all()
        )
    assert statuses == [ItemStatus.ACTIVE, ItemStatus.PENDING_ACCEPTANCE]  # проигравшая — в ленте


# --- request_hint_seen ------------------------------------------------------------------------


async def test_request_hint_seen_flips_on_first_successful_request(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+79991100081")
    taker = await _user(sm, "+79991100082")
    cid = await _category(sm)
    item_a = await _item(sm, giver, cid, price=7)
    item_b = await _item(sm, giver, cid, price=7)

    r = await api.get("/users/me", headers=_auth(taker))
    assert r.status_code == 200 and r.json()["request_hint_seen"] is False

    # Отказ (нет баллов) флаг не ставит — заявки не было.
    assert (await _request(api, item_a, taker)).status_code == 422
    assert (await api.get("/users/me", headers=_auth(taker))).json()["request_hint_seen"] is False

    await _grant(sm, taker, 20)
    assert (await _request(api, item_a, taker)).status_code == 200
    assert (await api.get("/users/me", headers=_auth(taker))).json()["request_hint_seen"] is True
    async with sm() as s:
        u = await s.get(User, taker)
        assert u is not None and u.request_hint_seen_at is not None
        first_seen = u.request_hint_seen_at

    # Вторая заявка отметку не переписывает (WHERE IS NULL).
    assert (await _request(api, item_b, taker)).status_code == 200
    async with sm() as s:
        u = await s.get(User, taker)
        assert u is not None and u.request_hint_seen_at == first_seen


async def test_request_hint_backfill_predicate(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Backfill миграции d3f7a1c95b28: «видел» — тому, у кого есть сделка ПОЛУЧАТЕЛЕМ (любого
    статуса, отменённая заявка тоже была заявкой), не тому, кто только отдавал. Тот же SQL,
    что в миграции, на живых строках."""
    giver = await _user(sm, "+79991100091")
    receiver = await _user(sm, "+79991100092")
    cancelled_receiver = await _user(sm, "+79991100093")
    bystander = await _user(sm, "+79991100094")
    cid = await _category(sm)
    item_a = await _item(sm, giver, cid)
    item_b = await _item(sm, giver, cid)
    async with sm() as s, s.begin():
        s.add(Deal(item_id=item_a, giver_id=giver, receiver_id=receiver))
        s.add(
            Deal(
                item_id=item_b,
                giver_id=giver,
                receiver_id=cancelled_receiver,
                status=DealStatus.CANCELLED,
            )
        )

    async with sm() as s, s.begin():
        await s.execute(
            sa_text(
                "UPDATE users SET request_hint_seen_at = now() "
                "WHERE EXISTS (SELECT 1 FROM deals WHERE deals.receiver_id = users.id)"
            )
        )
    async with sm() as s:
        seen = {
            uid: (await s.get(User, uid)).request_hint_seen_at is not None  # type: ignore[union-attr]
            for uid in (giver, receiver, cancelled_receiver, bystander)
        }
    assert seen == {giver: False, receiver: True, cancelled_receiver: True, bystander: False}


# --- аналитика: client:claim_stub ----------------------------------------------------------


async def test_claim_stub_event_is_accepted(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79991100101")
    body = {
        "launch_id": "launch-claim-0001",
        "platform": "android",
        "events": [
            {
                "type": "client:claim_stub",
                "client_event_id": "evt-claim-0001",
                "props": {"event": "shown", "first": True, "shown_ms": 0},
            },
            {
                "type": "client:claim_stub",
                "client_event_id": "evt-claim-0002",
                "props": {
                    "event": "dismissed",
                    "first": True,
                    "shown_ms": 4200,
                    "reason": "timeout",
                },
            },
        ],
    }
    r = await api.post("/analytics/batch", json=body, headers=_auth(uid))
    assert r.status_code == 204, r.text
    async with sm() as s:
        rows = list(
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "client:claim_stub")
                .order_by(AnalyticsEvent.id)
            )
        )
    assert [row.props["event"] for row in rows if row.props] == ["shown", "dismissed"]
    assert rows[1].props is not None
    assert rows[1].props["reason"] == "timeout" and rows[1].props["shown_ms"] == 4200
    assert rows[1].props["first"] is True and rows[1].props["launch_id"] == "launch-claim-0001"


# --- атрибуция входа заявки (D-133 §7, doors-card-spec §5.1) ------------------------------------


async def _deal_requested_props(sm: async_sessionmaker, deal_id: int) -> dict | None:
    async with sm() as s:
        row = await s.scalar(
            select(AnalyticsEvent).where(
                AnalyticsEvent.event_type == "deal_requested",
                AnalyticsEvent.deal_id == deal_id,
            )
        )
        assert row is not None, "серверное событие deal_requested не записалось"
        return row.props


async def test_claim_source_lands_in_deal_requested_props(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """`?source=` из allowlist'а уезжает в `deal_requested.props.source` — ровно тот разрез, ради
    которого атрибуция и заводилась: у детального экрана («двери») нет счётчика подавления, и без
    метки его заявки неотличимы от корешковых."""
    giver = await _user(sm, "+79991100141")
    taker = await _user(sm, "+79991100142")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 40)

    r = await _request(api, item, taker, source="feed_detail")
    assert r.status_code == 200, r.text
    assert await _deal_requested_props(sm, r.json()["id"]) == {"source": "feed_detail"}


async def test_unknown_claim_source_is_ignored_not_rejected(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Значение вне allowlist'а — НЕ 422: мобилка живёт отдельным релизным циклом, и опечатка в
    разрезе аналитики не имеет права отменить заявку. Ключа `source` в props при этом нет."""
    giver = await _user(sm, "+79991100151")
    taker = await _user(sm, "+79991100152")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 40)

    r = await _request(api, item, taker, source="garbage")
    assert r.status_code == 200, r.text
    props = await _deal_requested_props(sm, r.json()["id"])
    assert props is None or "source" not in props


async def test_missing_claim_source_writes_no_prop(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Старый клиент без параметра: 200 и props без `source` — «нет разреза» не превращается в
    ряд со значением `null`."""
    giver = await _user(sm, "+79991100161")
    taker = await _user(sm, "+79991100162")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 40)

    r = await _request(api, item, taker)
    assert r.status_code == 200, r.text
    props = await _deal_requested_props(sm, r.json()["id"])
    assert props is None or "source" not in props


# --- security-ревью 2026-09-03: три правки по находкам ------------------------------------------


async def _request_count(sm: async_sessionmaker, item_id: int) -> int:
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        return it.request_count


async def test_withdraw_rolls_back_request_signal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """MEDIUM: `request()` даёт вещи +1 к сигналу спроса (feed_w_req), отзыв обязан его снять —
    иначе «забрать → отменить» из корешка (два тапа) крутит свою вещь к верху ленты. Отказ
    хозяйки счётчик НЕ откатывает: там намерение забрать было настоящим."""
    giver = await _user(sm, "+79991100111")
    taker = await _user(sm, "+79991100112")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 40)
    assert await _request_count(sm, item) == 0

    for _ in range(2):  # цикл дважды — счётчик не дрейфует и не уходит в минус
        r = await _request(api, item, taker)
        assert r.status_code == 200, r.text
        assert await _request_count(sm, item) == 1
        r = await api.post(f"/deals/{r.json()['id']}/withdraw", headers=_auth(taker))
        assert r.status_code == 200, r.text
        assert await _request_count(sm, item) == 0

    r = await _request(api, item, taker)
    assert r.status_code == 200
    r = await api.post(f"/deals/{r.json()['id']}/decline", headers=_auth(giver))
    assert r.status_code == 200, r.text
    assert await _request_count(sm, item) == 1  # отказ хозяйки — спрос был настоящим


async def test_already_requested_reveals_foreign_deal_only_while_pending(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """LOW: чужая живая сделка раскрывается (`mine:false`) только пока вещь в PENDING_ACCEPTANCE —
    это и так видно из ленты. RESERVED и дальше отвечают прежним `item_not_available` без details,
    как снятая с публикации вещь: иначе любой авторизованный узнавал бы «по вещи N идёт сделка».
    Своя сделка при этом остаётся `mine:true` в любом живом статусе."""
    giver = await _user(sm, "+79991100121")
    a = await _user(sm, "+79991100122")
    b = await _user(sm, "+79991100123")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    await _grant(sm, b, 9)

    r = await _request(api, item, a)
    assert r.status_code == 200, r.text
    deal_id = r.json()["id"]
    r = await _request(api, item, b)  # PENDING_ACCEPTANCE → чужая сделка видна
    assert r.status_code == 409 and r.json()["error"] == "already_requested"
    assert r.json()["details"] == {"mine": False}

    r = await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver))  # → AGREED, RESERVED
    assert r.status_code == 200 and r.json()["status"] == "AGREED", r.text
    r = await _request(api, item, b)
    assert r.status_code == 409 and r.json()["error"] == "item_not_available"
    assert set(r.json()) == _ENVELOPE_KEYS  # без details — не оракул
    r = await _request(api, item, a)
    assert r.status_code == 409 and r.json()["error"] == "already_requested"
    assert r.json()["details"] == {"mine": True}


async def test_insufficient_details_only_at_request_time(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """LOW: ledger-level `InsufficientPoints` (apply_ledger_entry) поднимается для user_id
    леджера, а HTTP-вызывающий может быть другой стороной — `details` там нет. Request-time
    (deal_service.request) — баланс вызывающего, `details` есть."""
    import pytest

    from app.services.points_service import InsufficientPoints

    giver = await _user(sm, "+79991100131")
    taker = await _user(sm, "+79991100132")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 3)

    with pytest.raises(InsufficientPoints) as ei:
        async with atomic(sm) as s:
            await apply_ledger_entry(
                s,
                user_id=taker,
                tx_type=PointsTxType.HOLD,
                amount=-7,
                idempotency_key=f"hold:test:{taker}",
            )
    assert ei.value.details is None
    assert ei.value.message == "Нужно 7 баллов, у тебя 3."  # текст и код те же

    r = await _request(api, item, taker)
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"
    assert r.json()["details"] == {"need": 7, "free": 3, "committed": 0}
