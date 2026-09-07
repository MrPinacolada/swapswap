"""D-86: посевные («сервисные») аккаунты — инварианты доступа.

Владелец собирает вещи на выездном расхламлении и публикует их все с одного аккаунта; посевные
дают разнообразие в ленте, оставаясь честными (флаг виден пользователю пометкой «сервисный
профиль»). Здесь проверяется не UI, а два инварианта, поломка которых стоит дорого и молча.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.user import User


async def test_seed_phone_cannot_reach_sms_login(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Вход по SMS для посевного аккаунта структурно недостижим.

    Это главный гард всей фичи. Плейсхолдер, похожий на телефон, однажды достался бы реальному
    абоненту — он вошёл бы по SMS и получил чужой аккаунт с живыми сделками и баллами. Формат
    `seed:{slug}` не проходит нормализацию телефона: буквы вырезаются, остаток не E.164.
    """
    async with sm() as s, s.begin():
        s.add(User(phone="seed:vahitovsky", name="Марина", is_seed=True, city="Казань"))

    for path in ("/auth/request-code", "/auth/verify"):
        body = {"phone": "seed:vahitovsky"}
        if path.endswith("verify"):
            body["code"] = "0000"
        r = await api.post(path, json=body)
        assert r.status_code == 422, f"{path} принял seed-телефон: {r.text}"


async def test_seed_and_moderator_are_mutually_exclusive(sm: async_sessionmaker) -> None:
    """Посевной аккаунт не может быть модератором — стережёт БД, а не аккуратность оператора.

    CRM выдаёт посевному аккаунту токен доступа. Окажись он ещё и модератором, этот токен
    открыл бы весь `/admin/*`: одна галочка = полная выдача админских прав.
    """
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(User(phone="seed:oops", name="Оля", is_seed=True, is_moderator=True))


async def test_seed_defaults_are_off(sm: async_sessionmaker) -> None:
    """Обычный пользователь заводится не-посевным и без паузы — флаг ставится только явно."""
    async with sm() as s, s.begin():
        u = User(phone="+79996002001", name="Аня")
        s.add(u)
        await s.flush()
        assert u.is_seed is False
        assert u.seed_disabled_at is None


# ── CRM: заведение, список, пауза, удаление ─────────────────────────────────────────────────


