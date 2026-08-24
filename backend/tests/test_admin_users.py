"""Раздел «Люди» в CRM (owner 2026-08-23): список, карточка, бан и снятие бана.

Главное, что здесь проверяется, — не «ручка отвечает 200», а границы бана: кого банить нельзя,
на сколько нельзя, и что оба направления попадают в журнал модератора. Это единственное действие
раздела, которое меняет мир для живого человека на месяц вперёд.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.category import Category
from app.models.enums import AdminAuditAction, ItemStatus, TelegramLinkState
from app.models.item import Item
from app.models.telegram_link import TelegramLink
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True, name="Модератор")
        s.add(u)
        await s.flush()
        return u.id


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    name: str | None = None,
    is_seed: bool = False,
    deleted: bool = False,
    banned_until: datetime | None = None,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            name=name,
            is_seed=is_seed,
            deleted_at=datetime.now(UTC) if deleted else None,
            banned_until=banned_until,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="OUTERWEAR", name="Верхняя одежда", base_price_points=12)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession], owner: int, cid: int, status: ItemStatus, title: str
) -> int:
    async with sm() as s, s.begin():
        i = Item(
            owner_id=owner, category_id=cid, photos=["items/a.jpg"], title=title, status=status
        )
        s.add(i)
        await s.flush()
        return i.id


async def _audit(
    sm: async_sessionmaker[AsyncSession], target_id: int | None = None
) -> list[AdminAuditLog]:
    """Записи журнала, по умолчанию — ТОЛЬКО про указанного человека.

    Раньше здесь читался весь журнал и проверялась `rows[0]`. Это ломается от любой посторонней
    строки: изоляция между тестами чистит данные (TRUNCATE в фикстуре `sm`), но чистка спотыкается,
    когда базу держит чужое соединение, и тогда первой в журнале оказывается запись предыдущего
    теста. Тест падал правдоподобно — «не то действие», — хотя проверяемый код был исправен.
    Правильная проверка здесь и не про «первая строка в журнале», а про «моя запись про этого
    юзера», поэтому фильтр по цели, а не срез по позиции.
    """
    stmt = select(AdminAuditLog).order_by(AdminAuditLog.id)
    if target_id is not None:
        stmt = stmt.where(AdminAuditLog.target_type == "user", AdminAuditLog.target_id == target_id)
    async with sm() as s:
        return list((await s.scalars(stmt)).all())


async def _banned_until(sm: async_sessionmaker[AsyncSession], uid: int) -> datetime | None:
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        return u.banned_until


# ---- Список ----------------------------------------------------------------------------------


async def test_list_hides_seed_accounts_until_asked(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Посевных десятки и они наши: в списке живых людей это шум, а не данные."""
    mod = await _moderator(sm, "+79990000001")
    live = await _user(sm, "+79990000002", name="Марина")
    seed = await _user(sm, "+79990000003", name="Посев", is_seed=True)

    r = await api.get("/admin/users", headers=_auth(mod))
    assert r.status_code == 200
    ids = [u["id"] for u in r.json()]
    assert live in ids and seed not in ids

    r = await api.get("/admin/users?seed=true", headers=_auth(mod))
    assert seed in [u["id"] for u in r.json()]


