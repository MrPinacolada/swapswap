# Деплой бэка на Timeweb + Object Storage (D-06)

> **Сверено с кодом 2026-09-29.** Заменено: прод развёрнут Coolify по-ресурсно из Dockerfile,
> `docker-compose.yml` и корневой `.env` до сервера не доезжают. Шаги §2–§5 ниже описывают
> compose-вариант и годятся только как эталон состава и локальный стенд. Актуальны §1 (два
> бакета) и смысл env-блока §3, но не его полнота. Как устроено сейчас — «Что сейчас иначе».
>
> Компоновка: `docker-compose.yml` (корень) поднимает **postgres + valkey + migrate + backend(API) +
> worker(ARQ) + landing + admin**. Фото — **Timeweb Object Storage**, ДВА бакета (public для карточек,
> private для аватаров/try-on/чата). TLS терминирует edge-прокси (Caddy) перед бэком.

## Что сейчас иначе (сверка 2026-09-29)

1. **Путь деплоя — Coolify, каждый сервис отдельным ресурсом** (как минимум с 2026-07-15, инцидент
   OPS-MIGRATE в `docs/BUGFIXES.md`):
   - backend — `backend/Dockerfile`, CMD `start-api.sh`: `alembic upgrade head` → `python -m
     app.seed` → uvicorn с `--proxy-headers` (`backend/docker/start-api.sh`). Сервис `migrate`
     из compose на проде не существует; при откате образа, когда база впереди кода, старт не
     падает (D-142, там же);
   - worker — `backend/Dockerfile.worker`, CMD `python -m app.workers.run` (две очереди ARQ в
     одном процессе, D-142), а не `arq …`; команда живёт в Dockerfile, поле «Custom Start
     Command» в Coolify пустое;
   - landing и admin — свои `Dockerfile`, `VITE_*` заданы как Build Variables Coolify;
   - Postgres — отдельный ресурс Coolify со своими бэкапами ([backups.md](backups.md)), Valkey —
     отдельный контейнер со своим UUID (`ops/promtail.yml`);
   - логи — ресурс `logs` с Loki и Promtail ([monitoring.md](monitoring.md)); GeoDNS — отдельный
     compose-ресурс из `config/geodns/` ([foreign-edge.md](foreign-edge.md)).
2. **Env живут в UI Coolify, у backend и worker раздельно**, а не в `backend/.env` на сервере.
   Порядок выката и разъезд конфигов — [releasing.md](releasing.md), «Порядок выката» и
   «Переменные окружения не приезжают из репозитория».
3. **Список §3 неполон.** Источник правды — прод-гард `_forbid_insecure_prod` в
   `backend/app/core/config.py`. Сверх перечисленного он требует или предупреждает про
   `SMS_PROVIDER` / `SIGMA_API_TOKEN`, `NEURO_NO_TRAIN` и `TRYON_NO_TRAIN`, разные
   `S3_PUBLIC_BUCKET` и `S3_PRIVATE_BUCKET`, `TG_WEBHOOK_*` при заданном `TG_BOT_TOKEN`,
   `BILLING_*` и `YOOKASSA_*` при `BILLING_ENABLED`, `PUSH_*` при `PUSH_PROVIDER=live`,
   `WEBAUTHN_*` при `WEBAUTHN_REQUIRED`.
4. **`ENVIRONMENT`.** `is_prod` принимает `prod` и `production` (`core/config.py`), но чек `worker`
   в `/health/deep` краснеет только при `ENVIRONMENT=production` ровно
   (`backend/app/services/ops_service.py`, `_worker_ok`). С `prod`, как в §3, мёртвый воркер
   монитор не разбудит. Что стоит на проде, из репозитория не видно.
5. **TLS и домены.** TLS терминирует Traefik Coolify на ориджине, Caddy (§5) на проде нет. Домены:
   `swapswap.ru`, `api.`, `uploads.`, `admin.`; DNS обслуживает свой CoreDNS с гео-разводкой, для
   VPN-пользователей трафик идёт через KZ-релей ([foreign-edge.md](foreign-edge.md)).
6. **Админка есть в открытом DNS** (запись `admin` в обеих зонах `config/geodns/zones/`). Вход:
   общий пароль плюс passkey (D-87), именные учётки по инвайту (D-139). Правило §5 «не
   публиковать в открытый DNS» не выполняется; стоит ли перед ней basic-auth в Coolify, из
   репозитория не видно.
