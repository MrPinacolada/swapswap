"""Серверная валидация Яндекс SmartCaptcha (D-77). Порт koych-me `common/captcha`.

Google-reCAPTCHA-фолбэк оригинала НЕ переносим: аудитория формы — РФ, а ради формы на
десятки заявок в месяц заводить трансграничную передачу в США (ст. 12 152-ФЗ) нечем оправдать.
Остаётся один провайдер — Yandex Cloud, РФ-резидент, обработка по поручению (ч. 3 ст. 6).

Поведение (сохранено дословно, включая три пути МИМО проверки — они осознанные):
  1. `captcha_enabled=false` → пропуск. Глобальный выключатель: код едет в прод раньше, чем
     владелец заведёт платёжный аккаунт Yandex Cloud.
  2. Пустой `smartcaptcha_server_key` → пропуск. Безопасный мерж/деплой до появления ключа;
     флаг без ключа не должен ронять форму.
  3. Токен есть → GET /validate, решение по `status == "ok"`, timeout 5с, без ретраев.
  4. Сам Яндекс недоступен (таймаут/5xx/сетевая ошибка) → FAIL-OPEN + warning. Живых людей
     не блокируем из-за чужой аварии; в этот момент форму держат honeypot, timing и IP-квоты.
  5. Яндекс ответил 4xx (наш ключ неверен или отозван) → FAIL-CLOSED + error. Это не авария,
     а наша ошибка конфигурации, и молча принимать любой токен в ней нельзя (ревью D-78).

Важно: capcha — НЕ единственный слой. Базовая защита (honeypot + timing + IP-квоты + суточный
cap + дедуп по телефону) работает всегда и флагом не выключается — см. api/pickup.py.

Что уходит в Яндекс: токен виджета и IP посетителя. Содержимое полей формы — никогда
(privacy.md §7.1.8). Обучение ML-моделей отключается галкой в настройках сервиса.
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import Settings
from app.core.errors import AppError

_log = logging.getLogger("swap.captcha")

_VALIDATE_URL = "https://smartcaptcha.yandexcloud.net/validate"


class CaptchaFailed(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="captcha_failed",
            message="Проверка не прошла. Пройди её ещё раз и отправь заявку заново.",
            status_code=422,
        )


class CaptchaService:
    def __init__(self, settings: Settings) -> None:
        # Держим сам объект настроек, а не срез значений: Settings — lru_cache-синглтон, и
        # тесты (как и рантайм-тюнинг) меняют атрибуты на нём.
        self._s = settings

    @property
    def active(self) -> bool:
        """Проверка реально работает: включена И ключ заведён. Вызывающему это нужно, чтобы
        решить, что делать с ЗАПРОСОМ БЕЗ ТОКЕНА (при неактивной капче он легитимен)."""
        return self._s.captcha_enabled and bool(self._s.smartcaptcha_server_key)

    async def verify(self, token: str | None, ip: str | None = None) -> bool:
        """true = пропустить (прошла или проверка не применяется). false = не пройдена."""
        if not self._s.captcha_enabled:
            return True
        if not self._s.smartcaptcha_server_key:
            return True
        if not token:
            return False
        try:
            async with httpx.AsyncClient(timeout=self._s.smartcaptcha_timeout_sec) as client:
                resp = await client.get(
                    _VALIDATE_URL,
                    params={
                        "secret": self._s.smartcaptcha_server_key,
                        "token": token,
                        "ip": ip or "",
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            # Ревью D-78: 4xx — это НАША ошибка (неверный или отозванный server key), а не
            # авария Яндекса. Пропускать по ней всё подряд опаснее всего: `active` остаётся
            # True, запросы без токена честно отбиваются 422, форма ВЫГЛЯДИТ защищённой, а на
            # деле принимает любой мусорный токен. Поэтому 4xx — fail-CLOSED и error в лог.
            if 400 <= exc.response.status_code < 500:
                _log.error(
                    "pickup_captcha_misconfigured: smartcaptcha validate http %s — проверь "
                    "SMARTCAPTCHA_SERVER_KEY",
                    exc.response.status_code,
                )
                return False
            _log.warning(
                "pickup_captcha_failopen: smartcaptcha validate http %s",
                exc.response.status_code,
            )
            return True
        except (httpx.HTTPError, ValueError) as exc:
            # ValueError ловит и битый JSON: ответ-заглушку балансировщика нельзя трактовать
            # как «бот» — это авария на их стороне, а не на стороне посетителя.
            # Имя счётчика — из телеметрии D-78 (§4.7): по нему в Loki видно, как часто форма
            # пропускает мимо проверки, потому что Яндекс не ответил.
            _log.warning(
                "pickup_captcha_failopen: smartcaptcha validate error (%s)", type(exc).__name__
            )
            return True
        return bool(isinstance(data, dict) and data.get("status") == "ok")
