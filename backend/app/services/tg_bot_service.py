"""tg_bot_service — D-55 PR-B2: линковка аккаунта + платёжный контур Telegram-бота.

Живёт в ТОМ ЖЕ вебхуке, что D-73 OTP-фолбэк (payload-неймспейсы: otp_* — tg_code_service,
link_* — здесь; см. api/tg.py — диспетчер). Бот — роут бэкенда, не отдельный сервис
(D-55 §5): внутреннего API «бот → бэкенд» не существует.

Рамки (legal/BA-гейты D-55/D-65):
- Привязка ≠ авторизация (149-ФЗ ч.10 ст.8): токен выдаётся ТОЛЬКО из аутентифицированной
  сессии, бот не логинит; consent-гейт (User.telegram_consent) — до выдачи токена.
- Кнопки — только url= (оплата на hosted-странице ЮKassa) и callback buy:* (создаёт
  PENDING-платёж — деньги двигаются только у ЮKassa после 3DS). Других write-действий из
  мессенджера нет.
- В сообщениях НЕТ ПД: суммы, количества примерок, статусы — без имён/телефонов/адресов.
  Исключение — маркер аккаунта «***45» (две последние цифры номера) в платёжных сообщениях и при
  привязке: по нему видно, за какой аккаунт платишь (security 23.10, H-3).
- Привязка и кнопки — только из личного чата и только его владелицей. Чат, связанный с другим
  аккаунтом, переключается по ссылке только после подтверждения кнопкой (H-3: чужая ссылка
  привязки иначе молча уводила чат и оплату из него на чужой аккаунт).
- Сообщение о нуле баланса (событие №1) — ТОЛЬКО в ответ на действие юзера (открыл
  примерку), ≤1/сутки (ФЗ-38: транзакционное, не рассылка). Рассылок по расписанию нет.
"""

from __future__ import annotations

import contextlib
import logging
import secrets
from datetime import UTC, datetime
from typing import Any, Literal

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
from app.services import access, analytics, billing_service, push_service

_log = logging.getLogger("swap.tgbot")

_LINK_TTL_SEC = 600  # D-65 FR-1: одноразовый токен, 10 мин
_LINK_COOLDOWN_SEC = 30
_LINK_DAILY_CAP = 10
_NUDGE_TTL_SEC = 86400  # событие №1: ≤1 сообщение в сутки на юзера
_RELINK_TTL_SEC = 600  # подтверждение перепривязки чата живёт столько же, сколько ссылка
_DAY_SEC = 86400
_SEND_TIMEOUT = 10.0
#: Волна 6 (2.4): тарифы по одному поводу — не чаще раза в 10 минут, всего не больше 3 в сутки.
_OFFER_DEDUP_SEC = 600
_OFFER_DAILY_CAP = 3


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


def _private(chat: dict[str, Any], from_id: Any) -> bool:
    """Личный чат, и действует его владелица. В группе любой участник видел бы ссылки на оплату
    и жал бы чужие кнопки; `callback_data` клиент может прислать любую (security 23.10, M-5)."""
    return chat.get("type") == "private" and from_id is not None and from_id == chat.get("id")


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
        for key, p in billing_service.visible_products(s).items()
        if wallet is None or billing_service.wallet_of(key) == wallet
    ]
    # По две в ряд: столбик из семи одинаковых кнопок занимал пол-экрана и выглядел как спам.
    rows = [btns[i : i + 2] for i in range(0, len(btns), 2)]
    return {"inline_keyboard": rows}


# ── линковка (аутентифицированная сторона, вызывается из api/users.py) ───────────────────────


