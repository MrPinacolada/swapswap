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
from datetime import UTC, datetime
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.egress import telegram_client
from app.core.errors import AppError
from app.models.enums import CreditWallet, TelegramLinkState
from app.models.telegram_link import TelegramLink, TgBonusChat
from app.models.user import User
from app.services import analytics, billing_service, push_service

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


async def _api(s: Settings, method: str, payload: dict[str, Any]) -> int | None:
    """Вызов Bot API; сеть/4xx — log-only (бот никогда не роняет вызывающий флоу).
    Тексты сообщений не логируем.

    Возвращает HTTP-статус (или None при сетевой ошибке) — раньше исход глотался, и
    «доставлено» было неотличимо от «упало» (BA-гейт 2026-08-27): бакет BLOCKED в CRM
    из-за этого всегда показывал 0, его некому было ставить."""
    try:
        async with telegram_client(_SEND_TIMEOUT) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{s.tg_bot_token}/{method}", json=payload
            )
        if resp.status_code != 200:
            _log.warning("tgbot %s http %s", method, resp.status_code)
        return resp.status_code
    except httpx.HTTPError as e:
        _log.warning("tgbot %s failed: %s", method, type(e).__name__)
        return None


async def _send(
    s: Settings, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
) -> int | None:
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return await _api(s, "sendMessage", payload)


async def send_ops(s: Settings, chat_id: int, text: str) -> str | None:
    """D-88: служебное сообщение в КОНКРЕТНЫЙ чат. Возвращает описание ошибки или None.

    В отличие от `_api`, ошибку не проглатывает, а отдаёт наверх — недоставка обязана быть
    видна в CRM. Молчащий канал читается как «событий не было», и владелец перестаёт открывать
    админку ровно тогда, когда уведомления перестали доходить.

    ⚠️ Инвариант тот же, что у `notify_ops`: ПД в `text` быть не должно ни при каких условиях.
    """
    try:
        async with telegram_client(_SEND_TIMEOUT) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{s.tg_bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": text},
            )
        if resp.status_code == 200:
            return None
        # 403 = бот заблокирован или выкинут из группы. Ретраить нечего, надо чинить руками.
        return f"Telegram ответил {resp.status_code}"
    except httpx.HTTPError as e:
        return f"сеть недоступна ({type(e).__name__})"


async def notify_ops(s: Settings, text: str) -> None:
    """Служебный сигнал владельцу в его чат (`tg_ops_chat_id`). Не рассылка и не уведомление
    пользователя: адресат один и это мы сами.

    ⚠️ ПД сюда класть нельзя ни при каких обстоятельствах — Telegram зарубежный, а контакты
    заявителей живут в РФ-контуре именно потому, что мы их наружу не отправляем (152-ФЗ).
    Вызывающий передаёт только обезличенное: номер обращения, город, объём.

    Молчит при пустом токене или пустом чате и никогда не роняет вызывающий флоу: заявка уже
    в базе, и упавший Telegram не повод отдавать человеку ошибку.
    """
    if not s.tg_bot_token or not s.tg_ops_chat_id:
        return
    await _api(s, "sendMessage", {"chat_id": s.tg_ops_chat_id, "text": text})


def _looks_plural(n: int) -> str:
    """«образ», а НЕ «лук»: в приложении везде «примерка образа», а «лук» — внутренний жаргон,
    который в сообщении бота читается как овощ (owner 2026-07-30)."""
    d, dd = n % 10, n % 100
    if d == 1 and dd != 11:
        return "образ"
    if 2 <= d <= 4 and (dd < 10 or dd >= 20):
        return "образа"
    return "образов"


def _tryons_plural(n: int) -> str:
    """«1 примерка», «2 примерки», «5 примерок». Без этого бот писал «Зачислено 1 примерок»."""
    d, dd = n % 10, n % 100
    if d == 1 and dd != 11:
        return "примерка"
    if 2 <= d <= 4 and (dd < 10 or dd >= 20):
        return "примерки"
    return "примерок"


def _tryons(n: int) -> str:
    return f"{n} {_tryons_plural(n)}"


def _looks(n: int) -> str:
    return f"{n} {_looks_plural(n)}"


