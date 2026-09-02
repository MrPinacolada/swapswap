"""D-132 «Реферальная регистрация»: ссылка → заявка по HMAC номера → шторка → исход.

Три инварианта отказа из §1 спеки проверяются ОТДЕЛЬНЫМИ тестами и подписаны в докстрингах —
они юридические, а не технические, и «оптимизация» любого из них ломает не поведение, а обещание:

  1. `test_decline_physically_deletes_claim_and_creates_no_referral`
  2. `test_silence_is_never_converted_into_a_credit`
  3. `test_me_never_reveals_declines_or_invited_count`

Плюс отдельная линия про то, что сырой номер не всплывает нигде: ни в базе, ни в логах, ни в
тексте ошибки валидации.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import ratelimit
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import PointsTxType, ReferralClaimStatus, ReferralStatus
from app.models.points_transaction import PointsTransaction
from app.models.referral import Referral, ReferralLink, ReferralPhoneClaim
from app.models.user import User
from app.services import referral_service
from app.workers.retention import purge_referral_claims

HMAC_KEY = "test-referral-hmac-key-not-a-real-one"
INVITEE_PHONE = "+79001112233"


@pytest.fixture(autouse=True)
def referral_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ключ HMAC + включённая награда + просторные квоты.

    Мутация — setattr на синглтоне `get_settings()`. Никаких `cache_clear()`: он затирает
    override'ы соседних тестов (памятка conftest).
    """
    s = get_settings()
    monkeypatch.setattr(s, "referral_phone_hmac_key", HMAC_KEY)
    monkeypatch.setattr(s, "referral_reward_points", 7)
    monkeypatch.setattr(s, "referral_daily_cap", 5)
    monkeypatch.setattr(s, "referral_claim_ttl_days", 30)
    monkeypatch.setattr(s, "referral_ip_burst_per_window", 100)
    monkeypatch.setattr(s, "referral_ip_per_day", 500)
    monkeypatch.setattr(s, "referral_subnet_per_day", 500)
    monkeypatch.setattr(s, "referral_global_per_day", 500)
    monkeypatch.setattr(s, "referral_resolve_ip_per_window", 500)
    monkeypatch.setattr(s, "referral_token_phones_per_day", 50)
    monkeypatch.setattr(s, "referral_token_phones_global_per_day", 200)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, name: str | None = None) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=name)
        s.add(u)
        await s.flush()
        return u.id


async def _claims(sm: async_sessionmaker[AsyncSession]) -> list[ReferralPhoneClaim]:
    async with sm() as s:
        rows = await s.scalars(select(ReferralPhoneClaim).order_by(ReferralPhoneClaim.id))
        return list(rows.all())


async def _referrals(sm: async_sessionmaker[AsyncSession]) -> list[Referral]:
    async with sm() as s:
        rows = await s.scalars(select(Referral).order_by(Referral.id))
        return list(rows.all())


async def _balance(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    async with sm() as s:
        total = await s.scalar(
            select(func.coalesce(func.sum(PointsTransaction.amount), 0)).where(
                PointsTransaction.user_id == user_id
            )
        )
        return int(total or 0)


async def _token(api: httpx.AsyncClient, referrer_id: int) -> str:
    r = await api.get("/referrals/me", headers=_auth(referrer_id))
    assert r.status_code == 200, r.text
    return str(r.json()["token"])


def _claim_body(token: str, phone: str = INVITEE_PHONE, **over: Any) -> dict[str, Any]:
    return {"token": token, "phone": phone, **over}


async def _invited(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], *, referrer_name: str = "Аня"
) -> tuple[int, int, str]:
    """Полный до-регистрационный путь: пригласившая → её ссылка → заявка на номер → регистрация.

    Порядок ВАЖЕН и повторяет жизнь: заявка обязана появиться РАНЬШЕ аккаунта приглашённой —
    именно на этом держится серверная проверка «начисляем только новому» (§4.1).
    """
    referrer = await _user(sm, "+79000000001", referrer_name)
    token = await _token(api, referrer)
    r = await api.post("/referrals/claim-phone", json=_claim_body(token))
    assert r.status_code == 200, r.text
    invitee = await _user(sm, INVITEE_PHONE, "Лена")
    return referrer, invitee, token


