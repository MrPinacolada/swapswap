"""Sprint 4: Favorites (D-18). Zero-cost add/remove (no ledger row) + the derived
badge `state` (available / pending / reserved / mine), computed from item.status +
the user's own live Deal — never stored."""

from __future__ import annotations

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services.geo import obfuscate_point
from app.services.points_service import apply_ledger_entry, atomic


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


async def _item(sm: async_sessionmaker, owner_id: int, category_id: int) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _hidden_item(
    sm: async_sessionmaker, owner_id: int, category_id: int, status: ItemStatus
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Скрытая вещь",
            status=status,
            district="Казань-Вахитовский",
            geo_pinned=True,
            lat=55.7601,
            lon=37.6210,
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker, user_id: int, amount: int) -> None:
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"seed:{user_id}",
        )


async def _fav(api: httpx.AsyncClient, item_id: int, user_id: int) -> httpx.Response:
    return await api.post(f"/favorites/{item_id}", headers=_auth(user_id))


async def test_favorite_add_idempotent_no_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+792000001")
    taker = await _user(sm, "+792000002")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    assert (await _fav(api, item, taker)).status_code == 204
    assert (await _fav(api, item, taker)).status_code == 204  # idempotent
    async with sm() as s:
        n = await s.scalar(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == taker)
        )
        assert n == 1
        m = await s.scalar(select(func.count()).select_from(PT).where(PT.user_id == taker))
        assert m == 0  # zero-cost — no ledger row


async def test_favorite_remove_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+792000011")
    taker = await _user(sm, "+792000012")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _fav(api, item, taker)

    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    async with sm() as s:
        n = await s.scalar(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == taker)
        )
        assert n == 0


async def test_favorite_nonexistent_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    taker = await _user(sm, "+792000021")
    assert (await _fav(api, 999999, taker)).status_code == 404