async def issue_link_token(
    redis: Redis, s: Settings, user_id: int, *, trigger: str | None = None
) -> str:
    """Одноразовый deep-link t.me/<bot>?start=link_<token> (D-65 FR-1). Consent-гейт — в роуте
    (нужен объект User); здесь cooldown 30с + кап 10/день + TTL 600с.

    `trigger` (волна 6, 2.4) — откуда пришла: лежит на сервере рядом с токеном, в ссылке только
    непрозрачный токен. После привязки бот сразу присылает тарифы по этому поводу."""
    _guard(s)
    if not await redis.set(f"tg:linkcd:{user_id}", "1", ex=_LINK_COOLDOWN_SEC, nx=True):
        # Второе нажатие в окне кулдауна (iOS: вернулась и нажала снова) — та же ссылка, а не
        # отказ «бот недоступен» (сверка 26.10, раздел F). Новой ссылки и строки в капе нет.
        last = await redis.get(f"tg:linklast:{user_id}")
        if last:
            return last.decode() if isinstance(last, bytes) else str(last)
        raise TgRateLimited()
    day_key = f"tg:linkreq:{user_id}"
    await redis.set(day_key, 0, ex=_DAY_SEC, nx=True)
    if int(await redis.incr(day_key)) > _LINK_DAILY_CAP:
        raise TgRateLimited()
    token = secrets.token_urlsafe(24)
    value = f"{user_id}:{trigger}" if trigger in access.OFFER_TRIGGERS else str(user_id)
    await redis.set(f"tg:link:{token}", value, ex=_LINK_TTL_SEC)
    url = f"https://t.me/{s.tg_bot_username}?start=link_{token}"
    await redis.set(f"tg:linklast:{user_id}", url, ex=_LINK_COOLDOWN_SEC)
    return url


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
    kb = _packages_kb(s, wallet)
    if not kb["inline_keyboard"]:
        # Пакетов этого кошелька на витрине нет (с доступом на 30 дней `look_*` убраны): «Выбери
        # пакет» без единой кнопки — тупик, лучше промолчать (гейт 26.10, tester M-9).
        await _record_nudge(sm, wallet, "no_packs")
        return True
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
        reply_markup=kb,
    )
    if status == 200:
        await _record_nudge(sm, wallet, "sent")
    else:
        # 403 — заблокировал бота; прочее (сеть/5xx) — транзиент, привязку не хороним.
        await _record_nudge(
            sm, wallet, "send_error", blocked_user_id=user_id if status == 403 else None
        )
    return True


# ── волна 6: доступ на 30 дней (`24-wave6-spec.md` 2.4–2.6, 3.3) ───────────────────────────


def _mark_blocked_sync(link: TelegramLink | None) -> None:
    if link is not None and link.state == TelegramLinkState.ACTIVE:
        link.state = TelegramLinkState.BLOCKED
        link.disabled_at = datetime.now(UTC)


async def _send_tracked(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    chat_id: int,
    text: str,
    reply_markup: dict[str, Any] | None = None,
) -> bool:
    """Отправить и, если Telegram ответил 403 (бот заблокирован), погасить привязку."""
    status = await _send(s, chat_id, text, reply_markup=reply_markup)
    if status == 403:
        async with sm() as session, session.begin():
            _mark_blocked_sync(await session.get(TelegramLink, user_id))
    return status == 200


def _offer_packs(trigger: str, plan: str, s: Settings) -> list[str]:
    """Пакеты примерок рядом с тарифами — только на исчерпанной примерке (таблица 2.4)."""
    if trigger != "tryon_out":
        return []
    wanted = ["tryon_1"] if plan == "free" else ["tryon_1", "tryon_10"]
    return [k for k in wanted if k in billing_service.visible_products(s)]


def _offer_text(
    mask: str, view: access.AccessView, keys: list[str], packs: list[str], s: Settings
) -> str:
    if view.plan == "free":
        head = f"Аккаунт SWAP {mask}, сейчас бесплатный тариф."
    else:
        head = (
            f"Аккаунт SWAP {mask}, сейчас {access.plan_name(view.plan)} до "
            f"{access.day_month(view.ends_at or datetime.now(UTC))}."
        )
    if view.next_plan and view.next_ends_at:
        head += (
            f" Потом {access.plan_name(view.next_plan)} до {access.day_month(view.next_ends_at)}."
        )
    blocks = [head]
    for key in keys:
        plan = access.plan_of_product(key)
        price = access.PERIOD_PRODUCTS[key]["price_rub"]
        lines = "\n".join(f"• {line}" for line in access.PLAN_INCLUDES[plan])
        block = f"{access.plan_name(plan)} на 30 дней, {price} ₽\n{lines}"
        if plan == "pro" and view.plan == "basic":
            block += "\nОставшиеся дни Basic пересчитаю в дни Pro."
        blocks.append(block)
    if packs:
        prices = ", ".join(
            f"{_tryons(s.billing_products[k]['credits'])} за {s.billing_products[k]['price_rub']} ₽"
            for k in packs
        )
        blocks.append(f"Или пакет примерок: {prices}.")
    if not view.can_buy_ahead and view.next_ends_at:
        blocks.append(f"Следующий срок уже оплачен до {access.day_month(view.next_ends_at)}.")
    blocks.append(f"Автопродления нет. Условия: {access.OFERTA_URL}. Отписаться: /stop")
    return "\n\n".join(blocks)


