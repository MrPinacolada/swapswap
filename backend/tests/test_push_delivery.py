"""Транспорт пушей: FCM HTTP v1 и APNs (D-129, релиз 1).

Сеть здесь НЕ трогается ни разу — оба провайдера получают `httpx.MockTransport`. Это важно
понимать правильно: мок проверяет ФОРМУ запроса и разбор ответа. Он не доказывает ни одной
строки из §7 плана — ни что FCM примет наш конверт, ни что Apple примет наш JWT, ни что
`UNREGISTERED` придёт именно так. Всё это проверяется только на живых кредах и живом устройстве.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services.push import (
    NO_TRANSPORT,
    ApnsPushProvider,
    FcmPushProvider,
    NoopPushProvider,
    NoTransportProvider,
    PushOutcome,
    PushPayload,
    apns_credentials_error,
    channel_for,
    fcm_credentials_error,
    make_push_provider,
)

# ── ключи (генерируются один раз на модуль: RSA-2048 стоит заметных миллисекунд) ──────────────

_RSA_PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    .decode()
)
_EC_PEM = (
    ec.generate_private_key(ec.SECP256R1())
    .private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    .decode()
)

_SERVICE_ACCOUNT = json.dumps(
    {
        "type": "service_account",
        "project_id": "swap-test",
        "client_email": "push@swap-test.iam.gserviceaccount.com",
        "private_key": _RSA_PEM,
        "token_uri": "https://oauth2.googleapis.com/token",
    }
)


def _fcm_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = get_settings()
    monkeypatch.setattr(s, "push_provider", "live")
    monkeypatch.setattr(s, "push_fcm_project_id", "swap-test")
    monkeypatch.setattr(s, "push_fcm_service_account_json", _SERVICE_ACCOUNT)
    return s


def _apns_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = get_settings()
    monkeypatch.setattr(s, "push_provider", "live")
    monkeypatch.setattr(s, "push_apns_key_p8", _EC_PEM)
    monkeypatch.setattr(s, "push_apns_key_id", "ABC123DEFG")
    monkeypatch.setattr(s, "push_apns_team_id", "4SD7ASZ9R8")
    monkeypatch.setattr(s, "push_apns_topic", "ru.swap.app")
    monkeypatch.setattr(s, "push_apns_use_sandbox", False)
    return s


# ── конверт ──────────────────────────────────────────────────────────────────────────────────


def test_payload_still_forbids_unknown_fields() -> None:
    """Появление опциональных title/body не должно ослабить extra="forbid" (D-129 п.2)."""
    with pytest.raises(ValidationError):
        PushPayload(event_type="deal:accepted", entity_id=1, name="Аня")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        PushPayload(event_type="deal:accepted", entity_id=1, item_title="Платье")  # type: ignore[call-arg]


def test_payload_text_is_optional() -> None:
    p = PushPayload(event_type="deal:accepted", entity_id=1)
    assert p.title is None and p.body is None


def test_channel_taxonomy_matches_categories() -> None:
    # Чат отделён от сделок НЕ ради красоты: importance Android-канала после создания
    # неизменяем, и склейка навсегда лишила бы человека возможности заглушить болтливый чат,
    # не потеряв «тебя выбрали».
    assert channel_for("deal:message") == "chat"
    assert channel_for("feedback:replied") == "chat"
    assert channel_for("deal:accepted") == "deal"
    assert channel_for("item:moderated:active") == "items"
    assert channel_for("event:cancelled") == "items"
    assert channel_for("look:tryon_done") == "billing"
    assert channel_for("billing:credited") == "billing"


# ── выбор провайдера ─────────────────────────────────────────────────────────────────────────


def test_make_push_provider_default_noop() -> None:
    assert isinstance(make_push_provider(get_settings()), NoopPushProvider)


def test_make_push_provider_picks_transport_per_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = _fcm_settings(monkeypatch)
    _apns_settings(monkeypatch)
    assert isinstance(make_push_provider(s, "fcm"), FcmPushProvider)
    assert isinstance(make_push_provider(s, "ios"), ApnsPushProvider)
    # Ни один транспорт не обслуживает обе платформы — это и есть смысл выбора по платформе.
    assert isinstance(make_push_provider(s, "rustore"), NoTransportProvider)


def test_missing_creds_are_no_transport_not_a_silent_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Полуконфигурация (FCM есть, APNs ещё нет) — первая реальная конфигурация прода, и
    прод-гард её РАЗРЕШАЕТ. Раньше ненастроенная платформа получала noop, а тот возвращает
    `SENT`: каждый iOS-пуш считался доставленным, не выйдя из процесса, и метрика, по которой
    решают «работают ли пуши», врала."""
    s = _fcm_settings(monkeypatch)
    monkeypatch.setattr(s, "push_apns_key_p8", "")
    monkeypatch.setattr(s, "push_apns_key_id", "")
    monkeypatch.setattr(s, "push_apns_team_id", "")
    monkeypatch.setattr(s, "push_apns_topic", "")
    provider = make_push_provider(s, "ios")
    assert isinstance(provider, NoTransportProvider)


