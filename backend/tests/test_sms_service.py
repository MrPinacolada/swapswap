"""SMS auth: code lifecycle + rate-limit/lockout. Valkey faked (fakeredis) — hermetic."""

from __future__ import annotations

import pytest
from fakeredis.aioredis import FakeRedis

from app.core.config import get_settings
from app.services.sms_service import (
    DevSmsProvider,
    SmsCodeExpired,
    SmsCodeInvalid,
    SmsRateLimited,
    SmsService,
    normalize_phone,
)

PHONE = "+79991234567"


def _svc() -> SmsService:
    return SmsService(FakeRedis(decode_responses=True), DevSmsProvider(), get_settings())


def _flip(code: str) -> str:
    return "".join("1" if c == "0" else "0" for c in code)  # guaranteed-different code


def test_normalize_phone() -> None:
    assert normalize_phone("8 999 123-45-67") == "+79991234567"
    assert normalize_phone("+7 999 123 45 67") == "+79991234567"
    with pytest.raises(ValueError, match="неверно"):
        normalize_phone("12345")


async def test_request_returns_code_and_cooldown_blocks_resend() -> None:
    svc = _svc()
    code, resend_in = await svc.request_code(PHONE)
    assert code.isdigit() and len(code) == get_settings().sms_code_length
    assert resend_in == get_settings().sms_resend_cooldown_sec
    with pytest.raises(SmsRateLimited):
        await svc.request_code(PHONE)  # too soon — cooldown active


async def test_daily_cap() -> None:
    svc = _svc()
    s = get_settings()
    for _ in range(s.sms_max_requests_per_day):
        await svc.request_code(PHONE)
        await svc._redis.delete(f"sms:cd:{PHONE}")  # simulate the cooldown elapsing
    with pytest.raises(SmsRateLimited):
        await svc.request_code(PHONE)  # over the daily cap


async def test_verify_success_burns_code() -> None:
    svc = _svc()
    code, _ = await svc.request_code(PHONE)
    await svc.verify_code(PHONE, code)  # no raise = success
    with pytest.raises(SmsCodeExpired):
        await svc.verify_code(PHONE, code)  # code was burned


async def test_verify_wrong_then_lockout() -> None:
    svc = _svc()
    s = get_settings()
    code, _ = await svc.request_code(PHONE)
    wrong = _flip(code)
    for _ in range(s.sms_max_verify_attempts):
        with pytest.raises(SmsCodeInvalid):
            await svc.verify_code(PHONE, wrong)
    with pytest.raises(SmsRateLimited):  # locked — even the right code is rejected now
        await svc.verify_code(PHONE, code)


async def test_verify_without_request_is_expired() -> None:
    svc = _svc()
    with pytest.raises(SmsCodeExpired):
        await svc.verify_code(PHONE, "1234")
