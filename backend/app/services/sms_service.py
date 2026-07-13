"""SMS code auth (D-11: SMS on HOLD). Codes live in Valkey (ephemeral, TTL'd) — never
in the DB, never logged. Dev mode surfaces the code to the client; the real RF gateway
lands behind this same interface later.

Security (senior-security checklist): crypto-random codes (`secrets`), constant-time
compare (`hmac.compare_digest`), rate-limit on request (cooldown + daily cap) and verify
(attempt cap → lockout) to blunt brute force / DoS.
"""

from __future__ import annotations

import hmac
import re
import secrets
from typing import Protocol

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError

_PHONE_RE = re.compile(r"^\+[1-9]\d{9,14}$")
_DAY_SEC = 86_400


def normalize_phone(raw: str) -> str:
    """E.164-ish normalize. RU 8XXXXXXXXXX → +7XXXXXXXXXX. Raises ValueError on garbage
    (callable from a pydantic validator → surfaces as 422)."""
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("8") and len(digits) == 11:
        digits = "+7" + digits[1:]
    if not digits.startswith("+"):
        digits = "+" + digits
    if not _PHONE_RE.match(digits):
        raise ValueError("Похоже, номер введён неверно.")
    return digits


class SmsProvider(Protocol):
    async def send(self, phone: str, code: str) -> None: ...


class DevSmsProvider:
    """D-11: no real SMS. The code is returned to the client (shown over the input)."""

    async def send(self, phone: str, code: str) -> None:
        return None


class SmsRateLimited(AppError):
    def __init__(self, message: str, retry_after: int):
        super().__init__("sms_rate_limited", message, 429)
        self.retry_after = retry_after


class SmsCodeInvalid(AppError):
    def __init__(self) -> None:
        super().__init__("invalid_code", "Неверный код. Попробуй ещё раз.", 400)


class SmsCodeExpired(AppError):
    def __init__(self) -> None:
        super().__init__("code_expired", "Код истёк. Запроси новый.", 400)


class SmsService:
    def __init__(self, redis: Redis, provider: SmsProvider, settings: Settings):
        self._redis = redis
        self._provider = provider
        self._s = settings

    @staticmethod
    def _k(kind: str, phone: str) -> str:
        return f"sms:{kind}:{phone}"

    async def request_code(self, phone: str) -> tuple[str, int]:
        """Issue a code. Returns (code, resend_in_sec). The code is for dev surfacing
        only — the API must NOT expose it outside dev mode."""
        s = self._s
        # resend cooldown — SET NX EX, so a too-soon resend is rejected
        cd_key = self._k("cd", phone)
        if not await self._redis.set(cd_key, "1", ex=s.sms_resend_cooldown_sec, nx=True):
            raise SmsRateLimited("Слишком часто. Подожди немного.", await self._ttl(cd_key))

        # daily cap. QS-L16 (B-65): establish the bucket WITH its TTL atomically (SET NX EX) before
        # counting — the old INCR-then-EXPIRE left a crash window that could strand the key with no
        # TTL, permanently capping that number. SET NX only creates on first use; INCR then counts.
        req_key = self._k("req", phone)
        await self._redis.set(req_key, 0, ex=_DAY_SEC, nx=True)
        count = await self._redis.incr(req_key)
        if count > s.sms_max_requests_per_day:
            raise SmsRateLimited("Слишком много запросов за сутки.", await self._ttl(req_key))

        code = f"{secrets.randbelow(10**s.sms_code_length):0{s.sms_code_length}d}"
        await self._redis.set(self._k("code", phone), code, ex=s.sms_code_ttl_sec)
        await self._redis.delete(self._k("att", phone))
        await self._provider.send(phone, code)
        return code, s.sms_resend_cooldown_sec

    async def verify_code(self, phone: str, code: str) -> None:
        """Raise on lockout / expiry / mismatch. Success burns the code + counters."""
        s = self._s
        lock_key = self._k("lock", phone)
        if await self._redis.exists(lock_key):
            wait = await self._ttl(lock_key)
            raise SmsRateLimited("Слишком много попыток. Попробуй позже.", wait)

        stored = await self._redis.get(self._k("code", phone))
        if stored is None:
            raise SmsCodeExpired()

        if not hmac.compare_digest(str(stored), code):
            att_key = self._k("att", phone)
            attempts = await self._redis.incr(att_key)
            await self._redis.expire(att_key, s.sms_code_ttl_sec)
            if attempts >= s.sms_max_verify_attempts:
                await self._redis.set(lock_key, "1", ex=s.sms_lockout_sec)
                await self._redis.delete(self._k("code", phone), att_key)
            raise SmsCodeInvalid()

        await self._redis.delete(
            self._k("code", phone), self._k("att", phone), self._k("cd", phone)
        )

    async def _ttl(self, key: str) -> int:
        ttl = await self._redis.ttl(key)
        return max(int(ttl), 1)
