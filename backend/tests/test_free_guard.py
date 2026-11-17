"""Предохранитель бесплатных, примерки по номеру и стоп-правило (SPEC-2, шаг 8; D6, D8, F4).

Держит: общий потолок кредитов fashn на всех бесплатных за московские сутки и сигнал владельцу один
раз; выключатель ставит паузу сразу; на паузе бесплатная не получает примерку и «На мне», а
платная получает; перерегистрация тем же номером не возвращает примерки; стоп-правило считает
вчерашний расход только на бесплатных активных.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod, StylistMessage
from app.models.user import User
from app.services import free_grants, free_guard, tg_bot_service, tryon_saved
from app.services.stylist import on_me

SM = async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def r() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    day = free_guard.msk_day()
    keys = [free_guard._key(day), free_guard._notified_key(day)]
    await client.delete(*keys)
    yield client
    await client.delete(*keys)
    await client.aclose()


@pytest.fixture
def ops(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    async def notify(_s: object, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(tg_bot_service, "notify_ops", notify)
    return sent


async def _user(sm: SM, phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", size_top="APPAREL_44", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _pro(sm: SM, uid: int) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="pro",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="payment",
            )
        )


async def test_daily_cap_pauses_and_tells_the_owner_once(r: Redis, ops: list[str]) -> None:
    s = get_settings()
    assert not await free_guard.paused(r, s)
    await free_guard.add(r, s, free_guard.CAP_CREDITS_PER_DAY - 10)
    assert not await free_guard.paused(r, s) and ops == []
    await free_guard.add(r, s, 12)  # пересекли потолок
    assert await free_guard.paused(r, s)
    await free_guard.add(r, s, 5)  # дальше сигнала нет: один раз в сутки
    assert len(ops) == 1 and "на паузе" in ops[0]
    assert free_guard.resumes_at() == free_guard.msk_day() + timedelta(days=1)


async def test_switch_pauses_without_spend(r: Redis, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "free_fashn_enabled", False)
    assert await free_guard.paused(r, get_settings())


def test_free_spend_rule() -> None:
    assert free_guard.is_free_spend("free", "budget")
    assert free_guard.is_free_spend(None, "free")  # образ недели без бюджета
    assert not free_guard.is_free_spend("basic", "budget")
    assert not free_guard.is_free_spend(None, "d55")  # пакет примерок оплачен
    # Вход, видео входа и пэкшоты выключателем не управляются — потолок не выбирают.
    for part in ("onboarding", "video", "packshot"):
        assert not free_guard.is_free_spend(None, "free", part)


async def test_paused_free_gets_nothing_paid_still_does(sm: SM, r: Redis, ops: list[str]) -> None:
    del ops
    free_id = await _user(sm, "+79990800001", tryon_model_key="tryon-model/x.jpg")
    paid_id = await _user(sm, "+79990800002", tryon_model_key="tryon-model/y.jpg")
    await _pro(sm, paid_id)
    s = get_settings()
    await free_guard.add(r, s, free_guard.CAP_CREDITS_PER_DAY)
    now = datetime.now(UTC)
    async with sm() as session:
        free_user = await session.get(User, free_id)
        paid_user = await session.get(User, paid_id)
        assert free_user is not None and paid_user is not None
        assert await tryon_saved._budget_ctx(session, r, sm, free_user, "tryon", 2, now) is None
        assert await tryon_saved._budget_ctx(session, r, sm, paid_user, "tryon", 2, now) is not None
        with pytest.raises(AppError) as err:
            await on_me._funding(session, r, s, free_user, 3, now)
        assert err.value.status_code == 402
        assert err.value.details["next_at"] == free_guard.resumes_at(now).isoformat()


async def test_features_say_paused(
    api: httpx.AsyncClient, sm: SM, r: Redis, ops: list[str]
) -> None:
    del ops
    uid = await _user(sm, "+79990800003")
    headers = {"Authorization": f"Bearer {create_access_token(uid)}"}
    assert (await api.get("/me/entitlements", headers=headers)).json()["free_paused"] is False
    await free_guard.add(r, get_settings(), free_guard.CAP_CREDITS_PER_DAY)
    assert (await api.get("/me/entitlements", headers=headers)).json()["free_paused"] is True


async def test_tryons_follow_the_phone_through_re_registration(
    api: httpx.AsyncClient, sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "phone_hash_salt", "salt-for-phone-tryons")
    phone = "+79990800004"
    first = datetime.now(UTC) - timedelta(days=10)
    old = await _user(sm, phone, created_at=first)
    async with sm() as session, session.begin():
        # Две примерки по 2 кредита на старом аккаунте.
        await free_grants.add_tryon_spent(
            session, s, phone=phone, fallback_anchor=first, credits=4, now=datetime.now(UTC)
        )
        user = await session.get(User, old)
        assert user is not None
        user.phone = f"deleted:{old}"  # удаление аккаунта псевдонимизирует номер
    new = await _user(sm, phone)
    body = (
        await api.get(
            "/me/entitlements", headers={"Authorization": f"Bearer {create_access_token(new)}"}
        )
    ).json()
    assert body["tryon_left"] == 0
    # Окно номера от первой регистрации, а не от новой.
    assert datetime.fromisoformat(body["tryon_next_at"]) == first + timedelta(days=30)
    async with sm() as session:
        user = await session.get(User, new)
        assert user is not None
        now = datetime.now(UTC)
        assert await tryon_saved._budget_ctx(session, r, sm, user, "tryon", 2, now) is None
    # Возврат при сбое вычитает из окна номера.
    async with sm() as session, session.begin():
        await free_grants.add_tryon_spent(
            session, s, phone=phone, fallback_anchor=first, credits=-2, now=datetime.now(UTC)
        )
    async with sm() as session:
        assert (
            await free_grants.tryon_window(
                session, s, phone=phone, fallback_anchor=first, now=datetime.now(UTC)
            )
        )[1] == 2


async def test_stop_rule_counts_only_free_actives(sm: SM) -> None:
    s = get_settings()
    day = free_guard.msk_day() - timedelta(days=1)
    at = datetime.combine(day, datetime.min.time(), tzinfo=free_guard.MSK) + timedelta(hours=12)
    free_id = await _user(sm, "+79990800005")
    paid_id = await _user(sm, "+79990800006")
    async with sm() as session, session.begin():
        session.add(
            AccessPeriod(
                user_id=paid_id,
                plan="basic",
                starts_at=at - timedelta(days=3),
                ends_at=at + timedelta(days=27),
                source="payment",
            )
        )
        for uid in (free_id, paid_id):
            session.add(
                StylistMessage(
                    user_id=uid,
                    author_kind="user",
                    kind="text",
                    text="?",
                    status="done",
                    created_at=at,
                )
            )
            session.add(
                FeatureUsage(
                    feature="tryon_look",
                    user_id=uid,
                    calls=1,
                    credits=5,
                    provider="fashn",
                    part="look",
                    plan="free" if uid == free_id else "basic",
                    funding="free" if uid == free_id else "budget",
                    created_at=at,
                )
            )
    async with sm() as session:
        spend = await free_guard.day_spend(session, s, 100.0, day)
    assert (spend.credits, spend.actives) == (5, 1)
    assert spend.rub > 0
    many = free_guard.DaySpend(day, 100, 50.0, 2)
    assert free_guard.stop_text(many) is not None and "FREE_FASHN_ENABLED" in (
        free_guard.stop_text(many) or ""
    )
    assert free_guard.stop_text(free_guard.DaySpend(day, 1, 5.0, 2)) is None
    assert free_guard.stop_text(free_guard.DaySpend(day, 0, 0.0, 0)) is None


async def test_city_hop_back_does_not_reopen_an_earlier_week(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Воскресенье: Владивосток уже в W48, Калининград ещё в W47. Образ за W48, потом снова W47:
    прошлая неделя закрыта и маркер не затирает (security 17.11, H-1)."""
    s = get_settings()
    monkeypatch.setattr(s, "phone_hash_salt", "salt-for-week-hop")
    phone = "+79990800010"
    async with sm() as session, session.begin():
        await free_grants.bump_week_look(session, s, phone=phone, week="2026-W47", day="2026-11-22")
        await free_grants.bump_week_look(session, s, phone=phone, week="2026-W48", day="2026-11-23")
    async with sm() as session, session.begin():
        used, _ = await free_grants.week_look(session, s, phone=phone, week="2026-W47")
        assert used >= 99
        await free_grants.bump_week_look(session, s, phone=phone, week="2026-W47", day="2026-11-22")
        assert not await free_grants.grant_week_bonus(session, s, phone=phone, week="2026-W47")
    async with sm() as session:
        assert await free_grants.week_look(session, s, phone=phone, week="2026-W48") == (1, 0)
