"""Жалоба на ответ Нити (волна 4, `18-wave4-spec.md` шаг 5).

Обязательна к выпуску для Google Play (политика ИИ-контента); Apple тоже ждёт механизм жалоб.
Жалоба — снимок: вопрос, ответ, образы словами, модель, версия промпта. Переживает «Очистить
переписку» 90 дней (решение владельца 21.10); удаление аккаунта обнуляет `user_id`. Фото из вопроса
в снимок не входит.

`body_health` — стоп-сигнал охранной метрики «ноль ответов про тело и здоровье»: сразу уведомление в
служебный бот (без текста — только номер жалобы).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import RateLimited
from app.models.enums import AdminAuditAction
from app.models.new_accent import StylistMessage, StylistReport
from app.services import audit_service

PER_DAY = 10


def _day_key(user_id: int) -> str:
    return f"rl:stylist:report:{user_id}:{int(time.time() // 86_400)}"


async def _take_quota(redis: Redis, user_id: int) -> None:
    """Не больше 10 жалоб в сутки — очередь CRM не заваливается. Valkey лежит — не держим: жалоба
    важнее потолка (пропустить её дороже, чем принять лишнюю)."""
    key = _day_key(user_id)
    try:
        pipe = redis.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, 2 * 86_400)
        count = int((await pipe.execute())[0])
    except RedisError:
        return
    if count > PER_DAY:
        raise RateLimited(3600)


def _looks_words(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for look in payload.get("looks") or ():
        out.append(
            {
                "members": [
                    {"word": m.get("word"), "role": m.get("role")}
                    for m in look.get("members") or ()
                ]
            }
        )
    line = payload.get("shop_line")
    if line:
        out.append({"shop_line": line.get("text")})
    return out


async def report(
    session: AsyncSession,
    redis: Redis,
    *,
    user_id: int,
    answer_id: int,
    reason: str,
    comment: str | None,
) -> tuple[StylistReport, bool]:
    """→ (жалоба, создана ли). Повтор на тот же ответ — та же жалоба, без новой строки."""
    answer = await session.scalar(
        select(StylistMessage).where(
            StylistMessage.id == answer_id,
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "nit",
            StylistMessage.status == "done",
        )
    )
    if answer is None:
        raise AppError("not_found", "Ответ не найден.", 404)
    existing = await session.scalar(
        select(StylistReport).where(
            StylistReport.user_id == user_id, StylistReport.message_id == answer_id
        )
    )
    if existing is not None:
        return existing, False
    await _take_quota(redis, user_id)
    p = answer.payload or {}
    question = await session.get(StylistMessage, int(p.get("reply_to") or 0))
    stmt = (
        pg_insert(StylistReport)
        .values(
            user_id=user_id,
            message_id=answer_id,
            reason=reason,
            comment=(comment or "").strip()[:300] or None,
            question_text=question.text if question is not None else None,
            answer_text=answer.text,
            answer_looks=_looks_words(p),
            model=p.get("model"),
            prompt_v=p.get("prompt_v"),
        )
        .on_conflict_do_nothing(
            index_elements=["user_id", "message_id"],
            index_where=StylistReport.user_id.is_not(None),
        )
        .returning(StylistReport.id)
    )
    new_id = await session.scalar(stmt)
    row = await session.scalar(
        select(StylistReport).where(
            StylistReport.user_id == user_id, StylistReport.message_id == answer_id
        )
    )
    if row is None:  # не бывает: строка только что вставлена или уже была
        raise AppError("not_found", "Жалоба не найдена.", 404)
    return row, new_id is not None


async def list_for_crm(
    session: AsyncSession,
    *,
    status: str | None,
    page: int,
    limit: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> tuple[list[StylistReport], int]:
    """Очередь CRM (5.3): по умолчанию новые, старые сверху — разбирают по порядку. Просмотр
    пишется в журнал CRM: в снимке переписка человека."""
    where = [StylistReport.status == (status or "new")]
    total = int(await session.scalar(select(func.count()).where(*where)) or 0)
    fresh = status in (None, "new")
    order = StylistReport.created_at.asc() if fresh else StylistReport.created_at.desc()
    rows = list(
        await session.scalars(
            select(StylistReport)
            .where(*where)
            .order_by(order, StylistReport.id)
            .offset((page - 1) * limit)
            .limit(limit)
        )
    )
    if rows:
        audit_service.record(
            session,
            AdminAuditAction.STYLIST_REPORT_VIEW,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="stylist_report",
            # Какие снимки видел модератор — id списком (security L-6, 22.10).
            reason=f"{status or 'new'}:{len(rows)}:" + ",".join(str(r.id) for r in rows),
        )
    return rows, total


async def resolve(
    session: AsyncSession,
    *,
    report_id: int,
    status: str,
    note: str | None,
    moderator_id: int,
    moderator_ip: str | None,
) -> StylistReport:
    """«Разобрано» / «Исправлено». Повторный разбор переписывает итог: модератор мог ошибиться
    кнопкой, а журнал хранит обе записи."""
    row = await session.get(StylistReport, report_id, with_for_update=True)
    if row is None:
        raise AppError("not_found", "Жалоба не найдена.", 404)
    row.status = status
    row.note = (note or "").strip()[:500] or None
    row.reviewed_by = moderator_id
    row.reviewed_at = datetime.now(UTC)
    audit_service.record(
        session,
        AdminAuditAction.STYLIST_REPORT_RESOLVED,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="stylist_report",
        target_id=report_id,
        reason=status,
    )
    return row


async def sweep(session: AsyncSession, settings: Settings) -> int:
    """Жалобы старше срока хранения (90 дней) — удалить."""
    cutoff = datetime.now(UTC) - timedelta(days=settings.stylist_report_keep_days)
    res = await session.execute(delete(StylistReport).where(StylistReport.created_at < cutoff))
    return int(res.rowcount or 0)  # type: ignore[attr-defined]
