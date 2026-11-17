"""Application settings (pydantic-settings). Single source of env truth.

Dev-friendly defaults so the app imports without a .env; prod is guarded
(`_forbid_insecure_prod`) so it refuses to boot with the default JWT secret
or with SMS dev-mode left on.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, PrivateAttr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_JWT_SECRET = "dev-insecure-change-me-not-for-production"  # noqa: S105 — dev default, prod-guarded
# Кредитов fashn за ОДИН вызов по `generation_mode` при разрешении 1k (owner 2026-09-12: fast 1,
# дальше +1; подтверждено 19.10). Одна таблица на всё: пэкшот (`Settings.packshot_credits`),
# шаг цепочки примерки и примерка из ленты (`services/fashn_credits.credits_for`).
FASHN_CREDITS_1K: dict[str, int] = {"fast": 1, "balanced": 2, "quality": 3}
# Образ одним запросом, `POST /v1/agent/images` (SPEC-2, шаг 11): 1 кредит за картинку в balanced
# 1k — снято прогоном 16.11.2026 (`fashn-agent-test/report.json`). Других режимов в таблице нет
# намеренно: их цена не снята, и новый путь в них не ходит (`fashn_credits.agent_credits`).
FASHN_AGENT_CREDITS_1K: dict[str, int] = {"balanced": 1}
_PACKSHOT_CREDITS = FASHN_CREDITS_1K
# Видео fashn `image-to-video`, 5 с 720p без звука = 3 кредита (README §11; звук удваивает цену и
# не берётся). SWAP 2.0, волна 1 §2.5.
FASHN_VIDEO_CREDITS = 3
# P2.7 (legal-гейт §2.1): ключ HMAC для хэша IP в acquisition_clicks.
# Дев-дефолт, прод предупреждает.
_DEFAULT_ACQ_IP_HMAC_SECRET = "dev-acq-ip-hmac-change-me"  # noqa: S105
# D-183: ключи аналитики v2 и минимальная длина, с которой прод их принимает.
_ANALYTICS_KEY_FIELDS = ("analytics_actor_key", "subid_key")
_ANALYTICS_KEY_MIN_LEN = 32
# По имени поля — какие настройки считаются секретами, с которыми ключ аналитики совпадать не
# должен (тот же приём, что у маскировки в `logging_setup._SECRET_FIELD_HINTS`: новый секрет
# попадает под проверку сам, без правки этого списка).
_SECRET_NAME_HINTS = ("secret", "password", "token", "salt", "_key")


# SWAP 2.0 (волна 0): формат версии для стены обновления — ровно `X.Y.Z` ASCII-цифрами.
_SEMVER_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")

_NOT_B64 = re.compile(r"[^A-Za-z0-9+/=]")
_CLEAN_BODY = re.compile(r"[A-Za-z0-9+/=\s]+")
_PEM_FLAT = re.compile(r"-----BEGIN ([A-Z ]+)-----(.+?)-----END \1-----", re.DOTALL)


def parse_iso_weekdays(raw: str) -> list[int]:
    """`AUTOPOST_ZODIAC_WEEKDAYS` → дни недели ISO (1..7) по возрастанию, без повторов. Пустая
    строка — пустой список. Что угодно кроме чисел 1..7 через запятую — `ValueError` (старт
    падает, а не молчит с выключенной автосборкой)."""
    out: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if not token.isdigit() or not 1 <= int(token) <= 7:
            raise ValueError(
                f"AUTOPOST_ZODIAC_WEEKDAYS: ожидались дни недели 1..7 через запятую, не {raw!r}"
            )
        out.add(int(token))
    return sorted(out)


def _rewrap_pem(raw: str) -> str:
    """PEM, у которого потеряли переносы, собрать обратно. Валидный PEM вернуть как есть.

    Тело base64 переносами не кодируется — они чисто косметические (RFC 7468), поэтому склейка
    в одну строку теряет форматирование, но не ключ. Криптобиблиотеки при этом строгие: без
    переносов `jwt.encode(..., ES256)` падает на КАЖДОЙ отправке.
    """
    m = _PEM_FLAT.search(raw.strip())
    if not m:
        return raw  # не PEM — пусть с ним разбирается гард, у него текст понятнее
    label, raw_body = m.group(1), m.group(2)
    if "\n" in raw_body.strip() and _CLEAN_BODY.fullmatch(raw_body):
        # Переносы на месте и мусора нет — не трогаем: «нормализация» целого ключа его же портит.
        return raw
    # Всё, что не входит в алфавит base64, — следы транспорта, а не ключ: переносы, пробелы и
    # ОБРАТНЫЕ СЛЭШИ от удвоенного экранирования (owner 2026-08-31: Coolify превратил `\n` в
    # `\\n`, наш разворот съел последние два символа и оставил слэш приклеенным к строке —
    # `jwt.encode` падал на «Invalid symbol 92»). В base64 таких символов нет, значит выбросить
    # их однозначно безопасно.
    body = _NOT_B64.sub("", raw_body)
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return "\n".join([f"-----BEGIN {label}-----", *lines, f"-----END {label}-----"]) + "\n"


#: Переменные-перечисления: допустимое и что брать при опечатке (`Settings._literal_soft`).
#: Запасное — выключенное или заглушка, гарды Нити и коллажа на проде скажут об этом сами.
_LITERAL_FALLBACK: dict[str, tuple[frozenset[str], str]] = {
    "stylist_provider": (frozenset({"stub", "anthropic"}), "stub"),
    "mood_image_provider": (frozenset({"higgsfield", "openai", "stub", "off"}), "off"),
    "shop_profile_v2": (frozenset({"off", "shadow", "on"}), "on"),
}
#: Найденное валидатором полей до сборки модели; `_collect_literal_problems` забирает в экземпляр
#: (у валидатора полей экземпляра ещё нет). Сборка настроек синхронна — чужих строк тут не бывает.
_pending_literal_problems: list[str] = []


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "dev"
    # Verbosity of app loggers («swap.*») — see core/logging_setup.py. Prod debugging:
    # LOG_LEVEL=DEBUG в Coolify + redeploy (кода не трогаем).
    log_level: str = "INFO"

    # Datastores
    database_url: str = "postgresql+asyncpg://swap:change-me@localhost:5432/swap"
    redis_url: str = "redis://localhost:6379/0"

    # JWT
    jwt_secret: str = _DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_min: int = 30
    refresh_token_ttl_days: int = 30

    # SMS auth (D-11 decided: прод-шлюз — SigmaSMS, flash call primary + SMS-фолбэк каскадом
    # на стороне провайдера; dev mode returns the code to the client)
    sms_dev_mode: bool = True
    sms_provider: str = "dev"  # dev | sigma
    sigma_api_url: str = "https://online.sigmasms.ru/api"
    sigma_api_token: str = ""  # SECRET — статичный токен из ЛК (Аккаунт → Токены), без Bearer
    # Зарегистрированное имя отправителя для СМС (ЛК → Компоненты); для flash call —
    # внутреннее поле (реальный номер звонящего генерируется провайдером под код).
    sigma_sender: str = "SWAP"
    sigma_fallback_timeout_sec: int = 50  # ждать доставки звонка до СМС (каскад $options)
    # Первичный голосовой канал: otpcall = робот ДИКТУЕТ код (type=voice, доставка лучше —
    # flash call у операторов режется, боевое ~65%); flashcall = код в номере звонящего.
    sigma_primary_channel: str = "otpcall"  # otpcall | flashcall
    # Системный номер Sigma для OTPcall (фиксирован их докой; env — на случай выделенного).
    sigma_voice_sender: str = "74956665610"
    # QS-M4 (B-65) смягчён owner-решением 2026-07-16: 4 цифры — 6 слишком длинно для диктовки
    # OTPcall. Компенсирующие контроли остаются: 5 verify-попыток → 30-мин lockout, 3 кода/сутки
    # на номер, TTL 10 мин → перебор ≤ 15 попыток/сутки ≈ 0.15%/сутки на номер. Prod-guard ≥4.
    # Сверх этого — коды, которые Telegram-бот выпускает после явного отказа шлюза (D-73,
    # `sms_service.code_for_verified_telegram`): только владельцу номера в Telegram и не больше
    # капа тикетов (`tg_code_service._TICKET_DAILY_CAP`), в `sms_max_requests_per_day` не входят.
    # Коды оплаты на сайте (волна 6) — свой слот `sms:pay*` с тем же капом и локаутом: в этот кап
    # не входят и вход в приложение не дают (`sms_service.SmsSlot`).
    sms_code_length: int = 4
    sms_code_ttl_sec: int = 600
    sms_max_requests_per_day: int = 3
    sms_max_verify_attempts: int = 5
    # Guideline 2.1 (App Review, 2026-07-24): демо-логин ревьюера App Store. Оба поля пусты =
    # выключено (дефолт). Код фиксированный ТОЛЬКО для этого номера, звонок/SMS не шлются;
    # номер выделенный (не реальный юзер), аккаунт без ПД. Реквизиты — в App Review Information.
    demo_login_phone: str = ""
    demo_login_code: str = ""
    sms_resend_cooldown_sec: int = 60
    sms_lockout_sec: int = 1800  # 30-min lockout after max failed verify attempts

    # D-73: Telegram-фолбэк доставки кода входа (Sigma voice «Неудачно» у части операторов).
    # Бот сверяет контакт (request_contact) с номером тикета — иначе бот был бы оракулом
    # перехвата чужих кодов. Флаг выкл или пустые креды → 503 tg_disabled (kill-switch).
    # Имена полей — по D-65 (telegram-bot.md), чтобы будущий бот-уведомлений их переиспользовал.
    telegram_code_fallback_enabled: bool = False
    tg_bot_token: str = ""  # SECRET (BotFather)
    tg_bot_username: str = ""  # без @, для deep-link t.me/<username>
    tg_webhook_path_secret: str = ""  # SECRET — сегмент пути вебхука
    tg_webhook_header_secret: str = ""  # SECRET — X-Telegram-Bot-Api-Secret-Token

    # Служебный чат владельца: запасной адресат служебных сигналов (`services/ops_notify.py`),
    # когда адресатов из таблицы CRM нет. Пусто → уведомлений нет, всё остальное работает.
    #
    # ⚠️ В это сообщение НЕЛЬЗЯ класть ПД. Telegram — зарубежный сервис (152-ФЗ): сюда едут только
    # тип события и номера — этого хватает, чтобы понять «пора открыть CRM».
    tg_ops_chat_id: str = ""

    # D-175/D-176: автопостинг в Telegram-канал (образ дня, образ по знаку), спека
    # docs/research/tg-autopost-2026-10-07. Один флаг гасит и генерацию, и отправку разом.
    # Постит основной бот (`tg_bot_token`): владелец добавляет его админом канала. Переезд с
    # тестового канала на основной — смена `TG_CHANNEL_CHAT_ID`, без кода. Флаг задаётся И у
    # backend, И у worker (Coolify держит env ресурсов раздельно).
    # Только автоматика по расписанию (кроны образов). Ручная сборка из CRM, пэкшоты и
    # отправка одобренного работают и при false: так проверяют канал руками до включения.
    autopost_enabled: bool = False
    tg_channel_chat_id: str = ""  # "-100…" или "@username" канала
    tg_channel_test_chat_id: str = ""  # служебный чат кнопки «Тест»
    # Публичное имя канала без @ — для ссылки «Открыть в Telegram» в CRM. Пусто → ссылка строится
    # по числовому id (`t.me/c/…`), она открывается только у участников канала.
    tg_channel_username: str = ""
    # Кнопка под постом ведёт на мост лендинга (`/open`), а не на `swap://`: Telegram пускает в
    # url-кнопки только https. UTM — в `services/autopost/links.py`.
    autopost_open_url: str = "https://swapswap.ru/open"
    # Окно публикаций по Москве и минимальный интервал между автопостами (спека §5).
    autopost_window_start_hour_msk: int = Field(9, ge=0, le=23)
    autopost_window_end_hour_msk: int = Field(21, ge=1, le=24)
    autopost_min_gap_minutes: int = Field(120, ge=0, le=720)
    # §12.4 (security M, 07.10): глобальные суточные потолки CRM на всех модераторов разом, UTC-
    # сутки. «Собрать образ вне очереди» — штук; пэкшоты — вещей, которые реально пойдут в fashn
    # (≈6 ₽ за кредит; кадр-пэкшот магазина не считается). Сверх — 429 `autopost_quota`.
    # Суточные потолки автопостинга: 0 — без потолка (владелец 08.10: «лимиты ни к чему», все
    # действия и так идут через модератора в CRM). Ненулевое значение включает потолок обратно.
    autopost_out_of_turn_per_day: int = Field(0, ge=0, le=100)
    autopost_packshot_credits_per_day: int = Field(0, ge=0, le=1000)
    # §13 (владелец 07.10): стилист образа дня — Opus собирает образ из пула кандидатов и пишет
    # фразу настроения для подписи. Ключ — `neuro_api_key`, маршрут — тот же `/v1/messages`
    # через KZ-прокси, что у модерации. Выключен, пустой ключ, отказ модели, таймаут после
    # повтора, кривой ответ → запасной путь: прежний подборщик по правилам, без настроения.
    # Задаётся И у backend, И у worker (крон образа дня живёт в воркере, кнопка CRM — в API).
    autopost_stylist_enabled: bool = True
    autopost_stylist_model: str = "claude-opus-5-5"
    autopost_stylist_timeout_sec: int = Field(45, ge=5, le=300)
    # Потолок ответа модели (размышление + вызов инструмента). Ограничивает хвост счёта: худший
    # случай 3000 × $20/MTok ≈ $0,06 за образ. Ответ не влез → `no_tool_use`, образ по правилам.
    autopost_stylist_max_tokens: int = Field(3000, ge=256, le=32_000)
    # Суточный потолок вызовов на всю CRM и крон разом (UTC-сутки, Valkey `rl:autopost:stylist`);
    # внеочередные образы считаются. Сверх — запасной путь без оплаты.
    autopost_stylist_per_day: int = Field(0, ge=0, le=200)  # 0 — без потолка (владелец 08.10)
    # §13.6: коннекторы, чьи товары в образы канала не берутся (через запятую, как
    # `shop_disabled_connectors`). Gloria Jeans: в программе Admitad запрещён трафик из
    # мессенджеров (проверено по API 07.10); у остальных одиннадцати разрешён.
    autopost_excluded_connectors: str = "admitad_gloria_jeans"
    # D-184 (§18.5): рубрика «образ для знака зодиака». Флаг гасит только крон автосборки
    # (`autopost_generate_zodiac`, под общим `AUTOPOST_ENABLED`); кнопка «Собрать образ» в карточке
    # знака CRM работает всегда, как у образа дня. Задаётся И у backend, И у worker.
    # Владелец 16.10: включено по умолчанию (крон делает только черновики, в канал без одобрения
    # ничего не уходит); общий `AUTOPOST_ENABLED` по-прежнему гасит и этот крон.
    autopost_zodiac_enabled: bool = True
    # Дни недели «знака дня» по ISO (1 = понедельник ... 7 = воскресенье), через запятую; пусто —
    # только сезонные посты в день смены знака. Кривое значение роняет старт (`_check_weekdays`).
    autopost_zodiac_weekdays: str = "5"
    # §16 (владелец 08.10, D-180): картинка образа дня через OpenAI `gpt-image-1`
    # (`images/edits`): референс пака и фото вещей на входе, постер на выходе; встаёт в пост как
    # «своя картинка» (§15), собранный креатив остаётся под ней. Ключ и выключатель задаются И у
    # backend (кнопка CRM проверяет доступность), И у worker (рисует он). Сбой провайдера пост
    # не ломает: остаётся креатив шаблона, причина видна в CRM, автоповтора нет.
    openai_api_key: str = ""  # SECRET — env only, never committed (.env.example placeholder)
    openai_base_url: str = "https://api.openai.com"
    autopost_gpt_image_enabled: bool = False
    # Автозапуск только кроном образа дня (владелец 08.10); внеочередной образ и повтор — кнопкой.
    autopost_gpt_image_auto: bool = False
    autopost_gpt_image_model: str = "gpt-image-1"
    # Из перечня OpenAI (`gpt_image_state.QUALITIES`); чужое значение не роняет старт, а
    # закрывает кнопку с причиной (409 `autopost_gpt_image_unavailable`): прод-гарда здесь нет.
    autopost_gpt_image_quality: str = "high"
    # Суточный потолок картинок на крон и CRM разом — МОСКОВСКИЕ сутки (день образа), Valkey
    # `rl:autopost:gpt_image`; `high` ≈ $0.25 за штуку. Сверх — 429 `autopost_quota`, крон
    # пропускает автозапуск с записью в лог.
    autopost_gpt_images_per_day: int = Field(0, ge=0, le=100)  # 0 — без потолка (владелец 08.10)
    # `gpt-image-1` рисует 30–90 с: таймаут одного запроса, один повтор на сеть и 5xx.
    autopost_gpt_image_timeout_sec: int = Field(120, ge=10, le=600)
    # §17 (владелец 09.10, D-181): мода в образе дня. Флаг гасит сбор сигналов (крон в ночь на
    # понедельник МСК), блок `trends` в payload стилиста и добор трендовых вещей в пул; выключен —
    # образ собирается как раньше. Справочник стилиста и сезонный гайд из CRM действуют всегда.
    # Задаётся И у backend (кнопка «Пересобрать», кнопка образа дня), И у worker (крон).
    fashion_trends_enabled: bool = False
    # Wordstat (Yandex Search API v2, AI Studio): ключ сервисного аккаунта и каталог. Ходит
    # напрямую, не через KZ-прокси. SECRET — env only, в логи не пишется.
    yandex_wordstat_api_key: str = ""
    yandex_cloud_folder_id: str = ""
    # DataForSEO (Google Trends): Basic auth, через KZ-прокси (`foreign_client`). Пусто — сигнала
    # «Европа» нет, остальное собирается. SECRET — env only.
    dataforseo_login: str = ""
    dataforseo_password: str = ""
    # Страны глобального сигнала через запятую (ISO-коды, переводы фраз — в словаре CRM).
    fashion_global_countries: str = "GB,DE,FR,IT,ES"

    # D-88: служебные уведомления оператора (`services/ops_notify.py`). Флаг включает адресатов из
    # таблицы `ops_notify_targets`; выключен → только env-чат `tg_ops_chat_id`. Имя историческое
    # (посевные аккаунты D-86 линии Даром), env на проде не переименовываем.
    #
    # ⚠️ Инвариант, который держит эту фичу в рамках закона: в сообщение НЕ попадает ни байта
    # ПД — ни имени, ни телефона, ни текста жалобы. Только тип события, наши строки и id.
    seed_notify_enabled: bool = False
    # Потолок на цель: всплеск активности не должен превращаться в сотню сообщений подряд.
    seed_notify_per_min: int = 6

    # D-74: мониторинг + логи. /health/deep дёргает UptimeRobot: бэк сам проверяет свои
    # зависимости и соседние контейнеры (внутренние DNS-имена compose; можно заменить на
    # публичные URL, если хочется проверять edge/TLS). loki_url — интернал, наружу не торчит.
    health_landing_url: str = "http://landing:80"
    health_admin_url: str = "http://admin:80"
    loki_url: str = "http://loki:3100"
    # Порог алерта по остатку fashn (owner 2026-07-29: монитор один, поэтому «скоро кончится»
    # должно будить заранее). Кредит ≠ примерка: tryon-max/balanced = 2 кредита за вызов,
    # образ — до 3 вызовов. 100 кредитов ≈ 50 примерок ≈ день-два запаса на альфе.
    health_fashn_min_credits: int = 100

    # Обновление приложения — плашка «Вышла новая версия» (owner 2026-07-30, переписано
    # 2026-08-31 на ОБЕ платформы и НА МАГАЗИН).
    #
    # Что изменилось. Плашка появилась ради APK с лендинга: магазин про такие установки не знал,
    # а OTA долетает только до установок с тем же runtimeVersion (= версией приложения), поэтому
    # в момент выпуска 0.1.1 все установки 0.1.0 оказывались отрезаны навсегда и молча.
    # Выяснилось, что ключ подписи APK и ключ подписи в Google Play — ОДИН И ТОТ ЖЕ: Play
    # опознаёт установку с лендинга как свою. APK с лендинга убран, остались только магазины —
    # но плашка нужна по-прежнему, потому что автообновление у людей бывает выключено или
    # ограничено Wi-Fi, а на iOS обновление и вовсе ждёт, пока человек откроет App Store.
    #
    # ⚠️ Слова APK в именах больше нет СОЗНАТЕЛЬНО: в `*_url` теперь ссылка на магазин, и «APK»
    # в имени однажды заставит кого-то положить туда файл.
    #
    # Пустая версия = плашки нет (kill-switch), как и было: клиенту не с чем сравнивать.
    # Пустой url = клиент откроет магазин по ссылке по умолчанию (см. api/app_version.py).
    app_update_android_version: str = ""  # версия ПОСЛЕДНЕЙ сборки в Play, напр. "0.1.1"
    app_update_android_url: str = ""  # карточка в Google Play; пусто → дефолт из app_version.py
    app_update_ios_version: str = ""  # версия ПОСЛЕДНЕЙ сборки в App Store
    app_update_ios_url: str = ""  # карточка в App Store; пусто → дефолт из app_version.py
    # SWAP 2.0 (волна 0, §1.3): стена обновления. Версия ниже этой — незакрываемый экран «обнови
    # приложение» (клиент со стеной уезжает OTA на старые линии заранее). Пусто = стены нет.
    # Формат `X.Y.Z`; мусор не роняет старт — error в лог и стены нет. Если значение новее
    # `latest` своей платформы, `/app/version` отдаёт пусто: опечатка в одну цифру иначе ставит
    # стену всем, включая только что обновившихся, и снимается только редеплоем (security 19.10).
    app_update_min_supported: str = ""

    # Legacy-имена того же (до 2026-08-31 — единственный источник, ещё живут в проде).
    # Читаются как ЗАПАСНОЙ источник для Android, если новые не заданы: иначе первый же деплой
    # погасил бы плашку у всех до момента, пока владелец не заведёт новые переменные руками.
    # ⚠️ `ANDROID_APK_URL` в проде указывает на ФАЙЛ APK. После снятия APK с лендинга эта ссылка
    # умрёт — поэтому, заводя `APP_UPDATE_ANDROID_VERSION`, задай и `APP_UPDATE_ANDROID_URL`
    # (или просто вычисти legacy-переменные: тогда возьмётся дефолтная ссылка на Play).
    android_apk_version: str = ""
    android_apk_url: str = ""

    # Куда ведёт кнопка «Открыть SWAP» в сообщениях бота — хвост платёжной петли (owner
    # 2026-07-30: «оплатил в боте → сам ищи приложение» никуда не годится). Telegram пускает в
    # inline-кнопки только http(s), кастомная схема swap:// отбивается, поэтому это
    # страница-редирект на лендинге, которая уже открывает приложение. Пусто → кнопки нет.
    app_open_url: str = "https://swapswap.ru/open"

    # 152-ФЗ consent version captured at first verification (D-28). A MAJOR bump (leading
    # digit) forces re-consent at next verify; the server validates the per-purpose flags.
    # ⚠️ НЕ БАМПАТЬ БЕЗ ЧТЕНИЯ ЭТОГО АБЗАЦА. Бамп 1.0 → 1.1 (25.08, «хранение фото модели, Цель 7»)
    # прожил в ветке до 27.08 и был бы аварией на 100% базы: сравнение строгое
    # (`api/users.py:70`), поэтому `consent_required` встаёт у ВСЕХ, а пройти экран нельзя —
    # клиент шлёт версию ПЕРВОГО документа из `GET /legal/documents`
    # (`mobile/src/store/consent.ts:pickVersion`), первый по алфавиту `community-rules.md` остался
    # на «1.0», и `POST /users/me/consent` отвечает 422 «Обновите приложение». Обновление не
    # помогает: версия читается из документов, а не из сборки. Заперты и новые регистрации.
    #
    # Владелец 2026-08-27: «вне зависимости от находки — мы не показываем галки по новой». Новые
    # пользователи и так читают актуальные документы на логине, а тем, кто согласился под прежней
    # редакцией, покажем плашку «документы обновились» (техдолг), а не экран с галочками заново.
    #
    # Версии в шапках самих документов (`pd-consent` 1.1, `oferta` 1.2) при этом живут своей
    # жизнью: их не сравнивает никакой код, они только печатаются в читалке.
    consent_version: str = "1.0"

    # Feedback «Написать нам» (D-72): alpha bug/wish channel. Anti-spam daily quota (BA-gate: same
    # per-UTC-day pattern as report/upload). Retention: purge DONE rows N days after resolution.
    feedback_max_per_day: int = 10
    feedback_retention_days: int = Field(180, ge=1)

    # Yandex SmartCaptcha (D-77) — защита публичных форм сайта. Выключено по умолчанию: код
    # едет в прод раньше, чем владелец заведёт платёжный аккаунт Yandex Cloud. Пустой ключ при
    # включённом флаге — тоже пропуск (безопасный мерж), см. services/captcha_service.py.
    captcha_enabled: bool = False
    smartcaptcha_server_key: str = ""  # SECRET — только env
    smartcaptcha_timeout_sec: float = 5.0

    # Анкета «Твой мудборд» на лендинге (D-182, спека docs/research/mood-2026-10-10). Выключено
    # по умолчанию: при `false` все ручки `/moodboard/*` отвечают 404, кроме `/moodboard/status`.
    # Ретеншн бежит и при выключенном флаге — данные уже собранных анкет срок не продлевает.
    # CRM-ручки `/admin/moodboard/*` флагом не закрываются: выключенный набор не прячет уже
    # собранные анкеты. Сроки, версия согласия и лимиты — константы в коде (владелец 10.10):
    # `services/moodboard_service.py` и `core/ratelimit.py`.
    moodboard_enabled: bool = False
    # `Secure` у куки черновика. Выключать только в деве на http://localhost — иначе браузер куку
    # не сохранит, и анкета не переживёт перезагрузку.
    moodboard_cookie_secure: bool = True

    referral_claim_ttl_days: int = 30  # окно на установку, дальше воркер физически удаляет заявку
    # ⚠️ SECRET — только env. Пусто = ветка заявок ВЫКЛЮЧЕНА целиком (форма отвечает как обычно,
    # но ничего не сохраняет; шторка приглашения не показывается). Это осознанный дефолт: без
    # ключа мы физически не можем псевдонимизировать номер, а класть его сырым — не вариант.
    #
    # Изоляция ключа — не формальность, а условие, при котором вся защита работает: если он
    # утечёт ВМЕСТЕ с дампом БД, перебор российских номеров с известным ключом занимает минуты,
    # и псевдонимизация превращается в фикцию. Хранить только в переменной окружения Coolify, в
    # репозиторий и в бэкапы не класть. Имя поля кончается на `_key` → значение автоматически
    # маскируется в логах (`logging_setup._SECRET_FIELD_HINTS`).
    referral_phone_hmac_key: str = ""
    # База публичной ссылки-приглашения: `{referral_link_base}/i/{token}` (§1 спеки). Отдельная
    # переменная, а не производная от `app_open_url`: та ведёт на страницу-редирект в приложение,
    # а эта — на посадочную страницу приглашения, и разъехаться они должны свободно.
    referral_link_base: str = "https://swapswap.ru"
    # --- анти-абьюз публичной формы «оставь номер» (сверх §5 спеки: она называет слои, но не
    # числа). Стек тот же, что у заявки на вывоз (D-78): honeypot → IP-бурст → IP-сутки → капча.
    # Числа СВОИ, а не пикаповские: там 1 запрос / 5 минут на IP, потому что заявка на вывоз —
    # событие редкое; здесь за одним мобильным NAT сидит целый оператор, и такое окно отбило бы
    # живых людей. Бюджеты отдельные и по ключам (`rl:referral:*`), чтобы две публичные формы не
    # ели квоту друг друга.
    referral_ip_burst_per_window: int = 3
    referral_ip_burst_window_sec: int = 300
    # Ревью 2026-09-02: было 20 на адрес и больше ничего. За мобильным CGNAT один выходной адрес —
    # это пул абонентов оператора целиком, и двадцатка становилась квотой на весь пул; при этом
    # арендованная /24 давала злоумышленнику те же 20 × 256. Поэтому теперь трое: адрес (с запасом
    # для NAT), подсеть (чтобы аренда диапазона не множила квоту) и глобальный потолок.
    referral_ip_per_day: int = 40
    referral_subnet_per_day: int = 120  # /24 (IPv4) или /64 (IPv6) — см. ratelimit.ip_bucket
    # Потолок ущерба при ботнете с ротацией IP — как был у снятой 25.10 формы вывоза. Число
    # заведомо выше любого органического дня альфы (сотни установок), так что честная виральность
    # в него не упрётся; поднимать по факту, когда программа начнёт приводить столько людей.
    referral_global_per_day: int = 1000
    # Публичный GET /referrals/resolve/{token} — по вызову на каждое открытие страницы, ещё до
    # ввода номера. Окно шире claim-формы намеренно: это потолок СТОИМОСТИ (SELECT в Postgres),
    # а не анти-абьюз, и отбивать им людей за общим NAT нельзя.
    referral_resolve_ip_per_window: int = 60
    referral_resolve_ip_window_sec: int = 300
    # Новый лимит, которого нет у пикапа (§3 спеки): сколько РАЗНЫХ номеров заявлено с ОДНОГО
    # токена в сутки. Окна по IP тут не хватает — владелец ссылки может перебирать чужие номера
    # с разных адресов, а цель у него ровно одна: набить себе связей. Считаются именно разные
    # hmac'и, поэтому повторная отправка того же номера (ретрай, второй тап) лимит не тратит.
    #
    # Ключ — ПАРА (токен, подсеть), а не голый токен (ревью 2026-09-02): токен публичный, и на
    # голом ключе десять фиктивных номеров гасили чужое приглашение до полуночи UTC.
    referral_token_phones_per_day: int = 10
    # Потолок на сам токен: заметно выше рабочего лимита и ТИХИЙ (на исчерпании форма отвечает
    # обычным «ок» — §3 требует одинакового ответа на всех исходах). Сотня номеров на одну ссылку
    # за сутки перекрывает и чат на тридцать человек, и сторис с десятком установок, но оставляет
    # ограниченным объём хэшей, который можно накопить по одной ссылке (минимизация).
    referral_token_phones_global_per_day: int = 100

    # ── Атрибуция кликов лендинга (acquisition_clicks) ───────────────────────────────────────
    # P2.7 (code-fixes.md), условие legal-гейта §2.1: `ip_hash` перестаёт быть голым sha256.
    # Пространство IPv4 - 2^32 значений, полный перебор хэшей делается за минуты на бытовой
    # видеокарте, соли в коде не было вовсе; «псевдонимизация» держалась на слове. HMAC с
    # секретом ВНЕ базы превращает «обратимо за минуты» в «обратимо только с ключом».
    #
    # ⚠️ Цена смены значения (и цена самого выката): клики, записанные под прежним хэшем,
    # перестают матчиться - слепота ровно на окно матчинга, 72 часа. Выкатывать и ротировать в
    # окно с наименьшим трафиком, факт записывать, а не расследовать потом.
    #
    # Дев-дефолт не секрет; в проде ловится предупреждением ниже (не raise: пустая переменная в
    # Coolify не должна ронять контейнер ради аналитики - прецедент крэш-лупа биллинга 02-09.08).
    acquisition_ip_hmac_secret: str = _DEFAULT_ACQ_IP_HMAC_SECRET
    # P5.1: срок жизни СЫРЫХ строк кликов. Дефолт 7 - ровно сегодняшнее поведение (окно матчинга
    # 72ч + запас), поведение этой правкой НЕ меняется. Подъём срока - отдельное решение
    # владельца (В-10) и он законен только после публикации Цели 12 в Политике и Согласии
    # (legal-гейт §2.2, потолок 90 дней). Агрегат `acquisition_daily` живёт бессрочно и от этого
    # числа не зависит: в нём нет ни ip_hash, ни каких-либо ПД.
    acquisition_clicks_retention_days: int = Field(7, ge=1, le=90)
    # ── Публичный pre-auth канал аналитики (`POST /analytics/public-batch`) ──────────────────
    # Security review 2026-09-07. Ручка ЗАПИСИ без токена: у неё были окно по IP (30/мин) и
    # суточная квота на `launch_id` (10), но обе обходятся ротацией — `launch_id` выбирает сам
    # клиент, а адрес стоит копейки. Без общего потолка это неаутентифицированный насос в
    # `analytics_events` (до ~430к строк в сутки с ОДНОГО адреса) и, что хуже, в Valkey: на
    # каждое принятое событие заводится ключ дедупа (48ч) и zset окна запуска (24ч), а Valkey у
    # нас ещё и брокер ARQ — его OOM это уже не аналитика, а модерация и пуши.
    # Потолок стоит на ПРИНЯТЫХ событиях за UTC-сутки и намеренно выбран сильно выше живого
    # трафика альфы. Размен осознанный и тот же, что у глобального капа заявок: упёршись, мы
    # теряем часть ряда «вход в приложение» до полуночи, но не место в БД и не брокер.
    public_analytics_global_per_day: int = Field(200_000, ge=1_000)
    # Два оставшихся порога канала. Оба - ДОПУЩЕНИЕ (реального порядка установок в час у нас
    # нет), и A3-FR-06 прямо предписывает поправить их через сутки после выката по числу 429 и
    # дропов. Пока они стояли константами модуля, «поправить» означало релиз бэкенда - то есть
    # требование было невыполнимым по цене (код-ревью 2026-09-07, L-2).
    #
    # Окно по IP ключуется ПОДСЕТЬЮ (/24, см. api/analytics.py), поэтому запас в лимите нужен
    # больше, чем на точный адрес: за одним выходом CGNAT оператора сидит много живых людей.
    public_analytics_ip_per_window: int = Field(30, ge=1)
    public_analytics_ip_window_sec: int = Field(60, ge=1)
    # Принятых событий на ОДИН запуск в сутки: pre-auth путь - три экрана, больше десятка
    # событий там взяться неоткуда. Лишнее - тихий дроп, не 429.
    public_analytics_launch_per_day: int = Field(10, ge=1)
    # ── D-183: аналитика v2, события привязаны к человеку псевдонимом ───────────────────────────
    # SECRET, только env backend И worker (владелец кладёт сам; Coolify задаёт их по ресурсам
    # отдельно — сверять отпечатки в строке `swap.startup` обоих). `ANALYTICS_ACTOR_KEY` даёт
    # `actor_id` = HMAC(ключ, user_id); `SUBID_KEY` — партнёрскую метку Admitad, отдельную от
    # сессии (security 12.10, CRITICAL: метка магазина не должна совпадать ни с чем в строке
    # человека). Привязка включена, только если заданы ОБА: без отдельной метки строка с
    # человеком сводилась бы к уходу в магазин одним запросом.
    #
    # Проверка в проде (`_analytics_keys_guard` ниже): не короче 32 символов, не равен другому
    # секрету и второму ключу. Нарушение — громкий error в лог и ключ считается не заданным;
    # старт НЕ роняем (прецедент крэш-лупа биллинга 02–09.08: пустая аналитика дешевле
    # лежащего входа). Смена `ANALYTICS_ACTOR_KEY` рвёт связь новых строк со старыми — в строке
    # стоит версия ключа `actor_kv` (`analytics.ACTOR_KV`), её и поднимать вместе с ключом;
    # ближайшая ночь ретеншна отвяжет строки прежней версии (процедура — D-183, «Смена ключа»).
    analytics_actor_key: str = ""
    subid_key: str = ""
    # Сроки строк с человеком (D-183): через 180 дней привязка снимается (`actor_id`, `episode_id`,
    # `launch_id`, `client_at` обнуляются), через 365 строка удаляется
    # (`analytics_session_retention_days` ниже).
    analytics_actor_retention_days: int = Field(180, ge=1)
    # Потолки на человека в сутки (UTC, фиксированное окно в Valkey): сверх — тихий дроп.
    # Живой человек столько не набирает; потолок — от зацикленного или поддельного клиента,
    # который иначе раздул бы ленту событий одного псевдонима.
    analytics_actor_episodes_per_day: int = Field(300, ge=1)
    analytics_actor_events_per_day: int = Field(5000, ge=1)

    fraud_ban_days: int = 30

    # Storage (Sprint 2, D-06: Timeweb S3 prod, MinIO dev, memory in tests). TWO buckets: item-card
    # + event-cover photos live in a bucket-level-PUBLIC bucket (direct URL, no presign); avatars /
    # try-on / chat live in a PRIVATE bucket (short-TTL presigned GET). The provider routes by key
    # prefix — `items/`,`events/` → public, everything else → private (private-by-default).
    storage_backend: str = "memory"  # "s3" | "memory"
    s3_endpoint: str = "http://localhost:9000"  # API host: Timeweb → https://s3.twcstorage.ru
    s3_region: str = "ru-central1"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"  # noqa: S105 — MinIO dev default; real creds via env
    # Dev/MinIO can point both slots at ONE bucket; prod (Timeweb) uses two distinct buckets.
    s3_public_bucket: str = "swap-dev"
    s3_private_bucket: str = "swap-dev"
    # Base URL objects in the PUBLIC bucket are served from (no trailing slash). Timeweb:
    # https://<bucket>.s3.twcstorage.ru (or a custom CDN domain attached in the panel).
    s3_public_url_base: str = "http://localhost:9000/swap-dev"
    presigned_url_ttl_sec: int = 3600
    # D-64 фаза 2: подмена хоста в PRESIGNED-ссылках приватного бакета (клиент ходит на наш
    # гео-ведомый домен, Traefik проксирует в S3 с passHostHeader:false → подпись SigV4,
    # посчитанная для хоста s3_endpoint'а, остаётся валидной). Пусто = без подмены (dev).
    # Prod: "uploads.swapswap.ru" (+ S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<bucket>).
    s3_presigned_host_override: str = ""
    max_photo_bytes: int = 8 * 1024 * 1024
    image_max_dimension: int = 1200

    # Фото в вопросе Нити: 1600, а не 1200 как у карточки вещи — на кадре бывает бирка с составом
    # и деталь крупным планом, важна читаемость мелкого (UX-гейт D-80, имя от чата сделок Даром).
    chat_photo_max_dimension: int = 1600

    # Зрение (D-05/D-29): проверка фото фигуры, авто-детект вещи шкафа, канарейка `/health/deep`.
    # Имена — от нейромодерации вещей Даром (снята 25.10). "stub" (dev/test) | "anthropic" (Claude
    # vision, FOREIGN/trans-border). Для anthropic neuro_endpoint/neuro_model_id с гемини-
    # дефолтами сами разворачиваются в https://api.anthropic.com + claude-sonnet-5; задать — чтобы
    # пойти через прокси (KZ) или выбрать другую модель. Ключ — только env, прод-гард ниже.
    neuro_provider: str = "stub"
    neuro_endpoint: str = "https://generativelanguage.googleapis.com"
    neuro_model_id: str = "gemini-flash-lite-latest"
    neuro_api_key: str = ""  # SECRET — env only, never committed (.env.example placeholder)
    neuro_timeout_sec: int = 30  # < p90 budget; timeout → manual queue (D-29 cost-guard)

    # Virtual try-on (B-13/D-37). `tryon_provider` is the kill-switch: "disabled" (dev/test
    # default + revert target, no foreign call) | "fashn" (alpha real provider, fashn.ai —
    # FOREIGN/trans-border, reached via a KZ pass-through proxy; see memory ai-providers-kz-vps).
    # The body photo = sensitive PD: stored RF-first (Timeweb, ст.18 ч.5), EXIF-stripped, then
    # DELETED right after the result is fetched (delete-after-fetch). Цель 5 consent
    # (User.tryon_consent) gates every call; creds env-only + prod-guarded.
    tryon_provider: str = "disabled"  # "disabled" | "fashn"
    tryon_endpoint: str = "https://api.fashn.ai"  # base URL (or the KZ pass-through proxy)
    tryon_api_key: str = ""  # SECRET — env only, never committed
    # Модель fashn. "tryon-max" (owner, 2026-07-15) — новее и заметно лучше сидит низ; откат =
    # TRYON_MODEL_ID=tryon-v1.6 (старая схема тела запроса поддерживается в провайдере).
    tryon_model_id: str = "tryon-max"
    # Как собирается образ из нескольких вещей (SPEC-2, шаг 11, владелец 16.11): `chain` — по вещи
    # за вызов `tryon-max`; `agent` — все вещи одним запросом `/v1/agent/images` (экспериментальный
    # у fashn), цепочка остаётся запасным ходом. Это выключатель пути провайдера, поэтому env.
    # По умолчанию `agent` (владелец 16.11: «должен быть по умолчанию»); откат — `chain` в env
    # backend И worker.
    tryon_look_mode: Literal["chain", "agent"] = "agent"
    # SPEC-2, шаг 8 (D6, F4): выключатель бесплатных вызовов fashn — образ на фото, «На мне» в
    # Нити, примерки и образ под знак у бесплатных. `false` = предохранитель на нуле: всё это стоит,
    # остальное (Нить, образ вещами, платные) работает. Рычаг стоп-правила; env backend И worker.
    free_fashn_enabled: bool = True
    # Только для tryon-max. КРЕДИТЫ/вызов: fast/1k=1 (~6 ₽, паритет v1.6), balanced=2 (~12 ₽),
    # quality=3. Owner выбрал balanced → COGS примерки ~12 ₽: прайс пакетов D-55 считался от 6 ₽,
    # перед включением продаж пересчитать маржу (или вернуть fast).
    tryon_generation_mode: str = "balanced"  # "fast" | "balanced" | "quality"
    # §3.3: режим для карточек образа дня на ГОТОВОЙ ФИГУРЕ. Дешевле вдвое (fast = 1 кредит
    # против 2 у balanced), и на карточке 140×176 точек разницы не видно — это иллюстрация, а не
    # «как это сидит на мне»: сравнение двух режимов прогонялось глазами 2026-08-25. Своё фото
    # рендерится в `tryon_generation_mode`: там человек смотрит на СЕБЯ, и качество окупается.
    tryon_generation_mode_preset: str = "fast"
    # ── SWAP 2.0, волна 1: онбординг (`08-wave1-spec.md` §2.3–§2.5) ──
    # Примерка входа — в `quality` (README §11, владелец 13.10: «чтобы точно без огрехов»), общий
    # `tryon_generation_mode` не трогаем.
    tryon_generation_mode_onboarding: str = "quality"
    # Вещей на ней в образе входа (владелец 19.10: «две вещи»): третья вещь образа — пэкшотом в
    # полосе. Две вещи в quality ≈ 39 ₽ против ≈ 58 ₽ за три.
    onboarding_chain_max_garments: int = 2
    # Выключатель примерки входа и суточный потолок на всех (предохранитель от волны новых номеров:
    # SMS 1,89 ₽ против ≈ 57 ₽ первого образа, BA 19.10). Потолок — по московским суткам.
    onboarding_tryon_enabled: bool = True
    onboarding_tryon_daily_cap: int = 300
    # Видео 5 с 720p у первого образа (владелец 19.10: «я хотел видео для новых»). Выключатель
    # без деплоя кода — сменой env (бэк и воркер; проверяет воркер).
    onboarding_video_enabled: bool = True
    # Видео образа недели (владелец 26.10: «так же, как видео на онбординге»): 5 с 720p по готовому
    # кадру субботнего образа, у тарифов с видео (`LIMITS.video_per_period`: Basic 1 за срок, Pro по
    # субботам). Выключатель без деплоя кода — сменой env (бэк и воркер; проверяет воркер).
    week_video_enabled: bool = True
    # Проверка фото тела перед примеркой входа (Sonnet через KZ-прокси, отдельная цель согласия
    # `body_check`). Выключатель: проверка пропускается, фото принимается (с отметкой в событии).
    body_photo_check_enabled: bool = True
    # Пусто — модель модерации (`neuro_model_id`, у anthropic по умолчанию Sonnet).
    body_photo_check_model_id: str = ""
    body_photo_check_timeout_sec: int = 12
    # Только дев (`environment == "dev"`): «reject» — проверка всегда отказывает («сумка закрывает»,
    # «зеркало под углом», с рамками), чтобы смотреть экран отказа и «Всё равно использовать» без
    # платного вызова. На проде игнорируется.
    body_photo_check_dev_fake: str = ""
    # Только дев (`environment == "dev"`): сдвиг «Сегодня» на N дней вперёд — проверить второй,
    # третий и четвёртый день (стену) без ожидания суток (DoD волны 1). В проде игнорируется.
    dev_today_offset_days: int = 0
    tryon_resolution: str = "1k"  # "1k" | "2k" | "4k" — тоже двигает кредиты, не трогать бездумно
    tryon_timeout_sec: int = 60  # run+poll budget; timeout → user-facing retry (no charge kept)
    tryon_no_train: bool = True  # foreign provider MUST NOT train on body photos
    tryon_poll_interval_sec: float = 1.5  # fashn status poll cadence

    # ---- Billing (D-55): пакеты примерок за деньги. ЮKassa REST — ЕДИНСТВЕННАЯ интеграция ----
    # (hosted confirmation_url; каналы app/landing/bot бьют в один POST /billing/payments).
    # billing_enabled — серверный kill-switch: false → /billing/config.enabled=false (клиенты
    # прячут кассу), создание платежей 503. Баланс/списание работают всегда (welcome-грант).
    billing_enabled: bool = False
    # SWAP 2.0, волна 6 (`24-wave6-spec.md` 6.2): продажа доступа на 30 дней (Basic, Pro).
    # Выключен — каталог без периодов, бот и сайт их не предлагают, стена без кнопки. Купленные
    # периоды работают и при выключенном флаге: он закрывает продажу, а не отбирает доступ.
    # Ставить в backend И worker одновременно. Цены, сроки и потолки — константы
    # `services/access.py`.
    access_periods_enabled: bool = False
    yookassa_shop_id: str = ""
    yookassa_secret_key: str = ""  # SECRET — env only
    yookassa_api_url: str = "https://api.yookassa.ru/v3"
    # Секрет-сегмент пути вебхука (анти-энумерация, паттерн D-73). Подлинность платежа
    # подтверждается ПЕРЕЧИТЫВАНИЕМ из API ЮKassa (телу вебхука не верим) — секрет лишь режет шум.
    billing_webhook_path_secret: str = ""  # SECRET
    billing_return_url: str = "https://swapswap.ru/pay/success"
    # Передавать ли ЮKassa объект `receipt` (фискальный чек через их продукт «Чеки» + ККТ).
    # Owner 2026-07-30: налоговый режим — **НПД**, а плательщики НПД от применения ККТ
    # освобождены (54-ФЗ ст. 2 п. 2.2) и формируют чек в «Мой налог». Поэтому по умолчанию
    # НЕ отправляем: магазину без подключённых «Чеков» лишний receipt может ломать создание
    # платежа. Включать только если реально появится ККТ/облачная касса.
    yookassa_send_receipt: bool = False
    # Каталог пакетов (owner 2026-07-29). НЕ таблица: цена и размер снапшотятся в Payment.
    # Префикс ключа = кошелёк (tryon_* | look_*), балансы НЕЗАВИСИМЫ (owner: «две разные
    # схемы, не связывать»). COGS: примерка ~12 ₽ (tryon-max balanced); лук = до 3 вызовов
    # ≈ до 36 ₽ → лук в штуках ЛУКОВ со своим прайсом 99/399/990.
    billing_products: dict[str, dict[str, int]] = {
        "tryon_1": {"credits": 1, "price_rub": 49},
        "tryon_10": {"credits": 10, "price_rub": 249},
        "tryon_30": {"credits": 30, "price_rub": 599},
        "tryon_50": {"credits": 50, "price_rub": 890},
        "look_1": {"credits": 1, "price_rub": 99},
        "look_5": {"credits": 5, "price_rub": 399},
        "look_15": {"credits": 15, "price_rub": 990},
    }
    # D-55/D-57: welcome-грант — lifetime, один раз на юзера (бывший TRYON_FREE_LIFETIME;
    # существующим юзерам зачислен бэкфилл-миграцией). Меняется без миграций.
    # Owner-locked 3 (2026-07-30; было 10 — при COGS ~12 ₽/примерка это 120 ₽ субсидии на юзера).
    # Ключ `welcome:{uid}` идемпотентен навсегда → те, кто уже получил 10, свои 10 сохраняют;
    # литерал 10 в миграции b3d5f7a9c1e2 — исторический факт бэкфилла, его НЕ меняем.
    # SWAP 2.0, волна 3 (владелец 20.10): 0 с релизом 2.0 — бесплатная примерка теперь живёт в
    # тарифе (`entitlements`: часть `tryon` и разовая под знак), а не подарком в кошельке D-55.
    # Ключ идемпотентен: кто уже получил 3 (или 10), свои сохраняет; грант ленивый. Значение 1.x
    # (3) снято вместе с клиентом 1.x (25.10).
    tryon_welcome_credits_2_0: int = 0
    # За подключение TG-бота, один раз на юзера И на tg-аккаунт (анти-фарм).
    # Owner-locked 2 (2026-07-30; было 5).
    tryon_bot_bonus_credits: int = 2
    billing_pending_reuse_min: int = 15  # анти-дабл-сабмит: живой PENDING того же продукта

    # ---- Wardrobe (D-66): personal closet + look combining. Feature-flagged staged rollout. ----
    wardrobe_enabled: bool = False  # master flag (like Kids D-58), off until rollout
    # D-142 (owner-directed 2026-09-08): потолков РАЗМЕРА шкафа больше нет. Были два —
    # `wardrobe_max_own_items = 50` (продуктовый, D-66) и `wardrobe_max_items = 200`
    # (предохранитель полезной нагрузки, D-106). Владелец: «потолка сколько я могу иметь шмоток
    # быть не должно, а вот сколько в день добавить — должно». Темп держат суточные квоты выше.
    #
    # Предохранитель никуда не делся, он переехал с размера ШКАФА на размер ОТВЕТА: список
    # пагинируется. Клиент, приславший `limit`, получает страницу и курсор; клиент без `limit`
    # (все живые сборки до OTA) получает как раньше весь шкаф, но не более `hard_max` — это ровно
    # прежний потолок, поэтому на момент выката ни один существующий шкаф не меняется ни на строку.
    # D-142 (владелец 2026-09-09): вырезка фона и нейромодерация больше не делят одну очередь ARQ.
    # Пачка добавлений в шкаф задерживала публикацию вещей у ВСЕЙ платформы: очередь была одна,
    # воркер один, а вырезка держит семафор и минуты процессорного времени. Владелец выбрал одну
    # команду воркера, читающую обе очереди, — новый ресурс в Coolify не заводим.
    #
    # Имя очереди настройкой, а не константой: на выкате обе стороны должны сойтись, а переменную
    # в Coolify правят раньше кода.
    arq_media_queue: str = "arq:queue:media"
    # D-142: задержка перед вырезкой фона у вещи, ДОБАВЛЕННОЙ ИЗ ЛЕНТЫ. Спека обещала окно отмены
    # (§4 п.6), интерфейс его показывает тостом на 5 секунд — а платный пэкшот стартовал в момент
    # тапа, и «Отменить» возвращал строку уже после того, как деньги ушли.
    #
    # Шесть секунд, а не пять: тост живёт пять, и запас нужен на дорогу запроса отмены. Только на
    # импорте: своё фото человек снимает осознанно, там окна отмены нет и в интерфейсе.
    wardrobe_feed_bg_delay_sec: int = Field(6, ge=0)

    wardrobe_list_page_size: int = Field(60, ge=1, le=200)
    wardrobe_list_max_page_size: int = Field(200, ge=1)
    wardrobe_list_hard_max: int = Field(200, ge=1)
    # Security review 2026-08-19 (H-4): потолки выше — про РАЗМЕР шкафа, а не про темп. DELETE
    # освобождает место мгновенно, поэтому цикл «загрузил 8 МБ → удалил» гонял `remove_background`
    # (self-host ONNX) без всякой границы. Очередь ARQ ОДНА и общая с `moderate_item`, воркер один,
    # `_BG_SEMAPHORE(1)` — то есть шторм загрузок останавливает публикацию вещей на всей платформе.
    # Дневной бакет, как у upload/report/vision; на альфе упереться нельзя (шкаф и так капнут 200).
    # `ge=1` — ревью правок 2026-08-20: кап приехал БЕЗ нижней границы, повторив ровно ту находку
    # H-3, что закрыли на 13 окнах ретеншна строкой ниже. `_enforce_day_bucket` сравнивает
    # `счётчик >= cap`, так что при cap=0 условие истинно на ПЕРВОМ же запросе дня и гардероб
    # отдаёт 429 всем и всегда. Ноль — то самое значение, которым оператор в Coolify UI попробует
    # «выключить кап»: семантики `0 = без лимита` здесь нет, и отказ выглядит как поломка фичи.
    #
    # D-142 (owner-directed 2026-09-08): один общий бакет на 120 разбит на ТРИ по источнику.
    # Причина в том, что источники стоят разного и упираются в разное. Импорт из ленты вообще не
    # имел квоты — цикл «добавил из избранного → удалил → добавил» гонял платный пэкшот без
    # границы, и это нашёл гейт по гардеробу. Смена фото фигуры примерки не ставит в очередь
    # ничего и делила бакет со шкафом только исторически. Числа owner-locked: 30 своих + 20 из
    # ленты = 50 пополнений в сутки на человека.
    wardrobe_own_uploads_max_per_day: int = Field(30, ge=1)
    wardrobe_feed_adds_max_per_day: int = Field(20, ge=1)
    # Четвёртый бакет (владелец 22.09): товар магазина в шкаф до покупки, ТОЛЬКО бесплатный путь
    # (кадр уже пэкшот → одна ONNX-вырезка). Товар на кадре с моделью платит fashn и списывает
    # бакет импорта из ленты выше (security 24.09, M-2) — конверт «50 платных в сутки» не растёт.
    wardrobe_shop_adds_max_per_day: int = Field(20, ge=1)
    tryon_model_photo_max_per_day: int = Field(10, ge=1)
    # Цепочка примерки образа — до `wardrobe_tryon_chain_max_garments` вызовов fashn (~48 ₽ при
    # капе 4) против ~12 ₽ у одиночной примерки, у которой кап (`tryon_daily_cap`) есть с самого
    # начала: дешёвый путь тормозился, дорогой нет.
    # Сегодня его держит кошелёк LOOK, но `wardrobe_tryon_promo_enabled` снимает и это — оставляя
    # единственным ограничителем in-flight лок, который воркер отпускает в `finally`.
    # `ge=1` — ревью правок 2026-08-20, та же история, что у `wardrobe_own_uploads_max_per_day`:
    # при cap<=0 примерка образа мертва целиком (429 на каждый запрос), а правка одной переменной
    # в Coolify — это то, что делают руками и ночью.
    look_tryon_daily_cap: int = Field(20, ge=1)
    # Дневной потолок ОТРИСОВОК образа дня (§3.3). Путь GET /wardrobe/daily → рендер жил вообще
    # без квоты, хотя платит ровно тем же, что и ручная примерка: цепочка до
    # `wardrobe_tryon_chain_max_garments` вызовов fashn.
    #
    # ТРИ, а не десять (D-123). Прежние десять считались по сценарию «первый кадр плюс пять смен
    # фигуры плюс две перезаливки своего фото»: каждая смена сбрасывала сегодняшние кадры, и
    # следующее открытие гардероба покупало новую цепочку. Смена фигуры больше не перерисовывает
    # ничего, и весь этот счёт рассыпался — осталась ОДНА цепочка в сутки на человека, потому что
    # слейт один (`SLATE_SIZE=1`) и кадр к нему заказывается один раз.
    #
    # Запас в две цепочки — не на абьюз, а на честный повтор: маркер `_RENDER_MARK` живёт полчаса,
    # так что сорвавшуюся цепочку следующее открытие гардероба пробует заново, и упереться в кап
    # на втором заходе значило бы наказать человека за нашу же неудачу.
    #
    # `ge=1` — та же история, что у соседей выше: `_enforce_day_bucket` сравнивает `>= cap`, так
    # что при cap=0 образ дня перестал бы рисоваться у всех и с первого запроса, а ноль — ровно то
    # значение, которым оператор в Coolify попробует «выключить кап».
    daily_look_renders_max_per_day: int = Field(3, ge=1)
    # Выключатель ОТРИСОВКИ образа дня (owner 2026-09-12: «выключить, просто чтобы не генерились»).
    # Ровно отрисовки, не витрины: слейт собирается и отдаётся как обычно, карточка показывает
    # раскладку вещей вместо кадра на теле — тот же вид, что при упоре в кап, клиент его уже
    # умеет (`tryon_pending=false`). Отдельный флаг, потому что кап выше с `ge=1` нулём не
    # выключается (см. там), а `tryon_provider=disabled` погасил бы и платную ручную примерку.
    # Читает API при постановке цепочки; уже поставленные задачи воркер доделает.
    daily_look_render_enabled: bool = True
    wardrobe_max_custom_categories: int = 8  # D-94: своих «полок» на юзера
    wardrobe_max_accessories_per_look: int = 6
    # Background removal (D-66): self-host via onnxruntime + a vendored U2Net ONNX model
    # (app/ml/<model>.onnx, U2Net Apache-2.0), ZERO trans-border. The rembg library is NOT used:
    # its dep tree caps Python <3.10 (we run 3.12/3.13). "stub" (cutout == original) | "onnx".
    # u2netp (~4.6 MB, ~0.15 GB peak) — light for the shared 8 GB box; session per call & released.
    # §3.3-owner: погода для подбора одежды по сезону. Живой провайдер включается ЯВНО и требует
    # ключа; без него молча работает стаб — гардероб обязан открываться и без погоды.
    weather_provider: str = "stub"  # "stub" | "openweather"
    weather_api_key: str = ""
    weather_cache_ttl_sec: int = 3600  # один запрос на город в час; читают его все вызовы
    # Топ-50 городов (20.10): раз в час на город — до ~1200 вызовов в сутки, а One Call 3.0
    # бесплатен до 1000 в сутки (в кабинете лимит 2000). Суточный предохранитель ВНЕШНИХ ВЫЗОВОВ:
    # сверх него — снимок не старше 6 ч, иначе образ без погоды (штатное состояние). PM-гейт
    # 20.10: потолок ~800, ворнинг на 70 %.
    weather_daily_call_budget: int = 800
    weather_timeout_sec: int = 6
    # Температура, которую отдаёт СТАБ. Существует ради одного: погодный подбор (D-116/D-118) —
    # это правила, срабатывающие на краях, а стаб стоит на +14, где не срабатывает ни одно. Ни
    # свитер при +30, ни пуховик при −15 в деве было не увидеть, и фичу приходилось принимать по
    # тестам вместо глаз.
    #
    # На живого провайдера не влияет: поле читает только `StubWeatherProvider`. Прод стаб не
    # использует вовсе — там `weather_provider=openweather`.
    weather_stub_temp_c: float = 14.0
    # Версия One Call. Подписки у OpenWeather ВЕРСИОННЫЕ: план на 4.0 не открывает 3.0, и обе
    # версии отдают на чужой план одинаковый 401 — по тексту ошибки их не различить. Отсюда
    # настройка: сменить тариф должно быть можно переменной, а не правкой кода и релизом.
    weather_onecall_version: str = "3.0"
    # Гонять ли погоду через KZ-прокси (`egress_proxy_url`). ПО УМОЛЧАНИЮ НЕТ — и это не
    # осторожность, а разбор аварии 2026-08-27.
    #
    # Прокси задумывался запасным рельсом: «OpenWeather — британский сервис, ЕСЛИ из России не
    # откроется, у нас есть `egress_proxy_url`». Но провайдер брал прокси безусловно, как только
    # тот задан в окружении, — а задан он на проде всегда, ради Anthropic и fashn, которым он
    # действительно нужен. В итоге погода поехала маршрутом, который ей не требовался, и легла на
    # нём: `weather: Казань недоступна (ProxyError)`. Симптом наружу — исчезнувшая температура и
    # мёртвый погодный отсев, без единого признака, что дело в транспорте.
    #
    # OpenWeather из РФ доступен напрямую (проверено владельцем и запросом с рабочей машины
    # 27.08). Запасной рельс никуда не делся: закроют — ставим `WEATHER_VIA_PROXY=1`, и всё
    # поедет прежним путём.
    weather_via_proxy: bool = False
    # Гонять ли Bot API через тот же KZ-прокси. ПО УМОЛЧАНИЮ ДА — обратное решение, чем у погоды
    # выше, и по обратной причине: погода из РФ открывается, а `api.telegram.org` отвечает через
    # раз. За неделю 02–09.08 `/health/deep` собрал 28 таймаутов до него, и тогда приглушили
    # монитор, а не транспорт. 27.08 та же дыра съела просьбу оплатить у живого юзера.
    #
    # ⚠️ Если у прокси есть список разрешённых хостов, `api.telegram.org` надо внести в него
    # отдельно — иначе `ConnectTimeout` просто сменится на `ProxyError`. Откат мгновенный:
    # `TELEGRAM_VIA_PROXY=0`.
    telegram_via_proxy: bool = True

    bg_removal_provider: str = "onnx"  # "stub" | "onnx"
    bg_removal_model: str = "u2netp"  # app/ml/<model>.onnx: u2netp | u2net | isnet-general-use
    # ПОТОЛОК стороны кадра для склейки выреза, не рабочий размер. Было 512 «ради RAM» — и кадр
    # 960×1280 выходил вырезом 384×512 (owner 2026-09-04: «шакалит»). Сеть смотрит на фиксированные
    # 320×320 в любом случае, так что ужимание точности не давало. 1024, а не полный кадр
    # (оригиналы ≤ `image_max_dimension` = 1200): вырез — RGBA-PNG без потерь, и сетка гардероба
    # тянет их десятками; ×4 площади к прежним 512 хватает, чтобы не «шакалило», а тумбнейлы для
    # сетки — отдельный заход (ревью 2026-09-04, F6).
    bg_removal_input_px: int = 1024
    bg_removal_timeout_sec: int = 20  # бюджет ЛОКАЛЬНОЙ вырезки; пэкшот считается отдельно
    bg_removal_max_retries: int = 2  # manual-retry cap (bg_retry_count)
    # Пэкшот перед вырезкой (owner 2026-09-04): fashn `packshot` убирает вешалку и комнату и
    # выпрямляет вещь — маска этого не умеет. Модель ЖИВАЯ, но НЕДОКУМЕНТИРОВАННАЯ (страницы в
    # docs.fashn.ai нет, схема снята опросом API 2026-09-01): переименуют или уберут без
    # объявления — воркер сам откатится на локальную вырезку по оригиналу. Цена замерена балансом:
    # 1 кредит ≈ 6 ₽ за вещь на fast/1k, ~17 с. Ключ и адрес — общие с примеркой (`tryon_*`).
    bg_removal_packshot_enabled: bool = False  # kill-switch; прод включает окружением
    bg_removal_packshot_generation_mode: str = "fast"  # fast=1 кредит; balanced/quality дороже
    bg_removal_packshot_resolution: str = "1k"
    bg_removal_packshot_timeout_sec: int = 60  # run+poll; сверх — фолбэк, не FAILED
    # Промпт — единственная ручка модели (ни фона, ни категории у неё нет). Env-переопределяемый,
    # чтобы крутить формулировку без выката. Белый фон, а не прозрачный: прозрачности модель не
    # отдаёт, альфу режет следующий шаг — наша маска, которой на белом работать проще всего.
    # 23.09 (владелец): пэкшоту говорят, КАКУЮ вещь вытаскивать — на кадре магазина модель часто
    # в полном образе, и «this garment only» без имени вещи модель трактует как ей удобно.
    # `{product}` — «категория «название»» из `packshot.describe_garment`; пустая подсказка (ни
    # названия, ни категории) — промпт без этой фразы. Шаблон в настройках по той же причине,
    # что и промпт ниже: формулировку крутят без выката.
    bg_removal_packshot_hint: str = (
        "The product is {product}. Extract ONLY this garment; ignore any other clothing, the "
        "person wearing it and any props. "
    )
    bg_removal_packshot_prompt: str = (
        "Clean product packshot of this garment only. Remove the hanger and the entire background; "
        "place the garment on a plain pure white studio background, centred, front view, whole "
        "garment in frame, no cast shadows. Ghost mannequin: natural three-dimensional worn shape, "
        "shoulders and sleeves filled out, no body, no mannequin, no hanger. Preserve exactly the "
        "original colour, fabric texture, buttons, pockets, sleeves and proportions. Let the "
        "garment hang evenly and straight. Soft even studio lighting, neutral white balance, "
        "no props, no text, no logo."
    )
    # Look try-on (D-66, variant A = chained fashn calls). Unit = LOOK (owner): 1 free look-tryon /
    # user, SEPARATE quota from D-57 feed try-on. Promo: free for a window to NEW users only
    # (created_at ≥ *_new_after).
    wardrobe_tryon_free_looks: int = 1  # owner-подтверждено 2026-07-30 (оставляем 1)
    # Сколько надеваемых вещей уезжает в цепочку. ЧЕТЫРЕ (owner 2026-08-26: «пусть будет 4»).
    #
    # Что это закрывает: верх + низ + верхняя одежда + обувь — самый частый холодный комплект, и
    # ровно его прежний кап в три вещи резал. Резал молча и с конца (`_enqueue_renders` обрезает
    # хвост плана), то есть в мороз человек регулярно получал образ дня без куртки или без обуви —
    # на пути образа дня, где состав собрали МЫ, а не он.
    #
    # Что НЕ закрывает: полный слоистый образ по D-98 — платье поверх верха и низа, плюс верхняя
    # одежда и обувь, — это пять надеваемых, и пятая по-прежнему обрезается. Осознанный остаток
    # долга, а не недосмотр: скелет `DRESS + TOP + BOTTOM` стоит последним в предпочтениях
    # (`outfit_service.SKELETONS`), то есть случай редкий, а шестой шаг цепочки стоит столько же,
    # сколько первый.
    #
    # Чем платим: каждый шаг — отдельный ПЛАТНЫЙ вызов fashn (~12 ₽ на balanced/1k). Кап 3→4 это
    # ~36 ₽ → ~48 ₽ за самый длинный лук, +33% к потолку одной цепочки. Второе, неденежное: каждый
    # проход берёт кадр предыдущего как `model_image`, и лицо с позой деградируют с каждым шагом —
    # четвёртый проход к качеству ничего не добавляет, он про полноту комплекта.
    # SWAP 2.0 (владелец 2026-10-19): обувь вне цепочки, кап 4 → 3 — низ, верх или платье,
    # верхняя одежда. Слоистый образ D-98 (платье поверх верха и низа) теряет верхнюю одежду.
    wardrobe_tryon_chain_max_garments: int = 3
    # Ретеншн-свип осиротевших фото тела tryon-src/ (жёсткая смерть между put и enqueue):
    # цепочка живёт минуты, сутки — с запасом. Прогоняется дневным run_retention.
    #
    # ⚠️ Это ПД-ПОЛИТИКА (D-37, ст. 18 ч. 5), а не техническая отсрочка: сырое фото тела не живёт
    # дольше суток, и трогают эту цифру по юридическому поводу. Свипы, которые ищут сироту по
    # ССЫЛКАМ, сидят на соседней `tryon_orphan_grace_hours` — см. её комментарий.
    tryon_src_orphan_hours: int = Field(24, ge=1)
    # Отсрочка для свипов, которые считают сиротой то, на что не ссылается ни одна строка
    # (`tryon-model/` — выбранная фигура, `tryon/` — готовый кадр примерки). Возраст здесь НЕ
    # критерий, а защита от гонки: между `storage.put` и коммитом строки есть окно в секунды, и
    # свежий, ещё не привязанный объект нельзя принимать за сироту.
    #
    # Отдельная настройка, хотя значение то же. Пока обе роли висели на `tryon_src_orphan_hours`,
    # укорачивание окна ради 152-ФЗ («пусть сырое фото тела живёт не сутки, а час») заодно
    # начинало сносить кадры примерки, залитые час назад: у них строка ещё не закоммичена, и с
    # часовым порогом они мгновенно становятся «сиротами». Оплачено, необратимо и без единого
    # сигнала в логе. Одна переменная на две несвязанные причины — это мина, а не экономия строк.
    tryon_orphan_grace_hours: int = Field(24, ge=1)
    wardrobe_tryon_promo_enabled: bool = False
    wardrobe_tryon_promo_days: int = 7
    wardrobe_tryon_promo_new_after: str = ""  # ISO date; only users registered after get the promo

    # ---- Photo auto-detect (D-67): ONE Claude-vision call returns {group, title}. ----
    # Alpha (owner 2026-07-22): the photo goes to Claude for the title anyway, so a separate
    # self-host CV for the category saves no trans-border (same frame) — just extra code. Self-host
    # FashionCLIP MIT (license gate) is the deferred Phase-2 option (volume / cost / 152-ФЗ).
    # FOREIGN/trans-border: feed = Purpose 4 covers it; wardrobe-OWN gated on trans_border_consent.
    # Reuses the moderation egress + no-train discipline.
    vision_detect_provider: str = "stub"  # "stub" (→ empty) | "anthropic" (Haiku: group+title)
    # Пусто = Haiku (_TEXT_MODEL). Переключение живого детекта (например на Sonnet) без
    # деплоя — см. vision_detect.make_vision_detect_provider (2026-08-29).
    vision_detect_model_id: str = ""
    vision_detect_timeout_sec: int = 6  # synchronous UX call — short budget, fail-to-empty
    vision_detect_max_per_day: int = 60  # per-user Valkey sliding-window (anti-abuse)

    # ---- Себестоимость: во что нам обходится пользователь (аналитика денег в CRM, D-136) ----
    #
    # Цены — ЕДИНСТВЕННОЕ место, где живут ставки. Меняются окружением без деплоя, потому что
    # ровно это в них и меняется: тариф провайдера, цена кредита, курс. Все значения от владельца
    # 2026-09-07, кроме прайса Anthropic (он публичный) — источник каждой строки в комментарии.
    #
    # ПОСТОЯННЫЕ: не зависят ни от числа людей, ни от их поведения (owner: Timeweb целиком 2200 +
    # VDS в Казахстане 600). Домены, EAS, магазины владелец считать не просил — их тут нет
    # намеренно, а не забыты. Хранение и трафик S3 сидят ВНУТРИ 2200, отдельной строкой не идут.
    cost_infra_monthly_rub: float = 2800.0
    # ОБЯЗАТЕЛЬНАЯ на человека: вход по номеру. Sigma берёт одинаково за флэш-звонок и за SMS.
    cost_sms_unit_rub: float = 1.89
    # ПЕРЕМЕННЫЕ. fashn: цена ОДНОГО кредита. Вызов стоит кредитов по режиму (fast 1, balanced 2,
    # quality 3 — `FASHN_CREDITS_1K`): пэкшот по `bg_removal_packshot_generation_mode`, примерка и
    # шаг цепочки по `tryon_generation_mode` (`services/fashn_credits`). До волны 0 SWAP 2.0
    # примерка считалась одним кредитом, и на balanced отчёт денег занижал fashn вдвое.
    cost_fashn_credit_usd: float = 0.075
    # Anthropic, $/1M токенов. Модерация — claude-sonnet-5 (NEURO_MODEL_ID на проде), текстовый
    # прескрин и детект — claude-haiku-4-5. Публичный прайс на 2026-09-07.
    cost_neuro_in_usd_mtok: float = 2.0
    cost_neuro_out_usd_mtok: float = 10.0
    cost_neuro_text_in_usd_mtok: float = 1.0
    cost_neuro_text_out_usd_mtok: float = 5.0
    # Стилист автопостинга (§13 спеки tg-autopost) — claude-opus-5-5. Публичный прайс на 07.10.
    # Строка «Стилист автопостинга» в «Деньгах» считается по ФАКТУ токенов журнала.
    cost_opus_in_usd_mtok: float = 4.0
    cost_opus_out_usd_mtok: float = 20.0
    # §16.2 спеки tg-autopost: картинка образа дня через OpenAI `gpt-image-1`. Публичный прайс
    # OpenAI на 08.10: токены картинок на входе $10/MTok, текст на входе $5/MTok, выход
    # (картинка) $40/MTok. Строка «Картинки GPT автопостинга» в «Деньгах» считает ВЕСЬ вход по
    # картиночной ставке: журнал хранит только две колонки токенов (вход/выход), разбивки входа
    # в нём нет, а текста в запросе ~1–2 тыс. токенов против ~10–20 тыс. на картинки — разница
    # в копейках. Текстовая ставка нужна оценке в логе воркера, где разбивка `usage` ещё есть.
    cost_gpt_image_in_usd_mtok: float = 10.0
    cost_gpt_image_text_in_usd_mtok: float = 5.0
    cost_gpt_image_out_usd_mtok: float = 40.0
    # Оценка токенов на ОДИН кадр для проходов, у которых нет фактического usage (всё, что до
    # 2026-09-07). Anthropic считает картинку как ~(ширина×высота)/750; фото у нас режется до
    # 1200 по длинной стороне, типичный портрет ~900×1200 → ~1440. Держим 1400 как круглую оценку.
    cost_photo_tokens_est: int = 1400
    cost_prompt_tokens_est: int = 1200  # текст запроса модерации помимо кадров
    # Курс. Владелец 2026-09-07 забраковал ЦБ РФ («там врут»): по официальному курсу доллар не
    # купить, а платим мы по рыночному. Поэтому источник — рынок, а сверху ДВЕ ручки: надбавка в
    # процентах (реальная стоимость покупки выше котировки) и жёсткий override, если хочется
    # поставить свою цифру. Обе видны на странице вместе с курсом и временем — цифра в отчёте о
    # деньгах не имеет права быть непрослеживаемой.
    fx_usd_rub_url: str = "https://open.er-api.com/v6/latest/USD"
    fx_usd_rub_override: float = 0.0  # > 0 → берём это и не ходим в сеть
    fx_usd_rub_markup_pct: float = 0.0
    fx_usd_rub_fallback: float = 86.0  # источник недоступен и кэш пуст
    fx_cache_ttl_sec: int = 12 * 3600
    fx_timeout_sec: int = 6

    # Egress proxy for FOREIGN provider calls (moderation + try-on) behind RF border filtering
    # (D-05/D-37). When set, those httpx clients route through this CONNECT forward proxy on the KZ
    # VDS so RF-blocked hosts (Anthropic/fashn + fashn's output CDN) are reachable. CONNECT tunnels
    # TLS end-to-end → the box never sees the API key or the photos. Empty = direct (dev / provider
    # reachable from RF). Format http://<host>:3128 — prefer binding it to a WireGuard peer so the
    # backend↔box leg is encrypted too. See docs/operations/egress-proxy.md.
    egress_proxy_url: str = ""

    # /auth/refresh throttle (B-07): per-IP, blocks DoS + brute-forcing the JWT secret. Generous
    # for legit clients (one refresh per ~access-TTL), tight enough to choke a guesser.
    auth_refresh_ip_per_window: int = 30
    auth_refresh_ip_window_sec: int = 300
    # QS-M2 (B-65): per-IP cap on /auth/request-code — the per-phone cooldown+daily-cap can't stop
    # one host walking many victims' numbers (SMS-pumping / provider cost once a gateway lands).
    auth_reqcode_ip_per_window: int = 15
    auth_reqcode_ip_window_sec: int = 3600
    # Security review 2026-10-19 (money M-3): то же окно по подсети (/24 IPv4, /64 IPv6) — один
    # /64 у IPv6-провайдера это неограниченно «разных» адресов по цене одной машины.
    auth_reqcode_net_per_window: int = 60
    # Security review 2026-10-19 (H-1): окно на /auth/verify по адресу. Легитимный вход — одна-две
    # попытки; 60 за 15 минут хватает даже подъезду за одним CGNAT-выходом, а перебор держит
    # атомарный бюджет попыток в `sms_service.verify_code`, это окно лишь режет объём.
    auth_verify_ip_per_window: int = 60
    # То же окно по подсети (/24, /64): один IPv6 /64 — неограниченно «разных» адресов.
    auth_verify_net_per_window: int = 240
    auth_verify_ip_window_sec: int = 900
    # Свой потолок у TG-тикета, а не общий с /auth/request-code (owner-инцидент 2026-08-24).
    # У request-code лимит защищает ДЕНЬГИ: каждый запрос — платная SMS или звонок. Тикет не
    # стоит ничего, и сам по себе бесполезен: код уедет только тому, кто поделится с ботом
    # СОВПАДАЮЩИМ контактом. Зато потолок в 15/час бил по живым людям вдвойне — он ниже
    # суточного капа на номер (то есть срабатывал первым) и общий на выходной узел VPN, за
    # которым сидят десятки человек сразу.
    auth_tgticket_ip_per_window: int = 60
    auth_tgticket_ip_window_sec: int = 3600

    # ── Поведенческие сигналы ленты (docs/architecture/feed-signals.md) ─────────────────────
    # Мастер-флаг сбора (§6): дефолт False — legal-чеклист (Цель 11 + правка Цели 6) блокирует
    # ПЕРВЫЙ ПРОД-СБОР, не код. Выключен → сигнальные поля /swipes/* принимаются и молча
    # игнорируются (ни строки interactions, ни Valkey-агрегата) — старый контракт нетронут.
    feed_signals_enabled: bool = False
    # Security 21.09 (M-3): анти-DoS-потолок записи в shop_* (out / favorite / skip) на юзера.
    shop_action_rate_per_min: int = 60
    shop_action_rate_per_day: int = 1500
    # Security 24.09 (M-3): тот же потолок на ЧТЕНИЕ ленты `GET /shop/feed` (действие `feed`).
    # Щедрее записи: листание делает больше вызовов, чем тапы (страница 20 карточек → 120/мин это
    # 2 400 карточек в минуту, человеку не долистать), а каждая страница считает оконную функцию
    # по всему каталогу — десяток параллельных скриптов без потолка занимал ядро Postgres.
    shop_feed_rate_per_min: int = Field(120, ge=1)
    shop_feed_rate_per_day: int = Field(5000, ge=1)
    # §3.3: сырьё item_interactions живёт 90 дней — это ЖЕ окно пересчёта агрегата вкуса (§3.2):
    # одна ручка, потому что окно пересчёта > ретеншна означало бы считать по несуществующему.
    interaction_retention_days: int = Field(90, ge=1)
    # D-0.49 фаза B (юрист §5 п.2): сырые намерения `shop_out_intents` живут 120 дней — окно
    # пересчёта (90) плюс буфер; проход `purge_shop_out_intents` в `run_retention`. Окно
    # пересчёта вкуса ОСТАЁТСЯ `interaction_retention_days`: намерение старше 90 дней ещё лежит,
    # но в профиль уже не входит.
    shop_intent_retention_days: int = Field(120, ge=1)
    # §12.1 (legal): position/session_seq + deck-пара explore/deck_position NULL-яются раньше
    # самой строки — позиционные данные исчерпывают цель за две недели.
    interaction_position_ttl_days: int = Field(14, ge=1)
    # План ленты 25.09 (S-LOG): уход в магазин в журнал решений Shop не пишется (M-1/D-60), живой
    # профиль получает его эфемерным счётчиком Valkey `feed:shop:out:{uid}` по (линия, атомик,
    # магазин, семья цвета) без `product_id`. Столько секунд счётчик живёт после последнего ухода —
    # это окно сессии, дальше уход виден профилю только ночью через `shop_out_intents`.
    shop_out_counter_ttl_sec: int = Field(1800, ge=60, le=86_400)
    # Гейт 25.09 (152-ФЗ ст. 5 ч. 5): записи без читателя быть не должно. Читатель появился в волне
    # C — живой профиль (`feed_profile.live_profile`) складывает счётчик в ожидание и исход линии.
    # Повторный гейт 25.09 держал флаг выключенным, пока Цель 12 утверждала, что отдельного
    # хранилища для уточнения профиля нет. Legal-гейт 25.09 одобрил текст про эфемерный счётчик
    # переходов без указания товара (30–60 мин): pd-consent Цель 12, privacy §3.12 и §6.7б, recsys
    # §2.2 и §5 — теперь включён по умолчанию (D-156). Выключатель рабочий: env false — уход
    # доходит до профиля только ночью через `shop_out_intents`. Замок «флаг включён ⇒ текст есть» —
    # `test_out_counter_on_by_default_is_described_in_goal_12`.
    shop_out_counter_enabled: bool = True
    # §3.2: Beta-прайор долей решений в агрегате вкуса (μ0.25, s4 — favorite бесплатен (D-18),
    # базовая доля правых свайпов заметно выше, чем у item-side CTR-прайоров feed_fav_*).
    taste_prior_alpha: float = 1.0
    taste_prior_beta: float = 3.0
    # H5 (план ленты 25.09): вкус — доля «наблюдалось/ожидалось», одно определение на обе ленты.
    # lift = log2((p + m)/(ê + m)), доверие T(n) = n/(n + k), итог вес·T(n)·clip(lift, ±1).
    # m гасит шум редких срезов (1 сердце из 1 показа не даёт +1), k — сколько решений нужно,
    # чтобы доверять доле наполовину.
    taste_lift_m: float = Field(5.0, gt=0.0)
    taste_trust_k: float = Field(5.0, gt=0.0)
    # Ожидание ê = Σ w·r_u: r_u — личная база источника (Даром и Shop отдельно, по линии),
    # сглаженная к популяционной с весом `taste_base_prior_n` решений. Популяционная база
    # считается ночью; пока данных нет — `taste_base_rate_default`.
    taste_base_prior_n: float = Field(10.0, ge=0.0)
    taste_base_rate_default: float = Field(0.2, gt=0.0, lt=1.0)
    # M14: скип под активным фильтром ленты весит вдвое меньше: «не это из отобранного», а не
    # «не люблю категорию».
    taste_filtered_skip_w: float = Field(0.5, ge=0.0, le=1.0)
    # SEAS: срез ПРОШЕДШЕГО сезона пересчитывается из сырья ещё столько дней после его конца
    # (пропущенные ночи, поздние события), потом замораживается — иначе ретеншн сырья (90 дней)
    # подъедал его до ≈0,125 величины.
    taste_season_freeze_days: int = Field(7, ge=0, le=60)
    # §12.1: окно недельного COEC-baseline (favorite-rate по бакетам session_seq). ≤ TTL позиций
    # (14д) — дальше session_seq уже NULL и в знаменатель не попадает.
    coec_baseline_window_days: int = Field(7, ge=1)

    # ── Живой профиль ленты (план ленты 25.09, Ф2; services/feed_profile.py) ────────────────
    # Переключатель движка. off — профиль не считается вовсе; shadow — считается и пишется в лог,
    # выдачу не меняет; on — выдача читает персональную часть. Shop выкатывается уже с новым
    # алгоритмом (решение владельца 25.09), поэтому on. Мастер-флаг `feed_signals_enabled` старше:
    # выключен — профиль пустой при любом значении (D-127). Флаги ленты Даром (FEED_PROFILE_V2,
    # FEED_ATTENTION, FEED_ATTR_FEATURES, FEED_DECK_ENABLED, FEED_SESS_*) сняты с линией 25.10.
    shop_profile_v2: Literal["off", "shadow", "on"] = "on"
    # Внимание в награде (владелец 25.09): dwell-перцентиль, листание фото, зум, второй экран.
    # Shop покрыт Целью 12 (кроме info_opened — дополнение Цели 12 до подъёма SHOP_FEED_ENABLED).
    shop_attention: bool = True
    # Ф4: цвет (основной и второй), принт, стиль и силуэт как остатки к атомику — в скоре ленты.
    # Shop выкатывается уже с умным алгоритмом (владелец 25.09).
    shop_attr_features: bool = True
    # Соседняя семья цвета получает эту долю решения (RED → PINK/ORANGE): «любит красное» — это
    # немного и про розовое, а не только ровно тот же цвет (план Ф4).
    profile_color_neighbor_credit: float = Field(0.4, ge=0.0, le=1.0)
    # Холдаут (Ф1, решение владельца 25.09: маршрутизация построена, доля 0 до волны B). Доля
    # аккаунтов на политике v1 по hash(uid); служебные (посевные, модераторы) — вне эксперимента;
    # в Kids холдаута нет (switchback по сессиям).
    feed_holdout_pct: int = Field(0, ge=0, le=50)
    # Метка набора весов в серверном логе выдачи (`policy_version`): меняется вместе с весами,
    # чтобы анализ раз в 3 дня не смешивал разные политики.
    feed_policy_rev: str = Field("2609", min_length=1, max_length=8)
    # Серверный лог выдачи (Ф1): сколько живут в Valkey счётчик страниц и хэш «id → страница,
    # позиция, ε, пропенсити». Строка решения читает их при свайпе; дольше сессии не нужно. Срок
    # считается от первой страницы (без продления), потолок — опубликованные «не более 2 часов»
    # (pd-consent Цель 13, privacy): env не может его превысить.
    feed_log_meta_ttl_sec: int = Field(7200, ge=300, le=7200)
    # Двухшкальная модель: сессия — события без разрыва ≥ gap мин; её вес λ; сила приора
    # сессионной доли к долгой (3 решения). Окно поиска начала сессии — не глубже lookback часов.
    profile_session_gap_min: float = Field(30.0, gt=0.0)
    profile_session_lookback_h: float = Field(6.0, gt=0.0)
    profile_lambda_sess: float = Field(0.75, ge=0.0)
    profile_session_prior: float = Field(3.0, gt=0.0)
    # Итог персональной части cap·tanh(x/cap) — ±40 (решение владельца 25.09), долгий лифт мягко
    # насыщается long_sat·tanh(lift/long_sat).
    profile_cap: float = Field(40.0, gt=0.0)
    profile_long_sat: float = Field(1.5, gt=0.0)
    # Thompson по атомику: потолок бонуса = доля от веса атомика (0,25·w_atom).
    profile_thompson_cap: float = Field(0.25, ge=0.0, le=1.0)
    # Действия Shop во ВЗРОСЛОМ профиле весят меньше (владелец 22.09 «с меньшим весом», 0,5).
    shop_action_scale: float = Field(0.5, ge=0.0, le=1.0)
    # Уход в магазин — вес стадии в живом профиле (только эфемерно, M-1/D-60).
    profile_w_out: float = Field(4.0, ge=0.0)
    # Веса признаков (гипотеза для PM+BA, калибруются реплеем в Ф7). Цвет 12 — решение владельца.
    profile_w_group: float = 8.0
    profile_w_atom: float = 20.0
    profile_w_store: float = 6.0
    profile_w_price_band: float = 4.0
    profile_w_color1: float = 12.0
    profile_w_color2: float = 3.0
    profile_w_print: float = 4.0
    profile_w_style: float = 5.0
    profile_w_silhouette: float = 2.0
    # Линии KIDS — свои веса (план §Kids п.6).
    profile_kids_w_group: float = 6.0
    profile_kids_w_atom: float = 15.0
    profile_kids_w_color1: float = 6.0
    profile_kids_w_color2: float = 2.0
    profile_kids_w_print: float = 6.0
    # Ф6 (FEED_KIDS_PROFILE, вкл): в детских линиях — пол и размер детской ВЕЩИ (рост, обувь),
    # лифт на каждое значение: у мамы двоих детей положительны оба. Это признаки вещей, с которыми
    # взаимодействует взрослый пользователь (приложение 18+), а не данные о ребёнке — владелец
    # 25.09 снял условие об отдельных юр-текстах. Размер на ступень вверх получает
    # `profile_kids_size_up_credit` решения (только от лайков) — «дрейф вверх».
    feed_kids_profile: bool = True
    profile_kids_w_gender: float = 12.0
    profile_kids_w_size: float = 12.0
    profile_kids_size_up_credit: float = Field(0.4, ge=0.0, le=1.0)
    # Ночная подложка `user_feature_taste`: водяной знак = старт джобы − lag; раз в неделю (день
    # недели, 0 = понедельник) — полный пересчёт всех живых аккаунтов вместо инкрементального.
    profile_watermark_lag_sec: int = Field(60, ge=0)
    profile_full_recompute_weekday: int = Field(0, ge=0, le=6)
    profile_batch_users: int = Field(1000, ge=1)
    # Внимание: веса компонент a ∈ [0, 1] (dwell-перцентиль / фото ≥ 2 / зум / второй экран).
    attention_w_dwell: float = 0.4
    attention_w_photos: float = 0.25
    attention_w_zoom: float = 0.2
    attention_w_info: float = 0.15
    # dwell сверху клипается (отложенный телефон — не интерес); перцентиль — по своим последним
    # window решениям в линии, до min_own своих решений — смешивание с популяцией линейно.
    attention_dwell_clip_ms: int = Field(20_000, ge=1000)
    attention_window: int = Field(200, ge=10)
    attention_min_own: int = Field(30, ge=1)
    # Популяционный приор dwell, пока ночь не посчитала свой (мс).
    attention_pop_median_ms: float = Field(2500.0, gt=0.0)
    attention_pop_p75_ms: float = Field(5000.0, gt=0.0)
    # Тап-бот (BA): зум не засчитывается при dwell ниже порога. Второй экран в Shop — отдельный
    # экран товара, клиент ставит `info_opened` сам после 1 с на нём (порог Даром снят 25.10).
    attention_zoom_min_dwell_ms: int = Field(200, ge=0)
    # Правила награды: быстрый скип — КОНЪЮНКЦИЯ a < fast_a И dwell < fast_ms (вес ×fast_mult);
    # остальной скип — y = skip_y·a; позитив — вес ×(1 + like_boost·a).
    attention_fast_a: float = 0.2
    attention_fast_ms: int = 1200
    attention_fast_mult: float = Field(1.5, ge=1.0)
    attention_skip_y: float = Field(0.25, ge=0.0, le=1.0)
    attention_like_boost: float = Field(0.3, ge=0.0)

    # §6 off-ramp (D-51). Offer only AFTER the score-side staleness penalty has fully ramped
    # deck itself did. Cap re-asking at 2 (repeated re-offers forever ARE a verdict by attrition).

    # D-113: журнал привилегированных действий. 3 года = срок исковой давности (ст. 196 ГК РФ),
    # гейт legal-advisor 2026-08-20: это верхняя граница, за которой у записи нет цели — риск, что
    # решение модератора оспорят, статистически закрыт. Меньше (90/365, по аналогии с чатом) —
    # подрезает ровно то, ради чего журнал заводится: споры по бану и балансу всплывают не в
    # первый месяц. Бессрочно — хранение без цели, ст. 5 ч. 7.
    admin_audit_retention_days: int = Field(1095, ge=1)

    phone_pseudonymize_days: int = Field(
        30, ge=1
    )  # pseudonymize phone N days after account deletion
    phone_hash_ttl_days: int = Field(
        365, ge=1
    )  # keep the salted hash 12 months for anti-fraud, then purge
    phone_hash_salt: str = ""  # SECRET — HMAC salt for phone pseudonymization (prod-guarded)
    retention_batch_size: int = 500
    # ── Сироты медиа магазинов `shop/<store_id>/…` (роадмап Shop §7 п.7, построено 23.09) ──
    # Пересъём меняет `src` кадра → старые превью и полосы остаются в бакете навсегда (у Love
    # Republic после перехода на полноразмерные фото — 4 381 превью на 2 403 карточки). Ключ
    # моложе grace не трогаем: медиа-задача кладёт объект ДО того, как её строка закоммичена,
    # и часовой порог сносил бы кадры, которые дописываются прямо сейчас (тот же урок, что у
    # `tryon_orphan_grace_hours`).
    shop_media_orphan_grace_hours: int = Field(24, ge=1)
    # Уборка удаляет только с этим флагом; по умолчанию — сухой прогон, считает и пишет в лог.
    # Удаление в общем бакете необратимо, и первый запуск на проде обязан показать цифры, а не
    # удалить их. Владелец включает, когда цифры сошлись с ожиданием.
    shop_media_orphan_delete: bool = False
    # Владелец 28.09 (редизайн карточки Shop): пред-размытая полоса под подписью больше не нужна —
    # стекла под текстом на карточке нет. Новые кадры обрабатываются без `band_key`, старые полосы
    # сносит разовый `python -m app.scripts.shop_drop_bands`. Клиенты со старым бандлом, где полоса
    # ещё рисуется, без `band_url` переходят на клиентский блюр кадра (`glassBandMode` → blur) —
    # вид почти тот же. `true` вернёт генерацию полос.
    shop_media_bands: bool = False
    # D-60 (legal): потолок хранения session-псевдонимных analytics-строк (ст.5 ч.1 п.7);
    # агрегатные записи без session_id живут без purge (D-34 by design).
    analytics_session_retention_days: int = Field(365, ge=1)

    # Left-swipe recovery (D-31, Sprint 8). Tunable, no migration.
    swipe_missed_window_hours: int = 72

    # ── Пуши (D-129, релиз 1) ────────────────────────────────────────────────────────────────
    # Kill-switch: "noop" (дефолт дев/тестов и прода до выдачи кред — доставки нет) | "live"
    # (реальные транспорты). Транспорт выбирается ПО ПЛАТФОРМЕ токена: Android → FCM HTTP v1,
    # iOS → APNs напрямую по ключу .p8. RuStore из скоупа исключён владельцем (D-129 п.1).
    #
    # УДАЛЕНЫ вместе с ним: push_rustore_project_id, push_rustore_service_token и
    # push_fcm_server_key. Последний — legacy FCM server key, эндпоинт под него Google отключил;
    # HTTP v1 требует сервис-аккаунт. `model_config extra="ignore"` (строка 20) означает, что
    # остатки этих ключей в прод-env не уронят старт.
    push_provider: str = "noop"
    # SECRET, только env. Сервис-аккаунт приходит ОДНОЙ строкой JSON, а не файлом: файл с именем
    # вида `swap-app-firebase-adminsdk-*.json` не подпадает ни под один шаблон .gitignore, и
    # надёжнее не дать ему лечь на диск вовсе (лицензионный гейт §5).
    push_fcm_project_id: str = ""
    push_fcm_service_account_json: str = ""  # SECRET
    # SECRET, только env. `.p8` скачивается из портала Apple ОДИН раз, максимум 2 ключа на
    # аккаунт, отзыв ломает пуши во всех приложениях аккаунта — а аккаунт чужой (польский
    # individual, Team ID 4SD7ASZ9R8). Создавать ключ только с письменного согласия владелицы.
    push_apns_key_p8: str = ""  # SECRET — содержимое .p8 (PEM), не путь
    push_apns_key_id: str = ""
    push_apns_team_id: str = ""
    push_apns_topic: str = ""  # bundle id приложения
    push_apns_use_sandbox: bool = False  # dev-сборки шлют на sandbox-хост
    # Зарубежный egress: тот же KZ-туннель, что у AI и бота. Выключен по умолчанию — сначала
    # мерим достижимость напрямую (см. egress.push_client).
    push_via_proxy: bool = False
    push_timeout_sec: float = 5.0  # пуш идёт ВНУТРИ запроса — таймаут короткий
    push_retry_max: int = 1  # ретраев СВЕРХ первой попытки; потолок, а не «пока не выйдет»
    push_retry_backoff_sec: float = 0.5
    push_ttl_sec: int = 3600  # протухший пуш о заявке хуже молчания (окно ответа 12 часов)
    # Тихие часы (D-129 п.3): в окно [start, end) по МЕСТНОМУ времени получателя пуш НЕ
    # доставляется (отбрасывается, не откладывается — см. push_service.notify). Все три города
    # UTC+3, но час считается через zoneinfo явно, а не фиксированным офсетом.
    push_quiet_enabled: bool = True
    push_quiet_start_hour: int = Field(22, ge=0, le=23)
    push_quiet_end_hour: int = Field(9, ge=0, le=23)
    # "alert" (дефолт, решение владельца 2026-08-31) — в конверт кладётся КОНСТАНТНАЯ строка из
    # services/push_copy.py, выбранная по event_type, одинаковая для всех и без единой подстановки.
    # "data" — буква инварианта D-129 п.2: конверт без текста, клиент рисует сам по event_type.
    #
    # ⚠️ Почему дефолт именно "alert", хотя строже выглядит "data". В режиме "data" человек не
    # видит НИ ОДНОГО уведомления ни на одной платформе, а доставка при этом рапортует "sent":
    # Android в фоне не будит JS и показывает уведомление только при непустом title/text
    # (expo-notifications, ExpoHandlingDelegate.handleNotification + shouldPresent), а iOS отдаёт
    # пустой конверт фоновой задаче expo-task-manager, которой у нас нет. То есть "data" — это
    # тихий отказ фичи с зелёными метриками, а такой дефолт в проде уже дважды стоил нам недель
    # (см. releasing.md про WEATHER_ONECALL_VERSION). Дефолт обязан совпадать с тем, как система
    # работает на самом деле; переменная в Coolify остаётся способом вернуть "data" осознанно.
    push_copy_mode: str = "alert"
    # Идемпотентность фанаута: повтор идемпотентного POST не шлёт второй пуш.
    push_dedup_ttl_sec: int = 86_400
    # Частотный потолок болтливой категории (чат): не чаще 1 пуша в минуту на (сделку, адресата).
    push_chat_min_interval_sec: int = 60
    # Фанаут идёт ВНУТРИ запроса (заявка, сообщение чата, админская правка анонса), поэтому у
    # него есть жёсткий бюджет и параллельность. Без них один аккаунт с сотней токенов или один
    # городской анонс останавливал бы запрос (и пятиминутный крон) на минуты: провайдер отвечает
    # до `push_timeout_sec * (push_retry_max + 1)`, а токены обходились по одному.
    push_concurrency: int = Field(8, ge=1, le=64)
    push_fanout_budget_sec: float = Field(12.0, gt=0)
    # Потолок получателей на одно событие. Городской фанаут `event:*` адресуется всем, кто видел
    # анонс, и потолка у него не было вовсе.
    push_max_recipients: int = Field(1000, ge=1)
    # Сколько живых токенов держим на человека. Регистрация ничем не ограничена по количеству
    # (пять телефонов + переустановки — норма), но без потолка авторизованный пользователь мог
    # вписать в `device_tokens` сколько угодно строк и растянуть каждый фанаут.
    push_max_tokens_per_user: int = Field(10, ge=1, le=50)
    # Антифлуд на саму регистрацию токена (ротация FCM/APNs — редкое событие).
    push_register_per_hour: int = Field(30, ge=1)

    # ── SWAP Shop (docs/research/shop-transition-2026-09-18/08-ui-final.md §1.1) ────────────
    # Мастер-флаг магазинных лент. Выключен → `/shop/*` отвечает 404, крон снятия фидов спит,
    # мобилка (свой флаг `SHOP_FEED`) экранов не показывает. Включается окружением в Coolify.
    shop_feed_enabled: bool = False
    # D-0.34: ключи коннекторов через запятую (`admitad_sportmaster,admitad_ostin`). Выключенный
    # коннектор не снимает каталог, его товары уходят в HIDDEN и гаснут в сохранённых. Читать
    # через `shop_disabled_connector_keys` — там trim + lower, чтобы пробел или регистр в Coolify
    # не оставили коннектор тихо включённым.
    shop_disabled_connectors: str = ""
    # Час UTC ежесуточного снятия фидов (`shop_sync`, ARQ cron). 2:00 UTC = 5:00 МСК — ночь у
    # всех трёх городов, магазинные CDN не под нагрузкой.
    shop_sync_hour_utc: int = Field(2, ge=0, le=23)
    # SZ-NULL (план ленты 25.09): после скольких пропусков подряд карточка уходит из ЛЕНТЫ. Статус
    # SOLD_OUT по-прежнему ставится на втором пропуске (`SOLD_OUT_AFTER_MISSES`): сохранённое не
    # должно мигать «РАСПРОДАНО» от одного сбойного снятия, а лента не должна двое суток
    # показывать то, чего в фиде уже нет. 1 = из ленты уходит сразу после первого пропуска; 2 =
    # прежнее окно (дальше ставить бессмысленно: на втором пропуске карточка уже SOLD_OUT).
    shop_feed_hide_after_misses: int = Field(1, ge=1, le=2)
    # Admitad: OAuth2 client_credentials (адаптер `app/shop/networks/admitad.py`). Секрет по
    # имени поля попадает под маскировку логов (`logging_setup._SECRET_FIELD_HINTS`), id — нет:
    # это публичный идентификатор приложения, не ключ. Дев-значения в `.env.admitad`.
    admitad_client_id: str = ""
    admitad_client_secret: str = ""  # SECRET
    # id площадки (website) в кабинете Admitad — подставляется в диплинк `/deeplink/{website_id}/…`.
    admitad_website_id: int = 0
    # ── Порядок кадров карточки товара (D-0.46, `services/shop_frames.py`) ────────────────
    # Первым кадром у магазина часто идёт тот, где вещь внизу фото, и в карточке с кропом по
    # верху видно только торс модели (владелец 22.09). Кропить по данным нейронки владелец
    # запретил; нейронка только ПЕРЕСТАВЛЯЕТ кадры. Claude Haiku через Batch API (−50 %), ответ
    # заперт forced tool со строгой схемой; тот же провайдер и ключ, что у модерации
    # (`NEURO_API_KEY`), тот же KZ egress. Каталожные фото магазина — не ПД, D-05 не задевается.
    shop_frames_enabled: bool = False
    # Sonnet 5, не Haiku: пилот 22.09 на 100 позициях Finn Flare — Haiku не видит, что вещь
    # обрезана на карточке (у джинсов, шорт, юбки, лоферов оставляет кадр в рост с оценкой «вещь
    # целиком»), Sonnet ставит первым кадр с вещью крупно и честно даёт 0,5 там, где менять
    # нечего. Через Batch: ≈ $0,0075 за позицию с 6–7 кадрами.
    shop_frames_model: str = "claude-sonnet-5"
    shop_frames_endpoint: str = "https://api.anthropic.com"
    # Allowlist коннекторов через запятую (пилот: `admitad_finn_flare`); пусто = все магазины.
    # Читать через `shop_frames_store_keys` (trim + lower, как у SHOP_DISABLED_CONNECTORS).
    shop_frames_stores: str = ""
    # Сколько позиций уходит в одну партию и сколько за UTC-сутки суммарно (бюджет). Потолок
    # партии 400: позиция с 7 кадрами это ≈ 440 КБ base64, а партия у Anthropic — до 256 МБ.
    # Бэклог уезжает партиями подряд: конец каждой ставит следующий submit.
    shop_frames_max_per_batch: int = Field(100, ge=1, le=400)
    shop_frames_daily_cap: int = Field(2_000, ge=0)
    # Ниже этой уверенности модели порядок магазина остаётся (гейт PM 22.09: ложная
    # перестановка хуже исходного порядка). Проверяется при ЧТЕНИИ — ручка без перепрогона.
    shop_frames_min_confidence: float = Field(0.6, ge=0.0, le=1.0)
    # Кривой ответ / ошибка партии: столько попыток на один набор кадров, дальше позиция
    # остаётся в порядке магазина и бюджет не жжёт (гейт BA 22.09).
    shop_frames_max_attempts: int = Field(3, ge=1)
    # Кадры ужимаются до этой ширины перед отправкой: ≈ (384×576)/750 ≈ 300 токенов на кадр
    # вместо 1 280 у оригинала 800×1200. Где брюки в кадре — видно и так.
    # 512 с 23.09 (было 384): на 384 рамка вещи в пикселях плывёт по x на широких кадрах,
    # на 512 совпадает с 768; цена — ×1,8 токенов на кадр (≈ $0,012 за позицию через Batch).
    shop_frames_image_width: int = Field(512, ge=128, le=1024)
    shop_frames_max_frames: int = Field(8, ge=2, le=20)
    # Отступ от рамки вещи (`box`, D-0.46, 23.09) при кропе кадра для шкафа — доля РАЗМЕРА РАМКИ
    # с каждой стороны. Рамки vision-модели приблизительные: 0.08 бережёт рукав и подол, но
    # оставляет за бортом голову и вторую вещь. 0 — кроп строго по рамке.
    shop_frames_crop_pad: float = Field(0.08, ge=0.0, le=0.5)
    # Партия, не завершившаяся за 24 ч + этот запас, считается брошенной: позиции возвращаются
    # в пул (Anthropic такие запросы не тарифицирует).
    shop_frames_abandon_after_h: int = Field(26, ge=1)

    # ── Атрибуты товара от Sonnet (план ленты 25.09, Ф3; `shop_frames` запрос a{pid}) ──────
    # Третий вид запроса в той же партии: цвет, принт, силуэт, стиль, тепло и пол детской вещи по
    # одному кадру своего цвета. Идут ПЕРВЫМИ в дневном бюджете из CRM и только при бюджете > 0:
    # без бюджета (env-режим `SHOP_FRAMES_ENABLED` + потолок позиций) атрибуты не отправляются
    # вовсе — Sonnet на них запускает только владелец. ВЫКЛЮЧЕНО по умолчанию (гейт 25.09):
    # прогон кадров живёт от бюджета из CRM независимо от `SHOP_FEED_ENABLED`, и с дефолтом
    # true первый же деплой воркера при бюджете > 0 слал бы фото мерчантов в Anthropic до
    # «Проверки программ» и sign-off license в D-155. Включать env у WORKER после sign-off.
    shop_attrs_enabled: bool = False
    # Ключи коннекторов через запятую, у которых атрибуты НЕ запрашиваются (выключатель «по
    # магазинам», license 25.09 п. 3). Читать через `shop_attrs_disabled_store_keys`.
    shop_attrs_disabled_stores: str = ""
    # Потолок атрибутных запросов в одной партии (≈ 25 МБ base64 при лимите партии 256 МБ).
    shop_attrs_max_per_batch: int = Field(400, ge=1, le=400)
    # Очередь атрибутов по магазинам: сначала те, у кого в фиде нет цвета (SELA, Love Republic),
    # потом склейки Ostin, потом остальные по свежести. Zarina (GdeSlon) в первую волну не входит,
    # пока действует D-0.44 (license 25.09 п. 3).
    shop_attrs_store_priority: str = "admitad_sela,admitad_love_republic,admitad_ostin"
    # Запасной путь цвета (Ф3): семья из слова фида (`shop_color_map.color_family`), пока Sonnet
    # не разметил товар. Доверие и множитель веса ниже, чем у Sonnet; ответ Sonnet всегда
    # вытесняет фид. Выключатель читается при ЧТЕНИИ — строки признаков не переписываются.
    # Остаётся включённым и после покрытия Sonnet > 90 % (license 25.09 п. 6: Shop не должен
    # зависеть от внешнего провайдера).
    shop_color_feed_fallback: bool = True
    shop_color_feed_confidence: float = Field(0.55, ge=0.0, le=1.0)
    shop_color_feed_weight: float = Field(0.6, ge=0.0, le=1.0)
    # Доверие текстовым осям (принт, посадка, силуэт, длина по названию и описанию магазина,
    # `shop_attr_lexicon`): выше порога скора `SCORE_MIN_CONFIDENCE` (0,5), чтобы Ф4 читал их
    # как наблюдения, и ниже ответа Sonnet. Фильтр доверие не смотрит: слово магазина есть слово.
    shop_text_attr_confidence: float = Field(0.55, ge=0.0, le=1.0)
    # Кэш атрибутов по хэшу картинки: запись, на которую столько дней не ссылается ни одна
    # активная или распроданная позиция, удаляется вместе с уборкой сирот S3 (license 25.09 п. 4).
    shop_attr_cache_ttl_days: int = Field(30, ge=1)

    # ── Прогон «обработать все фото магазина» (D-0.48, `services/shop_media_backfill.py`) ──
    # Пейсинг идёт по ГЛУБИНЕ очереди, а не по числу заданий в минуту: `arq:queue:media` общая
    # на вырезки гардероба, примерки и кадры магазинов, и 23.09 первый прогон Спортмастера
    # положил в неё 6 372 задания разом — пользовательские вырезки встали бы в хвост на часы.
    # Тик докладывает порцию, только пока очередь короче цели, и молчит, пока воркер разгребает.
    shop_media_backfill_queue_target: int = Field(300, ge=10)
    shop_media_backfill_batch: int = Field(100, ge=1)

    # ── Ранжирование ленты Shop (`shop_service.feed`, 19-feed-mapping §5 п.5) ──────────────
    # Та же грамматика, что у Даром (`feed_ranking.compute_feed_score`): свежесть 2^(−age/halflife)
    # от `first_seen_at`, вкус по `category_key` из `user_category_taste` (нормирован к [−1, 1]).
    # Скидки магазина в скоре НЕТ (владелец 25.09: «показываем последнюю цену, на скидки нам
    # наплевать» — буст уценки поднимал распродажи выше вкуса, M8). Веса свои, а не feed_*:
    # каталог обновляется раз в сутки, и 30-часовой полураспад Даром гасил бы всё за два дня.
    # H5: 28 = стартовые веса плана «группа 8 + атомик 20» (Shop читает атомик без иерархии).
    # При клипе ±1 и доверии T(n) прежние 12 давали 6 сердцам в категории (T = 0,55) не больше 5,4,
    # и вкус работал только тай-брейкером (M8).
    shop_w_taste: float = 28.0
    # D-163 (владелец 28.09): бонуса свежести в ленте Shop нет — 0 во всех режимах (живой
    # профиль, keyset-фолбэк, формула волны A). Офлайн-симуляция на 50 людях: свежесть 20–35
    # перекрикивала вкус первых дней, и лента новичка была витриной последнего снятого магазина.
    # Механика (`_score_expr`, полураспад) оставлена: вернуть — это поменять число.
    shop_w_fresh: float = 0.0
    shop_fresh_halflife_h: float = 72.0
    # Вкус читается СРЕЗОМ ПО СЕЗОНУ (21-feed-personalisation §2.1). Прошлые сезоны не
    # выбрасываются совсем, а входят с этим весом: человек, который вчера начал новый сезон, не
    # должен терять профиль целиком, но зимний вкус и не должен двигать летнюю выдачу. 0 =
    # только текущий сезон, 1 = прежнее поведение (всё сложить).
    shop_taste_offseason_w: float = Field(0.3, ge=0.0, le=1.0)
    # SEAS: только что закончившийся сезон теряет вес НЕ скачком в ночь смены сезона, а линейно
    # за эти дни (1 → offseason_w): 1 декабря осенний вкус — это всё ещё свежее поведение
    # человека, и резать его на 70 % за одну ночь значило ломать ленту по календарю.
    shop_taste_season_blend_days: float = Field(30.0, ge=0.0)
    # Исследование (21-feed-personalisation §2 п.4, построено 23.09). ε-подмес по образцу колоды
    # Даром: на ПЕРВОЙ странице около позиций 5, 12, 19… (шаг ⌈1/ε⌉; точную позицию сдвигает
    # квота на магазин) встают случайные товары из категорий, которых в ранжированной странице
    # нет. Без этого положительный отбор вымывает
    # сам себя: чем точнее лента попадает, тем уже становится. Подмешанные id едут дальше В
    # КУРСОРЕ (без Valkey), и следующие страницы их исключают — дублей нет по построению.
    # 0 = выключить.
    shop_explore_epsilon: float = Field(0.15, ge=0.0, le=0.5)
    # Умная разведка (владелец 28.09, офлайн-симуляция ленты): случайный ε-слот учит мало — лента
    # на 174 своих карточках понимала хуже, чем модель на 50 случайных, потому что показывает то,
    # в чём уже уверена. При флаге (только живой профиль в режиме множества): доля разведочных
    # слотов падает с числом решений человека — ε = min + (max − min)·k/(k + n), у новичка до
    # половины страницы, дальше к `min`; разведочная карточка — не случайная, а самая
    # информативная из выборки: её категория, цвет, стиль, принт человеку показаны меньше всего,
    # с небольшой поправкой на то, что лента о человеке уже знает. Пропенсити у такой карточки нет
    # (выбор не равномерный) — в лог выдачи она идёт с 0, и ε-метрики по ней не считаются.
    shop_smart_explore: bool = False
    shop_smart_explore_eps_max: float = Field(0.5, ge=0.0, le=0.8)
    shop_smart_explore_eps_min: float = Field(0.1, ge=0.0, le=0.5)
    shop_smart_explore_half_n: float = Field(40.0, gt=0.0)
    shop_smart_explore_sample: int = Field(300, ge=20, le=2000)
    shop_smart_explore_relevance: float = Field(0.3, ge=0.0, le=5.0)
    # Монитор пузыря: Herfindahl@20 по атомику на первой странице выше порога → warning в лог
    # (метрика пишется всегда). Порог тот же, что у колоды Даром.
    shop_bubble_alert: float = Field(0.60, ge=0.0, le=1.0)
    # Сессионного буста (`feed:sess:{uid}`, `shop_w_sess`) у Shop больше нет (Ф2b, 25.09): сессию
    # и долгий вкус считает живой профиль (`shop_profile_v2`), а сердце/скип товара hash Даром не
    # пишут.
    # Страница ленты Shop (план ленты 25.09, «Страница 10 без OTA»): сервер режет запрошенный
    # `limit` до этого числа, чтобы следующая страница раньше учитывала свайпы этой. Клиент Shop
    # догружает при трёх оставшихся и считает ленту законченной только по `next_cursor = null`,
    # старые линии (просят 20, догружают при пяти) листают без «конца ленты». 0 — не резать.
    shop_live_page_size: int = Field(10, ge=0, le=50)
    # Ф2b: сборка живого профиля дольше этого — warning `shop-feed profile:` на любой странице
    # (на первой строка метрики пишется всегда). Бюджет прибавки страницы по плану — 15 мс p95.
    shop_profile_slow_ms: float = Field(50.0, gt=0.0)
    # Вкус по магазину (D-0.49 фаза B, `user_store_taste`): слагаемое
    # `shop_w_store × T(n) × clip(lift, ±1)` (H5 — то же определение, что у вкуса по атомику).
    # Вес МАЛЫЙ намеренно (§3: «квота по магазину остаётся жёстким пределом»): любимый магазин
    # поднимается внутри своего яруса, а не забирает страницу.
    shop_w_store: float = 4.0
    # Фаза C (D-0.49, 21-feed-personalisation §3а.2) — «вещь, а не категория». Профиль человека
    # (`services/shop_profile.py`) даёт пять слагаемых, каждое в [−1, 1] × вес; все они РАНЖИРУЮТ,
    # а не прячут: размер и цена — догадки из публикаций и сохранённого, прятать по догадке значит
    # молча вырезать полкаталога (прятать умеет фильтр). Размер — самый сильный сигнал (товар не
    # в размере это гарантированный отказ, но догадка), цена — второй, город — третий; цвет и
    # комплементарность гардероба — тонкая настройка внутри одной цены и размера.
    shop_w_size: float = 10.0
    shop_w_price: float = 6.0
    shop_w_color: float = 3.0
    shop_w_complement: float = 4.0
    shop_w_city: float = 5.0
    # SWAP 2.0, волна 3 (`14-wave3-spec.md` 4.3): стиль-профиль (мудборд) — своё слагаемое ВНЕ
    # доверия вкуса: живой профиль умножается на T(n) = n/(n+k), у новенькой это 0, и заявленное
    # предпочтение обнулилось бы. Вес убывает с её решениями (`half_n` — вдвое на стольких), но не
    # ниже доли `floor`: сказанное словами не исчезает. Совпадение вещи с профилем — в [0, 1], как
    # `outfit_service.item_style_score`. Её «не хочу» по уверенному признаку (длина, посадка,
    # принт) — исключение, по названию — штраф. Знак — свой член, слабее, без ярлыков на карточке.
    # «В твоём направлении» — вес ×`focus_mult`, «не хочу» целиком фильтром. Числа проверены на
    # симуляции 50 персон с мудбордами (`scripts/feed_sim --mood all`, 21.10, итог в спеке): вес 4 и
    # 12, пол 0.2 и 0.5, полураспад 15 и 60 не лучше в пределах шума. Владелец 21.10: включено сразу
    # на релизе; флаг — выключатель слагаемого и режима.
    style_feed_enabled: bool = True
    style_feed_w: float = Field(8.0, ge=0.0)
    style_feed_floor: float = Field(0.35, ge=0.0, le=1.0)
    style_feed_half_n: float = Field(30.0, gt=0.0)
    style_feed_focus_mult: float = Field(3.0, ge=1.0)
    style_feed_avoid_penalty: float = Field(12.0, ge=0.0)
    style_feed_w_sign: float = Field(2.5, ge=0.0)
    # Пул для слагаемого стиля в обычной ленте (мягкая квота): N > 0 — стиль переставляет только
    # N лучших по основному скору. 0 — по всему каталогу. Владелец 21.10: по всему каталогу, цена
    # +24 мс на страницу при худшей лупе (бенч 21.10) принята. Пул — рычаг на случай, если
    # задержка станет заметной.
    style_feed_pool: int = Field(0, ge=0)
    # Волна 3, шаг 6: пуши о вкусе (`taste_push`). Не реклама (владелец 20.10); включены на
    # релизе, флаг — аварийный выключатель.
    taste_push_enabled: bool = True
    # Волна 4 (`18-wave4-spec.md` 1.7): Нить, ИИ-стилист. Флаг — выключатель (как остальные 2.0:
    # включён, служит аварийным). Провайдер в коде `stub`: на проде он отвечает `failed
    # (unavailable)`, а не пустотой (гард ниже). Модели — шаг 2: обе реплики на быстрой, фото на
    # глубокой. Ставки — $ за млн токенов; по умолчанию текущие ставки текстовой модели, чтобы
    # счётчик скорее переоценил траты (цену Haiku 5.5 владелец сверяет сам).
    stylist_enabled: bool = True
    stylist_provider: Literal["stub", "anthropic"] = "stub"
    stylist_model_fast: str = "claude-haiku-5-5"
    stylist_model_deep: str = "claude-sonnet-5"
    stylist_fast_in_usd_mtok: float = Field(1.0, ge=0.0)
    stylist_fast_out_usd_mtok: float = Field(5.0, ge=0.0)
    stylist_deep_in_usd_mtok: float = Field(2.0, ge=0.0)
    stylist_deep_out_usd_mtok: float = Field(10.0, ge=0.0)
    stylist_route_timeout_sec: int = Field(12, ge=2, le=60)
    stylist_write_timeout_sec: int = Field(20, ge=2, le=60)
    stylist_route_max_tokens: int = Field(1024, ge=256, le=8192)
    stylist_write_max_tokens: int = Field(2048, ge=256, le=8192)
    # Свой ключ для `user_id` в запросе провайдера: не ключ аналитики и не `subid`, чтобы логи
    # провайдера не склеивались с нашими псевдонимами. Пусто на проде — Нить недоступна (гард).
    stylist_uid_hmac_key: str = ""
    # Технические потолки (1.4): запросов в минуту, живых вызовов в сутки, быстрых вопросов в
    # сутки, fair-use Pro (после — короткие ответы), демо-логин сторов, фото в сутки.
    stylist_rate_per_min: int = Field(6, ge=1)
    stylist_tech_per_day: int = Field(60, ge=1)
    stylist_chips_per_day: int = Field(30, ge=1)
    stylist_pro_soft_per_day: int = Field(30, ge=1)
    stylist_demo_per_day: int = Field(10, ge=1)
    stylist_photo_per_day: int = Field(10, ge=1)
    # Хранение (решения владельца 21.10): фото из вопроса 30 дней, жалобы 90 и после «Очистить».
    stylist_photo_ttl_days: int = Field(30, ge=1)
    stylist_report_keep_days: int = Field(90, ge=1)
    # Свип зависших ответов: `answering` старше этого — `failed(timeout)` (клиент сдаётся на 60-й).
    stylist_answer_stale_sec: int = Field(90, ge=30)

    # ── Волна 5: коллаж мудборда (`21-wave5-spec.md`) ─────────────────────────────────────────
    # Коллаж целиком рисует провайдер по её ответам и референсам владельца (решение 22.10).
    # Выключено — ручки `/style/collage*` отвечают 404, на M11 остаётся заглушка волны 3.
    mood_collage_enabled: bool = False
    # `higgsfield` — основной (решение 22.10), `openai` — запасной путь переключением env, `stub` —
    # дев и тесты (склейка её досок, без денег), `off` — сборки нет (503 `mood_unavailable`).
    mood_image_provider: Literal["higgsfield", "openai", "stub", "off"] = "off"
    # SECRET: `key-id:key-secret`. Отдельный ключ dev и prod; env у backend и worker — оба.
    # Модель, потолки, тайм-ауты и версия текста согласия — константы `app/services/mood/consts.py`
    # (владелец 23.10: в env только то, что меняется от окружения).
    higgsfield_credentials: str = ""
    # Профиль собирается раз на запрос и живёт в Valkey `shop:profile:{uid}:{position}` эти
    # секунды: пять запросов на каждую страницу ленты — лишнее, а профиль между страницами не
    # меняется. Ключи по позиции ленты (K-LEAK): детский профиль не течёт во взрослый.
    shop_profile_ttl_sec: int = Field(300, ge=1)
    # Сколько дней помним размеры из шторки фильтров (Valkey `shop:sizes:{uid}:{position}`):
    # выбранный чип — самое прямое, что человек сказал о себе. `price_max` живёт тот же срок, но
    # стирается первой же страницей без потолка (M14).
    shop_profile_filter_memory_days: int = Field(30, ge=1)
    # Квота на магазин: не больше N карточек ПОДРЯД из одного `store_id`. Ранжирование режет
    # каталог каждого магазина на ярусы по N (лучшие N всех магазинов раньше следующих N), а
    # страница дополнительно перемешивается, чтобы ярус не склеился на границе.
    shop_store_run_max: int = Field(3, ge=1)
    # Ф5 (SHOP_SOFT_QUOTA, по умолчанию вкл — Shop выезжает умным): при живом профиле в режиме
    # множества ярусов по магазину нет. SQL отдаёт топ по скору с запасом (×`candidates_mult`),
    # страница собирается жадно: каждая следующая карточка того же магазина на странице
    # −`shop_store_repeat_penalty`, один магазин — не больше `shop_store_page_share` страницы.
    # Любимый магазин может занять больше «поровну», но не всю ленту; не взятое не теряется — оно
    # не попало в отданное и придёт следующей страницей. Свежесть в этом режиме весит
    # `shop_live_w_fresh` (20 вместо 35 до калибровки: персональная часть до ±40 должна спорить
    # со свежестью, а не тонуть в ней). Keyset-фолбэк (Valkey лёг) и формула волны A — на ярусах:
    # их курсор держится на них.
    shop_soft_quota: bool = True
    # 2 — порядок лифта магазина в живом профиле (вес магазина 6 × доверие × член ≈ 3–5 при
    # десятке сердец): явное предпочтение даёт 3–4 карточки из 10, случайный перевес — не больше
    # двух. При 6 штраф съедал любой лифт магазина, и квота работала как «поровну».
    shop_store_repeat_penalty: float = Field(2.0, ge=0.0)
    # D-163 (владелец 28.09): не больше 5 карточек из 10 от одного магазина (было 4). Магазин,
    # в котором вся её категория (платья — почти только Love Republic), упирался в квоту раньше,
    # чем во вкус.
    shop_store_page_share: float = Field(0.5, gt=0.0, le=1.0)
    shop_soft_candidates_mult: int = Field(4, ge=2, le=20)
    shop_live_w_fresh: float = Field(0.0, ge=0.0)  # D-163: свежести нет (см. `shop_w_fresh`)
    # H1 (аудит 25.09): пагинация по множеству отданного. Valkey ZSET `shop:feed:served:…` на
    # (uid, лента, сессия) держит id уже отданных карточек с номером страницы; страница N+1 — та
    # же сборка с ярусами минус отданное на страницах 0…N. TTL скользящий, одна сессия листания
    # (прецедент — `feed_explore_shown_ttl_sec`). Протух или Valkey лёг — keyset-фолбэк
    # (`shop_service.feed`).
    shop_feed_served_ttl_sec: int = Field(1800, ge=60)
    # Потолок множества: столько карточек человек за 30 минут не пролистает, а `<> ALL(…)` на
    # десятки тысяч id — лишняя работа базе на каждой странице. Выше потолка — тот же фолбэк.
    shop_feed_served_max: int = Field(3000, ge=50)
    # D-0.9: свайп влево (и крестик вертикальной ленты 2.0) прячет товар на N дней.
    shop_skip_days: int = Field(7, ge=1)
    # SWAP 2.0, волна 2 (5.1 п. 2): пролистнутое в вертикальной ленте прячется короче — это не
    # отказ, а «не сейчас»; крестик после пролистывания продлевает до `shop_skip_days`.
    shop_scroll_skip_days: int = Field(3, ge=1)
    # Вес пролистывания по скорости жеста (5.1 п. 3, владелец 20.10: «учитывать именно скорость,
    # нажатый крестик всегда будет иметь больший вес»): w = 1 + (w_max − 1)·s, где s — скорость
    # между порогами (pt/с), нормированная в [0, 1]. Крестик весит `shop_dismiss_w`; самое быстрое
    # пролистывание обязано весить меньше (проверка ниже). Стартовые значения, реплей подстроит.
    shop_dismiss_w: float = Field(1.5, ge=1.0)
    shop_scroll_w_max: float = Field(1.3, ge=1.0)
    shop_scroll_v_slow: int = Field(300, ge=0)
    shop_scroll_v_fast: int = Field(2500, ge=1)

    # Admin CRM (frontend-admin, D-49 follow-up). A shared password mints a longer-lived access
    # token for `admin_user_id` (a seeded is_moderator user); all /admin/* stay gated by
    # is_moderator. SECRET — env only. Empty → /admin/login is disabled (401 for any attempt).
    # Trade-off (owner-chosen): one shared credential → no per-moderator audit (all actions map to
    # admin_user_id). Prod-guarded for length when set.
    admin_password: str = ""  # noqa: S105 — empty default = login disabled
    admin_user_id: int = 0
    admin_session_ttl_min: int = 720  # 12h — internal tool, longer than the app's 30-min access
    admin_login_ip_per_window: int = 10  # brute-force guard on the shared password
    admin_login_ip_window_sec: int = 300
    # D-139 (draft): именные учётки операторов (`admin_accounts`) + инвайты. Окно на ЛОГИН (R-19)
    # считается для любого логина, существующего или нет — иначе 429 против 401 становится
    # оракулом существования. Постоянной блокировки учётки нет намеренно: это DoS-рычаг на чужой
    # логин; окна достаточно при обязательном втором факторе.
    admin_login_login_per_window: int = 10
    admin_login_login_window_sec: int = 900
    # Инвайт: TTL 72 ч (R-5), окна на обе публичные ручки (R-9). Accept считает scrypt, поэтому
    # сверх per-IP у него есть ГЛОБАЛЬНОЕ окно — при ротации адресов одного per-IP мало.
    admin_invite_ttl_hours: int = Field(72, ge=1)
    admin_invite_preview_ip_per_window: int = 10
    admin_invite_preview_ip_window_sec: int = 300
    admin_invite_accept_ip_per_window: int = 10
    admin_invite_accept_ip_window_sec: int = 300
    admin_invite_accept_global_per_window: int = 30
    admin_invite_accept_global_window_sec: int = 300
    # Версия текста согласия оператора на странице инвайта (legal 03 п. 2). Поднимать при
    # изменении формулировки — пишется в `admin_accounts.consent_version`.
    # v2 (2026-09-07): «ознакомлена» → «мне известно» (гендерно-нейтральная форма, смысл тот же;
    # см. docs/research/admin-money-invites-2026-09-07/19-fe-fix-report.md §F13).
    admin_consent_version: str = "v2"

    # D-87: passkey (WebAuthn) вторым фактором к общему паролю. Общий пароль остаётся первым
    # фактором и один на всех — passkey закрывает «пароль утёк», но НЕ даёт персонального аудита.
    #
    # `webauthn_rp_id` — домен, к которому привязывается ключ; берётся ТОЛЬКО отсюда, никогда из
    # заголовка Host (иначе подменой хоста ключ выпускается на чужой домен). Ставить самый узкий:
    # ключ на `swapswap.ru` валиден и для лендинга, и для любого будущего поддомена.
    # Область действия ключа = домен, поэтому dev и прод — РАЗНЫЕ наборы ключей, и «проверил
    # локально» ничего не доказывает про прод.
    webauthn_rp_id: str = "localhost"
    webauthn_rp_name: str = "SWAP CRM"
    # Полные origin'ы страницы CRM (со схемой и портом). http допустим только для localhost —
    # единственного http, который браузер считает secure context.
    webauthn_origins: list[str] = ["http://localhost:5174"]
    # Рубильник. false — ключи можно завести, но вход ими не требуется (режим раскатки).
    # ВАЖНО: даже при true гейт СПИТ, пока у админ-учётки ноль ключей, иначе включение флага
    # раньше регистрации запирает владельца снаружи навсегда.
    webauthn_required: bool = False
    webauthn_challenge_ttl_sec: int = 300
    # Промежуточный токен между паролем и ключом. Короткий: он и есть окно, в котором знание
    # одного пароля что-то даёт.
    webauthn_pending_ttl_min: int = 5

    # CORS — landing (5173) + admin CRM (5174) + Expo dev (8081). Прод обычно перебивает
    # список через CORS_ORIGINS, но прод-домен лендинга стоит и в дефолте: до D-78 лендинг
    # ходил на бэк только GET'ом за легал-документами, а первый кросс-origin POST (форма
    # заявки) упал бы уже на префлайте — незаполненный env читался бы как «форма сломана».
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:8081",
        "http://localhost:19006",
        "https://swapswap.ru",
        "https://www.swapswap.ru",
    ]
    # QS-L2 (B-65): Host allowlist (TrustedHostMiddleware). ["*"] = allow any (dev). Set the real
    # prod hosts to defend against Host-header spoofing / cache-poisoning (prod-guarded to be set).
    trusted_hosts: list[str] = ["*"]

    # QS-M1 (B-65): rate-limit keys derive from the client IP. Behind the reverse proxy this must be
    # the real client, not the proxy loopback — set to True in prod so the app reads a trusted
    # X-Forwarded-For (with uvicorn --proxy-headers --forwarded-allow-ips=<proxy>). Off in dev
    # (direct peer). Only trust XFF when the request actually comes through the known proxy.
    trust_proxy_headers: bool = False

    # D-183: что гард ключей аналитики нашёл на старте (тексты без значений ключей). Читает
    # строка `swap.startup` (`logging_setup`), чтобы ошибка была видна и после старта, а не
    # только в stderr момента импорта.
    _analytics_key_problems: list[str] = PrivateAttr(default_factory=list)
    # SWAP 2.0 (волна 0, §1.3): что было не так со стеной обновления.
    _update_wall_problems: list[str] = PrivateAttr(default_factory=list)
    # Волна 4 (1.7): что гард Нити нашёл на старте; непусто — Нить отвечает `unavailable`.
    _stylist_problems: list[str] = PrivateAttr(default_factory=list)
    # Волна 5 (3.1): что гард коллажа нашёл на старте.
    _mood_problems: list[str] = PrivateAttr(default_factory=list)
    # Гейт 26.10: опечатки в переменных-перечислениях (`_literal_soft`).
    _literal_problems: list[str] = PrivateAttr(default_factory=list)

    @property
    def is_prod(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    @property
    def mood_problems(self) -> tuple[str, ...]:
        """Что гард коллажа нашёл на старте — для строки `swap.startup` бэка и воркера."""
        return tuple(self._mood_problems)

    @property
    def stylist_problems(self) -> tuple[str, ...]:
        """Что гард Нити нашёл на старте — для строки `swap.startup` бэка и воркера."""
        return tuple(self._stylist_problems)

    @property
    def stylist_live(self) -> bool:
        """Нить может звать провайдера: включена, провайдер настоящий, гард молчит."""
        return (
            self.stylist_enabled
            and self.stylist_provider == "anthropic"
            and not self._stylist_problems
        )

    @property
    def update_wall_problems(self) -> tuple[str, ...]:
        """Что гард стены обновления нашёл на старте — для строки `flags:` в `swap.startup`."""
        return tuple(self._update_wall_problems)

    @property
    def analytics_actor_enabled(self) -> bool:
        """D-183: привязка событий к человеку включена — заданы ОБА ключа (после прод-гарда)."""
        return bool(self.analytics_actor_key and self.subid_key)

    @property
    def autopost_zodiac_weekday_list(self) -> list[int]:
        """D-184: дни недели «знака дня» по ISO, по возрастанию, без повторов; пусто — только
        сезонные посты. Строка уже проверена валидатором при старте."""
        return parse_iso_weekdays(self.autopost_zodiac_weekdays)

    @field_validator("stylist_provider", "mood_image_provider", "shop_profile_v2", mode="before")
    @classmethod
    def _literal_soft(cls, value: object, info: ValidationInfo) -> object:
        """Гейт 26.10, прод M-2: регистр и пробелы прощаем, неизвестное значение — безопасный
        вариант и ошибка в логе. Раньше `Anthropic` или опечатка роняли старт бэка и воркера,
        и гарды ниже (они старт не роняют, а пишут причину) до дела не доходили."""
        if not isinstance(value, str):
            return value
        name = info.field_name or ""
        allowed, fallback = _LITERAL_FALLBACK[name]
        norm = value.strip().lower()
        if norm in allowed:
            return norm
        import logging  # локальный импорт: config грузится раньше настройки логов

        msg = f"{name.upper()}={value!r} is not one of {sorted(allowed)}: using {fallback!r}"
        _pending_literal_problems.append(msg)
        logging.getLogger("swap.startup").error(msg)
        return fallback

    @model_validator(mode="after")
    def _collect_literal_problems(self) -> Settings:
        """Опечатки перечислений — в строку `swap.startup` (`logging_setup`): ошибка из валидатора
        уходит в stderr до настройки логов и после старта не видна (прод, перепроверка 26.10)."""
        self._literal_problems = list(_pending_literal_problems)
        _pending_literal_problems.clear()
        return self

    @property
    def literal_problems(self) -> tuple[str, ...]:
        return tuple(self._literal_problems)

    @model_validator(mode="after")
    def _check_weekdays(self) -> Settings:
        parse_iso_weekdays(self.autopost_zodiac_weekdays)  # ValueError на кривом значении
        return self

    @property
    def analytics_key_problems(self) -> tuple[str, ...]:
        return tuple(self._analytics_key_problems)

    @property
    def packshot_credits(self) -> int:
        """Сколько кредитов fashn стоит ОДИН пэкшот при текущем режиме генерации.

        Шкала владельца (2026-09-12): fast = 1, дальше по +1 — balanced = 2, quality = 3. Незнакомый
        режим считаем по минимуму: у fashn других режимов нет, и такое значение означает опечатку в
        Coolify, на которой сам пэкшот отвалится в фолбэк на свою вырезку — то есть кредитов не
        потратит вовсе."""
        return _PACKSHOT_CREDITS.get(self.bg_removal_packshot_generation_mode.strip().lower(), 1)

    @property
    def shop_disabled_connector_keys(self) -> frozenset[str]:
        """`SHOP_DISABLED_CONNECTORS` как множество ключей (D-0.34): пустые элементы выброшены,
        пробелы срезаны, регистр приведён к нижнему — реестр коннекторов сравнивает свои ключи
        с этим множеством, поэтому `" Gdeslon_Zarina ,"` обязан гасить `gdeslon_zarina`."""
        return frozenset(
            key.strip().lower() for key in self.shop_disabled_connectors.split(",") if key.strip()
        )

    @property
    def shop_frames_store_keys(self) -> frozenset[str]:
        """`SHOP_FRAMES_STORES` как множество ключей коннекторов (D-0.46); пусто = без фильтра."""
        return frozenset(
            key.strip().lower() for key in self.shop_frames_stores.split(",") if key.strip()
        )

    @property
    def shop_attrs_disabled_store_keys(self) -> frozenset[str]:
        """`SHOP_ATTRS_DISABLED_STORES` как множество ключей коннекторов (trim + lower)."""
        return frozenset(
            key.strip().lower() for key in self.shop_attrs_disabled_stores.split(",") if key.strip()
        )

    @property
    def shop_attrs_store_order(self) -> tuple[str, ...]:
        """`SHOP_ATTRS_STORE_PRIORITY` списком в заданном порядке (trim + lower, без повторов)."""
        out: list[str] = []
        for key in self.shop_attrs_store_priority.split(","):
            k = key.strip().lower()
            if k and k not in out:
                out.append(k)
        return tuple(out)

    @model_validator(mode="after")
    def _check_scroll_weight(self) -> Settings:
        """Нажатый крестик всегда весит больше любого пролистывания (владелец 20.10) — и порядок
        порогов скорости, иначе нормировка делит на ноль или переворачивается."""
        if self.shop_scroll_w_max >= self.shop_dismiss_w:
            raise ValueError("SHOP_SCROLL_W_MAX must be below SHOP_DISMISS_W")
        if self.shop_scroll_v_fast <= self.shop_scroll_v_slow:
            raise ValueError("SHOP_SCROLL_V_FAST must be above SHOP_SCROLL_V_SLOW")
        return self

    @model_validator(mode="after")
    def _normalize_apns_key(self) -> Settings:
        """`.p8` в переменной окружения почти всегда приезжает с ЭКРАНИРОВАННЫМИ переносами:
        Coolify/`docker run -e` не умеют многострочное значение, и человек вставляет ключ одной
        строкой с последовательностями «backslash n». `jwt.encode(..., ES256)` такую строку не
        принимает и падает на КАЖДОЙ отправке — молча, потому что доставка best-effort.

        Второй случай — перенос ПОТЕРЯН, а не экранирован: человек вставляет ключ «одной строкой»,
        и разделители исчезают совсем (owner 2026-08-31). Это тоже однозначно восстановимо: PEM —
        это заголовок, base64-тело и подвал, а перенос в base64 не несёт информации. Собираем
        обратно с переносом каждые 64 символа — ровно так, как его выдаёт Apple.

        Почему чиним, а не отвергаем: содержимое ключа при такой вставке НЕ портится, ломается
        только форматирование. Отказ здесь заставлял бы человека угадывать, что именно не так
        с ключом, который он скопировал целиком и правильно.

        Разворачиваем один раз здесь, а не в провайдере: провайдер должен получать готовый PEM,
        и прод-гард ниже проверяет уже нормализованное значение."""
        if "\\n" in self.push_apns_key_p8:
            self.push_apns_key_p8 = self.push_apns_key_p8.replace("\\n", "\n")
        self.push_apns_key_p8 = _rewrap_pem(self.push_apns_key_p8)
        return self

    @model_validator(mode="after")
    def _forbid_insecure_prod(self) -> Settings:
        if self.is_prod:
            if self.jwt_secret == _DEFAULT_JWT_SECRET:
                raise ValueError("JWT_SECRET must be set in production (not the dev default).")
            if len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be >= 32 chars in prod (openssl rand -hex 32).")
            if self.sms_dev_mode:
                raise ValueError("SMS_DEV_MODE must be false in production (it leaks auth codes).")
            # D-11: sigma без токена = тихо мёртвый вход; dev-провайдер в проде = коды не доходят
            # вообще (не дыра — код нигде не светится, — но регистрация не работает). Fail-loud.
            if self.sms_provider not in ("dev", "sigma"):
                raise ValueError("SMS_PROVIDER must be 'dev' or 'sigma'.")
            if self.sms_provider == "sigma" and not self.sigma_api_token:
                raise ValueError("SIGMA_API_TOKEN must be set when SMS_PROVIDER=sigma.")
            if self.sigma_primary_channel not in ("otpcall", "flashcall"):
                raise ValueError("SIGMA_PRIMARY_CHANNEL must be 'otpcall' or 'flashcall'.")
            if self.sms_provider == "dev":
                import warnings

                warnings.warn(
                    "SMS_PROVIDER is 'dev' in production — auth codes are NOT delivered to "
                    "users (D-11). Set SMS_PROVIDER=sigma + SIGMA_API_TOKEN to go live.",
                    stacklevel=2,
                )
            # D-05/D-37: if an egress proxy is configured it must be a real http(s) URL (the CONNECT
            # control channel). Prefer a WireGuard-peer address so the backend↔box leg is encrypted.
            if self.egress_proxy_url and not self.egress_proxy_url.startswith(
                ("http://", "https://")
            ):
                raise ValueError("EGRESS_PROXY_URL must start with http:// or https://.")
            # QS-M4: the OTP is the sole auth factor — never ship a <6-digit code to a live gateway.
            if self.sms_code_length < 4:
                raise ValueError("SMS_CODE_LENGTH must be >= 4 in prod (OTP is the sole factor).")
            # D-06: prod must use real Timeweb S3 (not memory, not the MinIO dev creds/buckets) and
            # a real public URL base — otherwise card photos silently vanish on restart / 404.
            if self.storage_backend != "s3":
                raise ValueError(
                    "STORAGE_BACKEND must be 's3' in production (Timeweb Object Storage)."
                )  # noqa: E501
            if self.s3_secret_key == "minioadmin" or self.s3_access_key == "minioadmin":  # noqa: S105
                raise ValueError(
                    "S3_ACCESS_KEY / S3_SECRET_KEY must be real Timeweb creds in prod."
                )  # noqa: E501
            if not self.s3_public_bucket or not self.s3_private_bucket:
                raise ValueError("S3_PUBLIC_BUCKET and S3_PRIVATE_BUCKET must be set in prod.")
            if not self.s3_public_url_base.startswith("https://"):
                raise ValueError("S3_PUBLIC_URL_BASE must be an https:// URL in prod.")
            # QS-L2: a wildcard Host allowlist in prod leaves Host-header spoofing open. Loud, not
            # fatal (some deploys terminate host-matching at the proxy) — set TRUSTED_HOSTS in prod.
            if self.trusted_hosts == ["*"]:
                import warnings

                warnings.warn(
                    "TRUSTED_HOSTS is ['*'] in production: set the real host allowlist "
                    "(TrustedHostMiddleware) to defend against Host-header spoofing (QS-L2).",
                    stacklevel=2,
                )
            # Security review 2026-08-19 (H-6): `ratelimit.client_ip()` docstring CLAIMED this
            # guard already existed here — it didn't. Prod runs uvicorn with
            # `--forwarded-allow-ips=*` (start-api.sh, за Traefik) — с выключенным
            # `trust_proxy_headers` `request.client.host` берёт ЛЕВЫЙ (клиентский) хоп XFF, и
            # каждое пер-IP окно (админ-пароль, OTP, refresh, свайпы) становится обнуляемым одним
            # заголовком. Loud, not fatal — как TRUSTED_HOSTS выше: живое значение в Coolify UI
            # неизвестно отсюда, а жёсткий raise рискует уронить загрузку прода вслепую.
            if not self.trust_proxy_headers:
                import warnings

                warnings.warn(
                    "TRUST_PROXY_HEADERS is False in production: every per-IP rate-limit window "
                    "(admin login, OTP request/verify, refresh) becomes spoofable via "
                    "X-Forwarded-For (H-6). Set it to true — prod runs behind Traefik/Coolify.",
                    stacklevel=2,
                )
            # Admin CRM shared password (D-49): if the panel is deployed, the credential must be
            # strong (it mints a moderator session). Empty = panel disabled, allowed.
            if self.admin_password and len(self.admin_password) < 16:
                raise ValueError(
                    "ADMIN_PASSWORD must be >= 16 chars in prod (or unset to disable)."
                )
            # D-139 (draft), R-40: пароль задан, а супер-админ — нет. Раньше это ловилось только
            # 403 `admin_misconfigured` на логине; с приглашёнными учётками симптом другой —
            # «супер-функции исчезли» (никто не проходит `get_superadmin`, R-39). Громко, не
            # фатально — прецедент крэш-лупа 02–09.08.
            if self.admin_password and self.admin_user_id <= 0:
                import warnings

                warnings.warn(
                    "ADMIN_PASSWORD is set but ADMIN_USER_ID is 0: nobody is super-admin — "
                    "invites/accounts management (D-139) is unreachable. Set ADMIN_USER_ID.",
                    stacklevel=2,
                )
            # D-87: две самые частые ошибки конфигурации WebAuthn проявляются в браузере как
            # немой SecurityError без внятного текста — ловим их здесь, на старте.
            #
            # ⚠️ Гард висит на `webauthn_required`, а НЕ на факте развёрнутой админки. Разница
            # не стилистическая: дефолты здесь dev'овые (localhost), и жёсткая проверка «есть
            # ADMIN_PASSWORD → требуй прод-домен» уронила бы бэк И ВОРКЕР на старте у любого,
            # кто выкатил новую версию, не добавив переменных. Такой крэш-луп мы уже проходили
            # на биллинге (02–09.08). Пока рубильник выключен, кривой RP ID никого не запирает:
            # он проявится видимой ошибкой в браузере при попытке завести ключ.
            if self.webauthn_required:
                if self.webauthn_rp_id in {"localhost", ""}:
                    raise ValueError(
                        "WEBAUTHN_RP_ID must be the real CRM domain in prod (not 'localhost')."
                    )
                bad = [o for o in self.webauthn_origins if not o.startswith("https://")]
                if bad:
                    raise ValueError(f"WEBAUTHN_ORIGINS must be https in prod: {bad}")
                # Ключ привязан к origin СТРАНИЦЫ; если ни один origin не лежит под rp_id,
                # регистрация не пройдёт ни разу, а выглядеть это будет как поломка браузера.
                if not any(
                    o.split("://", 1)[-1].split(":")[0] == self.webauthn_rp_id
                    or o.split("://", 1)[-1].split(":")[0].endswith("." + self.webauthn_rp_id)
                    for o in self.webauthn_origins
                ):
                    raise ValueError(
                        f"none of WEBAUTHN_ORIGINS {self.webauthn_origins} lives under "
                        f"WEBAUTHN_RP_ID '{self.webauthn_rp_id}'."
                    )
            # D-77: флаг без ключа — легальный путь (безопасный мерж до заведения Yandex Cloud),
            # но в проде он читается как «капча работает», хотя пропускает всё. Громко, не
            # фатально — базовый слой (honeypot/timing/IP-квоты) продолжает держать форму.
            if self.captcha_enabled and not self.smartcaptcha_server_key:
                import warnings

                warnings.warn(
                    "CAPTCHA_ENABLED=true but SMARTCAPTCHA_SERVER_KEY is empty: every token is "
                    "accepted without validation (D-77). Set the key or turn the flag off.",
                    stacklevel=2,
                )
            # D-182, security L-2: кука черновика анкеты без `Secure` в проде уезжает по http, а
            # она — единственный ключ к ответам и фото человека. Набор открыт — не взлетаем:
            # поднять флаг обратно дешевле, чем раздать куки открытым текстом. Набор закрыт —
            # только громко: публичные ручки отвечают 404 и куку не ставят, ронять из-за неё
            # бэк (а с ним вход и сделки) незачем — прецедент крэш-лупа биллинга 02–09.08.
            if not self.moodboard_cookie_secure:
                if self.moodboard_enabled:
                    raise ValueError(
                        "MOODBOARD_COOKIE_SECURE must be true in prod while MOODBOARD_ENABLED "
                        "is on: the draft cookie is the only key to answers and photos (D-182)."
                    )
                import warnings

                warnings.warn(
                    "MOODBOARD_COOKIE_SECURE=false in production: the moodboard draft cookie "
                    "would travel without Secure once MOODBOARD_ENABLED is on (D-182). Set it "
                    "to true.",
                    stacklevel=2,
                )
            # D-182, security L-5: открытый набор без капчи держится только на honeypot, тайминге
            # и квотах по подсети — а форма без авторизации и с заливкой фото. Громко, не фатально:
            # как у D-77 выше, базовый слой продолжает держать форму.
            if self.moodboard_enabled and not (
                self.captcha_enabled and self.smartcaptcha_server_key
            ):
                import warnings

                warnings.warn(
                    "MOODBOARD_ENABLED=true but the captcha is off (CAPTCHA_ENABLED=false or "
                    "SMARTCAPTCHA_SERVER_KEY empty): the public moodboard form runs on honeypot, "
                    "timing and per-subnet quotas only (D-182).",
                    stacklevel=2,
                )
            # P2.7 / legal-гейт §2.1: без своего секрета `ip_hash` кликов - голый sha256 от IPv4,
            # то есть перебирается за минуты, и вся конструкция «псевдонимизированный анонимный
            # поток» держится на слове. Громко, НЕ фатально, и это осознанно: ip_geo_secret выше
            # запирает домашний адрес человека, а здесь цена дефолта - обратимый хэш IP в таблице,
            # которая и так живёт 7 дней. Ронять контейнер (а с ним вход и сделки) ради строки
            # аналитики - худший размен, чем сутки со слабым хэшем; прецедент - крэш-луп биллинга
            # 02-09.08.
            if (
                self.acquisition_ip_hmac_secret == _DEFAULT_ACQ_IP_HMAC_SECRET
                or len(self.acquisition_ip_hmac_secret) < 32
            ):
                import warnings

                warnings.warn(
                    "ACQUISITION_IP_HMAC_SECRET is the dev default (or < 32 chars) in production: "
                    "acquisition_clicks.ip_hash stays brute-forceable over the 2^32 IPv4 space "
                    "(legal gate 2026-09-07 §2.1). Set it (openssl rand -hex 32) — note that "
                    "rotating it blinds the 72h click→registration match for one window.",
                    stacklevel=2,
                )
            # D-29: настоящий провайдер зрения без ключа или адреса — молча пустые ответы проверки
            # фото фигуры и авто-детекта. Фатально, как раньше у модерации вещей.
            no_creds = not self.neuro_api_key or not self.neuro_endpoint
            if self.neuro_provider != "stub" and no_creds:
                raise ValueError(
                    "NEURO_API_KEY and NEURO_ENDPOINT must be set in prod for a real vision "
                    "provider."
                )
            # D-67 prod-guard: авто-детект — тот же класс «молча выключенной фичи», что и neuro
            # выше. Дефолт `stub` (или anthropic без ключа) отдаёт ПУСТЫЕ поля с кодом 200, и
            # снаружи это читается как «детект работает, но странно» (owner-инцидент 2026-07-30:
            # сутки пустых ответов). Громко предупреждаем, но не роняем — это легальный switch.
            import warnings  # noqa: PLC0415 — локальный импорт, как в соседних прод-гвардах

            if self.vision_detect_provider != "anthropic":
                warnings.warn(
                    f"VISION_DETECT_PROVIDER='{self.vision_detect_provider}' in production: photo "
                    "auto-detect silently returns EMPTY fields (D-67). Set it to 'anthropic' to "
                    "enable, or leave it off deliberately.",
                    stacklevel=2,
                )
            elif not self.neuro_api_key:
                warnings.warn(
                    "VISION_DETECT_PROVIDER='anthropic' but NEURO_API_KEY is empty: auto-detect "
                    "falls back to the stub and returns EMPTY fields (D-67).",
                    stacklevel=2,
                )
            # Try-on prod-guards (B-13/D-37, mirrors the neuro checklist). A live foreign provider
            # needs creds + endpoint; no-train is mandatory for a sensitive-PD trans-border call.
            if self.tryon_provider != "disabled":
                if not self.tryon_api_key or not self.tryon_endpoint:
                    raise ValueError(
                        "TRYON_API_KEY and TRYON_ENDPOINT must be set in prod when "
                        "tryon_provider is enabled (B-13)."
                    )
                if not self.tryon_no_train:
                    raise ValueError(
                        "TRYON_NO_TRAIN must be true for the foreign try-on provider in prod "
                        "(no training on users' body photos, D-37)."
                    )
            # Billing prod-guards (D-55): включённая касса без кредов = платежи молча не
            # создаются; webhook без секрета = открытый эндпоинт. Fail-loud до буста.
            if self.billing_enabled:
                if not (self.yookassa_shop_id and self.yookassa_secret_key):
                    raise ValueError(
                        "YOOKASSA_SHOP_ID and YOOKASSA_SECRET_KEY must be set in prod "
                        "when BILLING_ENABLED=true (D-55)."
                    )
                if len(self.billing_webhook_path_secret) < 16:
                    raise ValueError(
                        "BILLING_WEBHOOK_PATH_SECRET must be set (>= 16 chars) in prod "
                        "when BILLING_ENABLED=true (openssl rand -hex 16)."
                    )
                if not self.billing_return_url.startswith("https://"):
                    raise ValueError("BILLING_RETURN_URL must be an https:// URL in prod.")
                for key, p in self.billing_products.items():
                    if p.get("credits", 0) <= 0 or p.get("price_rub", 0) <= 0:
                        raise ValueError(f"billing product {key} must have positive credits/price.")
            # Security review 2026-08-19 (M-4). У billing-секрета гард (>=16) есть с самого начала,
            # у телеграмных не было вовсе — при том что ЭТА пара секретов и есть вся защита ручки,
            # через которую идёт OTP-фолбэк: подделанный `contact`-апдейт = вход в чужой аккаунт.
            # Второй эффект короткого секрета — `_MIN_SECRET_LEN = 12` в logging_setup: значение
            # короче порога не редактируется в логах, то есть слабый секрет ещё и утекает.
            # Признак «бот включён» — наличие токена (отдельного флага нет; так же решает
            # tg_bot_service). Пустой токен = бота нет, секреты не нужны.
            if self.tg_bot_token:
                if len(self.tg_webhook_path_secret) < 16:
                    raise ValueError(
                        "TG_WEBHOOK_PATH_SECRET must be set (>= 16 chars) in prod when "
                        "TG_BOT_TOKEN is configured (openssl rand -hex 16)."
                    )
                if len(self.tg_webhook_header_secret) < 16:
                    raise ValueError(
                        "TG_WEBHOOK_HEADER_SECRET must be set (>= 16 chars) in prod when "
                        "TG_BOT_TOKEN is configured (openssl rand -hex 16)."
                    )
            # D-06: публичный и приватный бакеты обязаны РАЗЛИЧАТЬСЯ, а не просто быть непустыми
            # (security review 2026-08-19, M-6). Дев-дефолт ставит оба в `swap-dev`; если то же
            # значение уедет в прод, всё приватное (`wardrobe/`, `chat/`, `tryon/`, аватары) ляжет
            # в бакет с публичным чтением и станет доступным по прямой ссылке без подписи —
            # presigned-TTL превратится в украшение.
            if self.s3_public_bucket == self.s3_private_bucket:
                raise ValueError(
                    "S3_PUBLIC_BUCKET and S3_PRIVATE_BUCKET must differ in prod — private objects "
                    "would land in the public-read bucket."
                )
            # Push prod-guard (D-129). Старый гард ловил ТОЛЬКО "rustore"; значение "fcm"
            # проходило валидацию, поднималось и молча падало в noop — прод считал, что пуши
            # включены, а их не было. Теперь: неизвестное значение не стартует вовсе, а
            # "live" обязан иметь хотя бы один ПОЛНОСТЬЮ настроенный транспорт, и ни одного
            # настроенного наполовину (половина = тот же молчаливый noop, только незаметный).
            if self.push_provider not in ("noop", "live"):
                raise ValueError('PUSH_PROVIDER must be "noop" or "live".')
            if self.push_provider == "live":
                # Проверяется СОДЕРЖИМОЕ кред, а не факт непустой строки. Прежняя редакция
                # смотрела только на «переменная задана» — и обрезанный на первом переносе
                # строки сервис-аккаунт (обычное дело при вставке в textarea Coolify) проходил
                # старт, а потом падал на КАЖДОЙ отправке: `push_send:provider_error` в
                # аналитике, зелёный /health/deep, ноль уведомлений у людей.
                from app.services.push import (  # локальный импорт: config грузится первым
                    apns_credentials_error,
                    fcm_credentials_error,
                )

                fcm_error = fcm_credentials_error(self)
                apns_error = apns_credentials_error(self)
                if fcm_error is not None and fcm_error != "not configured":
                    raise ValueError(f"FCM credentials are unusable: {fcm_error}.")
                if apns_error is not None and apns_error != "not configured":
                    raise ValueError(f"APNs credentials are unusable: {apns_error}.")
                if fcm_error is not None and apns_error is not None:
                    raise ValueError(
                        "push_provider=live needs at least one fully configured transport "
                        "(FCM for Android and/or APNs for iOS)."
                    )
            if self.push_copy_mode not in ("data", "alert"):
                raise ValueError('PUSH_COPY_MODE must be "data" or "alert".')
            # Phone-pseudonymization needs a real HMAC salt (D-32) — without it the retention
            # worker can't honor the published Privacy Policy. Refuse to boot.
            if not self.phone_hash_salt:
                raise ValueError(
                    "PHONE_HASH_SALT must be set in production (retention pseudonymization, D-32)."
                )
        return self

    @model_validator(mode="after")
    def _analytics_keys_guard(self) -> Settings:
        """D-183 (security 12.10): ключи аналитики v2 в проде — не короче 32 символов, не равны
        друг другу и ни одному другому секрету. Слабый или чужой ключ хуже пустого: псевдоним
        человека и метка магазина становились бы обратимыми чужим секретом (или друг другом).

        Нарушение НЕ роняет старт: громкий error в лог, ключ обнуляется, привязка выключается
        (`analytics_actor_enabled` смотрит на оба). Прецедент — крэш-луп биллинга 02–09.08 и
        стартовый гард, который уронил бы контейнер: пустая аналитика дешевле лежащего входа.
        Значения ключей не печатаются нигде — только имена переменных.
        """
        if not self.is_prod:
            return self
        import logging  # локальный импорт: config грузится раньше настройки логов

        log = logging.getLogger("swap.startup")
        others = {
            value
            for name in type(self).model_fields
            if name not in _ANALYTICS_KEY_FIELDS
            and any(hint in name for hint in _SECRET_NAME_HINTS)
            and isinstance(value := getattr(self, name), str)
            and value
        }
        actor, subid = self.analytics_actor_key, self.subid_key
        for name, value in (("analytics_actor_key", actor), ("subid_key", subid)):
            if not value:
                continue
            problem: str | None = None
            if len(value) < _ANALYTICS_KEY_MIN_LEN:
                problem = f"shorter than {_ANALYTICS_KEY_MIN_LEN} chars"
            elif value in others:
                problem = "equals another secret of the service"
            elif actor == subid:
                problem = "ANALYTICS_ACTOR_KEY and SUBID_KEY are the same value"
            if problem is not None:
                msg = (
                    f"{name.upper()} rejected ({problem}): treated as unset, analytics actor "
                    "binding is OFF (D-183). Set a separate key: openssl rand -hex 32."
                )
                self._analytics_key_problems.append(msg)
                log.error(msg)
        # Обнуляем ПОСЛЕ цикла: иначе проверка «равны друг другу» у второго ключа видела бы уже
        # пустой первый и пропускала дубль.
        for msg in self._analytics_key_problems:
            if msg.startswith("ANALYTICS_ACTOR_KEY"):
                self.analytics_actor_key = ""
            elif msg.startswith("SUBID_KEY"):
                self.subid_key = ""
        return self

    @model_validator(mode="after")
    def _update_wall_guard(self) -> Settings:
        """SWAP 2.0, волна 0 (§1.3): формат стены обновления.

        Громко, но не фатально — как гард ключей аналитики выше: мусор в
        `APP_UPDATE_MIN_SUPPORTED` снимает стену, это дешевле контейнера, который не поднялся из-за
        одной опечатки в Coolify.
        """
        import logging  # локальный импорт: config грузится раньше настройки логов

        log = logging.getLogger("swap.startup")
        wall = self.app_update_min_supported.strip()
        if wall and not _SEMVER_RE.fullmatch(wall):
            msg = "APP_UPDATE_MIN_SUPPORTED rejected (expected X.Y.Z): update wall is OFF."
            self._update_wall_problems.append(msg)
            log.error(msg)
            wall = ""
        self.app_update_min_supported = wall
        return self

    @model_validator(mode="after")
    def _stylist_guard(self) -> Settings:
        """Волна 4 (1.7): Нить на проде без настоящего провайдера или без своего ключа HMAC не
        молчит пустыми ответами — гард пишет причину, `stylist_live` ложно, ответы идут
        `failed(unavailable)`. Не роняет старт (как гарды выше). Значения ключей не печатаются."""
        if not self.is_prod or not self.stylist_enabled:
            return self
        import logging  # локальный импорт: config грузится раньше настройки логов

        log = logging.getLogger("swap.startup")
        problem: str | None = None
        key = self.stylist_uid_hmac_key
        if self.stylist_provider != "anthropic":
            problem = "STYLIST_PROVIDER is not 'anthropic' in prod"
        elif not self.neuro_api_key:
            problem = "NEURO_API_KEY is empty"
        elif len(key) < _ANALYTICS_KEY_MIN_LEN:
            problem = (
                f"STYLIST_UID_HMAC_KEY is empty or shorter than {_ANALYTICS_KEY_MIN_LEN} chars"
            )
        elif key in {self.analytics_actor_key, self.subid_key, self.jwt_secret}:
            problem = "STYLIST_UID_HMAC_KEY equals another secret of the service"
        if problem is not None:
            msg = f"stylist unavailable ({problem}): Нить answers fail with 'unavailable'."
            self._stylist_problems.append(msg)
            log.error(msg)
        return self

    @model_validator(mode="after")
    def _mood_guard(self) -> Settings:
        """Волна 5 (3.1): коллаж включён, а рисовать нечем — сборка отвечает 503
        `mood_unavailable` (`make_provider` → None). Гард пишет причину на старте, не роняет его
        (как гарды выше). Заглушка на проде — тоже причина: склейка досок вместо коллажа."""
        if not self.is_prod or not self.mood_collage_enabled:
            return self
        import logging  # локальный импорт: config грузится раньше настройки логов

        problem: str | None = None
        kind = self.mood_image_provider
        if kind == "off":
            problem = "MOOD_IMAGE_PROVIDER is 'off'"
        elif kind == "stub":
            problem = "MOOD_IMAGE_PROVIDER is 'stub' in prod"
        elif kind == "higgsfield" and ":" not in self.higgsfield_credentials:
            problem = "HIGGSFIELD_CREDENTIALS is empty or not 'key-id:key-secret'"
        elif kind == "openai" and not self.openai_api_key:
            problem = "OPENAI_API_KEY is empty"
        if problem is not None:
            msg = f"mood collage unavailable ({problem}): builds fail with 'mood_unavailable'."
            self._mood_problems.append(msg)
            logging.getLogger("swap.startup").error(msg)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
