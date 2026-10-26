"""D-55 PR-B2: Telegram-бот — consent-гейт, линковка, анти-фарм бонуса, /stop, /balance,
покупка через callback, событие «зачислено». Вебхук общий с D-73 (диспетчер в api/tg.py) —
OTP-флоу регрессионно покрыт test_tg_code_fallback.py."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func as safunc
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import TelegramLinkState, TryonCreditType
from app.models.telegram_link import TelegramLink
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import billing_service, tg_bot_service


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    telegram_consent: bool = True,
    last_platform: str | None = None,
) -> int:
    async with sm() as s, s.begin():
        # Волна 7 (M1): выдача цели требует базового согласия — у пользователей оно есть.
        u = User(
            phone=phone,
            telegram_consent=telegram_consent,
            last_platform=last_platform,
            consent_given_at=datetime.now(UTC),
            consent_version=get_settings().consent_version,
        )
        s.add(u)
        await s.flush()
        return u.id


@pytest.fixture
def bot_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "tg_bot_token", "test:token")
    monkeypatch.setattr(s, "tg_bot_username", "swap_test_bot")
    monkeypatch.setattr(s, "tg_webhook_path_secret", "pathsec")
    monkeypatch.setattr(s, "tg_webhook_header_secret", "headsec")


@pytest.fixture
def tg_sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []

    async def fake_api(s: Any, method: str, payload: dict[str, Any]) -> int:
        out.append((method, payload))
        return 200  # новая сигнатура _api: транспорт отвечает «доставлено»

    monkeypatch.setattr(tg_bot_service, "_api", fake_api)
    return out


async def _link_token(api: httpx.AsyncClient, uid: int) -> str:
    r = await api.post("/users/me/telegram-link-token", headers=_auth(uid))
    assert r.status_code == 200, r.text
    link = r.json()["deep_link"]
    assert "t.me/swap_test_bot?start=link_" in link
    return link.split("start=link_")[1]


def _start_link(token: str, chat_id: int = 555, upd: int = 100) -> dict[str, Any]:
    """Как у настоящего Telegram: личный чат, его id совпадает с id человека."""
    return {
        "update_id": upd,
        "message": {
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id},
            "text": f"/start link_{token}",
        },
    }


def _callback(data: str, chat_id: int, upd: int, *, from_id: int | None = None) -> dict[str, Any]:
    return {
        "update_id": upd,
        "callback_query": {
            "id": f"cq{upd}",
            "data": data,
            "from": {"id": chat_id if from_id is None else from_id},
            "message": {"chat": {"id": chat_id, "type": "private"}},
        },
    }


def _buttons(sent: list[tuple[str, dict[str, Any]]]) -> dict[str, str]:
    """Кнопки последнего сообщения: текст → callback_data."""
    rows = sent[-1][1]["reply_markup"]["inline_keyboard"]
    return {b["text"]: b.get("callback_data", "") for row in rows for b in row}


async def _hook(api: httpx.AsyncClient, update: dict[str, Any]) -> httpx.Response:
    return await api.post(
        "/tg/webhook/pathsec", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "headsec"}
    )


async def _balance(sm: async_sessionmaker[AsyncSession], uid: int) -> int:
    async with sm() as s:
        total = await s.scalar(
            select(safunc.coalesce(safunc.sum(TryonCredit.amount), 0)).where(
                TryonCredit.user_id == uid
            )
        )
        return int(total or 0)


# --- consent ---------------------------------------------------------------------------------


async def test_telegram_consent_grant_and_audit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995552001", telegram_consent=False)
    r = await api.post(
        "/users/me/telegram-consent", json={"platform": "android"}, headers=_auth(uid)
    )
    assert r.status_code == 200 and r.json()["telegram_consent"] is True
    async with sm() as s:
        rows = (
            (await s.execute(select(UserConsent).where(UserConsent.user_id == uid))).scalars().all()
        )
        assert len(rows) == 1 and rows[0].telegram is True


async def test_link_token_requires_consent_403(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], bot_on: None
) -> None:
    uid = await _user(sm, "+79995552002", telegram_consent=False)
    r = await api.post("/users/me/telegram-link-token", headers=_auth(uid))
    assert r.status_code == 403 and r.json()["error"] == "telegram_consent_required"


async def test_link_token_bot_disabled_503(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "tg_bot_token", "")
    uid = await _user(sm, "+79995552003")
    r = await api.post("/users/me/telegram-link-token", headers=_auth(uid))
    assert r.status_code == 503 and r.json()["error"] == "tg_bot_disabled"


# --- линковка + бонус ------------------------------------------------------------------------


async def test_link_grants_bonus_once_per_user_and_chat(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    s = get_settings()
    uid = await _user(sm, "+79995552004")
    token = await _link_token(api, uid)
    assert (await _hook(api, _start_link(token))).status_code == 200
    # привязка активна + бонус начислен (welcome 10 + бонус 5)
    async with sm() as db:
        link = await db.get(TelegramLink, uid)
        assert link is not None and link.state == TelegramLinkState.ACTIVE and link.chat_id == 555
    assert await _balance(sm, uid) == s.tryon_welcome_credits_2_0 + s.tryon_bot_bonus_credits
    # Проверяем смысл, а не оформление: сообщение называет размер бонуса.
    assert f"{s.tryon_bot_bonus_credits} примерки" in tg_sent[-1][1]["text"]

    # повторная линковка тем же юзером/чатом (новый токен) → бонус НЕ дублируется
    await sm().close()
    # cooldown 30с — сбрасываем ключ, чтобы взять второй токен
    import redis as redis_sync

    rc = redis_sync.from_url(s.redis_url)
    rc.delete(f"tg:linkcd:{uid}")
    rc.close()
    token2 = await _link_token(api, uid)
    await _hook(api, _start_link(token2, upd=101))
    assert await _balance(sm, uid) == s.tryon_welcome_credits_2_0 + s.tryon_bot_bonus_credits

    # релинк чата к ДРУГОМУ юзеру — только после «Переключить» (H-3): старая привязка гаснет,
    # бонус чату больше не положен
    uid2 = await _user(sm, "+79995552005")
    token3 = await _link_token(api, uid2)
    await _hook(api, _start_link(token3, upd=102))
    await _hook(api, _callback(_buttons(tg_sent)["Переключить"], 555, 103))
    async with sm() as db:
        old = await db.get(TelegramLink, uid)
        new = await db.get(TelegramLink, uid2)
        assert old is not None and old.chat_id is None and old.state == TelegramLinkState.DISABLED
        assert new is not None and new.chat_id == 555 and new.state == TelegramLinkState.ACTIVE
    # чат уже «использован» → новому юзеру бонуса нет (только ленивый welcome); BOT_BONUS один
    assert await billing_service.get_balance(sm, s, uid2) == s.tryon_welcome_credits_2_0
    async with sm() as db:
        bonus_count = await db.scalar(
            select(safunc.count()).where(TryonCredit.type == TryonCreditType.BOT_BONUS)
        )
        assert int(bonus_count or 0) == 1


async def test_link_from_android_grants_no_bonus_and_keeps_chat_fresh(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """D-171: на Android касса в приложении, бонуса за бота нет. Чат при этом не жжётся:
    подключит потом с iOS — бонус там положен."""
    s = get_settings()
    uid = await _user(sm, "+79995552041", last_platform="android")
    token = await _link_token(api, uid)
    assert (await _hook(api, _start_link(token, chat_id=777, upd=140))).status_code == 200
    async with sm() as db:
        link = await db.get(TelegramLink, uid)
        assert link is not None and link.state == TelegramLinkState.ACTIVE and link.chat_id == 777
    assert await _balance(sm, uid) == 0  # ни бонуса, ни ленивого welcome — журнал не тронут
    assert "Дарим" not in tg_sent[-1][1]["text"]

    # Тот же человек пересел на iPhone и перепривязал тот же чат: бонус приходит.
    async with sm() as db, db.begin():
        u = await db.get(User, uid)
        assert u is not None
        u.last_platform = "ios"
    import redis as redis_sync

    rc = redis_sync.from_url(s.redis_url)
    rc.delete(f"tg:linkcd:{uid}")
    rc.close()
    token2 = await _link_token(api, uid)
    await _hook(api, _start_link(token2, chat_id=777, upd=141))
    assert await _balance(sm, uid) == s.tryon_welcome_credits_2_0 + s.tryon_bot_bonus_credits


async def test_stale_link_token_message(
    api: httpx.AsyncClient,
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    r = await _hook(api, _start_link("deadbeef", upd=110))
    assert r.status_code == 200
    assert "устарела" in tg_sent[-1][1]["text"]


# --- /stop, /balance, статус -----------------------------------------------------------------


async def test_stop_disables_and_status_endpoint(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    uid = await _user(sm, "+79995552006")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=777, upd=120))
    r = await api.get("/users/me/telegram-link", headers=_auth(uid))
    # notifications_enabled отделён от linked: после входа через бота привязка появляется сама,
    # а согласие — нет (см. test_login_via_bot_links_account_without_consent).
    assert r.json() == {"linked": True, "notifications_enabled": True}
    await _hook(
        api,
        {
            "update_id": 121,
            "message": {"chat": {"id": 777}, "from": {"id": 900}, "text": "/stop"},
        },
    )
    r = await api.get("/users/me/telegram-link", headers=_auth(uid))
    # /stop гасит привязку; галка согласия при этом не трогается — это разные вещи.
    assert r.json() == {"linked": False, "notifications_enabled": True}
    # DELETE идемпотентен
    assert (await api.delete("/users/me/telegram-link", headers=_auth(uid))).status_code == 204


async def test_balance_command_replies(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    uid = await _user(sm, "+79995552007")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=888, upd=130))
    await _hook(
        api,
        {
            "update_id": 131,
            "message": {"chat": {"id": 888}, "from": {"id": 900}, "text": "/balance"},
        },
    )
    welcome_plus_bonus = (
        get_settings().tryon_welcome_credits_2_0 + get_settings().tryon_bot_bonus_credits
    )
    assert str(welcome_plus_bonus) in tg_sent[-1][1]["text"]


# --- покупка из бота -------------------------------------------------------------------------


async def test_buy_callback_creates_payment_and_url_button(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")

    async def fake_create(st: Any, idem_key: str, body: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": f"yk-{idem_key[:8]}",
            "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout/bot"},
        }

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    uid = await _user(sm, "+79995552008")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=999, upd=140))
    r = await _hook(
        api,
        {
            "update_id": 141,
            "callback_query": {
                "id": "cq1",
                "data": "buy:tryon_10",
                "from": {"id": 999},
                "message": {"chat": {"id": 999, "type": "private"}},
            },
        },
    )
    assert r.status_code == 200
    methods = [m for m, _ in tg_sent]
    assert "answerCallbackQuery" in methods
    last = tg_sent[-1][1]
    url_btn = last["reply_markup"]["inline_keyboard"][0][0]
    assert url_btn["url"] == "https://yoomoney.ru/checkout/bot"
    price = s.billing_products["tryon_10"]["price_rub"]
    assert str(price) in url_btn["text"]
    # Маркер аккаунта: видно, за какой аккаунт платишь (H-3).
    assert "Аккаунт SWAP ***08" in last["text"]


async def test_credited_notify_sends_message(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    uid = await _user(sm, "+79995552009")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=1010, upd=150))
    await tg_bot_service.notify_credited(sm, get_settings(), uid, 10, 25)
    text = tg_sent[-1][1]["text"]
    # Склонение — часть контракта: «Зачислено 1 примерок» было главным кринжем.
    assert "10 примерок" in text and "Оплата прошла" in text


# ── вход через бота → привязка сама (owner 2026-07-30) ───────────────────────────────────────
# Раньше человек, получивший код входа в Telegram, всё равно видел в приложении «подключи бота»:
# бот подтверждал номер и чат, а мы это выбрасывали. Теперь /auth/verify превращает
# подтверждённую пару в привязку — но НЕ в согласие на уведомления и НЕ в бонус.


def _redis() -> Redis:
    """Луп-локальный клиент: глобальный синглтон в api/auth.py флачит кросс-луповыми футурами
    (тот же приём, что в test_tg_code_fallback)."""
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def _login_via_bot(api: httpx.AsyncClient, phone: str, chat_id: int) -> dict[str, Any]:
    """Эмулируем состояние после того, как бот сверил контакт и отдал код."""
    r = _redis()
    await r.set(f"tg:otplink:{phone}", str(chat_id), ex=300)
    await r.set(f"sms:code:{phone}", "123456", ex=600)
    await r.aclose()
    resp = await api.post("/auth/verify", json={"phone": phone, "code": "123456"})
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


@pytest.mark.asyncio
async def test_login_via_bot_links_account_without_consent(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    phone = "+79995552031"
    await _login_via_bot(api, phone, chat_id=4242)

    async with sm() as s:
        uid = await s.scalar(select(User.id).where(User.phone == phone))
        assert uid is not None
        link = await s.get(TelegramLink, uid)
        assert link is not None and link.state == TelegramLinkState.ACTIVE
        assert link.chat_id == 4242
        user = await s.get(User, uid)
        assert user is not None and user.telegram_consent is False  # привязка ≠ согласие

    # Бонус НЕ начислен: он ждёт осознанного включения уведомлений.
    async with sm() as s:
        bonus = await s.scalar(
            select(safunc.count()).where(TryonCredit.type == TryonCreditType.BOT_BONUS)
        )
    assert bonus == 0

    # И главное: пока согласия нет — бот молчит, даже когда повод есть.
    sent_before = len(tg_sent)
    r = _redis()
    silent = await tg_bot_service.notify_no_credits(sm, r, get_settings(), uid)
    await r.aclose()
    assert silent is False
    assert len(tg_sent) == sent_before


@pytest.mark.asyncio
async def test_consent_off_silences_existing_link(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Согласие проверяется на ОТПРАВКЕ, а не только при выдаче deep-link: юзер, снявший галку
    и оставшийся привязанным, сообщений получать не должен."""
    uid = await _user(sm, "+79995552032")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=4343, upd=190))
    assert await tg_bot_service._active_chat_id(sm, uid) == 4343

    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.telegram_consent = False
    assert await tg_bot_service._active_chat_id(sm, uid) is None


