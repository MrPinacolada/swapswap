"""Раздел CRM «Платные функции» (owner 2026-09-26, D-160) и клиентское `client:paywall`.

Данные собраны так, чтобы каждое число отличалось от соседнего: Android / iOS / неизвестная
платформа, упёрлась и купила / упёрлась и не купила / не упёрлась, возврат части денег, старое
событие за пределами 30 дней, а учётка CRM — с оплатой, которой в ответе быть не должно.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from itertools import count

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import CreditWallet, PaymentStatus, TryonCreditType
from app.models.payment import Payment
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.services import analytics

_seq = count(1)
T = TryonCreditType


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    platform: str | None = None,
    moderator: bool = False,
    free_looks_used: int = 0,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            district="Хамовники",
            last_platform=platform,
            is_moderator=moderator,
            wardrobe_tryon_used=free_looks_used,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _credits(
    sm: async_sessionmaker[AsyncSession],
    uid: int,
    rows: list[tuple[TryonCreditType, int]],
    wallet: CreditWallet = CreditWallet.TRYON,
) -> None:
    async with sm() as s, s.begin():
        for tx, amount in rows:
            s.add(
                TryonCredit(
                    user_id=uid,
                    wallet=wallet,
                    type=tx,
                    amount=amount,
                    idempotency_key=f"t:{next(_seq)}",
                )
            )


async def _payment(
    sm: async_sessionmaker[AsyncSession],
    uid: int,
    key: str,
    rub: int,
    status: PaymentStatus,
    *,
    refunded_kop: int = 0,
    channel: str = "app",
) -> None:
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id=str(uuid.uuid4()),
                user_id=uid,
                product_key=key,
                amount_rub=rub,
                credits=1,
                status=status,
                channel=channel,
                refunded_kop=refunded_kop,
            )
        )


async def _events(
    sm: async_sessionmaker[AsyncSession],
    event_type: str,
    n: int,
    props: dict[str, object] | None = None,
    *,
    days_ago: int = 0,
) -> None:
    async with sm() as s, s.begin():
        for _ in range(n):
            if not days_ago:
                analytics.emit(s, event_type, props=props)
                continue
            # Старое событие — строкой напрямую: `emit` время не принимает, его ставит база.
            s.add(
                AnalyticsEvent(
                    event_type=event_type,
                    props=props,
                    created_at=datetime.now(UTC) - timedelta(days=days_ago),
                )
            )


def _paywall(event: str, wallet: str, platform: str | None = None, **extra: object) -> dict:
    props: dict[str, object] = {"event": event, "wallet": wallet, **extra}
    if platform is not None:
        props["platform"] = platform
    return props


async def test_paid_report_people_windows_packs(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79996201000", moderator=True)
    # A (Android): 3 бесплатных потратила → на нуле → купила 10 → тратит дальше. Плюс образы.
    a = await _user(sm, "+79996201001", platform="android", free_looks_used=1)
    await _credits(sm, a, [(T.WELCOME_GRANT, 3), (T.SPEND, -1), (T.SPEND, -1), (T.SPEND, -1)])
    await _credits(sm, a, [(T.PURCHASE, 10), (T.SPEND, -1)])
    await _payment(sm, a, "tryon_10", 249, PaymentStatus.SUCCEEDED)
    await _credits(sm, a, [(T.PURCHASE, 5), (T.SPEND, -1)], CreditWallet.LOOK)
    await _payment(sm, a, "look_5", 399, PaymentStatus.SUCCEEDED, refunded_kop=10_000)
    await _payment(sm, a, "look_1", 99, PaymentStatus.SUCCEEDED, channel="bot")
    await _credits(sm, a, [(T.PURCHASE, 1)], CreditWallet.LOOK)
    # B (iOS): 3 + 2 за бота, потратила 2 — не упёрлась.
    b = await _user(sm, "+79996201002", platform="ios")
    await _credits(sm, b, [(T.WELCOME_GRANT, 3), (T.BOT_BONUS, 2), (T.SPEND, -1), (T.SPEND, -1)])
    # C (Android): 4 списания, одно вернули → чистых 3 = всё бесплатное, на нуле, не купила.
    c = await _user(sm, "+79996201003", platform="android", free_looks_used=1)
    await _credits(
        sm,
        c,
        [(T.WELCOME_GRANT, 3), (T.SPEND, -1), (T.SPEND, -1), (T.SPEND, -1), (T.SPEND, -1)],
    )
    await _credits(sm, c, [(T.SPEND_REVERT, 1)])
    await _payment(sm, c, "tryon_1", 49, PaymentStatus.CANCELED)
    # D (платформа неизвестна): только получила.
    d = await _user(sm, "+79996201004")
    await _credits(sm, d, [(T.WELCOME_GRANT, 3)])
    # Учётка CRM: мимо отчёта.
    crm = await _user(sm, "admin:owner", platform="android", moderator=True)
    await _payment(sm, crm, "tryon_50", 890, PaymentStatus.SUCCEEDED)

    await _events(sm, "tryon_started", 5)
    await _events(sm, "tryon_succeeded", 4)
    await _events(sm, "tryon_failed", 1)
    await _events(sm, "tryon_no_credits", 2)
    # 2.0 (сверка 26.10): фоновая примерка вещи — те же «начато / готово / ошибка».
    await _events(sm, "client:tryon_bg_start", 3, {"surface": "feed"})
    await _events(sm, "tryon_bg_done", 2, {"surface": "feed", "outcome": "ok"})
    await _events(sm, "tryon_bg_done", 1, {"surface": "feed", "outcome": "refunded"})
    await _events(
        sm,
        "client:paywall",
        3,
        _paywall("shown", "tryon", "android", trigger="open_zero", cassa=True),
    )
    # Касса выключена: Android видит «появятся позже» — экран есть, кассы нет.
    await _events(
        sm,
        "client:paywall",
        1,
        _paywall("shown", "tryon", "android", trigger="open_zero", cassa=False),
    )
    await _events(
        sm,
        "client:paywall",
        1,
        _paywall("shown", "tryon", "ios", trigger="after_last", cassa=False),
    )
    await _events(
        sm, "client:paywall", 2, _paywall("pack_selected", "tryon", "android", pack="tryon_10")
    )
    await _events(sm, "client:paywall", 1, _paywall("closed", "tryon", "android"))
    await _events(
        sm, "client:paywall", 1, _paywall("shown", "look", "android", trigger="open_zero")
    )
    # Старый показ: в «всё» есть, в 30 дней нет.
    await _events(sm, "client:paywall", 1, _paywall("shown", "tryon", "android"), days_ago=40)
    await _events(sm, "tryon_purchase_initiated", 2, {"product_key": "tryon_10", "channel": "app"})
    await _events(
        sm, "tryon_purchase_initiated", 1, {"product_key": "tryon_1", "channel": "landing"}
    )
    await _events(sm, "tryon_purchase_initiated", 1, {"product_key": "look_5", "channel": "app"})
    await _events(sm, "look_tryon_started", 2)
    await _events(sm, "look_tryon_partial", 1, {"source": "paid"})
    await _events(sm, "look_tryon_succeeded", 1, {"source": "free"})
    # «Образ дня» — прогон системы, не нажатие: в «готово» образа не считается. Как и старое
    # событие без метки.
    await _events(sm, "look_tryon_succeeded", 3, {"source": "daily"})
    await _events(sm, "look_tryon_succeeded", 1)
    await _events(sm, "bot_nudge:not_linked", 1, {"wallet": "tryon"})

    headers = {"Authorization": f"Bearer {create_access_token(mod)}"}
    r = await api.get("/admin/analytics/paid", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "делить одно на другое нельзя" in body["note"]
    wallets = {w["key"]: w for w in body["wallets"]}
    assert list(wallets) == ["tryon", "look"]

    tryon = wallets["tryon"]
    s = get_settings()
    assert tryon["free_rule"] == (
        f"{s.tryon_welcome_credits_2_0} на старте"
        f" + {s.tryon_bot_bonus_credits} за бота (кроме Android)"
    )
    people = {p["platform"]: p for p in tryon["people"]}
    assert list(people) == ["all", "android", "ios", "unknown"]
    assert people["all"] == {
        "platform": "all",
        "granted_free": 4,  # A, B, C, D
        "used_free": 3,  # A, B, C
        "exhausted_free": 2,  # A (3 из 3), C (чистых 3 из 3)
        "on_zero_now": 1,  # C: A докупила
        "bought": 1,  # A
        "exhausted_and_bought": 1,
        "repeat_buyers": 0,
    }
    assert people["android"]["exhausted_free"] == 2 and people["android"]["bought"] == 1
    assert people["ios"]["used_free"] == 1 and people["ios"]["exhausted_free"] == 0
    assert people["unknown"]["granted_free"] == 1 and people["unknown"]["used_free"] == 0
    assert tryon["median_days_to_first_purchase"] is not None

    w7, w30, wall = tryon["windows"]
    assert (w7["days"], w30["days"], wall["days"]) == (7, 30, None)
    assert (w7["started"], w7["succeeded"], w7["failed"], w7["no_credits_api"]) == (8, 6, 2, 2)
    assert (w7["spends"], w7["spenders"]) == (9, 3)  # A 4, B 2, C 4−1
    assert (w7["paywall_shown_android"], w7["zero_screen_ios"]) == (4, 1)
    assert w7["paywall_with_cassa"] == 3, "экран без пакетов кассой не считается"
    assert (w30["paywall_shown_android"], wall["paywall_shown_android"]) == (4, 5)
    assert (w7["pack_selected"], w7["paywall_closed"]) == (2, 1)
    assert (w7["pay_taps_app"], w7["pay_taps_landing"], w7["pay_taps_bot"]) == (2, 1, 0)
    assert (w7["payments_created"], w7["payments_succeeded"], w7["payments_canceled"]) == (2, 1, 1)
    assert (w7["revenue_rub"], w7["payers"], w7["avg_check_rub"]) == (249, 1, 249)

    packs = {p["product_key"]: p for p in tryon["packs"]}
    assert list(packs) == ["tryon_1", "tryon_10", "tryon_30", "tryon_50"]
    assert packs["tryon_10"] == {
        "product_key": "tryon_10",
        "credits": 10,
        "price_rub": 249,
        "pay_taps": 2,
        "paid": 1,
        "revenue_rub": 249,
    }
    assert packs["tryon_50"]["paid"] == 0, "оплата учётки CRM в отчёт не попадает"
    assert packs["tryon_1"]["pay_taps"] == 1 and packs["tryon_1"]["paid"] == 0

    look = wallets["look"]
    assert look["free_rule"] == "1 бесплатный образ у каждого"
    lp = {p["platform"]: p for p in look["people"]}
    # У каждого живого: A, B, C, D. Модератор — не пользователь (D-183, шаг 3а, решение
    # владельца 12.10: «модераторы пользователями не считаются нигде»).
    assert lp["all"]["granted_free"] == 4
    assert lp["all"]["used_free"] == 2 and lp["all"]["exhausted_free"] == 2  # A, C
    assert lp["all"]["bought"] == 1 and lp["all"]["repeat_buyers"] == 1  # A: look_5 и look_1
    assert lp["all"]["on_zero_now"] == 1  # C: бесплатный потрачен, платных нет
    lw7 = look["windows"][0]
    assert (lw7["started"], lw7["succeeded"]) == (2, 2), "частичный образ — тоже результат"
    assert lw7["paywall_shown_android"] == 1 and lw7["pay_taps_app"] == 1
    # Выручка за вычетом возврата: 399 − 100 + 99.
    assert (lw7["revenue_rub"], lw7["payments_succeeded"], lw7["payers"]) == (398, 2, 1)
    assert lw7["avg_check_rub"] == 199

    nudges = body["bot_nudges"]
    assert [n["days"] for n in nudges] == [7, 30, None]
    assert nudges[0]["attempts_total"] == 1


async def test_paid_report_is_moderator_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996201010", platform="android")
    r = await api.get(
        "/admin/analytics/paid", headers={"Authorization": f"Bearer {create_access_token(uid)}"}
    )
    assert r.status_code in (401, 403)


async def test_client_paywall_event_is_accepted_with_platform(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-160: `client:paywall` доезжает до потока с платформой из батча; `client:tap` с платёжной
    кнопкой по-прежнему дропается — исключение снято только для кассы отдельным типом."""
    uid = await _user(sm, "+79996201011", platform="android")
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-paywall-0001",
            "platform": "android",
            "events": [
                {
                    "type": "client:paywall",
                    "client_event_id": "evt-paywall-0001",
                    "props": {"event": "shown", "wallet": "tryon", "trigger": "open_zero"},
                },
                {
                    "type": "client:paywall",
                    "client_event_id": "evt-paywall-0002",
                    "props": {"event": "pack_selected", "wallet": "tryon", "pack": "tryon_10"},
                },
                {
                    "type": "client:tap",
                    "client_event_id": "evt-paywall-0003",
                    "props": {"target": "pay"},
                },
            ],
        },
        headers={"Authorization": f"Bearer {create_access_token(uid)}"},
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        from sqlalchemy import select

        rows = (
            await s.scalars(
                select(AnalyticsEvent).where(
                    AnalyticsEvent.event_type.in_(("client:paywall", "client:tap"))
                )
            )
        ).all()
    stored = sorted((row.event_type, (row.props or {}).get("event")) for row in rows)
    assert stored == [("client:paywall", "pack_selected"), ("client:paywall", "shown")]
    assert all((row.props or {}).get("platform") == "android" for row in rows)
