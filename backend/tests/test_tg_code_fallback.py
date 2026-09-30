"""D-73 TG-фолбэк кода входа: выдача тикета (kill-switch / живая сессия / лимиты) + вебхук
(аутентификация, идемпотентность ретраев, анти-спуфинг контакта, burn-семантика, доставка
живого кода). FR-нумерация — из BA-гейта (docs/architecture/tg-code-fallback-spec.md)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from redis.asyncio import Redis

from app.core.config import get_settings
from app.services import tg_code_service

PHONE = "+79995550101"
CODE = "4321"


async def _seed_code(phone: str = PHONE) -> str:
    """Кладём код напрямую, минуя /auth/request-code: тест про Telegram-доставку УЖЕ выданного
    кода, а не про выдачу — реальный запрос тянул бы провайдера и per-phone-кулдаун."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.set(f"sms:code:{phone}", CODE, ex=600)
    await r.aclose()
    return CODE


@pytest.fixture
def tg_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "telegram_code_fallback_enabled", True)
    monkeypatch.setattr(s, "tg_bot_token", "test:token")
    monkeypatch.setattr(s, "tg_bot_username", "swap_test_bot")
    monkeypatch.setattr(s, "tg_webhook_path_secret", "pathsec")
    monkeypatch.setattr(s, "tg_webhook_header_secret", "headsec")


@pytest.fixture
def tg_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # Локальный backend/.env может включать фичу — kill-switch-тест выключает её явно.
    monkeypatch.setattr(get_settings(), "telegram_code_fallback_enabled", False)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str, Any]]:
    out: list[tuple[int, str, Any]] = []

    async def fake_send(s: Any, chat_id: int, text: str, reply_markup: Any = None) -> None:
        out.append((chat_id, text, reply_markup))

    monkeypatch.setattr(tg_code_service, "_send", fake_send)
    return out


async def _ticket(api: httpx.AsyncClient, phone: str = PHONE) -> str:
    r = await api.post("/auth/telegram-ticket", json={"phone": phone})
    assert r.status_code == 200, r.text
    link = r.json()["deep_link"]
    assert "t.me/swap_test_bot?start=otp_" in link
    return link.split("start=otp_")[1]


def _start(ticket: str, chat_id: int = 111, upd: int = 1) -> dict[str, Any]:
    return {
        "update_id": upd,
        "message": {"chat": {"id": chat_id}, "from": {"id": 500}, "text": f"/start otp_{ticket}"},
    }


def _contact(
    chat_id: int = 111, upd: int = 2, *, user_id: int = 500, phone: str = "79995550101"
) -> dict[str, Any]:
    return {
        "update_id": upd,
        "message": {
            "chat": {"id": chat_id},
            "from": {"id": 500},
            "contact": {"user_id": user_id, "phone_number": phone},
        },
    }


async def _hook(api: httpx.AsyncClient, update: dict[str, Any]) -> httpx.Response:
    return await api.post(
        "/tg/webhook/pathsec", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "headsec"}
    )


@pytest.mark.asyncio
async def test_flag_off_503(api: httpx.AsyncClient, tg_off: None) -> None:
    r = await api.post("/auth/telegram-ticket", json={"phone": PHONE})
    assert r.status_code == 503
    assert r.json()["error"] == "tg_disabled"


@pytest.mark.asyncio
async def test_no_active_session_400(api: httpx.AsyncClient, tg_on: None) -> None:
    r = await api.post("/auth/telegram-ticket", json={"phone": PHONE})
    assert r.status_code == 400
    assert r.json()["error"] == "no_active_code_session"


