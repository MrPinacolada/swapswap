"""Раздел «Люди» в CRM (owner 2026-08-23): карточка пользователя и бан.

Бан — `User.banned_until = now + N дней`, отдельного флага нет (D-22).

⚠️ ЧТО БАН ДЕЛАЕТ И ЧЕГО НЕ ДЕЛАЕТ — читать до того, как на него полагаться.
Забаненный НЕ МОЖЕТ: гонять примерку и распознавание, пополнять баланс, класть вещи в гардероб
(всё это за `ActiveUser`); его отключает от WebSocket.
Забаненный ВСЁ ЕЩЁ МОЖЕТ: войти в приложение, листать ленту, править профиль. Это не упущение, а
граница D-22: бан отнимает ДЕЙСТВИЯ, а не вход. Понадобится «выкинуть насовсем» — это другая
ручка (бамп `token_version` + проверка в `get_current_user`), и заводить её надо осознанно, а не
тихо расширив эту.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.models.enums import AdminAuditAction, TelegramLinkState
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.services import audit_service

# Потолок бана. 365 дней — не «почти навсегда», а граница здравого смысла: всё, что дольше,
# по смыслу уже удаление аккаунта, и делать это опечаткой в поле ввода нельзя.
_MAX_BAN_DAYS = 365


@dataclass(frozen=True)
class UserRow:
    """Строка списка. Полей ровно столько, сколько нужно, чтобы человека УЗНАТЬ и решить, открывать
    ли карточку, — остальное живёт в карточке."""

    id: int
    phone: str
    name: str | None
    city: str | None
    district: str | None
    created_at: datetime
    banned_until: datetime | None
    is_moderator: bool
    deleted_at: datetime | None
    # Состояние Telegram-бота: 'ACTIVE' — бот пишет, 'BLOCKED' — человек заблокировал бота,
    # 'DISABLED' — отвязал сам (или чат ушёл к другому аккаунту), None — не подключал никогда.
    # Это НЕ то же, что `telegram_consent`: там про уведомления, здесь про сам канал.
    tg: str | None


@dataclass(frozen=True)
class UserFull:
    row: UserRow
    consent_given_at: datetime | None
    geo_consent: bool
    trans_border_consent: bool
    telegram_consent: bool
    acq_source: str | None
    acq_campaign: str | None


def _tg_state(state: TelegramLinkState | None, chat_id: int | None) -> str | None:
    """ACTIVE без chat_id — это не подключение, а огрызок строки после релинка чата к другому
    аккаунту. Считать его живым значило бы завышать число подключений ровно там, где владелец
    смотрит на цифру, чтобы принять решение."""
    if state is None:
        return None
    if state == TelegramLinkState.ACTIVE and chat_id is None:
        return TelegramLinkState.DISABLED.value
    return state.value


def _row(u: User, tg_state: TelegramLinkState | None = None, tg_chat: int | None = None) -> UserRow:
    return UserRow(
        id=u.id,
        phone=u.phone,
        name=u.name,
        city=u.city,
        district=u.district,
        created_at=u.created_at,
        banned_until=u.banned_until,
        is_moderator=u.is_moderator,
        deleted_at=u.deleted_at,
        tg=_tg_state(tg_state, tg_chat),
    )


async def list_users(
    sm: async_sessionmaker[AsyncSession],
    *,
    limit: int,
    offset: int,
    q: str | None = None,
    banned_only: bool = False,
    include_staff: bool = False,
    tg_only: bool = False,
) -> list[UserRow]:
    """Список людей, новыми вперёд.

    Поиск сразу по трём полям — номер, имя, id. Так ищет живой человек: он приходит либо из
    переписки в поддержке (номер), либо из жалобы (id), либо помнит имя. Разводить это на три
    отдельных фильтра значило бы заставлять его каждый раз выбирать, что он знает.

    Строки операторов CRM (`admin:{login}`, D-139) по умолчанию СПРЯТАНЫ: они наши, а не люди, и
    в списке только шум. Тумблер `include_staff` их возвращает.
    """
    # LEFT JOIN, а не подзапрос: связь 1:1 (user_id — первичный ключ привязки), и джойн отдаёт
    # сразу и состояние, и chat_id — без него «ACTIVE» нельзя отличить от огрызка после релинка.
    stmt = select(User, TelegramLink.state, TelegramLink.chat_id).outerjoin(
        TelegramLink, TelegramLink.user_id == User.id
    )
    if q:
        term = q.strip()
        pattern = f"%{term}%"
        conds: list[ColumnElement[bool]] = [User.phone.ilike(pattern), User.name.ilike(pattern)]
        # По id — ТОЧНОЕ совпадение, не подстрока. Подстрокой «2» вытаскивала и пользователя №2,
        # и всех, у кого двойка есть в номере, — то есть поиск по id из жалобы возвращал мусор
        # и ровно тем был бесполезен. Строкой id ищут, когда знают его целиком.
        if term.isdigit() and len(term) <= 18:
            conds.append(User.id == int(term))
        stmt = stmt.where(or_(*conds))
    if banned_only:
        stmt = stmt.where(User.banned_until.is_not(None), User.banned_until > datetime.now(UTC))
    if not include_staff:
        stmt = stmt.where(User.phone.not_like("admin:%"))
    if tg_only:
        stmt = stmt.where(
            TelegramLink.state == TelegramLinkState.ACTIVE, TelegramLink.chat_id.is_not(None)
        )
    stmt = stmt.order_by(User.created_at.desc()).limit(limit).offset(offset)
    async with sm() as session:
        rows = (await session.execute(stmt)).all()
    return [_row(u, tg_state, tg_chat) for u, tg_state, tg_chat in rows]


async def get_user(sm: async_sessionmaker[AsyncSession], user_id: int) -> UserFull:
    stmt = (
        select(User, TelegramLink.state, TelegramLink.chat_id)
        .outerjoin(TelegramLink, TelegramLink.user_id == User.id)
        .where(User.id == user_id)
    )
    async with sm() as session:
        row = (await session.execute(stmt)).first()
    if row is None:
        raise AppError("not_found", "Пользователь не найден.", 404)
    u, tg_state, tg_chat = row
    return UserFull(
        row=_row(u, tg_state, tg_chat),
        consent_given_at=u.consent_given_at,
        geo_consent=u.geo_consent,
        trans_border_consent=u.trans_border_consent,
        telegram_consent=u.telegram_consent,
        acq_source=u.acq_source,
        acq_campaign=u.acq_campaign,
    )


async def set_ban(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    moderator_id: int,
    days: int | None,
    reason: str | None = None,
    moderator_ip: str | None = None,
) -> datetime | None:
    """Забанить на `days` дней либо снять бан (`days=None`). Возвращает новый `banned_until`.

    Журналируются ОБА направления, и это отступление от правила «в журнал только необратимое»
    (см. `AdminAuditAction`). Причина: снятие бана — единственное здесь действие, которое УБИРАЕТ
    защиту площадки, а вопрос «кто и когда вернул этого человека» встаёт ровно тогда же, когда и
    «кто его забанил». По той же логике у ключей доступа пишется выключение, а не включение.
    """
    if days is not None and not 1 <= days <= _MAX_BAN_DAYS:
        raise AppError("bad_ban_days", f"Срок бана — от 1 до {_MAX_BAN_DAYS} дней.", 422)

    async with sm() as session, session.begin():
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AppError("not_found", "Пользователь не найден.", 404)
        # Модератор ходит в CRM по паролю и ключу, а не по `banned_until`, поэтому бан его бы не
        # выкинул — но отнял бы у него приложение. Это всегда промах пальцем, а не намерение.
        if user.is_moderator and days is not None:
            raise AppError("cannot_ban_moderator", "Модератора банить нельзя.", 409)
        if user.deleted_at is not None and days is not None:
            raise AppError("user_deleted", "Аккаунт уже удалён — банить нечего.", 409)

        until = datetime.now(UTC) + timedelta(days=days) if days is not None else None
        user.banned_until = until
        audit_service.record(
            session,
            AdminAuditAction.USER_BANNED if days is not None else AdminAuditAction.USER_UNBANNED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="user",
            target_id=user_id,
            reason=reason or "crm:users",
            amount=days,
        )
    return until


@dataclass(frozen=True)
class TelegramStats:
    """Сколько людей реально достижимы через бота — и сколько его потеряли.

    Одной цифрой «сколько привязок» на этот вопрос не ответить: привязка, которую человек
    заблокировал, в базе остаётся, и суммарный счётчик рос бы вечно, показывая охват, которого
    нет. Поэтому три числа врозь: живые, заблокировавшие, отвязавшиеся.
    """

    users_total: int
    active: int
    blocked: int
    disabled: int


async def telegram_stats(sm: async_sessionmaker[AsyncSession]) -> TelegramStats:
    """Считаем по ЖИВЫМ людям: операторы CRM и удалённые из знаменателя исключены, иначе доля
    подключений тихо занижается на наших же строки и на тех, кого уже нет."""
    real = (User.phone.not_like("admin:%"), User.deleted_at.is_(None))
    linked_active = (
        TelegramLink.state == TelegramLinkState.ACTIVE,
        TelegramLink.chat_id.is_not(None),
    )
    stmt = (
        select(
            func.count(User.id),
            func.count(User.id).filter(*linked_active),
            func.count(User.id).filter(TelegramLink.state == TelegramLinkState.BLOCKED),
            func.count(User.id).filter(
                or_(
                    TelegramLink.state == TelegramLinkState.DISABLED,
                    and_(
                        TelegramLink.state == TelegramLinkState.ACTIVE,
                        TelegramLink.chat_id.is_(None),
                    ),
                )
            ),
        )
        .outerjoin(TelegramLink, TelegramLink.user_id == User.id)
        .where(*real)
    )
    async with sm() as session:
        total, active, blocked, disabled = (await session.execute(stmt)).one()
    return TelegramStats(users_total=total, active=active, blocked=blocked, disabled=disabled)
