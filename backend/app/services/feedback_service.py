"""feedback_service — «Написать нам» (D-72) + ответы команды (D-128).

Create (user-facing) · моя лента обращений + курсор прочтения · CRM triage (list / set-status /
reply).

No neuromoderation (single internal recipient — BA-gate). Status is forward-only; the transition
guard lives HERE so both the API and any future caller enforce it identically.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.enums import AdminAuditAction, FeedbackKind, FeedbackPlatform, FeedbackStatus
from app.models.feedback import Feedback
from app.models.feedback_reply import FeedbackReply
from app.models.user import User
from app.schemas.feedback import NO_AUTHOR_LABEL
from app.services import audit_service

# Forward-only ranking: a status may only move to a STRICTLY higher rank (BA-gate: DONE terminal,
# no reverse, no no-op re-set).
_STATUS_RANK: dict[FeedbackStatus, int] = {
    FeedbackStatus.NEW: 0,
    FeedbackStatus.SEEN: 1,
    FeedbackStatus.DONE: 2,
}
_OPEN_STATUSES = (FeedbackStatus.NEW, FeedbackStatus.SEEN)


async def create_feedback(
    session: AsyncSession,
    *,
    user_id: int,
    kind: FeedbackKind,
    text: str,
    app_version: str | None,
    platform: FeedbackPlatform | None,
) -> int:
    """Persist one feedback row (status defaults to NEW). Caller commits. Returns the new id."""
    fb = Feedback(user_id=user_id, kind=kind, text=text, app_version=app_version, platform=platform)
    session.add(fb)
    await session.flush()
    return fb.id


# ---- Моя лента обращений (D-128) -------------------------------------------------------------


@dataclass(frozen=True)
class ReplyRow:
    """Ответ команды глазами автора обращения. Автора СОЗНАТЕЛЬНО нет — см. D-128."""

    id: int
    text: str
    created_at: datetime


@dataclass(frozen=True)
class UserFeedbackRow:
    id: int
    kind: FeedbackKind
    text: str
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None
    replies: list[ReplyRow]
    has_unread_reply: bool


async def _replies_by_feedback(
    session: AsyncSession, feedback_ids: list[int]
) -> dict[int, list[FeedbackReply]]:
    """Ветки ответов одним запросом на всю страницу (иначе N+1 на каждое обращение)."""
    if not feedback_ids:
        return {}
    rows = (
        await session.scalars(
            select(FeedbackReply)
            .where(FeedbackReply.feedback_id.in_(feedback_ids))
            .order_by(FeedbackReply.id)
        )
    ).all()
    grouped: dict[int, list[FeedbackReply]] = {}
    for r in rows:
        grouped.setdefault(r.feedback_id, []).append(r)
    return grouped


async def list_user_feedback(
    session: AsyncSession, *, user_id: int, limit: int, offset: int
) -> list[UserFeedbackRow]:
    """Мои обращения, новые сверху. Offset-пагинация: это ИСТОРИЯ (короткая, дописывается сверху
    раз в несколько дней), а не лента — Notes §13.

    Квоты тут нет намеренно: `enforce_feedback_quota` висит только на отправке. Человек, упершийся
    в дневной лимит, обязан иметь возможность прочитать ответ — иначе наказание за флуд превращается
    в блокировку входящей почты (приёмочный критерий гейта).
    """
    rows = (
        await session.scalars(
            select(Feedback)
            .where(Feedback.user_id == user_id)
            .order_by(Feedback.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    grouped = await _replies_by_feedback(session, [fb.id for fb in rows])
    out: list[UserFeedbackRow] = []
    for fb in rows:
        replies = grouped.get(fb.id, [])
        out.append(
            UserFeedbackRow(
                id=fb.id,
                kind=fb.kind,
                text=fb.text,
                status=fb.status,
                created_at=fb.created_at,
                resolved_at=fb.resolved_at,
                replies=[ReplyRow(id=r.id, text=r.text, created_at=r.created_at) for r in replies],
                has_unread_reply=bool(replies) and replies[-1].id > fb.user_read_up_to,
            )
        )
    return out


async def mark_read(session: AsyncSession, *, user_id: int, feedback_id: int) -> None:
    """Сдвинуть курсор прочтения до последнего ответа. Идемпотентно (Notes #10).

    `GREATEST` вместо лока — как в `deal_service.mark_chat_read`: повторный или гоняющийся вызов
    не может откатить знак назад, значит точка «есть непрочитанное» не загорается заново сама
    собой. Денежной мутации нет, конверт уровня леджера не нужен.

    Чужое или несуществующее обращение → 404, а не 403: одинаковый ответ на оба случая не даёт
    перебором id узнать, какие обращения вообще существуют.
    """
    fb = await session.get(Feedback, feedback_id)
    if fb is None or fb.user_id != user_id:
        raise AppError("feedback_not_found", "Обращение не найдено.", 404)
    newest = (
        select(func.coalesce(func.max(FeedbackReply.id), 0))
        .where(FeedbackReply.feedback_id == feedback_id)
        .scalar_subquery()
    )
    # `user_id` в WHERE дублирует проверку владения на объекте выше — намеренно. Сейчас это
    # избыточно, но владение проверено на ОДНОЙ строке, а пишется по ОДНОМУ `id`: любой
    # рефакторинг, который уберёт ранний `get` (кэш, вынос проверки в зависимость, батч-вариант
    # ручки), молча превратит это в кросс-тенантную запись. Условие стоит одного индексного
    # сравнения (гейт-прогон 2026-08-30).
    await session.execute(
        update(Feedback)
        .where(Feedback.id == feedback_id, Feedback.user_id == user_id)
        .values({Feedback.user_read_up_to: func.greatest(Feedback.user_read_up_to, newest)})
    )


# ---- CRM ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AdminReplyRow:
    id: int
    text: str
    created_at: datetime
    author_id: int | None
    author_name: str


@dataclass(frozen=True)
class AdminFeedbackRow:
    id: int
    user_id: int
    user_name: str | None
    user_deleted: bool
    kind: FeedbackKind
    text: str
    app_version: str | None
    platform: FeedbackPlatform | None
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None
    replies: list[AdminReplyRow]


async def _admin_replies_by_feedback(
    session: AsyncSession, feedback_ids: list[int]
) -> dict[int, list[AdminReplyRow]]:
    """То же, что `_replies_by_feedback`, но с автором: в CRM он нужен для аудита «кто отвечал».
    LEFT JOIN обязателен — `author_id` обнуляется при удалении модератора (SET NULL), и INNER
    молча потерял бы такие ответы вместе с историей переписки."""
    if not feedback_ids:
        return {}
    rows = (
        await session.execute(
            select(FeedbackReply, User.name)
            .outerjoin(User, User.id == FeedbackReply.author_id)
            .where(FeedbackReply.feedback_id.in_(feedback_ids))
            .order_by(FeedbackReply.id)
        )
    ).all()
    grouped: dict[int, list[AdminReplyRow]] = {}
    for reply, author_name in rows:
        grouped.setdefault(reply.feedback_id, []).append(
            AdminReplyRow(
                id=reply.id,
                text=reply.text,
                created_at=reply.created_at,
                author_id=reply.author_id,
                author_name=author_name or NO_AUTHOR_LABEL,
            )
        )
    return grouped


async def list_feedback(
    sm: async_sessionmaker[AsyncSession],
    *,
    status: FeedbackStatus | None,
    kind: FeedbackKind | None,
    limit: int,
    offset: int,
) -> list[AdminFeedbackRow]:
    """CRM queue. No status → the OPEN queue (NEW+SEEN), mirroring /admin/user-reports'
    default-open behaviour. Newest-first.

    `deleted_at` тянется тем же джойном, что и имя: удаление аккаунта МЯГКОЕ, строка обращения
    его переживает, а вход человеку закрыт — модератор должен видеть, что писать некому (D-128).
    """
    async with sm() as session:
        stmt = select(Feedback, User.name, User.deleted_at).join(User, User.id == Feedback.user_id)
        if status is not None:
            stmt = stmt.where(Feedback.status == status)
        else:
            stmt = stmt.where(Feedback.status.in_(_OPEN_STATUSES))
        if kind is not None:
            stmt = stmt.where(Feedback.kind == kind)
        rows = (
            await session.execute(stmt.order_by(Feedback.id.desc()).limit(limit).offset(offset))
        ).all()
        replies = await _admin_replies_by_feedback(session, [fb.id for fb, _, _ in rows])
    return [
        AdminFeedbackRow(
            id=fb.id,
            user_id=fb.user_id,
            user_name=name,
            user_deleted=deleted_at is not None,
            kind=fb.kind,
            text=fb.text,
            app_version=fb.app_version,
            platform=fb.platform,
            status=fb.status,
            created_at=fb.created_at,
            resolved_at=fb.resolved_at,
            replies=replies.get(fb.id, []),
        )
        for fb, name, deleted_at in rows
    ]


async def set_status(
    sm: async_sessionmaker[AsyncSession], *, feedback_id: int, status: FeedbackStatus
) -> None:
    """Move a feedback row forward (NEW → SEEN → DONE). A non-forward move → 409. Stamps
    seen_at / resolved_at (the retention anchor)."""
    async with sm() as session, session.begin():
        fb = await session.get(Feedback, feedback_id, with_for_update=True)
        if fb is None:
            raise AppError("not_found", "Обращение не найдено.", 404)
        if _STATUS_RANK[status] <= _STATUS_RANK[fb.status]:
            raise AppError("invalid_transition", "Статус можно двигать только вперёд.", 409)
        now = datetime.now(UTC)
        if fb.seen_at is None:  # any forward move implies it was seen
            fb.seen_at = now
        if status == FeedbackStatus.DONE:
            fb.resolved_at = now
        fb.status = status


@dataclass(frozen=True)
class ReplyResult:
    """Что нужно роутеру после ответа: строка для CRM, адресат WS и итоговый статус."""

    reply_id: int
    feedback_id: int
    user_id: int
    created_at: datetime
    status: FeedbackStatus


async def add_reply(
    sm: async_sessionmaker[AsyncSession],
    *,
    feedback_id: int,
    author_id: int,
    text: str,
    moderator_ip: str | None = None,
) -> ReplyResult:
    """Ответ модератора одной транзакцией: вставка реплики + при необходимости NEW → SEEN.

    Ответ И ЕСТЬ просмотр — требовать до него отдельный клик «отметить просмотренным» значит
    гарантированно получить очередь, где статус врёт. Дальше по цепочке статус не двигаем:
    SEEN остаётся SEEN (разбор не окончен), DONE остаётся DONE.

    Ответ на закрытое (DONE) РАЗРЕШЁН осознанно: «дошли руки через неделю» — нормальный сценарий,
    а воскрешать закрытую строку в SEEN значило бы ломать forward-only и терять якорь ретеншна
    `resolved_at`. Цена — принятый риск D-128: ретеншн от позднего ответа не сдвигается.
    """
    async with sm() as session, session.begin():
        fb = await session.get(Feedback, feedback_id, with_for_update=True)
        if fb is None:
            raise AppError("not_found", "Обращение не найдено.", 404)
        reply = FeedbackReply(feedback_id=feedback_id, author_id=author_id, text=text)
        session.add(reply)
        await session.flush()
        # `created_at` — серверный default; после flush он ещё не в объекте (прецедент
        # deal_service:234). Часы БД, а не питоновские: ровно они упорядочивают ветку.
        await session.refresh(reply, ["created_at"])
        if fb.status is FeedbackStatus.NEW:
            fb.status = FeedbackStatus.SEEN
            if fb.seen_at is None:
                fb.seen_at = datetime.now(UTC)
        # D-113 (гейт-прогон 2026-08-30): все соседние НЕОБРАТИМЫЕ действия модератора журнал
        # пишут — бан, takedown, снятие фото из чужого чата, выдача доступа к посевному. Ответ
        # автору обращения не писал ничего, хотя он ровно такой же: доставленное человеку
        # сообщение не отзывается, а единственным следом было авторство `FeedbackReply.author_id`
        # — оно же обнуляется (`ondelete="SET NULL"`) при удалении учётки модератора, то есть
        # именно в том случае, ради которого журнал и заводился.
        #
        # В ТОЙ ЖЕ транзакции, что и вставка (инвариант `audit_service`), поэтому запись живёт
        # здесь, а не в роутере: сессию держит эта функция, подсунуть строку снаружи некуда.
        # `reason` пустой намеренно — текст ответа лежит в `feedback_replies` со своим окном
        # (180 дней), копировать его в журнал на 3 года значило бы удлинить хранение молча.
        audit_service.record(
            session,
            AdminAuditAction.FEEDBACK_REPLIED,
            moderator_id=author_id,
            moderator_ip=moderator_ip,
            target_type="feedback",
            target_id=feedback_id,
        )
        return ReplyResult(
            reply_id=reply.id,
            feedback_id=feedback_id,
            user_id=fb.user_id,
            created_at=reply.created_at,
            status=fb.status,
        )
