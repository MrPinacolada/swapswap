"""D-88: управление адресатами служебных уведомлений из CRM.

Отдельный модуль от `ops_notify`: там — отправка (её дёргают продуктовые флоу), здесь —
администрирование (его дёргает только CRM за `ModeratorUser`). Смешивать нельзя, иначе
однажды из продуктового кода вызовется что-нибудь админское.
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import OpsNotifyTargetKind, TelegramLinkState
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.telegram_link import TelegramLink
from app.models.user import User


async def search_candidates(
    session: AsyncSession, *, q: str | None, limit: int = 20
) -> list[tuple[User, bool]]:
    """Кандидаты в адресаты: люди с ЖИВОЙ привязкой бота, с поиском по имени и телефону.

    Показываем всех привязанных, а не только модераторов, — иначе поиск выглядит сломанным
    («я же знаю, что он привязал бота»). Но добавить можно только модератора, и второй элемент
    кортежа говорит интерфейсу, почему кнопка неактивна.

    Причина не техническая. Человек привязывал бота ПОД СВОИ коды входа и свои сделки (Цель 9
    согласия). Служебный поток об активности платформы — другая цель обработки, и слать его в
    чужой личный чат нельзя без отдельного согласия; вдобавок в таком потоке живут ПД третьих
    лиц, у которых согласия на раскрытие постороннему нет вообще (legal-гейт). Модератор —
    лицо, допущенное к обработке, и для него это служебная переписка, а не рассылка.
    """
    stmt = (
        select(User)
        .join(TelegramLink, TelegramLink.user_id == User.id)
        .where(
            TelegramLink.state == TelegramLinkState.ACTIVE,
            TelegramLink.chat_id.is_not(None),
            User.telegram_consent.is_(True),
            User.deleted_at.is_(None),
        )
        .order_by(User.is_moderator.desc(), User.id)
        .limit(limit)
    )
    if q:
        needle = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(User.name).like(needle), User.phone.like(needle)))
    users = list(await session.scalars(stmt))
    return [(u, bool(u.is_moderator)) for u in users]


async def add_moderator_target(
    session: AsyncSession, *, user_id: int, created_by: int
) -> OpsNotifyTarget:
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise AppError("user_not_found", "Пользователь не найден.", 404)
    if not user.is_moderator:
        raise AppError(
            "target_not_moderator",
            "Служебные уведомления можно слать только модератору: человек привязывал бота "
            "под свои коды входа, а не под операционку платформы. Сделай его модератором, "
            "если он правда работает с заявками.",
            403,
        )
    if not user.telegram_consent:
        raise AppError(
            "target_no_consent", "У этого человека выключены уведомления в профиле.", 409
        )
    link = await session.get(TelegramLink, user_id)
    if link is None or link.state != TelegramLinkState.ACTIVE or not link.chat_id:
        raise AppError("target_no_link", "У этого человека не привязан бот.", 409)
    if await session.scalar(select(OpsNotifyTarget.id).where(OpsNotifyTarget.user_id == user_id)):
        raise AppError("target_exists", "Этот адресат уже добавлен.", 409)

    target = OpsNotifyTarget(
        kind=OpsNotifyTargetKind.MODERATOR, user_id=user_id, created_by=created_by
    )
    session.add(target)
    await session.flush()
    return target


async def get_target(session: AsyncSession, target_id: int) -> OpsNotifyTarget:
    target = await session.get(OpsNotifyTarget, target_id)
    if target is None:
        raise AppError("target_not_found", "Адресат не найден.", 404)
    return target
