"""D-113: запись в журнал привилегированных действий (`AdminAuditLog`).

Одна точка записи на всё приложение. Отдельный модуль, а не метод в `admin_service`, потому что
писать в журнал должны и обработчики вне админского роутера (takedown вызывается из `deal_service`,
бан — из `user_block_service`), а тянуть туда весь admin-слой незачем.

Инварианты:
  · пишем в ТУ ЖЕ транзакцию, что и само действие — иначе журнал разъедется с реальностью ровно в
    тех случаях, когда он нужен (действие прошло, запись потерялась, или наоборот);
  · никогда не роняем действие из-за журнала — но и не глотаем ошибку молча (см. `record`);
  · `reason` режем по длине ДО вставки, а не полагаемся на БД: превышение должно приводить к
    усечённой записи, а не к 500 на действии модератора.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.admin_audit_log import REASON_MAX_LEN, AdminAuditLog
from app.models.enums import AdminAuditAction

_log = logging.getLogger("swap.audit")


def record(
    session: AsyncSession,
    action: AdminAuditAction,
    *,
    moderator_id: int | None,
    moderator_ip: str | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    reason: str | None = None,
    amount: int | None = None,
    balance_before: int | None = None,
    balance_after: int | None = None,
) -> None:
    """Добавить строку журнала в ОТКРЫТУЮ транзакцию вызывающего.

    Не async и без commit'а намеренно: запись обязана попасть в ту же транзакцию, что и само
    действие. Свой commit здесь означал бы «действие откатилось, а запись о нём осталась» — то
    есть журнал, которому нельзя верить, что хуже отсутствующего.
    """
    session.add(
        AdminAuditLog(
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            action=action,
            target_type=target_type,
            target_id=target_id,
            reason=(reason.strip()[:REASON_MAX_LEN] or None) if reason else None,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
        )
    )
    # Дублируем в обычный лог: он читается в реальном времени (Loki/дамп), журнал — задним числом.
    # ПД в строку не кладём — только идентификаторы.
    _log.info(
        "audit: mod=%s %s %s:%s amount=%s",
        moderator_id,
        action.value,
        target_type,
        target_id,
        amount,
    )
