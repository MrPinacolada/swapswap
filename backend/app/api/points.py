"""Points read endpoints — balance + ledger history (offset pagination, CLAUDE.md §13)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, require_darom_enabled
from app.models.points_transaction import PointsTransaction
from app.schemas.points import BalanceRead, PointsTransactionRead
from app.services.points_service import get_balance_detail

# SWAP 2.0 (волна 0, §1.1): весь роутер — линия Даром, `DAROM_ENABLED=false` → 404.
router = APIRouter(prefix="/points", tags=["points"], dependencies=[Depends(require_darom_enabled)])


@router.get("/balance", response_model=BalanceRead)
async def balance(user: CurrentUser, session: SessionDep) -> BalanceRead:
    available, held, committed = await get_balance_detail(session, user.id)
    return BalanceRead(balance=available, available=available, held=held, committed=committed)


@router.get("/transactions", response_model=list[PointsTransactionRead])
async def transactions(
    user: CurrentUser,
    session: SessionDep,
    page: int = 1,
    limit: int = 20,
) -> list[PointsTransaction]:
    limit = min(max(limit, 1), 100)  # clamp: negative LIMIT means LIMIT ALL in Postgres
    offset = (max(page, 1) - 1) * limit
    rows = await session.scalars(
        select(PointsTransaction)
        .where(PointsTransaction.user_id == user.id)
        .order_by(PointsTransaction.created_at.desc(), PointsTransaction.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(rows)
