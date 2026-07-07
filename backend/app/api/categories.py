"""Category catalogue (public — feed needs it before auth in some flows). D-44: returns a grouped
catalog (type-groups + atomic categories) for the searchable sectioned picker."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import SessionDep
from app.models.category import Category
from app.schemas.category import CategoryCatalog, CategoryGroupRead, CategoryRead
from app.services.category_service import CATEGORY_GROUPS

router = APIRouter(tags=["categories"])


@router.get("/categories", response_model=CategoryCatalog)
async def categories(session: SessionDep) -> CategoryCatalog:
    rows = await session.scalars(
        select(Category).order_by(Category.sort_order, Category.key)
    )
    return CategoryCatalog(
        groups=[CategoryGroupRead(**g) for g in CATEGORY_GROUPS],
        categories=[CategoryRead.model_validate(r) for r in rows],
    )