7. **Фото отдаются через `uploads.swapswap.ru`** с 2026-07-17 ([foreign-edge.md](foreign-edge.md),
   фаза 2): `S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<public-bucket>` и
   `S3_PRESIGNED_HOST_OVERRIDE=uploads.swapswap.ru`. Прямой `*.s3.twcstorage.ru` из §1 и §6 —
   исходная схема.
8. **Через KZ-туннель, кроме AI, ходит Telegram** (`TELEGRAM_VIA_PROXY`, дефолт `true`), пуши —
   напрямую (`PUSH_VIA_PROXY`, дефолт `false`); подробности — [egress-proxy.md](egress-proxy.md).
9. **Обновление прода** — пересборка ресурсов в Coolify в порядке из releasing.md (env → preflight
   → backend → worker тем же коммитом → OTA), а не `git pull && docker compose up -d --build`.

## 1. Object Storage — два бакета

Панель Timeweb → **Облачное хранилище (S3)** → создать **два** бакета:

| Бакет | Доступ | Что кладём | URL |
|---|---|---|---|
| `swap-public` (пример) | **Публичный** (bucket-level read) | `items/*`, `events/*` | прямой `https://swap-public.s3.twcstorage.ru/<key>` |
| `swap-private` | **Приватный** | `avatars/*`, `tryon/*`, `chat/*` | только presigned GET |

- Публичному бакету включи **публичное чтение** (в панели «Публичный доступ» / bucket policy) — иначе
  фото карточек будут отдавать 403.
- Один **S3-ключ (Access/Secret)** работает на оба бакета. Endpoint РФ: `https://s3.twcstorage.ru`.
- (Опц.) прикрепи CDN/кастом-домен к публичному бакету → тогда `S3_PUBLIC_URL_BASE=https://<домен>`.

## 2. Сервер (Timeweb Cloud VPS, Ubuntu 24.04)

```bash
ssh root@<SERVER_IP>
apt update && apt install -y docker.io docker-compose-plugin git
git clone <repo> /opt/swap && cd /opt/swap
```

## 3. Env

**Корневой `.env`** (инфра для compose):
```bash
cat > .env <<EOF
POSTGRES_USER=swap
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=swap
EOF
```

**`backend/.env`** (секреты приложения — из `backend/.env.example`, с боевыми значениями). Прод-гард
(`_forbid_insecure_prod`) НЕ даст бэку стартовать, если что-то из этого не выставлено правильно:
```bash
ENVIRONMENT=prod
DATABASE_URL=postgresql+asyncpg://swap:<POSTGRES_PASSWORD>@postgres:5432/swap   # host = имя сервиса
REDIS_URL=redis://valkey:6379/0
JWT_SECRET=<openssl rand -hex 32>                 # НЕ дефолт, ≥32
SMS_DEV_MODE=false                                # прод: реальный код не отдаём
SMS_CODE_LENGTH=6
TRUST_PROXY_HEADERS=true                          # QS-M1: читаем XFF от edge-прокси
TRUSTED_HOSTS=api.swap.<домен>                    # QS-L2 (через запятую если несколько)
CORS_ORIGINS=https://swap.<домен>,https://admin.swap.<домен>
ITEM_GEO_SECRET=<openssl rand -hex 32>            # B-55
PHONE_HASH_SALT=<openssl rand -hex 32>            # D-32
ACQUISITION_IP_HMAC_SECRET=<openssl rand -hex 32> # P2.7: хэш IP в acquisition_clicks; смена
                                                  # значения = 72ч без матчинга «клик → регистрация»
ADMIN_PASSWORD=<≥16 символов>                     # D-49 CRM; пусто = админка выключена
ADMIN_USER_ID=<id сид-модератора>
# Storage (шаг 1)
STORAGE_BACKEND=s3
S3_ENDPOINT=https://s3.twcstorage.ru
S3_ACCESS_KEY=<timeweb access>
S3_SECRET_KEY=<timeweb secret>
S3_PUBLIC_BUCKET=swap-public
S3_PRIVATE_BUCKET=swap-private
S3_PUBLIC_URL_BASE=https://swap-public.s3.twcstorage.ru
# Нейромодерация + примерка (через KZ egress-прокси — docs/operations/egress-proxy.md)
NEURO_PROVIDER=anthropic
NEURO_ENDPOINT=https://api.anthropic.com
NEURO_API_KEY=<...>
TRYON_PROVIDER=fashn
TRYON_ENDPOINT=https://api.fashn.ai
TRYON_API_KEY=<...>
EGRESS_PROXY_URL=http://10.8.0.1:3128
EOF
```

