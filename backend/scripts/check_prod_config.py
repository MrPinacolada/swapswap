#!/usr/bin/env python3
"""Проверить, переживёт ли ТЕКУЩАЯ прод-конфигурация НОВЫЕ стартовые гарды.

Зачем это отдельный скрипт, а не тест: гарды живут в `Settings._forbid_insecure_prod` и бросают
`ValueError` при загрузке настроек. Загрузка настроек происходит при импорте приложения, а
`docker/start-api.sh` запущен с `set -e` — значит нарушенный гард означает не «ошибку в логе», а
**контейнер, который не поднялся**. На живом проде с деньгами это худший из возможных исходов
правки, которая делалась ради безопасности.

Прод-переменные лежат в UI Coolify и из репозитория не видны, поэтому проверить их можно только
изнутри работающего контейнера. Скрипт намеренно **ничего не импортирует из `app`**: он читает
os.environ напрямую и повторяет условия руками, чтобы его можно было запустить в ТЕКУЩЕМ (ещё
старом) контейнере ДО деплоя новой версии.

Запуск на проде — версия из репозитория через stdin, в КАЖДОМ контейнере (backend и worker: env у
них раздельный, а в образе worker папки `scripts/` нет):

    docker exec -i <backend-container> python - < backend/scripts/check_prod_config.py
    docker exec -i <worker-container> python - < backend/scripts/check_prod_config.py

Код возврата: 0 — новые гарды пройдут, 1 — контейнер НЕ поднимется, чинить env до деплоя.
"""

from __future__ import annotations

import os
import sys

# Окна ретеншна: у всех появился `Field(ge=1)`. Ноль — то значение, которым оператор
# естественно попытался бы «выключить» проход, а семантики «0 = off» в модуле нет нигде.
# Окна вещей, чата, самовывоза и свайпов Даром сняты с линией 25.10: их переменные код больше не
# читает (`extra="ignore"`), проверять нечего.
_POSITIVE_INT_VARS = (
    "FEEDBACK_RETENTION_DAYS",
    "TRYON_SRC_ORPHAN_HOURS",
    "PHONE_PSEUDONYMIZE_DAYS",
    "PHONE_HASH_TTL_DAYS",
    "ANALYTICS_SESSION_RETENTION_DAYS",
    "ADMIN_AUDIT_RETENTION_DAYS",
)

# SWAP 2.0: переменные-перечисления (`config._LITERAL_FALLBACK`). Опечатка старт больше не роняет
# (гейт 26.10, прод M-2), но тихо включает запасное: Нить без провайдера, коллаж выключен.
_LITERALS = {
    "STYLIST_PROVIDER": ({"stub", "anthropic"}, "stub"),
    "MOOD_IMAGE_PROVIDER": ({"higgsfield", "openai", "stub", "off"}, "off"),
    "SHOP_PROFILE_V2": ({"off", "shadow", "on"}, "on"),
}
_ON = ("1", "true", "yes", "on")

_MIN_SECRET = 16