def _offer_kb(keys: list[str], packs: list[str], trigger: str, s: Settings) -> dict[str, Any]:
    """Платёж создаётся только по нажатию (`buy:<key>:<trigger>`, security T7)."""
    periods = [
        {
            "text": f"{access.plan_name(access.plan_of_product(k))} · "
            f"{access.PERIOD_PRODUCTS[k]['price_rub']} ₽",
            "callback_data": f"buy:{k}:{trigger}",
        }
        for k in keys
    ]
    catalog = s.billing_products
    pack_btns = [
        {
            "text": _pack_label(k, catalog[k]["credits"], catalog[k]["price_rub"]),
            "callback_data": f"buy:{k}:{trigger}",
        }
        for k in packs
    ]
    rows = [periods] if periods else []
    rows += [pack_btns[i : i + 2] for i in range(0, len(pack_btns), 2)]
    return {"inline_keyboard": rows}


def offer_ready(s: Settings) -> bool:
    """Тарифы в боте вообще можно предлагать: флаг доступа, бот и касса."""
    return bool(
        s.access_periods_enabled and bot_enabled(s) and s.billing_enabled and s.yookassa_shop_id
    )


async def _offer_once(redis: Redis, user_id: int, trigger: str) -> bool:
    """Один и тот же повод — не чаще раза в 10 минут; всего — не больше 3 в сутки (2.4)."""
    if not await redis.set(f"tg:offer:{user_id}:{trigger}", "1", ex=_OFFER_DEDUP_SEC, nx=True):
        return False
    day = f"tg:offerday:{user_id}"
    await redis.set(day, 0, ex=_DAY_SEC, nx=True)
    return int(await redis.incr(day)) <= _OFFER_DAILY_CAP


async def send_offer(
    sm: async_sessionmaker[AsyncSession], s: Settings, user_id: int, chat_id: int, trigger: str
) -> bool:
    """Сообщение с тарифами (T1): маска аккаунта, текущий доступ, что входит числами, «автопродления
    нет», оферта, /stop; кнопки — по поводу и тарифу (таблица 2.4). False — предложить нечего."""
    async with sm() as session:
        user = await session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return False
        view = await access.view(session, user_id)
        keys = await access.offer_keys(session, user_id, trigger)
    packs = _offer_packs(trigger, view.plan, s)
    if not keys and not packs:
        return False
    return await _send_tracked(
        sm,
        s,
        user_id,
        chat_id,
        _offer_text(billing_service.account_mask(user.phone), view, keys, packs, s),
        reply_markup=_offer_kb(keys, packs, trigger, s),
    )


async def send_site_code(
    sm: async_sessionmaker[AsyncSession], s: Settings, phone: str, code: str
) -> bool:
    """Код оплаты на сайте — в уже привязанный чат этого номера (4.3). Нет привязки или согласия
    на Telegram — False. Зовётся фоном после ответа: код уже записан, и ни ответ, ни его время
    не говорят, есть ли бот (4.8). Ни код, ни номер не логируются.

    Согласие обязательно (security волны 6, L-2): запрос с сайта анонимный, и без этой проверки
    кто угодно слал бы до трёх сообщений в сутки в чат человека, отозвавшего согласие."""
    if not bot_enabled(s):
        return False
    async with sm() as session:
        chat_id = await session.scalar(
            select(TelegramLink.chat_id)
            .join(User, User.id == TelegramLink.user_id)
            .where(
                User.phone == phone,
                User.deleted_at.is_(None),
                User.telegram_consent.is_(True),
                TelegramLink.state == TelegramLinkState.ACTIVE,
                TelegramLink.chat_id.is_not(None),
            )
        )
    if chat_id is None:
        return False
    status = await _send(
        s,
        chat_id,
        f"Код для оплаты на сайте SWAP: {code}\n\nНикому его не сообщай. Если это не ты, "
        "ничего не делай.",
    )
    return status == 200


OfferOutcome = Literal[
    "sent",
    "link_required",
    "consent_required",
    "already_sent",
    "nothing_to_offer",
    "unavailable",
]