async def test_favorite_of_remoderated_item_is_paused_not_gone(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Вещь на (пере)проверке — «Обновляется», а НЕ «Отдано», и с настоящей ценой.

    Раньше PENDING/NEEDS_REVIEW проваливались в `gone`: хозяйка поправила фото, а всем, кто
    сохранил вещь, показывали «Отдано» и «0 баллов» (цена обнулялась на переотправке, а витрина
    берёт `price_points or 0`). Спрос, накопленный за сутки, стирался одной правкой."""
    giver = await _user(sm, "+792000091")
    taker = await _user(sm, "+792000092")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    await _fav(api, item, taker)

    async with sm() as s, s.begin():
        row = await s.get(Item, item)
        assert row is not None
        row.status = ItemStatus.NEEDS_REVIEW  # автоскрытие увело вещь на ручную проверку

    r = await api.get("/favorites", headers=_auth(taker))
    assert r.status_code == 200, r.text
    card = next(row for row in r.json() if row["item_id"] == item)
    assert card["state"] == "paused"
    assert card["price_points"] > 0  # цена настоящая, а не обнулённая


async def test_favorite_list_badge_states(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+792000031")
    taker = await _user(sm, "+792000032")
    other = await _user(sm, "+792000033")
    cid = await _category(sm)
    item_a = await _item(sm, giver, cid)  # stays ACTIVE → available
    item_b = await _item(sm, giver, cid)  # other requests → pending
    item_d = await _item(sm, giver, cid)  # other requests + giver accepts → reserved
    item_c = await _item(sm, giver, cid)  # taker requests + re-favorites → mine
    await _grant(sm, other, 14)  # D-97: живые заявки резервируют цену — other просит ДВЕ по 7
    # B-17: «Хочу забрать» now needs balance ≥ price (taker requests item_c)
    await _grant(sm, taker, 9)

    for it in (item_a, item_b, item_d, item_c):
        await _fav(api, it, taker)

    await api.post(f"/items/{item_b}/request", headers=_auth(other))  # → PENDING_ACCEPTANCE
    deal_d = (await api.post(f"/items/{item_d}/request", headers=_auth(other))).json()["id"]
    await api.post(f"/deals/{deal_d}/accept", headers=_auth(giver))  # → RESERVED
    # taker requests item_c (this drops his favorite), then re-favorites it while the deal is live
    await api.post(f"/items/{item_c}/request", headers=_auth(taker))
    await _fav(api, item_c, taker)

    r = await api.get("/favorites", headers=_auth(taker))
    assert r.status_code == 200, r.text
    states = {row["item_id"]: row["state"] for row in r.json()}
    assert states.get(item_a) == "available"
    assert states.get(item_b) == "pending"
    assert states.get(item_d) == "reserved"
    assert states.get(item_c) == "mine"


async def _pinned_item(
    sm: async_sessionmaker, owner_id: int, category_id: int, lat: float, lon: float
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Пальто",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
            lat=lat,
            lon=lon,
            geo_pinned=True,
        )
        s.add(it)
        await s.flush()
        return it.id


async def test_favorite_list_exposes_circle_never_true_point(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """B-55: the detail sheet gets the obfuscated «примерно здесь» circle, never the real point."""
    giver = await _user(sm, "+792000041")
    taker = await _user(sm, "+792000042")
    cid = await _category(sm)
    pinned = await _pinned_item(sm, giver, cid, 55.7601, 37.6210)
    plain = await _item(sm, giver, cid)  # no pin
    await _fav(api, pinned, taker)
    await _fav(api, plain, taker)

    r = await api.get("/favorites", headers=_auth(taker))
    assert r.status_code == 200, r.text
    rows = {row["item_id"]: row for row in r.json()}

    pin_row = rows[pinned]
    assert "lat" not in pin_row and "lon" not in pin_row  # true point never crosses the wire
    assert pin_row["has_precise_location"] is True
    secret = get_settings().item_geo_secret
    # D-44: obfuscation is keyed on the OWNER (anti-triangulation), not the item.
    exp_lat, exp_lon, exp_r = obfuscate_point(secret, giver, 55.7601, 37.6210)
    assert pin_row["approx_lat"] == exp_lat
    assert pin_row["approx_lon"] == exp_lon
    assert pin_row["approx_radius_m"] == exp_r
    # the obfuscated centre is genuinely shifted off the true point
    assert (pin_row["approx_lat"], pin_row["approx_lon"]) != (55.7601, 37.6210)

    plain_row = rows[plain]
    assert plain_row["has_precise_location"] is False
    assert plain_row["approx_lat"] is None and plain_row["approx_radius_m"] is None


async def test_favorite_hidden_item_is_404_idor(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Security (BOLA/IDOR, HIGH): a non-owner with no deal cannot favorite a NON-visible item
    (PENDING / REJECTED / cross-city) — otherwise sequential BigInteger ids could be enumerated to
    `POST /favorites/{id}` and then leak a stranger's title/photo/price + obfuscated pickup circle
    via GET /favorites, bypassing the get_item ACTIVE-or-owner guard."""
    attacker = await _user(sm, "+79990030001")
    owner = await _user(sm, "+79990030002")
    cid = await _category(sm)
    pending = await _hidden_item(sm, owner, cid, ItemStatus.PENDING)
    rejected = await _hidden_item(sm, owner, cid, ItemStatus.REJECTED)

    for iid in (pending, rejected):
        r = await _fav(api, iid, attacker)
        assert r.status_code == 404, f"item {iid} status {r.status_code}"
    # nothing leaked into the attacker's favorites list
    r = await api.get("/favorites", headers=_auth(attacker))
    assert r.status_code == 200 and r.json() == []

    # the OWNER can no longer favorite their own item at all — a self-favorite would inflate
    # favorite_count → self-boost the feed score (feed-ranking gate). Clean 422, not the IDOR 404.
    self_fav = await _fav(api, pending, owner)
    assert self_fav.status_code == 422 and self_fav.json()["error"] == "self_favorite"


async def test_favorite_hint_flag_idempotent_seen(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Баннер «сердечко ≠ заявка» (gates 2026-08-12): свежий юзер видит favorite_hint_seen=false
    в /users/me; POST /users/me/favorite-hint-seen идемпотентно флипает флаг и пишет РОВНО ОДНО
    аналитическое событие favorite_hint_shown (ретраи клиента не инфлируют показы)."""
    from app.models.analytics_event import AnalyticsEvent

    uid = await _user(sm, "+79990040001")

    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["favorite_hint_seen"] is False

    assert (await api.post("/users/me/favorite-hint-seen", headers=_auth(uid))).status_code == 204
    assert (await api.post("/users/me/favorite-hint-seen", headers=_auth(uid))).status_code == 204

    r = await api.get("/users/me", headers=_auth(uid))
    assert r.json()["favorite_hint_seen"] is True
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "favorite_hint_shown")
        )
        assert n == 1


async def test_favorite_hint_backfill_predicate(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Backfill миграции b7d4e2f8a913: «видел» ставится тому, кто уже подавал заявку
    ПОЛУЧАТЕЛЕМ (deals.receiver_id), но НЕ тому, кто только отдавал (giver_id) — отдающий
    сторону «Хочу забрать» не проходил, баннер ему всё ещё нужен (BA edge #9). Гоняем тот же
    SQL, что в миграции, на живых строках."""
    from sqlalchemy import text as sa_text

    from app.models.deal import Deal

    giver = await _user(sm, "+79990040002")
    receiver = await _user(sm, "+79990040003")
    bystander = await _user(sm, "+79990040004")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    async with sm() as s, s.begin():
        s.add(Deal(item_id=item, giver_id=giver, receiver_id=receiver))

    async with sm() as s, s.begin():
        await s.execute(
            sa_text(
                "UPDATE users SET favorite_hint_seen_at = now() "
                "WHERE EXISTS (SELECT 1 FROM deals WHERE deals.receiver_id = users.id)"
            )
        )
    async with sm() as s:
        seen = {
            uid: (await s.get(User, uid)).favorite_hint_seen_at is not None
            for uid in (giver, receiver, bystander)
        }
    assert seen == {giver: False, receiver: True, bystander: False}


async def test_favorited_item_leaves_the_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """owner 2026-08-13: сохранённая вещь уходит из ЛЕНТЫ смотрящего — она уже лежит в
    «Избранном», и подмешивать её обратно в колоду значит показывать одно и то же после
    каждого перезапуска. У остальных вещь в ленте остаётся (лайк ничего не резервирует, D-18).
    Удаление из избранного возвращает её штатно — исключение живёт на самой записи Favorite."""
    giver = await _user(sm, "+79990050001")
    taker = await _user(sm, "+79990050002")
    other = await _user(sm, "+79990050003")
    async with sm() as s, s.begin():
        c = Category(key="COATS", name="Пальто", base_price_points=9, group_key="OUTERWEAR")
        s.add(c)
        await s.flush()
        cid = c.id
    item = await _item(sm, giver, cid)

    def ids(r: httpx.Response) -> list[int]:
        return [row["id"] for row in r.json()]

    assert item in ids(await api.get("/items/feed", headers=_auth(taker)))

    assert (await _fav(api, item, taker)).status_code == 204
    assert item not in ids(await api.get("/items/feed", headers=_auth(taker)))
    # чужое избранное на ленту не влияет
    assert item in ids(await api.get("/items/feed", headers=_auth(other)))

    r = await api.delete(f"/favorites/{item}", headers=_auth(taker))
    assert r.status_code == 204
    assert item in ids(await api.get("/items/feed", headers=_auth(taker)))