async def test_search_matches_phone_name_and_id(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Ищет живой человек, и он знает что-то ОДНО: номер из поддержки, имя или id из жалобы."""
    mod = await _moderator(sm, "+79990000010")
    uid = await _user(sm, "+79991234567", name="Светлана")
    other = await _user(sm, "+79997654321", name="Другая")

    for q in ("1234567", "Светл"):
        r = await api.get(f"/admin/users?q={q}", headers=_auth(mod))
        assert r.status_code == 200, q
        assert [u["id"] for u in r.json()] == [uid], q

    # По id совпадение ТОЧНОЕ: подстрокой короткий id вытаскивал бы заодно все номера, где эта
    # цифра встречается, — и поиск по id из жалобы возвращал бы мусор вместо ответа.
    r = await api.get(f"/admin/users?q={other}", headers=_auth(mod))
    assert other in [u["id"] for u in r.json()]


async def test_banned_filter_ignores_expired_bans(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """«Забаненные» — это те, кто ограничен ПРЯМО СЕЙЧАС. Истёкший бан в этот список не попадает,
    иначе фильтр со временем превращается в список «когда-либо наказанных»."""
    mod = await _moderator(sm, "+79990000020")
    active = await _user(sm, "+79990000021", banned_until=datetime.now(UTC) + timedelta(days=3))
    expired = await _user(sm, "+79990000022", banned_until=datetime.now(UTC) - timedelta(days=1))

    r = await api.get("/admin/users?banned=true", headers=_auth(mod))
    ids = [u["id"] for u in r.json()]
    assert active in ids and expired not in ids


async def test_list_counts_live_items_not_lifetime(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000030")
    uid = await _user(sm, "+79990000031")
    cid = await _category(sm)
    await _item(sm, uid, cid, ItemStatus.ACTIVE, "живая")
    await _item(sm, uid, cid, ItemStatus.RESERVED, "тоже живая")
    await _item(sm, uid, cid, ItemStatus.REJECTED, "отклонена")

    r = await api.get(f"/admin/users?q={uid}", headers=_auth(mod))
    row = r.json()[0]
    assert row["items_live"] == 2
    assert row["items_total"] == 3


# ---- Карточка --------------------------------------------------------------------------------


async def test_detail_shows_items_of_every_status(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """В карточку заходят, когда с человеком что-то не так, и «всё отклонено модерацией» — это
    как раз ответ, ради которого пришли. Фильтровать до живых значило бы его спрятать."""
    mod = await _moderator(sm, "+79990000040")
    uid = await _user(sm, "+79990000041", name="Ольга")
    cid = await _category(sm)
    await _item(sm, uid, cid, ItemStatus.ACTIVE, "пальто")
    await _item(sm, uid, cid, ItemStatus.REJECTED, "запрещёнка")

    r = await api.get(f"/admin/users/{uid}", headers=_auth(mod))
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Ольга"
    assert {i["title"] for i in body["items"]} == {"пальто", "запрещёнка"}
    assert body["points"] == 0


async def test_detail_never_exposes_coordinates(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Точные координаты — самое чувствительное поле профиля, а для разбирательства хватает
    города и района. Поле, которого нет в ответе, невозможно случайно показать."""
    mod = await _moderator(sm, "+79990000045")
    uid = await _user(sm, "+79990000046")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.lat, u.lon, u.city, u.district = 55.79, 49.10, "Казань", "Вахитовский"

    body = (await api.get(f"/admin/users/{uid}", headers=_auth(mod))).json()
    assert body["city"] == "Казань" and body["district"] == "Вахитовский"
    assert "lat" not in body and "lon" not in body


async def test_detail_unknown_user_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000050")
    r = await api.get("/admin/users/999999", headers=_auth(mod))
    assert r.status_code == 404


# ---- Бан -------------------------------------------------------------------------------------


async def test_ban_sets_deadline_and_writes_audit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000060")
    uid = await _user(sm, "+79990000061")

    r = await api.post(
        f"/admin/users/{uid}/ban", json={"days": 7, "reason": "спам"}, headers=_auth(mod)
    )
    assert r.status_code == 200
    until = await _banned_until(sm, uid)
    assert until is not None
    assert timedelta(days=6, hours=23) < until - datetime.now(UTC) < timedelta(days=7, minutes=1)

    rows = await _audit(sm, uid)
    assert len(rows) == 1
    assert rows[0].action == AdminAuditAction.USER_BANNED
    assert rows[0].target_type == "user" and rows[0].target_id == uid
    assert rows[0].amount == 7 and rows[0].moderator_id == mod
    # Номер телефона в журнал не попадает: там только id цели.
    assert rows[0].reason is not None and "+7999" not in rows[0].reason


async def test_ban_without_days_uses_the_standard_term(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000070")
    uid = await _user(sm, "+79990000071")
    r = await api.post(f"/admin/users/{uid}/ban", json={}, headers=_auth(mod))
    assert r.status_code == 200
    rows = await _audit(sm, uid)
    assert [x.amount for x in rows] == [get_settings().fraud_ban_days]


async def test_ban_term_is_bounded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Всё, что дольше года, по смыслу уже удаление аккаунта — опечаткой в поле такое не делают."""
    mod = await _moderator(sm, "+79990000080")
    uid = await _user(sm, "+79990000081")
    for days in (0, 400):
        r = await api.post(f"/admin/users/{uid}/ban", json={"days": days}, headers=_auth(mod))
        assert r.status_code == 422, days
    assert await _banned_until(sm, uid) is None
    assert await _audit(sm, uid) == []  # отвергнутый бан не оставляет следа в журнале


async def test_moderator_cannot_be_banned(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Бан не выкинул бы модератора из CRM (туда вход по паролю и ключу), зато отнял бы у него
    приложение. Это всегда промах пальцем, а не намерение."""
    mod = await _moderator(sm, "+79990000090")
    other = await _moderator(sm, "+79990000091")
    r = await api.post(f"/admin/users/{other}/ban", json={"days": 5}, headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "cannot_ban_moderator"
    assert await _audit(sm, other) == []


async def test_deleted_account_cannot_be_banned(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000100")
    uid = await _user(sm, "+79990000101", deleted=True)
    r = await api.post(f"/admin/users/{uid}/ban", json={"days": 5}, headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "user_deleted"


async def test_unban_clears_and_is_recorded_too(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Снятие бана — единственное действие раздела, которое УБИРАЕТ защиту площадки, поэтому оно
    в журнале наравне с баном: «кто вернул этого человека» — вопрос того же разбирательства."""
    mod = await _moderator(sm, "+79990000110")
    until = datetime.now(UTC) + timedelta(days=30)
    uid = await _user(sm, "+79990000111", banned_until=until)

    r = await api.post(f"/admin/users/{uid}/unban", json={}, headers=_auth(mod))
    assert r.status_code == 200 and r.json()["banned_until"] is None
    assert await _banned_until(sm, uid) is None

    rows = await _audit(sm, uid)
    assert [x.action for x in rows] == [AdminAuditAction.USER_UNBANNED]


async def test_ban_actually_stops_the_user_from_acting(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Доказательство, что бан из раздела «Люди» — тот же самый D-22, а не отдельная надпись в
    базе: после него защищённая ручка отвечает 403 account_banned."""
    mod = await _moderator(sm, "+79990000120")
    uid = await _user(sm, "+79990000121")

    before = await api.post("/vision/detect", headers=_auth(uid), files={})
    assert before.status_code != 403 or before.json().get("error") != "account_banned"

    await api.post(f"/admin/users/{uid}/ban", json={"days": 3}, headers=_auth(mod))
    after = await api.post("/vision/detect", headers=_auth(uid), files={})
    assert after.status_code == 403 and after.json()["error"] == "account_banned"


async def test_users_section_requires_a_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79990000130")
    victim = await _user(sm, "+79990000131")
    assert (await api.get("/admin/users", headers=_auth(plain))).status_code == 403
    assert (await api.get(f"/admin/users/{victim}", headers=_auth(plain))).status_code == 403
    r = await api.post(f"/admin/users/{victim}/ban", json={"days": 3}, headers=_auth(plain))
    assert r.status_code == 403
    assert await _banned_until(sm, victim) is None


# ---- Telegram-бот: кто подключён и сколько их --------------------------------------------------


async def _link(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    state: TelegramLinkState,
    chat_id: int | None,
) -> None:
    async with sm() as s, s.begin():
        s.add(TelegramLink(user_id=user_id, chat_id=chat_id, state=state))


async def test_list_reports_bot_state_per_user(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000200")
    live = await _user(sm, "+79990000201")
    blocked = await _user(sm, "+79990000202")
    gone = await _user(sm, "+79990000203")
    never = await _user(sm, "+79990000204")
    await _link(sm, live, TelegramLinkState.ACTIVE, 1001)
    await _link(sm, blocked, TelegramLinkState.BLOCKED, 1002)
    await _link(sm, gone, TelegramLinkState.DISABLED, None)

    rows = {u["id"]: u["tg"] for u in (await api.get("/admin/users", headers=_auth(mod))).json()}
    assert rows[live] == "ACTIVE"
    assert rows[blocked] == "BLOCKED"
    assert rows[gone] == "DISABLED"
    assert rows[never] is None


async def test_active_link_without_chat_is_not_a_connection(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Огрызок после релинка чата к другому аккаунту: состояние ещё ACTIVE, а писать уже некуда.
    Считать его подключением значило бы завышать охват ровно в той цифре, по которой решают."""
    mod = await _moderator(sm, "+79990000210")
    uid = await _user(sm, "+79990000211")
    await _link(sm, uid, TelegramLinkState.ACTIVE, None)

    rows = {u["id"]: u["tg"] for u in (await api.get("/admin/users", headers=_auth(mod))).json()}
    assert rows[uid] == "DISABLED"

    only_tg = (await api.get("/admin/users?tg=true", headers=_auth(mod))).json()
    assert uid not in [u["id"] for u in only_tg]


async def test_tg_filter_lists_only_reachable_people(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000220")
    live = await _user(sm, "+79990000221")
    blocked = await _user(sm, "+79990000222")
    await _link(sm, live, TelegramLinkState.ACTIVE, 2001)
    await _link(sm, blocked, TelegramLinkState.BLOCKED, 2002)

    ids = [u["id"] for u in (await api.get("/admin/users?tg=true", headers=_auth(mod))).json()]
    assert live in ids and blocked not in ids


async def test_telegram_stats_counts_reach_not_links(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Заблокированная привязка из базы не исчезает. Суммарный счётчик «сколько привязок» рос бы
    вечно и показывал охват, которого нет, — поэтому три числа врозь."""
    mod = await _moderator(sm, "+79990000230")
    a = await _user(sm, "+79990000231")
    b = await _user(sm, "+79990000232")
    c = await _user(sm, "+79990000233")
    await _user(sm, "+79990000234")  # без бота
    await _link(sm, a, TelegramLinkState.ACTIVE, 3001)
    await _link(sm, b, TelegramLinkState.BLOCKED, 3002)
    await _link(sm, c, TelegramLinkState.DISABLED, None)

    st = (await api.get("/admin/users/stats/telegram", headers=_auth(mod))).json()
    assert st["active"] == 1
    assert st["blocked"] == 1
    assert st["disabled"] == 1
    assert st["users_total"] == 5  # четверо + модератор, все живые и не посевные


async def test_telegram_stats_excludes_seed_and_deleted_from_the_denominator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Иначе доля подключений тихо занижается на наших же ботов и на тех, кого уже нет."""
    mod = await _moderator(sm, "+79990000240")
    real = await _user(sm, "+79990000241")
    await _user(sm, "+79990000242", is_seed=True)
    await _user(sm, "+79990000243", deleted=True)
    await _link(sm, real, TelegramLinkState.ACTIVE, 4001)

    st = (await api.get("/admin/users/stats/telegram", headers=_auth(mod))).json()
    assert st["users_total"] == 2  # живой человек + модератор
    assert st["active"] == 1


async def test_stats_path_does_not_collide_with_user_id(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """`/users/stats/telegram` обязан оставаться отдельным маршрутом: одноуровневый `/users/stats`
    улетел бы в `{user_id}` и вернул 422 вместо цифр."""
    mod = await _moderator(sm, "+79990000250")
    assert (await api.get("/admin/users/stats/telegram", headers=_auth(mod))).status_code == 200


async def test_telegram_stats_requires_a_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79990000260")
    assert (await api.get("/admin/users/stats/telegram", headers=_auth(plain))).status_code == 403
