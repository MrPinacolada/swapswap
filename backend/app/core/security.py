"""JWT issuance + verification. Phone+SMS auth has no passwords — tokens are the credential.

Access (short) + refresh (long), HS256 by default. `sub` carries the user id.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import get_settings

settings = get_settings()

TokenType = Literal["access", "refresh"]


def _create_token(
    user_id: int, token_type: TokenType, ttl: timedelta, *, jti: str | None = None
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
    }
    if jti is not None:
        payload["jti"] = jti  # QS-M10: id for server-side revocation (admin logout)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: int) -> str:
    return _create_token(user_id, "access", timedelta(minutes=settings.access_token_ttl_min))


def create_admin_access_token(user_id: int) -> str:
    """Longer-lived access token for the shared-password admin CRM session (D-49). Same `access`
    type/shape as a normal token (so ModeratorUser validates it), just a longer TTL — an internal
    tool doesn't re-enter the password every 30 minutes. QS-M10: carries a random `jti` so
    POST /admin/logout can revoke it server-side before the 12h TTL lapses."""
    return _create_token(
        user_id, "access", timedelta(minutes=settings.admin_session_ttl_min), jti=uuid.uuid4().hex
    )


def decode_access_payload(token: str) -> dict[str, Any]:
    """Full validated access-token payload (for admin jti/exp). Raises jwt.InvalidTokenError."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("expected access token")
    return payload


def create_refresh_token(user_id: int, *, token_version: int) -> str:
    """Refresh token (B-07): carries a random `jti` (single-use, reuse-detected via a Valkey
    spent-set) and `tv` (User.token_version — bumping it server-side revokes the whole family).
    PII-free: only sub/type/jti/tv/iat/exp. Rotated on every /auth/refresh."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "refresh",
        "jti": uuid.uuid4().hex,
        "tv": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.refresh_token_ttl_days)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, expected_type: TokenType) -> int:
    """Return the user id from a valid token of the expected type.

    Raises jwt.InvalidTokenError (or a subclass) on any problem — callers map it to 401.
    """
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"expected {expected_type} token")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isdigit():
        raise jwt.InvalidTokenError("invalid subject")
    return int(sub)


@dataclass(frozen=True)
class RefreshClaims:
    user_id: int
    jti: str
    token_version: int
    exp: int  # unix seconds — used to TTL the spent-set entry to the token's remaining life


def decode_refresh_token(token: str) -> RefreshClaims:
    """Decode + validate a refresh token. Raises jwt.InvalidTokenError on any problem."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "refresh":
        raise jwt.InvalidTokenError("expected refresh token")
    sub, jti = payload.get("sub"), payload.get("jti")
    if not isinstance(sub, str) or not sub.isdigit() or not isinstance(jti, str):
        raise jwt.InvalidTokenError("invalid refresh claims")
    return RefreshClaims(int(sub), jti, int(payload.get("tv", 0)), int(payload["exp"]))
