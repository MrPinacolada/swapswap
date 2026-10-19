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


class _UnroutableProvider:
    """Номер не РФ-мобильный: `SigmaSmsProvider.send` отсекает его ДО сетевого вызова, шлюз
    вообще не звали (см. `is_routable_ru_mobile`)."""

    async def send(self, phone: str, code: str) -> None:
        from app.services.sms_service import SmsUnroutablePhone

        raise SmsUnroutablePhone()


async def test_unroutable_phone_kills_the_code_that_was_never_sent() -> None:
    """Аудит прод-логов 2026-09-01: `SmsUnroutablePhone` — это `AppError`, а НЕ `SmsSendFailed`,
    поэтому единственная ветка отката его не ловила, и записанный до отправки код доживал весь
    TTL с обнулённым счётчиком попыток. Провайдера не звали, доставки заведомо не было —
    угадываемому коду в Valkey взяться неоткуда (та же H-1 от 2026-08-19, вход через 400)."""
    from app.services.sms_service import SmsUnroutablePhone

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _UnroutableProvider(), get_settings())
    with pytest.raises(SmsUnroutablePhone) as e:
        await svc.request_code(PHONE)

    # контракт наружу не поменялся — тот же 400 с тем же кодом
    assert e.value.status_code == 400
    assert e.value.error == "phone_unroutable"
    assert await redis.get(f"sms:code:{PHONE}") is None, "код на недоставляемый номер остался жив"
    # и его не подобрать: verify ловит отсутствие кода раньше сверки
    with pytest.raises(SmsCodeExpired):
        await svc.verify_code(PHONE, "000000")


async def test_unroutable_phone_keeps_cooldown_and_daily_cap_on_purpose() -> None:
    """Намеренное решение, а не забытый откат — тест ровно про это.

    В отличие от `SmsSendFailed` (там сломались МЫ, и держать человека в кулдауне за свою же
    поломку нельзя — разбор 2026-08-17), здесь ошибка во вводе. Ключи `sms:cd:` / `sms:req:`
    пофоновые: исправленный номер — ДРУГИЕ ключи, и на нём человек ничего не теряет. А перебор
    по одному и тому же недоставляемому номеру ими и должен тормозиться: все 25 прод-срабатываний
    за две недели пришли со сканерских IP. Откат сделал бы из 400 ручку без лимитов.
    """
    from app.services.sms_service import SmsUnroutablePhone

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _UnroutableProvider(), get_settings())
    with pytest.raises(SmsUnroutablePhone):
        await svc.request_code(PHONE)

    assert await redis.get(f"sms:cd:{PHONE}") is not None, "кулдаун откатили — перебор дешевеет"
    assert int(await redis.get(f"sms:req:{PHONE}") or 0) == 1, "суточный кап откатили"
    # и следующая попытка на ТОТ ЖЕ номер упирается в кулдаун, а не заводит новый код
    with pytest.raises(SmsRateLimited):
        await svc.request_code(PHONE)


async def test_unroutable_phone_does_not_burden_the_corrected_number() -> None:
    """Оборотная сторона: счётчики пофоновые, поэтому человек, набравший номер заново правильно,
    входит сразу — ни 429, ни потраченного капа на НОВОМ номере."""
    from app.services.sms_service import SmsUnroutablePhone

    other = "+79997654321"
    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _UnroutableProvider(), get_settings())
    with pytest.raises(SmsUnroutablePhone):
        await svc.request_code(PHONE)

    # тот же сервис, но провайдер уже не откажет — эмулируем исправленный (маршрутизируемый) ввод
    ok = SmsService(redis, DevSmsProvider(), get_settings())
    code, _ = await ok.request_code(other)
    await ok.verify_code(other, code)  # не бросает


