"""SWAP 2.0, волна 6: контракт приложения и бота (`24-wave6-spec.md` 2.8).

`bot-offer` со всеми исходами и потолками; тарифы сразу после привязки с платной точки, один раз
на токен; кнопки по поводу и тарифу (таблица 2.4); `features` без денег и тихая стена при свежем
платеже; WS, бот и пуш при выдаче; напоминания о конце срока с дедупом.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import PaymentStatus, TelegramLinkState
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.services import access, access_money, access_notify, push_service, tg_bot_service
from app.workers import access_reminders
from app.ws.manager import manager

SM = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "access_periods_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "tg_bot_token", "test:token")
    monkeypatch.setattr(s, "tg_bot_username", "swap_test_bot")
    monkeypatch.setattr(s, "tg_webhook_path_secret", "pathsec")
    monkeypatch.setattr(s, "tg_webhook_header_secret", "headsec")


@pytest.fixture
def tg_sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []

    async def fake_api(_s: Any, method: str, payload: dict[str, Any]) -> int:
        out.append((method, payload))
        return 200

    monkeypatch.setattr(tg_bot_service, "_api", fake_api)
    return out


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: SM, phone: str, *, consent: bool = True, chat: int | None = None) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, telegram_consent=consent)
        s.add(u)
        await s.flush()
        if chat is not None:
            s.add(
                TelegramLink(
                    user_id=u.id,
                    chat_id=chat,
                    state=TelegramLinkState.ACTIVE,
                    linked_at=datetime.now(UTC),
                )
            )
        return u.id


async def _period(sm: SM, uid: int, plan: str, start: datetime, days: float = 30) -> int:
    async with sm() as s, s.begin():
        p = AccessPeriod(
            user_id=uid,
            plan=plan,
            starts_at=start,
            ends_at=start + timedelta(days=days),
            source="payment",
        )
        s.add(p)
        await s.flush()
        return p.id


def _sends(sent: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [p for m, p in sent if m == "sendMessage"]


def _labels(payload: dict[str, Any]) -> list[str]:
    rows = payload["reply_markup"]["inline_keyboard"]
    return [b["text"] for row in rows for b in row]


async def _offer(api: httpx.AsyncClient, uid: int, trigger: str) -> dict[str, Any]:
    r = await api.post("/billing/bot-offer", json={"trigger": trigger}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# ── bot-offer ────────────────────────────────────────────────────────────────────────────────


async def test_bot_offer_outcomes(
    api: httpx.AsyncClient,
    sm: SM,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    no_consent = await _user(sm, "+79996670001", consent=False)
    assert (await _offer(api, no_consent, "wall"))["outcome"] == "consent_required"

    no_bot = await _user(sm, "+79996670002")
    body = await _offer(api, no_bot, "wall")
    assert body["outcome"] == "link_required"
    assert body["deep_link"].startswith("https://t.me/swap_test_bot?start=link_")

    linked = await _user(sm, "+79996670003", chat=7001)
    assert (await _offer(api, linked, "wall"))["outcome"] == "sent"
    msg = _sends(tg_sent)[-1]
    assert msg["chat_id"] == 7001
    assert "Аккаунт SWAP ***03, сейчас бесплатный тариф." in msg["text"]
    assert "Автопродления нет. Условия: swapswap.ru/oferta. Отписаться: /stop" in msg["text"]
    assert "• 4 примерки\n" in msg["text"] and "—" not in msg["text"]
    assert _labels(msg) == ["Basic · 399 ₽", "Pro · 699 ₽"]
    # Платёж создаётся только по нажатию: в кнопках callback, а не ссылки на оплату.
    assert all("url" not in b for row in msg["reply_markup"]["inline_keyboard"] for b in row)
    # Тот же повод за 10 минут — «уже отправила», сообщения нет.
    count = len(_sends(tg_sent))
    assert (await _offer(api, linked, "wall"))["outcome"] == "already_sent"
    assert len(_sends(tg_sent)) == count
    # Потолок 3 в сутки на человека: два новых повода проходят, третий — нет.
    assert (await _offer(api, linked, "profile"))["outcome"] == "sent"
    assert (await _offer(api, linked, "tryon_out"))["outcome"] == "sent"
    assert (await _offer(api, linked, "ending"))["outcome"] == "already_sent"

    monkeypatch.setattr(get_settings(), "access_periods_enabled", False)
    assert (await _offer(api, no_bot, "video"))["outcome"] == "unavailable"


async def test_offer_buttons_follow_trigger_and_plan(
    api: httpx.AsyncClient, sm: SM, tg_sent: list[tuple[str, dict[str, Any]]]
) -> None:
    """Таблица 2.4: на исчерпанной примерке у Basic — Pro и пакеты 49 / 249; у Pro на видео
    предложить нечего; Basic при Basic — вперёд и переход на Pro с пометкой про пересчёт."""
    now = datetime.now(UTC)
    basic = await _user(sm, "+79996670011", chat=7011)
    await _period(sm, basic, "basic", now - timedelta(days=3))
    assert (await _offer(api, basic, "tryon_out"))["outcome"] == "sent"
    msg = _sends(tg_sent)[-1]
    assert _labels(msg) == ["Pro · 699 ₽", "1 примерка · 49 ₽", "10 примерок · 249 ₽"]
    assert "Оставшиеся дни Basic пересчитаю в дни Pro." in msg["text"]
    assert "сейчас Basic до" in msg["text"]
    assert (await _offer(api, basic, "wall"))["outcome"] == "sent"
    assert _labels(_sends(tg_sent)[-1]) == ["Basic · 399 ₽", "Pro · 699 ₽"]

    pro = await _user(sm, "+79996670012", chat=7012)
    await _period(sm, pro, "pro", now - timedelta(days=3))
    count = len(_sends(tg_sent))
    assert (await _offer(api, pro, "video"))["outcome"] == "nothing_to_offer"
    assert len(_sends(tg_sent)) == count


async def test_paid_ahead_hides_the_ahead_button(
    api: httpx.AsyncClient, sm: SM, tg_sent: list[tuple[str, dict[str, Any]]]
) -> None:
    """Спека 2.8: следующий Basic оплачен — кнопки «Basic вперёд» нет, переход на Pro остаётся."""
    now = datetime.now(UTC)
    uid = await _user(sm, "+79996670014", chat=7014)
    await _period(sm, uid, "basic", now - timedelta(days=3))
    await _period(sm, uid, "basic", now + timedelta(days=27))
    assert (await _offer(api, uid, "wall"))["outcome"] == "sent"
    assert _labels(_sends(tg_sent)[-1]) == ["Pro · 699 ₽"]


async def test_nothing_to_offer_does_not_spend_the_dedup_slot(
    api: httpx.AsyncClient, sm: SM, tg_sent: list[tuple[str, dict[str, Any]]]
) -> None:
    """Tester волны 6, F4: Pro с оплаченным следующим сроком. Раньше первое нажатие давало
    «бот недоступен», повторное — «уже в Telegram», хотя ничего не ушло. Теперь оба раза одно и
    то же, без сообщения и без траты слота «одно сообщение на повод за 10 минут»."""
    now = datetime.now(UTC)
    pro = await _user(sm, "+79996670013", chat=7013)
    first = await _period(sm, pro, "pro", now - timedelta(days=3))
    async with sm() as s:
        cur = await s.get(AccessPeriod, first)
        assert cur is not None
        nxt = cur.ends_at
    await _period(sm, pro, "pro", nxt)
    for _ in range(2):
        body = await _offer(api, pro, "profile")
        assert body == {"outcome": "nothing_to_offer", "deep_link": None}
    assert _sends(tg_sent) == []


async def test_link_from_paid_spot_sends_tariffs_once(
    api: httpx.AsyncClient,
    sm: SM,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79996670021")
    link = (await _offer(api, uid, "wall"))["deep_link"]
    token = link.split("start=link_")[1]
    update = {
        "update_id": 901,
        "message": {
            "chat": {"id": 7021, "type": "private"},
            "from": {"id": 7021},
            "text": f"/start link_{token}",
        },
    }
    hook = {"X-Telegram-Bot-Api-Secret-Token": "headsec"}
    pushes: list[tuple[str, list[int]]] = []

    async def fake_push(_sm: Any, **kw: Any) -> None:
        pushes.append((kw["event_type"], list(kw["user_ids"])))

    monkeypatch.setattr(push_service, "notify", fake_push)
    assert (await api.post("/tg/webhook/pathsec", json=update, headers=hook)).status_code == 200
    # Гейты (H-3, security L-3): о привязке хозяйка узнаёт в приложении.
    assert pushes == [("tg:linked", [uid])]
    texts = [m["text"] for m in _sends(tg_sent)]
    assert texts[0].startswith("Готово, бот подключён к аккаунту ***21")
    assert texts[1].startswith("Аккаунт SWAP ***21, сейчас бесплатный тариф.")
    # Токен одноразовый: повтор того же апдейта и той же ссылки второго оффера не даёт.
    update["update_id"] = 902
    await api.post("/tg/webhook/pathsec", json=update, headers=hook)
    assert sum(1 for t in [m["text"] for m in _sends(tg_sent)] if t.startswith("Аккаунт SWAP")) == 1


async def test_period_button_creates_payment_with_account_and_upgrade_note(
    api: httpx.AsyncClient,
    sm: SM,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import billing_service

    async def fake_create(_s: Any, idem: str, _body: dict[str, Any]) -> dict[str, Any]:
        return {"id": f"yk-{idem[:8]}", "confirmation": {"confirmation_url": "https://y/pay"}}

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    uid = await _user(sm, "+79996670031", chat=7031)
    await _period(sm, uid, "basic", datetime.now(UTC) - timedelta(days=2))
    cb = {
        "update_id": 931,
        "callback_query": {
            "id": "cq931",
            "data": "buy:pro_30:tryon_out",
            "from": {"id": 7031},
            "message": {"chat": {"id": 7031, "type": "private"}},
        },
    }
    hook = {"X-Telegram-Bot-Api-Secret-Token": "headsec"}
    assert (await api.post("/tg/webhook/pathsec", json=cb, headers=hook)).status_code == 200
    msg = _sends(tg_sent)[-1]
    assert msg["text"].startswith("Аккаунт SWAP ***31. Pro на 30 дней, 699 ₽.")
    assert "Оставшиеся дни Basic пересчитаю в дни Pro." in msg["text"]
    [[button]] = msg["reply_markup"]["inline_keyboard"]
    assert button == {"text": "Оплатить 699 ₽", "url": "https://y/pay"}


# ── features и стена ─────────────────────────────────────────────────────────────────────────


async def test_features_carry_access_without_money_and_wall_waits_for_payment(
    api: httpx.AsyncClient, sm: SM
) -> None:
    now = datetime.now(UTC)
    uid = await _user(sm, "+79996670041")
    await _period(sm, uid, "basic", now - timedelta(days=28))
    await _period(sm, uid, "pro", now + timedelta(days=2))
    body = (await api.get("/me/entitlements", headers=_auth(uid))).json()
    assert body["plan"] == "basic" and body["next_plan"] == "pro"
    assert body["access_ends_soon"] is False  # следующий срок оплачен — плашки нет
    assert body["can_buy_ahead"] is False
    flat = str(body)
    assert "₽" not in flat and "price" not in flat and "url" not in flat  # M-7

    free = await _user(sm, "+79996670042")
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id="pay-wall-1",
                user_id=free,
                product_key="basic_30",
                amount_rub=399,
                credits=0,
                channel="app",
                status=PaymentStatus.PENDING,
            )
        )
    s = get_settings()
    from app.services import entitlements, free_grants

    now = entitlements.now_utc()
    async with sm() as session, session.begin():
        await free_grants.bump_week_look(
            session,
            s,
            phone="+79996670042",
            week=entitlements.look_week(None, now),
            day=now.date().isoformat(),
        )
    body = (await api.get("/me/entitlements", headers=_auth(free))).json()
    # Образ на фото на этой неделе был; стены у бесплатных нет вовсе (SPEC-2, шаг 5).
    assert body["on_me_openings_left"] == 0 and body["wall"] is False


async def test_access_ends_soon_without_next_term(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79996670043")
    await _period(sm, uid, "basic", datetime.now(UTC) - timedelta(days=28))
    body = (await api.get("/me/entitlements", headers=_auth(uid))).json()
    assert body["access_ends_soon"] is True and body["can_buy_ahead"] is True


# ── уведомления ──────────────────────────────────────────────────────────────────────────────


async def test_granted_goes_ws_then_bot_else_push(
    sm: SM, tg_sent: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    ws: list[dict[str, Any]] = []
    pushes: list[str] = []

    async def fake_ws(_uid: int, payload: dict[str, Any]) -> None:
        ws.append(payload)

    async def fake_push(_sm: Any, **kw: Any) -> None:
        pushes.append(kw["event_type"])

    monkeypatch.setattr(manager, "send_to_user", fake_ws)
    monkeypatch.setattr(push_service, "notify", fake_push)
    now = datetime.now(UTC)
    linked = await _user(sm, "+79996670051", chat=7051)
    g = access.Granted(linked, 1, "basic", now, now + access.PERIOD, False, False)
    await access_notify.granted(sm, get_settings(), g)
    assert ws[-1]["type"] == "access:granted" and ws[-1]["plan"] == "basic"
    assert _sends(tg_sent)[-1]["text"].startswith("Оплата прошла. Basic до ")
    assert pushes == []  # бот дошёл — пуш не нужен

    lone = await _user(sm, "+79996670052")
    await access_notify.granted(
        sm, get_settings(), access.Granted(lone, 2, "pro", now, now, False, False)
    )
    assert pushes == ["access:granted"]


async def test_revoked_goes_ws_then_bot_else_push(
    sm: SM, tg_sent: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Спека 5.3: отзыв возвратом — сокет всегда, бот, если привязан, иначе пуш-константа."""
    ws: list[dict[str, Any]] = []
    pushes: list[str] = []

    async def fake_ws(_uid: int, payload: dict[str, Any]) -> None:
        ws.append(payload)

    async def fake_push(_sm: Any, **kw: Any) -> None:
        pushes.append(kw["event_type"])

    monkeypatch.setattr(manager, "send_to_user", fake_ws)
    monkeypatch.setattr(push_service, "notify", fake_push)
    linked = await _user(sm, "+79996670056", chat=7056)
    await access_notify.revoked(sm, get_settings(), access.Revoked(linked, 1, "basic"))
    assert ws[-1] == {"type": "access:revoked", "plan": "basic"}
    assert len(_sends(tg_sent)) == 1 and pushes == []

    lone = await _user(sm, "+79996670057")
    await access_notify.revoked(sm, get_settings(), access.Revoked(lone, 2, "pro"))
    assert ws[-1] == {"type": "access:revoked", "plan": "pro"}
    assert pushes == ["access:revoked"]


