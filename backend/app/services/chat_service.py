"""chat_service — deal chat (D-25). Access is scoped to the deal's two participants
(404 to anyone else, anti-enumeration). Writes allowed while the deal is live
(AGREED / GIVER_CONFIRMED / DISPUTED); terminal deals (COMPLETED / CANCELLED) are
read-only (422 on write). Reads are allowed in every status (history). Messages are
immutable — there is no edit/delete API. Persist-before-broadcast: the row commits,
then the router fans the WS event out to both participants.

D-80: к сообщению можно приложить одно фото (`ChatMessage.image_key`, приватный бакет).
Иммутабельность сообщения при этом сохраняется — удалить можно только сам объект, и только
модератору, строка остаётся с отметкой. Пока жалоба на сообщение не разобрана, фото не
отдаётся участникам (`blocked_message_ids`) — объект жив, он улика.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus
from app.models.user_report import UserReport
from app.services import analytics
from app.services.points_service import atomic

# System seed dropped into the chat the moment the giver accepts (deal → AGREED), so the
# first screen both sides see is actionable, not blank (UX start-gate, Sprint 5).
SEED_AGREED_TEXT = "Договоритесь, где и когда встретитесь. Вещь ждёт вас."

_WRITABLE = (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED, DealStatus.DISPUTED)


@dataclass(frozen=True)
class PostedMessage:
    id: int
    deal_id: int
    sender_id: int
    text: str | None
    created_at: datetime
    giver_id: int
    receiver_id: int
    image_key: str | None = None
    image_w: int | None = None
    image_h: int | None = None
    image_blurhash: str | None = None


def add_system_message(session: AsyncSession, deal_id: int, text: str) -> None:
    """Append a platform message (sender_id NULL). Runs in the caller's transaction."""
    session.add(
        ChatMessage(deal_id=deal_id, sender_id=None, text=text, created_at=datetime.now(UTC))
    )


def _assert_participant(deal: Deal | None, user_id: int) -> Deal:
    # 404 (not 403) so deal ids can't be enumerated to confirm a deal exists (D-25).
    if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
        raise AppError("not_found", "Сделка не найдена.", 404)
    return deal


def _assert_writable(deal: Deal) -> Deal:
    if deal.status not in _WRITABLE:
        raise AppError("deal_closed", "Сделка закрыта — чат доступен только для чтения.", 422)
    return deal


async def assert_can_write(session: AsyncSession, *, user_id: int, deal_id: int) -> Deal:
    """Дешёвая проверка ДО чтения тела запроса (D-80).

    Аплоад весит до 8 МБ, и тянуть его в память ради заведомо мёртвого запроса не нужно — как
    и жечь на нём бюджет rate-limit'а (принцип «отказ не стоит бюджета» из `enforce`). Это
    именно pre-check: авторитетная проверка статуса всё равно повторяется внутри транзакции,
    потому что между ней и коммитом сделка может стать терминальной.
    """
    return _assert_writable(_assert_participant(await session.get(Deal, deal_id), user_id))


async def post_message(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int, text: str
) -> PostedMessage:
    async with atomic(sm) as session:
        deal = _assert_writable(_assert_participant(await session.get(Deal, deal_id), user_id))
        now = datetime.now(UTC)
        msg = ChatMessage(deal_id=deal_id, sender_id=user_id, text=text, created_at=now)
        session.add(msg)
        await session.flush()  # assigns msg.id
        return PostedMessage(
            id=msg.id,
            deal_id=deal_id,
            sender_id=user_id,
            text=text,
            created_at=now,
            giver_id=deal.giver_id,
            receiver_id=deal.receiver_id,
        )


async def post_photo_message(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    deal_id: int,
    image_key: str,
    image_w: int,
    image_h: int,
    image_blurhash: str | None,
    caption: str | None,
    session_id: str | None = None,
) -> PostedMessage:
    """Сообщение с фото (D-80). Объект уже лежит в S3 — сюда приходит только его ключ.

    Статус сделки перепроверяется ЗДЕСЬ, под транзакцией: между pre-check'ом и этим моментом
    контрагент мог подтвердить передачу или отменить сделку. При 422 вызывающий обязан снести
    только что залитый объект (компенсация), иначе он останется сиротой.
    """
    async with atomic(sm) as session:
        deal = _assert_writable(_assert_participant(await session.get(Deal, deal_id), user_id))
        # Телеметрия едет в ТОЙ ЖЕ транзакции: событие существует ровно тогда, когда существует
        # сообщение. Ни ключа, ни ссылки, ни подписи в props — только роль и статус сделки
        # (D-60; прецедент try-on, где приватное фото едва не утекло в аналитику).
        analytics.emit(
            session,
            "chat_photo_sent",
            session_id=session_id,
            deal_id=deal_id,
            props={
                "role": "giver" if deal.giver_id == user_id else "receiver",
                "deal_status": deal.status.value,
                "has_caption": caption is not None,
            },
            actor=user_id,  # D-183
        )
        now = datetime.now(UTC)
        msg = ChatMessage(
            deal_id=deal_id,
            sender_id=user_id,
            text=caption,
            created_at=now,
            image_key=image_key,
            image_w=image_w,
            image_h=image_h,
            image_blurhash=image_blurhash,
        )
        session.add(msg)
        await session.flush()
        return PostedMessage(
            id=msg.id,
            deal_id=deal_id,
            sender_id=user_id,
            text=caption,
            created_at=now,
            giver_id=deal.giver_id,
            receiver_id=deal.receiver_id,
            image_key=image_key,
            image_w=image_w,
            image_h=image_h,
            image_blurhash=image_blurhash,
        )


async def list_messages(
    session: AsyncSession, *, user_id: int, deal_id: int, cursor: int | None, limit: int
) -> list[ChatMessage]:
    """Newest-first cursor page. Read access in ALL statuses (D-25) — guarded to participants."""
    _assert_participant(await session.get(Deal, deal_id), user_id)
    limit = min(max(limit, 1), 100)
    stmt = select(ChatMessage).where(ChatMessage.deal_id == deal_id)
    if cursor is not None:
        stmt = stmt.where(ChatMessage.id < cursor)
    stmt = stmt.order_by(ChatMessage.id.desc()).limit(limit)
    return list(await session.scalars(stmt))


async def blocked_message_ids(session: AsyncSession, message_ids: list[int]) -> set[int]:
    """Из переданных сообщений — те, чьи фото сейчас НЕ отдаются участникам (D-80).

    Блокировка держится, пока по сообщению есть хотя бы одна неразобранная жалоба. Считается
    запросом, а не денормализованным флагом: два конкурирующих отчёта, из которых один
    отклонён, флагом развести нельзя без гонки, а цена запроса — один EXISTS на страницу.

    Это НЕ удаление. Объект остаётся в хранилище и остаётся виден модератору: жалоба не должна
    быть способом стереть улику из спора.
    """
    if not message_ids:
        return set()
    rows = await session.scalars(
        select(UserReport.source_message_id).where(
            UserReport.source_message_id.in_(message_ids),
            UserReport.resolved_at.is_(None),
        )
    )
    return {mid for mid in rows if mid is not None}