# ---- ссылка ---------------------------------------------------------------------------------


async def test_me_creates_link_lazily_and_is_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79000000001", "Аня")
    first = await api.get("/referrals/me", headers=_auth(uid))
    second = await api.get("/referrals/me", headers=_auth(uid))
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["token"] == second.json()["token"]
    assert first.json()["link"].endswith("/i/" + first.json()["token"])
    async with sm() as s:
        assert (await s.scalar(select(func.count()).select_from(ReferralLink))) == 1


async def test_me_requires_auth(api: httpx.AsyncClient) -> None:
    assert (await api.get("/referrals/me")).status_code == 401


async def test_resolve_unknown_token_is_valid_false_not_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """404 на мусорном токене превратил бы ручку в счётчик живых ссылок для перебора."""
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    good = await api.get(f"/referrals/resolve/{token}")
    bad = await api.get("/referrals/resolve/definitely-not-a-token")
    assert good.status_code == 200 and good.json() == {"valid": True}
    assert bad.status_code == 200 and bad.json() == {"valid": False}


async def test_resolve_never_leaks_the_referrer(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Страница публична, ссылку пересылают и скриншотят — имени пригласившей там быть не может."""
    uid = await _user(sm, "+79000000001", "Анастасия")
    token = await _token(api, uid)
    r = await api.get(f"/referrals/resolve/{token}")
    assert set(r.json()) == {"valid"}
    assert "Анастасия" not in r.text


# ---- заявка по номеру -----------------------------------------------------------------------


async def test_claim_phone_stores_hmac_and_never_the_raw_number(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    r = await api.post("/referrals/claim-phone", json=_claim_body(token))
    assert r.status_code == 200 and r.json() == {"ok": True}
    rows = await _claims(sm)
    assert len(rows) == 1
    claim = rows[0]
    assert claim.status is ReferralClaimStatus.PENDING
    assert claim.phone_hmac == referral_service.phone_hmac(get_settings(), INVITEE_PHONE)
    assert len(claim.phone_hmac) == 64
    # Сам номер (ни в одной из форм записи) в строке не встречается.
    for form in (INVITEE_PHONE, "89001112233", "9001112233"):
        assert form not in str(claim.__dict__)
    assert claim.expires_at > datetime.now(UTC) + timedelta(days=29)


async def test_claim_phone_normalizes_before_hashing(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """«8900…» и «+7900…» — один номер; разойтись в дайджесте они не имеют права."""
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    await api.post("/referrals/claim-phone", json=_claim_body(token, phone="8 (900) 111-22-33"))
    rows = await _claims(sm)
    assert len(rows) == 1
    assert rows[0].phone_hmac == referral_service.phone_hmac(get_settings(), INVITEE_PHONE)


async def test_claim_phone_answers_identically_on_every_outcome(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Иначе форма — оракул «этот номер есть в SWAP»: перебор по чужим номерам.

    Четыре разных исхода (создано / чужой токен / номер уже наш пользователь / honeypot) обязаны
    отвечать одинаково и по коду, и по телу.
    """
    referrer = await _user(sm, "+79000000001", "Аня")
    existing = await _user(sm, "+79005550000", "Марина")
    token = await _token(api, referrer)

    created = await api.post("/referrals/claim-phone", json=_claim_body(token))
    bad_token = await api.post("/referrals/claim-phone", json=_claim_body("nope", "+79007778899"))
    known = await api.post("/referrals/claim-phone", json=_claim_body(token, "+79005550000"))
    trapped = await api.post(
        "/referrals/claim-phone", json=_claim_body(token, "+79006660000", hp="http://spam")
    )

    for r in (created, bad_token, known, trapped):
        assert (r.status_code, r.json()) == (200, {"ok": True})
    # Ответ одинаков, а записана ровно одна строка — та единственная, что имеет смысл.
    rows = await _claims(sm)
    assert len(rows) == 1
    assert rows[0].phone_hmac == referral_service.phone_hmac(get_settings(), INVITEE_PHONE)
    assert existing  # номер зарегистрированного человека заявки не породил


async def test_claim_phone_self_invite_stores_nothing(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Собственный номер по собственной ссылке: ответ обычный, строки нет."""
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    r = await api.post("/referrals/claim-phone", json=_claim_body(token, "+79000000001"))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert await _claims(sm) == []


async def test_claim_phone_last_click_wins(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Повторный переход по ДРУГОЙ ссылке перезаписывает ту же строку, а не плодит вторую —
    на этом и держится партиал-уникальный индекс `UNIQUE(phone_hmac) WHERE status='PENDING'`."""
    first = await _user(sm, "+79000000001", "Аня")
    second = await _user(sm, "+79000000002", "Оля")
    token_a = await _token(api, first)
    token_b = await _token(api, second)

    await api.post("/referrals/claim-phone", json=_claim_body(token_a))
    rows = await _claims(sm)
    assert len(rows) == 1
    first_id, first_link = rows[0].id, rows[0].referral_link_id

    await api.post("/referrals/claim-phone", json=_claim_body(token_b))
    rows = await _claims(sm)
    assert len(rows) == 1
    assert rows[0].id == first_id  # та же строка
    assert rows[0].referral_link_id != first_link  # но ссылка последнего клика


async def test_claim_phone_disabled_without_hmac_key(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пустой ключ = ветка выключена ЦЕЛИКОМ (§5): предсказуемый обычный ответ, ни строки в базе,
    и никакого падения."""
    monkeypatch.setattr(get_settings(), "referral_phone_hmac_key", "")
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)  # ссылки работают и без ключа
    r = await api.post("/referrals/claim-phone", json=_claim_body(token))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert await _claims(sm) == []


async def test_claim_phone_garbage_number_is_silently_ignored(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    r = await api.post("/referrals/claim-phone", json=_claim_body(token, "не телефон"))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert await _claims(sm) == []


async def test_claim_phone_token_distinct_phone_cap(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Новый лимит §3: сколько РАЗНЫХ номеров заявлено с одного токена в сутки.

    Окна по IP этот сценарий не ловят: владелец ссылки перебирает чужие номера с разных адресов,
    а общий ключ у него ровно один — его токен. Повтор ТОГО ЖЕ номера бюджет не тратит.
    """
    monkeypatch.setattr(get_settings(), "referral_token_phones_per_day", 2)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)

    assert (
        await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110001"))
    ).status_code == 200
    # Тот же номер повторно — бесплатно (ретрай, второй тап, обновление страницы).
    assert (
        await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110001"))
    ).status_code == 200
    assert (
        await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110002"))
    ).status_code == 200
    third = await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110003"))
    assert third.status_code == 429
    assert third.json()["error"] == "rate_limit_exceeded"


async def test_claim_phone_ip_burst_window(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "referral_ip_burst_per_window", 1)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    assert (await api.post("/referrals/claim-phone", json=_claim_body(token))).status_code == 200
    second = await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110009"))
    assert second.status_code == 429


async def test_claim_phone_token_cap_is_scoped_to_the_ip_bucket(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Токен публичный, поэтому на ГОЛОМ токене этот кап был оружием против чужой ссылки: десять
    фиктивных номеров гасили чужое приглашение до полуночи UTC, а 429 работал индикатором «по
    этой ссылке сегодня уже было десять номеров».

    Ключ теперь — пара (токен, /24). Выесть его можно только в своей подсети; у той же ссылки на
    других адресах бюджет свой, и погасить её со стороны нельзя.
    """
    s = get_settings()
    monkeypatch.setattr(s, "trust_proxy_headers", True)  # иначе XFF не читается (dev-фолбэк)
    monkeypatch.setattr(s, "referral_token_phones_per_day", 1)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)

    def _from(ip: str, phone: str) -> Any:
        return api.post(
            "/referrals/claim-phone",
            json=_claim_body(token, phone),
            headers={"X-Forwarded-For": ip},
        )

    assert (await _from("203.0.113.10", "+79001110001")).status_code == 200
    # Соседний адрес той же /24 — тот же бюджет, он уже выбран.
    assert (await _from("203.0.113.11", "+79001110002")).status_code == 429
    # Другая подсеть — своя квота: чужой перебор её не касается.
    third = await _from("198.51.100.5", "+79001110003")
    assert third.status_code == 200
    assert len(await _claims(sm)) == 2  # первая и третья


async def test_claim_phone_token_global_budget_is_silent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Потолок на сам токен остаётся, но отвечает обычным «ок», а не 429.

    §3 требует одинакового ответа на всех исходах; громкий отказ на публичном токене снова
    превратил бы ручку в оракул «сколько номеров по этой ссылке сегодня». Тихо — значит наружу
    неотличимо от сохранённой заявки.
    """
    s = get_settings()
    monkeypatch.setattr(s, "trust_proxy_headers", True)
    monkeypatch.setattr(s, "referral_token_phones_global_per_day", 1)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)

    first = await api.post(
        "/referrals/claim-phone",
        json=_claim_body(token, "+79001110001"),
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    # Другая подсеть — узкий слой пропустил бы, но потолок токена выбран.
    second = await api.post(
        "/referrals/claim-phone",
        json=_claim_body(token, "+79001110002"),
        headers={"X-Forwarded-For": "198.51.100.5"},
    )
    assert (first.status_code, first.json()) == (200, {"ok": True})
    assert (second.status_code, second.json()) == (200, {"ok": True})
    assert len(await _claims(sm)) == 1  # вторая тихо не сохранена


async def test_claim_phone_token_quota_is_atomic_under_concurrency(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Проверка `sismember` → `scard` → `sadd` тремя вызовами лимит переступала: параллельные
    запросы читали одно «ещё не выбрано». Теперь это один Lua-шаг, и десять одновременных
    номеров дают ровно столько заявок, сколько разрешено."""
    monkeypatch.setattr(get_settings(), "referral_token_phones_per_day", 3)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)

    responses = await asyncio.gather(
        *(
            api.post("/referrals/claim-phone", json=_claim_body(token, f"+7900111{i:04d}"))
            for i in range(10)
        )
    )
    assert sum(r.status_code == 200 for r in responses) == 3
    assert len(await _claims(sm)) == 3


async def test_resolve_has_its_own_ip_budget(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Публичный неаутентифицированный GET с SELECT'ом на каждый вызов не может жить без потолка
    стоимости. Перебор токенов тут ни при чём (64 бита) — ограничивается расход."""
    monkeypatch.setattr(get_settings(), "referral_resolve_ip_per_window", 1)
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    assert (await api.get(f"/referrals/resolve/{token}")).status_code == 200
    assert (await api.get(f"/referrals/resolve/{token}")).status_code == 429


@pytest.mark.parametrize("gone", ["deleted", "banned"])
async def test_link_of_a_gone_owner_stops_collecting_claims(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], gone: str
) -> None:
    """Ссылка забаненного (и удалённого) больше не собирает заявки.

    Раньше `resolve_token` владельца не смотрел вовсе: забаненный продолжал раздавать ссылку, а
    по ней месяц копились хэши чужих номеров ради связи, которая при подтверждении всё равно
    погибнет в `VOID_REFERRER_GONE`. Хранить ПД без достижимой цели нельзя.
    """
    owner = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, owner)
    values = (
        {"deleted_at": datetime.now(UTC)}
        if gone == "deleted"
        else {"banned_until": datetime.now(UTC) + timedelta(days=7)}
    )
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == owner).values(**values))

    assert (await api.get(f"/referrals/resolve/{token}")).json() == {"valid": False}
    claim = await api.post("/referrals/claim-phone", json=_claim_body(token))
    assert (claim.status_code, claim.json()) == (200, {"ok": True})  # ответ обычный
    assert await _claims(sm) == []  # но заявки нет
    # И саму ссылку такой владелец больше не получает: /referrals/me за `ActiveUser`.
    assert (await api.get("/referrals/me", headers=_auth(owner))).status_code == 403


