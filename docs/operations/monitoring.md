# SWAP — мониторинг и логи (D-74)

> Аптайм — UptimeRobot → один эндпоинт `GET /health/deep`. Логи — Loki+Promtail в compose,
> дамп за период — `GET /admin/logs/dump` (скачивается файлом). Grafana не ставим (альфа).

## Аптайм: UptimeRobot

Один монитор на всё (бесплатный тариф — одна ссылка):

- **Тип:** HTTP(s) · **URL:** `https://api.swapswap.ru/health/deep` · интервал 5 мин.
- **200** = живо всё. **503** = что-то лежит ИЛИ скоро ляжет; что именно — в теле:

```json
{"status":"degraded",
 "checks":{"db":"ok","valkey":"ok","landing":"ok","admin":"ok",
           "egress":"ok","neuro":"ok","tryon":"low","payments":"ok"},
 "balances":{"fashn_credits":25}}
```

| Чек | Что проверяет | Что значит «красный» |
| --- | --- | --- |
| `db` / `valkey` | `SELECT 1` / `PING` | приложение лежит |
| `landing` / `admin` | HTTP-ответ < 500 | сайт/CRM лежат |
| `egress` | CONNECT-туннель на KZ-прокси (GET на api.anthropic.com без ключа) | модерация и примерки мертвы, приложение снаружи «живое» |
| `neuro` | канарейка Anthropic в 1 токен | `no_credits` — кончились кредиты, `auth` — ключ отозван, `unreachable` — не достучались |
| `tryon` | `GET /v1/credits` у fashn | `low` — остаток ниже `HEALTH_FASHN_MIN_CREDITS`, пора пополнять |
| `payments` | платежи, зависшие в PENDING дольше 30 минут | `stuck:N` — деньги списаны, а примерки не начислены: вебхук не доехал И крон-сверка не справилась. Оферта п. 2.5 обещает зачисление за час, поэтому будит заранее. Смотреть логи `swap.billing`, при необходимости — `POST /admin/billing/adjust` |
| `tg_bot` | `getWebhookInfo` у Telegram | `not_set` — вебхук не зарегистрирован (бот молчит на всё), `mismatch` — зарегистрирован чужой URL (старый домен/секрет), **`no_callbacks`** — `allowed_updates` без `callback_query`: команды доходят, а кнопки пакетов молчат, `errors` — Telegram стучится и получает ошибку (моложе 15 мин), `backlog` — копится очередь (>20), `auth` — токен отозван |

- **`skip`** = проба неприменима в этой конфигурации (провайдер выключен, прокси не настроен) и
  монитор не роняет.
- **Про `low`:** порог срабатывает ЗАРАНЕЕ, пока есть запас хода — монитор один, и другого канала
  «скоро кончится» нет. Кредит fashn ≠ примерка: tryon-max/balanced = **2 кредита** за вызов,
  образ — до 3 вызовов (до 6 кредитов). Дефолт 100 кредитов ≈ 50 примерок.
- **Остаток Anthropic не показывается** — по обычному API-ключу его не отдают (admin-эндпоинты
  требуют `sk-ant-admin`, проверено 2026-07-29 → 401). Поэтому там канарейка: узнаем в момент,
  когда кредиты кончились, а не заранее. Хочется заранее — заводить admin-ключ отдельной задачей.
- Пробы лендинга/админки идут по внутренним DNS compose (`http://landing`, `http://admin`) —
  проверяют контейнеры. Хочется проверять и edge/TLS — поменяй `HEALTH_LANDING_URL` /
  `HEALTH_ADMIN_URL` в `backend/.env` на публичные URL.
- Кэш: инфра-пробы 20с, AI-пробы **300с** при успехе (они ходят наружу через KZ и жгут токены;
  эндпоинт публичный, так что кэш держит расход на уровне одной пробы за интервал монитора) и
  **30с при отказе** — иначе теряется и реальная длительность обрыва, и момент восстановления:
  монитор красный ровно 5 минут даже если бокс ожил через секунду.
- Таймаут AI-проб — **15с** (инфра-пробы 5с): они идут через KZ-туннель к зарубежным API, и на
  пяти секундах медленный ответ Anthropic давал ложную тревогу.
- На каждый прогон AI-проб пишется строка `health ai: egress=ok(320ms) neuro=ok(1180ms)
  tryon=ok(240ms)` (WARNING, если что-то не ok). Латентность отличает **мгновенный отказ**
  (`ConnectError`, порт не слушает / squid лёг) от **тишины** (`ConnectTimeout`, сеть или
  зависший бокс) и показывает деградацию до обрыва — это рабочий инструмент для разбора
  обрывов KZ-бокса.
- Алерты в UptimeRobot: email + (по желанию) их телеграм-интеграция.

### Telegram-бот: почему это вообще в health