async def test_gateway_refusal_leaves_pending_marker_but_nothing_to_verify() -> None:
    """D-73 после H-1: явный отказ шлюза оставляет СЕССИЮ (метку), но не код.

    Метка нужна Telegram-фолбэку — без неё тикет отвечал `no_active_code_session` ровно в том
    случае, ради которого фолбэк строился. Проверить по метке при этом нечего: `/auth/verify`
    видит «код истёк», окно перебора H-1 закрыто по-прежнему.
    """
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, _FailingProvider(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    assert await redis.get(f"sms:code:{PHONE}") is None
    assert await redis.exists(f"sms:pending:{PHONE}")
    with pytest.raises(SmsCodeExpired):
        await svc.verify_code(PHONE, "0000")


async def test_network_failure_and_success_leave_no_pending_marker() -> None:
    """Метка — только для явного отказа: при сетевом сбое жив сам код, при успехе тоже."""
    from app.services.sms_service import SmsSendFailed

    flaky = FakeRedis(decode_responses=True)
    with pytest.raises(SmsSendFailed):
        await SmsService(flaky, _FlakyNetworkProvider(), get_settings()).request_code(PHONE)
    assert not await flaky.exists(f"sms:pending:{PHONE}")

    ok = FakeRedis(decode_responses=True)
    await SmsService(ok, DevSmsProvider(), get_settings()).request_code(PHONE)
    assert not await ok.exists(f"sms:pending:{PHONE}")


async def test_telegram_mints_one_verifiable_code_after_refusal() -> None:
    """Бот (после сверки контакта) выпускает код по метке — ровно один: метка сгорает, а
    после успешного входа не остаётся ни кода, ни метки."""
    from app.services.sms_service import SmsSendFailed, code_for_verified_telegram

    redis = FakeRedis(decode_responses=True)
    s = get_settings()
    svc = SmsService(redis, _FailingProvider(), s)
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)

    code = await code_for_verified_telegram(redis, s, PHONE)
    assert code is not None and code.isdigit() and len(code) == s.sms_code_length
    assert not await redis.exists(f"sms:pending:{PHONE}")  # одна метка — один выпуск
    assert await code_for_verified_telegram(redis, s, PHONE) == code  # живой код не перевыпускаем

    await svc.verify_code(PHONE, code)
    assert await code_for_verified_telegram(redis, s, PHONE) is None


async def test_telegram_mints_nothing_without_a_session_or_under_lockout() -> None:
    from app.services.sms_service import code_for_verified_telegram

    s = get_settings()
    bare = FakeRedis(decode_responses=True)
    assert await code_for_verified_telegram(bare, s, PHONE) is None  # никто код не просил

    locked = FakeRedis(decode_responses=True)
    await locked.set(f"sms:pending:{PHONE}", "1", ex=600)
    await locked.set(f"sms:lock:{PHONE}", "1", ex=600)  # перебор уже случился
    assert await code_for_verified_telegram(locked, s, PHONE) is None
    assert await locked.get(f"sms:code:{PHONE}") is None


async def test_no_live_code_while_the_gateway_call_is_in_flight() -> None:
    """Security review 2026-09-30 (остаток H-1): код писался ДО вызова шлюза вместе со сбросом
    попыток и жил, пока запрос в полёте; при явном отказе кулдаун и кап откатывались — цикл
    «запрос + догадки» держало только пер-IP окно. Теперь в этом окне проверять нечего, а
    попытки прошлого кода не обнуляются отказом."""
    from app.services.sms_service import SmsSendFailed

    redis = FakeRedis(decode_responses=True)
    seen: dict[str, object] = {}

    class _ProbeThenRefuse:
        async def send(self, phone: str, code: str) -> None:
            seen["code"] = await redis.get(f"sms:code:{phone}")
            raise SmsSendFailed(maybe_delivered=False)

    await redis.set(f"sms:att:{PHONE}", 3, ex=600)
    svc = SmsService(redis, _ProbeThenRefuse(), get_settings())
    with pytest.raises(SmsSendFailed):
        await svc.request_code(PHONE)
    assert seen["code"] is None
    with pytest.raises(SmsCodeExpired):
        await svc.verify_code(PHONE, "0000")
    assert int(await redis.get(f"sms:att:{PHONE}") or 0) == 3


async def test_verify_budget_is_taken_before_compare() -> None:
    """Security review 2026-10-19 (H-1): бюджет попыток списывается ДО сравнения кода.

    Раньше счётчик рос только после промаха, и параллельная пачка запросов успевала сравнить
    код раньше, чем пятый промах ставил замок. Здесь: счётчик уже на потолке, код ещё жив —
    верный код всё равно отвергается, а код сжигается.
    """
    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, DevSmsProvider(), get_settings())
    s = get_settings()
    code, _ = await svc.request_code(PHONE)
    await redis.set(f"sms:att:{PHONE}", s.sms_max_verify_attempts)
    with pytest.raises(SmsRateLimited):
        await svc.verify_code(PHONE, code)
    assert await redis.get(f"sms:code:{PHONE}") is None, "код пережил исчерпанный бюджет"


