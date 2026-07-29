# SWAP — мониторинг и логи (D-74)

> Аптайм — UptimeRobot → один эндпоинт `GET /health/deep`. Логи — Loki+Promtail в compose,
> дамп за период — `GET /admin/logs/dump` (скачивается файлом). Grafana не ставим (альфа).

## Аптайм: UptimeRobot

Один монитор на всё:

- **Тип:** HTTP(s) · **URL:** `https://api.swapswap.ru/health/deep` · интервал 5 мин.
- **200** = живы бэк, БД, Valkey, лендинг, админка. **503** = что-то лежит; в теле видно, что именно:
  `{"status":"degraded","checks":{"db":"ok","valkey":"ok","landing":"fail","admin":"ok"}}`
- Пробы лендинга/админки идут по внутренним DNS compose (`http://landing`, `http://admin`) —
  проверяют контейнеры. Хочется проверять и edge/TLS — поменяй `HEALTH_LANDING_URL` /
  `HEALTH_ADMIN_URL` в `backend/.env` на публичные URL.
- Результат кэшируется 20с (эндпоинт публичный — кэш гасит амплификацию проб).
- Алерты в UptimeRobot: email + (по желанию) их телеграм-интеграция.

## Логи: Loki + Promtail

- `promtail` читает stdout/stderr **всех** контейнеров compose через docker.sock (read-only)
  и шлёт в `loki` (метка `service` = имя compose-сервиса).
- `loki` хранит 30 дней (файловое хранилище, volume `loki-data`), наружу **не** торчит —
  только docker-сеть; единственная дверь — админ-роут бэка.
- Лицензия Loki/Promtail — AGPL-3.0: используем немодифицированными, по сети, не линкуемся —
  обязательств не создаёт (зафиксировано в D-74, license-уведомление).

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
