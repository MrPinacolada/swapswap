"""Central logging config (bug: «на бэке логи только инфо/логов нет»).

Nothing ever configured the ROOT logger — uvicorn/arq only configure THEIR OWN loggers, so every
app logger («swap.*», e.g. swap.moderation/swap.tryon) fell through to Python's default: WARNING+
via the last-resort stderr handler, and all `_log.info(...)` vanished. `setup_logging()` is called
from BOTH entrypoints (API `main.py` import + ARQ worker startup); `LOG_LEVEL` env tunes verbosity
(prod debugging: LOG_LEVEL=DEBUG + redeploy — no code change).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from urllib.parse import urlsplit

from app.core.config import get_settings
from app.services.mood import consts as mood_consts

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

# LOG_LEVEL двигает КОРНЕВОЙ логгер, поэтому на DEBUG в лог валились сторонние библиотеки:
# botocore расписывает каждую подпись SigV4, httpcore — побайтовый обмен, PIL — все EXIF-теги.
# За сутки это дало 16 МБ и упёрло дамп в кап 100k строк (owner, 2026-07-30). Пол уровня для
# шумных чужих логгеров: свои «swap.*» уходят в DEBUG, чужие остаются читаемыми.
_NOISE_FLOOR_WARNING = (
    "botocore",
    "boto3",
    "s3transfer",
    "urllib3",
    "httpcore",
    "PIL",
    "asyncio",
    "aiobotocore",
    # Склонятель имён: на DEBUG печатает по 4–6 строк на КАЖДОЕ склоняемое имя («выбрано
    # правило для 'Рина'…»). В проде это чужие имена в логе, который выдаётся наружу ручкой
    # дампа, — то есть не только шум, но и лишние ПД (найдено при разборе логов 2026-08-18).
    "pytrovich",
    # HTTP/2-стек под APNs (`push_client(http2=True)`): `hpack` на DEBUG печатает КАЖДЫЙ заголовок
    # каждого запроса, включая `:path=/3/device/<токен устройства>`. За 03–17.09 это 110k строк,
    # 55 % лога бэка, и 38 APNs-токенов в дампе, который отдаётся наружу (разбор 2026-09-17).
    "hpack",
    "h2",
)
# Эти на INFO полезны (одна строка на запрос: «HTTP Request: POST … 200»), но не в DEBUG.
_NOISE_FLOOR_INFO = ("httpx", "arq")
# Уровень не трогаем, но маскировать ОБЯЗАНЫ (security review 2026-08-19, M-1). У `uvicorn.access`
# СВОЙ хендлер и `propagate = False`, поэтому ни корневой фильтр, ни списки выше до него не
# дотягивались — а он пишет строку запроса целиком, вместе с путём. Секрет вебхука у нас живёт
# ИМЕННО в пути (`/billing/webhook/<secret>`, `/tg/webhook/<secret>`), так что оба уезжали в лог
# дословно, оттуда в Loki, а оттуда их выдаёт наружу `GET /admin/logs/dump`.
_REDACT_ONLY = ("uvicorn.access", "uvicorn.error", "uvicorn")

# Имена настроек, значения которых НИКОГДА не должны попасть в лог (подстрока в имени поля).
# `credentials` — ключ Higgsfield `key-id:key-secret` (security 22.10, M-7).
_SECRET_FIELD_HINTS = ("token", "secret", "password", "api_key", "_key", "credentials")
#: Хосты, где путь — сам доступ к файлу: открытая ссылка CloudFront Higgsfield на коллаж с её
#: лицом, S3 заливки референсов, любой файловый хост Higgsfield (security 22.10, M-3, N3). Хосты
#: нашего S3 — из настроек. API провайдеров (`_API_HOSTS`) пишутся с путём: по нему разбирают сбои.
_FILE_HOST_SUFFIXES = ("cloudfront.net", "amazonaws.com", "higgsfield.ai")
_API_HOSTS = frozenset({"api.higgsfield.ai"})
# Короткие значения не маскируем: "on"/"off"/дефолты дали бы ложные срабатывания по всему логу.
_MIN_SECRET_LEN = 12


class _RedactSecrets(logging.Filter):
    """Чужие логгеры не знают, что в URL лежит секрет.

    httpx на INFO печатает полный URL запроса, а Telegram Bot API кладёт токен прямо в путь:
    `https://api.telegram.org/bot<ТОКЕН>/sendMessage`. После D-55 бот — это касса (кнопки с
    ценами и ссылка на оплату), то есть токен в логах = возможность разослать привязанным
    пользователям «оплати» со своей ссылкой. Логи при этом выдаются наружу через
    `/admin/logs/dump` за общим паролем. Свои логгеры аккуратны — течёт именно чужой.

    Поэтому маскируем на выходе, а не полагаемся на дисциплину вызовов: фильтр подменяет любое
    секретное значение из настроек на `***`, вне зависимости от того, кто его напечатал.
    """

    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__()
        self._secrets = secrets

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        # Быстрый путь: фильтр висит на КАЖДОЙ строке лога, поэтому дальше форматирования и
        # одного прохода `in` по короткому списку секретов тут делать нельзя.
        message = record.getMessage()
        if not any(secret in message for secret in self._secrets):
            return True
        # Маскируем ПО МЕСТУ, сохраняя форму записи: `msg` остаётся шаблоном, `args` — кортежем
        # той же длины (или маппингом с теми же ключами). Схлопывать запись в готовую строку с
        # `record.args = ()`, как делалось раньше, нельзя: `AccessFormatter` uvicorn распаковывает
        # РОВНО пять аргументов (client_addr, method, full_path, http_version, status_code) и на
        # пустом кортеже падает с `ValueError: not enough values to unpack (expected 5, got 0)`.
        # Секрет же лежит именно в `full_path`, то есть внутри args, — значит схлопывание
        # срабатывало ровно на тех двух путях, которые важнее всего видеть в access-логе:
        # `POST /billing/webhook/*` (касса ЮKassa) и `POST /tg/webhook/*` (вход через бота).
        # Вместо строки доступа в поток уезжал 85-строчный «--- Logging error ---», а самого
        # запроса в access-логе не оставалось вообще — ни один фильтр и ни один график по нему
        # эти запросы не видел (55 раз на проде за 21.08–30.08.2026, аудит логов 2026-09-01).
        record.msg = self._mask(str(record.msg))
        args = record.args
        if isinstance(args, Mapping):
            # `%(name)s`-стиль: logging кладёт в args сам маппинг, а не кортеж.
            record.args = {key: self._mask_arg(value) for key, value in args.items()}
        elif args:
            record.args = tuple(self._mask_arg(value) for value in args)
        try:
            rendered: str | None = record.getMessage()
        except Exception:
            # Маскировка теоретически может сбить число `%`-подстановок (секрет с `%` внутри).
            # Молчим и уходим в схлопывание ниже: исключение отсюда прилетело бы в код, который
            # всего лишь позвал `logger.info(...)`.
            rendered = None
        # Последний рубеж. Секрет мог приехать не строкой, а внутри объекта (`%s` от dict'а или
        # модели) — такие аргументы мы не трогаем. Если он всё ещё виден в готовом сообщении или
        # запись перестала форматироваться — схлопываем, как делали раньше: потерянная строка
        # доступа дешевле утёкшего секрета.
        if rendered is None or any(secret in rendered for secret in self._secrets):
            record.msg = self._mask(message)
            record.args = ()
        return True

    def _mask(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def _mask_arg(self, value: object) -> object:
        """Не-строки отдаём как есть: в access-логе `status_code` — int, и `%d` на «***» упадёт."""
        return self._mask(value) if isinstance(value, str) else value


def _mask_query(query: str) -> str:
    """`a=1&b=2` → `a=*&b=*`; кусок без `=` (`?+7999…`) целиком → `*` (security L-6, 19.10)."""
    return "&".join(
        f"{part.partition('=')[0]}=*" if "=" in part else "*" for part in query.split("&")
    )


class _StripAccessQuery(logging.Filter):
    """HR5 2026-10-19 (data M-7): значения query-параметров из строки access-лога — вон.

    `uvicorn.access` пишет `full_path` целиком, а поиск CRM несёт телефон человека в `?q=`
    (`/admin/users?q=+7999…`, `/admin/notify-targets/candidates?q=…`). Оттуда он уезжал в Loki
    и наружу через `/admin/logs/dump`, рядом с IP. Имена параметров оставляем — по ним видно,
    какая ручка с какими фильтрами звалась; значения заменяются на `*`.

    Форма записи сохраняется: `AccessFormatter` распаковывает ровно пять аргументов
    (client_addr, method, full_path, http_version, status_code) — см. `_RedactSecrets`.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path, sep, query = args[2].partition("?")
            if sep:
                record.args = (
                    args[0],
                    args[1],
                    f"{path}?{_mask_query(query)}",
                    *args[3:],
                )
        return True


