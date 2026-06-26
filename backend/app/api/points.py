"""Points read endpoints — balance + ledger history (offset pagination, CLAUDE.md §13)."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.models.points_transaction import PointsTransaction
from app.schemas.points import BalanceRead, PointsTransactionRead
from app.services.points_service import get_balance

router = APIRouter(prefix="/points", tags=["points"])


@router.get("/balance", response_model=BalanceRead)
async def balance(user: CurrentUser, session: SessionDep) -> BalanceRead:
    return BalanceRead(balance=await get_balance(session, user.id))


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
