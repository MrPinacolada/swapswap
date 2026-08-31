"""Outbound HTTP to FOREIGN hosts (Anthropic/Gemini/fashn and Telegram), optionally via the KZ
egress proxy so RF-blocked hosts stay reachable (D-05/D-37).

The proxy is a CONNECT forward proxy: the backend sends `CONNECT api.anthropic.com:443` and the box
opens a raw TCP tunnel to the real provider. TLS is therefore END-TO-END between this backend and
the provider — the box tunnels bytes, it never terminates TLS, so the API key (Authorization header)
and the user photos never appear in the box's plaintext. A compromised box can drop / observe
metadata, not read the payload.

Storage (Timeweb S3) и SMS — РФ-резиденты, им этот шов не нужен. А вот ПУШИ с 2026-08-31 нужен:
D-129 увёл транспорт на FCM (Google LLC, США) и APNs (Apple Inc., США), то есть оба адресата
зарубежные. Прежняя строка докстринга «push are RF-resident — don't use this» была верна ровно
до отмены RuStore и теперь читалась бы как указание ходить в Apple напрямую.
"""

from __future__ import annotations

import httpx

from app.core.config import get_settings


def foreign_client(timeout: float, *, follow_redirects: bool = True) -> httpx.AsyncClient:
    """An httpx client for a single call to a FOREIGN provider. Routes through
    `settings.egress_proxy_url` (the KZ CONNECT proxy) when set; goes direct otherwise (dev, or a
    provider already reachable from RF). Because it's a CONNECT proxy, the same client instance
    tunnels EVERY request it makes — including fashn's dynamically-returned output-image URL."""
    proxy = get_settings().egress_proxy_url or None
    return httpx.AsyncClient(timeout=timeout, follow_redirects=follow_redirects, proxy=proxy)


def telegram_client(timeout: float) -> httpx.AsyncClient:
    """Клиент для вызова Bot API. Тем же KZ-туннелем, что и AI-провайдеры, — если он задан и не
    выключен флагом `telegram_via_proxy`; иначе напрямую (дев, или хост, которому туннель не нужен).

    ЗАЧЕМ ТУННЕЛЬ ДЛЯ ТЕЛЕГРАМА. `api.telegram.org` с РФ-хоста отвечает через раз, и это не
    догадка: за неделю 02–09.08 `/health/deep` собрал **28 таймаутов** до него плюс `ConnectError`
    туда же. Тогда починили монитор, а не транспорт — пробу сделали «мягкой», чтобы не будила
    ночью (см. `_SOFT_CHECKS` в `ops_service`). Симптом ушёл, причина осталась, и вылезла с другой
    стороны: 27.08 у живого юзера не доехала просьба оплатить примерки (`tgbot sendMessage failed:
    ConnectTimeout`) — то есть ровно тот путь, ради которого касса и делалась.

    Что здесь НЕ решается: если у прокси есть список разрешённых хостов, `api.telegram.org` в него
    надо внести отдельно, иначе `ConnectTimeout` сменится на `ProxyError`. Проверяется пробой
    `tg_bot` в `/health/deep` — она намеренно ходит этим же клиентом, иначе монитор мерил бы не
    тот маршрут, по которому идёт настоящий трафик.

    TLS сквозной, как и у AI-провайдеров: узел видит только `CONNECT api.telegram.org:443` и байты
    туннеля — ни токена бота, ни текстов сообщений в его плоскости нет.
    """
    s = get_settings()
    proxy = (s.egress_proxy_url or None) if s.telegram_via_proxy else None
    return httpx.AsyncClient(timeout=timeout, proxy=proxy)


def push_client(timeout: float, *, http2: bool = False) -> httpx.AsyncClient:
    """Клиент для доставки пушей (FCM / APNs). Тем же KZ-туннелем, что AI-провайдеры и бот, —
    если он задан и не выключен флагом `push_via_proxy`; иначе напрямую.

    ⚠️ ДОЛГОЖИВУЩИЙ, в отличие от `foreign_client()`. Apple прямо просит не открывать
    HTTP/2-соединение на каждое уведомление, а Google не любит TLS-хендшейк на каждое
    сообщение; поэтому провайдеры в `services/push.py` держат ОДИН клиент на процесс.
    Закрывает их `push_service.aclose_providers()` — из lifespan API (`main.py`) и из
    `on_shutdown` воркера. (До 2026-08-31 этот абзац обещал закрытие, а `aclose` не вызывался
    нигде: вреда не было, но ровно так комментарии и перестают значить что-либо.)

    Достижимость `fcm.googleapis.com` / `oauth2.googleapis.com` / `api.push.apple.com` с
    прод-хоста Timeweb НЕ ИЗМЕРЕНА (ресёрч §9). Прецедент рядом: `api.telegram.org` с РФ-хоста
    отвечал через раз (28 таймаутов за неделю в `/health/deep`) и 27.08 уехал в туннель. Отсюда
    флаг: рельс включается одной переменной, без правки кода. Если у прокси есть allowlist —
    все три хоста надо внести отдельно, иначе `ConnectTimeout` сменится на `ProxyError`.

    HTTP/2 нужен только APNs. Внутри CONNECT-туннеля ALPN проходит насквозь (httpcore это
    умеет), но на стенде это ещё не проверено — см. тот же §9.
    """
    s = get_settings()
    proxy = (s.egress_proxy_url or None) if s.push_via_proxy else None
    return httpx.AsyncClient(timeout=timeout, proxy=proxy, http2=http2)