class _ScrubHttpxUrls(logging.Filter):
    """httpx на INFO пишет URL целиком: `HTTP Request: GET <url> "HTTP/1.1 200 OK"`. Ссылка на
    готовый коллаж у CDN провайдера открыта всем, у кого она есть, а подписанная ссылка на наш
    S3 (её фото для запасного OpenAI) несёт подпись в query. Лог уходит в Loki на 30 дней и
    наружу через `/admin/logs/dump` (security 22.10, M-3).

    Значения query — `*` у всех, имена остаются; у хостов-хранилищ путь — `/…`. Пути API (`/v1/
    messages`, `/requests/<id>/status`) не трогаем: по ним разбирают сбои.
    """

    def __init__(self, file_hosts: tuple[str, ...]) -> None:
        super().__init__()
        self._file_hosts = file_hosts

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not (isinstance(args, tuple) and len(args) >= 2 and "HTTP Request" in str(record.msg)):
            return True
        parts = urlsplit(str(args[1]))
        host = parts.hostname or ""
        path = parts.path
        if host not in _API_HOSTS and (
            host.endswith(_FILE_HOST_SUFFIXES) or host in self._file_hosts
        ):
            path = "/…"
        query = f"?{_mask_query(parts.query)}" if parts.query else ""
        record.args = (args[0], f"{parts.scheme}://{parts.netloc}{path}{query}", *args[2:])
        return True