async def _moderator(
    sm: async_sessionmaker, superadmin: pytest.MonkeyPatch | None = None
) -> dict[str, str]:
    """Обычный оператор; с `superadmin=monkeypatch` — ещё и супер (`ADMIN_USER_ID`), что после
    R-42 нужно для `DELETE /admin/seed-accounts/{id}`."""
    from app.core.config import get_settings
    from app.core.security import create_access_token

    async with sm() as s, s.begin():
        u = User(phone="+79996002900", name="Мод", is_moderator=True)
        s.add(u)
        await s.flush()
        uid = u.id
    if superadmin is not None:
        superadmin.setattr(get_settings(), "admin_user_id", uid)
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def test_seed_account_lifecycle(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Заведение → список → пауза → снятие паузы. Один прогон: состояния связаны, и проверять
    их по отдельности значит не проверить переходы."""
    h = await _moderator(sm)
    body = {"slug": "vahitovsky", "name": "Марина", "city": "Казань", "bio": "Разбираю шкафы"}

    created = await api.post("/admin/seed-accounts", json=body, headers=h)
    assert created.status_code == 201, created.text
    seed = created.json()
    assert seed["slug"] == "vahitovsky" and seed["name"] == "Марина"
    assert seed["disabled_at"] is None and seed["items_active"] == 0

    listed = (await api.get("/admin/seed-accounts", headers=h)).json()
    assert [x["id"] for x in listed] == [seed["id"]]

    paused = await api.post(f"/admin/seed-accounts/{seed['id']}/pause", headers=h)
    assert paused.status_code == 200 and paused.json()["disabled_at"] is not None
    resumed = await api.post(f"/admin/seed-accounts/{seed['id']}/resume", headers=h)
    assert resumed.status_code == 200 and resumed.json()["disabled_at"] is None


async def test_seed_slug_is_unique(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Слаг уходит в `phone`, а он уникален — конфликт должен читаться как 409, а не как 500
    из недр базы."""
    h = await _moderator(sm)
    body = {"slug": "dubl", "name": "Аня", "city": "Казань"}
    assert (await api.post("/admin/seed-accounts", json=body, headers=h)).status_code == 201
    dup = await api.post("/admin/seed-accounts", json=body, headers=h)
    assert dup.status_code == 409, dup.text


async def test_admin_routes_reject_non_seed_target(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Главный гард ручек: посевными операциями нельзя тронуть реального человека.

    Без него `POST /admin/seed-accounts/{id}/pause` с чужим id — это правка настоящего профиля
    из админки, и заметить такое можно было бы только по жалобе.
    """
    h = await _moderator(sm, superadmin=monkeypatch)
    async with sm() as s, s.begin():
        victim = User(phone="+79996002901", name="Настоящая Оля")
        s.add(victim)
        await s.flush()
        victim_id = victim.id

    assert (await api.post(f"/admin/seed-accounts/{victim_id}/pause", headers=h)).status_code == 404
    assert (await api.delete(f"/admin/seed-accounts/{victim_id}", headers=h)).status_code == 404


async def test_seed_routes_require_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    from app.core.security import create_access_token

    async with sm() as s, s.begin():
        u = User(phone="+79996002902", name="Просто юзер")
        s.add(u)
        await s.flush()
        uid = u.id
    h = {"Authorization": f"Bearer {create_access_token(uid)}"}
    assert (await api.get("/admin/seed-accounts", headers=h)).status_code == 403
    r = await api.post(
        "/admin/seed-accounts", json={"slug": "x1", "name": "N", "city": "Казань"}, headers=h
    )
    assert r.status_code == 403


async def test_seed_slug_rejects_phone_like_input(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Слаг не должен выглядеть телефоном: весь смысл формата в том, что `seed:{slug}` заведомо
    не парсится как номер."""
    h = await _moderator(sm)
    for bad in ("+79991234567", "79991234567", "ab", "Казань", "-abc", "abc-"):
        r = await api.post(
            "/admin/seed-accounts", json={"slug": bad, "name": "N", "city": "Казань"}, headers=h
        )
        assert r.status_code == 422, f"слаг «{bad}» прошёл"


# ── Доступ к посевному аккаунту из CRM ──────────────────────────────────────────────────────
# Токен выдаётся, чтобы CRM ходила ОБЫЧНЫМИ ручками приложения: тогда публикация, чат и правка
# профиля идут ровно тем же путём, что с телефона. Цена такого решения — примитив, который при
# ошибке выдаёт доступ к чужому аккаунту, поэтому проверок здесь больше, чем самой логики.


async def _seed(api: httpx.AsyncClient, h: dict[str, str], slug: str = "seedy") -> int:
    r = await api.post(
        "/admin/seed-accounts",
        json={"slug": slug, "name": "Марина", "city": "Казань"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


async def test_seed_token_rides_real_endpoints(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Выданный токен работает на обычной пользовательской ручке — в этом весь смысл схемы."""
    h = await _moderator(sm)
    seed_id = await _seed(api, h)
    tok = await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)
    assert tok.status_code == 200, tok.text
    assert tok.json()["expires_in"] > 0

    sh = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    me = await api.get("/users/me", headers=sh)
    assert me.status_code == 200, me.text
    assert me.json()["id"] == seed_id


async def test_seed_token_only_for_seed_accounts(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Самый тяжёлый сценарий из возможных: выдача токена на РЕАЛЬНОГО человека."""
    h = await _moderator(sm)
    async with sm() as s, s.begin():
        victim = User(phone="+79996003001", name="Настоящая Оля")
        s.add(victim)
        await s.flush()
        victim_id = victim.id
    r = await api.post(f"/admin/seed-accounts/{victim_id}/token", headers=h)
    assert r.status_code == 404, r.text


async def test_new_token_kills_the_previous_one(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Ровно один живой доступ на аккаунт. Иначе «короткий срок жизни» обесценивается тихим
    перевыпуском в фоне, а копии доступа накапливаются."""
    h = await _moderator(sm)
    seed_id = await _seed(api, h, "rotate")
    first = (await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)).json()
    second = (await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)).json()

    old = {"Authorization": f"Bearer {first['access_token']}"}
    new = {"Authorization": f"Bearer {second['access_token']}"}
    assert (await api.get("/users/me", headers=new)).status_code == 200
    assert (await api.get("/users/me", headers=old)).status_code == 401


async def test_pause_kills_a_live_token(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Пауза обязана действовать немедленно, а не по истечении часа."""
    h = await _moderator(sm)
    seed_id = await _seed(api, h, "paused")
    tok = (await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)).json()
    sh = {"Authorization": f"Bearer {tok['access_token']}"}
    assert (await api.get("/users/me", headers=sh)).status_code == 200

    await api.post(f"/admin/seed-accounts/{seed_id}/pause", headers=h)
    assert (await api.get("/users/me", headers=sh)).status_code == 403
    # И новый выдать нельзя, пока на паузе.
    assert (await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)).status_code == 409


async def test_seed_token_cannot_reach_admin_or_dispose_of_account(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Токен выпущен, чтобы ВЕСТИ аккаунт, а не распоряжаться им и не ходить в чужие зоны.

    Он лежит в localStorage админки: разреши здесь лишнее — и одна XSS в CRM превращается из
    «утёк админский токен» в «удалили аккаунт и переписали согласия».
    """
    h = await _moderator(sm)
    seed_id = await _seed(api, h, "narrow")
    tok = (await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=h)).json()
    sh = {"Authorization": f"Bearer {tok['access_token']}"}

    assert (await api.get("/admin/seed-accounts", headers=sh)).status_code == 403
    assert (await api.delete("/users/me", headers=sh)).status_code == 403
    consent = await api.post("/users/me/trans-border-consent", json={"granted": False}, headers=sh)
    assert consent.status_code == 403


async def test_seed_token_issue_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    from app.core.security import create_access_token

    h = await _moderator(sm)
    seed_id = await _seed(api, h, "guarded")
    async with sm() as s, s.begin():
        u = User(phone="+79996003002", name="Просто юзер")
        s.add(u)
        await s.flush()
        uid = u.id
    plain = {"Authorization": f"Bearer {create_access_token(uid)}"}
    assert (
        await api.post(f"/admin/seed-accounts/{seed_id}/token", headers=plain)
    ).status_code == 403


# ── Аналитика: посев не смешивается с органикой ─────────────────────────────────────────────
# Владелец сам публикует посевные вещи и сам доводит по ним сделки. Посчитать это вместе с
# живыми людьми — значит мерить себя: первые дни метрика показала бы под сотню процентов, а с
# приходом настоящих вещей «упала» бы втрое, хотя ничего не сломалось.


async def test_seed_activity_is_excluded_from_analytics(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Посевная вещь и её событие не попадают ни в воронку, ни в DAU — но видны с флагом."""
    from app.models.category import Category
    from app.models.item import Item
    from app.services import analytics

    h = await _moderator(sm)
    seed_id = await _seed(api, h, "analytics")

    async with sm() as s, s.begin():
        cat = Category(key="jackets", name="Куртки", base_price_points=10)
        real = User(phone="+79996004001", name="Живая Оля", city="Казань")
        s.add_all([cat, real])
        await s.flush()
        real_id, cat_id = real.id, cat.id
        for owner_id in (seed_id, real_id):
            item = Item(
                owner_id=owner_id,
                category_id=cat_id,
                title="Куртка",
                price_points=10,
                photos=["k.jpg"],
            )
            s.add(item)
            await s.flush()
            analytics.emit(s, "item_uploaded", item_id=item.id, props={"category_id": cat_id})

    organic = (await api.get("/admin/analytics/funnels", headers=h)).json()
    uploaded = next(x for x in organic["items"] if x["key"] == "uploaded")
    assert uploaded["count"] == 1, "посевная вещь просочилась в органическую воронку"

    total = (await api.get("/admin/analytics/funnels?include_seed=true", headers=h)).json()
    assert next(x for x in total["items"] if x["key"] == "uploaded")["count"] == 2

    summary = (await api.get("/admin/analytics/summary", headers=h)).json()
    assert summary["items_7d_uploaded"] == 1
    assert summary["liquidity_14d_activated"] == 0  # ни одна вещь ещё не активирована