async def bot_offer(
    sm: async_sessionmaker[AsyncSession], redis: Redis, s: Settings, user: User, trigger: str
) -> tuple[OfferOutcome, str | None]:
    """`POST /billing/bot-offer` (2.4): (исход, deep link). Тариф и цену выбирает сервер; в ответе
    ни цен, ни ссылок на оплату — его читает и iOS (security M-7)."""
    if not offer_ready(s):
        return "unavailable", None
    if not user.telegram_consent:
        return "consent_required", None
    chat_id, absence = await _chat_or_absence(sm, user.id)
    if chat_id is None:
        if absence == "consent_off":
            return "consent_required", None
        return "link_required", await issue_link_token(redis, s, user.id, trigger=trigger)
    # Предложить нечего (Pro с оплаченным следующим сроком): до слота дедупа, иначе первое нажатие
    # давало «бот недоступен», а повторное — «сообщение уже в Telegram» (tester волны 6, F4).
    async with sm() as session:
        view = await access.view(session, user.id)
        keys = await access.offer_keys(session, user.id, trigger)
    if not keys and not _offer_packs(trigger, view.plan, s):
        return "nothing_to_offer", None
    # Ссылка на чат бота (не на оплату): «Открыть Telegram» на экране после `sent`.
    chat_link = f"https://t.me/{s.tg_bot_username}"
    if not await _offer_once(redis, user.id, trigger):
        return "already_sent", chat_link
    sent = await send_offer(sm, s, user.id, chat_id, trigger)
    return ("sent", chat_link) if sent else ("unavailable", None)


async def notify_access_granted(
    sm: async_sessionmaker[AsyncSession], s: Settings, g: access.Granted
) -> bool:
    """T3: «Оплата прошла. Basic до 12 ноября». True — дошло ботом (иначе вызывающий шлёт пуш)."""
    chat_id = await _active_chat_id(sm, g.user_id) if bot_enabled(s) else None
    if chat_id is None:
        return False
    name = access.plan_name(g.plan)
    if g.stacked:
        text = (
            f"Оплата прошла. {name} с {access.day_month(g.starts_at)} "
            f"до {access.day_month(g.ends_at)}."
        )
    else:
        text = f"Оплата прошла. {name} до {access.day_month(g.ends_at)}."
    if g.upgrade:
        text += " Оставшиеся дни Basic пересчитала в дни Pro."
    return await _send_tracked(sm, s, g.user_id, chat_id, text, reply_markup=_open_app_kb(s))


async def notify_access_revoked(
    sm: async_sessionmaker[AsyncSession], s: Settings, r: access.Revoked
) -> bool:
    chat_id = await _active_chat_id(sm, r.user_id) if bot_enabled(s) else None
    if chat_id is None:
        return False
    return await _send_tracked(
        sm,
        s,
        r.user_id,
        chat_id,
        f"Доступ {access.plan_name(r.plan)} закрыт: оформлен возврат. Образ вещами, Шкаф и "
        "любимые на месте.",
        reply_markup=_open_app_kb(s),
    )