async def test_parallel_guessing_cannot_exceed_attempt_budget() -> None:
    """Security review 2026-10-19 (H-1), воспроизведение: пачка из 200 запросов, верный код
    последним. До правки верный проходил; теперь сравнить успевают только первые пять."""
    import asyncio

    svc = _svc()
    s = get_settings()
    code, _ = await svc.request_code(PHONE)
    wrong = _flip(code)

    async def attempt(c: str) -> BaseException | None:
        try:
            await svc.verify_code(PHONE, c)
        except (SmsCodeInvalid, SmsRateLimited, SmsCodeExpired) as e:
            return e
        return None

    results = await asyncio.gather(*[attempt(wrong) for _ in range(199)], attempt(code))
    assert results[-1] is not None, "верный код прошёл в хвосте пачки — бюджет не атомарен"
    assert sum(isinstance(r, SmsCodeInvalid) for r in results) <= s.sms_max_verify_attempts


async def test_staggered_stream_cannot_exceed_attempt_budget() -> None:
    """Подпись волны 0 (security H-1): не пачка в ногу, а поток со сдвигом и задержкой Valkey.

    Первая правка читала код до INCR и стирала счётчик на замке — запрос, прочитавший код до
    замка, получал свежий счётчик, и поток давал десятки сравнений на код. Теперь сравнений —
    ровно бюджет, при любом сдвиге."""
    import asyncio
    import random

    class _Laggy:
        def __init__(self, inner: FakeRedis) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> object:
            attr = getattr(self._inner, name)
            # `pipeline()` у redis.asyncio синхронная фабрика: задержку получат её команды.
            if not callable(attr) or name == "pipeline":
                return attr

            async def call(*a: object, **kw: object) -> object:
                await asyncio.sleep(random.uniform(0.0002, 0.0015))  # noqa: S311
                return await attr(*a, **kw)

            return call

    s = get_settings()
    for seed in range(5):
        random.seed(seed)
        svc = SmsService(_Laggy(FakeRedis(decode_responses=True)), DevSmsProvider(), s)  # type: ignore[arg-type]
        code, _ = await svc.request_code(PHONE)
        wrong = _flip(code)
        compared = 0

        async def attempt(delay: float, svc: SmsService = svc, wrong: str = wrong) -> None:
            nonlocal compared
            await asyncio.sleep(delay)
            try:
                await svc.verify_code(PHONE, wrong)
            except SmsCodeInvalid:
                compared += 1
            except (SmsRateLimited, SmsCodeExpired):
                pass

        await asyncio.gather(*[attempt(i * 0.00005) for i in range(200)])
        assert compared <= s.sms_max_verify_attempts, (seed, compared)

    # Волна 1 (§1.4, повторная проверка security 19.10): поток догадок сквозь выдачу нового кода.
    # Раньше возврат попытки декрементом уводил счётчик в −1, а код писался раньше сброса
    # счётчика — до 10 сравнений на свежий код. Теперь без DECR и выдача одной транзакцией.
    for seed in range(3):
        random.seed(seed)
        raw = FakeRedis(decode_responses=True)
        svc = SmsService(_Laggy(raw), DevSmsProvider(), s)  # type: ignore[arg-type]
        compared = 0

        async def guess(delay: float, svc: SmsService = svc) -> None:
            nonlocal compared
            await asyncio.sleep(delay)
            try:
                await svc.verify_code(PHONE, "0000")
            except SmsCodeInvalid:
                compared += 1
            except (SmsRateLimited, SmsCodeExpired):
                pass
            else:
                compared += 1

        async def issue(svc: SmsService = svc) -> None:
            await asyncio.sleep(0.03)
            await svc.request_code(PHONE)

        await asyncio.gather(issue(), *[guess(i * 0.0005) for i in range(200)])
        assert compared <= s.sms_max_verify_attempts, ("reissue", seed, compared)


async def test_lock_keeps_the_attempt_counter() -> None:
    """Замок не стирает счётчик: запрос, прошедший проверку замка до его установки, всё равно
    упирается в исчерпанный бюджет, а не начинает его заново."""
    redis = FakeRedis(decode_responses=True)
    svc = SmsService(redis, DevSmsProvider(), get_settings())
    s = get_settings()
    code, _ = await svc.request_code(PHONE)
    for _ in range(s.sms_max_verify_attempts):
        with pytest.raises(SmsCodeInvalid):
            await svc.verify_code(PHONE, _flip(code))
    assert int(await redis.get(f"sms:att:{PHONE}")) == s.sms_max_verify_attempts
    await redis.delete(f"sms:lock:{PHONE}")  # запрос, проскочивший проверку замка раньше
    # Код на замке стёрт, поэтому сравнивать нечего: отказ «код истёк» или «лимит», но не вход.
    # Волна 1 (§1.4): попытку без кода больше не списывают и не возвращают — счётчик не трогается.
    with pytest.raises((SmsRateLimited, SmsCodeExpired)):
        await svc.verify_code(PHONE, code)
    assert int(await redis.get(f"sms:att:{PHONE}")) == s.sms_max_verify_attempts