@pytest.mark.asyncio
async def test_consent_after_auto_link_grants_bonus_once(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Привязался сам → бонуса нет; включил уведомления → бонус пришёл; повторное согласие
    его не удваивает (анти-фарм по chat_id жив)."""
    s = get_settings()
    uid = await _user(sm, "+79995552033", telegram_consent=False)
    # Привязку зовём напрямую: путь /auth/verify покрыт тестом выше, а второй проход через него
    # в одном файле утыкается в глобальный Valkey-синглтон (кросс-луповые футуры).
    r = _redis()
    await r.set("tg:otplink:+79995552033", "4444", ex=300)
    assert await tg_bot_service.link_after_login(sm, r, s, uid, "+79995552033") is True
    await r.aclose()
    # get_balance материализует ленивый welcome-грант; сырая сумма журнала тут ещё 0.
    assert await billing_service.get_balance(sm, s, uid) == s.tryon_welcome_credits_2_0

    r = await api.post("/users/me/telegram-consent", json={"platform": "ios"}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert await _balance(sm, uid) == s.tryon_welcome_credits_2_0 + s.tryon_bot_bonus_credits

    r = await api.post("/users/me/telegram-consent", json={"platform": "ios"}, headers=_auth(uid))
    assert r.status_code == 200
    assert await _balance(sm, uid) == s.tryon_welcome_credits_2_0 + s.tryon_bot_bonus_credits


@pytest.mark.asyncio
async def test_consent_from_android_after_auto_link_grants_no_bonus(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """D-171: явная платформа согласия главнее `last_platform` — колонка могла отстать на
    устройство (человек только что пересел с iPhone на Android)."""
    s = get_settings()
    uid = await _user(sm, "+79995552043", telegram_consent=False, last_platform="ios")
    r = _redis()
    await r.set("tg:otplink:+79995552043", "4444", ex=300)
    assert await tg_bot_service.link_after_login(sm, r, s, uid, "+79995552043") is True
    await r.aclose()

    r = await api.post(
        "/users/me/telegram-consent", json={"platform": "android"}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    assert await _balance(sm, uid) == 0


def test_bot_bonus_platform_rule() -> None:
    """D-171: отнимает бонус только известный Android; неизвестная платформа его не отнимает."""
    assert tg_bot_service.bot_bonus_allowed("android") is False
    assert tg_bot_service.bot_bonus_allowed("ios") is True
    assert tg_bot_service.bot_bonus_allowed(None) is True


def test_plurals_are_correct() -> None:
    """Owner 2026-07-30: «Зачислено 1 примерок ✅» — главный источник кринжа в боте."""
    assert tg_bot_service._tryons(1) == "1 примерка"
    assert tg_bot_service._tryons(2) == "2 примерки"
    assert tg_bot_service._tryons(5) == "5 примерок"
    assert tg_bot_service._tryons(11) == "11 примерок"  # 11, а не «11 примерка»
    assert tg_bot_service._tryons(21) == "21 примерка"
    assert tg_bot_service._tryons(0) == "0 примерок"


def test_packages_keyboard_is_two_per_row() -> None:
    """Столбик из семи одинаковых кнопок занимал пол-экрана и читался как спам."""
    kb = tg_bot_service._packages_kb(get_settings())
    rows = kb["inline_keyboard"]
    assert all(len(r) <= 2 for r in rows)
    assert sum(len(r) for r in rows) == len(get_settings().billing_products)
    # Лейбл кнопки больше не повторяет название кошелька — его несёт текст сообщения.
    assert not any("Примерки:" in b["text"] for r in rows for b in r)


def test_pack_labels_say_what_you_buy() -> None:
    """В /balance пакеты обоих кошельков идут ОДНИМ списком, поэтому лейбл обязан быть
    самодостаточным: «10 шт · 249 ₽» не отвечает на вопрос «шт чего» (owner 2026-07-30)."""
    s = get_settings()
    labels = [b["text"] for row in tg_bot_service._packages_kb(s)["inline_keyboard"] for b in row]
    assert "10 примерок · 249 ₽" in labels
    assert "5 образов · 399 ₽" in labels
    # «лук» — внутренний жаргон, в сообщении читается как овощ.
    assert not any("лук" in x for x in labels)


def test_looks_are_called_obrazy_everywhere() -> None:
    assert tg_bot_service._looks(1) == "1 образ"
    assert tg_bot_service._looks(3) == "3 образа"
    assert tg_bot_service._looks(15) == "15 образов"


# ── B/A-гейт 2026-08-27: воронка нуджей — каждый исход оставляет своё событие ────────────────


async def _nudge_events(sm: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    from app.models.analytics_event import AnalyticsEvent

    async with sm() as s:
        rows = (
            await s.execute(
                select(AnalyticsEvent.event_type, safunc.count())
                .where(AnalyticsEvent.event_type.like("bot_nudge:%"))
                .group_by(AnalyticsEvent.event_type)
            )
        ).all()
    return {t.removeprefix("bot_nudge:"): int(c) for t, c in rows}


@pytest.mark.asyncio
async def test_nudge_outcomes_not_linked_and_consent_off_are_distinct(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Не подключил бота и выключил уведомления — разные бакеты воронки; bool-контракт
    (False в обоих случаях) не меняется."""
    r = _redis()
    s = get_settings()

    # Вообще без привязки.
    uid = await _user(sm, "+79995552071")
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid) is False

    # Привязан, но согласие снято.
    uid2 = await _user(sm, "+79995552072")
    token = await _link_token(api, uid2)
    await _hook(api, _start_link(token, chat_id=7172, upd=710))
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid2)
        assert u is not None
        u.telegram_consent = False
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid2) is False
    await r.aclose()

    ev = await _nudge_events(sm)
    assert ev.get("not_linked") == 1
    assert ev.get("consent_off") == 1
    assert "sent" not in ev