## 4. Запуск

```bash
docker compose up -d --build
# порядок: postgres(healthy) → migrate(alembic upgrade head + сид каталога, exit 0)
#          → backend + worker + landing + admin
docker compose ps                 # backend/worker/landing/admin = up, migrate = exited(0)
docker compose logs -f backend    # «Application startup complete» без ValueError прод-гарда
```

Порты слушают **только на 127.0.0.1** (`8000` backend · `8080` landing · `8081` admin) — наружу не
торчат, их отдаёт edge-прокси.

## 5. Edge-прокси (TLS) — Caddy

```caddy
# /etc/caddy/Caddyfile
api.swap.<домен>   { reverse_proxy 127.0.0.1:8000 }
swap.<домен>       { reverse_proxy 127.0.0.1:8080 }   # лендинг + раздача APK
# admin.swap.<домен> — ТОЛЬКО за VPN/basic-auth (D-50), не публиковать в открытый DNS
```
Caddy сам выпускает Let's Encrypt-серты. `TRUST_PROXY_HEADERS=true` уже включён → бэк видит реальный
IP клиента из `X-Forwarded-For` (rate-limit не схлопывается).

## 6. Проверка

```bash
curl -s https://api.swap.<домен>/health            # {"status":"ok"}
# смоук: залей вещь через приложение → фото карточки отдаётся ПРЯМЫМ public-URL:
#   GET /items/feed → photos[0] = https://swap-public.s3.twcstorage.ru/items/<uuid>.jpg  (200, без presign)
# аватар/try-on → presigned URL с s3.twcstorage.ru и ?X-Amz-… (короткий TTL)
```

## Эксплуатация

- **Миграции при апдейте:** `git pull && docker compose up -d --build` — сервис `migrate` прогонит
  `alembic upgrade head`, следом засидит каталог категорий, и только потом стартуют backend/worker.
- **Каталог категорий** приезжает сидом (`python -m app.seed`), а не миграцией: это справочные
  данные, живущие в коде (`category_service.CATEGORY_SEED`). Сид — идемпотентный upsert по `key`,
  гоняется на каждом деплое. **Удалений он не делает никогда** — ретирование ключа это отдельная
  миграция (см. D-56/D-71), там нужен перемап FK у уже опубликованных вещей.
  ⚠️ В **боевом** деплое (Coolify, из Dockerfile) миграции и сид гоняет `backend/docker/start-api.sh`
  — CMD образа, см. OPS-MIGRATE в `docs/BUGFIXES.md`. Здесь, в compose-варианте, за это отвечает
  сервис `migrate`: `backend` переопределяет CMD на голый uvicorn и `start-api.sh` не выполняет.
  Разово: `docker compose run --rm migrate python -m app.seed`.
- **Бэкапы:** см. [backups.md](backups.md) — там боевой путь (Coolify, по расписанию, в отдельный
  S3-бакет) и порядок восстановления. Команда `docker compose exec postgres pg_dump …`, стоявшая
  здесь раньше, к проду отношения не имеет: прод собирается Coolify по-ресурсно из Dockerfile, и
  `docker-compose.yml` из репозитория до сервера **не доезжает**. Важно: бэкап базы не содержит ни
  фото (S3), ни переменных окружения (только UI Coolify) — детали и последствия в backups.md §3.
- **152-ФЗ:** compute (VPS) + storage (Timeweb S3) + БД — всё в РФ, no trans-border, **кроме**
  сознательного egress к AI-провайдерам (D-05, через KZ) — там trans-border-обязательства на legal.
- **Публичность фото карточек** — это листинг-модель (как Avito): фото вещей (не людей),
  EXIF/GPS сняты, модерация режет селфи, ключи — непредсказуемый UUID. Аватары/тело/чат — в приватном
  бакете. Осознанное решение (D-06), помечено для legal-review при росте.