async def _drop_cooldown(phone: str = PHONE) -> None:
    """Снять паузу между запросами, не трогая суточный счётчик, — чтобы проверять кап отдельно."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(f"tg:otpcd:{phone}")
    await r.aclose()


@pytest.mark.asyncio
async def test_ticket_cooldown_says_how_long_to_wait(api: httpx.AsyncClient, tg_on: None) -> None:
    """Пауза и суточный кап обязаны говорить РАЗНОЕ.

    Раньше оба отдавали `rate_limited` и «Слишком часто. Подожди немного». Для паузы это правда,
    для исчерпанного капа — ложь, и человек ждал полтора часа впустую (owner-инцидент 2026-08-24).
    """
    await _seed_code()
    await _ticket(api)
    r = await api.post("/auth/telegram-ticket", json={"phone": PHONE})
    assert r.status_code == 429
    assert r.json()["error"] == "tg_cooldown"
    assert "сек" in r.json()["message"]  # сколько ждать, а не «немного»


@pytest.mark.asyncio
async def test_daily_cap_is_a_different_answer_than_cooldown(
    api: httpx.AsyncClient, tg_on: None
) -> None:
    """Кап отдаёт свой код и текст без обещания «подожди»: ждать бесполезно, канал закрыт
    до утра."""
    await _seed_code()
    for _ in range(tg_code_service._TICKET_DAILY_CAP):
        await _drop_cooldown()
        await _ticket(api)
    await _drop_cooldown()
    r = await api.post("/auth/telegram-ticket", json={"phone": PHONE})
    assert r.status_code == 429
    assert r.json()["error"] == "tg_daily_cap"
    assert "подожд" not in r.json()["message"].lower()


@pytest.mark.asyncio
async def test_cooldown_rejection_does_not_burn_daily_quota(
    api: httpx.AsyncClient, tg_on: None
) -> None:
    """Отказ по паузе НЕ должен съедать суточную квоту: иначе человек, тапающий кнопку каждые
    четыре секунды (а он тапает — кнопка это позволяла), сжигает единственный канал за минуту."""
    await _seed_code()
    await _ticket(api)
    for _ in range(10):  # долбим в паузу
        r = await api.post("/auth/telegram-ticket", json={"phone": PHONE})
        assert r.json()["error"] == "tg_cooldown"

    r2 = Redis.from_url(get_settings().redis_url, decode_responses=True)
    used = int(await r2.get(f"tg:otpreq:{PHONE}") or 0)
    await r2.aclose()
    assert used == 1  # засчитан только выданный тикет, десять отказов — нет


@pytest.mark.asyncio
async def test_webhook_wrong_secrets_404(api: httpx.AsyncClient, tg_on: None) -> None:
    r = await api.post(
        "/tg/webhook/nope", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "headsec"}
    )
    assert r.status_code == 404
    r2 = await api.post(
        "/tg/webhook/pathsec", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "nope"}
    )
    assert r2.status_code == 404


@pytest.mark.asyncio
async def test_happy_path_delivers_live_code_and_burns(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    code = await _seed_code()
    ticket = await _ticket(api)
    r = await _hook(api, _start(ticket))
    assert r.status_code == 200
    kb = sent[-1][2]
    assert kb is not None and kb.get("keyboard")  # request_contact-клавиатура (FR-6)
    r = await _hook(api, _contact())
    assert r.status_code == 200
    assert code in sent[-1][1]  # живой код доставлен (FR-7)
    n = len(sent)
    await _hook(api, _contact(upd=3))  # burn: тикет сожжён, повтор → «устарела»
    assert len(sent) == n + 1
    assert code not in sent[-1][1]
    assert "устарела" in sent[-1][1]


@pytest.mark.asyncio
async def test_spoofed_contact_burns_ticket(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    code = await _seed_code()
    ticket = await _ticket(api)
    await _hook(api, _start(ticket))
    await _hook(api, _contact(user_id=999))  # форвард чужой карточки (FR-7 анти-спуфинг)
    assert code not in sent[-1][1]
    await _hook(api, _contact(upd=3))  # тикет сожжён — даже свой контакт уже не работает
    assert code not in sent[-1][1]


@pytest.mark.asyncio
async def test_phone_mismatch_refused(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    code = await _seed_code()
    ticket = await _ticket(api)
    await _hook(api, _start(ticket))
    await _hook(api, _contact(phone="79990000042"))
    assert code not in sent[-1][1]
    assert "не совпадает" in sent[-1][1]


@pytest.mark.asyncio
async def test_duplicate_update_ignored(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    await _seed_code()
    ticket = await _ticket(api)
    await _hook(api, _start(ticket))
    n = len(sent)
    await _hook(api, _start(ticket))  # тот же update_id — ретрай Telegram (FR-8)
    assert len(sent) == n


@pytest.mark.asyncio
async def test_stale_ticket_message(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    await _hook(api, _start("deadbeef"))
    assert "устарела" in sent[-1][1]


async def _seed_refused_session(phone: str = PHONE) -> None:
    """Состояние после явного отказа шлюза: кода нет (H-1), есть метка сессии."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(f"sms:code:{phone}")
    await r.set(f"sms:pending:{phone}", "1", ex=600)
    await r.aclose()


async def _stored_code(phone: str = PHONE) -> str | None:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    code = await r.get(f"sms:code:{phone}")
    await r.aclose()
    return code


@pytest.mark.asyncio
async def test_gateway_refused_session_gets_code_in_telegram(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    """Сверка спеки 2026-09-30: при явном отказе Sigma код убивается (H-1), а тикет требовал
    живого кода — кнопка «Код в Telegram» на экране `sms_failed` отвечала
    `no_active_code_session` ровно тогда, когда была нужна. Теперь тикет выдаётся по метке, а
    код выпускает бот после сверки контакта — и этим кодом можно войти."""
    await _seed_refused_session()
    ticket = await _ticket(api)
    await _hook(api, _start(ticket))
    await _hook(api, _contact())
    minted = await _stored_code()
    assert minted is not None
    assert minted in sent[-1][1]
    r = await api.post("/auth/verify", json={"phone": PHONE, "code": minted})
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_refused_session_mints_nothing_for_a_foreign_number(
    api: httpx.AsyncClient, tg_on: None, sent: list[tuple[int, str, Any]]
) -> None:
    """Без подтверждённого Telegram номера метка не превращается в код: иначе фолбэк стал бы
    способом завести угадываемый код на чужой номер."""
    await _seed_refused_session()
    ticket = await _ticket(api)
    await _hook(api, _start(ticket))
    await _hook(api, _contact(phone="79990000042"))
    assert "не совпадает" in sent[-1][1]
    assert await _stored_code() is None