@pytest.mark.asyncio
async def test_nudge_sent_cassa_off_and_daily_cap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79995552073")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=7373, upd=711))
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.telegram_consent = True

    s = get_settings()
    r = _redis()
    # Касса выключена → cassa_off, сообщения нет.
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid) is True
    # Касса включена → sent; второй раз тем же днём → daily_cap.
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid) is True
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid) is True
    await r.aclose()

    ev = await _nudge_events(sm)
    assert ev.get("cassa_off") == 1
    assert ev.get("sent") == 1
    assert ev.get("daily_cap") == 1


@pytest.mark.asyncio
async def test_nudge_without_packs_on_the_shelf_stays_silent(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейт 26.10, tester M-9: пакетов кошелька на витрине нет — «Выбери пакет» без кнопок не
    шлём, исход `no_packs` виден в воронке CRM."""
    from app.models.enums import CreditWallet

    uid = await _user(sm, "+79995552074")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=7474, upd=712))
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.telegram_consent = True
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(tg_bot_service.billing_service, "visible_products", lambda _s: {})
    sent_before = len(tg_sent)
    r = _redis()
    assert await tg_bot_service.notify_no_credits(sm, r, s, uid, CreditWallet.LOOK) is True
    await r.aclose()
    assert len(tg_sent) == sent_before
    assert (await _nudge_events(sm)).get("no_packs") == 1


@pytest.mark.asyncio
async def test_nudge_403_flips_link_to_blocked_but_5xx_does_not(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """403 = юзер заблокировал бота → линк уходит в BLOCKED (до этого фикса состояние не ставил
    никто, и CRM-бакет «заблокировавшие» всегда был 0). Транзиентная ошибка привязку не хоронит."""
    uid = await _user(sm, "+79995552074")
    token = await _link_token(api, uid)
    await _hook(api, _start_link(token, chat_id=7474, upd=712))
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.telegram_consent = True

    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")

    async def api_500(s_: Any, method: str, payload: dict[str, Any]) -> int:
        return 500

    monkeypatch.setattr(tg_bot_service, "_api", api_500)
    r = _redis()
    await tg_bot_service.notify_no_credits(sm, r, s, uid)
    async with sm() as ses:
        link = await ses.get(TelegramLink, uid)
        assert link is not None and link.state == TelegramLinkState.ACTIVE  # 5xx не хоронит

    async def api_403(s_: Any, method: str, payload: dict[str, Any]) -> int:
        return 403

    monkeypatch.setattr(tg_bot_service, "_api", api_403)
    await r.delete(f"tg:nudge:tryon:{uid}")  # снять дневной кап, чтобы дойти до отправки
    await tg_bot_service.notify_no_credits(sm, r, s, uid)
    await r.aclose()
    async with sm() as ses:
        link = await ses.get(TelegramLink, uid)
        assert link is not None and link.state == TelegramLinkState.BLOCKED

    ev = await _nudge_events(sm)
    assert ev.get("send_error") == 2


# --- удаление аккаунта (защитная мера D-55) --------------------------------------------------


def _cmd(chat_id: int, upd: int, text: str) -> dict[str, Any]:
    return {
        "update_id": upd,
        "message": {"chat": {"id": chat_id}, "from": {"id": 900}, "text": text},
    }


async def test_account_deletion_releases_telegram_link(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Сверка спеки 2026-09-30: `delete_account` привязку не трогал — CASCADE при мягком
    удалении не срабатывает, chat_id жил бессрочно, а бот отвечал удалённому на /balance.
    Теперь chat_id гасится, привязка DISABLED, согласие на канал снято, и тот же чат можно
    привязать к новому аккаунту."""
    uid = await _user(sm, "+79995552101")
    await _hook(api, _start_link(await _link_token(api, uid), chat_id=4401, upd=4400))

    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204

    async with sm() as s:
        link = await s.get(TelegramLink, uid)
        user = await s.get(User, uid)
    assert link is not None and link.chat_id is None
    assert link.state == TelegramLinkState.DISABLED and link.disabled_at is not None
    assert user is not None and user.telegram_consent is False

    await _hook(api, _cmd(4401, 4402, "/balance"))
    assert "не привязан" in tg_sent[-1][1]["text"]

    fresh = await _user(sm, "+79995552102")
    await _hook(api, _start_link(await _link_token(api, fresh), chat_id=4401, upd=4403))
    async with sm() as s:
        relinked = await s.get(TelegramLink, fresh)
    assert relinked is not None and relinked.chat_id == 4401


async def test_bot_ignores_live_link_of_an_already_deleted_account(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Бэклог: аккаунты, удалённые до правки, держат ACTIVE-привязку (миграция её погасит, но
    бот не должен от этого зависеть). Ни команды, ни проактивные сообщения до них не доходят."""
    from datetime import UTC, datetime

    uid = await _user(sm, "+79995552103")
    await _hook(api, _start_link(await _link_token(api, uid), chat_id=4411, upd=4410))
    async with sm() as s, s.begin():
        (await s.get(User, uid)).deleted_at = datetime.now(UTC)  # type: ignore[union-attr]

    await _hook(api, _cmd(4411, 4412, "/balance"))
    assert "не привязан" in tg_sent[-1][1]["text"]
    assert await tg_bot_service._active_chat_id(sm, uid) is None


async def test_link_token_issued_before_deletion_does_not_relink(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Токен привязки живёт 10 минут: выданный до удаления аккаунта, он не должен снова записать
    chat_id на удалённый аккаунт (security review 2026-09-30, хвост фикса привязки)."""
    uid = await _user(sm, "+79995552104")
    token = await _link_token(api, uid)
    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204

    await _hook(api, _start_link(token, chat_id=4421, upd=4420))
    assert "устарела" in tg_sent[-1][1]["text"]
    async with sm() as s:
        link = await s.get(TelegramLink, uid)
    assert link is None or link.chat_id is None


# --- перехват привязки чужой ссылкой (security 23.10, H-3) --------------------------------------


async def test_foreign_link_does_not_steal_linked_chat_without_confirmation(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    """Её чат привязан к её аккаунту. Ссылка от чужого аккаунта не переносит чат молча: бот
    спрашивает, называя оба аккаунта маской, и «Оставить» ничего не меняет."""
    victim = await _user(sm, "+79995553011")
    attacker = await _user(sm, "+79995553022")
    await _hook(api, _start_link(await _link_token(api, victim), chat_id=4242, upd=300))
    await _hook(api, _start_link(await _link_token(api, attacker), chat_id=4242, upd=301))
    text = tg_sent[-1][1]["text"]
    assert "***11" in text and "***22" in text
    async with sm() as db:
        mine = await db.get(TelegramLink, victim)
        theirs = await db.get(TelegramLink, attacker)
    assert mine is not None and mine.chat_id == 4242 and mine.state == TelegramLinkState.ACTIVE
    assert theirs is None

    await _hook(api, _callback(_buttons(tg_sent)["Оставить"], 4242, 302))
    async with sm() as db:
        mine = await db.get(TelegramLink, victim)
        theirs = await db.get(TelegramLink, attacker)
    assert mine is not None and mine.chat_id == 4242 and theirs is None


async def test_relink_confirmation_is_single_use_and_bound_to_chat(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    a = await _user(sm, "+79995553033")
    b = await _user(sm, "+79995553044")
    await _hook(api, _start_link(await _link_token(api, a), chat_id=5151, upd=310))
    await _hook(api, _start_link(await _link_token(api, b), chat_id=5151, upd=311))
    switch = _buttons(tg_sent)["Переключить"]
    # Чужой чат с тем же подтверждением ничего не делает.
    await _hook(api, _callback(switch, 6161, 312))
    async with sm() as db:
        assert (await db.get(TelegramLink, b)) is None
    # Свой — переключает, второй раз — «устарела».
    await _hook(api, _callback(switch, 5151, 313))
    async with sm() as db:
        old = await db.get(TelegramLink, a)
        new = await db.get(TelegramLink, b)
    assert old is not None and old.chat_id is None
    assert new is not None and new.chat_id == 5151 and new.state == TelegramLinkState.ACTIVE
    assert "***44" in tg_sent[-1][1]["text"]
    await _hook(api, _callback(switch, 5151, 314))
    assert "устарела" in tg_sent[-1][1]["text"]


async def test_group_chat_and_foreign_presses_are_ignored(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    bot_on: None,
    tg_sent: list[tuple[str, dict[str, Any]]],
) -> None:
    uid = await _user(sm, "+79995553055")
    token = await _link_token(api, uid)
    group = {
        "update_id": 320,
        "message": {
            "chat": {"id": -100777, "type": "group"},
            "from": {"id": 4343},
            "text": f"/start link_{token}",
        },
    }
    await _hook(api, group)
    async with sm() as db:
        assert (await db.get(TelegramLink, uid)) is None
    # Кнопку покупки жмёт не владелица чата — платежа нет.
    owner = await _user(sm, "+79995553066")
    await _hook(api, _start_link(await _link_token(api, owner), chat_id=4343, upd=321))
    sent = len(tg_sent)
    await _hook(api, _callback("buy:tryon_10", 4343, 322, from_id=9999))
    assert [m for m, _ in tg_sent[sent:]] == ["answerCallbackQuery"]


def test_account_mask_shows_two_last_digits_only() -> None:
    assert billing_service.account_mask("+79995553077") == "***77"
    assert billing_service.account_mask(None) == "***"
    assert billing_service.account_mask("7") == "***"


@pytest.mark.asyncio
async def test_second_link_tap_within_cooldown_returns_the_same_link(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], bot_on: None
) -> None:
    """Сверка 26.10 (раздел F): вернулась из Telegram и нажала снова — та же ссылка, а не 429."""
    uid = await _user(sm, "+79995552081")
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.telegram_consent = True
    first = await _link_token(api, uid)
    second = await _link_token(api, uid)
    assert first == second