async def notify_access_reminder(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    user_id: int,
    *,
    kind: str,
    plan: str,
    ends_at: datetime,
) -> bool:
    """T4 / T5: служебно, без цены; «Продлить» присылает тарифы по кнопке (2.6)."""
    chat_id = await _active_chat_id(sm, user_id) if bot_enabled(s) else None
    if chat_id is None:
        return False
    name = access.plan_name(plan)
    if kind == "ending":
        text = f"Доступ {name} до {access.day_month(ends_at)}."
    else:
        text = f"Доступ {name} закончился. Образ вещами, Шкаф и любимые на месте."
    kb = (
        {"inline_keyboard": [[{"text": "Продлить", "callback_data": "offer:ending"}]]}
        if offer_ready(s)
        else _open_app_kb(s)
    )
    return await _send_tracked(sm, s, user_id, chat_id, text, reply_markup=kb)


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
        return (True, await _handle_callback(redis, sm, s, update["callback_query"]))

    msg = update["message"]
    chat_id = (msg.get("chat") or {}).get("id")
    if chat_id is None:
        return (True, None)

    if route == "link":
        if not _private(msg.get("chat") or {}, (msg.get("from") or {}).get("id")):
            return (True, None)  # привязка только из личного чата: группа не аккаунт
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
    raw = await redis.getdel(f"tg:link:{token}")  # одноразовость: жжём атомарно
    if raw is None:
        await _send(
            s, chat_id, "Ссылка устарела. Открой Профиль → Telegram в приложении SWAP ещё раз."
        )
        return "tg_link_expired"
    uid_s, _, trig = (raw.decode() if isinstance(raw, bytes) else str(raw)).partition(":")
    user_id = int(uid_s)
    # Ссылка сожжена — повтор нажатия в кулдауне не должен отдать её снова (security 26.10, L-2).
    with contextlib.suppress(Exception):
        await redis.delete(f"tg:linklast:{user_id}")
    # Старые токены (без повода) живут ещё 10 минут после выката — формат принимается оба.
    trigger = trig if trig in access.OFFER_TRIGGERS else None
    # Чат уже связан с ДРУГИМ аккаунтом → молча не перекладываем (security 23.10, H-3). Иначе
    # чужая ссылка привязки уводила её Telegram на чужой аккаунт, и оплата из бота шла туда же.
    async with sm() as session:
        other = await session.scalar(
            select(TelegramLink).where(
                TelegramLink.chat_id == chat_id, TelegramLink.user_id != user_id
            )
        )
        old_phone = (
            await session.scalar(select(User.phone).where(User.id == other.user_id))
            if other is not None
            else None
        )
        new_phone = await session.scalar(
            select(User.phone).where(User.id == user_id, User.deleted_at.is_(None))
        )
    if other is not None and new_phone is not None:
        nonce = secrets.token_urlsafe(9)
        await redis.set(
            f"tg:relink:{nonce}", f"{user_id}:{chat_id}:{trigger or ''}", ex=_RELINK_TTL_SEC
        )
        old, new = billing_service.account_mask(old_phone), billing_service.account_mask(new_phone)
        await _send(
            s,
            chat_id,
            f"Этот Telegram связан с аккаунтом SWAP {old}.\n\nСсылка открыта для аккаунта {new}. "
            "Переключить бота на него? Если ссылку прислал кто-то другой, нажми «Оставить»: иначе "
            "оплата из бота пойдёт на чужой аккаунт.",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "Переключить", "callback_data": f"relink:{nonce}"},
                        {"text": "Оставить", "callback_data": f"relink_keep:{nonce}"},
                    ]
                ]
            },
        )
        return "tg_relink_asked"
    return await _link_chat(sm, s, chat_id, user_id, redis=redis, trigger=trigger)


async def _link_chat(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    chat_id: int,
    user_id: int,
    *,
    redis: Redis | None = None,
    trigger: str | None = None,
) -> str:
    """Привязать чат к аккаунту: новый чат по ссылке или подтверждённое переключение.

    Волна 6 (2.4, решение владельца 1): ссылка пришла с платной точки (`trigger`) — сразу после
    «бот подключён» бот присылает тарифы. Один оффер на токен (токен одноразовый) и общий потолок
    3 в сутки."""
    from datetime import UTC, datetime

    async with sm() as session, session.begin():
        # Токен живёт 10 минут и мог быть выдан ДО удаления аккаунта: без этой проверки он снова
        # записал бы chat_id на удалённый аккаунт (и начислил бонус), обходя гашение привязки в
        # `delete_account`. FOR UPDATE — тот же лок строки, что берёт удаление: одно из двух
        # идёт строго после другого.
        owner = await session.get(User, user_id, with_for_update=True)
        stale = owner is None or owner.deleted_at is not None
        granted = False
        mask = billing_service.account_mask(owner.phone if owner is not None else None)
        if not stale:
            # Релинк (BA gap 8): chat_id у ДРУГОГО юзера → отвязываем старого (без бонусов).
            # Сюда доходит только подтверждённое переключение (`_handle_link`, H-3).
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
    # Гейты волны 6 (H-3, security L-3): привязанный чат получает коды оплаты на сайте, поэтому о
    # каждой привязке и перепривязке хозяйка аккаунта узнаёт пушем — молча чат не прицепить.
    # Сбой пуша не должен глушить ответ бота: привязка уже сохранена (security, к сведению).
    with contextlib.suppress(Exception):
        await push_service.notify(
            sm,
            user_ids=[user_id],
            event_type="tg:linked",
            entity_id=user_id,
            dedup=str(int(datetime.now(UTC).timestamp())),
        )
    if granted:
        await _send(
            s,
            chat_id,
            f"Готово, бот подключён к аккаунту {mask} 🎉\n\n"
            f"Дарим {_tryons(s.tryon_bot_bonus_credits)} — уже на балансе.\n\n"
            "Напишу, когда зачислится оплата или закончатся примерки.\nБаланс и пакеты — /balance",
            reply_markup=_open_app_kb(s),
        )
    else:
        await _send(
            s,
            chat_id,
            f"Готово, бот подключён к аккаунту {mask} ✅\n\nНапишу, когда зачислится оплата или "
            "закончатся примерки.\nБаланс и пакеты — /balance",
            reply_markup=_open_app_kb(s),
        )
    if (
        trigger is not None
        and redis is not None
        and offer_ready(s)
        and await _active_chat_id(sm, user_id) == chat_id
        and await _offer_once(redis, user_id, trigger)
    ):
        await send_offer(sm, s, user_id, chat_id, trigger)
    return "tg_linked"


