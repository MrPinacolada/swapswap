"""D-11 (decided): SigmaSMS — flash call primary + SMS-фолбэк нативным каскадом провайдера.

Сетевых вызовов нет: форма запроса (= контракт D-11) тестируется через build_body(); отправка —
через httpx.MockTransport; прод-гарды — через копию Settings.
"""

from __future__ import annotations

import httpx
import pytest

from app.core.config import Settings, get_settings
from app.services.sms_service import (
    SigmaSmsProvider,
    SmsSendFailed,
    SmsUnroutablePhone,
    is_routable_ru_mobile,
)


def _settings_copy(**over: object):  # noqa: ANN202
    # Для build_body/send: валидация не нужна, только значения полей.
    return get_settings().model_copy(update=dict(over))


def _prod(**over: object) -> dict[str, object]:
    """Минимальный валидный prod-набор (зеркало test_consent._prod) — чтобы дойти
    до D-11-гардов, не спотыкаясь о более ранние."""
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "acquisition_ip_hmac_secret": "y" * 40,
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
    }
    base.update(over)
    return base


def test_build_body_otpcall_default_with_sms_cascade() -> None:
    """Primary по умолчанию — OTPcall (type=voice, робот диктует код): flash call у операторов
    режется (боевая доставка ~65%), voice доходит и на МТС."""
    s = _settings_copy(sigma_sender="SWAP", sigma_voice_sender="74956665610")
    body = SigmaSmsProvider(s).build_body("+79991234567", "123456")
    assert body["type"] == "voice"
    # sender — системный номер Sigma для OTPcall (фиксирован их докой), text — только цифры.
    assert body["payload"] == {"sender": "74956665610", "text": "123456"}
    assert body["fallbacks"][0]["type"] == "sms"
    assert "123456" in body["fallbacks"][0]["payload"]["text"]


def test_build_body_flashcall_with_sms_cascade() -> None:
    s = _settings_copy(
        sigma_sender="SWAP", sigma_fallback_timeout_sec=50, sigma_primary_channel="flashcall"
    )
    body = SigmaSmsProvider(s).build_body("+79991234567", "123456")
    assert body["recipient"] == "+79991234567"
    assert body["type"] == "flashcall"
    # Код задаём МЫ: payload.text = цифры, подставляются в номер звонящего (контракт Sigma).
    assert body["payload"] == {"sender": "SWAP", "text": "123456"}
    fb = body["fallbacks"][0]
    assert fb["type"] == "sms"
    assert "123456" in fb["payload"]["text"]  # СМС-фолбэк несёт ТОТ ЖЕ код
    assert fb["$options"]["onStatus"] == ["failed"]
    assert fb["$options"]["onTimeout"] == {"timeout": 50, "except": ["delivered", "seen"]}
    # Data-minimization (# D-11): только номер и код, никаких других ключей верхнего уровня.
    assert set(body.keys()) == {"recipient", "type", "payload", "fallbacks"}


async def test_send_posts_token_without_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"id": "abc", "recipient": "+7...", "status": "pending"})

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: orig_client(transport=transport, **kw)
    )
    s = _settings_copy(sigma_api_token="tok-123", sigma_api_url="https://online.sigmasms.ru/api")
    await SigmaSmsProvider(s).send("+79991234567", "123456")
    assert seen["auth"] == "tok-123"  # сырой токен, БЕЗ префикса Bearer (контракт Sigma)
    assert seen["url"] == "https://online.sigmasms.ru/api/sendings"


async def test_send_non_200_raises_send_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(401, text="Invalid token")
    )
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: orig_client(transport=transport, **kw)
    )
    with pytest.raises(SmsSendFailed):
        await SigmaSmsProvider(_settings_copy(sigma_api_token="x")).send("+79991234567", "123456")


# ── H-1 / жалоба 2026-08-17: тип сбоя → судьба кода (ревью правок 2026-08-20) ──


