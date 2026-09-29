"""D-166: промокоды для листовок — один код на многих, каждому один раз.

Что проверяется и почему (гейты PM/BA/security 29.09):
  · баланс остаётся Σ журнала, одна строка PROMO на человека и кампанию;
  · все отказы — тот же 400, что у несуществующего кода, и каждый +1 к счётчику неудач;
  · гонки: последнее погашение кода, один человек параллельно, одноразовый и кампания у одного
    человека (дедлока нет, пожизненный лимит держится);
  · суточные бюджеты раздельны: погашения листовки не закрывают одноразовые коды (H-1);
  · ожидание лока — 503 promo_busy, а не отказ;
  · полный код не лежит открыто и не попадает в логи/аудит/аналитику; показ в CRM — с аудитом;
  · CRM — только супер-админ, код задать нельзя.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import redis as redis_sync
from cryptography.exceptions import InvalidTag
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_admin_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import AdminAuditAction, PointsTxType
from app.models.points_transaction import PointsTransaction
from app.models.promo_campaign import PromoCampaign, PromoCampaignRedemption
from app.models.user import User
from app.services import points_service, promo_campaign_service, promo_service
from tests.test_promo_codes import _INVALID, _KEY, _auth, _ledger, _mint, _redeem, _super, _user

SM = async_sessionmaker[AsyncSession]
_phones = itertools.count(1)
_BUSY = {
    "error": "promo_busy",
    "message": "Сейчас много желающих. Попробуй ещё раз через минуту.",
    "status_code": 503,
}


@pytest.fixture(autouse=True)
def campaign_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "promo_enabled", True)
    monkeypatch.setattr(s, "promo_code_hmac_key", _KEY)
    monkeypatch.setattr(s, "promo_code_max_points", 20)
    monkeypatch.setattr(s, "promo_code_ttl_days", 30)
    monkeypatch.setattr(s, "promo_min_account_age_hours", 1)
    monkeypatch.setattr(s, "promo_campaign_min_account_age_hours", 0)
    monkeypatch.setattr(s, "promo_user_lifetime_max_points", 100)
    monkeypatch.setattr(s, "promo_daily_emission_max_points", 100)
    monkeypatch.setattr(s, "promo_campaign_daily_emission_max_points", 500)
    # Окна попыток проверены в test_promo_codes; здесь гасят много раз подряд.
    monkeypatch.setattr(s, "promo_attempts_user_per_hour", 1000)
    monkeypatch.setattr(s, "promo_attempts_user_per_day", 1000)
    monkeypatch.setattr(s, "promo_attempts_subnet_per_hour", 1000)
    monkeypatch.setattr(s, "promo_fail_block_threshold", 1000)
    monkeypatch.setattr(s, "promo_fail_block_hours", 24)


def _phone() -> str:
    return f"+7977{next(_phones):07d}"


async def _person(sm: SM, **kw: object) -> int:
    return await _user(sm, _phone(), **kw)  # type: ignore[arg-type]


async def _campaign(
    sm: SM,
    *,
    points: int = 10,
    max_redemptions: int = 100,
    daily: int = 30,
    label: str = "Листовки, тест",
) -> tuple[int, str]:
    creator = await _person(sm, moderator=True)
    created = await promo_campaign_service.create(
        sm,
        get_settings(),
        label=label,
        points=points,
        expires_in_days=90,
        max_redemptions=max_redemptions,
        daily_max_redemptions=daily,
        moderator_id=creator,
        moderator_ip="127.0.0.1",
    )
    return created.campaign.id, created.display


def _fails(uid: int) -> int:
    client = redis_sync.from_url(get_settings().redis_url)
    try:
        raw = client.get(f"rl:promo:fail:{uid}")
    finally:
        client.close()
    return int(raw) if raw else 0


async def _campaign_row(sm: SM, cid: int) -> PromoCampaign:
    async with sm() as s:
        c = await s.get(PromoCampaign, cid)
        assert c is not None
        return c


# ---- погашение -------------------------------------------------------------------------------


async def test_new_account_redeems_once_and_ledger_is_the_balance(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Главный сценарий листовки: аккаунт только что заведён, код введён сразу."""
    cid, code = await _campaign(sm, points=15)
    uid = await _person(sm, age=timedelta(seconds=5))
    r = await _redeem(api, uid, code)
    assert r.status_code == 200, r.text
    assert r.json() == {"points": 15, "balance": 15}
    rows = await _ledger(sm, uid)
    assert [(t.type, t.amount, t.idempotency_key) for t in rows] == [
        (PointsTxType.PROMO, 15, f"promo_campaign:{cid}:{uid}")
    ]
    async with sm() as s:
        assert await points_service.get_balance(s, uid) == 15
        red = list(await s.scalars(select(PromoCampaignRedemption)))
        ev = await s.scalar(
            select(AnalyticsEvent).where(AnalyticsEvent.event_type == "promo_campaign_redeemed")
        )
    assert [(x.campaign_id, x.user_id, x.points) for x in red] == [(cid, uid, 15)]
    assert (await _campaign_row(sm, cid)).redemptions_count == 1
    assert ev is not None and ev.props == {"points": 15, "campaign_id": cid}

    # Второй человек — тот же код работает; первый повторно — единый отказ.
    other = await _person(sm)
    assert (await _redeem(api, other, code)).status_code == 200
    again = await _redeem(api, uid, code)
    assert again.status_code == 400 and again.json() == _INVALID
    assert len(await _ledger(sm, uid)) == 1
    assert (await _campaign_row(sm, cid)).redemptions_count == 2