def _open_app_kb(s: Settings) -> dict[str, Any] | None:
    """Кнопка «Открыть SWAP». Telegram пускает в inline-кнопки только http(s) и tg:// —
    кастомная схема swap:// отбивается, поэтому ведём через страницу-редирект на лендинге."""
    if not s.app_open_url:
        return None
    return {"inline_keyboard": [[{"text": "Открыть SWAP", "url": s.app_open_url}]]}


def _pack_label(key: str, credits: int, price_rub: int) -> str:
    """Лейбл сам говорит, ЧТО покупаешь. Двух крайностей уже избежали: «Примерки: 10 шт — 249 ₽»
    в семь строк читалось как спам, а голое «10 шт · 249 ₽» ни к чему не относилось — в /balance
    пакеты обоих кошельков идут вперемешку (owner 2026-07-30). Слова «примерок» и «образов»
    различают кошельки сами, без префикса."""
    if billing_service.wallet_of(key) == CreditWallet.LOOK:
        return f"{_looks(credits)} · {price_rub} ₽"
    return f"{_tryons(credits)} · {price_rub} ₽"


def _packages_kb(s: Settings, wallet: CreditWallet | None = None) -> dict[str, Any]:
    """Inline-клавиатура пакетов (оба кошелька или один): callback buy:<key> → создаём платёж
    и отвечаем url-кнопкой. Балансы независимы — лейбл называет кошелёк словами."""
    btns = [
        {"text": _pack_label(key, p["credits"], p["price_rub"]), "callback_data": f"buy:{key}"}
        for key, p in s.billing_products.items()
        if wallet is None or billing_service.wallet_of(key) == wallet
    ]
    # По две в ряд: столбик из семи одинаковых кнопок занимал пол-экрана и выглядел как спам.
    rows = [btns[i : i + 2] for i in range(0, len(btns), 2)]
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


async def _active_chat_id(sm: async_sessionmaker[AsyncSession], user_id: int) -> int | None:
    """Куда писать проактивно. Согласие проверяется ЗДЕСЬ, а не только на выдаче deep-link
    токена: (1) привязка теперь может появиться автоматически после входа через бота — без
    согласия на уведомления; (2) юзер, снявший галку в профиле, но оставшийся привязанным,
    иначе продолжал бы получать сообщения. Единственная дверь наружу — единственная проверка.
    """
    chat_id, _reason = await _chat_or_absence(sm, user_id)
    return chat_id


async def _chat_or_absence(
    sm: async_sessionmaker[AsyncSession], user_id: int
) -> tuple[int | None, str | None]:
    """То же, что `_active_chat_id`, но с ПРИЧИНОЙ отсутствия. Для воронки «почему нудж не
    дошёл» два случая принципиально разные (BA-гейт 2026-08-27): `not_linked` — воронка
    подключения бота (узкое место кассы), `consent_off` — человек подключён, но снял галку
    уведомлений в профиле. Лечатся они разными продуктовыми ходами."""
    async with sm() as session:
        link = await session.get(TelegramLink, user_id)
        if link is None or link.state != TelegramLinkState.ACTIVE or not link.chat_id:
            return None, "not_linked"
        user = await session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return None, "not_linked"  # удалённому не пишем никогда (см. `_user_by_chat`)
        if not user.telegram_consent:
            return None, "consent_off"
        return link.chat_id, None


async def link_after_login(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    s: Settings,
    user_id: int,
    phone: str,
) -> bool:
    """Вход состоялся через бота (D-73) → делаем привязку сами (owner 2026-07-30).

    Подтверждение владения чатом и номером уже получено ботом при выдаче кода, второй танец
    с deep-link человеку не нужен. НО: привязка ≠ согласие на уведомления. Бонус не начисляем
    и chat_id в анти-фарм таблице НЕ жжём — и то и другое достанется первой осознанной
    линковке (юзер включит уведомления в профиле). До согласия бот молчит — см. _active_chat_id.
    """
    if not bot_enabled(s):
        return False
    raw = await redis.getdel(f"tg:otplink:{phone}")
    if raw is None:
        return False
    try:
        chat_id = int(raw)
    except (TypeError, ValueError):
        return False

    from datetime import UTC, datetime

    async with sm() as session, session.begin():
        # Тот же релинк-инвариант, что в _handle_link: chat_id уникален, старый владелец гасится.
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
        analytics.emit(session, "bot_linked", props={"source": "otp", "bonus_granted": False})
    return True


