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

# D-87: `admin_pending` — промежуточный токен между паролем и passkey. Отдельный тип, а не
# «access с флажком»: `decode_access_payload` жёстко требует type=="access", поэтому такой токен
# отвергается всеми обычными ручками по умолчанию, без единой дополнительной проверки.
TokenType = Literal["access", "refresh", "admin_pending"]


def _create_token(
    user_id: int,
    token_type: TokenType,
    ttl: timedelta,
    *,
    jti: str | None = None,
    token_version: int | None = None,
    seed_by: int | None = None,
    amr: list[str] | None = None,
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
    if token_version is not None:
        payload["tv"] = token_version  # QS-L1: a token_version bump revokes outstanding access
    if seed_by is not None:
        payload["seed"] = seed_by  # D-86: id модератора, выпустившего доступ к посевному аккаунту
    if amr is not None:
        payload["amr"] = amr  # D-87: какими факторами подтверждён вход (RFC 8176)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: int, *, token_version: int = 0) -> str:
    """Short-lived access token. QS-L1: carries `tv` (User.token_version) so a logout-all / theft
    response (`bump_token_version`) revokes outstanding access tokens too, not only refresh tokens.
    Defaults to 0 for callers that mint against a fresh account (token_version starts at 0)."""
    return _create_token(
        user_id,
        "access",
        timedelta(minutes=settings.access_token_ttl_min),
        token_version=token_version,
    )


def create_admin_access_token(user_id: int, *, with_passkey: bool = False) -> str:
    """Longer-lived access token for the shared-password admin CRM session (D-49). Same `access`
    type/shape as a normal token (so ModeratorUser validates it), just a longer TTL — an internal
    tool doesn't re-enter the password every 30 minutes. QS-M10: carries a random `jti` so
    POST /admin/logout can revoke it server-side before the 12h TTL lapses.

    D-87: `amr` перечисляет пройденные факторы. Отсутствие «webauthn» — не запрет сам по себе:
    решает `get_moderator`, глядя на флаг и на то, заведены ли вообще ключи."""
    return _create_token(
        user_id,
        "access",
        timedelta(minutes=settings.admin_session_ttl_min),
        jti=uuid.uuid4().hex,
        amr=["pwd", "webauthn"] if with_passkey else ["pwd"],
    )


def create_admin_pending_token(user_id: int) -> str:
    """D-87: короткоживущий токен «пароль принят, ждём ключ». Своим типом (`admin_pending`) он не
    проходит `decode_access_payload`, то есть непригоден ни для одной обычной ручки — им можно
    только завершить проверку passkey. `jti` — чтобы одноразово погасить его после успеха."""
    return _create_token(
        user_id,
        "admin_pending",
        timedelta(minutes=settings.webauthn_pending_ttl_min),
        jti=uuid.uuid4().hex,
    )


def decode_admin_pending(token: str) -> dict[str, Any]:
    """Проверенный payload промежуточного токена. Raises jwt.InvalidTokenError."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "admin_pending":
        raise jwt.InvalidTokenError("expected admin_pending token")
    return payload


def create_seed_access_token(user_id: int, *, token_version: int, moderator_id: int) -> str:
    """D-86: доступ к посевному («сервисному») аккаунту, выданный модератором из CRM.

    Обычный `access`-токен по типу и форме — иначе пришлось бы учить все пользовательские ручки
    новому типу, а смысл фичи ровно в том, чтобы посевной аккаунт ходил ТЕМ ЖЕ путём, что и
    приложение. Отличают его два клейма:

    `seed` — id модератора, который токен выпустил. По нему `get_current_user` включает
    отдельный набор проверок (аккаунт правда посевной, не на паузе, токен не отозван) и пишет
    аудит: без этого клейма действие от имени посевного аккаунта неотличимо от действия человека.

    `jti` — для ротации: новая выдача затирает предыдущий jti в Valkey, и старый токен умирает
    сразу, а не доживает свой срок. `tv` даёт второй, независимый рубильник — bump_token_version
    гасит все выданные токены аккаунта разом.
    """
    return _create_token(
        user_id,
        "access",
        timedelta(minutes=settings.seed_token_ttl_min),
        jti=uuid.uuid4().hex,
        token_version=token_version,
        seed_by=moderator_id,
    )


def decode_access_payload(token: str) -> dict[str, Any]:
    """Full validated access-token payload (for admin jti/exp). Raises jwt.InvalidTokenError."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("expected access token")
    return payload


def decode_access_claims(token: str) -> tuple[int, int | None]:
    """Return (user_id, token_version|None) from a valid access token (QS-L1). `tv` is None for
    tokens minted without it (admin CRM tokens — revoked via the M10 jti denylist — and legacy
    tokens); the caller then skips the tv-check. Raises jwt.InvalidTokenError on any problem."""
    payload = decode_access_payload(token)
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isdigit():
        raise jwt.InvalidTokenError("invalid subject")
    tv = payload.get("tv")
    return int(sub), (tv if isinstance(tv, int) else None)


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