async def test_every_refusal_is_the_unknown_code_answer_and_counts_as_failure(
    api: httpx.AsyncClient, sm: SM
) -> None:
    unknown_uid = await _person(sm)
    unknown = await _redeem(api, unknown_uid, "ZZZZ-ZZZZ-ZZZZ")
    assert unknown.status_code == 400 and unknown.json() == _INVALID

    revoked_id, revoked = await _campaign(sm)
    await promo_campaign_service.revoke(
        sm, campaign_id=revoked_id, moderator_id=1, moderator_ip=None
    )
    expired_id, expired = await _campaign(sm)
    async with sm() as s, s.begin():
        await s.execute(
            update(PromoCampaign)
            .where(PromoCampaign.id == expired_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    _, exhausted = await _campaign(sm, max_redemptions=1, daily=1)
    assert (await _redeem(api, await _person(sm), exhausted)).status_code == 200
    _, twice = await _campaign(sm)
    repeat_uid = await _person(sm)
    assert (await _redeem(api, repeat_uid, twice)).status_code == 200
    _, fresh = await _campaign(sm)

    async with sm() as s, s.begin():
        seed = User(phone=_phone(), is_seed=True, created_at=datetime.now(UTC) - timedelta(days=3))
        gone = User(
            phone=_phone(),
            created_at=datetime.now(UTC) - timedelta(days=3),
            deleted_at=datetime.now(UTC),
        )
        s.add_all([seed, gone])
        await s.flush()
        seed_id, gone_id = seed.id, gone.id
    cases = [
        (await _person(sm), revoked),
        (await _person(sm), expired),
        (await _person(sm), exhausted),
        (repeat_uid, twice),
        (await _person(sm, moderator=True), fresh),
        (seed_id, fresh),
    ]
    for uid, code in cases:
        before = _fails(uid)
        r = await _redeem(api, uid, code)
        assert r.status_code == 400 and r.content == unknown.content, (uid, r.text)
        assert _fails(uid) == before + 1
    # удалённая учётка до ручки не доходит (401 на токене), сервис отвечает тем же отказом
    with pytest.raises(promo_service.PromoInvalid):
        await promo_service.redeem(sm, get_settings(), user_id=gone_id, raw_code=fresh)


async def test_last_redemption_race_gives_exactly_the_cap(sm: SM) -> None:
    cid, code = await _campaign(sm, max_redemptions=4, daily=4)
    users = [await _person(sm) for _ in range(5)]
    results = await asyncio.gather(
        *(promo_service.redeem(sm, get_settings(), user_id=u, raw_code=code) for u in users),
        return_exceptions=True,
    )
    ok = [r for r in results if isinstance(r, promo_service.Redeemed)]
    assert len(ok) == 4
    assert all(isinstance(r, promo_service.PromoInvalid) for r in results if r not in ok)
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(PointsTransaction)
            .where(PointsTransaction.type == PointsTxType.PROMO)
        )
    assert n == 4
    assert (await _campaign_row(sm, cid)).redemptions_count == 4


async def test_one_person_in_parallel_gets_one_row(sm: SM) -> None:
    cid, code = await _campaign(sm)
    uid = await _person(sm)
    results = await asyncio.gather(
        *(promo_service.redeem(sm, get_settings(), user_id=uid, raw_code=code) for _ in range(10)),
        return_exceptions=True,
    )
    assert sum(isinstance(r, promo_service.Redeemed) for r in results) == 1
    assert sum(isinstance(r, promo_service.PromoInvalid) for r in results) == 9
    assert len(await _ledger(sm, uid)) == 1
    assert (await _campaign_row(sm, cid)).redemptions_count == 1


async def test_single_code_and_campaign_in_parallel_no_deadlock_lifetime_holds(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Разный порядок локов у двух путей: строка кода → user и user → строка кампании. Встречного
    ожидания нет — оба доходят до решения, и пожизненный лимит считается под user-локом."""
    monkeypatch.setattr(get_settings(), "promo_user_lifetime_max_points", 30)
    for _ in range(5):
        uid = await _person(sm)
        _, single = await _mint(sm, 20)
        _, leaflet = await _campaign(sm, points=20)
        results = await asyncio.wait_for(
            asyncio.gather(
                promo_service.redeem(sm, get_settings(), user_id=uid, raw_code=single),
                promo_service.redeem(sm, get_settings(), user_id=uid, raw_code=leaflet),
                return_exceptions=True,
            ),
            timeout=10,
        )
        assert sum(isinstance(r, promo_service.Redeemed) for r in results) == 1, results
        assert sum(isinstance(r, promo_service.PromoInvalid) for r in results) == 1, results
        async with sm() as s:
            assert await points_service.get_balance(s, uid) == 20


async def test_leaflet_emission_does_not_close_single_codes(api: httpx.AsyncClient, sm: SM) -> None:
    """Security H-1: суточный потолок одноразовых (100) считает только одноразовые."""
    _, leaflet = await _campaign(sm, points=20)
    for _ in range(6):
        assert (await _redeem(api, await _person(sm), leaflet)).status_code == 200
    _, single = await _mint(sm, 10)
    assert (await _redeem(api, await _person(sm), single)).status_code == 200
    async with sm() as s:
        assert await promo_service.today_emitted(s) == 10
        assert await promo_campaign_service.today_emitted(s) == 120


async def test_campaign_daily_budget_across_campaigns(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "promo_campaign_daily_emission_max_points", 25)
    _, a = await _campaign(sm, points=10)
    _, b = await _campaign(sm, points=10)
    assert (await _redeem(api, await _person(sm), a)).status_code == 200
    assert (await _redeem(api, await _person(sm), b)).status_code == 200
    r = await _redeem(api, await _person(sm), a)
    assert r.status_code == 400 and r.json() == _INVALID
    # одноразовые живут своим бюджетом
    _, single = await _mint(sm, 10)
    assert (await _redeem(api, await _person(sm), single)).status_code == 200


async def test_campaign_daily_budget_holds_under_race(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "promo_campaign_daily_emission_max_points", 20)
    codes = [(await _campaign(sm, points=10))[1] for _ in range(5)]
    users = [await _person(sm) for _ in range(5)]
    results = await asyncio.gather(
        *(
            promo_service.redeem(sm, get_settings(), user_id=u, raw_code=c)
            for u, c in zip(users, codes, strict=True)
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(r, promo_service.Redeemed) for r in results) == 2
    async with sm() as s:
        assert await promo_campaign_service.today_emitted(s) == 20


async def test_per_code_daily_cap_resets_at_moscow_midnight(api: httpx.AsyncClient, sm: SM) -> None:
    cid, code = await _campaign(sm, daily=2)
    for _ in range(2):
        assert (await _redeem(api, await _person(sm), code)).status_code == 200
    late = await _person(sm)
    r = await _redeem(api, late, code)
    assert r.status_code == 400 and r.json() == _INVALID
    # вчерашние погашения (по Москве) в сегодняшний потолок кода не входят
    async with sm() as s, s.begin():
        await s.execute(
            update(PromoCampaignRedemption)
            .where(PromoCampaignRedemption.campaign_id == cid)
            .values(created_at=datetime.now(UTC) - timedelta(days=1, hours=1))
        )
    assert (await _redeem(api, late, code)).status_code == 200


async def test_min_account_age_is_its_own_setting(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, code = await _campaign(sm)
    young = await _person(sm, age=timedelta(minutes=10))
    monkeypatch.setattr(get_settings(), "promo_campaign_min_account_age_hours", 1)
    r = await _redeem(api, young, code)
    assert r.status_code == 400 and r.json() == _INVALID
    monkeypatch.setattr(get_settings(), "promo_campaign_min_account_age_hours", 0)
    assert (await _redeem(api, young, code)).status_code == 200


async def test_lifetime_cap_is_shared_with_single_codes(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "promo_user_lifetime_max_points", 30)
    uid = await _person(sm)
    _, single = await _mint(sm, 20)
    assert (await _redeem(api, uid, single)).status_code == 200
    _, leaflet = await _campaign(sm, points=15)
    r = await _redeem(api, uid, leaflet)
    assert r.status_code == 400 and r.json() == _INVALID
    _, small = await _campaign(sm, points=10)
    assert (await _redeem(api, uid, small)).status_code == 200


async def test_lock_wait_is_busy_not_a_failure(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        promo_campaign_service, "_LOCK_TIMEOUT_SQL", text("SET LOCAL lock_timeout = '200ms'")
    )
    cid, code = await _campaign(sm)
    uid = await _person(sm)
    async with sm() as holder, holder.begin():
        await holder.execute(select(PromoCampaign).where(PromoCampaign.id == cid).with_for_update())
        r = await _redeem(api, uid, code)
    assert r.status_code == 503 and r.json() == _BUSY
    assert _fails(uid) == 0
    assert await _ledger(sm, uid) == []
    assert (await _redeem(api, uid, code)).status_code == 200


async def test_revoke_waits_for_the_row_and_redeem_sees_it(sm: SM) -> None:
    """Отзыв берёт ту же строку FOR UPDATE: погашение после него — отказ, прошлые остаются."""
    cid, code = await _campaign(sm)
    first = await _person(sm)
    await promo_service.redeem(sm, get_settings(), user_id=first, raw_code=code)
    await promo_campaign_service.revoke(sm, campaign_id=cid, moderator_id=1, moderator_ip=None)
    with pytest.raises(promo_service.PromoInvalid):
        await promo_service.redeem(sm, get_settings(), user_id=await _person(sm), raw_code=code)
    assert len(await _ledger(sm, first)) == 1


# ---- выпуск и хранение -----------------------------------------------------------------------


async def test_generated_code_skips_hashes_taken_in_either_table(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BA 29.09: уникальность хеша при выпуске — по обеим таблицам, в обе стороны."""
    _, single = await _mint(sm, 5)
    taken = single.replace("-", "")
    fresh = "23456789ABCD" if taken != "23456789ABCD" else "BCDEFGHJKMNP"
    seq = iter([taken, fresh])
    monkeypatch.setattr(promo_campaign_service, "generate_code", lambda: next(seq))
    _, code = await _campaign(sm)
    assert code.replace("-", "") == fresh

    other = "CDEFGHJKMNPQ"
    seq2 = iter([fresh, other])
    monkeypatch.setattr(promo_service, "generate_code", lambda: next(seq2))
    _, single2 = await _mint(sm, 5)
    assert single2.replace("-", "") == other


def test_code_cipher_roundtrip_is_randomised_and_keyed() -> None:
    s = get_settings()
    a = promo_campaign_service.encrypt_code(s, "ABCDEFGHJKMN")
    b = promo_campaign_service.encrypt_code(s, "ABCDEFGHJKMN")
    assert a != b, "случайный nonce"
    assert promo_campaign_service.decrypt_code(s, a) == "ABCDEFGHJKMN"
    assert "ABCDEFGHJKMN" not in a
    other = s.model_copy(update={"promo_code_hmac_key": "another-key-0123456789abcdefghij"})
    with pytest.raises(InvalidTag):
        promo_campaign_service.decrypt_code(other, a)


async def test_code_not_stored_open_or_logged(
    api: httpx.AsyncClient,
    sm: SM,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    _, h = await _super(sm, monkeypatch)
    r = await api.post(
        "/admin/promo-campaigns",
        json={"label": "Листовки у кофейни", "points": 5, "max_redemptions": 10},
        headers=h,
    )
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    normalized = code.replace("-", "")
    uid = await _person(sm)
    assert (await _redeem(api, uid, code)).status_code == 200
    assert (await _redeem(api, uid, code)).status_code == 400
    reveal = await api.post(f"/admin/promo-campaigns/{r.json()['id']}/reveal-code", headers=h)
    assert reveal.json() == {"code": code}
    async with sm() as s:
        dump = []
        for table in (
            "promo_campaigns",
            "promo_campaign_redemptions",
            "admin_audit_log",
            "analytics_events",
            "points_transactions",
        ):
            dump.append(repr((await s.execute(text(f"SELECT * FROM {table}"))).all()))  # noqa: S608
    blob = "\n".join(dump)
    assert normalized not in blob and code not in blob
    assert normalized not in caplog.text and code not in caplog.text


# ---- CRM -------------------------------------------------------------------------------------


_ENDPOINTS = [
    ("post", "/admin/promo-campaigns"),
    ("get", "/admin/promo-campaigns"),
    ("post", "/admin/promo-campaigns/1/reveal-code"),
    ("post", "/admin/promo-campaigns/1/revoke"),
    ("get", "/admin/promo-campaigns/1/redemptions"),
]


async def test_admin_endpoints_superadmin_only(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _super(sm, monkeypatch)
    mod = await _person(sm, moderator=True)
    moderator = {"Authorization": f"Bearer {create_admin_access_token(mod)}"}
    plain = _auth(await _person(sm))
    body = {"label": "x", "points": 5, "max_redemptions": 10}
    for method, path in _ENDPOINTS:
        kw = {"json": body} if method == "post" and path.endswith("campaigns") else {}
        assert (await api.request(method.upper(), path, **kw)).status_code == 401, path
        for hdr in (moderator, plain):
            r = await api.request(method.upper(), path, headers=hdr, **kw)
            assert r.status_code == 403, (path, r.status_code)


@pytest.mark.parametrize(
    "patch",
    [
        {"code": "ABCD-EFGH-JKMN"},  # код не задаётся (M-3)
        {"redemptions_count": 5},
        {"points": 21},
        {"points": 0},
        {"expires_in_days": 366},
        {"expires_in_days": 0},
        {"max_redemptions": 1001},
        {"max_redemptions": 0},
        {"daily_max_redemptions": 11},  # больше потолка кода
        {"label": ""},
        {"label": "   "},
        {"label": "Л" * 81},
    ],
)
async def test_create_validation(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, patch: dict[str, object]
) -> None:
    _, h = await _super(sm, monkeypatch)
    body: dict[str, object] = {"label": "Листовки", "points": 5, "max_redemptions": 10}
    body.update(patch)
    r = await api.post("/admin/promo-campaigns", json=body, headers=h)
    assert r.status_code == 422, (patch, r.text)
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(PromoCampaign)) == 0


async def test_admin_create_list_reveal_revoke_redemptions_audit(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid, h = await _super(sm, monkeypatch)
    r = await api.post(
        "/admin/promo-campaigns",
        json={
            "label": "  Листовки Казань, октябрь  ",
            "points": 12,
            "expires_in_days": 120,
            "max_redemptions": 50,
            "daily_max_redemptions": 20,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert r.headers["Cache-Control"] == "no-store"
    created = r.json()
    code = created["code"]
    assert len(code) == 14 and code.count("-") == 2
    assert all(ch in promo_service.ALPHABET for ch in code.replace("-", ""))
    assert created["label"] == "Листовки Казань, октябрь"
    assert (created["points"], created["max_redemptions"], created["daily_max_redemptions"]) == (
        12,
        50,
        20,
    )
    exp = datetime.fromisoformat(created["expires_at"])
    assert timedelta(days=119, hours=23) < exp - datetime.now(UTC) <= timedelta(days=120)
    # по умолчанию: 90 дней и 30 в сутки
    d = await api.post(
        "/admin/promo-campaigns",
        json={"label": "По умолчанию", "points": 3, "max_redemptions": 40},
        headers=h,
    )
    default = d.json()
    assert default["daily_max_redemptions"] == 30
    exp2 = datetime.fromisoformat(default["expires_at"])
    assert timedelta(days=89, hours=23) < exp2 - datetime.now(UTC) <= timedelta(days=90)

    masha = await _user(sm, _phone(), name="Маша")
    olya = await _user(sm, _phone(), name="Оля")
    for uid in (masha, olya):
        assert (await _redeem(api, uid, code)).status_code == 200

    lst = await api.get("/admin/promo-campaigns", headers=h)
    assert lst.status_code == 200
    assert code not in lst.text and code.replace("-", "") not in lst.text
    body = lst.json()
    assert body["total"] == 2 and body["daily_cap"] == 500 and body["enabled"] is True
    assert body["today_emitted"] == 24
    row = next(i for i in body["items"] if i["id"] == created["id"])
    assert row == {
        "id": created["id"],
        "label": "Листовки Казань, октябрь",
        "last4": created["last4"],
        "points": 12,
        "status": "active",
        "created_at": row["created_at"],
        "created_by_name": "Владелец",
        "expires_at": row["expires_at"],
        "max_redemptions": 50,
        "daily_max_redemptions": 20,
        "redemptions_count": 2,
        "today_redemptions": 2,
        "emitted_points": 24,
        "revoked_at": None,
    }

    red = await api.get(f"/admin/promo-campaigns/{created['id']}/redemptions", headers=h)
    assert red.status_code == 200
    assert red.json()["total"] == 2
    assert {(i["user_id"], i["user_name"], i["points"]) for i in red.json()["items"]} == {
        (masha, "Маша", 12),
        (olya, "Оля", 12),
    }

    rv = await api.post(f"/admin/promo-campaigns/{created['id']}/reveal-code", headers=h)
    assert rv.status_code == 200 and rv.json() == {"code": code}
    assert rv.headers["Cache-Control"] == "no-store"

    rk = await api.post(f"/admin/promo-campaigns/{created['id']}/revoke", headers=h)
    assert rk.status_code == 200 and rk.json()["status"] == "revoked" and rk.json()["revoked_at"]
    assert rk.json()["redemptions_count"] == 2, "прошлые погашения остаются"
    again = await api.post(f"/admin/promo-campaigns/{created['id']}/revoke", headers=h)
    assert again.status_code == 200
    late = await _redeem(api, await _person(sm), code)
    assert late.status_code == 400 and late.json() == _INVALID

    for method, suffix in (("POST", "reveal-code"), ("POST", "revoke"), ("GET", "redemptions")):
        nf = await api.request(method, f"/admin/promo-campaigns/999999/{suffix}", headers=h)
        assert nf.status_code == 404, suffix

    revoked = (await api.get("/admin/promo-campaigns?status=revoked", headers=h)).json()
    assert [i["id"] for i in revoked["items"]] == [created["id"]]
    active = (await api.get("/admin/promo-campaigns?status=active", headers=h)).json()
    assert [i["id"] for i in active["items"]] == [default["id"]]
    assert (await api.get("/admin/promo-campaigns?status=bogus", headers=h)).status_code == 422

    async with sm() as s:
        audit = list(await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id)))
    assert [a.action for a in audit] == [
        AdminAuditAction.PROMO_CAMPAIGN_CREATED,
        AdminAuditAction.PROMO_CAMPAIGN_CREATED,
        AdminAuditAction.PROMO_CAMPAIGN_CODE_REVEALED,
        AdminAuditAction.PROMO_CAMPAIGN_REVOKED,
    ]
    assert audit[0].moderator_id == sid and audit[0].amount == 12 and audit[0].moderator_ip
    assert all(a.reason == f"last4={created['last4']}" for a in (audit[0], audit[2], audit[3]))
    assert all("Листовки" not in (a.reason or "") for a in audit), "название не в аудите"


async def test_admin_status_filters_exhausted_and_expired(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, h = await _super(sm, monkeypatch)
    one = (
        await api.post(
            "/admin/promo-campaigns",
            json={"label": "Один", "points": 2, "max_redemptions": 1, "daily_max_redemptions": 1},
            headers=h,
        )
    ).json()
    old = (
        await api.post(
            "/admin/promo-campaigns",
            json={"label": "Старый", "points": 2, "max_redemptions": 5},
            headers=h,
        )
    ).json()
    assert (await _redeem(api, await _person(sm), one["code"])).status_code == 200
    async with sm() as s, s.begin():
        await s.execute(
            update(PromoCampaign)
            .where(PromoCampaign.id == old["id"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    ex = (await api.get("/admin/promo-campaigns?status=exhausted", headers=h)).json()
    assert [(i["id"], i["status"]) for i in ex["items"]] == [(one["id"], "exhausted")]
    exp = (await api.get("/admin/promo-campaigns?status=expired", headers=h)).json()
    assert [(i["id"], i["status"]) for i in exp["items"]] == [(old["id"], "expired")]
