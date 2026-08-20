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


class _FailingProvider:
    """Шлюз ОТВЕТИЛ и отказал (как 422 от Sigma на валидации) — звонка точно не было."""

    async def send(self, phone: str, code: str) -> None:
        from app.services.sms_service import SmsSendFailed

        raise SmsSendFailed(maybe_delivered=False)


class _FlakyNetworkProvider:
    """Сеть/таймаут ДО шлюза — запрос мог дойти, звонок мог уйти."""

    async def send(self, phone: str, code: str) -> None:
        from app.services.sms_service import SmsSendFailed

        raise SmsSendFailed(maybe_delivered=True)


async def test_failed_send_releases_cooldown_and_daily_cap() -> None:
    """Разбор дампа 2026-08-17: отказ провайдера жёг кулдаун и суточный кап, и повторное
    нажатие «получить код» получало 429 — человек наказан за нашу поломку. После правки
    неудачная отправка откатывает оба ключа: повтор возможен сразу и кап не тратится."""
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FailingProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    # кулдаун снят — немедленный повтор НЕ упирается в SmsRateLimited...
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    # ...и суточный счётчик не накапливается от наших же ошибок
    assert int(await redis.get(f"sms:req:{PHONE}") or 0) <= 1


async def test_failed_send_kills_the_code_it_never_delivered() -> None:
    """Security review 2026-08-19 (H-1) — оборотная сторона отката выше.

    Код пишется в Valkey ДО вызова провайдера, а счётчик попыток тут же обнуляется. Откат
    кулдауна и суточного капа (тест выше) без удаления кода означал: атакующий шлёт ОДИН
    /request-code при сбоящем провайдере — и получает живой код на все 600с TTL с ПОЛНЫМ
    бюджетом попыток, не потратив ни единицы суточного лимита. Задуманная граница «3 кода ×
    5 попыток в сутки» схлопывалась до предела пер-IP окна. Провайдер падал в проде пять дней
    подряд до 2026-08-17 — окно было открыто.
    """
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FailingProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    assert await redis.get(f"sms:code:{PHONE}") is None, "недоставленный код остался угадываемым"


async def test_successful_send_keeps_the_code() -> None:
    """Контроль к тесту выше: удаляем код ТОЛЬКО на провале — иначе сломали бы вход всем."""
    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, DevSmsProvider(), get_settings())
    code, _ = await svc.request_code(PHONE)
    assert await redis.get(f"sms:code:{PHONE}") == code
    await svc.verify_code(PHONE, code)  # не бросает


async def test_failed_send_does_not_strand_negative_daily_cap() -> None:
    """Откат капа только если ключ жив: DECR по истёкшему ключу создал бы вечный «-1»."""
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FailingProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    val = await redis.get(f"sms:req:{PHONE}")
    assert val is None or int(val) >= 0


async def test_network_failure_keeps_the_code_the_person_may_have_heard() -> None:
    """Ревью деплоя 2026-08-20 — обратная сторона H-1.

    Убивать код на ЛЮБОМ сбое провайдера значит ломать реальный сценарий: у Sigma голосовой
    канал, и при таймауте ДО шлюза запрос мог дойти, а робот — продиктовать код. Человек его
    слышит, вводит верный — и получает «устарел». Поломка на ровном месте.

    Различаем по причине: шлюз ответил отказом → звонка не было, код убиваем; сеть отвалилась →
    исходим из того, что услышал.
    """
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FlakyNetworkProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)

    assert await redis.get(f"sms:code:{PHONE}") is not None, "код убит, хотя звонок мог дойти"


async def test_network_failure_does_not_refund_the_daily_cap() -> None:
    """И вот чем оплачивается предыдущий тест.

    Живой код + возвращённый суточный кап — это и есть неограниченный цикл из H-1: атакующий
    крутит /request-code, каждый раз получая свежий код с полным бюджетом попыток и не тратя
    ничего. Поэтому на «мог дойти» кап НЕ откатываем: бюджет остаётся задуманным (3 кода в
    сутки = 15 догадок), а не бесконечным.

    Кулдаун при этом снимаем — он про «дать нажать ещё раз», а не про abuse.
    """
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FlakyNetworkProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)

    assert int(await redis.get(f"sms:req:{PHONE}") or 0) == 1, "кап откатили — цикл H-1 открыт"
    assert await redis.get(f"sms:cd:{PHONE}") is None  # повтор возможен сразу


async def test_gateway_rejection_still_refunds_everything() -> None:
    """Контроль: при явном отказе шлюза (жалоба 2026-08-17) человек не наказан — и кулдаун, и
    суточный кап откатываются, а бесполезный код удаляется."""
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FailingProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)

    assert await redis.get(f"sms:code:{PHONE}") is None
    assert int(await redis.get(f"sms:req:{PHONE}") or 0) == 0
    assert await redis.get(f"sms:cd:{PHONE}") is None
