"""JWT issuance + verification. Phone+SMS auth has no passwords — tokens are the credential.

Access (short) + refresh (long), HS256 by default. `sub` carries the user id.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import hmac
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import get_settings

settings = get_settings()

# ---- D-139 (draft): пароль именной учётки оператора CRM (security 05 §2) -------------------
#
# scrypt из stdlib (OpenSSL), не argon2: без новой зависимости (license-гейт) и с достаточным
# запасом — n=2^15, r=8, p=3 по работе ≈ OWASP-рекомендации N=2^17/p=1, но с 32 MiB на вызов
# вместо 128 (контейнер). `maxmem` задан ЯВНО: дефолт OpenSSL — ровно 32 MiB, и на этих
# параметрах вызов без него падает.
#
# Формат хранения самоописывающий — `scrypt$ln=15,r=8,p=3$<b64url соль>$<b64url хеш>` — чтобы
# параметры можно было поднять без миграции: строка ПАРСИТСЯ, а не предполагается (R-12), и при
# успешном входе перехешируется, если в ней параметры ниже текущих (R-13).
SCRYPT_LOG_N = 15
SCRYPT_R = 8
SCRYPT_P = 3
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 64 * 1024 * 1024
_SCRYPT_SALT_LEN = 16
# R-11: сколько scrypt считается одновременно на процесс. Ограничивает и CPU, и память
# (4 × 32 MiB) — неаутентифицированные ручки (login, accept) иначе превращались бы в рычаг
# DoS на весь API.
SCRYPT_CONCURRENCY = 4

_HASH_RE = re.compile(
    r"^scrypt\$ln=(\d{1,2}),r=(\d{1,3}),p=(\d{1,3})\$([A-Za-z0-9_-]+)\$([A-Za-z0-9_-]+)$"
)

PASSWORD_MIN_LEN = 12
PASSWORD_MAX_LEN = 128


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def normalize_password(password: str) -> str:
    """NFKC (R-14): один и тот же пароль с разных раскладок/ОС даёт одни и те же байты."""
    return unicodedata.normalize("NFKC", password)


def _scrypt(password: str, salt: bytes, *, log_n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        normalize_password(password).encode("utf-8"),
        salt=salt,
        n=1 << log_n,
        r=r,
        p=p,
        dklen=SCRYPT_DKLEN,
        maxmem=SCRYPT_MAXMEM,
    )


def hash_password(password: str) -> str:
    """СИНХРОННЫЙ scrypt — из async-кода звать ТОЛЬКО через `hash_password_async` (R-11):
    150 мс CPU в хендлере блокируют event loop всего API, включая мобилку и WS."""
    salt = secrets.token_bytes(_SCRYPT_SALT_LEN)
    dk = _scrypt(password, salt, log_n=SCRYPT_LOG_N, r=SCRYPT_R, p=SCRYPT_P)
    return f"scrypt$ln={SCRYPT_LOG_N},r={SCRYPT_R},p={SCRYPT_P}${_b64e(salt)}${_b64e(dk)}"


def _parse_hash(stored: str) -> tuple[int, int, int, bytes, bytes] | None:
    m = _HASH_RE.match(stored or "")
    if m is None:
        return None
    log_n, r, p = int(m.group(1)), int(m.group(2)), int(m.group(3))
    # Потолки — против строки из БД, которая заставила бы выделить гигабайты (r·n·128 байт).
    if not (10 <= log_n <= 20 and 1 <= r <= 32 and 1 <= p <= 16):
        return None
    try:
        return log_n, r, p, _b64d(m.group(4)), _b64d(m.group(5))
    except (ValueError, TypeError):
        return None


def verify_password(password: str, stored: str | None) -> bool:
    """СИНХРОННО (см. `hash_password`). Повреждённая/чужая строка → False, не исключение:
    отказ во входе — штатный исход, 500 на нём был бы оракулом состояния строки."""
    parsed = _parse_hash(stored or "")
    if parsed is None:
        return False
    log_n, r, p, salt, expected = parsed
    try:
        got = _scrypt(password, salt, log_n=log_n, r=r, p=p)
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(got, expected)


def needs_rehash(stored: str | None) -> bool:
    """R-13: параметры в строке ниже текущих → после успешной проверки перехешировать."""
    parsed = _parse_hash(stored or "")
    if parsed is None:
        return True
    log_n, r, p, _salt, _dk = parsed
    return (log_n, r, p) < (SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P)


@functools.cache
def dummy_hash() -> str:
    """R-18: хеш случайного пароля для прогона scrypt на НЕИЗВЕСТНЫЙ логин — чтобы «нет такого
    логина» и «неверный пароль» стоили одинаково. Считается один раз на процесс; лениво, а не при
    импорте — импорт `core.security` не должен стоить 150 мс каждому процессу (воркер, alembic,
    тесты)."""
    return hash_password(secrets.token_urlsafe(24))


_scrypt_sem: asyncio.Semaphore | None = None
_scrypt_sem_loop: asyncio.AbstractEventLoop | None = None


def _scrypt_semaphore() -> asyncio.Semaphore:
    """Семафор на процесс, но привязанный к ТЕКУЩЕМУ loop'у: `asyncio.Semaphore` запоминает
    loop при первом ожидании и с другого loop'а падает — pytest-asyncio делает loop на тест."""
    global _scrypt_sem, _scrypt_sem_loop
    loop = asyncio.get_running_loop()
    if _scrypt_sem is None or _scrypt_sem_loop is not loop:
        _scrypt_sem = asyncio.Semaphore(SCRYPT_CONCURRENCY)
        _scrypt_sem_loop = loop
    return _scrypt_sem