# ---- шторка и подтверждение ------------------------------------------------------------------


async def test_pending_returns_the_referrer_name(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    _, invitee, _ = await _invited(api, sm)
    r = await api.get("/referrals/pending", headers=_auth(invitee))
    assert r.status_code == 200 and r.json() == {"referrer_name": "Аня"}


async def test_pending_is_null_without_an_invite(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79009998877", "Ника")
    r = await api.get("/referrals/pending", headers=_auth(uid))
    assert r.status_code == 200 and r.json() is None


async def test_pending_ignores_a_claim_left_after_registration(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Серверное прочтение «is_new_user» (§4.1): приглашения приводят НОВЫХ людей.

    Без этой проверки давний пользователь открыл бы чужую ссылку, вбил собственный номер и
    подарил приятелю начисление. Клиент шторку и не покажет, но защита обязана жить на сервере.
    Заявка тут появляется ПОСЛЕ аккаунта — единственное отличие от `_invited`.
    """
    referrer = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, referrer)
    invitee = await _user(sm, INVITEE_PHONE, "Лена")
    # Номер уже принадлежит аккаунту, поэтому ручка заявку и не создаст — кладём её напрямую,
    # чтобы проверить именно серверный гард, а не удачу на входе.
    async with sm() as s, s.begin():
        link_id = await s.scalar(select(ReferralLink.id).where(ReferralLink.token == token))
        s.add(
            ReferralPhoneClaim(
                phone_hmac=referral_service.phone_hmac(get_settings(), INVITEE_PHONE) or "",
                referral_link_id=link_id or 0,
                expires_at=datetime.now(UTC) + timedelta(days=30),
            )
        )

    assert (await api.get("/referrals/pending", headers=_auth(invitee))).json() is None
    assert (await api.post("/referrals/confirm", headers=_auth(invitee))).status_code == 200
    assert await _referrals(sm) == []
    assert await _balance(sm, referrer) == 0


async def test_confirm_credits_the_referrer_once(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    referrer, invitee, _ = await _invited(api, sm)
    r = await api.post("/referrals/confirm", headers=_auth(invitee))
    assert r.status_code == 200 and r.json() == {"ok": True}

    rows = await _referrals(sm)
    assert len(rows) == 1
    assert rows[0].status is ReferralStatus.CREDITED
    assert (rows[0].referrer_user_id, rows[0].invitee_user_id) == (referrer, invitee)
    assert await _balance(sm, referrer) == 7
    assert await _balance(sm, invitee) == 0  # приглашённый получает свои 9 стартовых и ничего сверх

    async with sm() as s:
        tx = (
            await s.scalars(select(PointsTransaction).where(PointsTransaction.user_id == referrer))
        ).all()
    assert len(tx) == 1
    assert tx[0].type is PointsTxType.REFERRAL_REWARD
    assert tx[0].idempotency_key == f"referral:{rows[0].id}"
    assert tx[0].related_referral_id == rows[0].id

    # Заявка потреблена: шторка больше не всплывает.
    claim = (await _claims(sm))[0]
    assert claim.status is ReferralClaimStatus.CONSUMED
    assert claim.consumed_user_id == invitee
    assert (await api.get("/referrals/pending", headers=_auth(invitee))).json() is None

    # Повтор ничего не добавляет — три уровня идемпотентности (§4).
    assert (await api.post("/referrals/confirm", headers=_auth(invitee))).status_code == 200
    assert len(await _referrals(sm)) == 1
    assert await _balance(sm, referrer) == 7


async def test_confirm_with_zero_reward_keeps_the_link_without_a_ledger_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Выкатываемся с нулём: «связи копятся, начисления нет» (§5).

    Нулевая строка в append-only журнале — шум, который потом придётся объяснять при разборе
    баланса, поэтому её нет. Смысл «связь есть, баллов нет» полностью несёт `Referral(CREDITED)`.
    """
    monkeypatch.setattr(get_settings(), "referral_reward_points", 0)
    referrer, invitee, _ = await _invited(api, sm)
    await api.post("/referrals/confirm", headers=_auth(invitee))
    rows = await _referrals(sm)
    assert len(rows) == 1 and rows[0].status is ReferralStatus.CREDITED
    assert await _balance(sm, referrer) == 0
    async with sm() as s:
        assert (await s.scalar(select(func.count()).select_from(PointsTransaction))) == 0


async def test_confirm_void_self(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Владелец ссылки = приглашённый. Ручка заявку такому не создаст, но исход всё равно обязан
    быть терминальным и без начисления — гард живёт в `_decide`, а не в удаче на входе."""
    owner = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, owner)
    async with sm() as s, s.begin():
        link_id = await s.scalar(select(ReferralLink.id).where(ReferralLink.token == token))
        s.add(
            ReferralPhoneClaim(
                phone_hmac=referral_service.phone_hmac(get_settings(), "+79000000001") or "",
                referral_link_id=link_id or 0,
                expires_at=datetime.now(UTC) + timedelta(days=30),
            )
        )
        # Заявка обязана выглядеть оставленной ДО регистрации, иначе гард «только новым» отсечёт
        # её раньше, чем дело дойдёт до VOID_SELF, и тест проверял бы не то.
        await s.execute(update(User).where(User.id == owner).values(created_at=datetime.now(UTC)))
    await api.post("/referrals/confirm", headers=_auth(owner))
    rows = await _referrals(sm)
    assert len(rows) == 1 and rows[0].status is ReferralStatus.VOID_SELF
    assert await _balance(sm, owner) == 0


@pytest.mark.parametrize("gone", ["deleted", "banned"])
async def test_confirm_void_referrer_gone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], gone: str
) -> None:
    referrer, invitee, _ = await _invited(api, sm)
    values = (
        {"deleted_at": datetime.now(UTC)}
        if gone == "deleted"
        else {"banned_until": datetime.now(UTC) + timedelta(days=7)}
    )
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == referrer).values(**values))
    await api.post("/referrals/confirm", headers=_auth(invitee))
    rows = await _referrals(sm)
    assert len(rows) == 1 and rows[0].status is ReferralStatus.VOID_REFERRER_GONE
    assert await _balance(sm, referrer) == 0


async def test_confirm_void_cap_exceeded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Суточный кап начислений на пригласившую: остаточный фрод (две SIM у одного человека)
    логикой не закрывается и лечится только капом (D-132)."""
    monkeypatch.setattr(get_settings(), "referral_daily_cap", 1)
    referrer = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, referrer)

    async def _invite(phone: str) -> int:
        await api.post("/referrals/claim-phone", json=_claim_body(token, phone))
        uid = await _user(sm, phone, "Гостья")
        await api.post("/referrals/confirm", headers=_auth(uid))
        return uid

    await _invite("+79001110001")
    await _invite("+79001110002")

    rows = await _referrals(sm)
    assert [r.status for r in rows] == [ReferralStatus.CREDITED, ReferralStatus.VOID_CAP_EXCEEDED]
    assert await _balance(sm, referrer) == 7  # ровно одно начисление, второе погашено капом


async def test_cap_is_not_bypassed_by_concurrent_confirms(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Кап обходился гонкой, пока считался ДО лока (ревью 2026-09-02, HIGH).

    `credited_today` читался в `_decide`, а advisory-лок на пригласившей брался двумя вызовами
    позже, внутри `apply_ledger_entry`. Классический TOCTOU: N параллельных подтверждений каждый
    видел «сегодня ноль» и каждый начислял — при капе 5 и полусотне заявок уходило 350 баллов
    вместо 35. Дыра спала при нулевой награде (кап тогда не проверяется вовсе) и просыпалась ровно
    при включении семёрки, поэтому тест ОБЯЗАН гоняться с ненулевой наградой.

    Брат-близнец `test_concurrent_hold_prevents_negative_balance` из `test_points_service`: там
    лок держит инвариант баланса, здесь — суточный кап.
    """
    monkeypatch.setattr(get_settings(), "referral_daily_cap", 1)
    referrer = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, referrer)
    invitees = []
    for phone in ("+79001110001", "+79001110002"):
        assert (
            await api.post("/referrals/claim-phone", json=_claim_body(token, phone))
        ).status_code == 200
        invitees.append(await _user(sm, phone, "Гостья"))

    responses = await asyncio.gather(
        *(api.post("/referrals/confirm", headers=_auth(uid)) for uid in invitees)
    )
    assert [r.status_code for r in responses] == [200, 200]  # обеим отвечено одинаково

    rows = await _referrals(sm)
    assert sorted(r.status.value for r in rows) == sorted(
        (ReferralStatus.CREDITED.value, ReferralStatus.VOID_CAP_EXCEEDED.value)
    )
    assert await _balance(sm, referrer) == 7  # одно начисление, а не два


async def test_expired_claim_is_not_confirmable(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    referrer, invitee, _ = await _invited(api, sm)
    async with sm() as s, s.begin():
        await s.execute(
            update(ReferralPhoneClaim).values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    assert (await api.get("/referrals/pending", headers=_auth(invitee))).json() is None
    await api.post("/referrals/confirm", headers=_auth(invitee))
    assert await _referrals(sm) == []
    assert await _balance(sm, referrer) == 0


# ---- ТРИ ИНВАРИАНТА ОТКАЗА (§1 спеки) --------------------------------------------------------


async def test_decline_physically_deletes_claim_and_creates_no_referral(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """ИНВАРИАНТ 1. «Это не я» удаляет строку ФИЗИЧЕСКИ, а не ставит ей статус.

    Мягкий флаг при проверке читается как фиктивная реализация права субъекта. И записи
    `Referral` при отказе не создаётся ВОВСЕ — даже со статусом «отказано»: она сохранила бы
    ровно ту связь «этот номер приглашал вот этот человек», против которой он и возразил, а
    удаление заявки поверх неё было бы декорацией.
    """
    referrer, invitee, _ = await _invited(api, sm)
    assert len(await _claims(sm)) == 1

    r = await api.post("/referrals/decline", headers=_auth(invitee))
    assert r.status_code == 200 and r.json() == {"ok": True}

    assert await _claims(sm) == []  # строки нет — ни со статусом VOID, ни с каким-либо ещё
    assert await _referrals(sm) == []  # и записи об исходе тоже нет
    assert await _balance(sm, referrer) == 0
    assert (await api.get("/referrals/pending", headers=_auth(invitee))).json() is None

    # Повторный отказ — тихий no-op, а не 404 и не 500.
    assert (await api.post("/referrals/decline", headers=_auth(invitee))).status_code == 200


async def test_decline_removes_the_hmac_from_the_token_quota_set(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """ИНВАРИАНТ 1, вторая половина: след уходит ОТОВСЮДУ, а не только из таблицы.

    Тот же `phone_hmac` лежит в множестве суточной квоты по токену (TTL двое суток), и пока его
    оттуда не вычёркивали, связь «номер ↔ ссылка» после «Это не я» оставалась восстановимой ещё
    двое суток — при инварианте, заявленном абсолютно.
    """
    _, invitee, token = await _invited(api, sm)
    digest = referral_service.phone_hmac(get_settings(), INVITEE_PHONE) or ""
    key = ratelimit._referral_token_phones_key(token)
    client: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        assert await client.sismember(key, digest)  # заявка оставила след и в Valkey
        await api.post("/referrals/decline", headers=_auth(invitee))
        assert not await client.sismember(key, digest)
    finally:
        await client.aclose()


async def test_decline_then_confirm_credits_nothing(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Отказ — надёжная блокировка, а не гонка: после него подтвердить уже нечего."""
    referrer, invitee, _ = await _invited(api, sm)
    await api.post("/referrals/decline", headers=_auth(invitee))
    await api.post("/referrals/confirm", headers=_auth(invitee))
    assert await _referrals(sm) == []
    assert await _balance(sm, referrer) == 0


async def test_silence_is_never_converted_into_a_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """ИНВАРИАНТ 2. Молчание НЕ конвертируется в начисление.

    Закрыла шторку, вышла из приложения, не нажала ничего — по умолчанию не происходит НИЧЕГО.
    Воркер ретеншна, единственный, кто трогает заявки по расписанию, умеет только удалять: он не
    создаёт ни строки `Referral`, ни строки журнала. Отказ обязан быть блокировкой, а не гонкой
    с фоновой задачей.
    """
    referrer, invitee, _ = await _invited(api, sm)
    async with sm() as s, s.begin():  # окно вышло, человек так и не ответил
        await s.execute(
            update(ReferralPhoneClaim).values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )

    purged = await purge_referral_claims(sm)

    assert purged == 1
    assert await _claims(sm) == []  # заявка снесена физически
    assert await _referrals(sm) == []  # исход не появился
    assert await _balance(sm, referrer) == 0  # и баллов не появилось
    assert (await api.get("/referrals/pending", headers=_auth(invitee))).json() is None


async def test_retention_keeps_live_claims_and_survives_a_credited_outcome(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Живую заявку воркер не трогает, а потреблённую уносит вместе с окном — исход при этом
    переживает удаление (FK `claim_id` на SET NULL), иначе чистка хэшей стирала бы историю."""
    _, invitee, _ = await _invited(api, sm)
    assert await purge_referral_claims(sm) == 0  # окно ещё не вышло
    await api.post("/referrals/confirm", headers=_auth(invitee))
    async with sm() as s, s.begin():
        await s.execute(
            update(ReferralPhoneClaim).values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )
    assert await purge_referral_claims(sm) == 1
    rows = await _referrals(sm)
    assert len(rows) == 1 and rows[0].status is ReferralStatus.CREDITED
    assert rows[0].claim_id is None


async def test_me_never_reveals_declines_or_invited_count(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """ИНВАРИАНТ 3. Пригласившей не показывают, что по конкретному приглашению был отказ.

    Иначе реакция человека становится известна третьему лицу, а это уже отдельная цель обработки.
    Отдаём только агрегат подтверждённых: `invited_count` в ответе нет и быть не должно — по
    разнице «перешло минус подтвердило» отказ вычисляется вычитанием.
    """
    referrer = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, referrer)

    # Одна подтвердила, вторая отказалась.
    await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110001"))
    yes = await _user(sm, "+79001110001", "Да")
    await api.post("/referrals/confirm", headers=_auth(yes))
    await api.post("/referrals/claim-phone", json=_claim_body(token, "+79001110002"))
    no = await _user(sm, "+79001110002", "Нет")
    await api.post("/referrals/decline", headers=_auth(no))

    body = (await api.get("/referrals/me", headers=_auth(referrer))).json()
    assert set(body) == {"token", "link", "credited_count", "points_earned"}
    assert "invited_count" not in body
    assert body["credited_count"] == 1  # отказавшаяся не видна вообще никак
    assert body["points_earned"] == 7


# ---- ПД: сырой номер не всплывает ------------------------------------------------------------


async def test_raw_phone_never_reaches_the_logs(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], caplog: pytest.LogCaptureFixture
) -> None:
    """Номер не должен всплыть ни на успешном пути, ни в отказе, ни в тексте ошибки валидации."""
    uid = await _user(sm, "+79000000001", "Аня")
    token = await _token(api, uid)
    digest = referral_service.phone_hmac(get_settings(), INVITEE_PHONE) or ""

    with caplog.at_level(logging.DEBUG):
        await api.post("/referrals/claim-phone", json=_claim_body(token))
        await api.post("/referrals/claim-phone", json=_claim_body("nope"))
        await api.post("/referrals/claim-phone", json=_claim_body(token, hp="spam"))
        bad = await api.post("/referrals/claim-phone", json=_claim_body(token, "x" * 40))

    assert bad.status_code == 422  # длина — формат, а не существование номера
    assert INVITEE_PHONE not in bad.text and "x" * 40 not in bad.text
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for form in (INVITEE_PHONE, "89001112233", "9001112233"):
        assert form not in logged
    # Зато обрубок хэша в логе есть — по нему строки одного запроса связываются между собой.
    assert digest[:8] in logged
    assert digest not in logged  # но не весь дайджест


async def test_confirm_and_decline_require_auth(api: httpx.AsyncClient) -> None:
    assert (await api.post("/referrals/confirm")).status_code == 401
    assert (await api.post("/referrals/decline")).status_code == 401
    assert (await api.get("/referrals/pending")).status_code == 401
