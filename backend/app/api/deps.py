"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, Header
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory, get_session
from app.core.errors import AppError
from app.core.redis import redis as _redis
from app.core.security import decode_access_claims, decode_access_payload
from app.models.user import User
from app.services.storage import StorageProvider, make_storage
from app.services.vision_detect import VisionDetectProvider, make_vision_detect_provider
from app.workers.enqueue import (
    enqueue_bg_removal,
    enqueue_look_tryon,
    enqueue_moderation,
    enqueue_remoderation,
)

_storage: StorageProvider = make_storage(get_settings())
# D-67: built once from settings (stateless — operates on raw bytes, no storage/session needed).
_vision_detect: VisionDetectProvider = make_vision_detect_provider(get_settings())
ModerationEnqueuer = Callable[[int], Awaitable[None]]
# §4.1: (user_id, look_id, body_key, plan, charge-токен "" | "quota" | "spend:<key>") →
# постановка цепочки примерки образа (D-55: лук может списываться из кошелька LOOK).
LookTryOnEnqueuer = Callable[[int, int, str, list[dict[str, object]], str], Awaitable[None]]


def admin_revoked_key(jti: str) -> str:
    """QS-M10: Valkey denylist entry for a revoked (logged-out) admin token jti."""
    return f"admin:revoked:{jti}"


def _bearer_jti(authorization: str | None) -> str | None:
    """Best-effort jti from a bearer access token (None if absent/invalid — the token was already
    validated by get_current_user, so this only reads the claim)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        jti = decode_access_payload(authorization[7:].strip()).get("jti")
    except jwt.InvalidTokenError:
        return None
    return jti if isinstance(jti, str) else None


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str | None:
    """Raw bearer (валидируется соседним get_current_user, здесь только извлечение). D-60:
    нужен аналитике для session-псевдонима sha256(token)[:16] — сам токен никуда не пишется."""
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


BearerToken = Annotated[str | None, Depends(bearer_token)]


async def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    session: AsyncSession = Depends(get_session),
) -> User:
    """Resolve the bearer access token to a User. 401 on any problem."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Нужна авторизация.", 401)
    token = authorization[7:].strip()
    try:
        user_id, tv = decode_access_claims(token)
    except jwt.InvalidTokenError as exc:
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401) from exc
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("unauthorized", "Профиль не найден.", 401)
    if user.deleted_at is not None:  # account deleted (D-33) → block auth everywhere
        raise AppError("account_deleted", "Аккаунт удалён.", 403)
    # QS-L1 (B-65): an access token carrying a stale `tv` was revoked by a token_version bump
    # (logout-all / theft response) — refuse it before its 30-min TTL. tv is None for admin CRM
    # tokens (revoked via the M10 jti denylist) and legacy tokens → the check is skipped for them.
    if tv is not None and tv != user.token_version:
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    return user


async def get_active_user(user: User = Depends(get_current_user)) -> User:
    """A signed-in user who is NOT under a temp-ban (D-22). Gate for actions a banned
    fraudster must not take: «Хочу забрать» (request) and accept."""
    if user.banned_until is not None and user.banned_until > datetime.now(UTC):
        raise AppError("account_banned", "Аккаунт временно ограничен из-за нарушения.", 403)
    return user


def get_redis() -> Redis:
    """Valkey client (rate-limit, ephemeral). Overridable in tests with a per-test client."""
    return _redis


async def get_moderator(
    authorization: Annotated[str | None, Header()] = None,
    user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> User:
    """A signed-in moderator (D-24). Role lives in the DB (User.is_moderator), read per
    request — not encoded in the JWT — so revocation is immediate. 403 otherwise."""
    if not user.is_moderator:
        raise AppError("forbidden", "Недостаточно прав.", 403)
    # QS-M10 (B-65): honour a server-side revocation — a /admin/logout denylists the token's jti, so
    # a leaked/stolen admin token stops working at once instead of surviving up to 12h.
    jti = _bearer_jti(authorization)
    if jti is not None and await redis.exists(admin_revoked_key(jti)):
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    return user


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """The session FACTORY (not a request session) for services that open their own
    transaction — the points/interest atomic pattern. Overridable in tests."""
    return SessionFactory


def get_storage() -> StorageProvider:
    return _storage


def get_vision_detect_provider() -> VisionDetectProvider:
    """D-67 photo auto-detect provider (stub | anthropic). Overridable in tests with a fake."""
    return _vision_detect


def get_moderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_moderation


def get_remoderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_remoderation


def get_bg_removal_enqueuer() -> ModerationEnqueuer:
    """D-66: enqueue self-host background removal for a wardrobe item (takes the item id)."""
    return enqueue_bg_removal


def get_look_tryon_enqueuer() -> LookTryOnEnqueuer:
    """§4.1: enqueue the look try-on chain (worker + WS transport)."""
    return enqueue_look_tryon


CurrentUser = Annotated[User, Depends(get_current_user)]
ActiveUser = Annotated[User, Depends(get_active_user)]
ModeratorUser = Annotated[User, Depends(get_moderator)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SessionmakerDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]
RedisDep = Annotated[Redis, Depends(get_redis)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]
VisionDetectDep = Annotated[VisionDetectProvider, Depends(get_vision_detect_provider)]
EnqueueDep = Annotated[ModerationEnqueuer, Depends(get_moderation_enqueuer)]
RemoderateDep = Annotated[ModerationEnqueuer, Depends(get_remoderation_enqueuer)]
BgRemovalEnqueueDep = Annotated[ModerationEnqueuer, Depends(get_bg_removal_enqueuer)]
LookTryOnEnqueueDep = Annotated[LookTryOnEnqueuer, Depends(get_look_tryon_enqueuer)]