async def hash_password_async(password: str) -> str:
    """R-11: scrypt в thread pool под семафором — event loop свободен, память ограничена."""
    async with _scrypt_semaphore():
        return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored: str | None) -> bool:
    async with _scrypt_semaphore():
        return await asyncio.to_thread(verify_password, password, stored)


def check_password_policy(password: str, *, login: str | None, display_name: str | None) -> str:
    """R-14 (NIST 800-63B): длина 12–128 после NFKC, не содержит логин и не равен display_name
    (без учёта регистра). Композиционных правил нет. Возвращает нормализованный пароль; на
    нарушение — ValueError с текстом, который НЕ повторяет пароль (сообщение уходит клиенту)."""
    pw = normalize_password(password)
    if len(pw) < PASSWORD_MIN_LEN:
        raise ValueError(f"Пароль короче {PASSWORD_MIN_LEN} символов.")
    if len(pw) > PASSWORD_MAX_LEN:
        raise ValueError(f"Пароль длиннее {PASSWORD_MAX_LEN} символов.")
    low = pw.casefold()
    if login and login.casefold() in low:
        raise ValueError("Пароль не должен содержать логин.")
    if display_name and normalize_password(display_name).casefold().strip() == low.strip():
        raise ValueError("Пароль не должен совпадать с именем.")
    return pw


# D-87: `admin_pending` — промежуточный токен между паролем и passkey. Отдельный тип, а не
# «access с флажком»: `decode_access_payload` жёстко требует type=="access", поэтому такой токен
# отвергается всеми обычными ручками по умолчанию, без единой дополнительной проверки.
# Волна 6 (`24-wave6-spec.md` 4.4, security M-6): `pay` — токен страницы оплаты на сайте. Тот же
# приём, что у `admin_pending`: обычные ручки его не принимают по типу, без единой проверки сверху.
TokenType = Literal["access", "refresh", "admin_pending", "pay"]
#: Срок токена оплаты: пока страница открыта; в `sessionStorage` его нет, только в памяти.
PAY_TOKEN_TTL = timedelta(minutes=15)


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


def create_admin_access_token(
    user_id: int, *, token_version: int = 0, with_passkey: bool = False
) -> str:
    """Longer-lived access token for the admin CRM session (D-49). Same `access` type/shape as a
    normal token (so ModeratorUser validates it), just a longer TTL — an internal tool doesn't
    re-enter the password every 30 minutes. QS-M10: carries a random `jti` so POST /admin/logout
    can revoke it server-side before the 12h TTL lapses.

    D-139 (draft), R-34: `tv` (User.token_version) — у ВСЕХ админ-токенов, включая супер-путь и
    `verify/finish`. Без него «отключить учётку» не гасило живую сессию до 12 ч: jti-денайлист
    знает только те jti, что вышли через `/logout`. `bump_token_version` при disable/reset делает
    отключение реальной кнопкой реагирования. Дефолт 0 — для свежей строки (token_version
    начинается с 0) и тестов; боевые вызовы передают значение из БД.

    D-87: `amr` перечисляет пройденные факторы. Отсутствие «webauthn» — не запрет сам по себе:
    решает `get_moderator`, глядя на флаг и на то, заведены ли вообще ключи."""
    return _create_token(
        user_id,
        "access",
        timedelta(minutes=settings.admin_session_ttl_min),
        jti=uuid.uuid4().hex,
        token_version=token_version,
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
    """Return (user_id, token_version|None) from a valid access token (QS-L1). `tv` is None only
    for legacy tokens minted before it was added (the caller then skips the tv-check); since
    D-139 (R-34) admin CRM tokens carry it too. Raises jwt.InvalidTokenError on any problem."""
    payload = decode_access_payload(token)
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isdigit():
        raise jwt.InvalidTokenError("invalid subject")
    tv = payload.get("tv")
    return int(sub), (tv if isinstance(tv, int) else None)


def create_pay_token(user_id: int, *, token_version: int) -> str:
    """Токен `/pay` на сайте (4.4): только касса этого аккаунта, 15 минут, `tv` аккаунта — «выйти
    везде» гасит и его. Перехваченный токен не открывает ничего, кроме оплаты на этот же аккаунт."""
    return _create_token(user_id, "pay", PAY_TOKEN_TTL, token_version=token_version)


def decode_pay_claims(token: str) -> tuple[int, int | None]:
    """(user_id, tv) из токена оплаты. Raises jwt.InvalidTokenError, если это не он."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "pay":
        raise jwt.InvalidTokenError("expected pay token")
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