def _storage_hosts() -> tuple[str, ...]:
    s = get_settings()
    hosts = {urlsplit(u).hostname for u in (s.s3_endpoint, s.s3_public_url_base) if u}
    return tuple(h for h in hosts if h)


def _known_secrets() -> tuple[str, ...]:
    """Значения секретных настроек — по имени поля, а не по списку: новый секрет в config.py
    попадает под маскировку сам, без правки этого файла."""
    values: set[str] = set()
    for name, value in get_settings().model_dump().items():
        if not isinstance(value, str) or len(value) < _MIN_SECRET_LEN:
            continue
        if any(hint in name.lower() for hint in _SECRET_FIELD_HINTS):
            values.add(value)
    return tuple(values)


def setup_logging() -> None:
    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    # Root gets a handler only if it has none (uvicorn's own loggers keep their handlers/format).
    logging.basicConfig(level=level, format=_FORMAT)
    logging.getLogger().setLevel(level)
    # Noise floor: SQLAlchemy engine echoes at INFO are too chatty even for DEBUG sessions.
    logging.getLogger("sqlalchemy.engine").setLevel(max(level, logging.WARNING))
    for name in _NOISE_FLOOR_WARNING:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
    for name in _NOISE_FLOOR_INFO:
        logging.getLogger(name).setLevel(max(level, logging.INFO))
    # Маскировка — и на корневых хендлерах (наш формат), и на самих шумных логгерах: у uvicorn
    # свои хендлеры, до них корневой фильтр не дотянется, а фильтр логгера срабатывает раньше
    # распространения записи.
    redact = _RedactSecrets(_known_secrets())
    for handler in logging.getLogger().handlers:
        handler.addFilter(redact)
    for name in (*_NOISE_FLOOR_INFO, *_NOISE_FLOOR_WARNING, *_REDACT_ONLY):
        logging.getLogger(name).addFilter(redact)
    logging.getLogger("uvicorn.access").addFilter(_StripAccessQuery())
    logging.getLogger("httpx").addFilter(_ScrubHttpxUrls(_storage_hosts()))
    _log_effective_providers()


def _log_effective_providers() -> None:
    """Одна строка на старте: какие kill-switch'и реально подняты. Фича, молча выключенная в
    проде, — повторяющийся класс инцидента (D-67 авто-детект сутки отдавал пустоту, потому что
    VISION_DETECT_PROVIDER остался дефолтным `stub`, а снаружи это выглядело как «определяет
    странно»). Секретов не печатаем — только имена провайдеров и флаги."""
    s = get_settings()
    logging.getLogger("swap.startup").info(
        "providers: neuro=%s vision_detect=%s tryon=%s sms=%s storage=%s | billing=%s tg_bot=%s",
        s.neuro_provider,
        s.vision_detect_provider,
        s.tryon_provider,
        s.sms_provider,
        s.storage_backend,
        "on" if s.billing_enabled else "off",
        "on" if s.tg_bot_token else "off",
    )
    _log_flags()
    _log_analytics_keys()


