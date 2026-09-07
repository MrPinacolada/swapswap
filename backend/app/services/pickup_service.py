"""pickup_service (D-78) — заявки «Заберём и выложим сами»: приём с публичной формы + разбор
в CRM (list/set-status).

Гард переходов живёт ЗДЕСЬ, а не в роутере: и публичный контур, и админка, и будущий воркер
обязаны двигать статус одинаково.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.enums import PickupItemsEstimate, PickupRequestStatus
from app.models.pickup_request import PickupRequest
from app.models.user import User
from app.services.acquisition_service import UtmMarks

# Forward-only ранги (паттерн feedback_service._STATUS_RANK). DECLINED в шкале НЕТ: он не
# «дальше по маршруту», а выход вбок из любой живой стадии — проверяется отдельной веткой.
_STATUS_RANK: dict[PickupRequestStatus, int] = {
    PickupRequestStatus.NEW: 0,
    PickupRequestStatus.CONTACTED: 1,
    PickupRequestStatus.SCHEDULED: 2,
    PickupRequestStatus.COMPLETED: 3,
}
_TERMINAL = (PickupRequestStatus.COMPLETED, PickupRequestStatus.DECLINED)
OPEN_STATUSES = (
    PickupRequestStatus.NEW,
    PickupRequestStatus.CONTACTED,
    PickupRequestStatus.SCHEDULED,
)

# Без похожих глифов (0/O, 1/I/l): номер обращения диктуют голосом по телефону — «ноль или
# буква О?» на каждом созвоне дороже, чем два бита энтропии.
_REF_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_REF_LEN = 8
_REF_ATTEMPTS = 5


def generate_public_ref() -> str:
    """Номер обращения. Не связан с id: по публичному id считался бы поток заявок."""
    return "".join(secrets.choice(_REF_ALPHABET) for _ in range(_REF_LEN))


async def create_request(
    session: AsyncSession,
    *,
    contact_name: str,
    phone: str,
    city: str,
    district: str | None,
    items_estimate: PickupItemsEstimate,
    comment: str | None,
    captcha_unavailable: bool,
    ym_client_id: str | None = None,
    utm: UtmMarks | None = None,
) -> str:
    """Сохранить заявку (status=NEW). Commit — за вызывающим. Возвращает public_ref."""
    for attempt in range(_REF_ATTEMPTS):
        ref = generate_public_ref()
        try:
            # Savepoint: коллизия ref'а (40 бит энтропии — практически невозможна, но unique-
            # индекс на неё есть) откатывает ТОЛЬКО вставку, внешняя транзакция остаётся живой.
            async with session.begin_nested():
                session.add(
                    PickupRequest(
                        public_ref=ref,
                        contact_name=contact_name,
                        phone=phone,
                        city=city,
                        district=district,
                        items_estimate=items_estimate,
                        comment=comment,
                        captcha_unavailable=captcha_unavailable,
                        ym_client_id=ym_client_id,
                        # P2.4: метки кампании визита, если лендинг их приложил. Пустой набор
                        # (заявка без меток, старый кэш лендинга) лид не блокирует - все
                        # колонки nullable.
                        **(utm.as_columns() if utm is not None else {}),
                    )
                )
                await session.flush()
        except IntegrityError:
            if attempt == _REF_ATTEMPTS - 1:
                raise
            continue
        return ref
    raise AppError("pickup_ref_exhausted", "Не получилось отправить. Попробуй ещё раз.", 500)


async def find_recent_by_phone(session: AsyncSession, *, phone: str, hours: int) -> str | None:
    """public_ref ОТКРЫТОЙ заявки с этого номера за последние N часов, иначе None.

    Дедуп по БД, а не по Valkey: повторный тап и сетевой ретрай — это ровно та ситуация, где
    кэш мог только что перезапуститься. Отдельный idempotency-key не заводим: номер телефона в
    24-часовом окне — естественный ключ этой формы.

    Закрытые заявки в окно НЕ попадают (ревью D-78): модератор отклонил «не наш город», человек
    через час подал заново с правильным — прежняя версия отвечала «принято» тем же тикетом, а в
    базу ничего не клала. Модератор не видел новой заявки, заявитель считал, что всё ушло.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    ref: str | None = await session.scalar(
        select(PickupRequest.public_ref)
        .where(
            PickupRequest.phone == phone,
            PickupRequest.created_at >= cutoff,
            PickupRequest.status.in_(OPEN_STATUSES),
        )
        .order_by(PickupRequest.id.desc())
        .limit(1)
    )
    return ref


@dataclass(frozen=True)
class AdminPickupRow:
    id: int
    public_ref: str
    contact_name: str
    phone: str
    city: str
    district: str | None
    items_estimate: PickupItemsEstimate
    comment: str | None
    status: PickupRequestStatus
    captcha_unavailable: bool
    # Заявку подают без авторизации, поэтому связь с аккаунтом — не колонка, а совпадение
    # телефона на момент чтения (модератору важно: «она уже поставила приложение?»).
    matched_user_id: int | None
    matched_user_name: str | None
    created_at: datetime
    contacted_at: datetime | None
    scheduled_for: datetime | None
    resolved_at: datetime | None
    decline_reason: str | None


