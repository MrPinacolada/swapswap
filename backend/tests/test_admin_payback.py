"""Вкладка CRM «Окупаемость» (owner 2026-10-02): факт за 30 дней под калькулятор сценария.

Числа подобраны так, чтобы каждое отличалось от соседнего: активная и давно не заходившая,
посевной аккаунт с заходом (в людей не входит), два клика одной сессией и один другой, оплата с
частичным возвратом и отменённая оплата.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.enums import PaymentStatus
from app.models.payment import Payment
from app.models.shop import ShopOutClick
from app.models.user import User
from app.services.quota_hits import msk_today


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    seen_days_ago: int | None,
    seed: bool = False,
    moderator: bool = False,
    created_days_ago: int = 0,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            is_seed=seed,
            is_moderator=moderator,
            last_app_seen_on=(
                msk_today() - timedelta(days=seen_days_ago) if seen_days_ago is not None else None
            ),
        )
        s.add(u)
        await s.flush()
        u.created_at = datetime.now(UTC) - timedelta(days=created_days_ago)
        return u.id


async def test_payback_facts(api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]) -> None:
    mod = await _user(sm, "+79996301001", seen_days_ago=None, moderator=True, created_days_ago=90)
    active = await _user(sm, "+79996301002", seen_days_ago=3)
    await _user(sm, "+79996301003", seen_days_ago=60, created_days_ago=90)
    await _user(sm, "+79996301004", seen_days_ago=1, seed=True)

    async with sm() as s, s.begin():
        s.add_all(
            [
                ShopOutClick(subid="a" * 64),
                ShopOutClick(subid="a" * 64),
                ShopOutClick(subid="b" * 64),
            ]
        )
        for key, rub, status, refunded in (
            ("tryon_10", 249, PaymentStatus.SUCCEEDED, 4900),
            ("tryon_10", 249, PaymentStatus.CANCELED, 0),
            ("look_5", 399, PaymentStatus.SUCCEEDED, 0),
        ):
            s.add(
                Payment(
                    id=str(uuid.uuid4()),
                    user_id=active,
                    product_key=key,
                    amount_rub=rub,
                    credits=10,
                    status=status,
                    channel="app",
                    refunded_kop=refunded,
                )
            )

    r = await api.get(
        "/admin/analytics/payback", headers={"Authorization": f"Bearer {create_access_token(mod)}"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 30
    # Активная за 30 дней одна: давно не заходившая и посевной не считаются, модератор не заходил.
    assert body["mau"] == 1
    # Новые за 30 дней: активная и посевной создан сегодня, но посевной вне людей.
    assert body["new_users"] == 1
    assert body["shop_out_clicks"] == 3
    assert body["shop_click_sessions"] == 2
    assert body["shop_price_median_rub"] is None  # живых товаров в тестовой базе нет
    # Примерки и образы — разные линии: пакеты и кошельки у них свои.
    assert body["tryon_payers"] == 1
    assert body["tryon_payments_rub"] == 200  # 249 − 49 возврата; отменённая не считается
    assert body["look_payers"] == 1
    assert body["look_payments_rub"] == 399
    assert body["looks_rendered"] == 0
    assert body["look_fashn_calls"] == 0
    assert [p["key"] for p in body["tryon_packs"]] == [
        "tryon_1",
        "tryon_10",
        "tryon_30",
        "tryon_50",
    ]
    assert [p["key"] for p in body["look_packs"]] == ["look_1", "look_5", "look_15"]
    assert body["variable_spend_rub"] == round(body["sms_rub"] * 1, 2)

    # Период меняется: за год давно не заходившая (60 дней назад) уже активная.
    r = await api.get(
        "/admin/analytics/payback?days=365",
        headers={"Authorization": f"Bearer {create_access_token(mod)}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["days"] == 365
    assert r.json()["mau"] == 2


async def test_payback_needs_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996301010", seen_days_ago=1)
    r = await api.get(
        "/admin/analytics/payback", headers={"Authorization": f"Bearer {create_access_token(uid)}"}
    )
    assert r.status_code in (401, 403)