async def test_npd_check_sends_one_message_per_threshold(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Спека 5.6: доход года против лимита НПД — по одному служебному сообщению на 75 % и 90 %."""
    ops: list[str] = []
    income = [1_700_000]

    async def fake_ops(_s: Any, text: str) -> None:
        ops.append(text)

    async def fake_income(_session: Any, _year: int) -> int:
        return income[0]

    monkeypatch.setattr(tg_bot_service, "notify_ops", fake_ops)
    monkeypatch.setattr(access_money, "year_income", fake_income)
    monkeypatch.setattr(access_reminders, "SessionFactory", sm)
    monkeypatch.setattr(access_reminders, "redis", FakeRedis(decode_responses=True))
    assert await access_reminders.access_npd_check({}) == 0  # 71 %
    income[0] = 1_850_000  # 77 %
    assert await access_reminders.access_npd_check({}) == 1
    assert await access_reminders.access_npd_check({}) == 0  # тот же порог — молчим
    income[0] = 2_200_000  # 92 %
    assert await access_reminders.access_npd_check({}) == 1
    assert len(ops) == 2 and "77 %" in ops[0] and "92 %" in ops[1]


async def test_reminders_three_days_and_end_day_once(
    sm: SM, tg_sent: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes: list[tuple[str, int]] = []

    async def fake_push(_sm: Any, **kw: Any) -> None:
        pushes.append((kw["event_type"], kw["user_ids"][0]))

    monkeypatch.setattr(push_service, "notify", fake_push)
    monkeypatch.setattr(access_reminders, "SessionFactory", sm)
    monkeypatch.setattr(access_reminders, "redis", FakeRedis(decode_responses=True))
    monkeypatch.setattr(tg_bot_service, "_active_chat_id", _chat_of)
    # Днём по Москве: 12:00 MSK.
    noon = datetime.now(UTC).astimezone(access.MSK).replace(hour=12, minute=0).astimezone(UTC)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return noon

    monkeypatch.setattr(access_reminders, "datetime", _Clock)

    ending = await _user(sm, "+79996670061", chat=7061)
    await _period(sm, ending, "basic", noon - timedelta(days=28))
    ended = await _user(sm, "+79996670062", chat=7062)
    await _period(sm, ended, "pro", noon - timedelta(days=30, hours=2))
    renewed = await _user(sm, "+79996670063", chat=7063)
    await _period(sm, renewed, "basic", noon - timedelta(days=28))
    await _period(sm, renewed, "basic", noon + timedelta(days=2))  # следующий оплачен

    assert await access_reminders.access_reminders({}) == 2
    assert sorted(pushes) == sorted([("access:ending", ending), ("access:ended", ended)])
    texts = [m["text"] for m in _sends(tg_sent)]
    assert any(t.startswith("Доступ Basic до ") for t in texts)
    assert any(t.startswith("Доступ Pro закончился.") for t in texts)
    assert all(
        b == {"text": "Продлить", "callback_data": "offer:ending"}
        for m in _sends(tg_sent)
        for row in m["reply_markup"]["inline_keyboard"]
        for b in row
    )
    assert await access_reminders.access_reminders({}) == 0  # дедуп по сроку


async def _chat_of(sm: SM, user_id: int) -> int | None:
    async with sm() as s:
        link = await s.get(TelegramLink, user_id)
        return link.chat_id if link else None


async def test_no_reminders_at_night(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    night = datetime.now(UTC).astimezone(access.MSK).replace(hour=23).astimezone(UTC)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return night

    monkeypatch.setattr(access_reminders, "datetime", _Clock)
    monkeypatch.setattr(access_reminders, "SessionFactory", sm)
    uid = await _user(sm, "+79996670071")
    await _period(sm, uid, "basic", night - timedelta(days=28))
    assert await access_reminders.access_reminders({}) == 0


async def test_features_say_whether_access_sells_and_what_just_ended(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79996670081")
    await _period(sm, uid, "pro", datetime.now(UTC) - timedelta(days=30, hours=3))
    body = (await api.get("/me/entitlements", headers=_auth(uid))).json()
    assert body["plan"] == "free" and body["ended_plan"] == "pro" and body["access_on"] is True
    monkeypatch.setattr(get_settings(), "access_periods_enabled", False)
    body = (await api.get("/me/entitlements", headers=_auth(uid))).json()
    assert body["access_on"] is False
    old = await _user(sm, "+79996670082")
    await _period(sm, old, "basic", datetime.now(UTC) - timedelta(days=33))
    assert (await api.get("/me/entitlements", headers=_auth(old))).json()["ended_plan"] is None