async def list_requests(
    sm: async_sessionmaker[AsyncSession],
    *,
    status: PickupRequestStatus | None,
    city: str | None,
    limit: int,
    offset: int,
) -> list[AdminPickupRow]:
    """Очередь CRM. Без `status` — ОТКРЫТАЯ очередь (NEW+CONTACTED+SCHEDULED), как у
    /admin/feedback и /admin/user-reports. Newest-first."""
    async with sm() as session:
        stmt = select(PickupRequest, User.id, User.name).outerjoin(
            User, User.phone == PickupRequest.phone
        )
        if status is not None:
            stmt = stmt.where(PickupRequest.status == status)
        else:
            stmt = stmt.where(PickupRequest.status.in_(OPEN_STATUSES))
        if city:
            # Регистронезависимо: город приходит свободным текстом (лендинг сегодня, оператор
            # завтра), «казань» и «Казань» — один город.
            stmt = stmt.where(func.lower(PickupRequest.city) == city.strip().lower())
        rows = (
            await session.execute(
                stmt.order_by(PickupRequest.id.desc()).limit(limit).offset(offset)
            )
        ).all()
    return [
        AdminPickupRow(
            id=req.id,
            public_ref=req.public_ref,
            contact_name=req.contact_name,
            phone=req.phone,
            city=req.city,
            district=req.district,
            items_estimate=req.items_estimate,
            comment=req.comment,
            status=req.status,
            captcha_unavailable=req.captcha_unavailable,
            matched_user_id=user_id,
            matched_user_name=user_name,
            created_at=req.created_at,
            contacted_at=req.contacted_at,
            scheduled_for=req.scheduled_for,
            resolved_at=req.resolved_at,
            decline_reason=req.decline_reason,
        )
        for req, user_id, user_name in rows
    ]


async def set_status(
    sm: async_sessionmaker[AsyncSession],
    *,
    request_id: int,
    status: PickupRequestStatus,
    decline_reason: str | None = None,
    scheduled_for: datetime | None = None,
) -> None:
    """Двинуть заявку вперёд (NEW → CONTACTED → SCHEDULED → COMPLETED) либо отказать
    (DECLINED из любого нетерминального). Не-форвард или переход из терминального → 409.

    Исключение — ПЕРЕНОС ВИЗИТА (ревью D-78): `SCHEDULED → SCHEDULED` разрешён, если пришла
    новая дата. Дата визита это данные, а не статус, а записать её можно было только в момент
    одноразового перехода: промахнулся или клиент попросил перенести — и исправить нечем.
    Дата в прошлом отбивается: назначить визит на вчера нельзя, это опечатка.
    """
    async with sm() as session, session.begin():
        req = await session.get(PickupRequest, request_id, with_for_update=True)
        if req is None:
            raise AppError("not_found", "Заявка не найдена.", 404)
        if req.status in _TERMINAL:
            raise AppError("invalid_transition", "Статус можно двигать только вперёд.", 409)
        now = datetime.now(UTC)
        if status is PickupRequestStatus.DECLINED:
            reason = (decline_reason or "").strip()
            if not reason:
                raise AppError("decline_reason_required", "Укажи причину отказа.", 422)
            # Причина — единственное свободное поле модератора, и оно узкое СПЕЦИАЛЬНО: в
            # широкую заметку неизбежно попал бы точный адрес, который мы обещали не хранить.
            req.decline_reason = reason[:200]
            req.resolved_at = now
        else:
            reschedule = (
                status is PickupRequestStatus.SCHEDULED
                and req.status is PickupRequestStatus.SCHEDULED
                and scheduled_for is not None
            )
            if not reschedule and _STATUS_RANK[status] <= _STATUS_RANK[req.status]:
                raise AppError("invalid_transition", "Статус можно двигать только вперёд.", 409)
            # Любой шаг вперёд по маршруту означает, что созвон уже был (в CONTACTED его
            # ставят явно, в SCHEDULED/COMPLETED — задним числом: договориться о визите, не
            # позвонив, нельзя). У DECLINED этого штампа нет: отказать можно и не набирая номер.
            if req.contacted_at is None:
                req.contacted_at = now
            if status is PickupRequestStatus.SCHEDULED:
                if scheduled_for is None:
                    raise AppError("visit_date_required", "Укажи дату и время визита.", 422)
                # Наивную дату трактуем как UTC (колонка tz-aware): БД везде в UTC.
                when = (
                    scheduled_for
                    if scheduled_for.tzinfo is not None
                    else scheduled_for.replace(tzinfo=UTC)
                )
                if when < now:
                    raise AppError("visit_date_past", "Дата визита уже прошла.", 422)
                req.scheduled_for = when
            if status is PickupRequestStatus.COMPLETED:
                req.resolved_at = now
        req.status = status