async def _user_by_chat(session: AsyncSession, chat_id: int) -> TelegramLink | None:
    """Живая привязка чата — только к НЕудалённому аккаунту. `delete_account` гасит привязку
    сам, но фильтр здесь держит и строки, удалённые до этой правки: иначе /balance и /buy
    отвечали бы от имени ушедшего человека."""
    link: TelegramLink | None = await session.scalar(
        select(TelegramLink)
        .join(User, User.id == TelegramLink.user_id)
        .where(
            TelegramLink.chat_id == chat_id,
            TelegramLink.state == TelegramLinkState.ACTIVE,
            User.deleted_at.is_(None),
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
    """Событие №2: покупка зачислена.

    D-129 D2: если бота нет (выключен или не привязан), тот же факт уходит ПУШЕМ. Развилка
    сделана ЗДЕСЬ, в единственной точке, а не у двух вызывающих (`api/billing.py` и
    `workers/billing_reconcile.py`): иначе на один факт получилось бы три канала, и однажды они
    разъехались бы — человек с ботом получал бы и то, и другое.

    Текст пуша — только факт зачисления, без цен и без побуждения купить ещё (Apple 3.1.1(a);
    на iOS кассы в приложении нет вовсе).
    """
    chat_id = await _active_chat_id(sm, user_id) if bot_enabled(s) else None
    if chat_id is None:
        await push_service.notify(
            sm,
            user_ids=[user_id],
            event_type="billing:credited",
            entity_id=0,  # сущности нет — клиент ведёт на экран баланса
            # Дискриминатор обязателен: без него вторая покупка за сутки схлопнулась бы
            # идемпотентностью в тишину. Id платежа сюда не доезжает, поэтому берём пару
            # «сколько зачислили + сколько стало»: совпасть она может только у двух одинаковых
            # покупок с ровно тем же расходом между ними. Остаточный риск известен и принят —
            # закрывается прокидыванием payment_id от обоих вызывающих (релиз 2).
            dedup=f"{wallet.value}:{credits}:{balance}",
        )
        return
    what = _looks(credits) if wallet == CreditWallet.LOOK else _tryons(credits)
    kind = "образов" if wallet == CreditWallet.LOOK else "примерок"
    # Кнопка «Открыть SWAP» — хвост петли: раньше человек после оплаты сам искал приложение,
    # а баланс там ещё и не обновлялся (owner 2026-07-30).
    status = await _send(
        s,
        chat_id,
        f"Оплата прошла ✅\n\nЗачислено: {what}.\nВсего {kind} на балансе: {balance}.",
        reply_markup=_open_app_kb(s),
    )
    if status == 403:
        # Тот же флип, что у нуджа: иначе «заблокировавшие» зависели бы от того, на каком
        # именно сообщении юзер словил 403 (BA-гейт, открытый вопрос №1 — делаем заодно).
        async with sm() as session, session.begin():
            link = await session.get(TelegramLink, user_id)
            if link is not None and link.state == TelegramLinkState.ACTIVE:
                link.state = TelegramLinkState.BLOCKED
                link.disabled_at = datetime.now(UTC)


async def _record_nudge(
    sm: async_sessionmaker[AsyncSession],
    wallet: CreditWallet,
    outcome: str,
    *,
    blocked_user_id: int | None = None,
) -> None:
    """Исход одной попытки нуджа → анонимное append-only событие `bot_nudge:{outcome}`
    (суффиксный паттерн `item_moderated:*` — админ-агрегация читает его готовым кодом).
    СВОЯ короткая транзакция: вызывающие флоу (try-on 402, /billing/nudge) не должны ни
    падать, ни задерживаться из-за учёта. user_id в событие не кладём — анти-ПД guard
    анонимного потока это и не пропустит; счётчикам воронки он не нужен.

    `blocked_user_id`: Telegram ответил 403 = человек заблокировал бота. Единственное место,
    где докстрока TelegramLinkState.BLOCKED наконец сбывается кодом (до 2026-08-27 состояние
    не ставил никто, и CRM-бакет «заблокировавшие» всегда был 0). Идемпотентно.
    """
    try:
        async with sm() as session, session.begin():
            analytics.emit(session, f"bot_nudge:{outcome}", props={"wallet": wallet.value.lower()})
            if blocked_user_id is not None:
                link = await session.get(TelegramLink, blocked_user_id)
                if link is not None and link.state == TelegramLinkState.ACTIVE:
                    link.state = TelegramLinkState.BLOCKED
                    link.disabled_at = datetime.now(UTC)
    except Exception:  # noqa: BLE001 — учёт никогда не роняет бизнес-путь
        _log.warning("bot_nudge outcome %s not recorded", outcome)


async def notify_no_credits(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    s: Settings,
    user_id: int,
    wallet: CreditWallet = CreditWallet.TRYON,
) -> bool:
    """Событие №1: юзер упёрся в нулевой баланс. ≤1/сутки НА КОШЕЛЁК; только если бот привязан
    и касса включена. True = у юзера есть активная привязка (для аналитики tg_linked).

    Кошельки независимы (D-55), поэтому и антиспам-ключ раздельный: иначе утренний нудж по
    примеркам глушил бы вечерний по образам, и юзер снова видел бы тупик молча. Верхняя
    граница — 2 сообщения в сутки, оба строго в ответ на действие юзера (рамка ФЗ-38, §6).
    """
    if not bot_enabled(s):
        await _record_nudge(sm, wallet, "bot_disabled")
        return False
    chat_id, absence = await _chat_or_absence(sm, user_id)
    if chat_id is None:
        # Возврат остаётся False для ОБОИХ случаев — прежний контракт tg_linked у вызывающих
        # (tryon_no_credits{tg_linked}) не меняется; различие живёт только в funnel-событии.
        await _record_nudge(sm, wallet, absence or "not_linked")
        return False
    if not (s.billing_enabled and s.yookassa_shop_id):
        await _record_nudge(sm, wallet, "cassa_off")
        return True  # привязан, но касса выключена — молчим
    key = f"tg:nudge:{wallet.value.lower()}:{user_id}"
    if not await redis.set(key, "1", ex=_NUDGE_TTL_SEC, nx=True):
        await _record_nudge(sm, wallet, "daily_cap")
        return True  # уже писали сегодня про этот кошелёк
    what = "Примерки образов" if wallet is CreditWallet.LOOK else "Примерки"
    status = await _send(
        s,
        chat_id,
        f"{what} закончились 🙃\n\nВыбери пакет — оплата на защищённой странице ЮKassa,\n"
        "зачислю сразу и напишу сюда.",
        reply_markup=_packages_kb(s, wallet),
    )
    if status == 200:
        await _record_nudge(sm, wallet, "sent")
    else:
        # 403 — заблокировал бота; прочее (сеть/5xx) — транзиент, привязку не хороним.
        await _record_nudge(
            sm, wallet, "send_error", blocked_user_id=user_id if status == 403 else None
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
    if upd_id is not None and not await redis.set(f"tg:update:{upd_id}", "1", ex=_DAY_SEC, nx=True):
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
        # Токен живёт 10 минут и мог быть выдан ДО удаления аккаунта: без этой проверки он снова
        # записал бы chat_id на удалённый аккаунт (и начислил бонус), обходя гашение привязки в
        # `delete_account`. FOR UPDATE — тот же лок строки, что берёт удаление: одно из двух
        # идёт строго после другого.
        owner = await session.get(User, user_id, with_for_update=True)
        stale = owner is None or owner.deleted_at is not None
        granted = False
        if not stale:
            # Релинк (BA gap 8): chat_id активен у ДРУГОГО юзера → отвязываем старого (без
            # бонусов).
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
            # D-171: на Android бонуса нет вовсе, и чат тогда НЕ жжём — подключит потом с iOS,
            # бонус там положен.
            if owner is not None and bot_bonus_allowed(owner.last_platform):
                chat_fresh = await session.scalar(
                    pg_insert(TgBonusChat)
                    .values(chat_id=chat_id)
                    .on_conflict_do_nothing(index_elements=["chat_id"])
                    .returning(TgBonusChat.chat_id)
                )
                if chat_fresh is not None:
                    granted = await billing_service.grant_bot_bonus(session, s, user_id)
            analytics.emit(session, "bot_linked", props={"bonus_granted": granted})
    if stale:
        await _send(
            s, chat_id, "Ссылка устарела. Открой Профиль → Telegram в приложении SWAP ещё раз."
        )
        return "tg_link_expired"
    if granted:
        await _send(
            s,
            chat_id,
            f"Готово, бот подключён 🎉\n\nДарим {_tryons(s.tryon_bot_bonus_credits)} — "
            "уже на балансе.\n\nНапишу, когда зачислится оплата или закончатся примерки.\n"
            "Баланс и пакеты — /balance",
            reply_markup=_open_app_kb(s),
        )
    else:
        await _send(
            s,
            chat_id,
            "Готово, бот подключён ✅\n\nНапишу, когда зачислится оплата или закончатся "
            "примерки.\nБаланс и пакеты — /balance",
            reply_markup=_open_app_kb(s),
        )
    return "tg_linked"


def bot_bonus_allowed(platform: str | None) -> bool:
    """D-171 (owner 2026-10-01): бонус за бота — только не на Android.

    На Android касса есть в самом приложении, и бот там ничего не добавляет: приложение больше не
    зовёт его подключать и не обещает «+2 примерки», так что и начислять их там незачем. На iOS
    кассы в приложении нет (Apple 3.1.1), бот единственный канал пополнения, бонус остаётся.

    Неизвестная платформа (NULL: человек ни разу не прислал пакет аналитики) бонус НЕ отнимает —
    iOS-интерфейс его обещает, а Android без единого пакета аналитики на деле не встречается.
    """
    return platform != "android"


async def grant_bonus_on_consent(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    platform: str | None = None,
) -> bool:
    """Бонус за подключение бота, когда привязка появилась САМА (после входа через бота), а
    согласие пришло позже — иначе такой юзер не получил бы +N никогда: `_handle_link` для него
    не выполнялся. Анти-фарм тот же: chat_id жжётся в TgBonusChat, второй раз не сработает.

    `platform` — с чего пришло это согласие. Оно точнее `users.last_platform`: тот обновляется
    пакетом аналитики и может отстать на устройство. Нет её — берём колонку (D-171).
    True = бонус реально начислен."""
    if not bot_enabled(s):
        return False
    async with sm() as session, session.begin():
        link = await session.get(TelegramLink, user_id)
        if link is None or link.state != TelegramLinkState.ACTIVE or not link.chat_id:
            return False
        if platform not in ("android", "ios"):
            platform = await session.scalar(select(User.last_platform).where(User.id == user_id))
        if not bot_bonus_allowed(platform):
            return False
        chat_fresh = await session.scalar(
            pg_insert(TgBonusChat)
            .values(chat_id=link.chat_id)
            .on_conflict_do_nothing(index_elements=["chat_id"])
            .returning(TgBonusChat.chat_id)
        )
        if chat_fresh is None:
            return False
        granted: bool = await billing_service.grant_bot_bonus(session, s, user_id)
        if granted:
            analytics.emit(session, "bot_bonus_granted", props={"source": "consent"})
        return granted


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
        await _send(s, chat_id, "Чат не привязан. Открой Профиль → Telegram в приложении SWAP.")
        return None
    balance, look_balance = await billing_service.get_balances(sm, s, link.user_id)
    line = (
        f"Твой баланс\n\nПримерки вещи: {balance}\nПримерки образа: {look_balance}\n\n"
        "Образ — примерка нескольких вещей сразу, целым комплектом."
    )
    if show_packages and s.billing_enabled and s.yookassa_shop_id:
        await _send(
            s,
            chat_id,
            f"{line}\n\nДокупить (оплата на странице ЮKassa):",
            reply_markup=_packages_kb(s),
        )
    else:
        await _send(s, chat_id, line, reply_markup=_open_app_kb(s))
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
            # D-183: шаг воронки примерки, человек известен по привязке. Собственные события
            # бота (`tg_*` / `bot_*`) по-прежнему без человека.
            actor=user_id,
        )
    if billing_service.wallet_of(product_key) == CreditWallet.LOOK:
        pack_name = f"{_looks(payment.credits)} (примерка образа)"
    else:
        pack_name = _tryons(payment.credits)
    await _send(
        s,
        chat_id,
        f"{pack_name} — {payment.amount_rub} ₽\n\nОплата на защищённой странице ЮKassa.\n"
        "Зачислю сразу после оплаты и напишу сюда.",
        reply_markup={
            "inline_keyboard": [
                [{"text": f"Оплатить {payment.amount_rub} ₽", "url": payment.confirmation_url}]
            ]
        },
    )
    return None
