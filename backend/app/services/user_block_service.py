"""user_block_service — блокировка + жалоба на пользователя (D-63, Play UGC compliance).

Block rows are directional (blocker → blocked) but enforcement is SYMMETRIC and silent:
a block in either direction removes the pair's items from each other's feed
(`pair_blocked_clause` in the feed WHERE), 404s their public profiles and blocks a new
request — the same anti-enum 404 as public_hidden, so «кто кого заблокировал» never leaks.
LIVE deals + their chat are deliberately untouched (BA FR-1.3/1.5): no auto-cancel, no
release — a block must never strand a hold or a scheduled meetup.

Reports feed the CRM queue (list/resolve below). Abuse brakes (per-reporter daily quota,
24h per-pair dedup) live in Valkey at the API edge, not here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, aliased

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import AdminAuditAction, UserReportReason, UserReportResolution
from app.models.user import User, is_admin_phone
from app.models.user_block import UserBlock
from app.models.user_report import UserReport
from app.services import audit_service

_settings = get_settings()


def pair_blocked_clause(
    user_id: int, other: int | ColumnElement[int] | InstrumentedAttribute[int]
) -> ColumnElement[bool]:
    """EXISTS over user_blocks in EITHER direction between `user_id` and `other` (an id or a
    column, e.g. Item.owner_id for the feed WHERE). Direction never surfaces to a client."""
    return exists().where(
        or_(
            (UserBlock.blocker_id == user_id) & (UserBlock.blocked_id == other),
            (UserBlock.blocker_id == other) & (UserBlock.blocked_id == user_id),
        )
    )


async def pair_blocked(session: AsyncSession, user_a: int, user_b: int) -> bool:
    """True if a block exists in either direction between the two users."""
    return bool(await session.scalar(select(pair_blocked_clause(user_a, user_b))))


async def _require_target(session: AsyncSession, target_id: int) -> User:
    """Shared block/report target validation. 404 for a truly-nonexistent id ONLY — a hidden
    (public_hidden) or soft-deleted target stays blockable/reportable («спрятался ≠
    неприкосновенен»)."""
    target = await session.get(User, target_id)
    # HR5 2026-10-19 (M-5): строка оператора CRM — не пользователь (R-56: админ-строки не
    # перечисляются), блокировать и жаловаться на неё не на что.
    if target is None or is_admin_phone(target.phone):
        raise AppError("not_found", "Пользователь не найден.", 404)
    return target


async def block(session: AsyncSession, *, blocker_id: int, target_id: int) -> None:
    """Block a user. Idempotent (ON CONFLICT DO NOTHING on the pair unique)."""
    if target_id == blocker_id:
        raise AppError("self_block", "Нельзя заблокировать себя.", 422)
    await _require_target(session, target_id)
    await session.execute(
        pg_insert(UserBlock)
        .values(blocker_id=blocker_id, blocked_id=target_id)
        .on_conflict_do_nothing(constraint="uq_user_block_pair")
    )
    await session.commit()


async def unblock(session: AsyncSession, *, blocker_id: int, target_id: int) -> None:
    """Remove MY block on target. Idempotent — no row is still 204 (nothing to reveal)."""
    await session.execute(
        delete(UserBlock).where(
            UserBlock.blocker_id == blocker_id, UserBlock.blocked_id == target_id
        )
    )
    await session.commit()


async def list_blocked(
    session: AsyncSession, *, blocker_id: int
) -> list[tuple[int, str | None, str | None]]:
    """MY block list, newest-first: (id, name, avatar KEY — presigned in the router). Only the
    outgoing direction — who blocked ME is never disclosed (anti-enum).

    Имя и аватар скрытого профиля (#41) и строки оператора CRM (R-56) не отдаются: иначе
    «заблокировать подряд по id → прочитать список» обходило оба запрета (HR5 2026-10-19, M-5).
    """
    rows = (
        await session.execute(
            select(User.id, User.name, User.avatar_url, User.public_hidden, User.phone)
            .join(UserBlock, UserBlock.blocked_id == User.id)
            .where(UserBlock.blocker_id == blocker_id)
            .order_by(UserBlock.id.desc())
        )
    ).all()
    out: list[tuple[int, str | None, str | None]] = []
    for uid, name, avatar, hidden, phone in rows:
        masked = bool(hidden) or is_admin_phone(phone)
        out.append((uid, None if masked else name, None if masked else avatar))
    return out


async def validate_report(
    session: AsyncSession,
    *,
    reporter_id: int,
    target_id: int,
    reason: UserReportReason,
    note: str | None,
) -> str | None:
    """Report pre-validation, run at the API edge BEFORE the Valkey dedup/quota (so a rejected
    request never burns the 24h pair window or the daily budget). Target validation mirrors
    block (404 only for a truly-nonexistent id); OTHER requires a note (the moderator can't act
    on a bare «другое»). Returns the cleaned note."""
    if target_id == reporter_id:
        raise AppError("self_report", "Нельзя пожаловаться на себя.", 422)
    await _require_target(session, target_id)
    cleaned = (note or "").strip() or None
    if reason == UserReportReason.OTHER and cleaned is None:
        raise AppError("note_required", "Опиши, что случилось — так мы разберёмся быстрее.", 422)
    return cleaned


async def validate_report_message(
    session: AsyncSession, *, reporter_id: int, target_id: int, message_id: int
) -> ChatMessage:
    """D-80: жалоба на КОНКРЕТНОЕ сообщение чата. Возвращает сообщение (для `source_deal_id`).

    Три условия, и все три отвечают одним 404, а не разными кодами: сообщение существует,
    жалующийся — участник той сделки, и автор сообщения именно тот, на кого жалуются. Разные
    коды позволили бы перебором выяснять, какие id сообщений существуют и кто их писал; тот же
    анти-энум, что у сделок в D-25.
    """
    msg = await session.get(ChatMessage, message_id)
    if msg is None or msg.sender_id != target_id:
        raise AppError("not_found", "Сообщение не найдено.", 404)
    deal = await session.get(Deal, msg.deal_id)
    if deal is None or reporter_id not in (deal.giver_id, deal.receiver_id):
        raise AppError("not_found", "Сообщение не найдено.", 404)
    return msg


async def create_report(
    session: AsyncSession,
    *,
    reporter_id: int,
    target_id: int,
    reason: UserReportReason,
    note: str | None,
    source_deal_id: int | None = None,
    source_message_id: int | None = None,
) -> None:
    """Append a report row for the CRM queue (inputs already validated by validate_report)."""
    session.add(
        UserReport(
            reporter_id=reporter_id,
            reported_user_id=target_id,
            reason=reason,
            note=note,
            source_deal_id=source_deal_id,
            source_message_id=source_message_id,
        )
    )
    await session.commit()


# ---- CRM queue (D-63): list open reports + resolve ------------------------------------------


@dataclass(frozen=True)
class UserReportRow:
    """One report for the CRM list. Avatars are storage KEYS (presigned in the router);
    `reporter_count` = UNIQUE reporters on this target in the same (open/resolved) scope —
    the primary sort key (many independent reporters ≈ real problem, D-63)."""

    id: int
    reporter_id: int
    reporter_name: str | None
    reporter_avatar: str | None
    target_id: int
    target_name: str | None
    target_avatar: str | None
    reason: UserReportReason
    note: str | None
    created_at: datetime
    reporter_count: int
    resolved_at: datetime | None
    resolution: UserReportResolution | None
    # D-80: жалоба из чата несёт якорь на сделку и на конкретное сообщение — модератор
    # открывает транскрипт сразу на нужном кадре, а не ищет его глазами.
    source_deal_id: int | None
    source_message_id: int | None


async def list_reports(
    sm: async_sessionmaker[AsyncSession], *, resolved: bool, limit: int, offset: int
) -> list[UserReportRow]:
    """The CRM queue. Sort: targets with MORE unique reporters first (brigade-independent
    signal of a real problem), then newest report. `resolved` mirrors the queue tab."""
    resolved_filter = (
        UserReport.resolved_at.is_not(None) if resolved else UserReport.resolved_at.is_(None)
    )
    per_target = (
        select(
            UserReport.reported_user_id.label("target_id"),
            func.count(func.distinct(UserReport.reporter_id)).label("reporter_count"),
        )
        .where(resolved_filter)
        .group_by(UserReport.reported_user_id)
        .subquery()
    )
    reporter = aliased(User)
    target = aliased(User)
    stmt = (
        select(
            UserReport,
            reporter.name,
            reporter.avatar_url,
            target.name,
            target.avatar_url,
            per_target.c.reporter_count,
        )
        .join(reporter, reporter.id == UserReport.reporter_id)
        .join(target, target.id == UserReport.reported_user_id)
        .join(per_target, per_target.c.target_id == UserReport.reported_user_id)
        .where(resolved_filter)
        .order_by(per_target.c.reporter_count.desc(), UserReport.id.desc())
        .limit(limit)
        .offset(offset)
    )
    async with sm() as session:
        rows = (await session.execute(stmt)).all()
    return [
        UserReportRow(
            id=report.id,
            reporter_id=report.reporter_id,
            reporter_name=r_name,
            reporter_avatar=r_avatar,
            target_id=report.reported_user_id,
            target_name=t_name,
            target_avatar=t_avatar,
            reason=report.reason,
            note=report.note,
            created_at=report.created_at,
            reporter_count=count,
            resolved_at=report.resolved_at,
            resolution=report.resolution,
            source_deal_id=report.source_deal_id,
            source_message_id=report.source_message_id,
        )
        for report, r_name, r_avatar, t_name, t_avatar, count in rows
    ]


async def resolve_report(
    sm: async_sessionmaker[AsyncSession],
    *,
    report_id: int,
    moderator_id: int,
    resolution: UserReportResolution,
    moderator_ip: str | None = None,
) -> None:
    """Moderator verdict, one-shot (replay of an already-resolved report → 409 — no silent
    re-judging, mirrors the D-59 no-relitigation stance). BANNED reuses the EXISTING D-22
    temp-ban mechanic: User.banned_until = now + fraud_ban_days (no new flag)."""
    async with sm() as session, session.begin():
        report = await session.get(UserReport, report_id, with_for_update=True)
        if report is None:
            raise AppError("not_found", "Жалоба не найдена.", 404)
        if report.resolved_at is not None:
            raise AppError("already_resolved", "Жалоба уже рассмотрена.", 409)
        report.resolved_at = datetime.now(UTC)
        report.resolved_by = moderator_id
        report.resolution = resolution
        if resolution == UserReportResolution.BANNED:
            await session.execute(
                update(User)
                .where(User.id == report.reported_user_id)
                .values(banned_until=datetime.now(UTC) + timedelta(days=_settings.fraud_ban_days))
            )
            # D-113: бан — необратимое для человека действие на 30 дней; в ТУ ЖЕ транзакцию,
            # иначе журнал разъедется с реальностью ровно в спорном случае.
            audit_service.record(
                session,
                AdminAuditAction.USER_BANNED,
                moderator_id=moderator_id,
                moderator_ip=moderator_ip,
                target_type="user",
                target_id=report.reported_user_id,
                reason=f"report:{report_id}",
                amount=_settings.fraud_ban_days,
            )