def _mock_httpx(monkeypatch: pytest.MonkeyPatch, handler: object) -> None:
    """Подменить транспорт httpx, не трогая остальной клиент (таймаут, заголовки, URL)."""
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    orig_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_client(transport=transport, **kw))


async def test_non_200_marks_the_code_as_undelivered(monkeypatch: pytest.MonkeyPatch) -> None:
    """Шлюз ОТВЕТИЛ и отказал — значит звонка не было и код никто не услышал: его обязан убить
    вызывающий (`request_code`), иначе живой код с полным бюджетом попыток висит в Valkey и
    сбоящий провайдер превращается в неограниченный перебор — это и есть H-1.

    Ревью правок 2026-08-20: само отображение «тип сбоя → флаг» не проверял НИКТО.
    `test_send_non_200_raises_send_failed` смотрит только на ТИП исключения и остаётся зелёным
    при любом значении флага, а тесты `test_sms_service.py` бьют выше провайдера — через фейки,
    которые флаг ЗАХАРДКОЖИВАЮТ сами и потому подтверждают лишь собственную заглушку.
    """
    _mock_httpx(monkeypatch, lambda _req: httpx.Response(401, text="Invalid token"))
    with pytest.raises(SmsSendFailed) as e:
        await SigmaSmsProvider(_settings_copy(sigma_api_token="x")).send("+79991234567", "123456")
    assert e.value.maybe_delivered is False


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("timed out"),
    ],
    ids=["connect-error", "read-timeout"],
)
async def test_network_failure_keeps_the_code_alive(
    monkeypatch: pytest.MonkeyPatch, exc: httpx.HTTPError
) -> None:
    """Сеть оборвалась ДО ответа — мы не знаем, дошёл ли запрос: звонок мог уйти, человек мог код
    услышать. Убивать код здесь значит показывать «код устарел» тому, кто ввёл верный, — жалоба
    2026-08-17. Поэтому `maybe_delivered=True`, код доживает свой TTL.

    Сетевого сбоя в файле не было вовсе, покрыта была только ветка ответа шлюза.
    """

    def handler(_req: httpx.Request) -> httpx.Response:
        raise exc

    _mock_httpx(monkeypatch, handler)
    with pytest.raises(SmsSendFailed) as e:
        await SigmaSmsProvider(_settings_copy(sigma_api_token="x")).send("+79991234567", "123456")
    assert e.value.maybe_delivered is True


def test_prod_guard_sigma_requires_token() -> None:
    with pytest.raises(ValueError, match="SIGMA_API_TOKEN"):
        Settings(_env_file=None, **_prod(sms_provider="sigma", sigma_api_token=""))  # type: ignore[arg-type]
    # С токеном прод-конфиг валиден (warning про TRUSTED_HOSTS и пр. — допустимы).
    Settings(_env_file=None, **_prod(sms_provider="sigma", sigma_api_token="tok"))  # type: ignore[arg-type]


def test_prod_guard_dev_provider_warns() -> None:
    with pytest.warns(UserWarning, match="SMS_PROVIDER is 'dev'"):
        Settings(_env_file=None, **_prod(sms_provider="dev"))  # type: ignore[arg-type]


def test_prod_guard_unknown_provider_refuses_boot() -> None:
    with pytest.raises(ValueError, match="SMS_PROVIDER"):
        Settings(_env_file=None, **_prod(sms_provider="twilio"))  # type: ignore[arg-type]


# ── Немаршрутизируемые номера: не тратим платный вызов и не врём про аварию (2026-08-18) ──


@pytest.mark.parametrize(
    ("phone", "routable"),
    [
        ("+79001234567", True),
        ("+79991112233", True),
        ("+74951234567", False),  # РФ, но городской — SMS не доедет
        ("+12025550123", False),  # иностранный — шлюз РФ-резидент, да и лента гиперлокальна
        ("+7900123456", False),  # на цифру короче
        ("+790012345678", False),  # на цифру длиннее
    ],
)
def test_ru_mobile_predicate(phone: str, routable: bool) -> None:
    assert is_routable_ru_mobile(phone) is routable


