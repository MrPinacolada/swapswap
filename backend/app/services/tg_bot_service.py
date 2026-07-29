"""tg_bot_service — D-55 PR-B2: линковка аккаунта + платёжный контур Telegram-бота.

Живёт в ТОМ ЖЕ вебхуке, что D-73 OTP-фолбэк (payload-неймспейсы: otp_* — tg_code_service,
link_* — здесь; см. api/tg.py — диспетчер). Бот — роут бэкенда, не отдельный сервис
(D-55 §5): внутреннего API «бот → бэкенд» не существует.

Рамки (legal/BA-гейты D-55/D-65):
- Привязка ≠ авторизация (149-ФЗ ч.10 ст.8): токен выдаётся ТОЛЬКО из аутентифицированной
  сессии, бот не логинит; consent-гейт (User.telegram_consent) — до выдачи токена.
- Кнопки — только url= (оплата на hosted-странице ЮKassa) и callback buy:* (создаёт
  PENDING-платёж — деньги двигаются только у ЮKassa после 3DS). Никаких write-действий
  по сделкам из мессенджера.
- В сообщениях НЕТ ПД: суммы, количества примерок, статусы — без имён/телефонов/адресов.
- Сообщение о нуле баланса (событие №1) — ТОЛЬКО в ответ на действие юзера (открыл
  примерку), ≤1/сутки (ФЗ-38: транзакционное, не рассылка). Рассылок по расписанию нет.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import CreditWallet, TelegramLinkState
from app.models.telegram_link import TelegramLink, TgBonusChat
from app.services import analytics, billing_service

_log = logging.getLogger("swap.tgbot")

_LINK_TTL_SEC = 600  # D-65 FR-1: одноразовый токен, 10 мин
_LINK_COOLDOWN_SEC = 30
_LINK_DAILY_CAP = 10
_NUDGE_TTL_SEC = 86400  # событие №1: ≤1 сообщение в сутки на юзера
_DAY_SEC = 86400
_SEND_TIMEOUT = 10.0


class TgBotDisabled(AppError):
    def __init__(self) -> None:
        super().__init__("tg_bot_disabled", "Telegram-бот сейчас недоступен.", 503)


class TelegramConsentRequired(AppError):
    def __init__(self) -> None:
        super().__init__(
            "telegram_consent_required",
            "Сначала дай согласие на уведомления в Telegram.",
            403,
        )


class TgRateLimited(AppError):
    def __init__(self) -> None:
        super().__init__("rate_limited", "Слишком часто. Подожди немного.", 429)


def bot_enabled(s: Settings) -> bool:
    return bool(
        s.tg_bot_token
        and s.tg_bot_username
        and s.tg_webhook_path_secret
        and s.tg_webhook_header_secret
    )


def _guard(s: Settings) -> None:
    if not bot_enabled(s):
        raise TgBotDisabled()


# ── исходящие сообщения ──────────────────────────────────────────────────────────────────────


async def _api(s: Settings, method: str, payload: dict[str, Any]) -> None:
    """Вызов Bot API; сеть/4xx — log-only (бот никогда не роняет вызывающий флоу).
    Тексты сообщений не логируем."""
    try:
        async with httpx.AsyncClient(timeout=_SEND_TIMEOUT) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{s.tg_bot_token}/{method}", json=payload
            )
        if resp.status_code != 200:
            _log.warning("tgbot %s http %s", method, resp.status_code)
    except httpx.HTTPError as e:
        _log.warning("tgbot %s failed: %s", method, type(e).__name__)


async def _send(
    s: Settings, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
) -> None:
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    await _api(s, "sendMessage", payload)


def _looks_plural(n: int) -> str:
    d, dd = n % 10, n % 100
    if d == 1 and dd != 11:
        return "лук"
    if 2 <= d <= 4 and (dd < 10 or dd >= 20):
        return "лука"
    return "луков"


def _pack_label(key: str, credits: int, price_rub: int) -> str:
    if billing_service.wallet_of(key) == CreditWallet.LOOK:
        return f"Образы: {credits} {_looks_plural(credits)} — {price_rub} ₽"
    return f"Примерки: {credits} шт — {price_rub} ₽"


def _packages_kb(s: Settings, wallet: CreditWallet | None = None) -> dict[str, Any]:
    """Inline-клавиатура пакетов (оба кошелька или один): callback buy:<key> → создаём платёж
    и отвечаем url-кнопкой. Балансы независимы — лейбл называет кошелёк словами."""
    rows = [
        [{"text": _pack_label(key, p["credits"], p["price_rub"]), "callback_data": f"buy:{key}"}]
        for key, p in s.billing_products.items()
        if wallet is None or billing_service.wallet_of(key) == wallet
    ]
    return {"inline_keyboard": rows}


# ── линковка (аутентифицированная сторона, вызывается из api/users.py) ───────────────────────


async def issue_link_token(redis: Redis, s: Settings, user_id: int) -> str:
    """Одноразовый deep-link t.me/<bot>?start=link_<token> (D-65 FR-1). Consent-гейт — в роуте
    (нужен объект User); здесь cooldown 30с + кап 10/день + TTL 600с."""
    _guard(s)
    if not await redis.set(f"tg:linkcd:{user_id}", "1", ex=_LINK_COOLDOWN_SEC, nx=True):
        raise TgRateLimited()
    day_key = f"tg:linkreq:{user_id}"
    await redis.set(day_key, 0, ex=_DAY_SEC, nx=True)
    if int(await redis.incr(day_key)) > _LINK_DAILY_CAP:
        raise TgRateLimited()
    token = secrets.token_urlsafe(24)
    await redis.set(f"tg:link:{token}", str(user_id), ex=_LINK_TTL_SEC)
    return f"https://t.me/{s.tg_bot_username}?start=link_{token}"


async def get_link(session: AsyncSession, user_id: int) -> TelegramLink | None:
    return await session.get(TelegramLink, user_id)


async def unlink(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """D-65 FR-7: идемпотентная отвязка — DISABLED, chat_id не обнуляем (аудит)."""
    from datetime import UTC, datetime

    async with sm() as session, session.begin():
        link = await session.get(TelegramLink, user_id)
        if link is not None and link.state == TelegramLinkState.ACTIVE:
            link.state = TelegramLinkState.DISABLED
            link.disabled_at = datetime.now(UTC)
            analytics.emit(session, "tg_unlinked", props={"reason": "user"})


async def _active_chat_id(
    sm: async_sessionmaker[AsyncSession], user_id: int
) -> int | None:
    async with sm() as session:
        link = await session.get(TelegramLink, user_id)
        if link is not None and link.state == TelegramLinkState.ACTIVE and link.chat_id:
            return link.chat_id
        return None


async def _user_by_chat(session: AsyncSession, chat_id: int) -> TelegramLink | None:
    link: TelegramLink | None = await session.scalar(
        select(TelegramLink).where(
            TelegramLink.chat_id == chat_id, TelegramLink.state == TelegramLinkState.ACTIVE
        )
    )
    return link


# ── проактивные события (№1–№3 из D-55 §6) ───────────────────────────────────────────────────


async def notify_credited(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    credits: int,
    balance: int,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> None:
    """Событие №2: покупка зачислена. Тихий no-op, если бот выключен/не привязан."""
    if not bot_enabled(s):
        return
    chat_id = await _active_chat_id(sm, user_id)
    if chat_id is None:
        return
    if wallet == CreditWallet.LOOK:
        text = f"Зачислено: {credits} {_looks_plural(credits)} ✅ Баланс образов: {balance}."
    else:
        text = f"Зачислено {credits} примерок ✅ Баланс: {balance}."
    await _send(s, chat_id, text)


async def notify_no_credits(
    sm: async_sessionmaker[AsyncSession], redis: Redis, s: Settings, user_id: int
) -> bool:
    """Событие №1: юзер открыл примерку при нуле баланса. ≤1/сутки; только если бот привязан
    и касса включена. True = у юзера есть активная привязка (для аналитики tg_linked)."""
    if not bot_enabled(s):
        return False
    chat_id = await _active_chat_id(sm, user_id)
    if chat_id is None:
        return False
    if not (s.billing_enabled and s.yookassa_shop_id):
        return True  # привязан, но касса выключена — молчим
    if not await redis.set(f"tg:nudge:{user_id}", "1", ex=_NUDGE_TTL_SEC, nx=True):
        return True  # уже писали сегодня
    await _send(
        s,
        chat_id,
        "Примерки закончились. Можно докупить пакет — выбери и оплати на защищённой "
        "странице ЮKassa:",
        reply_markup=_packages_kb(s, CreditWallet.TRYON),
    )
    return True


# ── вебхук: входящие апдейты бота ────────────────────────────────────────────────────────────


def _route(update: dict[str, Any]) -> str | None:
    """Чистый предикат «этот апдейт — наш?» (диспетчер в api/tg.py вызывает нас ПЕРВЫМИ; не
    наше — уходит в tg_code_service, дедуп там свой). Никаких побочных эффектов до дедупа."""
    if isinstance(update.get("callback_query"), dict):
        return "callback"
    msg = update.get("message")
    if not isinstance(msg, dict):
        return None
    text = msg.get("text")
    if not isinstance(text, str):
        return None
    if text.startswith("/start link_"):
        return "link"
    cmd = text.split(maxsplit=1)[0]
    if cmd in ("/balance", "/buy", "/stop"):
        return cmd[1:]
    return None


async def handle_update(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    update: dict[str, Any],
) -> tuple[bool, str | None]:
    """(handled, analytics_event). handled=False → апдейт не наш, диспетчер отдаст его
    OTP-флоу (D-73). Дедуп update_id — общий неймспейс tg:update:* (апдейт обрабатывает
    ровно один сервис, ключ жжём только для СВОИХ апдейтов)."""
    route = _route(update)
    if route is None or not bot_enabled(s):
        return (False, None)
    upd_id = update.get("update_id")
    if upd_id is not None and not await redis.set(
        f"tg:update:{upd_id}", "1", ex=_DAY_SEC, nx=True
    ):
        return (True, None)  # ретрай Telegram — уже обработан

    if route == "callback":
        return (True, await _handle_callback(sm, s, update["callback_query"]))

    msg = update["message"]
    chat_id = (msg.get("chat") or {}).get("id")
    if chat_id is None:
        return (True, None)

    if route == "link":
        payload = msg["text"].split(maxsplit=1)[1].strip()
        return (True, await _handle_link(redis, sm, s, chat_id, payload[5:]))
    if route == "stop":
        return (True, await _handle_stop(sm, s, chat_id))
    if route in ("balance", "buy"):
        return (True, await _handle_balance(sm, s, chat_id, show_packages=True))
    return (True, None)


async def _handle_link(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    chat_id: int,
    token: str,
) -> str | None:
    from datetime import UTC, datetime

    raw = await redis.getdel(f"tg:link:{token}")  # одноразовость: жжём атомарно
    if raw is None:
        await _send(
            s, chat_id, "Ссылка устарела. Открой Профиль → Telegram в приложении SWAP ещё раз."
        )
        return "tg_link_expired"
    user_id = int(raw)
    async with sm() as session, session.begin():
        # Релинк (BA gap 8): chat_id активен у ДРУГОГО юзера → отвязываем старого (без бонусов).
        other = await session.scalar(
            select(TelegramLink).where(
                TelegramLink.chat_id == chat_id, TelegramLink.user_id != user_id
            )
        )
        if other is not None:
            other.chat_id = None
            other.state = TelegramLinkState.DISABLED
            other.disabled_at = datetime.now(UTC)
        await session.flush()
        await session.execute(
            pg_insert(TelegramLink)
            .values(
                user_id=user_id,
                chat_id=chat_id,
                state=TelegramLinkState.ACTIVE,
                linked_at=datetime.now(UTC),
            )
            .on_conflict_do_update(
                index_elements=["user_id"],
                set_={
                    "chat_id": chat_id,
                    "state": TelegramLinkState.ACTIVE,
                    "linked_at": datetime.now(UTC),
                    "disabled_at": None,
                },
            )
        )
        # Анти-фарм бонуса: chat_id помечается ИСПОЛЬЗОВАННЫМ при первой линковке; бонус —
        # только если И чат новый, И у юзера бонуса ещё не было (перелинковка не фармится).
        chat_fresh = await session.scalar(
            pg_insert(TgBonusChat)
            .values(chat_id=chat_id)
            .on_conflict_do_nothing(index_elements=["chat_id"])
            .returning(TgBonusChat.chat_id)
        )
        granted = False
        if chat_fresh is not None:
            granted = await billing_service.grant_bot_bonus(session, s, user_id)
        analytics.emit(session, "bot_linked", props={"bonus_granted": granted})
    if granted:
        await _send(
            s,
            chat_id,
            f"Подключено! +{s.tryon_bot_bonus_credits} примерок 🎁\n\n"
            "Напишу, когда зачислится оплата. Баланс и пакеты — /balance.",
        )
    else:
        await _send(s, chat_id, "Подключено! ✅ Баланс и пакеты — /balance.")
    return "tg_linked"


async def _handle_stop(
    sm: async_sessionmaker[AsyncSession], s: Settings, chat_id: int
) -> str | None:
    from datetime import UTC, datetime

    async with sm() as session, session.begin():
        link = await _user_by_chat(session, chat_id)
        if link is not None:
            link.state = TelegramLinkState.DISABLED
            link.disabled_at = datetime.now(UTC)
            analytics.emit(session, "tg_unlinked", props={"reason": "stop"})
    await _send(s, chat_id, "Отключено. Подключить снова можно в приложении SWAP.")
    return "tg_unlinked"


async def _handle_balance(
    sm: async_sessionmaker[AsyncSession], s: Settings, chat_id: int, *, show_packages: bool
) -> str | None:
    async with sm() as session:
        link = await _user_by_chat(session, chat_id)
    if link is None:
        await _send(
            s, chat_id, "Чат не привязан. Открой Профиль → Telegram в приложении SWAP."
        )
        return None
    balance, look_balance = await billing_service.get_balances(sm, s, link.user_id)
    line = f"Примерок на балансе: {balance} · образов: {look_balance}."
    if show_packages and s.billing_enabled and s.yookassa_shop_id:
        await _send(
            s,
            chat_id,
            f"{line}\nПакеты (оплата на странице ЮKassa):",
            reply_markup=_packages_kb(s),
        )
    else:
        await _send(s, chat_id, line)
    return None


async def _handle_callback(
    sm: async_sessionmaker[AsyncSession], s: Settings, cq: dict[str, Any]
) -> str | None:
    """buy:<key> → PENDING-платёж (channel=bot) → url-кнопка «Оплатить N ₽». Сам callback
    денег не двигает — оплата только на hosted-странице ЮKassa."""
    cq_id = cq.get("id")
    data = cq.get("data")
    chat_id = ((cq.get("message") or {}).get("chat") or {}).get("id")
    if cq_id:
        await _api(s, "answerCallbackQuery", {"callback_query_id": cq_id})
    if chat_id is None or not isinstance(data, str) or not data.startswith("buy:"):
        return None
    async with sm() as session:
        link = await _user_by_chat(session, chat_id)
        if link is None:
            await _send(s, chat_id, "Чат не привязан. Открой приложение SWAP.")
            return None
        from app.models.user import User

        user = await session.get(User, link.user_id)
        if user is None or user.deleted_at is not None:
            await _send(s, chat_id, "Аккаунт недоступен.")
            return None
        user_id, user_phone = user.id, user.phone
    product_key = data[4:]
    try:
        payment = await billing_service.create_payment(
            sm,
            s,
            user_id=user_id,
            user_phone=user_phone,
            product_key=product_key,
            channel="bot",
        )
    except AppError as exc:
        await _send(s, chat_id, exc.message)
        return None
    async with sm() as session, session.begin():
        analytics.emit(
            session,
            "tryon_purchase_initiated",
            props={"channel": "bot", "product_key": product_key},
        )
    if billing_service.wallet_of(product_key) == CreditWallet.LOOK:
        pack_name = f"{payment.credits} {_looks_plural(payment.credits)} (примерка образа)"
    else:
        pack_name = f"{payment.credits} примерок"
    await _send(
        s,
        chat_id,
        f"Пакет «{pack_name}» — {payment.amount_rub} ₽. Оплата на защищённой "
        "странице ЮKassa; зачислю сразу после оплаты и напишу сюда.",
        reply_markup={
            "inline_keyboard": [
                [{"text": f"Оплатить {payment.amount_rub} ₽", "url": payment.confirmation_url}]
            ]
        },
    )
    return None
