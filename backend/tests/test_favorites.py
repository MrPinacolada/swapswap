"""Sprint 4: Favorites (D-18). Zero-cost add/remove (no ledger row) + the derived
badge `state` (available / pending / reserved / mine), computed from item.status +
the user's own live Deal — never stored."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemSize, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services.geo import obfuscate_point
from app.services.points_service import apply_ledger_entry, atomic
from app.services.storage import MemoryStorageProvider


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


async def test_favorite_remove_idempotent(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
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


async def test_favorite_nonexistent_404(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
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


async def test_favorite_list_badge_states(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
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


# --- B-80: шторка вещи в избранном — размер и «уже в гардеробе» ---------------------------------


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мастер-флаг гардероба (D-66) выключен по умолчанию; `in_wardrobe` без него всегда false."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (140, 120, 100)).save(buf, "JPEG")
    return buf.getvalue()


async def _sized_item(
    sm: async_sessionmaker,
    owner_id: int,
    category_id: int,
    size: ItemSize | None,
    storage: MemoryStorageProvider | None = None,
) -> int:
    """Вещь с настоящим фото в хранилище — иначе снимок в гардероб («from-feed») не сделать."""
    key = f"items/sized-{size or 'none'}.jpg"
    if storage is not None:
        await storage.put(key, _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=[key],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            size=size,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def test_favorite_card_carries_the_size(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """B-80 (owner 2026-08-29): «если ткнуть на карточку шмотки в избранном, в открывшейся шторке
    нет размера шмотки».

    Размер человек видел на карточке ленты (D-52, `FeedItemRead.size`), сохранял вещь — и в
    избранном главный для одежды параметр исчезал: в контракте избранного его не было ВОВСЕ.
    `None` при этом обязан остаться отличимым от «не отдали»: вещь может быть безразмерной, и
    выдумывать ей размер нельзя."""
    giver = await _user(sm, "+792000101")
    taker = await _user(sm, "+792000102")
    cid = await _category(sm)
    sized = await _sized_item(sm, giver, cid, ItemSize.APPAREL_46)
    plain = await _sized_item(sm, giver, cid, None)

    await _fav(api, sized, taker)
    await _fav(api, plain, taker)

    rows = {
        row["item_id"]: row for row in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert rows[sized]["size"] == "APPAREL_46"
    assert rows[plain]["size"] is None


async def test_favorite_card_knows_it_is_already_in_the_wardrobe(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """B-80 (owner 2026-08-29): «открыл карточку избранного — добавил в гардероб — закрыл карточку
    — открыл ещё раз и опять можешь добавить в гардероб».

    Данным вреда не было (`add_feed_item` идемпотентен партиал-юником), врал ИНТЕРФЕЙС: состояние
    «уже добавлено» жило локальным стейтом шторки и умирало вместе с ней. Правду теперь отдаёт
    сервер — и на ту вещь, что сняли в гардероб, и на соседнюю, которую не снимали."""
    giver = await _user(sm, "+792000103")
    taker = await _user(sm, "+792000104")
    cid = await _category(sm)
    saved = await _sized_item(sm, giver, cid, ItemSize.APPAREL_44, mem_storage)
    untouched = await _sized_item(sm, giver, cid, None, mem_storage)

    await _fav(api, saved, taker)
    await _fav(api, untouched, taker)

    before = {
        r["item_id"]: r["in_wardrobe"]
        for r in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert before == {saved: False, untouched: False}

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": saved})
    assert r.status_code == 201, r.text

    after = {
        r["item_id"]: r["in_wardrobe"]
        for r in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert after[saved] is True, "вещь в гардеробе, а шторка снова предложит её добавить"
    assert after[untouched] is False, (
        "флаг протёк на соседнюю вещь — кнопка исчезнет там, где нужна"
    )

    # Чужой гардероб на мой ответ не влияет: флаг про ЭТОГО человека, а не про вещь.
    other = await _user(sm, "+792000105")
    await _fav(api, saved, other)
    mine_only = {
        r["item_id"]: r["in_wardrobe"]
        for r in (await api.get("/favorites", headers=_auth(other))).json()
    }
    assert mine_only[saved] is False


async def test_the_feed_does_not_pay_for_the_wardrobe_flag(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """B-80: «уже в гардеробе» считается в ИЗБРАННОМ и только там.

    Лента — ядро продукта, там счёт идёт на миллисекунды, и лишний поход в `wardrobe_items` на
    каждое её открытие недопустим. Проверяется не косвенно («поля нет»), а прямо: во время запроса
    ленты ни один SQL-оператор не должен упоминать таблицу гардероба. Шкаф у человека при этом
    НЕ пуст — иначе тест прошёл бы и на пустой выборке."""
    giver = await _user(sm, "+792000106")
    taker = await _user(sm, "+792000107")
    cid = await _category(sm)
    item = await _sized_item(sm, giver, cid, ItemSize.APPAREL_44, mem_storage)
    assert (
        await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    ).status_code == 201

    statements: list[str] = []

    def _spy(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        statements.append(statement)

    engine = sm.kw["bind"]
    event.listen(engine.sync_engine, "before_cursor_execute", _spy)
    try:
        feed = await api.get("/items/feed", headers=_auth(taker))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _spy)

    assert feed.status_code == 200, feed.text
    assert statements, "перехватчик не поймал ни одного запроса — тест ничего не проверил"
    assert not [q for q in statements if "wardrobe_items" in q], (
        "лента полезла в гардероб — это лишний запрос на самом горячем экране"
    )
    # B-83: поле в `FeedItemRead` теперь ЕСТЬ (его читает шторка вещи из чужого профиля), но лента
    # его не считает и обязана оставлять пустым. `None` — это «не спрашивали», а не «нет»: клиент
    # отличает одно от другого и на пустое значение ведёт себя как до появления поля.
    assert all(it["in_wardrobe"] is None for it in feed.json()), (
        "лента посчитала гардероб — плата на самом горячем экране продукта"
    )


# --- B-84: изъяны вещи доезжают до шторки избранного --------------------------------------------


async def _flawed_item(
    sm: async_sessionmaker,
    owner_id: int,
    category_id: int,
    *,
    flags: list[str] | None,
    note: str | None,
) -> int:
    """Вещь с изъянами ровно в том виде, в каком их оставляет нейромодерация: `defect_flags`
    может быть NULL (тегов не ставили) или списком, `condition_note` — свободная приписка."""
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/flawed.jpg"],
            title="Свитер",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.FAIR,
            price_points=5,
            district="Хамовники",
            defect_flags=flags,
            condition_note=note,
        )
        s.add(it)
        await s.flush()
        return it.id


async def test_favorite_card_carries_the_defects(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """B-84: изъяны, найденные нейромодерацией, обязаны быть видны там, где человек оформляет
    «Хочу забрать».

    D-54 держится на том, что получатель видит катышки и пятно ДО заявки. В ленте изъяны показаны
    под фото (`FeedItemRead.defect_flags` / `condition_note`), а в контракте избранного их не было
    ВОВСЕ — и человек, лайкнувший вещь и вернувшийся к ней из избранного, оформлял заявку (а с ней
    и резерв цены, D-97) с экрана, где про изъяны не сказано ни слова."""
    giver = await _user(sm, "+792000201")
    taker = await _user(sm, "+792000202")
    cid = await _category(sm)
    flawed = await _flawed_item(
        sm, giver, cid, flags=["pilling", "stain"], note="пятно на рукаве"
    )

    await _fav(api, flawed, taker)

    rows = {
        row["item_id"]: row for row in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert rows[flawed]["defect_flags"] == ["pilling", "stain"]
    assert rows[flawed]["condition_note"] == "пятно на рукаве"


async def test_favorite_card_says_nothing_when_there_is_nothing_to_say(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """B-84, вторая половина: «изъянов не нашли» и «приписки нет» обязаны остаться отличимыми от
    «поле не отдали». Пустой список — это ответ, а не пропуск; выдумывать вещи изъяны нельзя ровно
    так же, как нельзя их скрывать. NULL в колонке (модерация тегов не ставила) наружу уезжает
    пустым списком — клиенту хватает «пусто/непусто», и ветку на `null` он не пишет."""
    giver = await _user(sm, "+792000203")
    taker = await _user(sm, "+792000204")
    cid = await _category(sm)
    clean = await _flawed_item(sm, giver, cid, flags=None, note=None)
    tagged_only = await _flawed_item(sm, giver, cid, flags=["pilling"], note=None)

    await _fav(api, clean, taker)
    await _fav(api, tagged_only, taker)

    rows = {
        row["item_id"]: row for row in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert rows[clean]["defect_flags"] == [] and rows[clean]["condition_note"] is None
    assert rows[tagged_only]["defect_flags"] == ["pilling"]
    assert rows[tagged_only]["condition_note"] is None


async def _item_with_photos(
    sm: async_sessionmaker, owner_id: int, category_id: int, photos: list[str]
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=photos,
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def test_favorites_return_every_photo(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """B-90: ручка отдавала ТОЛЬКО первый кадр (`photo_keys[0]`), а список избранного и его шторка
    едят один и тот же объект — то есть обрезка в списке была обрезкой в шторке. Шторка рисует
    полоску сегментов и зоны тапа ровно как дека, но при единственном кадре полоска по контракту
    `SegmentBar` не рисуется вовсе, и человек читал это как «переключателя тут нет».

    Проверяется ЧИСЛО кадров относительно базы, а не конкретные ссылки: `storage.url` — это дело
    провайдера, а контракт здесь ровно один — сколько фото у вещи, столько и приезжает."""
    giver = await _user(sm, "+792000301")
    taker = await _user(sm, "+792000302")
    cid = await _category(sm)
    keys = ["items/a.jpg", "items/b.jpg", "items/c.jpg"]
    three = await _item_with_photos(sm, giver, cid, keys)
    none_at_all = await _item_with_photos(sm, giver, cid, [])

    await _fav(api, three, taker)
    await _fav(api, none_at_all, taker)

    rows = {
        row["item_id"]: row for row in (await api.get("/favorites", headers=_auth(taker))).json()
    }
    assert len(rows[three]["photos"]) == len(keys)
    # Порядок кадров — тот же, что в базе: обложка обязана остаться обложкой.
    assert rows[three]["photos"] == [f"memory://{k}" for k in keys]
    # Пустой массив — это ответ «фото нет», а не пропуск поля; клиент рисует плейсхолдер.
    assert rows[none_at_all]["photos"] == []


async def test_favorite_of_deleted_owner_reads_as_gone_not_available(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """B-85 (гейт-прогон 2026-08-30): джойн на `User` в `list_favorites` был, а `deleted_at` не
    читался — и вещь ушедшей хозяйки висела в избранном как `available`, с живой кнопкой «Хочу
    забрать» (сама заявка теперь отвечает 409, см. test_deal_flow).

    `gone`, а не исчезновение строки: карточку сохранил человек, молча испарившееся избранное
    читается как баг. Это ровно тот исход, к которому привёл бы штатный путь — `delete_account`
    закрывает открытые вещи в REJECTED; мимо него проходят бэклог и гонка публикации.
    """
    from datetime import UTC, datetime

    giver = await _user(sm, "+79170000901")
    other = await _user(sm, "+79170000902")
    taker = await _user(sm, "+79170000903")
    cid = await _category(sm)
    gone_item = await _item(sm, giver, cid)
    live_item = await _item(sm, other, cid)
    assert (await api.post(f"/favorites/{gone_item}", headers=_auth(taker))).status_code == 204
    assert (await api.post(f"/favorites/{live_item}", headers=_auth(taker))).status_code == 204
    async with sm() as s, s.begin():
        u = await s.get(User, giver)
        assert u is not None
        u.deleted_at = datetime.now(UTC)  # мягко: вещь остаётся ACTIVE

    rows = (await api.get("/favorites", headers=_auth(taker))).json()

    states = {r["item_id"]: r["state"] for r in rows}
    assert states[gone_item] == "gone"  # строка на месте, но честная
    assert states[live_item] == "available"  # соседняя вещь живого владельца не задета


# ── D-0.36: единое избранное «вещи + товары» (`GET /favorites/all`) ─────────────────────────


async def test_favorites_all_mixes_items_and_products_by_time_with_price_drop(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """08-ui-final §1.5 / экран 17: один список по времени сохранения, `kind: item|product`;
    у товара — цена на момент сохранения, текущая, `price_drop` (только если подешевел) и
    `sold_out`. Старый `GET /favorites` НЕ меняется: в нём по-прежнему только вещи."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
    from app.models.shop import ShopFavorite, ShopProduct, ShopStore

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    giver = await _user(sm, "+792000401")
    taker = await _user(sm, "+792000402")
    cid = await _category(sm)
    item_old = await _item(sm, giver, cid)
    item_new = await _item(sm, giver, cid)
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key="admitad_x",
            network=ShopNetwork.ADMITAD,
            external_id="9",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,  # D-0.48: невыпущенный магазин невидим целиком
        )
        s.add(st)
        await s.flush()
        cheaper = ShopProduct(
            store_id=st.id,
            external_key="p1",
            title="Пальто",
            category_key="DRESSES",
            price=5000,
            pictures=["https://cdn.example/p1.jpg"],
            out_url="https://ad.example/g/p1/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        gone = ShopProduct(
            store_id=st.id,
            external_key="p2",
            title="Юбка",
            category_key="DRESSES",
            price=3000,
            pictures=[],
            out_url="https://ad.example/g/p2/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        s.add_all([cheaper, gone])
        await s.flush()
        p_cheaper, p_gone = cheaper.id, gone.id

    # Порядок сохранения: вещь → товар → вещь → товар; время подкручиваем явно, чтобы тест не
    # зависел от разрешения часов.
    t0 = datetime.now(UTC) - timedelta(hours=4)
    h = _auth(taker)
    assert (await api.post(f"/favorites/{item_old}", headers=h)).status_code == 204
    assert (await api.post(f"/shop/products/{p_cheaper}/favorite", headers=h)).status_code == 200
    assert (await api.post(f"/favorites/{item_new}", headers=h)).status_code == 204
    assert (await api.post(f"/shop/products/{p_gone}/favorite", headers=h)).status_code == 200
    async with sm() as s, s.begin():
        await s.execute(update(Favorite).where(Favorite.item_id == item_old).values(created_at=t0))
        await s.execute(
            update(ShopFavorite)
            .where(ShopFavorite.product_id == p_cheaper)
            .values(created_at=t0 + timedelta(hours=1))
        )
        await s.execute(
            update(Favorite)
            .where(Favorite.item_id == item_new)
            .values(created_at=t0 + timedelta(hours=2))
        )
        await s.execute(
            update(ShopFavorite)
            .where(ShopFavorite.product_id == p_gone)
            .values(created_at=t0 + timedelta(hours=3))
        )
        # Снятие фида: один товар подешевел на 1 500 ₽, второй распродан. `saved_price` не трогает.
        await s.execute(update(ShopProduct).where(ShopProduct.id == p_cheaper).values(price=3500))
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == p_gone)
            .values(status=ShopProductStatus.SOLD_OUT)
        )

    rows = (await api.get("/favorites/all", headers=h)).json()
    order = [
        (r["kind"], r["item"]["item_id"] if r["kind"] == "item" else r["product"]["id"])
        for r in rows
    ]
    assert order == [
        ("product", p_gone),
        ("item", item_new),
        ("product", p_cheaper),
        ("item", item_old),
    ]
    assert [r["saved_at"] for r in rows] == sorted((r["saved_at"] for r in rows), reverse=True)
    by_id = {r["product"]["id"]: r["product"] for r in rows if r["kind"] == "product"}
    assert by_id[p_cheaper]["saved_price"] == 5000
    assert by_id[p_cheaper]["current_price"] == 3500 and by_id[p_cheaper]["price"] == 3500
    assert by_id[p_cheaper]["price_drop"] == 1500 and by_id[p_cheaper]["sold_out"] is False
    assert by_id[p_gone]["price_drop"] is None and by_id[p_gone]["sold_out"] is True
    assert by_id[p_gone]["status"] == "SOLD_OUT" and by_id[p_gone]["seen"] is False
    assert "old_price" not in by_id[p_cheaper]  # D-0.25
    # У вещи — та же форма, что в старом списке (одна функция сборки).
    item_rows = {r["item"]["item_id"]: r["item"] for r in rows if r["kind"] == "item"}
    assert item_rows[item_new]["state"] == "available" and "photos" in item_rows[item_new]
    # Старый эндпоинт не тронут: только вещи.
    legacy = (await api.get("/favorites", headers=h)).json()
    assert {r["item_id"] for r in legacy} == {item_old, item_new}
    assert all("kind" not in r for r in legacy)