`setWebhook` живёт ВНЕ кода (регистрируется руками один раз; автоматической регистрации в
lifespan нет, хотя спека D-55 PR-B2 её обещала). Ломается такое молча: апдейты просто перестают
приходить — ни ошибки, ни строчки в логе, потому что запросов к нам больше нет. А бот в альфе —
единственный канал уведомлений (D-10: пуши отложены) и половина кассы. Поэтому спрашиваем не
себя, а Telegram: `getWebhookInfo`.

**Инцидент 30.07.2026:** вебхук был зарегистрирован с `allowed_updates: ["message"]`. Команды
(`/start link_…`, `/balance`, `/buy`, `/stop`) работали, а любая inline-кнопка — нет: вся касса
бота построена на `callback_query` (`buy:*` → `tg_bot_service._route`), а Telegram его не
присылал. Снаружи бот выглядел живым. Лечение — перерегистрировать вебхук с нужным набором:

```bash
curl -sS "https://api.telegram.org/bot$TG_BOT_TOKEN/setWebhook" \
  -d "url=https://api.swapswap.ru/tg/webhook/$TG_WEBHOOK_PATH_SECRET" \
  -d "secret_token=$TG_WEBHOOK_HEADER_SECRET" \
  -d 'allowed_updates=["message","callback_query"]'
# проверить: curl -sS "https://api.telegram.org/bot$TG_BOT_TOKEN/getWebhookInfo"
```

`allowed_updates` можно и вовсе не передавать — дефолтный набор Telegram включает
`callback_query`; чек считает отсутствие поля нормой. Явный список безопаснее только если в нём
есть оба типа.

## Логи: Loki + Promtail

- `promtail` читает stdout/stderr **всех** контейнеров compose через docker.sock (read-only)
  и шлёт в `loki` (метка `service` = имя compose-сервиса).
- `loki` хранит 30 дней (файловое хранилище, volume `loki-data`), наружу **не** торчит —
  только docker-сеть; единственная дверь — админ-роут бэка.
- Лицензия Loki/Promtail — AGPL-3.0: используем немодифицированными, по сети, не линкуемся —
  обязательств не создаёт (зафиксировано в D-74, license-уведомление).

### Объём логов

Инцидент 2026-07-30: за сутки набежало **16 МБ / 100k строк**, и дамп упёрся в кап. Разбор:
40k строк писал сам Loki, 18k — DEBUG сторонних библиотек в бэкенде (botocore расписывает
каждую подпись SigV4, httpcore — побайтовый обмен, PIL — все EXIF-теги), 18k — панель Coolify.

Что сделано и что держать:

- **`LOG_LEVEL=INFO`** в env бэка — норма для прода. `LOG_LEVEL` двигает КОРНЕВОЙ логгер, поэтому
  DEBUG поднимает и чужие библиотеки.
- В `core/logging_setup.py` для шумных чужих логгеров стоит **пол уровня** (botocore/httpcore/PIL/
  urllib3 → не ниже WARNING, httpx/arq → не ниже INFO). Поэтому `LOG_LEVEL=DEBUG` для отладки
  «swap.*» теперь безопасен: свои логи подробные, чужие — нет. Регрессия закрыта тестом
  `tests/test_logging_setup.py`.
- Loki пишет свои логи на `log_level: warn` (`ops/loki.yml`) — раньше он давал половину объёма,
  и promtail собирал их обратно в него же.
- На старте бэк/воркер пишут одну строку `providers: neuro=… vision_detect=… tryon=… billing=…` —
  чтобы «фича молча выключена в проде» ловилась по логам за секунды, а не по жалобам.

### Дамп логов (скачать файлом)

`GET /admin/logs/dump?service=<svc>&frm=<ISO>&to=<ISO>` — за `ModeratorUser` (тот же JWT, что в CRM).

- `service`: `all` (дефолт) | `backend` | `worker` | `landing` | `admin` | `postgres` | `valkey`
- `frm`/`to`: ISO-8601 (`2026-07-27T12:00:00+03:00`); дефолт — последний час.
- Ответ — `text/plain` attachment `swap-logs_<svc>_<from>_<to>.txt`, строки `<iso> [service] <line>`.
- Кап 100 000 строк (обрезка помечается в хвосте файла) — сужай период/сервис.

```bash
# токен — из CRM (localStorage) или POST /admin/login
curl -H "Authorization: Bearer $TOK" \
  "https://api.swapswap.ru/admin/logs/dump?service=backend&frm=2026-07-27T10:00:00%2B03:00&to=2026-07-27T14:00:00%2B03:00" \
  -o swap-logs.txt
```

## Деплой

```bash
git pull
docker compose up -d loki promtail          # новые сервисы
docker compose up -d --build backend        # роуты /health/deep + /admin/logs/dump
curl -s https://api.swapswap.ru/health/deep # ожидаем {"status":"ok",...}
```

Опционально в `backend/.env`: `HEALTH_LANDING_URL`, `HEALTH_ADMIN_URL`, `LOKI_URL`
(дефолты — внутренние compose-имена, менять обычно не нужно).
