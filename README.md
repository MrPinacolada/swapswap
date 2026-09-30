# SWAP

Приложение для выбора одежды свайпом. Три ленты, в подаче всегда в этом порядке:

1. **SWAP Shop** — одежда из магазинов-партнёров (сеть Admitad, 9 коннекторов в
   `backend/app/shop/registry.py`). Свайп вправо кладёт товар в сохранённые, «В магазин» открывает
   сайт магазина по партнёрской ссылке. Корзины, оплаты и заказа внутри SWAP нет.
2. **SWAP Kids** — детское из магазинов (размещение `KIDS` или `BOTH`), а в Даром — чип «Детское».
3. **SWAP Даром** — вещи, которые люди отдают бесплатно. Забрать можно за **баллы активности**, а
   баллы зарабатываются отдачей. Баллы не деньги и за деньги не продаются.

Вокруг лент: **гардероб** (свои вещи, вещи из лент и товары магазинов, образы, образ дня по погоде)
и **примерка по фото** (fashn.ai). Примерка платная, пакетами через ЮKassa; на iOS кассы нет.

> Подача наружу — [docs/positioning.md](docs/positioning.md) (Shop-first с 2026-09-28).
> Метрики: у Shop — доля уходов в магазин от просмотров товара, у Даром — % вещей, нашедших хозяина
> за 72 часа. Текущие цифры — [docs/traction.md](docs/traction.md).

**Дистрибуция.** Google Play (`ru.swap.app`), App Store и TestFlight. APK для Android без
Google-сервисов — только запасной путь: кнопка на лендинге появляется, если задан `VITE_APK_URL`. Приложение принимает 31 город
(`backend/app/services/geo.py`), лента Даром строится по городу. Мужского ассортимента нет.

## Состав

| Часть | Стек | Каталог |
| --- | --- | --- |
| Backend API | Python 3.12 · FastAPI · SQLAlchemy 2.0 · Postgres 16 · Alembic | `backend/` |
| Фоновые задачи | ARQ · Valkey, две очереди (основная и медиа) | `backend/app/workers/` |
| Мобильное приложение | React Native · Expo · EAS Build / Update | `mobile/` |
| Лендинг | Vue 3 · Vite (главная Shop-first, `/darom`, оплата примерок) | `frontend-landing/` |
| Админ-CRM | Vue 3 · Vite (модерация, магазины, промокоды, аналитика, деньги) | `frontend-admin/` |
| Проверки перед выкаткой | preflight, сверка цен с офертой | `scripts/` |

Проекты независимы: общение только по HTTP и WebSocket, Pydantic-схемы бэка — источник правды
контракта, TS-типы клиентов зеркалят их вручную.

**Прод** развёрнут через Coolify на Timeweb, каждый сервис отдельным ресурсом из своего Dockerfile
(`backend/Dockerfile`, `backend/Dockerfile.worker`, лендинг, админка). `docker-compose.yml` в корне —
эталон, до сервера он не доезжает. Переменные окружения задаются в Coolify, у backend и worker
отдельно.

## Документация

- [docs/positioning.md](docs/positioning.md) — как SWAP подаётся наружу; главнее старых формулировок.
- [SWAP_project_spec.md](SWAP_project_spec.md) — исчерпывающее описание продукта по коду.
- [CLAUDE.md](CLAUDE.md) — архитектура, экономика баллов и правила процесса (HARD RULE #1–#5).
- [docs/architecture/README.md](docs/architecture/README.md) — карта архитектуры и углублённые доки.
- [docs/DECISIONS.md](docs/DECISIONS.md) — журнал решений D-01…D-167; решения Shop (D-0.x) — в
  [docs/research/shop-transition-2026-09-18/](docs/research/shop-transition-2026-09-18/00-roadmap.md).
- [docs/traction.md](docs/traction.md) — трекшн: люди, Shop, Даром, гардероб, деньги.
- [docs/operations/releasing.md](docs/operations/releasing.md) — выпуск OTA и нативных сборок.
- [SPRINTS.md](SPRINTS.md) — спринты 1–13 (история), [docs/TECHDEBT.md](docs/TECHDEBT.md) — техдолг.
- [PRODUCT.md](PRODUCT.md), [DESIGN.md](DESIGN.md) — продукт и дизайн-система для работы с UI.

## Быстрый старт (dev)

Каждый блок — от корня репозитория. Подробный разбор стенда владельца (brew-Postgres с ролью
`bob`, MinIO на 9100) — в [DEV-WALKTHROUGH.md](DEV-WALKTHROUGH.md).

```bash
# 1. Инфра: postgres, valkey, minio
cp .env.example .env
docker compose -f docker-compose.dev.yml up -d

# 2. Backend: миграции, сид категорий, API
cd backend && cp .env.example .env
uv sync
uv run alembic upgrade head && uv run python -m app.seed
uv run uvicorn app.main:app --reload

# 3. Воркер (читает обе очереди; голый `arq` читает только одну)
cd backend && uv run python -m app.workers.run

# 4. Mobile — нужен dev-client, Expo Go не подойдёт (нативные MapKit и AppMetrica)
cd mobile && npm ci && npx expo start

# 5. Лендинг
cd frontend-landing && pnpm install && pnpm dev

# 6. Админ-CRM (порт 5174)
cd frontend-admin && npm ci && npm run dev
```

Мобилке нужны `EXPO_PUBLIC_API_URL` и `EXPO_PUBLIC_DEV_TOKEN`; карты — `EXPO_PUBLIC_YANDEX_MAPKIT_KEY`,
гардероб — `EXPO_PUBLIC_WARDROBE_ENABLED`.

## Процесс разработки

Репозиторий работает по правилам из [CLAUDE.md](CLAUDE.md):

1. Новая фича — сначала профильный `voltagent-biz`-субагент (approve / revise).
2. Код — с профильным `engineering-skills:*`.
3. Дизайн — через плагин `impeccable`.
4. Любой OTA и любая правка бэка едут только после зелёного `./scripts/preflight.sh`.
5. Раз в неделю — полный прогон `tester` и `security-reviewer`.