def main() -> int:
    env = os.environ
    is_prod = env.get("ENVIRONMENT", "").lower() in {"prod", "production"}
    fatal: list[str] = []
    warn: list[str] = []

    if not is_prod:
        warn.append(
            f"ENVIRONMENT={env.get('ENVIRONMENT')!r} — это НЕ прод-режим. Значит весь прод-"
            "валидатор (включая запрет дефолтного JWT_SECRET и SMS_DEV_MODE) сейчас молчит. "
            "Если это боевой контейнер — вот вам находка ценнее всех остальных."
        )

    # 1. Окна ретеншна: любое <= 0 роняет загрузку настроек.
    for name in _POSITIVE_INT_VARS:
        raw = env.get(name)
        if raw is None or raw.strip() == "":
            continue  # не задано → берётся дефолт из кода, он заведомо >= 1
        try:
            value = int(raw)
        except ValueError:
            fatal.append(f"{name}={raw!r} — не целое число, настройки не загрузятся.")
            continue
        if value <= 0:
            fatal.append(
                f"{name}={value} — новый гард требует >= 1, контейнер НЕ поднимется. "
                "Чтобы фактически отключить проход, ставьте очень большое значение, а не 0."
            )

    # 2. Бакеты S3 обязаны различаться.
    if is_prod:
        pub, priv = env.get("S3_PUBLIC_BUCKET", ""), env.get("S3_PRIVATE_BUCKET", "")
        if pub and priv and pub == priv:
            fatal.append(
                f"S3_PUBLIC_BUCKET == S3_PRIVATE_BUCKET ({pub!r}) — контейнер НЕ поднимется. "
                "И это не формальность: при совпадении всё приватное (wardrobe/, chat/, tryon/, "
                "аватары) лежит в бакете с публичным чтением и доступно по прямой ссылке."
            )

    # 3. Телеграмные секреты — гард срабатывает только при непустом токене бота.
    if is_prod and env.get("TG_BOT_TOKEN"):
        for name in ("TG_WEBHOOK_PATH_SECRET", "TG_WEBHOOK_HEADER_SECRET"):
            value = env.get(name, "")
            if len(value) < _MIN_SECRET:
                fatal.append(
                    f"{name} короче {_MIN_SECRET} символов (сейчас {len(value)}) при заданном "
                    "TG_BOT_TOKEN — контейнер НЕ поднимется. Сгенерировать: openssl rand -hex 16."
                )

    # 4. Не гард, но проверить стоит: на этом флаге висят ВСЕ пер-IP лимиты.
    if is_prod and env.get("TRUST_PROXY_HEADERS", "").lower() not in ("1", "true", "yes", "on"):
        warn.append(
            "TRUST_PROXY_HEADERS не включён. Это не уронит старт (гард предупреждающий), но "
            "прод бежит за Traefik с --forwarded-allow-ips=*, и при выключенном флаге каждое "
            "пер-IP окно — включая единственную защиту от перебора админ-пароля — обходится "
            "подменой одного заголовка."
        )
    if is_prod and env.get("SMS_DEV_MODE", "").lower() in ("1", "true", "yes", "on"):
        fatal.append(
            "SMS_DEV_MODE включён в проде — /auth/request-code отдаёт код в теле ответа для "
            "ЛЮБОГО номера. Это вход в любой аккаунт. (Гард на это есть и раньше — если "
            "контейнер сейчас работает, значит ENVIRONMENT не прод, см. выше.)"
        )

    # 5. SWAP 2.0. Запускать в КАЖДОМ контейнере (backend и worker): env у них раздельный, и
    # половина 2.0 — образ дня, примерки, видео, коллаж, ответы Нити — живёт в воркере.
    for name, (allowed, fallback) in _LITERALS.items():
        raw = env.get(name)
        if raw is None or raw.strip() == "":
            continue
        if raw.strip().lower() not in allowed:
            warn.append(
                f"{name}={raw!r} — не из {sorted(allowed)}: 2.0 возьмёт {fallback!r}, "
                "в логе будет ошибка `swap.startup`."
            )
    if is_prod:
        stylist_on = env.get("STYLIST_ENABLED", "true").lower() in _ON
        if stylist_on and env.get("STYLIST_PROVIDER", "stub").strip().lower() != "anthropic":
            warn.append("STYLIST_PROVIDER не 'anthropic' — Нить будет отвечать «недоступна».")
        collage_on = env.get("MOOD_COLLAGE_ENABLED", "").lower() in _ON
        mood = env.get("MOOD_IMAGE_PROVIDER", "off").strip().lower()
        if collage_on and mood not in ("higgsfield", "openai"):
            warn.append(
                f"MOOD_COLLAGE_ENABLED включён, а MOOD_IMAGE_PROVIDER={mood!r} — сборка "
                "коллажа ответит 503."
            )
        if collage_on and mood == "higgsfield" and ":" not in env.get("HIGGSFIELD_CREDENTIALS", ""):
            warn.append("HIGGSFIELD_CREDENTIALS пуст или не 'key-id:key-secret'.")
        if env.get("WEATHER_PROVIDER", "stub").strip().lower() != "openweather":
            warn.append(
                "WEATHER_PROVIDER не 'openweather' — образ дня подбирается без погоды "
                "(в воркере это главный потребитель)."
            )
        elif not env.get("WEATHER_API_KEY"):
            warn.append("WEATHER_PROVIDER=openweather без WEATHER_API_KEY — погоды не будет.")

    for line in warn:
        print(f"[warn]  {line}\n")
    for line in fatal:
        print(f"[FATAL] {line}\n")

    if fatal:
        print(f"НЕ ДЕПЛОИТЬ: {len(fatal)} значений уронят старт или уже небезопасны.")
        return 1
    tail = "" if not warn else " (см. warn выше)"
    print(f"Новые стартовые гарды текущая конфигурация переживёт.{tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