async def test_unroutable_phone_never_reaches_the_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Семь таких запросов за сутки ушли на платный шлюз и вернулись 422, а мы отдавали 502:
    и деньги, и ложная тревога «провайдер лежит». Теперь не выходим наружу вообще."""
    s = get_settings()
    monkeypatch.setattr(s, "sigma_api_url", "https://example.invalid/api")
    monkeypatch.setattr(s, "sigma_api_token", "t")

    called = False

    class _Boom(httpx.AsyncClient):
        async def post(self, *a: object, **kw: object) -> httpx.Response:  # pragma: no cover
            nonlocal called
            called = True
            raise AssertionError("шлюз не должен вызываться")

    monkeypatch.setattr(httpx, "AsyncClient", _Boom)
    with pytest.raises(SmsUnroutablePhone) as e:
        await SigmaSmsProvider(s).send("+74951234567", "1234")
    assert not called
    assert e.value.status_code == 400  # ошибка ввода, а не авария
    assert e.value.error == "phone_unroutable"


async def test_accepted_send_survives_an_unparsable_body(monkeypatch: pytest.MonkeyPatch) -> None:
    """200 + мусор в теле = отправка ПРИНЯТА. Разбор тела не имеет права ломать успех.

    Ревью правок 2026-08-20: `resp.json()` стоял голым, и 200 с не-JSON телом поднимал
    `JSONDecodeError`. Он НЕ `SmsSendFailed`, поэтому развилка kill/keep в `request_code` не
    отрабатывала вовсе — получался худший исход сразу: код оставался жить (как при успехе), а
    кулдаун и суточный кап сгорали (как при отказе). Человек при этом видел 500.

    Тело нужно ровно для одной строки в логе — цена его разбора не может быть выше цены отправки.
    """
    _mock_httpx(monkeypatch, lambda _req: httpx.Response(200, text="<html>502 Bad Gateway</html>"))
    provider = SigmaSmsProvider(_settings_copy())
    await provider.send("+79991234567", "1234")  # не бросает — это и есть проверка


async def test_accepted_send_with_a_normal_body_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Контроль: обычный JSON-ответ по-прежнему проходит той же веткой."""
    _mock_httpx(
        monkeypatch, lambda _req: httpx.Response(200, json={"id": "snd-1", "status": "queued"})
    )
    provider = SigmaSmsProvider(_settings_copy())
    await provider.send("+79991234567", "1234")


async def test_error_body_masks_the_login_code_not_just_the_phone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """MEDIUM (гейт-прогон 2026-08-30): `_mask` чистил только НОМЕР, а тело запроса несёт КОД
    ВХОДА (`payload.text` у flashcall/voice, «Код для входа в SWAP: NNNNNN» у SMS-фолбэка).
    Шлюзы штатно возвращают присланное тело в теле ошибки, строка лога срабатывает на ЛЮБОЙ
    не-200, а логи выдаются наружу админской ручкой `/admin/logs/dump` — внутри жизни кода это
    готовый путь к захвату аккаунта по чужому номеру.

    Эхо запроса воспроизводим буквально: обработчик возвращает 400 с телом запроса.
    """
    phone, code = "+79991234567", "424242"

    def _echo(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=request.content.decode())

    _mock_httpx(monkeypatch, _echo)
    with caplog.at_level("ERROR", logger="app.services.sms_service"):
        with pytest.raises(SmsSendFailed):
            await SigmaSmsProvider(_settings_copy(sigma_api_token="x")).send(phone, code)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert logged, "строка лога об отказе шлюза не написана вовсе"
    assert code not in logged  # ← собственно фикс
    assert phone not in logged and phone.lstrip("+") not in logged  # прежняя защита цела
    assert "***" in logged
