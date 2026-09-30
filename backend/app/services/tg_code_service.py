"""tg_code_service — D-73: Telegram-фолбэк доставки кода входа.

Sigma voice «Неудачно» у части операторов → юзер не получает код. Фолбэк: одноразовый
тикет → deep-link t.me/<bot>?start=otp_<ticket> → бот просит поделиться контактом
(request_contact) → сверка номера → отправка ТЕКУЩЕГО кода текстом (или нового, если шлюз явно
отказал и живого кода нет — `sms_service.code_for_verified_telegram`). Сверка обязательна:
без неё бот — оракул перехвата OTP по чужому номеру. Анти-спуфинг: contact.user_id ==
from.id (форвард чужой контакт-карточки тоже приходит contact-сообщением).

Хранение только в Valkey (TTL ≤ 10 мин), связка телефон↔chat_id не попадает в Postgres
(legal-гейт D-73). Код / телефон / тикет НЕ логируются — тикет после матча эквивалентен OTP.
Payload неймспейсится `otp_` — будущий бот-уведомлений (D-65) живёт в этом же вебхуке с `link_`.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from typing import Any

import httpx
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.egress import telegram_client
from app.core.errors import AppError
from app.services.sms_service import SmsService, code_for_verified_telegram, normalize_phone

_log = logging.getLogger(__name__)

_TICKET_TTL_SEC = 600  # PM-гейт: TTL тикета = TTL кода (sms_code_ttl_sec)
_TICKET_COOLDOWN_SEC = 30
# Было 5 (owner-инцидент 2026-08-24). Человек с заблокированными входящими звонками и не доходящей
# SMS упёрся в этот кап за пару минут и полтора часа не мог войти НИКАК — телеграм был его
# единственным каналом. Кап тут — не защита от перебора (её держит 30-секундная пауза выше) и не
# защита номера от спама (тикет бесполезен без того, кто поделится совпадающим контактом). Он
# страховка от бессмысленной нагрузки, и на этой роли двадцать не хуже пяти. Вход в эту ручку
# требует сессии: живого кода (его выдача капается в SmsService) или метки `sms:pending` после
# явного отказа шлюза — метка не капается, но без совпадающего контакта ничего не даёт. Коды,
# которые бот выпускает по метке, в суточный кап SMS не входят: их держит этот кап тикетов.
_TICKET_DAILY_CAP = 20
_DAY_SEC = 86400


class TgDisabled(AppError):
    def __init__(self) -> None:
        super().__init__("tg_disabled", "Вход через Telegram сейчас недоступен.", 503)


class TgCooldown(AppError):
    """Пауза между запросами. ОТДЕЛЬНАЯ от суточного капа сознательно.

    Раньше оба отказа возвращали один код и один текст — «Слишком часто. Подожди немного». Для
    паузы это правда, для исчерпанного суточного капа — ложь: ждать бесполезно, канал закрыт до
    завтра. Человек честно ждал и тапал полтора часа, потому что мы ему так сказали
    (owner-инцидент 2026-08-24). Разные состояния обязаны говорить разное.
    """

    def __init__(self, retry_after: int) -> None:
        super().__init__("tg_cooldown", f"Ещё {retry_after} сек. — и можно запросить снова.", 429)
        self.retry_after = retry_after


class TgDailyCap(AppError):
    def __init__(self) -> None:
        super().__init__(
            "tg_daily_cap",
            "На сегодня попытки получить код в Telegram закончились. "
            "Попробуй ещё раз завтра или напиши нам в поддержку — поможем войти.",
            429,
        )


class NoActiveCodeSession(AppError):
    # Текст не подтверждает существование аккаунта — только отсутствие запрошенного кода.
    def __init__(self) -> None:
        super().__init__("no_active_code_session", "Сначала запроси код в приложении.", 400)


def _guard(s: Settings) -> None:
    """Kill-switch (FR-1): флаг выкл или неполные креды → 503, фича мертва целиком."""
    if not (
        s.telegram_code_fallback_enabled
        and s.tg_bot_token
        and s.tg_bot_username
        and s.tg_webhook_path_secret
        and s.tg_webhook_header_secret
    ):
        raise TgDisabled()


async def issue_ticket(redis: Redis, s: Settings, phone: str) -> tuple[str, int]:
    """FR-2..4: тикет только при живой code-сессии; cooldown + суточный кап; в ответе — только
    deep-link (ни кода, ни сырого тикета сверх ссылки).

    Сессия — это живой код ИЛИ метка `sms:pending`: шлюз явно отказал, код убит (H-1), а человек
    остался без канала. Именно этот случай фолбэк и должен закрывать; раньше он получал
    `no_active_code_session`, а экран `sms_failed` показывал кнопку, которая не работала."""
    _guard(s)
    if not await redis.exists(SmsService._k("code", phone), SmsService._k("pending", phone)):
        raise NoActiveCodeSession()
    cd_key = f"tg:otpcd:{phone}"
    if not await redis.set(cd_key, "1", ex=_TICKET_COOLDOWN_SEC, nx=True):
        # Отдаём СКОЛЬКО ждать, а не «подожди немного»: экран рисует обратный отсчёт и гасит
        # кнопку, иначе человек тапает раз в четыре секунды и жжёт остальные лимиты (там же).
        ttl = await redis.ttl(cd_key)
        raise TgCooldown(max(1, ttl if ttl and ttl > 0 else _TICKET_COOLDOWN_SEC))
    # QS-L16-паттерн: бакет создаётся с TTL атомарно ДО инкремента — нет окна вечного ключа.
    day_key = f"tg:otpreq:{phone}"
    await redis.set(day_key, 0, ex=_DAY_SEC, nx=True)
    if int(await redis.incr(day_key)) > _TICKET_DAILY_CAP:
        raise TgDailyCap()
    ticket = secrets.token_urlsafe(24)  # url-safe алфавит валиден для start-payload (≤64 симв.)
    await redis.set(f"tg:otp:{ticket}", phone, ex=_TICKET_TTL_SEC)
    return f"https://t.me/{s.tg_bot_username}?start=otp_{ticket}", _TICKET_TTL_SEC


async def _send(
    s: Settings, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
) -> None:
    """sendMessage. 403 (юзер заблокировал бота) и сеть — log-only (FR-9), текст НЕ логируем."""
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        async with telegram_client(10) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{s.tg_bot_token}/sendMessage", json=payload
            )
        if resp.status_code != 200:
            _log.warning("tg sendMessage http %s", resp.status_code)
    except httpx.HTTPError as e:
        _log.warning("tg sendMessage failed: %s", type(e).__name__)


_CONTACT_KB = {
    "keyboard": [[{"text": "Поделиться номером", "request_contact": True}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
_KB_REMOVE = {"remove_keyboard": True}
_MSG_STALE = "Ссылка устарела. Запроси код заново в приложении SWAP."


async def handle_update(redis: Redis, s: Settings, update: dict[str, Any]) -> str | None:
    """Обработка одного Telegram-апдейта. Возвращает имя аналитик-события (без ПД) или None.

    Семантика burn (FR-6/7): /start — идемпотентный GET (повторный тап по ссылке не ломает флоу);
    сжигаем тикет атомарным GETDEL только в момент обработки контакта (матч ИЛИ мисматч).
    """
    upd_id = update.get("update_id")
    if upd_id is not None and not await redis.set(f"tg:update:{upd_id}", "1", ex=_DAY_SEC, nx=True):
        return None  # FR-8: ретрай Telegram — уже обработан
    msg = update.get("message")
    if not isinstance(msg, dict):
        return None
    chat_id = (msg.get("chat") or {}).get("id")
    if chat_id is None:
        return None

    text = msg.get("text")
    if isinstance(text, str) and text.startswith("/start"):
        parts = text.split(maxsplit=1)
        payload = parts[1].strip() if len(parts) == 2 else ""
        if not payload.startswith("otp_"):
            await _send(
                s,
                chat_id,
                "Это бот SWAP. Чтобы получить код входа, запроси его в приложении "
                "и нажми «Получить код в Telegram».",
            )
            return None
        phone = await redis.get(f"tg:otp:{payload[4:]}")
        if phone is None:
            await _send(s, chat_id, _MSG_STALE)
            return "tg_ticket_expired"
        # contact-сообщение не несёт payload → связываем чат с тикетом (тот же TTL).
        await redis.set(f"tg:otpchat:{chat_id}", payload[4:], ex=_TICKET_TTL_SEC)
        await _send(
            s,
            chat_id,
            "Почти готово! Нажми «Поделиться номером» — сверим его с номером из приложения "
            "и пришлём код.",
            reply_markup=_CONTACT_KB,
        )
        return "tg_bot_opened"

    contact = msg.get("contact")
    if isinstance(contact, dict):
        ticket = await redis.get(f"tg:otpchat:{chat_id}")
        if ticket is None:
            await _send(s, chat_id, _MSG_STALE, reply_markup=_KB_REMOVE)
            return "tg_ticket_expired"
        # FR-7 анти-спуфинг: contact-сообщением прилетает и форвард ЧУЖОЙ карточки — принимаем
        # только собственный контакт отправителя (user_id контакта == автор сообщения).
        if contact.get("user_id") != (msg.get("from") or {}).get("id"):
            await redis.delete(f"tg:otp:{ticket}", f"tg:otpchat:{chat_id}")
            await _send(
                s,
                chat_id,
                "Можно поделиться только своим номером — нажми кнопку под полем ввода.",
                reply_markup=_KB_REMOVE,
            )
            return "tg_contact_spoofed"
        phone_t = await redis.getdel(f"tg:otp:{ticket}")  # burn — атомарно, ровно здесь
        await redis.delete(f"tg:otpchat:{chat_id}")
        if phone_t is None:
            await _send(s, chat_id, _MSG_STALE, reply_markup=_KB_REMOVE)
            return "tg_ticket_expired"
        try:
            shared = normalize_phone(str(contact.get("phone_number") or ""))
        except ValueError:
            shared = ""
        if not shared or not hmac.compare_digest(shared, phone_t):
            await _send(
                s,
                chat_id,
                "Номер не совпадает с тем, что запросил код. Проверь, на какой номер "
                "зарегистрирован твой Telegram, или дождись звонка/СМС.",
                reply_markup=_KB_REMOVE,
            )
            return "tg_phone_mismatch"
        # Живой код отдаём как есть (attempts/lockout не трогаем, не перевыпускаем). Кода нет, но
        # шлюз до этого явно отказал — выпускаем новый: номер только что подтвердил Telegram.
        code = await code_for_verified_telegram(redis, s, phone_t)
        if code is None:
            await _send(
                s, chat_id, "Код истёк. Запроси новый в приложении SWAP.", reply_markup=_KB_REMOVE
            )
            return "tg_code_expired"
        # Owner 2026-07-30: связка «этот телефон ↔ этот чат» здесь ПОДТВЕРЖДЕНА (контакт сверен
        # с номером тикета, чужая пересланная карточка отбита выше) — но раньше мы её выбрасывали,
        # и человек, вошедший через бота, всё равно видел в приложении «подключи бота». Кладём
        # chat_id под телефон на время жизни кода: /auth/verify превратит это в привязку.
        # Ключ живёт ровно столько же, сколько код, и сгорает при первом же использовании.
        await redis.set(f"tg:otplink:{phone_t}", str(chat_id), ex=s.sms_code_ttl_sec)
        # 149-ФЗ (legal-гейт): код вводится в приложение ВРУЧНУЮ, бот не авто-логинит.
        await _send(
            s,
            chat_id,
            f"Код для входа в SWAP: {code}\n\nВведи его в приложении вручную.",
            reply_markup=_KB_REMOVE,
        )
        return "tg_code_delivered"
    return None
