"""Транспорт пушей за одним интерфейсом (D-10 / D-30 / D-129).

ЧТО УХОДИТ ЗА ГРАНИЦУ. `PushPayload` с `extra="forbid"` — структурная гарантия инварианта
D-129 п.2: ни имени, ни телефона, ни названия вещи, ни текста сообщения в конверте нет и
появиться не может, модель отвергает лишнее поле на конструировании. Человекочитаемое
содержимое клиент рендерит локально по `event_type` (`mobile/src/lib/pushCopy.ts`).

Поля `title`/`body` — опциональные и по умолчанию пустые (`push_copy_mode="data"`). Они
существуют потому, что «payload без alert» физически не рисует баннер на iOS (silent push
троттлится системой и не доставляется вовсе, если приложение снято свайпом) и рисует пустое
уведомление на Android. Заполняются они ТОЛЬКО константами из `push_copy.py`, выбранными по
`event_type`, — без единой подстановки. Константа «Хотят твою вещь» не персонализирует и не
расширяет перечень передаваемых ПД; включается одним значением env, владельцем.
⚠️ Класть сюда что-либо, зависящее от конкретного человека или вещи, — прямое нарушение D-129.

ДВА ТРАНСПОРТА, НЕ ОДИН. `make_push_provider` выбирает провайдера ПО ПЛАТФОРМЕ токена:
Android едет FCM HTTP v1 (OAuth2 по сервис-аккаунту, data-only), iOS — напрямую в APNs по
ключу `.p8` (ES256-JWT, HTTP/2). Общего провайдера «на приложение» быть не может. `noop` —
дефолт и kill-switch: он же стоит, когда креды платформы не заданы.

ЗАВИСИМОСТИ — строго по лицензионному вердикту: `pyjwt[crypto]` + `httpx[http2]`, ноль новых
поставщиков. `google-auth`/`firebase-admin`/`aioapns` отвергнуты (свой транспорт мимо
`egress.push_client()` → KZ-туннель их не увидит; async-транспорта нет; для APNs бесполезны).

Доставка — best-effort: исход возвращается вызывающему (`PushResult`), но исключение наружу
не летит, и упавший пуш никогда не ломает запрос и не откатывает БД-переход.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol
from urllib.parse import quote

import httpx
import jwt
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings
from app.core.egress import push_client

_log = logging.getLogger("swap.push")

# ── Конверт ──────────────────────────────────────────────────────────────────────────────────


class PushPayload(BaseModel):
    # extra="forbid" делает границу no-PD структурной: имя/телефон/текст сюда не прицепить
    # даже случайно — модель отвергает неизвестное поле при конструировании.
    model_config = ConfigDict(extra="forbid")

    event_type: str  # «deal:requested», «item:moderated:active», «look:tryon_done», …
    entity_id: int  # deal_id / item_id / look_id — непрозрачен для перевозчика, 0 = сущности нет
    # Константа из push_copy.py, и только она. None = data-only конверт (вариант «буква
    # инварианта»: клиент рисует сам).
    title: str | None = None
    body: str | None = None


# Машинная причина «у нас нет чем это отправить» — отдельный счётчик в аналитике, потому что
# это дефект КОНФИГУРАЦИИ, а не сети провайдера, и чинится он в Coolify, а не ретраем.
NO_TRANSPORT = "no_transport"


class PushOutcome(StrEnum):
    SENT = "sent"
    INVALID_TOKEN = "invalid_token"  # noqa: S105 — исход, не секрет; токен МЁРТВ → удалить строку
    ERROR = "error"  # сеть/квота/конфиг → токен НЕ трогать, это не про него


@dataclass(frozen=True)
class PushResult:
    outcome: PushOutcome
    status: int | None = None  # HTTP-код провайдера (для аналитики)
    reason: str | None = None  # машинная причина провайдера, без ПД


class PushProvider(Protocol):
    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult: ...


class NoopPushProvider:
    """Kill-switch и ТЕСТОВЫЙ рекордер. Отчитывается «доставлено», хотя ничего не отправлял.

    ⚠️ Именно поэтому он больше НЕ используется как фолбэк на ненастроенный транспорт: под
    `push_provider="live"` с одним настроенным каналом (а это первая реальная конфигурация —
    FCM есть, `.p8` ещё ждут) каждый iOS-пуш считался бы отправленным, и метрика, по которой
    решают «работают ли пуши», врала бы. Для этого случая есть `NoTransportProvider`.

    Список отправок держится в памяти и в проде рос бы неограниченно (внутри — токены
    устройств), поэтому он ограничен `maxlen`: тестам хватает, процессу не вредит.
    """

    def __init__(self, maxlen: int = 512) -> None:
        self.sent: list[tuple[str, str, PushPayload]] = []
        self._maxlen = maxlen

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult:
        self.sent.append((token, platform, payload))
        if len(self.sent) > self._maxlen:
            del self.sent[0]
        return PushResult(PushOutcome.SENT)


class NoTransportProvider:
    """Транспорта под платформу нет (креды не заданы или платформа чужая). Честно возвращает
    ошибку, а не «отправлено»: молчание, посчитанное доставкой, — худший из возможных исходов,
    потому что чинить его никто не пойдёт. Токен при этом НЕ мёртв — это про нашу конфигурацию,
    а не про устройство, поэтому исход ERROR, а не INVALID_TOKEN."""

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult:
        _ = (token, payload)
        return PushResult(PushOutcome.ERROR, reason=NO_TRANSPORT)


# ── Каналы Android (таксономия D-129; набор неизменяем после первой сборки) ───────────────────
# Сервер называет канал в data-конверте, потому что data-only сообщение иначе попадёт в
# дефолтный канал и вся таксономия («заглушить болтливый чат, не потеряв „тебя выбрали“»)
# перестанет существовать. Имена зеркалят mobile/src/lib/pushChannels.ts.
_CHANNEL_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("deal:message", "chat"),
    ("feedback:", "chat"),
    ("deal:", "deal"),
    ("item:", "items"),
    ("event:", "items"),
    # Пуши по сохранённому в Shop (05.10): про вещи, как `item:` — тот же канал, новый канал
    # после первой сборки не завести.
    ("shop:", "items"),
    ("look:", "billing"),
    # Волна 5: готовый коллаж мудборда — результат генерации, как готовая примерка.
    ("mood:", "billing"),
    ("billing:", "billing"),
)
_DEFAULT_CHANNEL = "deal"


def channel_for(event_type: str) -> str:
    for prefix, channel in _CHANNEL_BY_PREFIX:
        if event_type.startswith(prefix):
            return channel
    return _DEFAULT_CHANNEL


def collapse_id(payload: PushPayload) -> str:
    """Ключ схлопывания в шторке. Только тип события и числовой id — ПД в нём нет.
    ≤64 байт (требование APNs `apns-collapse-id`)."""
    return f"{payload.event_type}:{payload.entity_id}"[:64]


# ── FCM HTTP v1 ──────────────────────────────────────────────────────────────────────────────

_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 — URL, не секрет
_JWT_BEARER = "urn:ietf:params:oauth:grant-type:jwt-bearer"  # RFC 7523
# Коды FCM v1, означающие «этого токена больше нет». Всё остальное (включая голый
# INVALID_ARGUMENT, который приходит и на кривое ТЕЛО сообщения) токен НЕ убивает: удалить
# живой токен из-за нашей же ошибки в конверте дороже, чем один раз не доставить.
_FCM_DEAD_CODES = frozenset({"UNREGISTERED", "SENDER_ID_MISMATCH"})
_RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


class FcmPushProvider:
    """Android. Data-only сообщение (уведомление рисует клиент), OAuth2 по сервис-аккаунту.

    Обмен JWT→access_token сделан руками (RFC 7523, ~40 строк) вместо `google-auth`: у нас
    весь зарубежный egress ходит одним швом `egress.push_client()` (CONNECT-туннель в KZ), а
    `google-auth` ходит своим транспортом и `proxy=` не увидит. Плюс для APNs он бесполезен —
    получилось бы два стека подписи на одну задачу.
    """

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._client = client  # тесты подсовывают MockTransport; в проде создаём лениво
        self._lock = asyncio.Lock()
        self._access_token: str | None = None
        self._access_exp: float = 0.0
        sa = _load_service_account(settings.push_fcm_service_account_json)
        self._client_email: str = sa.get("client_email", "")
        self._private_key: str = sa.get("private_key", "")
        self._token_uri: str = sa.get("token_uri") or _GOOGLE_TOKEN_URI
        self._project_id: str = settings.push_fcm_project_id or sa.get("project_id", "")

    def _http(self) -> httpx.AsyncClient:
        # Один долгоживущий клиент на процесс: keep-alive к Google дешевле, чем TLS-хендшейк на
        # каждое уведомление (и это отличается от `foreign_client()`, который клиент на запрос).
        if self._client is None:
            self._client = push_client(self._s.push_timeout_sec)
        return self._client

    async def _access(self) -> str:
        async with self._lock:
            if self._access_token and time.time() < self._access_exp - 60:
                return self._access_token
            now = int(time.time())
            assertion = jwt.encode(
                {
                    "iss": self._client_email,
                    "scope": _FCM_SCOPE,
                    "aud": self._token_uri,
                    "iat": now - 60,  # запас на расхождение часов
                    "exp": now + 3600,
                },
                self._private_key,
                algorithm="RS256",
            )
            resp = await self._http().post(
                self._token_uri,
                data={"grant_type": _JWT_BEARER, "assertion": assertion},
                headers={"content-type": "application/x-www-form-urlencoded"},
            )
            resp.raise_for_status()
            data = resp.json()
            self._access_token = str(data["access_token"])
            self._access_exp = time.time() + float(data.get("expires_in", 3600))
            return self._access_token

    def _message(self, token: str, payload: PushPayload) -> dict[str, Any]:
        collapse = collapse_id(payload)
        data: dict[str, str] = {
            "event_type": payload.event_type,
            "entity_id": str(payload.entity_id),
            # expo-notifications читает канал и текст из data-ключей; `tag` схлопывает
            # повторное уведомление по той же сущности вместо второй строки в шторке.
            "channelId": channel_for(payload.event_type),
            "tag": collapse,
        }
        if payload.title:
            data["title"] = payload.title
        if payload.body:
            data["message"] = payload.body
        return {
            "message": {
                "token": token,
                "data": data,
                "android": {
                    "priority": "high",
                    "collapse_key": collapse,
                    "ttl": f"{self._s.push_ttl_sec}s",
                },
            }
        }

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult:
        _ = platform
        url = f"https://fcm.googleapis.com/v1/projects/{self._project_id}/messages:send"
        body = self._message(token, payload)
        attempts = max(1, self._s.push_retry_max + 1)
        last = PushResult(PushOutcome.ERROR, reason="not_attempted")
        for attempt in range(attempts):
            try:
                access = await self._access()
                resp = await self._http().post(
                    url,
                    json=body,
                    headers={
                        "authorization": f"Bearer {access}",
                        "content-type": "application/json; charset=UTF-8",
                    },
                )
            except httpx.HTTPError as exc:
                # Сеть сломалась — это НЕ «токен мёртв». Токен не трогаем.
                last = PushResult(PushOutcome.ERROR, reason=type(exc).__name__)
            else:
                if resp.status_code == 200:
                    return PushResult(PushOutcome.SENT, status=200)
                code = _fcm_error_code(resp)
                if resp.status_code == 404 or code in _FCM_DEAD_CODES:
                    return PushResult(
                        PushOutcome.INVALID_TOKEN,
                        status=resp.status_code,
                        reason=code or "not_found",
                    )
                if resp.status_code in (401, 403):
                    self._access_token = None  # протух/отозван — переминтуем на следующем круге
                last = PushResult(PushOutcome.ERROR, status=resp.status_code, reason=code)
                if resp.status_code not in _RETRY_STATUSES and resp.status_code not in (401, 403):
                    return last  # 4xx по существу запроса ретраем не чинится
            if attempt + 1 < attempts:
                await asyncio.sleep(self._s.push_retry_backoff_sec * (attempt + 1))
        return last


def _load_service_account(raw: str) -> dict[str, Any]:
    """Сервис-аккаунт приходит ОДНОЙ env-переменной (файла на диске нет — его нечем закрыть в
    .gitignore надёжно). Пустая/битая строка не роняет старт: провайдер просто не соберётся,
    а прод-гард в config.py не даст включить `push_provider=live` без неё."""
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        _log.error("PUSH_FCM_SERVICE_ACCOUNT_JSON is not valid JSON — FCM disabled")
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _fcm_error_code(resp: httpx.Response) -> str | None:
    try:
        err = resp.json().get("error") or {}
    except ValueError:
        return None
    for detail in err.get("details") or []:
        if isinstance(detail, dict) and detail.get("errorCode"):
            return str(detail["errorCode"])
    status = err.get("status")
    return str(status) if status else None


# ── APNs (HTTP/2, прямо с нашего бэкенда, без Firebase и без Expo Push) ───────────────────────

_APNS_PROD = "https://api.push.apple.com"
_APNS_SANDBOX = "https://api.sandbox.push.apple.com"
# Apple отдаёт TooManyProviderTokenUpdates, если переподписывать провайдерский JWT чаще ~20
# минут; жить он может час. 50 минут — середина, без риска с обеих сторон.
_APNS_JWT_TTL_SEC = 50 * 60
_APNS_DEAD_REASONS = frozenset({"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"})


class ApnsPushProvider:
    """iOS. Прямой HTTP/2 в APNs по ключу `.p8` (ES256-JWT), без Firebase и без Expo Push.

    Соединение долгоживущее (Apple прямо просит не открывать его на каждое уведомление) —
    поэтому здесь module-scope-клиент на процесс, а не `foreign_client()` на вызов.
    """

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._client = client
        self._lock = asyncio.Lock()
        self._jwt: str | None = None
        self._jwt_iat: float = 0.0
        self._host = _APNS_SANDBOX if settings.push_apns_use_sandbox else _APNS_PROD

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = push_client(self._s.push_timeout_sec, http2=True)
        return self._client

    async def _bearer(self) -> str:
        async with self._lock:
            if self._jwt and time.time() - self._jwt_iat < _APNS_JWT_TTL_SEC:
                return self._jwt
            now = int(time.time())
            self._jwt = jwt.encode(
                {"iss": self._s.push_apns_team_id, "iat": now},
                self._s.push_apns_key_p8,
                algorithm="ES256",
                headers={"kid": self._s.push_apns_key_id},
            )
            self._jwt_iat = float(now)
            return self._jwt

    def _envelope(self, payload: PushPayload) -> tuple[dict[str, Any], dict[str, str]]:
        alert = bool(payload.title or payload.body)
        aps: dict[str, Any] = {}
        if alert:
            aps["alert"] = {"title": payload.title or "", "body": payload.body or ""}
            aps["sound"] = "default"
            aps["thread-id"] = collapse_id(payload)
            aps["interruption-level"] = "active"
        else:
            # Без `alert` система баннер не рисует — это silent push, и Apple его троттлит.
            # Осознанная цена варианта «буква инварианта» (push_copy_mode="data").
            aps["content-available"] = 1
        envelope = {"event_type": payload.event_type, "entity_id": payload.entity_id}
        # `expo-notifications` на iOS отдаёт в `content.data` только ключ `body` удалённого пуша:
        # без него тап по любому пушу на iPhone открывал приложение без перехода (07.10).
        # Верхний уровень оставлен для клиентов, которые читают полный payload.
        body = {"aps": aps, **envelope, "body": envelope}
        headers = {
            "authorization": "",  # проставляется в send()
            "apns-topic": self._s.push_apns_topic,
            "apns-push-type": "alert" if alert else "background",
            "apns-priority": "10" if alert else "5",
            "apns-expiration": str(int(time.time()) + self._s.push_ttl_sec),
            "apns-collapse-id": collapse_id(payload),
        }
        return body, headers

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> PushResult:
        _ = platform
        body, headers = self._envelope(payload)
        attempts = max(1, self._s.push_retry_max + 1)
        last = PushResult(PushOutcome.ERROR, reason="not_attempted")
        for attempt in range(attempts):
            try:
                headers["authorization"] = f"bearer {await self._bearer()}"
                # quote(safe="") обязателен: токен приходит от аутентифицированного клиента, а
                # httpx нормализует путь. `../../3/device/<чужой токен>` уехало бы на ЧУЖОЕ
                # устройство под нашим провайдерским JWT, `abc?x=1` подмешало бы query.
                # Валидатор в api/push.py режет такие значения ещё на входе — это второй рубеж.
                resp = await self._http().post(
                    f"{self._host}/3/device/{quote(token, safe='')}", json=body, headers=headers
                )
            # httpx.InvalidURL НЕ наследуется от HTTPError (проверено: MRO — Exception), поэтому
            # ловится отдельно: иначе он пролетал бы мимо ретрая наружу.
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                last = PushResult(PushOutcome.ERROR, reason=type(exc).__name__)
            else:
                if resp.status_code == 200:
                    return PushResult(PushOutcome.SENT, status=200)
                reason = _apns_reason(resp)
                if resp.status_code == 410 or reason in _APNS_DEAD_REASONS:
                    return PushResult(
                        PushOutcome.INVALID_TOKEN, status=resp.status_code, reason=reason or "gone"
                    )
                if reason == "ExpiredProviderToken":
                    self._jwt = None
                last = PushResult(PushOutcome.ERROR, status=resp.status_code, reason=reason)
                if resp.status_code not in _RETRY_STATUSES and reason != "ExpiredProviderToken":
                    return last
            if attempt + 1 < attempts:
                await asyncio.sleep(self._s.push_retry_backoff_sec * (attempt + 1))
        return last


def _apns_reason(resp: httpx.Response) -> str | None:
    try:
        reason = resp.json().get("reason")
    except ValueError:
        return None
    return str(reason) if reason else None


# ── Выбор провайдера ─────────────────────────────────────────────────────────────────────────

FCM_PLATFORMS = frozenset({"fcm", "android"})
APNS_PLATFORMS = frozenset({"ios"})


def fcm_credentials_error(s: Settings) -> str | None:
    """Что именно не так с FCM-кредами, человеческим текстом. `None` = всё на месте.

    Проверяется СОДЕРЖИМОЕ, а не факт непустой строки. Самый вероятный способ включить пуши и
    не заметить, что они не работают: вставить сервис-аккаунт в textarea Coolify и обрезать его
    на первом переносе строки. Тогда `_load_service_account` вернёт `{}`, провайдер соберётся с
    пустым ключом, `jwt.encode` будет падать на КАЖДОЙ отправке — а «есть ли переменная» скажет
    «есть»."""
    if not s.push_fcm_project_id and not s.push_fcm_service_account_json:
        return "not configured"
    if not s.push_fcm_project_id:
        return "PUSH_FCM_PROJECT_ID is empty"
    if not s.push_fcm_service_account_json.strip():
        return "PUSH_FCM_SERVICE_ACCOUNT_JSON is empty"
    sa = _load_service_account(s.push_fcm_service_account_json)
    if not sa:
        return "PUSH_FCM_SERVICE_ACCOUNT_JSON is not a JSON object"
    missing = [k for k in ("client_email", "private_key") if not sa.get(k)]
    if missing:
        return f"service account JSON has no {', '.join(missing)}"
    if "BEGIN" not in str(sa.get("private_key", "")):
        return "service account private_key is not a PEM block"
    return None


def apns_credentials_error(s: Settings) -> str | None:
    """То же для APNs. `.p8` из портала Apple — PEM; в переменной окружения он чаще всего
    приезжает с ЭКРАНИРОВАННЫМИ переносами (обратный слэш и «n» двумя символами). Их
    разворачивает валидатор в config.py; здесь проверяется результат: `jwt.encode(ES256)`
    на строке без настоящих переносов падает на каждой отправке."""
    parts = (s.push_apns_key_p8, s.push_apns_key_id, s.push_apns_team_id, s.push_apns_topic)
    if not any(parts):
        return "not configured"
    named = (
        ("PUSH_APNS_KEY_P8", s.push_apns_key_p8),
        ("PUSH_APNS_KEY_ID", s.push_apns_key_id),
        ("PUSH_APNS_TEAM_ID", s.push_apns_team_id),
        ("PUSH_APNS_TOPIC", s.push_apns_topic),
    )
    empty = [name for name, value in named if not value]
    if empty:
        return f"{', '.join(empty)} is empty"
    key = s.push_apns_key_p8
    if "BEGIN" not in key or "PRIVATE KEY" not in key or "\n" not in key:
        return "PUSH_APNS_KEY_P8 is not a PEM private key (paste the whole .p8, newlines included)"
    return None


def fcm_configured(s: Settings) -> bool:
    return fcm_credentials_error(s) is None


def apns_configured(s: Settings) -> bool:
    return apns_credentials_error(s) is None


def make_push_provider(settings: Settings, platform: str = "") -> PushProvider:
    """Провайдер ПОД ПЛАТФОРМУ токена.

    `push_provider != "live"` → `NoopPushProvider`: фича выключена целиком, и до провайдера дело
    всё равно не доходит (`push_service._notify` выходит на первом гарде).

    `live`, но транспорта под платформу нет → `NoTransportProvider`, а НЕ noop. Прод-гард
    сознательно разрешает `live` с одним настроенным каналом, то есть «FCM есть, APNs нет» —
    штатная конфигурация, а не авария. С noop'ом каждый iOS-пуш в ней писал бы `push_send:sent`,
    не выйдя из процесса."""
    if settings.push_provider != "live":
        return NoopPushProvider()
    if platform in FCM_PLATFORMS:
        error = fcm_credentials_error(settings)
        if error is None:
            return FcmPushProvider(settings)
        _log.warning("push: FCM unusable (%s) → no transport for platform=%s", error, platform)
    elif platform in APNS_PLATFORMS:
        error = apns_credentials_error(settings)
        if error is None:
            return ApnsPushProvider(settings)
        _log.warning("push: APNs unusable (%s) → no transport for platform=%s", error, platform)
    else:
        _log.warning("push: no transport for platform=%r", platform)
    return NoTransportProvider()
