"""Разовый добор бэклога B-85: вещи аккаунтов, удалённых ДО правки 2026-07-13.

`delete_account` с той даты закрывает открытые вещи уходящего владельца (REJECTED, «Владелец
удалил аккаунт.»). Но это разовая подчистка В МОМЕНТ удаления, а не инвариант: все, кто удалился
раньше, остались с живыми вещами в базе, и повторно `delete_account` по ним уже не отработает —
там идемпотентный ранний выход по `deleted_at`. Читающие ручки (лента, карточка, публичный
профиль) с B-85 фильтруют такие вещи сами, так что человек их не увидит; этот скрипт добирает
САМИ СТРОКИ, чтобы данные перестали противоречить смыслу.

Почему скрипт, а не миграция и не воркер. Alembic-ревизия применяется автоматически на деплое,
одинаково на всех окружениях и без глаз — а здесь правка ЧУЖИХ пользовательских данных, у части
которых сбоку висит журнал баллов (D-07, append-only: снять вещь со сделки значит оставить
замороженный холд без штатного пути размораживания). Поэтому: руками, владельцем, сначала
`--estimate`, и опасное ведро скрипт не трогает вовсе — печатает списком, решение за человеком.

Запуск — из терминала backend-контейнера (Coolify, WORKDIR /app), env тот же, что у бэкенда:

    python -m app.scripts.close_orphan_items --estimate    # что нашлось, ноль записей
    python -m app.scripts.close_orphan_items               # закрыть безопасные

Идемпотентность: закрытая вещь получает терминальный REJECTED и в выборку кандидатов больше не
попадает (предикат — «статус не терминальный»), поэтому повторный прогон находит ноль безопасных
и печатает ровно тот же опасный список. Ни одной записи в журнал баллов скрипт не делает.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.deal import Deal
from app.models.enums import LIVE_DEAL_STATUSES, DealStatus, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.services.account_service import (
    ITEM_STATUSES_KEPT_ON_DELETE,
    owner_deleted_clause,
    retire_items_stmt,
    unpin_geo_stmt,
)


@dataclass(frozen=True)
class RiskyItem:
    """Вещь, которую скрипт НЕ трогает: по ней идёт живая сделка."""

    item_id: int
    item_title: str
    item_status: ItemStatus
    price_points: int | None
    owner_id: int
    deal_id: int
    deal_status: DealStatus
    receiver_id: int
    held_points: int  # Σ HOLD по этой сделке — реально замороженные баллы получателя
    committed_points: int  # D-97: цена, зарезервированная заявкой REQUESTED (холда ещё нет)


@dataclass
class Summary:
    candidates: int = 0  # всего вещей удалённых владельцев в живых статусах
    safe: int = 0  # из них без живой сделки
    closed: int = 0  # реально закрыто этим прогоном
    geo_unpinned: int = 0  # у скольких снята приватная точка самовывоза
    risky: list[RiskyItem] = field(default_factory=list)


# Что вообще считаем «живой вещью». Ровно тот же набор, который закрывает `delete_account`
# (терминальные статусы исключены его же константой) — иначе скрипт добирал бы не тот бэклог.
#
# ⚠️ Не только ACTIVE, хотя горячий случай именно он. Живая сделка переводит вещь в
# PENDING_ACCEPTANCE/RESERVED, поэтому у ACTIVE-вещи живой сделки не бывает по построению — и
# ведро «опасные», ради которого всё и затевалось (замороженные баллы, D-07), при выборке
# «только ACTIVE» оказалось бы пустым всегда. Ищем весь живой сток, разделяем по сделкам.
def _candidate_where() -> list[Any]:
    return [
        Item.status.not_in(ITEM_STATUSES_KEPT_ON_DELETE),
        owner_deleted_clause(Item.owner_id),
    ]


def _has_live_deal() -> ColumnElement[bool]:
    """EXISTS «по этой вещи идёт живая сделка». Одна форма на ДВА места: классификацию в `_scan`
    (там она outer-join'ом, чтобы вытащить саму сделку в отчёт) и гард в UPDATE (см. `run`)."""
    return exists().where((Deal.item_id == Item.id) & Deal.status.in_(LIVE_DEAL_STATUSES))


async def _held_by_deal(session: AsyncSession, deal_ids: list[int]) -> dict[int, int]:
    """Σ замороженных баллов по каждой сделке. Зеркалит `points_service.get_balance_detail`:
    заморожено = −Σ amount по строкам HOLD этой сделки (HOLD отрицателен). RELEASE в живой сделке
    быть не может — он её и закрывает."""
    if not deal_ids:
        return {}
    rows = await session.execute(
        select(PT.related_deal_id, func.coalesce(func.sum(-PT.amount), 0))
        .where(PT.related_deal_id.in_(deal_ids), PT.type == PointsTxType.HOLD)
        .group_by(PT.related_deal_id)
    )
    return {int(did): int(total) for did, total in rows if did is not None}


async def _scan(session: AsyncSession) -> tuple[Summary, list[int]]:
    """Разложить кандидатов на безопасных (id к закрытию) и опасных (в сводку, руками). Ни одной
    записи — эту же функцию использует `--estimate`."""
    summary = Summary()
    rows = (
        await session.execute(
            select(Item, Deal)
            .outerjoin(
                Deal,
                (Deal.item_id == Item.id) & Deal.status.in_(LIVE_DEAL_STATUSES),
            )
            .where(*_candidate_where())
            .order_by(Item.id)
        )
    ).all()
    summary.candidates = len({item.id for item, _deal in rows})
    safe_ids: list[int] = []
    risky_deals: list[tuple[Item, Deal]] = []
    for item, deal in rows:
        if deal is None:
            safe_ids.append(item.id)
        else:
            risky_deals.append((item, deal))
    summary.safe = len(safe_ids)
    held = await _held_by_deal(session, [deal.id for _item, deal in risky_deals])
    summary.risky = [
        RiskyItem(
            item_id=item.id,
            item_title=item.title,
            item_status=item.status,
            price_points=item.price_points,
            owner_id=item.owner_id,
            deal_id=deal.id,
            deal_status=deal.status,
            receiver_id=deal.receiver_id,
            held_points=held.get(deal.id, 0),
            # D-97: у REQUESTED холда ещё нет, но цена уже занята овер-коммит-гардом — для
            # владельца это тоже «заняты баллы», и молчать про это нельзя.
            committed_points=(item.price_points or 0 if deal.status == DealStatus.REQUESTED else 0),
        )
        for item, deal in risky_deals
    ]
    return summary, safe_ids


async def run(sm: async_sessionmaker[AsyncSession], *, estimate: bool = False) -> Summary:
    async with sm() as session, session.begin():
        summary, safe_ids = await _scan(session)
        if estimate or not safe_ids:
            return summary
        # Тем же способом, что и штатное удаление аккаунта: общий билдер, общая причина, общий
        # `terminal_at` (иначе фото такой вещи не заберёт ретеншн, D-32).
        #
        # `~_has_live_deal()` в САМОМ UPDATE, а не только в классификации выше (гейт-прогон
        # 2026-08-30). Между `_scan` и этим UPDATE окно, в котором кто-то жмёт «Хочу забрать»:
        # вещь только что была ACTIVE и без сделки, значит она в ленте и заявка проходит штатно.
        # Скрипт закрыл бы её в REJECTED поверх живой заявки — а это ровно то опасное ведро,
        # которое он по своему же обещанию не трогает: у REQUESTED цена зарезервирована
        # овер-коммит-гардом (D-97), у AGREED висит HOLD, и разморозить его штатным путём стало
        # бы нечем (append-only журнал, D-07).
        #
        # Анти-джойн вместо лока: `SELECT ... FOR UPDATE` по кандидатам держал бы строки всей
        # горячей таблицы на время сканирования, а условие в UPDATE перепроверяется в момент
        # записи и стоит один индексный зонд. Ускользнувшая вещь просто не закроется — повторный
        # прогон её доберёт (скрипт идемпотентен), и это ровно то поведение, которое нужно.
        guard = ~_has_live_deal()
        closed = await session.execute(retire_items_stmt(Item.id.in_(safe_ids), guard))
        summary.closed = cast("CursorResult[Any]", closed).rowcount or 0
        # M2/D-43: приватная точка самовывоза снимается только с закрываемых вещей. Опасные не
        # трогаем ничем — по ним идёт живая встреча, и стереть её место значит сломать сделку.
        unpinned = await session.execute(unpin_geo_stmt(Item.id.in_(safe_ids), guard))
        summary.geo_unpinned = cast("CursorResult[Any]", unpinned).rowcount or 0
    return summary


def _print_summary(summary: Summary, *, estimate: bool) -> None:
    head = "Найдено (записей не делалось)." if estimate else "Готово."
    print(
        f"{head}\n"
        f"Вещей удалённых владельцев в живых статусах: {summary.candidates}\n"
        f"  · безопасных (живой сделки нет): {summary.safe}"
        + ("" if estimate else f", закрыто {summary.closed}, точка снята у {summary.geo_unpinned}")
        + f"\n  · с живой сделкой (НЕ тронуты): {len(summary.risky)}"
    )
    if not summary.risky:
        return
    print(
        "\nЭти вещи скрипт не трогает: по ним идёт сделка, и на получателе могут висеть\n"
        "замороженные баллы. Журнал append-only (D-07) — холд обязан разморозиться штатным\n"
        "путём (отмена сделки в приложении/CRM), а не пропасть вместе со статусом вещи.\n"
    )
    for r in summary.risky:
        frozen = f"заморожено {r.held_points} б."
        if r.committed_points:
            frozen += f" (+{r.committed_points} б. резерва цены по заявке, D-97)"
        price = "—" if r.price_points is None else str(r.price_points)
        print(
            f"  item #{r.item_id} «{r.item_title}» [{r.item_status.value}] "
            f"владелец #{r.owner_id} · цена {price} б.\n"
            f"      deal #{r.deal_id} [{r.deal_status.value}] "
            f"получатель #{r.receiver_id} · {frozen}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="B-85: закрыть вещи аккаунтов, удалённых до правки 2026-07-13"
    )
    parser.add_argument(
        "--estimate", action="store_true", help="только показать, что нашлось; ничего не менять"
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # Импорт здесь, а не в шапке: модульный импорт app.core.db создаёт engine из env — тестам,
    # которые дают свой sessionmaker, этот сайд-эффект не нужен.
    from app.core.db import SessionFactory

    summary = asyncio.run(run(SessionFactory, estimate=args.estimate))
    _print_summary(summary, estimate=args.estimate)


if __name__ == "__main__":
    main()
