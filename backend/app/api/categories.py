"""Category catalogue (public — feed needs it before auth in some flows)."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import SessionDep
from app.models.category import Category
from app.schemas.category import CategoryRead

router = APIRouter(tags=["categories"])


@router.get("/categories", response_model=list[CategoryRead])
async def categories(session: SessionDep) -> list[Category]:
    rows = await session.scalars(
        select(Category).order_by(Category.base_price_points, Category.key)
    )
    return list(rows)