async def test_no_transport_provider_reports_error_not_sent() -> None:
    result = await NoTransportProvider().send(
        token="t", platform="ios", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.ERROR
    assert result.reason == NO_TRANSPORT


def test_broken_service_account_json_is_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Самый вероятный способ включить пуши и не заметить, что они не работают: вставить
    сервис-аккаунт в textarea Coolify и обрезать его на первом переносе строки."""
    s = get_settings()
    monkeypatch.setattr(s, "push_provider", "live")
    monkeypatch.setattr(s, "push_fcm_project_id", "swap-test")
    monkeypatch.setattr(s, "push_fcm_service_account_json", '{"project_id": "swap-test"')
    assert fcm_credentials_error(s) is not None
    assert isinstance(make_push_provider(s, "fcm"), NoTransportProvider)


def test_apns_key_without_real_newlines_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _apns_settings(monkeypatch)
    one_line = "-----BEGIN PRIVATE KEY-----abc-----END PRIVATE KEY-----"
    monkeypatch.setattr(s, "push_apns_key_p8", one_line)
    assert apns_credentials_error(s) is not None


# ── прод-гард ────────────────────────────────────────────────────────────────────────────────


def _prod(**over: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "production",
        "jwt_secret": "x" * 64,
        "item_geo_secret": "y" * 64,
        "phone_hash_salt": "z" * 32,
        "sms_dev_mode": False,
        "sms_provider": "dev",
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://s3.example.com/swap-public",
        "neuro_provider": "stub",
        "tryon_provider": "disabled",
        "billing_enabled": False,
        "captcha_enabled": False,
        "webauthn_required": False,
        "admin_password": "",
        "tg_bot_token": "",
    }
    base.update(over)
    return Settings(**base)


def test_prod_guard_allows_noop() -> None:
    """Kill-switch в проде законен: пуши просто выключены (и это состояние на 2026-08-31)."""
    with pytest.warns(UserWarning):
        assert _prod(push_provider="noop").push_provider == "noop"


def test_prod_guard_rejects_unknown_provider() -> None:
    # Раньше значение "fcm" ПРОХОДИЛО валидацию и молча падало в noop: прод считал, что пуши
    # включены, а их не было. Теперь такой конфиг не стартует.
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="PUSH_PROVIDER"):
        _prod(push_provider="fcm")


def test_prod_guard_rejects_live_without_any_transport() -> None:
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="at least one"):
        _prod(push_provider="live")


def test_prod_guard_rejects_half_configured_fcm() -> None:
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="unusable"):
        _prod(push_provider="live", push_fcm_project_id="swap-test")


def test_prod_guard_rejects_half_configured_apns() -> None:
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="unusable"):
        _prod(push_provider="live", push_apns_key_id="ABC123DEFG")


def test_prod_guard_rejects_truncated_service_account() -> None:
    """Гард смотрит на СОДЕРЖИМОЕ. Прежний проверял «переменная задана» — и обрезанный JSON
    поднимал контейнер, показывал зелёный /health/deep и падал на каждой отправке."""
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="unusable"):
        _prod(
            push_provider="live",
            push_fcm_project_id="swap-test",
            push_fcm_service_account_json='{"project_id": "swap-test",',
        )


def test_apns_key_escaped_newlines_are_normalized() -> None:
    """`.p8` в env почти всегда приезжает одной строкой с последовательностями «backslash n»:
    Coolify не умеет многострочное значение. Без разворота `jwt.encode(ES256)` падал бы на
    каждой отправке — молча, потому что доставка best-effort."""
    escaped = _EC_PEM.replace("\n", "\\n")
    with pytest.warns(UserWarning):
        s = _prod(
            push_provider="live",
            push_apns_key_p8=escaped,
            push_apns_key_id="ABC123DEFG",
            push_apns_team_id="4SD7ASZ9R8",
            push_apns_topic="ru.swap.app",
        )
    assert s.push_apns_key_p8 == _EC_PEM


def test_prod_guard_accepts_one_full_transport() -> None:
    with pytest.warns(UserWarning):
        s = _prod(
            push_provider="live",
            push_fcm_project_id="swap-test",
            push_fcm_service_account_json=_SERVICE_ACCOUNT,
        )
    assert s.push_provider == "live"


def test_prod_guard_rejects_bad_copy_mode() -> None:
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="PUSH_COPY_MODE"):
        _prod(push_copy_mode="pretty")


# ── FCM ──────────────────────────────────────────────────────────────────────────────────────

_FCM_URL = "https://fcm.googleapis.com/v1/projects/swap-test/messages:send"


class _FcmRecorder:
    def __init__(self, *, send_status: int = 200, send_body: dict[str, Any] | None = None):
        self.token_calls = 0
        self.sends: list[httpx.Request] = []
        self._status = send_status
        self._body = send_body or {"name": "projects/swap-test/messages/1"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            self.token_calls += 1
            return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})
        self.sends.append(request)
        return httpx.Response(self._status, json=self._body)


def _fcm(monkeypatch: pytest.MonkeyPatch, rec: _FcmRecorder) -> FcmPushProvider:
    return FcmPushProvider(
        _fcm_settings(monkeypatch),
        client=httpx.AsyncClient(transport=httpx.MockTransport(rec)),
    )


async def test_fcm_sends_data_only_message(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _FcmRecorder()
    provider = _fcm(monkeypatch, rec)
    result = await provider.send(
        token="tok-a", platform="fcm", payload=PushPayload(event_type="deal:requested", entity_id=7)
    )
    assert result.outcome is PushOutcome.SENT
    req = rec.sends[0]
    assert str(req.url) == _FCM_URL
    assert req.headers["authorization"] == "Bearer ya29.test"
    body = json.loads(req.content)["message"]
    assert body["token"] == "tok-a"
    assert body["android"]["priority"] == "high"
    assert body["android"]["collapse_key"] == "deal:requested:7"
    assert body["data"]["tag"] == "deal:requested:7"
    assert body["data"] == {
        "event_type": "deal:requested",
        "entity_id": "7",
        "channelId": "deal",
        "tag": "deal:requested:7",
    }
    # data-only: ключа `notification` быть не должно, иначе уведомление рисует система и
    # клиентский роутинг тапа перестаёт работать.
    assert "notification" not in body


async def test_fcm_body_carries_no_pd(monkeypatch: pytest.MonkeyPatch) -> None:
    """Структурный тест инварианта D-129 п.2, а не вера в extra="forbid": смотрим на то, что
    реально ушло по проводу."""
    rec = _FcmRecorder()
    provider = _fcm(monkeypatch, rec)
    await provider.send(
        token="tok-a",
        platform="fcm",
        payload=PushPayload(event_type="deal:accepted", entity_id=42),
    )
    raw = rec.sends[0].content.decode()
    assert len(rec.sends) == 1
    for forbidden in ("Аня", "+7999", "Платье", "@", "Хамовники"):
        assert forbidden not in raw
    data_keys = set(json.loads(raw)["message"]["data"])
    assert data_keys <= {"event_type", "entity_id", "channelId", "tag", "title", "message"}


async def test_fcm_caches_oauth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _FcmRecorder()
    provider = _fcm(monkeypatch, rec)
    payload = PushPayload(event_type="deal:accepted", entity_id=1)
    for _ in range(3):
        await provider.send(token="tok-a", platform="fcm", payload=payload)
    assert rec.token_calls == 1  # один обмен на час, а не на каждое уведомление
    assert len(rec.sends) == 3


async def test_fcm_unregistered_marks_token_dead(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _FcmRecorder(
        send_status=404,
        send_body={"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}},
    )
    result = await _fcm(monkeypatch, rec).send(
        token="dead", platform="fcm", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.INVALID_TOKEN


async def test_fcm_invalid_argument_does_not_kill_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """400 INVALID_ARGUMENT приходит и на кривое ТЕЛО сообщения. Удалять по нему токены значило
    бы вычистить весь парк из-за одной нашей ошибки в конверте."""
    rec = _FcmRecorder(
        send_status=400,
        send_body={
            "error": {"status": "INVALID_ARGUMENT", "details": [{"errorCode": "INVALID_ARGUMENT"}]}
        },
    )
    result = await _fcm(monkeypatch, rec).send(
        token="alive", platform="fcm", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.ERROR
    assert result.status == 400


async def test_fcm_network_failure_is_not_a_dead_token(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("KZ tunnel down", request=request)

    provider = FcmPushProvider(
        _fcm_settings(monkeypatch),
        client=httpx.AsyncClient(transport=httpx.MockTransport(_boom)),
    )
    result = await provider.send(
        token="alive", platform="fcm", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.ERROR


async def test_fcm_retries_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _fcm_settings(monkeypatch)
    monkeypatch.setattr(s, "push_retry_max", 2)
    monkeypatch.setattr(s, "push_retry_backoff_sec", 0.0)
    rec = _FcmRecorder(send_status=503, send_body={"error": {"status": "UNAVAILABLE"}})
    provider = FcmPushProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(rec)))
    result = await provider.send(
        token="tok", platform="fcm", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.ERROR
    assert len(rec.sends) == 3  # первая попытка + ровно push_retry_max ретраев, не «пока не выйдет»


# ── APNs ─────────────────────────────────────────────────────────────────────────────────────


class _ApnsRecorder:
    def __init__(self, *, status: int = 200, body: dict[str, Any] | None = None):
        self.requests: list[httpx.Request] = []
        self._status = status
        self._body = body or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self._status, json=self._body)


def _apns(monkeypatch: pytest.MonkeyPatch, rec: _ApnsRecorder) -> ApnsPushProvider:
    return ApnsPushProvider(
        _apns_settings(monkeypatch),
        client=httpx.AsyncClient(transport=httpx.MockTransport(rec)),
    )


async def test_apns_background_envelope_when_copy_is_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = _ApnsRecorder()
    result = await _apns(monkeypatch, rec).send(
        token="devtok", platform="ios", payload=PushPayload(event_type="deal:accepted", entity_id=5)
    )
    assert result.outcome is PushOutcome.SENT
    req = rec.requests[0]
    assert str(req.url) == "https://api.push.apple.com/3/device/devtok"
    assert req.headers["apns-topic"] == "ru.swap.app"
    assert req.headers["apns-collapse-id"] == "deal:accepted:5"
    # Без alert система баннер не рисует — это silent push, и заголовки обязаны это признавать
    # честно, иначе Apple отвергнет запрос целиком.
    assert req.headers["apns-push-type"] == "background"
    assert req.headers["apns-priority"] == "5"
    body = json.loads(req.content)
    assert body["aps"] == {"content-available": 1}
    assert body["event_type"] == "deal:accepted" and body["entity_id"] == 5
    # `expo-notifications` на iOS читает данные удалённого пуша только из `body` (07.10).
    assert body["body"] == {"event_type": "deal:accepted", "entity_id": 5}


async def test_apns_alert_envelope_when_copy_is_constant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = _ApnsRecorder()
    result = await _apns(monkeypatch, rec).send(
        token="devtok",
        platform="ios",
        payload=PushPayload(
            event_type="deal:accepted", entity_id=5, title="Тебя выбрали", body="Открой чат сделки."
        ),
    )
    assert result.outcome is PushOutcome.SENT
    req = rec.requests[0]
    assert req.headers["apns-push-type"] == "alert"
    assert req.headers["apns-priority"] == "10"
    aps = json.loads(req.content)["aps"]
    assert aps["alert"] == {"title": "Тебя выбрали", "body": "Открой чат сделки."}
    assert aps["interruption-level"] == "active"


async def test_apns_jwt_is_es256_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    import jwt

    rec = _ApnsRecorder()
    provider = _apns(monkeypatch, rec)
    payload = PushPayload(event_type="deal:accepted", entity_id=1)
    for _ in range(3):
        await provider.send(token="devtok", platform="ios", payload=payload)
    tokens = {r.headers["authorization"] for r in rec.requests}
    # Apple отдаёт TooManyProviderTokenUpdates, если переподписывать чаще ~20 минут.
    assert len(tokens) == 1
    raw = rec.requests[0].headers["authorization"].removeprefix("bearer ")
    header = jwt.get_unverified_header(raw)
    assert header["alg"] == "ES256" and header["kid"] == "ABC123DEFG"
    assert jwt.decode(raw, options={"verify_signature": False})["iss"] == "4SD7ASZ9R8"


async def test_apns_410_marks_token_dead(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _ApnsRecorder(status=410, body={"reason": "Unregistered"})
    result = await _apns(monkeypatch, rec).send(
        token="dead", platform="ios", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.INVALID_TOKEN


async def test_apns_server_error_keeps_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _apns_settings(monkeypatch)
    monkeypatch.setattr(s, "push_retry_max", 0)
    rec = _ApnsRecorder(status=503, body={"reason": "ServiceUnavailable"})
    provider = ApnsPushProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(rec)))
    result = await provider.send(
        token="alive", platform="ios", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert result.outcome is PushOutcome.ERROR
    assert result.status == 503


async def test_apns_sandbox_host(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _apns_settings(monkeypatch)
    monkeypatch.setattr(s, "push_apns_use_sandbox", True)
    rec = _ApnsRecorder()
    provider = ApnsPushProvider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(rec)))
    await provider.send(
        token="devtok", platform="ios", payload=PushPayload(event_type="deal:accepted", entity_id=1)
    )
    assert rec.requests[0].url.host == "api.sandbox.push.apple.com"