async def _handle_relink(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    chat_id: int,
    data: str,
) -> str | None:
    """Ответ на «Переключить» / «Оставить» (H-3). Подтверждение одноразовое и только для того
    чата, которому его показали."""
    keep = data.startswith("relink_keep:")
    key = f"tg:relink:{data.split(':', 1)[1]}"
    raw = await redis.get(key)
    if raw is not None:
        uid_s, _, rest = (raw.decode() if isinstance(raw, bytes) else str(raw)).partition(":")
        chat_s, _, trig = rest.partition(":")
        if chat_s != str(chat_id):
            return None  # подтверждение выдано другому чату: не гасим его чужим нажатием
        raw = await redis.getdel(key)  # одноразовость: второе нажатие уже ничего не найдёт
    if raw is None:
        await _send(
            s, chat_id, "Ссылка устарела. Открой Профиль → Telegram в приложении SWAP ещё раз."
        )
        return "tg_link_expired"
    if keep:
        await _send(s, chat_id, "Оставила как было: бот на прежнем аккаунте.")
        return "tg_relink_kept"
    trigger = trig if trig in access.OFFER_TRIGGERS else None
    return await _link_chat(sm, s, chat_id, int(uid_s), redis=redis, trigger=trigger)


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
    async with sm() as session:
        phone = await session.scalar(select(User.phone).where(User.id == link.user_id))
        view = await access.view(session, link.user_id) if s.access_periods_enabled else None
        keys = await access.offer_keys(session, link.user_id, "profile") if offer_ready(s) else []
    status = ""
    if view is not None:
        # Волна 6: статус доступа рядом с балансом (/balance и /buy).
        status = (
            "Доступ: бесплатный\n\n"
            if view.plan == "free" or view.ends_at is None
            else f"Доступ: {access.plan_name(view.plan)} до {access.day_month(view.ends_at)}\n\n"
        )
    # Пакеты примерки образа в 2.0 не продаются: строка — только тем, у кого остаток с прежних
    # покупок (сверка 26.10, раздел F).
    look_line = (
        f"\nПримерки образа: {look_balance}\n\n"
        "Образ — примерка нескольких вещей сразу, целым комплектом."
        if look_balance > 0
        else ""
    )
    line = (
        f"Аккаунт SWAP {billing_service.account_mask(phone)}\n\n{status}"
        f"Твой баланс\n\nПримерки вещи: {balance}{look_line}"
    )
    if show_packages and s.billing_enabled and s.yookassa_shop_id:
        kb = _packages_kb(s)
        if keys:
            kb["inline_keyboard"] = (
                _offer_kb(keys, [], "profile", s)["inline_keyboard"] + kb["inline_keyboard"]
            )
            line += f"\n\nАвтопродления нет. Условия: {access.OFERTA_URL}"
        await _send(
            s,
            chat_id,
            f"{line}\n\nДокупить (оплата на странице ЮKassa):",
            reply_markup=kb,
        )
    else:
        await _send(s, chat_id, line, reply_markup=_open_app_kb(s))
    return None