def _onoff(flag: bool) -> str:
    return "on" if flag else "off"


def _log_flags() -> None:
    """SWAP 2.0 (волна 0, §1.1): флаги лент и релиза одной строкой у backend И worker. Env этих
    двух процессов в Coolify задаётся раздельно и уже расходился (CLAUDE.md, «Деплой»): кроны
    сигналов спали в воркере при включённом флаге в API. Здесь расхождение видно сравнением двух
    строк, без захода в панель. Значения allowlist не печатаем — только размер."""
    s = get_settings()
    log = logging.getLogger("swap.startup")
    log.info(
        "flags: shop_feed=%s feed_signals=%s min_supported=%s",
        _onoff(s.shop_feed_enabled),
        _onoff(s.feed_signals_enabled),
        s.app_update_min_supported or "-",
    )
    for problem in s.update_wall_problems:
        log.error("flags: %s", problem)
    # SPEC-2, шаги 8 и 11: у одного worker выключатель бесплатных не действует (отказы ставит
    # API), а режим образа расходится с урезкой вещей в API (security 17.11, M-4).
    log.info(
        "fashn: free_enabled=%s look_mode=%s",
        _onoff(s.free_fashn_enabled),
        s.tryon_look_mode,
    )
    # Волна 4 (1.7): Нить — у backend И worker одной строкой; ключ — только отпечатком.
    log.info(
        "stylist: enabled=%s provider=%s live=%s fast=%s deep=%s uid_key=%s",
        _onoff(s.stylist_enabled),
        s.stylist_provider,
        _onoff(s.stylist_live),
        s.stylist_model_fast,
        s.stylist_model_deep,
        _key_fingerprint(s.stylist_uid_hmac_key),
    )
    for problem in s.stylist_problems:
        log.error("stylist: %s", problem)
    # Волна 5 (3.1): коллаж — у backend И worker одной строкой; ключ — только отпечатком, у
    # референсов владельца — число файлов (их нет — коллаж рисуется без примеров).
    log.info(
        "mood: collage=%s provider=%s model=%s key=%s refs=%d usd_day=%s",
        _onoff(s.mood_collage_enabled),
        s.mood_image_provider,
        {"higgsfield": mood_consts.MODEL, "openai": mood_consts.OPENAI_MODEL}.get(
            s.mood_image_provider, "-"
        ),
        _key_fingerprint(s.higgsfield_credentials),
        _mood_ref_count(),
        mood_consts.USD_PER_DAY,
    )
    for problem in s.mood_problems:
        log.error("mood: %s", problem)
    for problem in s.literal_problems:
        log.error("config: %s", problem)


def _mood_ref_count() -> int:
    from app.services.mood import REF_SUFFIXES, REFS_DIR

    try:
        return sum(1 for p in REFS_DIR.iterdir() if p.suffix.lower() in REF_SUFFIXES)
    except OSError:
        return 0


def _key_fingerprint(value: str) -> str:
    """Первые 8 hex sha256 ключа: по нему видно, ОДИН ли ключ у backend и worker (Coolify задаёт
    env по ресурсам отдельно) и сменился ли он, а сам ключ из 32 бит отпечатка не восстановить."""
    return hashlib.sha256(value.encode()).hexdigest()[:8] if value else "-"


def _log_analytics_keys() -> None:
    """D-183: ключи аналитики v2 — отпечатки и флаг привязки, строкой `swap.startup` у backend
    И worker. Разные отпечатки у двух процессов = строки одного человека с API и из воркера
    получат разные `actor_id` (или метка магазина разъедется с журналом) — ловится здесь, а не
    через месяц в отчёте. Ошибки прод-гарда ключей (`Settings._analytics_keys_guard`) повторяются
    тут уже в настроенный лог: при импорте настроек их видел только stderr."""
    from app.services.analytics import ACTOR_KV  # локально: logging_setup грузится первым

    s = get_settings()
    log = logging.getLogger("swap.startup")
    log.info(
        "analytics: actor_enabled=%s actor_key=%s actor_kv=%s subid_key=%s",
        "on" if s.analytics_actor_enabled else "off",
        _key_fingerprint(s.analytics_actor_key),
        ACTOR_KV,
        _key_fingerprint(s.subid_key),
    )
    for problem in s.analytics_key_problems:
        log.error("analytics: %s", problem)
