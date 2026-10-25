"""Сохранённые товары Shop (D-0.36): список, счётчик на сердце и его гашение. Thin router; logic
in shop_service."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, SessionDep, StorageDep
from app.core.config import get_settings
from app.schemas.favorite import FavoriteEntryRead, FavoriteProductRead, FavoritesUnseenRead
from app.services import shop_service

router = APIRouter(prefix="/favorites", tags=["favorites"])


@router.get("/all", response_model=list[FavoriteEntryRead])
async def list_favorites_all(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[FavoriteEntryRead]:
    """Сохранённые товары по времени сохранения (08-ui-final §1.5, экран 17). При выключенном
    `SHOP_FEED_ENABLED` список пуст: товаров для клиента не существует."""
    entries: list[FavoriteEntryRead] = []
    if get_settings().shop_feed_enabled:
        saved = await shop_service.list_saved(session, user_id=user.id, storage=storage)
        entries.extend(
            FavoriteEntryRead(
                kind="product",
                saved_at=p.saved_at,
                product=FavoriteProductRead(
                    **p.card.model_dump(),
                    saved_price=p.saved_price,
                    current_price=p.current_price,
                    price_drop=p.price_drop,
                    sold_out=p.sold_out,
                    seen=p.seen,
                    category_key=p.category_key,
                    looks_count=p.looks_count,
                ),
            )
            for p in saved
        )
    entries.sort(key=lambda e: e.saved_at, reverse=True)
    return entries


@router.get("/unseen", response_model=FavoritesUnseenRead)
async def favorites_unseen(user: CurrentUser, session: SessionDep) -> FavoritesUnseenRead:
    """Счётчик на сердце в баре (D-0.21). 0, пока Shop выключен."""
    if not get_settings().shop_feed_enabled:
        return FavoritesUnseenRead(count=0)
    return FavoritesUnseenRead(count=await shop_service.unseen_count(session, user_id=user.id))


@router.post("/seen", status_code=204, response_class=Response)
async def favorites_seen(user: CurrentUser, session: SessionDep) -> Response:
    """Вход на вкладку «Избранное» гасит счётчик (D-0.21). Идемпотентно; при выключенном Shop —
    no-op, чтобы старый клиент ничего не ломал."""
    if get_settings().shop_feed_enabled:
        await shop_service.mark_seen(session, user_id=user.id)
        await session.commit()
    return Response(status_code=204)