async def _handle_offer_button(
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    chat_id: int,
    trigger: str,
) -> str | None:
    """«Продлить» под напоминанием (T4, T5): тарифы как ответ на её нажатие (2.6)."""
    if trigger not in access.OFFER_TRIGGERS or not offer_ready(s):
        return None
    async with sm() as session:
        link = await _user_by_chat(session, chat_id)
    if link is None:
        await _send(s, chat_id, "Чат не привязан. Открой приложение SWAP.")
        return None
    if not await _offer_once(redis, link.user_id, trigger):
        # Тарифы по этому поводу уже присылали — нажатие не должно молчать (сверка 26.10, F).
        await _send(s, chat_id, "Тарифы — в сообщении выше.")
        return None
    if not await send_offer(sm, s, link.user_id, chat_id, trigger):
        await _send(s, chat_id, "Сейчас продлить нечего: следующий срок уже оплачен.")
    return None


async def _handle_callback(
    redis: Redis, sm: async_sessionmaker[AsyncSession], s: Settings, cq: dict[str, Any]
) -> str | None:
    """buy:<key> → PENDING-платёж (channel=bot) → url-кнопка «Оплатить N ₽». Сам callback
    денег не двигает — оплата только на hosted-странице ЮKassa. relink:* — подтверждение
    переключения чата на другой аккаунт (H-3)."""
    cq_id = cq.get("id")
    data = cq.get("data")
    chat = (cq.get("message") or {}).get("chat") or {}
    chat_id = chat.get("id")
    if cq_id:
        await _api(s, "answerCallbackQuery", {"callback_query_id": cq_id})
    if chat_id is None or not isinstance(data, str):
        return None
    if not _private(chat, (cq.get("from") or {}).get("id")):
        return None  # группа или чужое нажатие (M-5)
    if data.startswith(("relink:", "relink_keep:")):
        return await _handle_relink(redis, sm, s, chat_id, data)
    if data.startswith("offer:"):
        return await _handle_offer_button(redis, sm, s, chat_id, data[6:])
    if not data.startswith("buy:"):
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
    product_key, _, trig = data[4:].partition(":")
    trigger = trig if trig in access.OFFER_TRIGGERS else None
    try:
        payment = await billing_service.create_payment(
            sm,
            s,
            user_id=user_id,
            user_phone=user_phone,
            product_key=product_key,
            channel="bot",
            trigger=trigger,
        )
    except AppError as exc:
        await _send(s, chat_id, exc.message)
        return None
    is_period = access.is_period(product_key)
    async with sm() as session, session.begin():
        analytics.emit(
            session,
            "access_payment_created" if is_period else "tryon_purchase_initiated",
            props=(
                {"channel": "bot", "product_key": product_key, "trigger": trigger or "none"}
                if is_period
                else {"channel": "bot", "product_key": product_key}
            ),
            # D-183: шаг воронки, человек известен по привязке. Собственные события бота
            # (`tg_*` / `bot_*`) по-прежнему без человека.
            actor=user_id,
        )
        upgrade = False
        if is_period:
            cur = await access.live(session, user_id)
            is_pro = access.plan_of_product(product_key) == "pro"
            upgrade = is_pro and cur is not None and cur.plan == "basic"
    if is_period:
        # T2 (3.3): аккаунт маской, тариф и цена; платёж уже создан по нажатию.
        note = "\nОставшиеся дни Basic пересчитаю в дни Pro." if upgrade else ""
        await _send(
            s,
            chat_id,
            f"Аккаунт SWAP {billing_service.account_mask(user_phone)}. "
            f"{access.plan_name(access.plan_of_product(product_key))} на 30 дней, "
            f"{payment.amount_rub} ₽.{note}\n\n"
            "Оплата на странице ЮKassa, включу сразу после оплаты.",
            reply_markup={
                "inline_keyboard": [
                    [{"text": f"Оплатить {payment.amount_rub} ₽", "url": payment.confirmation_url}]
                ]
            },
        )
        return None
    if billing_service.wallet_of(product_key) == CreditWallet.LOOK:
        pack_name = f"{_looks(payment.credits)} (примерка образа)"
    else:
        pack_name = _tryons(payment.credits)
    await _send(
        s,
        chat_id,
        f"Аккаунт SWAP {billing_service.account_mask(user_phone)}\n\n"
        f"{pack_name} — {payment.amount_rub} ₽\n\nОплата на защищённой странице ЮKassa.\n"
        "Зачислю сразу после оплаты и напишу сюда.",
        reply_markup={
            "inline_keyboard": [
                [{"text": f"Оплатить {payment.amount_rub} ₽", "url": payment.confirmation_url}]
            ]
        },
    )
    return None
