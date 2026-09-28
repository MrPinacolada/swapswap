# SWAP — исчерпывающее описание проекта (ground-truth spec)

> ⚠️ **Устарело по охвату (пометка 2026-09-28).** Документ собран 2026-07-20 и не знает эпика **SWAP Shop** (лента одежды из магазинов, Admitad, переход на сайт магазина, выкачен 2026-09-28): эпик в `docs/research/shop-transition-2026-09-18/`, решения D-0.x. Правило «чего нет в этом документе, нет в проекте» к Shop, гардеробу и примерке после 07-20 не применять. Подача продукта наружу: [docs/positioning.md](docs/positioning.md).
>
> **Назначение.** Это описание **реально реализованного** проекта SWAP по состоянию на 2026-07-20 — источник правды для ресёрча и анализа. Оно заменяет прежний укороченный ТЗ-черновик целиком.
>
> **Как этим пользоваться (важно для AI-ассистентов).** Каждое утверждение здесь сверено с исходным кодом четырёх кодбейсов (`backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/`). В скобках указаны файлы-источники — их можно открыть и проверить. **Если что-то в вашем представлении о проекте расходится с этим документом — верен документ** (он собран из кода), а представление, скорее всего, галлюцинация. Не додумывайте фич, эндпоинтов, полей и механик, которых здесь нет: если чего-то нет в этом документе, с большой вероятностью этого нет и в проекте. Числа, пороги и лимиты — точные, из кода/конфига; не заменяйте их «правдоподобными».
>
> **Метод сборки.** Документ пересобран из кода 2026-07-20: 16 тематических секций, каждая написана по реальным файлам и затем **независимо верифицирована** вторым проходом против тех же исходников (68 исправлений/выдумок вычищено на верификации). Типичные пойманные галлюцинации, которых в проекте НЕТ: 4-значный код подтверждения передачи (на деле — двухфазное подтверждение кнопками + спор), статус `FOR_REPAIR`, фото вещи в accept-шторке.
>
> **Ключевые реалии одной строкой** (детали — в секциях): гео сейчас — Казань; передача даром (дарение, ст. 572 ГК); баллы активности — не деньги и не платёж; свайп вправо = избранное без списания; сделку инициирует получатель, отдающая подтверждает (accept-gate); подтверждение передачи двухфазное; модерация — LIVE Claude vision; примерка — fashn.ai (лимит 10 на всю жизнь); лента ранжируется алгоритмом; раздача — APK с лендинга + магазины в процессе.

## Оглавление

1. [1. Концепция, аудитория, гео, дистрибуция](#1-концепция-аудитория-гео-дистрибуция)
2. [2. Технологический стек (по факту кода)](#2-технологический-стек-по-факту-кода)
3. [3. Экономика баллов активности](#3-экономика-баллов-активности)
4. [4. Механика: свайп → избранное → запрос → сделка → подтверждение → спор → рейтинг](#4-механика-свайп-избранное-запрос-сделка-подтверждение-спор-рейтинг)
5. [5. Нейромодерация вещей по фото](#5-нейромодерация-вещей-по-фото)
6. [6. Виртуальная примерка (try-on)](#6-виртуальная-примерка-try-on)
7. [7. Лента и алгоритм ранжирования](#7-лента-и-алгоритм-ранжирования)
8. [8. Безопасность и доверие: блокировки, жалобы, консент](#8-безопасность-и-доверие-блокировки-жалобы-консент)
9. [9. Офлайн-события (анонсы свопов)](#9-офлайн-события-анонсы-свопов)
10. [10. Полная модель данных](#10-полная-модель-данных)
11. [11. Мобильное приложение: экраны, навигация, стор, компоненты](#11-мобильное-приложение-экраны-навигация-стор-компоненты)
12. [12. Админ-панель (CRM)](#12-админ-панель-crm)
13. [13. Лендинг и раздача, foreign-edge](#13-лендинг-и-раздача-foreign-edge)
14. [14. Полный справочник API](#14-полный-справочник-api)
15. [15. Аутентификация и онбординг](#15-аутентификация-и-онбординг)
16. [16. Процесс, инфраструктура, roadmap, решения, метрики](#16-процесс-инфраструктура-roadmap-решения-метрики)

---

## 1. Концепция, аудитория, гео, дистрибуция

### 1.1. Что за продукт

SWAP — мобильное приложение для **отдачи ненужных вещей даром** через **свайп-ленту карточек** (механика, привычная по Tinder/дейтингу): пользователь загружает вещь → другие свайпают карточки → забирают понравившееся, передача — самовывозом из рук в руки в пределах района (`SWAP_project_spec.md` §1, §7; `CLAUDE.md`). Слоган-eyebrow на лендинге — «Тиндер для одежды» (`frontend-landing/src/components/HeroSection.vue`).

**Категорийный скоуп сужен до гардероба.** Несмотря на исходную формулировку ТЗ «расхламление гардероба и быта» (`SWAP_project_spec.md` §1), действующее решение D-02 ограничивает продукт **только одеждой/гардеробом** (одежда, обувь, аксессуары, сумки, детская одежда) — прямо оговорено «НЕ быт, НЕ техника, НЕ книги, НЕ посуда» (`docs/DECISIONS.md` D-02). Каталог — **10 тайп-групп** (`CATEGORY_GROUPS`: TOPS, BOTTOMS, DRESSES, OUTERWEAR, FOOTWEAR, BAGS, ACCESSORIES, UNDERWEAR_HOME, SWIMWEAR, KIDS) и **~40 атомарных категорий** (`_ATOMICS`, `backend/app/services/category_service.py`, D-44). База в баллах — ×3-шкала, но варьируется ВНУТРИ группы по атому (напр. `FOOTWEAR_SNEAKERS`=9 против `FOOTWEAR_HOME`=3; `BAGS_BAGS`=9 против `BAGS_CLUTCHES`=6; `OUTERWEAR_JACKETS`=12 против `OUTERWEAR_VESTS`=9) — полная разбивка в §3.5. (Ключей `TOPS_BOTTOMS`/`KIDSWEAR` в коде нет — это устаревшая до-D-44 таксономия.) В MVP активен только тип `GIVEAWAY` (дарение); `BARTER`/`SALE` зарезервированы на будущие этапы (`SWAP_project_spec.md` §8, §10).

**Главная метрика MVP — ликвидность:** % вещей, нашедших нового хозяина за 72 часа (`SWAP_project_spec.md` §1, §11; `CLAUDE.md`).

### 1.2. Механика сделки (в двух абзацах)

Механика переработана пивотом «Избранное + Accept-gate» (`SWAP_project_spec.md` шапка, §5; авторитетный источник машины сделки — `docs/architecture/deal-flow.md`; решения D-18…D-23). **Свайп вправо = добавление в приватное «Избранное» (`Favorite`), БЕЗ холда баллов** — вещь остаётся в ленте у всех (D-18). Сделку инициирует **получатель**, нажимая «Хочу забрать» → создаётся запрос (`Deal` в статусе `requested`), вещь уходит из ленты (`pending_acceptance`), first-come — один живой запрос на вещь (`SWAP_project_spec.md` §5.2; D-18). Отдающая видит мини-профиль запросившего (рейтинг надёжности, число сделок, bio) и **принимает или отклоняет** запрос (accept-gate). Только на «Принять» ставится HOLD баллов получателя, вещь → `reserved`, `Deal` → `agreed`, открывается чат; отказ/таймаут окна (~6ч) возвращает вещь в ленту без штрафа (`SWAP_project_spec.md` §5.2; D-18, D-22).

Закрытие — **двухфазное подтверждение кнопками, НЕ 4-значным кодом**: отдающая жмёт «Я отдала» (`agreed → giver_confirmed`), затем получателю открывается «Я забрала» (`giver_confirmed → completed`); расчёт (`CREDIT` отдающей) — в статусе `completed` (`SWAP_project_spec.md` §5.2, §8; D-19). Экономика: стартовый бонус — **9 баллов** один раз на номер (D-01); цена вещи не назначается пользователем, а считается как `round(base_price_points[категория] × condition_factor[состояние])` (round-half-up без нижнего порога; минимальная реальная цена по сиду = 2, при base 3 × FAIR 0.8 — `backend/app/services/pricing.py`) (D-02). Есть предохранители: авто-зачёт/авто-отмена по таймаутам 72ч (D-20), кнопка «проблема» → спор `disputed` → ручная модерация (D-21), матрица штрафов рейтинга при срыве (D-22). *(Примечание: копия лендинга в `frontend-landing/src/components/StepsSection.vue` показывает «30 баллов на старте» — это в самом файле помечено комментарием как противоречие D-01; авторитетное значение бонуса — 9.)*

### 1.3. Модель дарения и статус баллов

Юридическая модель — **дарение между физлицами (ст. 572 ГК РФ)**: передача вещи даром (`CLAUDE.md`; D-14). Баллы — внутренняя, **непередаваемая, невыводимая, непокупаемая** метрика активности с нулевой денежной стоимостью, зафиксированная в ToS дословно; в UI — «баллы активности», никогда «кошелёк/счёт/деньги/монеты/токены» (D-14). Требуется age-gate 18+ и пакет из 4 юр-документов (Политика конфиденциальности, Пользовательское соглашение, Правила сообщества, Согласие на обработку ПД); их тексты лежат в `backend/app/legal/` — файлы `tos.md`, `privacy.md`, `community-rules.md`, `pd-consent.md` (D-14). До первой prod-регистрации предусмотрен Роскомнадзор ст.22-filing (D-14; `SPRINTS.md`).

### 1.4. Аудитория

**Преимущественно женская**, задача — расхламление гардероба (`SWAP_project_spec.md` §1; `CLAUDE.md`; целевой ориентир доли женской аудитории ≥ 60% — `SWAP_project_spec.md` §11). Сид-план тестеров описан как «женщины 25–45, локальные», 20–30 человек early-access (`SPRINTS.md` Sprint 8).

### 1.5. Гео

| Параметр | Реальное состояние | Источник |
| --- | --- | --- |
| Активный запуск | **Только Казань**, по районам (Москва/СПб убраны owner'ом 2026-07-19) | `frontend-landing/src/components/FaqSection.vue` (комментарий + ответ «Сейчас — Казань, по районам»); `frontend-landing/index.html` (meta «в Казани», «Пока в Казани»); также плашки `CtaSection.vue` / `SiteFooter.vue` |
| Гео обязателен | Приложение требует доступ к геолокации; лента и раздача строятся по гео | D-03 |
| Гранулярность (alpha) | **City-level** лента: GPS-точка резолвится в ближайший поддерживаемый город | `backend/app/services/geo.py` (`resolve_city`); B-46 |
| District-кольца | Гиперлокальный neighbor-ring — целевая форма D-03, на alpha **дремлет** (city-level) | `backend/app/services/geo.py` (`_ADJACENCY`, комментарий «District rings — DORMANT at alpha») |
| Fallback без геолокации | Ручной выбор города из списка топ-30 РФ | D-17; `geo.py` `SUPPORTED_CITIES` / `CITY_CENTERS` |

**Важный нюанс для точности:** позиционирование запуска — только Казань, но гео-подсистема технически содержит список из **ровно 30 городов РФ** с центроидами (`geo.py` `CITY_CENTERS`; зеркало на мобиле — `mobile/src/lib/cityCenters.ts`; включает Москву, Санкт-Петербург, Новосибирск, Екатеринбург, Казань, Нижний Новгород и др.). Это набор для ручного fallback-пикера (D-17) и nearest-city-резолва по GPS (B-46, порог совпадения 120 км), а **не** признак активного запуска в 30 городах. Логистика передачи в MVP — только самовывоз / из рук в руки в пределах района (`SWAP_project_spec.md` §7).

### 1.6. Дистрибуция и статус сторов

Основной канал на этапе проверки гипотезы — **раздача APK с лендинга** (секция загрузки + инструкция установки: `frontend-landing/src/pages/HomePage.vue`, компоненты `InstallSection.vue` / `InstallSteps.vue`). Параметры APK на лендинге: **бесплатно, Android, ~60 МБ** (`HeroSection.vue`).

Статус публикации в сторах (план `SWAP_project_spec.md` §3: «После валидации — публикация в RuStore / Google Play / App Store»):

| Стор | Статус | Источник |
| --- | --- | --- |
| APK с лендинга | **Живой канал** (текущий способ дистрибуции) | `SWAP_project_spec.md` §3; лендинг `InstallSection.vue` |
| Google Play | **Не опубликован, в подготовке.** Чек-лист блокеров B1–B4: нет аккаунта Play Console (B1); closed testing 12 тестеров × 14 дней подряд (B2); переподпись через существующий keystore по схеме «Use existing key» (B3); адресуемые страницы политики и удаления аккаунта для Console (B4). Keystore уже пригоден как App Signing Key | `docs/research/google-play-readiness-2026-07.md` (раздел «БЛОКЕРЫ») |
| RuStore | **Не опубликован, но активно ресёрчится:** бесплатно, ~1–1.5 недели end-to-end, продукт «почти готов» — остаются демо-доступ для модераторов + материалы карточки. Отдельно RuStore — целевой канал push (RuStore Push SDK primary; доставка push реализована в Sprint 8) | `docs/research/rustore-2026-07.md`; D-10; D-30 |
| App Store / iOS | **Будущее** (продукт — «Android, далее iOS»); в коде и readiness-аудитах — только Android | `SWAP_project_spec.md` §1, §3 |

Лендинг уже имеет роутер с адресуемыми страницами `/legal/:slug` и `/delete-account` (`frontend-landing/src/router.ts`; `LegalPage.vue`, `DeleteAccountPage.vue`) — то, что требует блокер B4 (в исходном readiness-доке фигурирует как `/privacy` + `/delete-account`). Обновления вне сторов предусмотрены: OTA для JS-логики (self-host Expo Updates на РФ-облаке) + in-app баннер «доступна новая версия APK» (`SWAP_project_spec.md` §3; D-16). Keystore для подписи APK хранится как секрет, вне git (D-16; `CLAUDE.md`).

### 1.7. Состав: четыре независимых кодбейса

Продукт — **4 независимых проекта без общего shared-package** (общение только по HTTP + WebSocket, TS-типы на клиентах вручную зеркалят Pydantic-схемы бэка; `CLAUDE.md`). Все четыре каталога присутствуют в репозитории (`/Users/bob/work/swapswap`):

| Кодбейс | Что это | Стек (по `CLAUDE.md`) |
| --- | --- | --- |
| `backend/` | FastAPI-бэкенд (источник правды контракта) | Python 3.12 + FastAPI (async), SQLAlchemy 2.0 + asyncpg, PostgreSQL 16, Alembic, ARQ + Valkey 8, WebSocket |
| `mobile/` | Мобильное приложение (главный продукт), раздача APK + будущие сторы | React Native + Expo, сборка APK через EAS Build, OTA через Expo Updates |
| `frontend-landing/` | Рекламный лендинг: оффер + раздача APK + юр-страницы | Vue 3 SPA (Vite) |
| `frontend-admin/` | Внутренняя CRM: публикация офлайн-эвентов + модерация вещей/сделок, вход по shared-password | Vue 3 SPA (Vite); D-49 / D-50 |

`mobile/` не входит в docker-compose (собирается через EAS Build); остальные разворачиваются в Docker на РФ-облаке Timeweb (`CLAUDE.md`; D-06). Хранилище фото — Timeweb Cloud Storage (S3-совместимое, РФ-резидент), minio в dev (D-06).

**Статус спринтов** (`SPRINTS.md`): Sprint 1–8 закрыты, оба обязательных sign-off'а получены — MVP feature-complete по коду (`SPRINTS.md` таблица «Sprint статусы» + Sprint 8 итог). Post-MVP: Sprint 9 (delight + публичный профиль), Sprint 10 (офлайн-анонсы `Event` + Admin CRM), Sprint 11 (алгоритм ленты `feed_ranking`) — закрыты; Sprint 12 (гардероб: свои луки + удаление фона + примерка) — на стадии спеки, код on-hold (`SPRINTS.md` Sprint 12; `docs/architecture/wardrobe.md`; D-66).

## 2. Технологический стек (по факту кода)

> Источник — манифесты зависимостей и конфиг каждого кодбейса. Версии приведены как объявленные в `pyproject.toml` / `package.json` (нижние границы для backend, точные/caret-диапазоны для JS-проектов). Продукт — **4 независимых кодбейса без общего пакета** (`backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/`); TS-типы клиентов вручную зеркалят Pydantic-контракт бэка (CLAUDE.md).

### 2.1. Backend — FastAPI (`backend/pyproject.toml`)

Python **3.12** (`requires-python = ">=3.12"`). Менеджер зависимостей — **uv** (`backend/uv.lock` закоммичен, ~260 КБ; `backend/Dockerfile` собирает через `uv sync --no-dev --no-install-project`). Build-backend — hatchling.

| Назначение | Пакет (объявленная граница) |
| --- | --- |
| Web-фреймворк | `fastapi>=0.115` |
| ASGI-сервер | `uvicorn[standard]>=0.32` |
| ORM (async) | `sqlalchemy[asyncio]>=2.0.36` |
| Драйвер Postgres (async) | `asyncpg>=0.30` |
| Миграции | `alembic>=1.14` |
| Валидация / контракт | `pydantic>=2.10` |
| Настройки (env) | `pydantic-settings>=2.6` |
| JWT | `pyjwt>=2.10` |
| Клиент Valkey/Redis | `redis>=5.2` (redis-py; используется как клиент к Valkey) |
| Очередь задач | `arq>=0.26` |
| Multipart (аплоад фото) | `python-multipart>=0.0.12` |
| HTTP-клиент (внешние LLM/провайдеры) | `httpx>=0.28` |
| Обработка изображений (resize/EXIF-strip) | `pillow>=11.0` |
| S3-клиент | `boto3>=1.35` |
| Склонение русских имён | `pytrovich>=0.2.0` (используется в `backend/app/services/declension.py`) |
| BlurHash-плейсхолдеры фото | `blurhash>=1.1.5` |

Dev-инструменты (`[dependency-groups].dev`): `ruff>=0.8`, `mypy>=1.13` (strict + pydantic-plugin), `pytest>=8.3`, `pytest-asyncio>=0.24` (`asyncio_mode = "auto"`), `asgi-lifespan>=2.1`, `fakeredis>=2.26`. Ruff-правила: `E, F, I, B, UP, ASYNC, S` (bandit-security), line-length 100 (`backend/pyproject.toml`).

**Прод-guard конфига** (`backend/app/core/config.py`, `_forbid_insecure_prod`): при `environment=prod` приложение отказывается стартовать с dev-дефолтами JWT/SMS/S3/geo-secret/phone-hash-salt и требует реальные секреты — это встроенный контроль, не отдельный сервис.

### 2.2. Хранилища и брокер

- **PostgreSQL 16** — `postgres:16-alpine` (`docker-compose.yml`, `docker-compose.dev.yml`). DSN — `postgresql+asyncpg://…` (`config.py: database_url`), т.е. async-драйвер asyncpg.
- **Valkey 8** — `valkey/valkey:8-alpine` (**BSD-3, сознательно НЕ Redis 8+/SSPL, D-16**; комментарий прямо в обоих compose-файлах). Один инстанс закрывает три роли: брокер ARQ, sliding-window rate-limit свайпов, эфемерные ключи (`config.py: redis_url = redis://…`). В проде запущен с `--appendonly yes` (очередь переживает рестарт), в dev — с `--save "" --appendonly no` (без персиста).
- **Object Storage (S3-совместимое).** Абстракция через boto3, переключатель `storage_backend` = `memory` (дефолт/тесты) · `s3` (`config.py`). Прод — **Timeweb Cloud Storage** (API-хост `s3.twcstorage.ru`, D-06), dev — **MinIO** (`minio/minio` в `docker-compose.dev.yml`). Реализована модель **двух бакетов** (`config.py`, комментарии): публичный (`items/`, `events/` — прямой URL) и приватный (аватары / примерка / чат — presigned GET с TTL `presigned_url_ttl_sec=3600`; роутинг по префиксу ключа, private-by-default). Прод-guard запрещает `memory` и MinIO-креды при `environment=prod`. Фаза 2 гео-приватности — подмена хоста в presigned-ссылках приватного бакета (`s3_presigned_host_override`, D-64).

### 2.3. Фоновые задачи — ARQ (`backend/app/workers/`)

Один воркер, тот же Docker-образ, что и API (команда `arq app.workers.worker.WorkerSettings`; `docker-compose.yml`). `WorkerSettings` (`workers/worker.py`) регистрирует:

- **Функции (по требованию):** `moderate_item`, `remoderate_item`.
- **Cron-джобы:** таймауты сделок (`run_deal_timeouts`), sweep событий (`run_event_sweep`), пересчёт `feed_score` (`recompute_feed_scores`) — каждые 5 минут; retention (`run_retention`, 03:00 UTC), heal feed-counters (`heal_feed_counters_cron`, 03:15), offer-handoff (`offer_handoff_cron`, 03:30) — ночные; sweep «зависших» PENDING (`sweep_stuck_pending`) — в :00 и :30.

Файлы воркеров: `moderation.py`, `deal_timeout.py`, `events_expiry.py`, `feed_ranking.py`, `retention.py`, `enqueue.py` (+ `worker.py`). Отдельного push-воркера в `workers/` **нет**.

### 2.4. Внешние сервисы (что реально подключено vs зарезервировано)

Каждый внешний провайдер спрятан за интерфейсом + kill-switch env-переменной; дефолт в `config.py` — безопасный (stub/off), «боевой» провайдер включается через `.env`.

**Нейромодерация** (`backend/app/services/moderation.py`). Интерфейс `ModerationProvider` (Protocol, строка 183) с тремя реализациями: `StubModerationProvider` (196), `GeminiModerationProvider` (669), `AnthropicModerationProvider` (779); выбор — по `settings.neuro_provider` (фабрика, строки 872–903), с fallback на stub при мисконфиге.
- Дефолт в `config.py`: `neuro_provider="stub"` (auto-approve; для тестов и как revert-цель). Дефолтные `neuro_endpoint`/`neuro_model_id` указывают на Gemini (`generativelanguage.googleapis.com`, `gemini-flash-lite-latest`).
- **Alpha — реально включён Anthropic Claude vision** через env-override `NEURO_PROVIDER=anthropic`: при оставленных Gemini-дефолтах эндпоинт авто-резолвится в `https://api.anthropic.com`, модель — в `claude-sonnet-5` (`moderation.py` строки 875–890; комментарий в `config.py` строки 119–124). Это FOREIGN/trans-border вызов; EXIF/GPS снимается до отправки; `neuro_no_train=true` обязателен прод-guard'ом.
- Пороги уверенности и осевые ручки — в `config.py` (`moderation_confidence_threshold=0.80`, `moderation_count_confidence_threshold=0.70`, `moderation_no_match_confidence_threshold=0.70`, kill-switch'и осей и др.). Кап resubmits `item_max_resubmits=3`, дневной кап загрузок `items_max_uploads_per_day=30`.

**Виртуальная примерка** (`backend/app/services/tryon.py`). Интерфейс `TryOnProvider` (Protocol, строка 86): `StubTryOnProvider` (92) + `FashnTryOnProvider` (102). Kill-switch `tryon_provider` = `disabled` (дефолт) · `fashn`. Провайдер — **fashn.ai** (`api.fashn.ai`, submit + poll), модель `tryon-max`, режим `balanced`, разрешение `1k` (`config.py` строки 170–187). Лимит — **10 бесплатных примерок на юзера lifetime** (`tryon_free_lifetime=10`, D-57; счётчик `users.tryon_used`, живёт в БД). FOREIGN/trans-border; фото тела хранится RF-first, EXIF-strip, delete-after-fetch; `tryon_no_train=true`.

**SMS-аутентификация** (`backend/app/services/sms_service.py`). Интерфейс `SmsProvider` (Protocol, строка 43): `DevSmsProvider` (47) + `SigmaSmsProvider` (59).
- Дефолт: `sms_dev_mode=true`, `sms_provider="dev"` — код возвращается клиенту (dev; прод-guard требует выключить `sms_dev_mode`).
- **Решённый прод-шлюз (D-11) — SigmaSMS** (`sigma_api_url=https://online.sigmasms.ru/api`), первичный канал `sigma_primary_channel="otpcall"` (робот диктует код голосом, системный номер `sigma_voice_sender=74956665610`) с каскадным SMS-фолбэком по таймауту `sigma_fallback_timeout_sec=50`; sender для SMS `sigma_sender="SWAP"` (`config.py` строки 37–60). Токен `sigma_api_token` — секрет, в код не закоммичен; т.е. интерфейс готов, но боевой шлюз включается только заданием токена.
- Параметры OTP: длина кода **4** (`sms_code_length`, смягчено D-11/B-65, прод-guard требует ≥4), TTL 600 с, 3 запроса/сутки, 5 попыток верификации → 30-мин lockout, resend-cooldown 60 с.

**Egress-прокси для зарубежных провайдеров** (`config.py: egress_proxy_url`). CONNECT-туннель на **KZ VDS** — так RF-блокируемые хосты (Anthropic, fashn + его CDN вывода) остаются достижимы; TLS сквозной, прокси не видит ключ и фото. Пусто = прямой вызов (dev). Это фикс достижимости, не 152-ФЗ-фикс.

**Push** (`config.py`; `services/push_service.py` + `services/push.py`; отдельного воркера нет). `push_provider` = `noop` (дефолт, доставки нет) · `rustore` (RuStore Universal SDK primary + FCM data-only fallback; D-10/D-30, Sprint 8). Payload — только `event_type` + `entity_id`, без ПД. На alpha — **зарезервировано** (`noop`); нативная обвязка RuStore в мобиле — только scaffold (`mobile/plugins/withRustorePush.js` существует, но НЕ подключён в `app.json`; см. `app.json._otaNotes.pushPlugin`).

**RF-резидентный нейропровайдер** `yandex_vision` — упомянут только в allowlist `neuro_is_trans_border` (`config.py` строка 368); класса-реализации в `moderation.py` **нет** → зарезервирован, не подключён.

### 2.5. Mobile — React Native + Expo (`mobile/package.json`, `mobile/app.json`, `mobile/eas.json`)

- **Ядро:** `react-native 0.85.3`, `react 19.2.3`, `expo ~56.0.14` (SDK 56), TypeScript `~6.0.3`.
- **Навигация:** `@react-navigation/native ^7.3.4`, `native-stack ^7.17.6`, `bottom-tabs ^7.18.3`.
- **Состояние:** `zustand ^5.0.14`.
- **Жесты/анимация (свайп-карточка):** `react-native-gesture-handler ~2.31.1`, `react-native-reanimated 4.3.1`, `react-native-worklets 0.8.3`, `expo-haptics`, `lottie-react-native ~7.3.4` (сигнатурные моменты сделки).
- **Медиа/гео:** `expo-image`, `expo-image-manipulator`, `expo-image-picker`, `expo-location`, `@gorhom/bottom-sheet ^5.2.14`, `@react-native-async-storage/async-storage 2.2.0`, `expo-secure-store` (JWT).
- **Карты:** `react-native-yamap-plus ^6.9.1` — **Yandex MapKit** (B-55/D-43; требует dev-client, не Expo Go; конфиг-плагин с `android_useYandexMapKitLite`/`ios_useYandexMapKitLite` в `app.json`).
- **Шрифты:** `@expo-google-fonts/golos-text`, `@expo-google-fonts/unbounded`.
- **OTA/обновления:** `expo-updates ~56.0.21` — цель: self-hosted OTA-манифест (expo-open-ota, RF-хостинг per 152-ФЗ). URL в `app.json` (`https://u.expo.dev/…`) помечен как **placeholder** (`_otaNotes.url` прямо об этом пишет); `runtimeVersion.policy = appVersion`; code-signing — TODO D-16 (`_otaNotes.codeSigning`).
- **Сборка:** EAS Build, профили `local` / `preview` (APK, `distribution: internal`) / `production` (app-bundle) (`eas.json`); owner строит APK **локально** (`eas build --local`, `credentialsSource: local`). App id — `ru.swap.app` (iOS `bundleIdentifier` + Android `package`), Android `minSdkVersion 26`, заблокированы разрешения `POST_NOTIFICATIONS`/`RECORD_AUDIO`/`SYSTEM_ALERT_WINDOW`, запрошены только `ACCESS_COARSE_LOCATION`/`ACCESS_FINE_LOCATION` (`app.json`).
- **Dev-инструменты:** `eslint ^9.39.4` + `eslint-config-expo`, `patch-package` (postinstall — патч для yamap-plus, см. проектную память).
- **API/media origin** (`eas.json` env `EXPO_PUBLIC_API_URL`/`EXPO_PUBLIC_MEDIA_ORIGIN`): `https://api.swapswap.ru`, `https://uploads.swapswap.ru`.

`mobile/` **не входит в docker-compose** — собирается через EAS/локально, раздаётся APK с лендинга.

### 2.6. Лендинг — Vue 3 SPA (`frontend-landing/package.json`, `Dockerfile`)

- Vue `^3.5.13` + `vue-router ^4.6.4`, сборка Vite `^6.0.7`, `vue-tsc ^2.2.0`, TypeScript `~5.6.3`. Шрифты — `@fontsource/golos-text`, `@fontsource/unbounded`. Скрипт `build` = `vue-tsc --noEmit && vite build`. В `package.json` объявлен и скрипт `lint` (`eslint . --ext .vue,.ts`), но **сам eslint в `devDependencies` не указан** (в отличие от mobile) — как декларированной зависимости линтера у лендинга нет.
- Docker: multi-stage `node:22-alpine` + **pnpm@9** (`pnpm-lock.yaml`, `pnpm install --frozen-lockfile`) → статика на `nginx:1.27-alpine`. Vite инлайнит `VITE_*` на build-time (`VITE_API_BASE`, `VITE_APK_URL/VERSION/BUILD_DATE/SHA256` — раздача APK). Комментарий в Dockerfile: Vercel билдит нативно (игнорируя Dockerfile через `vercel.json`), образ — для Timeweb/Compose.

### 2.7. Админ-CRM — Vue 3 SPA (`frontend-admin/package.json`, `Dockerfile`)

- Тот же стек, что лендинг: Vue `^3.5.13` + `vue-router ^4.5.0`, Vite `^6.0.7`, `vue-tsc ^2.2.0`, TypeScript `~5.6.3`, шрифты `@fontsource/*`. Отличие в сборке: **npm** (`package-lock.json`, `npm ci`), а не pnpm.
- Docker: `node:22-alpine` → `nginx:1.27-alpine`; инлайнится только `VITE_API_BASE`. Вход — shared-password (`ADMIN_PASSWORD` на бэке; JWT в localStorage). Отдельного `lint`-скрипта в манифесте нет (есть `typecheck` через `vue-tsc --noEmit`).

### 2.8. Docker-сервисы

**Прод — `docker-compose.yml`** (Timeweb, РФ; TLS терминируется edge-прокси — Caddy / Timeweb LB — перед контейнерами):

| Сервис | Образ / команда | Порт |
| --- | --- | --- |
| `postgres` | `postgres:16-alpine` | internal |
| `valkey` | `valkey/valkey:8-alpine` (`--appendonly yes`) | internal |
| `migrate` | backend-образ, `alembic upgrade head` (one-shot до api/worker) | — |
| `backend` | backend-образ, `uvicorn app.main:app --proxy-headers --forwarded-allow-ips *` | `127.0.0.1:8000` (loopback) |
| `worker` | тот же образ, `arq app.workers.worker.WorkerSettings` | — |
| `landing` | build `./frontend-landing` (nginx) | `127.0.0.1:8080` |
| `admin` | build `./frontend-admin` (nginx) | `127.0.0.1:8081` (за VPN/basic-auth, D-50) |

Backend-образ — общий для migrate/backend/worker: multi-stage `python:3.12-slim` + uv. **Дефолтный CMD образа** — `sh ./start-api.sh` (`alembic upgrade head` + `python -m app.seed` + uvicorn), он используется в single-container деплое (Coolify). В этом compose команда `backend` **переопределена** на прямой uvicorn, а миграции вынесены в отдельный one-shot-сервис `migrate` (`alembic upgrade head`), чтобы api/worker не гонялись за схемой. Object Storage (Timeweb S3) в compose **не входит** (внешний managed-сервис, D-06).

**Dev — `docker-compose.dev.yml`** поднимает только инфру: `postgres:16-alpine`, `valkey/valkey:8-alpine` (`--save "" --appendonly no`, без персиста), `minio/minio` (S3-эмуляция, API :9000 + консоль :9001). Backend/worker разработчик гоняет на хосте с hot-reload (`uvicorn --reload`, `arq --watch`).

## 3. Экономика баллов активности

> Ядро продукта. Все правила ниже подтверждены кодом; файлы-источники указаны inline. Все баллы и цены — **целые числа** (`amount` — `Integer`, `backend/app/models/points_transaction.py`, строка 28), нигде во всём балльном тракте нет `float` (`backend/app/services/pricing.py`, докстринг: «no float anywhere in the points path»).

### 3.1. Что такое баллы (и чем они НЕ являются)

Баллы — внутренняя метрика активности участника (взял/отдал), геймификация ленты дарения. Они **не средство платежа и не денежный эквивалент**; юридическая модель платформы — дарение вещей даром между физлицами (ст. 572 ГК), а баллы этой передачи не опосредуют. Эта формулировка — продуктово-правовое решение, зафиксированное в проектной спецификации (`CLAUDE.md`, разделы «Экономика баллов» и «Требования РФ», п. 5), а не поведение, вшитое в отдельный модуль кода. В коде баллы существуют только как журнал транзакций и проверки достаточности при заморозке — никакого вывода, конвертации в деньги или перевода между пользователями «напрямую» в кодовой базе нет.

### 3.2. Баланс = Σ транзакций (инвариант №1)

Баланс **никогда не хранится отдельным полем**. Он всегда вычисляется как сумма подписанных строк журнала:

- `balance(user) = SUM(PointsTransaction.amount)` — `get_balance()` делает ровно `SELECT coalesce(sum(amount), 0)` по `user_id` (`backend/app/services/points_service.py`, строки 61-65).
- Журнал `points_transactions` — **append-only**: строки никогда не мутируются и не удаляются (`backend/app/models/points_transaction.py`, докстринг). У модели `User` поля баланса нет.
- `points_service.py` — единственный модуль, который меняет баланс (докстринг файла: «the ONLY way balances change»).

Каждая строка журнала (`backend/app/models/points_transaction.py`):

| Поле | Назначение |
|------|-----------|
| `user_id` | владелец строки (FK на `users`, `ondelete=CASCADE`) |
| `type` | тип транзакции (`PointsTxType`) |
| `amount` | подписанное целое (+/–) |
| `related_item_id` | id вещи (`BigInteger`, без FK-констрейнта) |
| `related_interest_id` | наследие модели `Interest`, ретайрится с D-18; преемник — `related_deal_id` (комментарий модели) |
| `related_deal_id` | id сделки |
| `idempotency_key` | `String(120)`, **UNIQUE** — делает любую мутацию безопасной к повтору |

### 3.3. Типы транзакций и знаки (D-07)

Перечисление `PointsTxType` (`backend/app/models/enums.py`, строки 8-20). Соглашение о знаках — D-07:

| Тип | Знак | Где реально применяется в коде |
|-----|------|-------------------------------|
| `SIGNUP_BONUS` | **> 0** | Стартовый бонус при первой верификации номера |
| `HOLD` | **< 0** | Заморозка баллов получателя, когда отдающая **принимает** запрос |
| `RELEASE` | **> 0** | Возврат замороженного холда получателю (отмена/спор/таймаут/каскад) |
| `CREDIT` | **> 0** | Начисление отдающей при завершении сделки |
| `DEBIT` | **< 0** | Зарезервирован под админ/штрафы, **НЕ в success-path MVP**; единственное фактическое использование в коде — вердикт модератора по пост-спору о фроде (D-59, `deal_service.admin_resolve_post_dispute`) |

### 3.4. Стартовый бонус (SIGNUP_BONUS, D-01)

- Размер — **9 баллов**: `signup_bonus_points: int = 9` (`backend/app/core/config.py`, строка 67, комментарий «D-01: signup bonus = 9, ×3 scale»).
- Начисляется **ровно один раз на пользователя** через `grant_signup_bonus()` с ключом идемпотентности `signup:{user_id}` (`backend/app/services/points_service.py`, строки 134-142) — повторный вызов ничего не добавляет (`applied=False`).
- Точка вызова — первая верификация номера в `auth_service.py` (строка 74). Бонус идемпотентен: `applied=True` только один раз за жизнь номера (докстринг `backend/app/services/auth_service.py`).

### 3.5. Ценообразование вещи (D-02)

Цена вещи — не от пользователя. Она вычисляется как `round(base_price_points × condition_factor)` и снимком (snapshot) записывается в `Item.price_points` в момент публикации, **после** того как нейромодерация определит состояние (`backend/app/services/pricing.py`, докстринг; `backend/app/services/moderation_service.py`, строки 793 и 943 — оба через `compute_price_points`).

**Множители состояния** хранятся как точные рациональные дроби `(числитель, знаменатель)` и округляются half-up целочисленной арифметикой, без `float` (`backend/app/services/pricing.py`, строки 12-26):

| Состояние (`ItemCondition`) | Множитель | Дробь в коде |
|---|---|---|
| `NEW` | 1.6 | 8/5 |
| `LIKE_NEW` | 1.35 | 27/20 |
| `GOOD` | 1.15 | 23/20 |
| `FAIR` | 0.8 | 4/5 |

Формула округления: `price = (2 × base × num + den) // (2 × den)` — round-half-up, целочисленно (`compute_price_points`, `pricing.py` строки 23-26).

**Шкала категорий (`base_price_points`, ×3-шкала).** Категории атомарные (D-44), сгруппированы в 10 тайп-групп (`CATEGORY_GROUPS`); пользователь выбирает атомарную категорию (она задаёт `base`), нейромодель классифицирует фото до уровня **группы**, поэтому category-mismatch судится на уровне группы (`backend/app/services/category_service.py`, докстринг + `backend/app/models/category.py`, докстринг). Реальные базовые цены из сида (`_ATOMICS`, `category_service.py` строки 42-107):

| `base` | Атомарные категории (из сида) |
|--------|----------------------------------------|
| **3** | Домашняя обувь; все аксессуары (шапки, шарфы, перчатки, ремни, очки, украшения); пижамы и халаты; колготки; детские аксессуары |
| **6** | Верх (футболки/майки, рубашки/блузки, свитеры/кофты, худи/свитшоты, топы); низ (джинсы, брюки, юбки, шорты, легинсы); клатчи и кошельки; купальники и пляжная одежда; детская одежда/верхняя одежда/обувь |
| **9** | Платья, комбинезоны, сарафаны; жилеты; обувь (кроссовки/кеды, ботинки/сапоги, туфли, босоножки); сумки и рюкзаки |
| **12** | Верхняя одежда: куртки, пальто, пуховики и парки, плащи и ветровки |

Все базы кратны 3 — есть мягкий guard, падающий при отклонении от ×3-шкалы: `base_price_points % 3 == 0`, иначе `ValueError` (`category_service.py`, строки 205-212). Сид идемпотентен (upsert по `key`), ретайрнутые ключи не удаляет (`seed_categories`, строки 215-231).

**Итоговые цены** (проверяемо прогоном `compute_price_points` по базам сида):

| `base` | NEW | LIKE_NEW | GOOD | FAIR |
|--------|-----|----------|------|------|
| 3 | 5 | 4 | 3 | 2 |
| 6 | 10 | 8 | 7 | 5 |
| 9 | 14 | 12 | 10 | 7 |
| 12 | 19 | 16 | 14 | 10 |

Множитель `LIKE_NEW = 27/20` подобран так, чтобы для каждой базы цена `LIKE_NEW` давала целое, **отличное от NEW и GOOD** (без коллизий по базам — верификация business-analyst, B-05; комментарий `pricing.py` строки 13-14). Размер вещи (`ItemSize`, D-52) на цену **не влияет** — он чисто описательный/фильтруемый (`backend/app/models/enums.py`, строки 129-132: «does NOT touch price (D-02)»).

### 3.6. Атомарность любой мутации баланса (D-07)

Каждая мутация проходит через контекст `atomic()` — одна БД-транзакция — и внутри `apply_ledger_entry()` выполняет строго (`backend/app/services/points_service.py`, строки 88-131 и докстринг файла):

1. `pg_advisory_xact_lock(user_id)` — сериализует конкурентные мутации того же пользователя до конца транзакции (строка 101).
2. Идемпотентный short-circuit под локом: если строка с таким `idempotency_key` уже есть — возврат текущего баланса, `applied=False`, проверка овердрафта не повторяется (строки 104-106).
3. Пересчёт баланса **под локом** и отказ при овердрафте: если `balance + amount < 0` → `InsufficientPoints` (HTTP **422**, `backend/app/services/points_service.py` строки 39-45, 108-113). Обходного пути нет — мёртвый флаг `allow_negative` удалён (QS-L11), инвариант №1 не имеет байпаса до появления gated-DEBIT (комментарий строки 108-109).
4. Вставка строки журнала `ON CONFLICT(idempotency_key) DO NOTHING` (строки 116-129) — повтор безопасен.

Уровень изоляции — **READ COMMITTED, а не SERIALIZABLE** (сознательно): advisory-lock + READ COMMITTED — доказуемо-корректная пара, при которой пост-лок `SUM` видит все закоммиченные ранее мутации; это закреплено тестом `test_concurrent_hold_prevents_negative_balance` (докстринг `points_service.py`, строки 4-11). Смена статуса связанной сущности (`Deal`, `Item`) обязана выполняться в том же `atomic()`-блоке, чтобы коммититься атомарно вместе со строкой журнала (докстринг строки 15-16).

### 3.7. HOLD / RELEASE / CREDIT / DEBIT — где реально применяются

Свайп вправо в SWAP — это **Избранное (Favorite)** и **холд баллов НЕ ставит** (D-18); сделку инициирует получатель кнопкой запроса, а заморозка происходит на шаге accept отдающей. Все ledger-операции сделки — в `backend/app/services/deal_service.py`.

**HOLD** — при принятии отдающей запроса (T1b, `accept()`, строки 200-243):
- Перед холдом проверяется баланс получателя: если `< price` → сделка `CANCELLED`, вещь `ACTIVE`, флаг `insufficient` → 422 (строки 219-223).
- Иначе `HOLD` на `-price` получателю, ключ `hold:deal:{deal.id}`; `Deal → AGREED`, `Item → RESERVED` (строки 225-236).
- До принятия (статус `REQUESTED`) холда ещё нет: `decline()` не делает ни release, ни штрафа (строки 246-270, комментарий строки 249).

**CREDIT** — при завершении сделки в пользу отдающей (`_settle_to_giver()`, строки 282-313):
- `CREDIT` на `+price` отдающей, ключ `credit:deal:{deal.id}`; `Deal → COMPLETED`, `Item → HANDED_OVER` (строки 299-313).
- Холд получателя при этом **остаётся его постоянным дебетом** (сгорает как burn) — **отдельной строки `DEBIT` в success-path не пишется** (D-07; докстринг строки 291-294). Журнал не обязан балансироваться (mint/burn decoupling).

**RELEASE** — возврат замороженного холда получателю, несколько путей (все с уникальными ключами идемпотентности):
- спор: `release:deal:{id}:dispute` (строка 453);
- обычный возврат/отмена: `release:deal:{id}` (строка 752);
- каскад (напр. удаление владельцем): `release:deal:{id}:cascade` (строка 815);
- таймаут: `release:deal:{id}:timeout` (строка 867);
- пост-спор о фроде: `postdispute:release:deal:{id}` (строка 546).

**DEBIT** — вне success-path, единственная фактическая точка: `admin_resolve_post_dispute()` при вердикте `FRAUD_CONFIRMED` (D-59, строки 503-559). Обманщику-отдающей списывается `DEBIT` на `-debit`, где `debit = min(price, текущий_баланс)` — **с полом на нуле** (журнал запрещает минус; если баллы уже потрачены, полное взыскание архитектурно невозможно — осознанное решение D-59), ключ `postdispute:debit:deal:{id}` (строки 530-540). Параллельно получателю пишется полный `RELEASE` независимой веткой (строки 541-549).

### 3.8. Отображение баланса: available vs held

`get_balance_detail()` возвращает пару `(available, held)` (`backend/app/services/points_service.py`, строки 68-85):
- `available` = `Σ amount` — уже тратимый баланс (холды отрицательны и в него включены).
- `held` = `Σ (-amount)` по `HOLD`-строкам, привязанным к «живой» сделке в статусах `AGREED / GIVER_CONFIRMED / DISPUTED` (`_HELD_DEAL_STATUSES`, строка 36); `DISPUTED` включён, потому что холд получателя остаётся заморожен до вердикта админа (QS-M13/B-65).

**API** (`backend/app/api/points.py`):
- `GET /points/balance` → `BalanceRead { balance, available, held }`, где `balance == available` (поле оставлено ради контракта Sprint 1, `backend/app/schemas/points.py` строки 12-15).
- `GET /points/transactions?page=&limit=` — история журнала, offset-пагинация, `limit` зажат в диапазон 1..100, сортировка по `created_at DESC, id DESC` (`points.py`, строки 22-38).

## 4. Механика: свайп → избранное → запрос → сделка → подтверждение → спор → рейтинг

> Это ядро продукта и главный источник галлюцинаций у сторонних AI. Каждое утверждение ниже опирается на конкретный файл backend/mobile. Резюме одной строкой: **свайп вправо = добавление в Избранное без всякого холда баллов; сделку инициирует получатель кнопкой «Хочу забрать»; отдающая проходит accept-gate (принять/отклонить); подтверждение передачи — двухфазное кнопками («Я отдала» → «Я забрала»), НИКАКОГО 4-значного кода в коде нет.**

Пивот, зафиксировавший эту модель, — D-18; полная блок-схема и переходы T1a–T8 живут в `docs/architecture/deal-flow.md`.

### 4.1 Свайп в ленте: вправо = Избранное, влево = скрыть

| Жест | Endpoint | Что реально происходит | Баллы |
| --- | --- | --- | --- |
| Свайп вправо (☆) | `POST /swipes/right` (`backend/app/api/swipes.py`) | `favorite_service.add_favorite` — создаётся строка `Favorite(user_id, item_id)`. Вещь **остаётся в ленте у всех**, никакого резерва. | **Нет холда, нет rate-limit** (`swipes.py` docstring: «zero-cost, no hold, no rate-limit») |
| Свайп влево («мимо») | `POST /swipes/left` (`swipes.py`) | `swipe_service.skip` — постоянный скип (`SwipeLeft`, unique user+item), инкремент `Item.left_count`; кормит исключение из ленты. | Нет |

Ключевые факты:
- `Favorite` **не имеет статусной машины** — это просто строка с `UNIQUE(user_id, item_id)`, повторное добавление идемпотентно (`ON CONFLICT DO NOTHING`) (`backend/app/models/favorite.py`, `backend/app/services/favorite_service.py`). Отображаемое состояние карточки (`available / pending / reserved / gone / mine`) **выводится на чтении** из `item.status` + наличия своей живой сделки, а не хранится (`favorite_service.list_favorites`).
- Отдельный CRUD-набор для избранного тоже есть: `POST /favorites/{item_id}`, `DELETE /favorites/{item_id}`, `GET /favorites` (`backend/app/api/favorites.py`). На **первом** сигнале интереса к вещи (первая вставка `Favorite`, когда у вещи ещё нет ни избранного, ни запросов) владельцу шлётся разовый WS `item:watched` («кто-то присматривается», nx-guard на 7 дней) — этот пуш живёт на пути `POST /favorites/{item_id}` в `favorites.py` (endpoint `POST /swipes/right` его не шлёт) (`favorites.py`, `favorite_service.add_favorite`).
- «Пропущенные» (D-31): `GET /swipes/missed` + `POST /swipes/missed/{item_id}/reclaim` возвращают недавний left-swipe обратно в ленту в окне `swipe_missed_window_hours = 72` ч, максимум `swipe_missed_max = 10` (`swipes.py`, `swipe_service.py`, `backend/app/core/config.py`). Без стоимости в баллах.
- **`Interest` / `InterestStatus` в актуальном коде НЕТ.** Сущность ретайрнута пивотом D-18 и заменена на `Favorite` (`deal-flow.md` §6: «`Interest` — ретайрится»; `favorite.py`: «Replaces the retired Interest as the swipe target»). Файла `models/interest.py` и enum'а `InterestStatus` в `backend/app/models/enums.py` не существует — при описании не ссылаться на них.

### 4.2 Запрос получателя «Хочу забрать» (переход T1a)

Сделку инициирует **получатель**, а не отдающая. Endpoint: `POST /items/{item_id}/request` → `deal_service.request` (`backend/app/api/items.py`, `backend/app/services/deal_service.py`).

Что делает `request` (всё в одной транзакции, `SELECT item FOR UPDATE`):
1. Блокирует строку вещи и перепроверяет доступность. Не `ACTIVE` или нет `price_points` → `409 item_not_available` («Вещь уже недоступна — кто-то опередил»).
2. Заблокированная пара (жалоба/блок, D-63) → `404` (тот же ответ, что для несуществующей вещи, анти-энумерация).
3. Своя вещь → `422 self_request`.
4. Уже есть живая сделка на вещь → `409 already_requested` (single-slot; backstop — partial-unique `uq_deal_live_item` на `status <> CANCELLED`).
5. **Баллы как тормоз (B-17):** если баланс получателя < `price_points`, поднимается `InsufficientPoints` — запрос не создаётся. Это read-only снапшот баланса (без advisory-lock); жёсткая финансовая проверка повторяется на accept.
6. Создаётся `Deal(status=REQUESTED, giver_id=owner, receiver_id=user)`. **ХОЛД НЕ СТАВИТСЯ.**
7. `Item.status: ACTIVE → PENDING_ACCEPTANCE` — вещь уходит из ленты у всех. Инкремент `request_count`. **Своя `Favorite`-строка получателя удаляется** (с декрементом `favorite_count`).

Ограничения запроса:
- **Rate-limit (D-04):** `enforce_request` — sliding-window по Valkey. Параметры переиспользуют ключи `swipe_*` (`backend/app/core/ratelimit.py`, `config.py`): **20 запросов/час на пользователя**, burst **10 за 5 мин**, **100/час на IP**. (Именно request лимитируется, а не свайп — тормоз перенесён на «claim».)
- Endpoint требует `ActiveUser` → временно забаненные (D-22) отклоняются (`items.py`).
- WS `deal:requested` летит отдающей с trust-профилем запросившего (`items.py`).

### 4.3 Accept-gate отдающей: принять (T1b) / отклонить (T1c)

Отдающая видит запрос в шторке `AcceptCard` (`mobile/src/components/deals/AcceptCard.tsx`): **название вещи** (`req.item_title` текстом, фото вещи в этой шторке НЕТ), аватар и имя запросившего, строка доверия (рейтинг + N сделок), обратный отсчёт окна («Прими, пока вещь ждёт — …»), кнопки **«Принять» / «Отклонить»**. Закрытие шторки свайпом/по фону = **отложить** (запрос остаётся строкой в «Сделках», переоткрывается). Список входящих запросов подтягивается и через `GET /deals/incoming` (`deals.py`, `deal_service.list_incoming_requests`) — чтобы поймать запросы, пришедшие офлайн.

**T1b — «Принять»:** `POST /deals/{deal_id}/accept` → `deal_service.accept`.
- Guard: `deal.giver_id == текущий`, статус `REQUESTED` (иначе `409`); повтор при уже `AGREED` идемпотентен.
- `advisory_lock(receiver)` + повторная проверка баланса. **Если получатель за время ожидания потратил баллы и баланс < цены** → `Deal → CANCELLED`, `Item → ACTIVE`, флаг `insufficient` → роутер отдаёт `422 receiver_insufficient` («У получателя не хватило баллов — вещь вернулась в ленту»).
- Иначе — **вот здесь ставится HOLD**: `apply_ledger_entry(HOLD, amount=−price, key=hold:deal:{id})` на получателя. `Deal → AGREED`, `accepted_at = now`, `Item → RESERVED`. Открывается чат с системным seed-сообщением. Пересчитываются рейтинги обоих (достижение AGREED — знаменательное событие для рейтинга). WS `deal:accepted` получателю.

**T1c — «Отклонить»:** `POST /deals/{deal_id}/decline` → `deal_service.decline`.
- `Deal → CANCELLED`, `Item: PENDING_ACCEPTANCE → ACTIVE` (назад в ленту, re-claimable любым). **Холда не было → нет release, нет штрафа** (D-22: отказ на safety-этапе бесплатен). Возвращает список favoriter'ов → WS `item:available` им (`deals.py`).

### 4.4 Двухфазное подтверждение передачи (T2 → T3) + подтверждение состояния

Подтверждение передачи — **две кнопки, нажимаемые по очереди разными людьми**. Никакого кода из цифр не существует.

**T2 — отдающая жмёт «Я отдала»:** `POST /deals/{deal_id}/giver-confirm` → `deal_service.giver_confirm`.
- `AGREED → GIVER_CONFIRMED`, `giver_confirmed_at = now`. **Никакой записи в журнал баллов.** Только «взводит» кнопку получателя и таймер авто-зачёта T6. Идемпотентно. WS `deal:giver_confirmed`.

**T3 — получатель жмёт «Я забрала»:** `POST /deals/{deal_id}/receiver-confirm` → `deal_service.receiver_confirm`.
- Guard: если статус ещё `AGREED` (отдающая не подтвердила) → `422 giver_not_confirmed` («Сначала отдающий подтверждает передачу»). То есть **строгая последовательность**: «забрала» доступна только после «отдала».
- `GIVER_CONFIRMED → COMPLETED`. **Здесь происходит расчёт:** `CREDIT(+price, key=credit:deal:{id})` отдающей (mint). HOLD получателя **остаётся как его постоянный дебет** (burn) — отдельной строки `DEBIT` в success-path нет (D-07). `Item → HANDED_OVER`. `settled_by = RECEIVER`, `settled_at` и `receiver_confirmed_at` штампуются. Рейтинги обоих пересчитываются.
- WS `deal:completed` обеим сторонам с per-recipient `role`; отдающей в payload кладётся `credit = +price` для детерминированной церемонии «Вещь дома» (#13) — клиент не выводит роль/сумму из разницы баланса (`deals.py._broadcast`).

**Подтверждение состояния (D-54).** Перед фактическим вызовом `receiver-confirm` мобильный клиент открывает шторку `ConditionConfirmSheet` (`mobile/src/components/deals/ConditionConfirmSheet.tsx`, вызов из `mobile/src/screens/deal/DealChatScreen.tsx`): «**Вещь как на фото?**» → «Да, всё ок» / «Хуже, чем на фото». Ответ уходит опциональным полем `condition_ok`:
- `condition_ok = false` → штраф рейтингу **отдающей** (`condition_mismatch_penalty = 0.15`) + телеметрия `deal_condition_mismatch`. **Сеттлмент при этом НЕ меняется** — получателю намеренно не дают денежного рычага (иначе врали бы ради возврата; вещь он уже держит в руках).
- `condition_ok = true` → телеметрия `deal_condition_ok`.
- Шторка закрываема; закрытие свайпом/по фону = «Я забрала» **не нажата**, ничего не отправляется. Старые клиенты шлют пустой POST (`condition_ok = None`, штрафа нет).

### 4.5 Отмена вручную и таймауты

**Ручная отмена (T4a/T4b):** `POST /deals/{deal_id}/cancel` → `deal_service.cancel`.
- `AGREED` — отменить может **любая сторона** (T4a). `GIVER_CONFIRMED` — **только получатель** (T4b); отдающая после «Я отдала» отменить не может → `422 giver_cannot_cancel`.
- Эффект: `RELEASE(+price, key=release:deal:{id})` получателю, `Item → ACTIVE`, **CREDIT нет**. Штраф рейтингу (D-22): инициатор-**отдающая** −`0.1` (`giver_cancel_penalty`), инициатор-**получатель** −`0.05` (`receiver_cancel_penalty`). Идемпотентно по статусу (защита от двойного штрафа при дабл-тапе).

**Таймауты — воркер `run_deal_timeouts`, крон каждые 5 минут** (`backend/app/workers/deal_timeout.py`). DB-переходы срабатывают серверно вне зависимости от подключённого клиента; WS-фанаут best-effort, мобилка досогласует состояние на фокусе экрана.

| Переход | Условие | Порог (config) | Что делает |
| --- | --- | --- | --- |
| T1c авто-отклон | `REQUESTED` старше окна | `deal_request_timeout_hours = 6` ч | `→ CANCELLED`, `Item → ACTIVE`. Без журнала, без штрафа |
| ~~T5 backstop~~ **СНЯТ (D-141, 2026-09-08)** | было: `AGREED` без активности от `accepted_at` | — | Авто-отмены нет. Сделку до «Я отдала» закрывает только «Отменить» любой из сторон (T4a). Напоминания 24/60 ч, дальше раз в сутки бессрочно (D-142) |
| T6 авто-зачёт | `GIVER_CONFIRMED` без активности от `giver_confirmed_at`, не в споре | `deal_giver_confirmed_timeout_hours = 72` ч | `→ COMPLETED` в пользу отдающей: `CREDIT`, `Item → HANDED_OVER`, получатель нейтрально, `settled_by = AUTO` |

Плюс лестница напоминаний получателю о неподтверждённой передаче на `deal_reminder_hours = [4, 24, 48, 71]` ч после `giver_confirmed_at` (`due_reminders`, тексты в `deal_timeout.py`).

### 4.6 Спор (T7 → T8) и пост-спор после авто-зачёта (D-59)

**T7 — «Есть проблема»:** `POST /deals/{deal_id}/dispute` → `deal_service.dispute`. Доступна **любому участнику** (иначе `404`, анти-энумерация) из статусов `AGREED` или `GIVER_CONFIRMED`. Переводит в `DISPUTED`, **замораживает таймер T6 и HOLD** (T5 снят, D-141), записи в журнал нет, идемпотентно. Уходит в ручную очередь модерации (CRM). В мобилке кнопка «Есть проблема» — низковесная ссылка под разделителем в `DealActionBar.tsx`, никогда не равновесна основной кнопке.

**T8 — вердикт модератора:** `deal_service.admin_resolve` (через admin/CRM).
- Исход `giver` → сеттлмент как завершённая передача (`CREDIT`, `COMPLETED`, `Item → HANDED_OVER`, `settled_by = ADMIN`).
- Исход `receiver` → `RELEASE(key=release:deal:{id}:dispute)` получателю + `Deal → CANCELLED` + `Item → ACTIVE` + отдающей штраф за фрод `fraud_rating_penalty = 1.0` и **временный бан** `banned_until = now + fraud_ban_days (30 дн.)`.

**Пост-спор (D-59) — «Вещь не получена?»:** `POST /deals/{deal_id}/post-dispute` → `deal_service.post_dispute` (шторка `PostDisputeSheet.tsx`, причина обязательна, ≥ 10 симв.).
- Доступен **строго для сделок, закрытых авто-зачётом T6** (`settled_by = AUTO`) — не для `RECEIVER` (осознанное «Я забрала» финально) и не для `ADMIN` (double jeopardy). Только получатель, в окне `post_dispute_window_hours = 72` ч от `settled_at`. Доступность считается на сервере (`deals._post_dispute_available`, поле `post_dispute_available`), клиент не гадает по своим часам.
- При открытии **статус/вещь/баллы не трогаются** — ставится флаг + очередь модератору. One-shot: после вердикта повтор → `409`.
- Вердикт `admin_resolve_post_dispute`: `REJECTED` (ничего не двигается) либо `FRAUD_CONFIRMED` — `DEBIT` обманщику **с полом на нуле** (журнал не уходит в минус; если кредит потрачен — полное взыскание архитектурно невозможно, это осознанное решение), `RELEASE` получателю полностью, D-22 штраф + бан, сделка **выпадает из completed-числителя** рейтинга обманщика. Сделка **остаётся `COMPLETED`**, вещь — `HANDED_OVER` (историю и 72ч-метрику не переписывают).

### 4.7 Поток баллов по шагам (сводка)

Баланс нигде не хранится числом — `balance = Σ PointsTransaction.amount`. Знаки (D-07, `backend/app/models/enums.py::PointsTxType`): `SIGNUP_BONUS / RELEASE / CREDIT > 0`, `HOLD < 0`, `DEBIT` — только админ/пост-спор, не в success-path.

| Шаг | Запись в журнал | Баланс получателя | Баланс отдающей |
| --- | --- | --- | --- |
| Свайп вправо (Favorite) | — | без изменений | — |
| «Хочу забрать» (REQUESTED, T1a) | — (только soft-проверка ≥ цены) | без изменений | — |
| «Принять» (AGREED, T1b) | `HOLD(−price)` получателю | −price (заморожено) | — |
| «Отклонить»/таймаут окна (T1c) | — | без изменений | — |
| «Я отдала» (GIVER_CONFIRMED, T2) | — | −price (всё ещё в холде) | — |
| «Я забрала» / авто-зачёт T6 / спор-за-отдающую (COMPLETED) | `CREDIT(+price)` отдающей; HOLD получателя остаётся как burn | −price (постоянно) | +price |
| Отмена T4a/T4b (T5 снят) / спор-за-получателя | `RELEASE(+price)` получателю | возврат к исходному | — |

Стартовый бонус — `SIGNUP_BONUS = 9` баллов (D-01, `config.py::signup_bonus_points`), один раз на номер. Все суммы целочисленные; цена вещи = `round(base_price_points × condition_factor)` (D-02, `backend/app/services/pricing.py`).

### 4.8 Статусные машины (по `backend/app/models/enums.py`)

**`DealStatus`** (6 состояний, терминалы — `COMPLETED` и `CANCELLED`):

```
REQUESTED ──accept(T1b)──► AGREED ──giver-confirm(T2)──► GIVER_CONFIRMED ──receiver-confirm(T3)/авто-72ч(T6)──► COMPLETED
    │                        │                                 │
    │ decline/таймаут-6ч     │ cancel(T4a) — авто-отмены нет   │ cancel получателем(T4b)
    │ (T1c)                  ▼                                 ▼
    └──────────────────► CANCELLED ◄─────────────────────────┘
                              ▲
        dispute(T7) из AGREED/GIVER_CONFIRMED → DISPUTED → admin(T8): giver→COMPLETED / receiver→CANCELLED
```
Партиал-уникальный индекс `uq_deal_live_item` (`status <> CANCELLED`) — одна живая/завершённая сделка на вещь, но повторный запрос после `CANCELLED` разрешён (`backend/app/models/deal.py`). Живые статусы (`LIVE_DEAL_STATUSES`): `REQUESTED, AGREED, GIVER_CONFIRMED, DISPUTED`.

**`ItemStatus`** (полный перечень — 8 значений): `PENDING` (на нейромодерации) → `ACTIVE` (в ленте); `NEEDS_REVIEW` (ручная очередь модерации, D-27); `PENDING_ACCEPTANCE` (кто-то запросил, вне ленты) → `RESERVED` (accept) → `HANDED_OVER` (передано, кормит 72ч-метрику ликвидности) / `REJECTED`; `CHARITY_PENDING` (D-51, «передать в благотворительность», изолирован от `HANDED_OVER`). Обратные рёбра: `PENDING_ACCEPTANCE → ACTIVE` (decline/таймаут), `RESERVED → ACTIVE` (отмена/backstop-таймаут/спор-за-получателя).

**`ItemCondition`** (свежесть, двигает цену; порядок лучше→хуже): `NEW > LIKE_NEW > GOOD > FAIR`.

**`DealSettledBy`** (кем доведено до COMPLETED): `RECEIVER` / `AUTO` / `ADMIN`. **`PostDisputeOutcome`**: `REJECTED` / `FRAUD_CONFIRMED`.

### 4.9 Рейтинг: как реально считается и показывается

Логика — `backend/app/services/rating_service.py`, хранение — `backend/app/models/user.py` (`rating`, `rating_penalty`).

Формула:
```
rating = clamp(base_ratio − rating_penalty, 1.0, 5.0)
base_ratio = 5.0 × completed / denominator
```
- `denominator` = число сделок, когда-либо достигших `AGREED` (`accepted_at IS NOT NULL`), где пользователь — отдающая ИЛИ получатель.
- `completed` = из них дошедшие до `COMPLETED` (исключая пост-спорный `FRAUD_CONFIRMED`).
- **Пол 4.0, пока `denominator < 3`** (`_FLOOR_DEALS = 3`) — cold-start без стигмы.
- `rating_penalty` — накопительная сумма дискретных штрафов D-22 (фрод −1.0, giver-cancel −0.1, receiver-cancel −0.05, agreed-timeout −0.05, condition-mismatch −0.15). Хранится на пользователе, поэтому пересчёт при завершении сделки **не стирает** прошлый штраф.
- «N сделок» рядом с рейтингом — отдельная метрика `count_completed_deals`: число `COMPLETED`-сделок (как отдающая или получатель), исключая `FRAUD_CONFIRMED`. Это **не** знаменатель рейтинга.

Как показывается (mobile, `src/lib/format.ts::trustLine`, используется в accept-карточке, шапке сделки, шторке партнёра): при `dealCount < 3` — строка **«Новый участник»**; иначе — **«★ 4.x · N сделок»** (например `★ 4.8 · 5 сделок`). Профиль контрагента отдаётся строгим white-list'ом (`GET /deals/{id}/partner`, D-40): имя, аватар, рейтинг, число сделок — без телефона/гео/bio.

### 4.10 Явное закрытие частых галлюцинаций

- **НЕТ 4-значного кода передачи.** В коде нет ни генерации, ни ввода, ни проверки числового кода на встрече. Подтверждение — две последовательные кнопки: отдающая «Я отдала» (`giver-confirm`, T2) → получатель «Я забрала» (`receiver-confirm`, T3), плюс шторка состояния `ConditionConfirmSheet` и, для авто-закрытых, пост-спор `PostDisputeSheet`. Списание/начисление баллов происходит **в момент нажатия «Я забрала» получателем** (или авто-зачёта T6), а не при вводе какого-либо кода. Источники: `deal_service.py`, `deals.py`, `DealActionBar.tsx`, `ConditionConfirmSheet.tsx`, `PostDisputeSheet.tsx`, `workers/deal_timeout.py`.
- **Рейтинг — это НЕ «доля сорванных встреч / скорость ответа в чате», и текстов вроде «приходит вовремя» нет.** Реально: 5-балльное отношение завершённых к достигшим AGREED сделок минус сумма дискретных штрафов, с полом 4.0 до 3 сделок; показывается как «★ 4.x · N сделок» либо «Новый участник» (`rating_service.py`, `format.ts`).
- **Свайп вправо НЕ морозит баллы и НЕ создаёт заявку с холдом.** Это добавление в `Favorite` (без холда, без rate-limit, вещь остаётся в ленте). Холд появляется только на accept отдающей (`swipes.py`, `favorite_service.py`, `deal_service.accept`).
- **Статуса `FOR_REPAIR` не существует.** Полный перечень `ItemStatus` см. §4.8; фильтра «на переделку» нет. `FAIR` — это худшее из четырёх значений `ItemCondition` (не статус): оно снижает цену через множитель условия `0.8` (`pricing.py`, D-02) и даёт отрицательный офсет ранжирования в ленте (`feed_ranking.py::_condition_offset`, `feed_cond_fair`), но вещь при этом остаётся полноценно `ACTIVE` и раздаётся как обычно — она не отклоняется и не уводится в отдельный «ремонтный» пул.
- **`Interest` / `InterestStatus` / экран `ChooseReceiver` — ретайрнуты** пивотом D-18 и в актуальном коде отсутствуют; инициатором сделки выступает получатель через accept-gate, а не отдающая через выбор из списка (`deal-flow.md` §6, §0; `favorite.py`).

## 5. Нейромодерация вещей по фото

> Как SWAP решает, попадёт ли загруженная вещь в ленту. Источник правды — `backend/app/services/moderation.py` (провайдеры, промпт, схема ответа, санитайзеры), `backend/app/services/moderation_service.py` (лестница решений, ручная очередь), `backend/app/workers/moderation.py` (ARQ-задачи), `docs/architecture/moderation.md` (документация текущего поведения). Решения ТЗ: D-05 (провайдер/trans-border), D-27 (порог/ручная очередь), D-29/D-53 (лестница), D-44 (группы), D-56 (бельё). Правки **поведения** модерации проходят gate HARD RULE #1.

### 5.1 Провайдер: реальный Claude vision через `.env`, а не стаб

Провайдер выбирается одной функцией `make_moderation_provider(settings, storage)` по настройке `neuro_provider` — это kill-switch (`backend/app/services/moderation.py`). Доступны три реализации:

| `neuro_provider` | Провайдер | Что делает |
|---|---|---|
| `stub` | `StubModerationProvider` | **Дефолт в коде** (`config.py`: `neuro_provider: str = "stub"`). Аппрувит всё, эхо-возврат заявленного пользователем состояния (или `GOOD`), полная уверенность (1.0), никаких проверок, никогда не уводит в ручную очередь (`meta.trans_border=False`). Роль — dev/test-дефолт + прод-рубильник отката (`backend/app/services/moderation.py`, класс `StubModerationProvider`). |
| `gemini` | Google Gemini Flash-Lite | Альт-провайдер (structured output через `responseSchema`, `temperature=0.0`). FOREIGN/trans-border. |
| `anthropic` | **Claude Sonnet 5 vision** | **Боевой альфа-провайдер.** Structured output форсируется через tool-call (`_ANTHROPIC_TOOL` / `tool_choice`), `temperature` не шлётся (deprecated на sonnet-5+ → 400). |

**Важно про «LIVE, а не стаб».** В `config.py` дефолт — именно `stub` (плюс `neuro_endpoint`/`neuro_model_id` дефолтят на Gemini-значения), поэтому «живая» нейромодерация включается **только** переопределением через окружение: `NEURO_PROVIDER=anthropic` + `NEURO_API_KEY=…` (на РФ-хосте ещё `EGRESS_PROXY_URL`), после чего требуется redeploy **и backend, и worker** — модерацию гоняет worker (`docs/architecture/moderation.md`, раздел «Эксплуатация»). При `neuro_provider=anthropic` и незаданных/оставленных-на-Gemini `neuro_endpoint`/`neuro_model_id` они авто-резолвятся в `https://api.anthropic.com` + `claude-sonnet-5` (`make_moderation_provider`). Мисконфиг (нет ключа/storage) → **тихий fallback на stub** с warning'ом в логах, worker не падает — поэтому реальность работы проверяется по `moderation_meta.provider` в БД, а не по конфигу.

Отдельно от vision-провайдера работает **текстовый скрин** заголовка/описания на Claude Haiku (`_TEXT_MODEL = "claude-haiku-4-5-20251001"`, функция `moderate_item_text`) — только для `anthropic`; для `stub`/`gemini` он пропускается (аппрув). Текст-скрин **fail-open**: сбой транспорта не блокирует загрузку, фото остаётся главным гейтом (`backend/app/services/moderation.py`).

### 5.2 Что именно проверяет модель по фото

За один vision-вызов уходят все фото публикации (**≤5**, константа `_MAX_PHOTOS_TO_MODEL = 5`) + подсказка-**группа** (не атомарная категория). Модель возвращает строго структурированный JSON по схеме `_GEMINI_SCHEMA` (для Claude — эквивалентный `input_schema` форсированного инструмента). Оси проверки (`backend/app/services/moderation.py`):

| Ось | Поля в ответе модели | Назначение |
|---|---|---|
| Одежда / не-одежда | `is_clothing` | `false` → реджект `WRONG_CATEGORY` («Это не похоже на одежду»). |
| **Группа вещи** (из 10 типов) | `detected_group` (enum: `TOPS, BOTTOMS, DRESSES, OUTERWEAR, FOOTWEAR, BAGS, ACCESSORIES, UNDERWEAR_HOME, SWIMWEAR, KIDS`), `category_confidence`, `category_consistent` | Определяет группу главной вещи. Мисматч судится **на уровне группы**, не атомарной категории (D-44). |
| **Направленный вердикт** по заявленной группе | `declared_group_match` (enum: `main_match / other_match / no_match / unclear`), `declared_match_confidence` | Отдельный вопрос: есть ли на фото вещь заявленной пользователем группы (D-53, ось M0). |
| **Состояние** (независимо от заявленного) | `condition` (enum: `NEW / LIKE_NEW / GOOD / FAIR / UNUSABLE`), `condition_confidence` | Оценивается «не зная, что указал пользователь» — санитайзер намеренно независим. Двигает цену (см. 5.4). |
| Дефекты (описательно) | `defect_flags` — подмножество 7 тегов: `stain, pilling, tear, zipper_button, stretched, pet_smell, discoloration` (`DEFECT_FLAGS`) | Показываются берущему на карточке. **НЕ вход цены** — только описание. |
| **Запрещёнка** | `prohibited` (bool) | См. 5.3. |
| Требование человека | `needs_review` (bool) | Ставится строго при **пограничной запрещёнке** (возможная подделка бренда, предмет похожий на оружие, форменная/специальная одежда, сомнительная символика) — не при плохом фото/мисматче/неуверенности в состоянии. |
| **Счёт вещей на фото** | `visible_item_count`, `distinct_item_labels`, `items_matching_declared_category`, `same_type_lot`, `is_standard_multi_piece_set`, `item_count_confidence` | Мульти-айтем-ось. Человек/манекен, отражение в зеркале, фон — **не** считаются отдельной вещью (промпт, шаг 2). Пакет однотипного (детская одежда) → `same_type_lot`; купальник верх+низ / костюм / пара обуви → `is_standard_multi_piece_set` (один лот). |
| Качество показа | `presentation_quality` (0..1) | Насколько хорошо лучший кадр показывает вещь листающему. Ортогонально состоянию/ценности. Используется **только для ранжирования ленты** (Layer 2), не для цены/статуса. Пишется в `Item.presentation_quality` (`backend/app/models/item.py`). |
| Проблемы кадра | `photo_issues` — подмножество 8 тегов: `too_dark, blurry, item_cropped, item_too_small, cluttered, glare, obstructed, item_not_visible` (`PHOTO_ISSUES`) | Объективные помехи «рассмотреть вещь». Пустой список — самый частый правильный ответ. |
| Заготовка примерки | `best_tryon_photo_index`, `best_tryon_photo_type` (`flat_lay / model / other`), `tryon_available` | Захватываются **впрок** для отложенной виртуальной примерки (fashn.ai). На вердикт по вещи не влияют — сохраняются в `moderation_meta`, читаются `item_service.tryon_photo_ok` (источник — `moderation_meta.tryon_available`). |
| Describe-first (дебаг) | `visible_summary` | Свободный текст «что реально вижу» — только для аудита/дебага (`moderation_meta.visible_summary`, обрезан до 300 символов), никогда не UI/цена и не подаётся обратно в промпт. Введён (B-56) как debias-рычаг: модель фиксирует увиденное до того, как подсказка-категория может её заякорить. |

**Про «stock/studio-фото флаг»: такого флага в коде НЕТ.** Модель не помечает и не отклоняет «студийные/сток-фото» как отдельную ось. Ближайшее, что существует, — `best_tryon_photo_type` (`flat_lay/model/other`) и `tryon_available`, и они собираются исключительно для будущей примерки, а не для решения о публикации. Зеркальные селфи **принимаются намеренно** (норма аудитории) и сами по себе не реджектятся (`docs/architecture/moderation.md`, «Известные ограничения»).

**Человек-vs-вещь.** Отдельного «на фото человек» реджекта нет. Промпт прямо велит не считать человека/манекен/отражение отдельной вещью; если гардеробной вещи в кадре нет вообще — это `is_clothing=false` → `WRONG_CATEGORY`. Кадр «вещь надета на человеке» — валиден.

### 5.3 Запрещёнка, в т.ч. бельё (D-56)

Флаг `prohibited=true` (шаг 5 промпта, `_GEMINI_PROMPT` в `backend/app/services/moderation.py`) ставится для:

- **Незаконного / запрещённого к передаче.**
- **Нижнего белья** — трусы, бюстгальтеры, нижние комплекты, корректирующее/эротическое бельё — **и носков**. `prohibited=true` даже для новых с бирками (правило платформы, гигиена).
- **Разрешены и НЕ считаются бельём:** купальники и пляжная одежда, пижамы, халаты, колготки, майки/топы как верхняя одежда.

Дополнительно текст-скрин (Haiku, `_TEXT_PROMPT`) режет по **тексту** объявления: запрещённые товары, попытку увести сделку из приложения, продажу за деньги (телефон/мессенджер/ссылка/цена/«продам»), оскорбления/токсичность — до дорогого vision-вызова. Любой из этих двух путей даёт `REJECT(PROHIBITED)` с процессной (не обвиняющей) формулировкой + ссылкой на Правила сообщества (`REASON_TEXT[PROHIBITED]`).

### 5.4 Что происходит с результатом: ACTIVE / REJECTED / NEEDS_REVIEW

Единый путь записи — `_apply_verdict` (`backend/app/services/moderation_service.py`): `FOR UPDATE` по item'у, мёрдж `moderation_meta` (не перезапись — append-only `attempts[]` и clarify-блок переживают перепроходы), простановка статуса, отправка владельцу WS `item:moderated`.

Статусная машина item'а (`backend/app/models/enums.py`, `ItemStatus`): `PENDING → ACTIVE / REJECTED / NEEDS_REVIEW` (далее по жизненному циклу `ACTIVE → PENDING_ACCEPTANCE → RESERVED → HANDED_OVER`). Итоги модерации:

- **`ACTIVE`** — вещь в ленте. При аппруве вычисляется цена: `Item.condition` = эффективное состояние, `Item.price_points = compute_price_points(base_price_points, condition)`. Эффективное состояние (`_resolve_effective_condition` / `_conservative_condition`): при **высокой** уверенности состояния честно берётся заявленное, но материальное завышение (заявленное на ≥2 ранга выше нейро, `_MATERIAL_GAP = 2`) → цена по нейро-состоянию; при **низкой** уверенности (< порога) — консервативно худшее из {заявленного, нейро}, чтобы сомнение не завысило цену (D-02/D-44). Заявленное состояние (`Item.declared_condition`) неизменяемо; в модель оно **не передаётся**.
- **`REJECTED`** — с машинным `reason_code` (`RejectionReason`, `backend/app/services/moderation.py`):

  | Причина | Recoverable? | UX |
  |---|---|---|
  | `WRONG_CATEGORY` | нет | «Это не похоже на одежду. В SWAP только гардероб.» |
  | `PROHIBITED` | нет | процессная формулировка + ссылка на Правила сообщества |
  | `AMBIGUOUS_MULTIPLE` | **да, one-tap** | «На фото несколько вещей — подскажи, какую отдаёшь» + чипы-лейблы (`clarify_options`) |
  | `CATEGORY_MISMATCH` (D-44/D-53) | **да, one-tap** | «Похоже, категория не подходит — выбери заново» + `suggested_group` / `suggested_category_key`; вариант мисматча в `mismatch_kind` (`zero_match` / `zero_match_text_backs_declared` / `atomic`) |
  | `PHOTO_UNCLEAR` (D-53) | да, перезалить фото | «По фото не разглядеть вещь — посмотри подсказки» + пер-тегные `photo_issues` |

  Recoverable-реджекты позволяют резубмит (`POST /items/{id}/resubmit`) без обязательного нового фото (фото опционально; `PHOTO_UNCLEAR` — исключение, там ждут пересъёмку); лимит попыток `item_max_resubmits = 3`, дневной кап загрузок `items_max_uploads_per_day = 30` (`config.py`).
- **`NEEDS_REVIEW`** — ручная очередь модератора (см. 5.5).

### 5.5 Ручная очередь и off-ramp «fail-to-human»

`NEEDS_REVIEW` — FIFO-очередь (`list_review_queue`, oldest-first) для модератора в CRM `frontend-admin` (D-27). Модератор решает через `manual_approve` (ставит состояние + возможно исправленную категорию, цена — через тот же `compute_price_points`, без дрейфа) или `manual_reject` (перечисленная причина, без записи в журнал баллов — вещь не оценивалась и не холдилась). Обе операции идемпотентны по статусу под `FOR UPDATE` (повтор → 422). Куда попадает вещь в очередь (`backend/app/services/moderation_service.py`):

- модель сама запросила ревью (`needs_manual_review` — пограничная запрещёнка), это **монотонная safety-ось**, её не «отмывает» ни один поздний тир;
- состояние нечитаемо/непригодно к оценке (`UNUSABLE` / непарсибельное → `unpriceable`);
- исчерпание лестницы: `budget_exhausted`, `deadline`, `transient_exhausted`, `provider_error`, нечитаемые фото (`unreadable_photos`), расхождение двух чтений на ≥2 ранга состояния (`tier_disagreement`), анти-петля M0 (`zero_match_repeat`), остаток неопределённого счёта при пустых лейблах (`count_uncertain`);
- **sweeper застрявших PENDING** (`sweep_stuck_pending`, `backend/app/workers/moderation.py`): PENDING дольше 2 часов (`_STUCK_PENDING_HOURS = 2`, задача умерла) → `NEEDS_REVIEW` (`fallback: stuck_pending_swept`), ключ — `meta.pending_since`.

**Принцип off-ramp:** исчерпание пайплайна всегда уводит к человеку, **никогда fail-open** — junk не должен авто-проходить (`_BudgetExceeded` → fail-to-human; docstring `process_item_moderation`). Каждый путь к человеку тегируется `fallback` (телеметрия распределения ручной очереди). Владельческий философский принцип D-53: «лучше больше тратить на модератора, чем отдавать человеку» — поэтому ручная очередь **сужена** (низкая уверенность категории/состояния сама по себе больше не уводит к человеку; она либо recoverable-реджект с подсказкой, либо консервативная цена).

Отдельно: **report → recheck** — эндпоинт-триггер `report_item` (`backend/app/api/items.py`) при пороге `report_remoderate_threshold = 3` уникальных репортёров ставит задачу `remoderate_item`, которая вызывает `process_report_recheck` (`backend/app/workers/moderation.py`): один vision-проход по ACTIVE-вещи; DEMOTE только на явном вердикте (запрещёнка/не-одежда → `REJECTED`, пограничное `needs_manual_review` → `NEEDS_REVIEW`), необоснованная жалоба вещь не снимает и цену не пересчитывает (остаётся `kept`).

### 5.6 Чего модель НЕ определяет

- **Цену.** Цена — не от модели и не от пользователя: `price_points = round(Category.base_price_points × condition_factor)` (D-02, `compute_price_points`). Модель поставляет только состояние (множитель) и подтверждает группу; поле `category_id` от реального провайдера не приходит (остаётся заявленная пользователем категория).
- **Размер.** `Item.size` (D-52) — **пользователь-заявленный, никогда не нейро-выводимый**, чисто описательный/фильтруемый, цену не трогает (`backend/app/models/item.py`, `backend/app/models/enums.py`).
- **Атомарную категорию (~40 штук).** Модель классифицирует только в **10 групп**; тонкий мисматч внутри группы (напр. Юбки↔Шорты) ловит **кодовая** сверка по курируемому лексикону (`_atomic_mismatch` + `category_service`), а не модель. Равноценные пары (Брюки↔Джинсы) намеренно не считаются мисматчем.
- **Заявленное состояние.** Оно в vision-вызов **не передаётся** — санитайзер оценивает состояние независимо (честная сверка, data-minimization).
- **Текст объявления в vision-вызове.** Заголовок/описание никогда не попадают в vision-запрос (архитектурная изоляция prompt-injection, B-53): туда уходят только байты фото + код группы. Текст проверяется отдельными Haiku-вызовами с nonce-fencing.
- **«Сток/студийное фото», «на переделку» и т.п.** — таких осей/статусов в коде нет (см. 5.2 и 5.8).

### 5.7 Пайплайн и приватность

1. Загрузка (`POST /items`, `backend/app/api/items.py::create_item`) — multipart (фото + поля формы). Требуется согласие на трансграничную передачу (`_require_trans_border_consent`; без `user.trans_border_consent` → 422). Фото проходят обработку **до** заливки в S3 (`backend/app/services/images.py::process_image`): валидация реального изображения по декоду Pillow (`Image.open` + `probe.verify()` + проверка `img.format` против whitelist, не по content-type), **strip всего EXIF, включая GPS** (`ImageOps.exif_transpose` → бейк ориентации → `img.info.pop("exif")`, сохранение без `exif=`), ресайз до ≤1200px по длинной стороне, ре-энкод. Лимиты: `max_photos = 5`, `max_photo_bytes = 8 МБ`, `image_max_dimension = 1200`.
2. Создаётся `Item(status=PENDING)` (condition/price = NULL пока модерация не отработала, `backend/app/models/item.py`), в `moderation_meta.pending_since` штампуется время (`item_service`), ставится ARQ-задача `moderate_item(item_id)`.
3. Worker (`backend/app/workers/moderation.py::moderate_item`) вызывает `process_item_moderation`:
   - **Текст-скрин Haiku** первым (для anthropic) → при нарушении сразу `REJECT(PROHIBITED)` до vision.
   - **Vision-лестница** (`_ladder_tail`): **Tier 0** — основное чтение; **Tier 1** — ретраи только транзиентов (`call_with_retries`: timeout/transport/408/429/5xx/malformed; 4xx и refusal `stop_reason=refusal` — permanent, не ретраятся); **Tier 2** — одно focused-перечтение при неуверенном счёте / названном айтеме / низкой уверенности осей; **Tier 3** — человек при исчерпании. Бюджет: `MAX_VISION_CALLS_PER_PASS = 6`, дедлайн `_LADDER_DEADLINE_SEC = 150.0` (сек).
   - Порядок осей решения (D-53): запрещёнка/не-одежда → требование человека (модель) → **M0** (заявленной группы в кадре нет) → мульти-айтем → мисматч группы → **атомик** → **PHOTO_UNCLEAR** → оценка состояния.
4. `_apply_verdict` пишет статус + `moderation_meta` (мёрдж) + `defect_flags` + `presentation_quality`, эмитит аналитику `item_moderated:*`, шлёт владельцу WS `item:moderated`.

**Trans-border / 152-ФЗ (D-05).** За рубеж уходят **только байты фото + код группы** — ни id/телефона/имени/гео, ни заявленного состояния (`docs/architecture/moderation.md`; тела запросов покрыты тестами на отсутствие PII-полей — см. docstring-и `_build_request`). EXIF/GPS снят на шаге 1. Anthropic API — no-train by default. В `moderation_meta` пишется `trans_border: true` для аудита, какие фото ушли.

**Пороги (из `backend/app/core/config.py`).** Общий порог уверенности `moderation_confidence_threshold = 0.80` (порог condition-оси и реджекта group-мисматча); счёт вещей `moderation_count_confidence_threshold = 0.70`; M0 `moderation_no_match_confidence_threshold = 0.70`; показ подсказки `moderation_mismatch_suggest_threshold = 0.75`. Точечные kill-switch'и осей: `moderation_zero_match_enabled`, `moderation_atomic_check_enabled`, `moderation_photo_unclear_enabled` (все `True`).

### 5.8 Реальная шкала состояния и закрытие мифа про «FOR_REPAIR»

**Статуса `FOR_REPAIR` в коде не существует.** Никакого «на переделку», отдельного статуса, «нулевых баллов за ремонтную вещь» или фильтра ленты «на переделку» нет — это галлюцинация.

Реальность (`backend/app/models/enums.py`):

- `ItemCondition` — ровно **4** значения: `NEW > LIKE_NEW > GOOD > FAIR` (порядок в `CONDITION_RANK`). Это единственная шкала состояния, которая может быть записана в `Item.condition` и участвует в цене.
- Модель в ответе оперирует **5** уровнями: `NEW / LIKE_NEW / GOOD / FAIR / UNUSABLE`. **`UNUSABLE` не маппится ни в один `ItemCondition`** (`_CONDITION_MAP` намеренно его не содержит) → результат помечается `unpriceable=True` и вещь не может быть авто-оценена → уходит в focused-перечтение, затем в ручную очередь `NEEDS_REVIEW` (`backend/app/services/moderation.py::_parse_gemini_payload`; `moderation_service.py`). То есть «негодная к передаче» вещь не получает отдельный статус-полку — она либо реджектится, либо уходит человеку, но **не** публикуется автоматически.
- **`FAIR` («вещи с историей»)** — валидное состояние, вещь публикуется как `ACTIVE`, но по умолчанию **держится вне основной колоды ленты**, чтобы не занимать горячие слоты. Возвращается в выдачу тремя путями (`backend/app/api/items.py::feed`, §4 FAIR-гейт): тумблер `include_worn=true` («Показывать и вещи с историей»), явный фильтр по `conditions=FAIR`, или авто-подмешивание, когда свежего (не-FAIR) инвентаря в зоне мало (`feed_fair_blend_min`, soft-degradation до пустой ленты). Это НЕ отдельный статус и НЕ «ремонтный» фильтр — это гейт по значению `ItemCondition.FAIR`.

## 6. Виртуальная примерка (try-on)

Виртуальная примерка позволяет пользовательнице наложить **одну вещь из ленты на своё фото в полный рост** и увидеть, как она сядет, ещё до заявки на вещь. Фича построена на внешнем провайдере **fashn.ai** (image-to-image) за swap-интерфейсом, гейтится согласием на трансграничную обработку и единым пожизненным бесплатным лимитом. Решения: **B-13 / D-37** (сама фича), **D-57** (лимит + fit-группы), **D-46** (consent-override + аффорданс), **D-55** (кредиты/пакеты, будущая монетизация).

### 6.1. Что делает и как устроен вызов

- Пользовательница выбирает вещь в ленте, тапает область бейджа «Примерить» в правом верхнем углу карточки, выбирает фото из галереи → бэкенд накладывает фото вещи на её фото тела и возвращает готовое изображение (`backend/app/api/tryon.py`, эндпоинт `POST /tryon`).
- Вызов **синхронный**: бэкенд отправляет задачу провайдеру и опрашивает статус в том же запросе. В коде отмечено, что это приемлемо на альфа-объёме, а вариант с ARQ + WebSocket — follow-up, если латентность станет проблемой (`backend/app/api/tryon.py`, docstring `run_tryon`).
- Провайдер fashn работает по схеме: `POST /v1/run` → поллинг `GET /v1/status/{id}` до `completed` → скачивание картинки по URL из `output[0]` (`backend/app/services/tryon.py`, класс `FashnTryOnProvider`).

**Провайдеры за интерфейсом `TryOnProvider`** (`backend/app/services/tryon.py`):

| Провайдер | Роль | Поведение |
| --- | --- | --- |
| `StubTryOnProvider` | dev/test-дефолт + prod kill-switch | Возвращает картинку самой вещи обратно (echo), **без зарубежного вызова и без трат** — петля тестируется офлайн |
| `FashnTryOnProvider` | Alpha-провайдер | Реальный вызов fashn.ai image-to-image |

Переключатель — `tryon_provider` (`"disabled"` \| `"fashn"`), это kill-switch. Если выбран `fashn`, но не заданы ключ/endpoint — код падает обратно на стаб, чтобы запрос никогда не отдавал 500 на плохой конфигурации (`make_tryon_provider`, `backend/app/services/tryon.py`).

### 6.2. Модель, режим и стоимость-семантика (кредиты)

Параметры и дефолты — `backend/app/core/config.py`:

| Настройка | Дефолт | Комментарий из кода |
| --- | --- | --- |
| `tryon_provider` | `"disabled"` | kill-switch; dev/test не ходят за рубеж |
| `tryon_endpoint` | `"https://api.fashn.ai"` | base URL или KZ pass-through прокси |
| `tryon_api_key` | `""` | СЕКРЕТ — только через env, не коммитится |
| `tryon_model_id` | `"tryon-max"` | модель fashn (owner, 2026-07-15); откат — `TRYON_MODEL_ID=tryon-v1.6` |
| `tryon_generation_mode` | `"balanced"` | `"fast"` \| `"balanced"` \| `"quality"` (только для tryon-max) |
| `tryon_resolution` | `"1k"` | `"1k"` \| `"2k"` \| `"4k"` — тоже двигает кредиты |
| `tryon_timeout_sec` | `60` | бюджет run+poll; таймаут → ретрай, без списания попытки |
| `tryon_no_train` | `True` | провайдеру запрещено обучаться на фото тела |
| `tryon_free_lifetime` | `10` | бесплатных примерок на юзера (см. 6.3) |
| `tryon_poll_interval_sec` | `1.5` | частота поллинга статуса fashn |

**Кредиты / стоимость** (комментарии `config.py` и `_run_body` в `tryon.py`): для модели `tryon-max` стоимость вызова зависит от режима — `fast/1k` = **1 кредит** (~6 ₽, паритет со старой v1.6), `balanced` = **2 кредита** (~12 ₽), `quality` = **3 кредита**. Разрешение (`1k`/`2k`/`4k`) тоже двигает кредиты. Owner выбрал `balanced`, значит COGS одной примерки ~12 ₽; в коде прямое предупреждение: прайс пакетов D-55 считался от 6 ₽, перед включением продаж пересчитать маржу (или вернуть `fast`). В теле запроса явно проставляется `num_images: 1`, чтобы дефолт-дрейф провайдера не умножил счёт (`_run_body`, `backend/app/services/tryon.py`).

**Две схемы тела запроса** держатся одновременно ради отката одним env-флипом (`_run_body`):
- `tryon-max` (проверка `model_id.startswith("tryon-max")`): `inputs` = `model_image` + `product_image` + `generation_mode` + `resolution` + `num_images:1`; категорию модель определяет сама.
- `tryon-v1.x` (любой другой `model_id`): `inputs` = `model_image` + `garment_image` + `category` (категория передаётся явно, см. 6.4).

Кредиты — это внутренняя стоимостная семантика провайдера/COGS (12 ₽ ≈ 2 кредита), а не пользовательская валюта; для пользователя это выражается только числом «осталось бесплатных примерок». Платные пакеты и внутренний ledger `TryonCredit` — отложенное решение **D-55** (в коде помечено «поглотится ledger'ом D-55 / TryonCredit»); в текущем состоянии продаж нет, только бесплатный лимит.

### 6.3. Лимит: 10 на всю жизнь (D-57)

- Бесплатные примерки — **единый пожизненный лимит на пользователя**, НЕ суточный и НЕ сбрасывается (`tryon_free_lifetime = 10`, комментарий D-57 в `config.py`).
- Счётчик хранится в БД: `users.tryon_used` (переживает рестарты Valkey), а не в кэше.
- Проверка **до** платного вызова: `if user.tryon_used >= tryon_free_lifetime` → `429 tryon_quota_exceeded` с текстом «Бесплатные примерки закончились.» (`backend/app/api/tryon.py`).
- Инкремент — **только после успеха**, атомарным `UPDATE ... tryon_used = tryon_used + 1` (упавший провайдер не тратит попытку). Гонка двух параллельных запросов в худшем случае дарит одну лишнюю бесплатную (`backend/app/api/tryon.py`).
- Стоимость-гард: 10 × ~12 ₽ ≈ **120 ₽ субсидии на юзера** (комментарий D-57 в `config.py`).
- Ответ содержит `remaining_today = max(0, tryon_free_lifetime − used_after)`. Wire-имя поля `remaining_today` сохранено ради совместимости со старыми APK, но **семантика — lifetime**, не суточная (`backend/app/api/tryon.py`; `backend/app/schemas/tryon.py`).

### 6.4. Fit-группы: что примеряется

Примерка доступна только для групп, где она осмысленна (`TRYON_FIT_GROUPS`, `backend/app/services/tryon.py`), зеркалится в мобильном `FIT_GROUPS` (`mobile/src/lib/tryon.ts`, функция `canTryOnGroup`):

**Разрешены (5 групп):** `TOPS`, `BOTTOMS`, `DRESSES`, `OUTERWEAR`, `SWIMWEAR`.

**Исключены** (`_FASHN_CATEGORY` мапится в `auto`, и группа не в fit-set): `KIDS` (owner-запрет — примерка детской вещи на взрослом фото бессмысленна и этически сомнительна), `FOOTWEAR`, `ACCESSORIES`, `BAGS`, `UNDERWEAR_HOME` — обувь/сумки/аксессуары/домашнее «не садятся» (комментарии в `tryon.py` и `mobile/src/lib/tryon.ts`).

Гейт завязан на **type-GROUP** вещи (`Category.group_key`, решение D-44), а не на атомарную категорию. Маппинг группы в грубые категории fashn (`fashn_category` / `_FASHN_CATEGORY`, используется только для схемы v1.x, т.к. tryon-max определяет категорию сам):

| group_key | fashn category |
| --- | --- |
| `TOPS` | `tops` |
| `BOTTOMS` | `bottoms` |
| `DRESSES` | `one-pieces` |
| `OUTERWEAR` | `tops` |
| `SWIMWEAR` | `auto` |
| остальные (`UNDERWEAR_HOME`,`KIDS`,`FOOTWEAR`,`ACCESSORIES`,`BAGS`) | `auto` |

**Серверная перепроверка:** клиентский гейт `canTryOnGroup` обходится прямым `POST /tryon`, поэтому бэкенд повторно проверяет `category.group_key in TRYON_FIT_GROUPS` и иначе отдаёт `422 tryon_not_available` («Эту вещь нельзя примерить виртуально.»). Также проверяется, что вещь `ACTIVE` и с фото, иначе `404 item_unavailable` («Эту вещь уже нельзя примерить.», `backend/app/api/tryon.py`).

**Фото вещи для примерки:** берётся кадр, подсказанный нейромодерацией как лучший для try-on (`moderation_meta.best_tryon_photo_index`, B-05), иначе первое фото (`_best_garment_key`, `backend/app/api/tryon.py`).

### 6.5. KZ-egress (доступ к провайдеру)

- fashn.ai — **зарубежный (US) сервис**, из РФ напрямую может быть недоступен. Вызовы идут через `foreign_client` (`backend/app/core/egress.py`), который при заданном `egress_proxy_url` маршрутизирует httpx через **CONNECT-прокси на VDS в Казахстане** (`backend/app/core/config.py`, `egress_proxy_url`; `backend/app/services/tryon.py`).
- Один и тот же клиент туннелирует и вызов API, и последующее скачивание картинки-результата по динамически возвращённому URL (fashn может отдавать output не с `*.fashn.ai`; хост результата логируется, чтобы видеть, режет ли его squid-ACL прокси).
- CONNECT туннелирует TLS end-to-end → прокси-бокс «никогда не видит ни API-ключ, ни фото» (комментарий `egress_proxy_url` в `config.py`). Пустой `egress_proxy_url` = прямой вызов (dev / если провайдер доступен из РФ).
- Важно (из docstring `tryon.py` + памяти проекта): это **фикс доступности, а не фикс 152-ФЗ** — трансграничная передача (ст.12) остаётся; прокси должен быть pass-through.

### 6.6. 152-ФЗ / consent (фото тела за рубеж)

Фото тела — чувствительные ПД; обработка выстроена как трансграничный кейс (`backend/app/api/tryon.py`, docstring `backend/app/services/tryon.py`):

1. **Согласие.** Реальный гейт в коде — флаг `user.trans_border_consent` (то же согласие, что берётся на входе под нейромодерацию; в коде помечено как «Цель 4 / neuro-moderation»). Нет согласия → `403 trans_border_consent_required` («Чтобы примерить вещь, включи согласие на обработку фото за рубежом.»). По **D-46 (owner override)** примерка едет на **том же входном согласии**, а не на отдельном point-of-use-гранте («не плодить запросы consent»). Легаси-поля/эндпоинт `tryon_consent` / `grantTryOnConsent` (`POST /users/me/tryon-consent`, `mobile/src/api/tryon.ts`) сохранены в коде, но **больше не являются гейтом** (прямой комментарий в `backend/app/api/tryon.py`). Примечание: часть старых комментариев (docstring `api/tryon.py`, config, mobile) всё ещё называет это «Цель 5» — но фактический гейт использует `trans_border_consent`.
2. **Гигиена до вызова.** Фото проходит EXIF/GPS-strip + resize на РФ-стороне до любого зарубежного вызова (`process_image`); превышение `max_photo_bytes` → `422 photo_too_large` («Фото слишком большое. Выбери меньше.»).
3. **ст.18 ч.5.** Обработанное фото сначала кладётся в РФ-хранилище (Timeweb, ключ `tryon-src`), и только потом идёт зарубежный вызов.
4. **Delete-after-fetch.** Сырое фото тела удаляется сразу после получения результата в блоке `finally` — «не хранится дальше одного вызова» (`backend/app/api/tryon.py`; docstring `tryon.py`).
5. **Минимизация payload.** За рубеж уходят только две байтовые строки картинок (вещь + фото тела) + подсказка категории — без id/имени/гео пользователя (docstring `tryon.py`).
6. **No-train.** Заголовок `X-Fashn-No-Train: true` — best-effort; связывающий контроль — DPA на уровне аккаунта (R-08). Prod-guard в `config.py` роняет старт, если провайдер включён (`tryon_provider != "disabled"`) без ключа/endpoint или с `tryon_no_train=false`.
7. **Результат** тоже чувствительные ПД: складывается в приватный бакет (ключ `tryon`), пользователю возвращается **короткоживущий presigned URL** (`schemas/tryon.py`, `TryOnOut.result_url`).
8. **SSRF-guard (QS-M6 / B-65).** URL результата, пришедший от провайдера, проверяется `_assert_safe_output_url`: обязателен HTTPS, IP-литералы в private/loopback/link-local/reserved/multicast-диапазонах отклоняются (защита от metadata/LAN-векторов, т.к. endpoint может быть plaintext KZ-прокси). httpx работает с `follow_redirects=False`, чтобы 3xx не обошёл проверку (`backend/app/services/tryon.py`).

**Аналитика (D-60):** серверные события `tryon_started` (коммитится до платного вызова), `tryon_failed` (с `error_code`), `tryon_succeeded` (с `duration_sec`). В props **никогда** не попадает ключ/URL фото (`backend/app/api/tryon.py`). Клиент отдельно шлёт `client:tap` с `target: 'tryon_open'` (открытие шторки) и `client:tryon_viewed` (результат показан) через `track` (`mobile/src/components/feed/TryOnSheet.tsx`).

**Коды ошибок:** `403` (нет согласия), `429` (лимит исчерпан), `422` (нельзя примерить / фото велико), `404` (вещь недоступна), `502 tryon_failed` (сбой провайдера/таймаут/непригодный результат — «Не получилось примерить. Попробуй ещё раз.», `TryOnError`, `backend/app/services/tryon.py`). Поллинг ограничен wall-clock-бюджетом `tryon_timeout_sec` (~60 c), по 10 c на запрос, с каденсом `tryon_poll_interval_sec` (1.5 c); статусы `failed`/`canceled`/пустой output/таймаут → `TryOnError`.

### 6.7. Где в UI

**Бейдж на карточке** (`mobile/src/components/feed/TryOnBadge.tsx`, монтируется в `mobile/src/components/feed/SwipeCard.tsx`):
- Премиальная «пилюля» в правом верхнем углу карточки (`top: 22, right: 14`): текст «Примерить» + иконка рубашки (`shirt-outline`) + анимированный shimmer из звёздочек (тёплый peach-акцент `#f5c6a6`).
- Показывается **только** для вещей fit-групп: `canTryOnGroup(item.group_key) ? <TryOnBadge /> : null` (`SwipeCard.tsx`).
- Бейдж чисто визуальный (`pointerEvents="none"`): тап ловит жест колоды. В коде помечен как «D-46 — будущая платная фича»; reduce-motion замораживает мерцание.

**Тап-зона** (`mobile/src/components/feed/SwipeDeck.tsx`): верхняя правая область карточки — полоса высотой `TRYON_HIT_H = 62px` и шириной `TRYON_HIT_W = 148px` (проверка `e.y < TRYON_HIT_H && e.x > cardW − TRYON_HIT_W`); тап в неё вызывает `onTryOn(item)` → открытие шторки. Зона включена только когда `canTryOn` и карточка активна.

**Шторка примерки `TryOnSheet`** (`mobile/src/components/feed/TryOnSheet.tsx`, монтируется в `mobile/src/screens/feed/FeedScreen.tsx`):
- BottomSheet на 86% высоты, поверх колоды (колода не листается).
- Флоу: тап «Примерить на себе» → выбор фото из галереи (`expo-image-picker`) → HEIC из iOS-галереи перекодируется в JPEG (`assetToJpegFile`, бэк принимает только JPEG/PNG) → `POST /tryon` → показ результата.
- Стадии `idle` / `busy` / `done`. В busy — оверлей «Накладываем вещь…» со спиннером. Результат — с пинч-зумом (`PinchZoom`) и чипом «Примерка»; заголовок меняется на «Вот как это на тебе».
- Подсказка в idle: «Чтобы вещь села точно: фото в полный рост, анфас, при хорошем свете.» Кнопка в done — «Другое фото» (повторная примерка).
- Показ остатка: «Осталось бесплатных примерок: N.» (из `remaining_today`) + «Твоё фото обрабатывается и сразу удаляется — не хранится.»
- Ошибки рендерятся **инлайн** в шторке (toast под модалкой был бы невидим). 403/429 показывают дружелюбный текст с бэка.
- **Нет отдельного шага consent** (D-46): недостающее согласие всплывает как бэкендовский 403-тост, а не инлайн-consent-шторка.
- Если у вещи `tryon_photo_ok === false` — примечание «Фото вещи не студийное — примерка может быть неточной» (винит фото, не владельца; кнопку не блокирует).

**Контракт эндпоинта:** `POST /tryon`, multipart (`item_id` form-поле + `file` — фото тела); ответ `TryOnOut { result_url: str, remaining_today: int }` (`backend/app/schemas/tryon.py`; TS-зеркало `mobile/src/types/tryon.ts`, `TryOnResult`).

## 7. Лента и алгоритм ранжирования

> Источник: `backend/app/api/items.py` (эндпоинт `GET /items/feed`), `backend/app/services/feed_ranking.py` (чистые функции скоринга), `backend/app/workers/feed_ranking.py` (воркер пересчёта), `backend/app/core/config.py` (все веса/пороги), `docs/architecture/feed-algorithm.md` (спека), мобилка — `mobile/src/screens/feed/FeedScreen.tsx`, `mobile/src/components/feed/SwipeDeck.tsx`, `mobile/src/components/feed/FeedFilterSheet.tsx`.
>
> Все числа ниже — реальные дефолты из `config.py`; это стартовые значения, калибруемые телеметрией без миграции. Общий принцип документа: «лучшее — сверху, хлам — на дно и на выход» (`feed-algorithm.md` §1).

### 7.1. Конвейер построения ленты

Один запрос `GET /items/feed` (`items.py`, функция `feed`) проходит стадии в фиксированном порядке:

1. **Жёсткий фильтр** — кто вообще попадает в колоду (гео + статус + исключения).
2. **Ранжирование** — сортировка по материализованному `Item.feed_score` (keyset-пагинация).
3. **ε-разведка** — на первой странице подмешиваются мало-показанные вещи.
4. **Персонализация** — within-page re-rank по любимым категориям зрителя.
5. **Буфер показов** — инкремент счётчика impressions по реально отданным карточкам.

Флаг `feed_ranking_enabled` (`config.py`, дефолт **`True`**) — kill-switch: `True` → ранжирование по `feed_score`; `False` → хронологический фолбэк `ORDER BY id DESC` (`items.py`, ветка `else`). Флаг оставлен только как rollback-рычаг (`feed-algorithm.md` §11).

### 7.2. Гео-фильтр (район + соседний)

- Набор районов вычисляет `feed_districts(user.district)` (`backend/app/services/geo.py`): это `[свой район, *соседние районы]` из таблицы смежности `_ADJACENCY`. На **city-level** (альфа) у названия города нет кольца соседей, поэтому возвращается просто `[город]` — лента по всему городу (`geo.py`, docstring `feed_districts`).
- Если у пользователя нет района (`user.district is None`) — `feed_districts` возвращает `[]`, и эндпоинт немедленно отдаёт пустую ленту (`items.py`, `if not districts: return []`).
- На карточке вместо точных координат — бакет расстояния `distance_bucket(...)` → `"own"` (тот же район) либо `"neighbor"` (`geo.py`). Точные `lat/lon` в `FeedItemRead` не сериализуются вообще (в схеме таких полей нет).

### 7.3. Жёсткий фильтр (`base_where` в `items.py`)

Обязательные условия попадания в колоду (`items.py`, список `base_where`):

| Условие | Смысл |
|---|---|
| `Item.status == ACTIVE` | только прошедшие модерацию; `PENDING`/`PENDING_ACCEPTANCE`/`RESERVED`/`NEEDS_REVIEW`/`CHARITY_PENDING`/терминальные исключены статус-фильтром (enum `ItemStatus`) |
| `Item.owner_id != user.id` | не своя вещь |
| `Item.district.in_(districts)` | свой + соседние районы (см. 7.2) |
| `~skipped` | исключить свайпнутые влево — `exists()` по `SwipeLeft(user_id, item_id)`, **перманентный скип** (`items.py`, переменная `skipped`) |
| `~blocked` | D-63: блокировка в любую сторону симметрично и молча прячет вещи пары друг от друга (`user_block_service.pair_blocked_clause`) |
| `Item.id.notin_(shown_explore_ids)` | исключить уже показанные на page-1 explore-карты этой сессии (см. 7.8) |

Важная деталь механики: **свайп вправо = «в избранное» (favorite), и НЕ прячет вещь из ленты** — избранное остаётся видимым по замыслу (D-18; комментарий «favorites stay visible by design» в `items.py`). Из ленты вещь убирает только свайп влево (`SwipeLeft`).

### 7.4. Пользовательские фильтры (аддитивные)

Все фильтры — это дополнительные AND-условия поверх `base_where`, они не заменяют базовый охват (фильтр не может вытащить вещь из чужого района или не-ACTIVE) (`items.py`, docstring `feed`):

| Query-параметр | Тип | Клауза |
|---|---|---|
| `category_ids` | `list[int]` | `Item.category_id.in_(...)` |
| `groups` | `list[str]` | `Category.group_key.in_(...)` (D-44) |
| `conditions` | `list[ItemCondition]` | `Item.condition.in_(...)` |
| `sizes` | `list[ItemSize]` | `Item.size.in_(...)` (D-52, OR внутри, AND с остальным) |
| `include_worn` | `bool` | тумблер FAIR (см. 7.5) |

- **SWAP Kids (D-58):** детские вещи не замешаны в общую ленту — при отсутствии явного `groups`-фильтра добавляется `Category.group_key != "KIDS"`. Клиент детского режима шлёт `groups=['KIDS']`, что снимает исключение (`items.py`). На мобиле это отдельный **режим** ленты, а не фильтр (`FeedScreen.tsx`, стор `useFeedMode`).
- **Защита от abuse (QS-L10, B-65):** каждый repeated-массив фильтров обрезается до `_MAX_FILTER_VALUES = 50` перед превращением в SQL `IN(...)` (`items.py`).
- `limit` зажат в диапазон **1..50**, дефолт **20** (`items.py`, `limit = min(max(limit, 1), 50)`).

### 7.5. FAIR / «вещи с историей» гейт (§4)

FAIR (поношенное) по умолчанию **держится вне колоды**, чтобы не занимать «горячие слоты», но это не бан (`items.py`, `feed-algorithm.md` §4):

- FAIR возвращается, если: включён `include_worn`, ИЛИ `FAIR` явно в фильтре `conditions`, ИЛИ **тонкий инвентарь** → авто-подмешивание.
- Логика авто-подмешивания: если `feed_fair_blend_min > 0` (дефолт **12**) и FAIR не запрошен, эндпоинт считает `fresh_count` — число не-FAIR ACTIVE-вещей в текущем охвате. Если `fresh_count >= 12` → добавляется `Item.condition != FAIR` (толстый инвентарь → FAIR прячется). Если меньше — FAIR остаётся в колоде (мягкая деградация до пустоты) (`items.py`).
- `fresh_count` только убывает по мере свайпов (растут скипы), поэтому раз подмешанный FAIR остаётся подмешанным — без переключения посреди прокрутки (`items.py`, комментарий).
- Мобилка: в `FeedFilterSheet.tsx` FAIR — **не** чип состояния (отфильтрован `conditionOptions.filter(o => o.value !== 'FAIR')`), а тумблер **«Показывать и вещи с историей»** с подписью «Увидишь чуть больше вариантов рядом», без формулировок «осторожно».

### 7.6. Ранжирование — материализованный `feed_score`

Каждая ACTIVE-вещь имеет `Item.feed_score` (`Float`), по которому сортируется колода. Модель — **points-budget** (не z-score): каждый сигнал ограничен диапазоном и умножается на вес (`feed_ranking.py`, `compute_feed_score`; `feed-algorithm.md` §3).

Формула (`compute_feed_score`), веса из `config.py`:

| Сигнал | Вклад | Параметры (`config.py`) |
|---|---|---|
| Свежесть | `+35 · 2^(−age_h/30)` | `feed_w_fresh=35`, `feed_fresh_halflife_h=30` |
| Состояние (offset) | NEW `+15` / LIKE_NEW `+10` / GOOD `0` (baseline) / FAIR `−30` | `feed_cond_new/like_new/fair` |
| Презентация фото | `+15 · presentation_quality[0..1]`; NULL → 0 | `feed_w_photo=15` (Layer 2, нейро) |
| Спрос-favorite | `+10 · min(shrunk/0.35, 1)`, Beta-сжатие | `feed_w_fav=10`, α=3, β=17, saturation 0.35 |
| Спрос-request | `+15 · min(shrunk/0.08, 1)`, Beta-сжатие | `feed_w_req=15`, α=0.6, β=14.4, saturation 0.08 |
| Отказы (влево) | `−40 · min(WilsonLB/0.50, 1)`, **только при `impressions ≥ 20`** | `feed_w_rej=40`, `feed_rej_min_impressions=20`, saturation 0.50 |
| Репутация отдающего | `+10 · norm · trust`, **только при `deal_denom ≥ 3`** | `feed_w_rep=10`, `feed_rep_min_deals=3` |
| Застой (staleness) | `−30 · ramp(age_h)`, линейная рампа 0 на 72ч → 1 на 168ч | `feed_w_stale=30`, `feed_stale_start_h=72`, `feed_stale_full_h=168` |
| Фрод | `−15`, если `owner_banned_until > now` (D-21/D-22) | `feed_fraud_penalty=15` |

Детали, важные чтобы не выдумать:

- **Спрос сглажен Beta-байесом:** `_shrunk_rate = (count + α)/(impressions + α + β)` — неизвестная вещь тянется к приору, а не к 0 (`feed_ranking.py`).
- **Отказы — Wilson-95% нижняя граница** (`_wilson_lb`, z=1.96), плюс жёсткий гейт `impressions ≥ 20`: ниже порога штраф = 0 (`feed_ranking.py`, `compute_feed_score`).
- **Newcomer-floor репутации:** `norm = (owner_rating − 1)/4`, `trust = deals/(deals + 3)`; гейт именно на **числе сделок** (`deal_denom ≥ 3`), не на `rating` — до первой сделки `User.rating` = дефолт 5.0 (`feed_ranking.py`, комментарий). `deal_denom` считает воркер как число сделок, дошедших до AGREED (`Deal.accepted_at IS NOT NULL`) с владельцем-стороной (`workers/feed_ranking.py`, `denom_rows`).
- **Скор невидим отдающему (ux hard-rule §3):** `feed_score`, ранг, `left_count`, доля отказов физически не входят в `FeedItemRead` (`items.py` — поля карточки: id, title, photos, photo_blurhashes, price_points, condition, size, defect_flags, condition_note, distance_bucket, category_name, group_key, tryon_photo_ok, owner_*). Курсор — id вещи, `feed_score` резолвится сервером.

### 7.7. Пагинация (cursor / keyset)

- Клиент шлёт `?cursor=<last_item_id>&limit=20` — тот же контракт, что и раньше; мобилка не знает про `feed_score` (`items.py`; `FeedScreen.tsx`, `cursor.current = first.at(-1)?.id`).
- **Ранжированный режим:** keyset по паре `(feed_score, id)`. Сервер резолвит `feed_score` курсорной вещи (`SELECT Item.feed_score WHERE id = cursor`), затем `WHERE tuple_(feed_score, id) < (cursor_score, cursor)`, `ORDER BY feed_score DESC, id DESC LIMIT limit`. Если курсорная вещь исчезла (`feed_score is None`) → возвращается пустой список = конец ленты (`items.py`).
- **Хронологический фолбэк:** `WHERE id < cursor`, `ORDER BY id DESC` (`items.py`, ветка при выключенном флаге).
- Мобилка: `SwipeDeck` дергает `onNeedMore` когда до конца деки остаётся `PREFETCH_AT = 5` карточек (`SwipeDeck.tsx`); `loadMore` в `FeedScreen` подгружает следующую страницу и ставит `exhausted` при пустом ответе. Есть generation-guard `loadSeq` (QS-M16): устаревший in-flight fetch от прошлого фильтра отбрасывается (`FeedScreen.tsx`). Смена фильтра/города/режима сбрасывает курсор через полный reset-путь `setItems(null) → load()`.

### 7.8. ε-разведка и cold-start (§7)

- **ε-greedy только на первой странице** (`cursor is None`): резервируется `explore_slots = round(feed_explore_epsilon · limit)` слотов, `feed_explore_epsilon = 0.15` (`items.py`).
- Explore-вещи берутся **отдельным случайным запросом** (`ORDER BY func.random()`), критерий — `Item.impressions < feed_explore_impr_ceiling` (дефолт **5**), исключая уже отобранные id. Этот запрос никогда не трогает keyset ORDER BY (`items.py`).
- `feed_ranking.mix_explore` вмешивает их равномерно, но **последний слот страницы гарантированно остаётся ранжированной вещью** — чтобы её id остался валидным keyset-курсором (`feed_ranking.py`, инвариант в docstring).
- Показанные explore-id запоминаются в Valkey-множестве `feed:shown_explore:{user_id}` (`swipe_service.explore_shown_key`) с TTL `feed_explore_shown_ttl_sec = 3600`; исключаются из **каждого** последующего запроса ленты, иначе keyset следующей страницы переотобрал бы их (дубли, QS-H2). `reclaim` из «Пропущенного» делает `SREM` из того же множества по тому же ключу `swipe_service.explore_shown_key` — сам вызов `SREM` живёт в `api/swipes.py` (эндпоинт reclaim).
- **Cold-start seed:** при флипе вещи в ACTIVE `feed_score` сразу засеивается `freshness_seed(settings, condition, presentation_quality)` = `feed_w_fresh + condition_offset + photo_term` (`backend/app/models/lifecycle.py`, `_stamp_lifecycle`; `feed_ranking.py`, `freshness_seed`) — свежак стоит высоко ещё до первого тика воркера.

### 7.9. Персонализация (Слой 4, `feed_w_pers`)

- `feed_ranking.personalize` — **within-page re-rank**: сортирует `rows[:-1]` по `feed_score + feed_w_pers · affinity[group]`, но **последнюю строку оставляет на месте** (это валидный keyset-хвост) → членство страницы и курсор остаются feed_score-driven, фильтр-пузырь ограничен одной страницей (`feed_ranking.py`, `personalize`). No-op на <3 строках. `feed_w_pers = 12` (0 отключает).
- Аффинность зрителя `_affinity_by_group`: из его вовлечённости (`Favorite` + `Deal.receiver_id`), сгруппированной по `Category.group_key`, нормированной так, что топ-группа = 1.0; пусто для cold-start зрителя (`items.py`). Кэшируется в Valkey `feed:affinity:{user_id}` на `feed_pers_cache_ttl = 120` сек, best-effort (`items.py`, `_affinity_cached`).
- Применяется на **каждой** странице, после `mix_explore` (`items.py`).

### 7.10. Буфер показов (impressions)

- При выдаче страницы (только при включённом ранжировании) эндпоинт best-effort делает `HINCRBY feed:impressions:pending {id} 1` по реально отданным карточкам (`items.py`, `_buffer_impressions`). Обёрнуто в try/except — Valkey down не роняет ленту.
- `impressions` — знаменатель долей спроса/отказов и критерий разведки (`feed_ranking.py`).

### 7.11. Воркер пересчёта (`workers/feed_ranking.py`)

**`recompute_feed_scores`** — ARQ-cron **каждые 5 минут** (`workers/worker.py`, `cron(recompute_feed_scores, minute=set(range(0,60,5)))`). Порядок шагов важен (`workers/feed_ranking.py`, docstring):

1. **`flush_impressions`** — атомарно `RENAME pending→flushing`, добавляет дельты в `Item.impressions`, удаляет `flushing`. Новые показы копятся в свежем `pending` пока идёт слив.
2. **`autohide_rejected`** (§5) — «толпа сама модерирует»: ACTIVE → `NEEDS_REVIEW`, если `impressions ≥ 20` И `left_count ≥ feed_autohide_min_unique (8)` И `WilsonLB(left_count, impressions) ≥ feed_autohide_wlb (0.60)`. `left_count` дедуплен 1/юзер по PK `SwipeLeft` — это и есть число уникальных свайпнувших влево, бригаду из 5 фейков не хватит. Молча для владельца, идемпотентно (скрытая вещь уже не ACTIVE).
3. **`rescore`** — **единственный писатель `feed_score`**: пересчитывает `compute_feed_score` для всех ACTIVE-вещей одним bulk-UPDATE по PK. Идемпотентно (чистая функция от состояния + `now()`).

**`heal_feed_counters_cron`** — ночью **03:15** (`worker.py`): set-based пересчёт `favorite_count/left_count/request_count` из источников (`favorites`/`swipe_lefts`/`deals`), дрейф ограничен сутками. При пересчёте favorite действует **демпфер ×0.5** (`feed_favorite_young_damp`) для аккаунтов моложе `feed_heal_young_hours (72ч)` **без ни одной принятой сделки** (`accepted_at IS NOT NULL`, т.е. дошедшей до AGREED) — анти-фейк-ферма (`workers/feed_ranking.py`, `_HEAL_FAVORITE_SQL`).

**`offer_handoff_cron`** (§6 off-ramp, D-51) — ночью **03:30**: флажит `needs_handoff` на ACTIVE-вещах с **нулевым откликом** (`favorite_count == 0 AND request_count == 0`), простоявших `≥ handoff_offer_days (7)` дней с `max(activated_at, handoff_offered_at)`, под капом `handoff_offer_max_count (2)`. Только флаг + WS `item:handoff_offer` владельцу; **никогда не авто-снимает** вещь — выбор (charity/keep/remove) делает владелец тапом через `POST /items/{id}/handoff` (`items.py`, `respond_handoff`).

### 7.12. Жалоба → авто-ре-модерация (§6, `POST /items/{id}/report`)

Не «смотритель»: уникальные жалующиеся копятся в Valkey-множестве; при `report_remoderate_threshold = 3` различных репортёров один раз за окно (`report_dedup_ttl_sec = 604800` = 7д, fired-guard `SET NX`) ставится задача повторной нейромодерации (`items.py`, `report_item`). Дневной кап на юзера — `report_max_per_user_per_day = 20` (`enforce_report_quota`). IDOR-safe: своя/не-ACTIVE вещь → 404. Чистая ре-проверка оставляет вещь ACTIVE.

### 7.13. Мобильная колода (`SwipeDeck.tsx`, `FeedScreen.tsx`)

- Tinder-стиль: активная карточка сверху, следующая — статично позади (тот же компонент, keyed по `item.id` → без ремоунта при продвижении курсора) (`SwipeDeck.tsx`).
- Свайп вправо = `'take'` = **избранное без холда баллов** (`swipeRight`, D-18); свайп влево = `'skip'` = перманентный скип (`swipeLeft`) (`FeedScreen.tsx`, `onSwipe`). Оба — fire-and-forget, идемпотентны.
- **Undo одного уровня** (ux-gate R-6): `take` → un-favorite (`removeFavorite`), `skip` → `reclaimMissed` (`FeedScreen.tsx`, `onUndo`; `SwipeDeck.tsx`, `onUndoPress`).
- Пустые состояния: нет города → EmptyState «Не вижу твой город»; фильтры без результата → «Пока пусто с такими фильтрами» (сброс); Kids без результата → «Детских вещей рядом пока нет» + выход из режима; обычная пустая → «В твоём городе пока тихо»; конец деки → «Ты пересмотрела всё рядом» + мост «Отдать вещь» на таб раздачи (`FeedScreen.tsx`, `SwipeDeck.tsx`).

### 7.14. Аналитика ликвидности

Первая страница ленты (`cursor is None`) эмитит серверное событие `feed_loaded` с `feed_mode` (`kids`/`all`) — знаменатель конверсии «лента→свайп» (D-60, `items.py`, `analytics.emit`). Клиент дополняет событиями `client:feed_opened`, `client:deck_exhausted`, `countSwipe` (`FeedScreen.tsx`, `SwipeDeck.tsx`). Главная метрика, под которую заточены константы распада (72ч/168ч) — **% вещей, забранных за 72 часа** (`feed-algorithm.md` §0).

## 8. Безопасность и доверие: блокировки, жалобы, консент

Раздел описывает три механики доверия и безопасности, реализованные в коде: блокировку пользователя пользователем, жалобы на пользователя с очередью модерации в CRM, и согласия по 152-ФЗ вместе с удалением аккаунта. Всё, что ниже, зафиксировано в реальных файлах бэкенда и мобильного клиента; фичей, эндпоинтов и полей, которых нет в коде, здесь нет.

### 8.1. Блокировка пользователя (D-63, Play UGC)

Модель `UserBlock` (`backend/app/models/user_block.py`) — это направленная строка «кто кого заблокировал»: поля `blocker_id` и `blocked_id` (оба FK на `users.id` с `ondelete="CASCADE"`), плюс уникальное ограничение `uq_user_block_pair` на пару `(blocker_id, blocked_id)`. Одна блокировка на пару; повторная блокировка идемпотентна (`ON CONFLICT DO NOTHING`).

**Направление хранится, но применяется симметрично и молча.** Enforcement описан в `backend/app/services/user_block_service.py`:

- Функция `pair_blocked_clause(user_id, other)` — это `EXISTS` по `user_blocks` в **любом из двух направлений** между парой. Она встраивается в WHERE ленты (исключает вещи заблокированного из выдачи в обе стороны) и вызывается в публичных эндпоинтах.
- `pair_blocked(session, a, b)` — булев helper поверх того же условия.

Что именно скрывает блокировка (проверено по `backend/app/api/users.py`):

| Поверхность | Поведение при блокировке в любом направлении | Файл |
| --- | --- | --- |
| Лента свайпов | вещи пары исключаются из выдачи друг другу (`pair_blocked_clause` в WHERE ленты) | `user_block_service.py` |
| `GET /users/{user_id}/public` | тот же 404, что для несуществующего/скрытого профиля (`public_profile`, строка ~117) | `api/users.py` |
| `GET /users/{user_id}/items` | тот же 404 (`public_user_items`, строка ~157) | `api/users.py` |

**Взаимность и анти-энумерация.** Блокировка в любую сторону закрывает доступ обоим, но клиенту никогда не сообщается «кто кого заблокировал»: используется тот же 404, что и для скрытого профиля (`public_hidden`), поэтому по ответу нельзя установить факт блокировки (комментарии в `user_block_service.py` строки 3–6 и `api/users.py` строки 112, 152).

**Что блокировка НЕ делает.** Живые сделки и их чат намеренно не трогаются: нет авто-отмены, нет release холда (комментарии `user_block_service.py` строки 6–8, `user_block.py` строки 5–7, ссылка на BA FR-1.3/1.5). Причина в коде — блокировка не должна оставить «зависший» холд или сорвать назначенную встречу.

Эндпоинты и их поведение (`backend/app/api/users.py`):

- `POST /users/{user_id}/block` → 204. Самоблокировка → 422 `self_block`; 404 только для реально несуществующего id — скрытый (`public_hidden`) или soft-deleted пользователь остаётся блокируемым («спрятался ≠ неприкосновенен», `_require_target`); повторная блокировка → снова 204.
- `DELETE /users/{user_id}/block` → 204, идемпотентно (отсутствие строки — тоже 204, «нечего раскрывать»).
- `GET /users/me/blocked` → список `BlockedUserRead` (`id`, `name`, `avatar_url`), **только исходящее направление** — кто заблокировал МЕНЯ, не раскрывается; сортировка «новые сверху» (`list_blocked`, `ORDER BY UserBlock.id DESC`).

**Мобильный клиент.** Точка входа для блокировки — экран чужого профиля `mobile/src/screens/profile/PublicProfileScreen.tsx`: кнопка вызывает `Alert.alert('Заблокировать?', ...)` с текстом «Вы перестанете видеть вещи и профили друг друга. Текущие сделки и их чаты продолжат работать. Разблокировать можно в своём профиле.» После успеха лента обновляется bump-сигналом. Управление блокировками — экран `mobile/src/screens/profile/BlockedUsersScreen.tsx`: минимальный список (аватар/имя + «Разблокировать»), без истории причин; пустое состояние поясняет, что блокировать можно из профиля участника. Это выход из случайной блокировки, а не журнал.

### 8.2. Жалобы на пользователя (D-63, Play UGC)

**Причины жалобы — фиксированный enum**, не свободный текст (`backend/app/models/enums.py`, `UserReportReason`), чтобы очередь CRM была сортируемой, а мобильный пикер зеркалил его 1:1:

| Enum-значение | Подпись в мобильном UI (`ReportUserSheet.tsx`) |
| --- | --- |
| `HARASSMENT` | Оскорбления или домогательства |
| `SCAM_NO_SHOW` | Обман или срыв встречи |
| `INAPPROPRIATE_PROFILE` | Неприемлемый профиль |
| `SPAM` | Спам или реклама |
| `FAKE_ACCOUNT` | Фейковый аккаунт |
| `OTHER` | Другое |

**Модель `UserReport`** (`backend/app/models/user_report.py`): `reporter_id`, `reported_user_id` (оба FK CASCADE), `reason` (enum), `note` (Text). Свободный текст `note` ограничен 280 символами на уровне API (`UserReportIn`, `Field(max_length=280)` в `backend/app/schemas/user.py`) и **обязателен для причины `OTHER`** (иначе 422 `note_required`). Есть опциональный якорь `source_deal_id` (FK на `deals` с `ondelete="SET NULL"`) — но он определён **только в модели**, **не входит в схему/тело мобильной жалобы** (`UserReportIn` его не содержит), зарезервирован под будущую точку входа с экрана сделки. Целевого пользователя можно жаловать, даже если он скрыт (`public_hidden`) или soft-deleted («спрятался ≠ неприкосновенен»).

**Эндпоинт `POST /users/{user_id}/report` → 204** (`backend/app/api/users.py`, `report_user`). Требует `ActiveUser` — временно забаненный (D-22) не может флудить очередь модерации. Порядок обработки (важен, зафиксирован в коде):

1. **Валидация первой** (`validate_report`): саможалоба → 422 `self_report`; несуществующий id → 404; для `OTHER` пустая заметка → 422 `note_required`. Отклонённый запрос не тратит ни окно дедупа, ни дневной бюджет.
2. **Дедуп 24 часа на пару** через Valkey `SET NX` (ключ `user-report:cooldown:{reporter}:{target}`, TTL 86 400 с). Повтор на того же человека внутри окна — **тихий 204 без новой строки**.
3. **Дневная квота** `enforce_user_report_quota` (`backend/app/core/ratelimit.py`): лимит `report_user_max_per_day = 10` жалоб в сутки на репортёра (UTC-день, ключ `user-report:quota:{user_id}:{day}`), превышение → 429 `report_quota_exceeded`. При 429 только что установленный ключ пары откатывается (`redis.delete`), чтобы завтрашний повтор не проглотился окном, которое так и не породило строку.

**Что триггерит жалоба.** Жалоба на пользователя просто **добавляет строку в очередь CRM для живого модератора** (`create_report`) — платного фанаута нет (в отличие от жалоб на *вещь*, где `report_remoderate_threshold = 3` уникальных репортёра запускают платную нейро-перепроверку; это отдельный механизм в `ratelimit.py`, к жалобам на пользователя не относится). **Автобана по порогу количества жалоб на пользователя в коде нет** — вердикт выносит модератор вручную.

**Очередь CRM** (`list_reports` / `resolve_report` в `user_block_service.py`):

- Сортировка: сначала цели с **бо́льшим числом уникальных репортёров** (`reporter_count` = `count(distinct reporter_id)` — сигнал реальной проблемы, устойчивый к «бригаде» одного человека), затем новые жалобы (`ORDER BY reporter_count DESC, UserReport.id DESC`). Открытые = `resolved_at IS NULL`.
- **Вердикт модератора — enum `UserReportResolution`**: `DISMISSED`, `WARNED`, `BANNED`. Разрешение одноразовое: повторное разрешение уже закрытой жалобы → 409 `already_resolved`.
- `BANNED` переиспользует существующий механизм временного бана D-22: `User.banned_until = now + fraud_ban_days`, где `fraud_ban_days = 30` (`backend/app/core/config.py`) — новый флаг не заводится.

**Мобильный клиент.** Жалоба подаётся через bottom-sheet `mobile/src/components/profile/ReportUserSheet.tsx` (открывается с экрана чужого профиля `PublicProfileScreen.tsx`). Причина обязательна (radio-список из enum выше); поле заметки показывается только для «Другое», и там кнопка «Отправить жалобу» активна лишь при `note.trim().length >= 5` (ограничение клиента; сервер требует непустую заметку для `OTHER`). Копия сдержанная: «Жалобу рассмотрит модератор. Что случилось?» — без обещаний результата; после отправки тост «Жалоба отправлена модератору.».

### 8.3. Согласие 152-ФЗ (консент, D-28 / B-08)

**Модель `UserConsent`** (`backend/app/models/user_consent.py`) — **append-only аудит-запись**: одна строка на событие согласия (регистрация, повторное согласие при смене версии), никогда не обновляется и не удаляется. Поля:

| Поле | Назначение |
| --- | --- |
| `consent_version` | версия принятых условий |
| `phone_pd`, `geo_pd`, `trans_border`, `age18`, `tos`, `tryon` | по-целевые булевы флаги (какие именно цели субъект принял) |
| `doc_hash_pp`, `doc_hash_tos` | SHA-256 текста Политики / Пользовательского соглашения на принятой версии |
| `platform` | `'android' \| 'ios' \| 'web'` (аудит) |
| `created_at` | серверный `now()` — авторитетная метка времени фиксации |

`user_id` в аудите — FK с `ondelete="SET NULL"` (а не CASCADE): **аудит согласия переживает удаление аккаунта** и даже физическую вычистку строки пользователя (12 мес, D-32) — по-целевые флаги, doc-hash и метка времени остаются как доказательство законной обработки (ст.9).

**Денормализованный снимок** на самом пользователе (`backend/app/models/user.py`): `consent_given_at`, `consent_version` — последнее зафиксированное согласие. Признак `consent_required` вычисляется в `_user_read` (`api/users.py`) как «нет согласия на файле ИЛИ версия устарела» (`consent_given_at is None or consent_version != settings.consent_version`). Текущая версия — `consent_version = "1.0"` (`config.py`); MAJOR-бамп заставляет пере-согласиться.

**Какие цели согласия существуют и что они гейтят** (комментарии в `user.py` и `api/users.py`):

- **`phone_pd` — телефон/аккаунт.** Только для аудита: телефон обрабатывается на договорном основании (ст.6 ч.1 п.5), а не по согласию, поэтому эту галочку показывают «для прозрачности», но она **не блокирует** продолжение.
- **`age18` + `tos` — обязательны для продолжения.** Без них `submit_consent` возвращает 422 (`age_required` / `tos_required`).
- **`geo_pd` / `User.geo_consent` (ст.9) — по желанию.** Гейтит запись точных координат `lat/lon` в профиль: `PATCH /users/me` при попытке записать GPS без `geo_consent` → 422 `geo_consent_required`. Ручной выбор района/города (D-17, `SUPPORTED_CITIES`) — это geo-denied фолбэк, он разрешён без geo-согласия.
- **`trans_border` (ст.12) / `User.trans_border_consent` — по желанию, но гейтит публикацию.** Согласие на трансграничную передачу фото вещей во внешний (зарубежный) сервис модерации; без него загрузка вещи заблокирована (комментарий `user.py` строки 53–57).
- **`tryon` / `User.tryon_consent` (Цель 5, B-13/D-37) — отдельная трансграничная цель для примерки.** Фото тела чувствительно и отделено от модерации фото вещей. Собирается **в точке использования**: `POST /users/me/tryon-consent` при первом тапе «Примерить», флип `User.tryon_consent`, после чего разрешён `POST /tryon` (`submit_tryon_consent` в `api/users.py`; схема `TryOnConsentIn` содержит только опциональный `platform`, без по-целевых флагов — сам факт вызова эндпоинта = утвердительное действие).

**Где показывается.** Пост-логин экран-гейт `mobile/src/screens/consent/ConsentScreen.tsx` (компонент `ConsentGate`), который `RootNavigator` показывает, пока `consentRequired`, и который переживает перезапуски, пока согласие не записано. Отправка — `POST /users/me/consent` (`submit_consent`): валидирует совпадение версии (422 `consent_version_mismatch`), `age18`, `tos`; **добавляет аудит-строку и пере-штампует снимок**; повторно отправляемо (например, чтобы позже дать гео). Чекбоксы (`mobile/src/components/consent/ConsentCheckbox.tsx`) по умолчанию **сняты** — явный opt-in per 152-ФЗ, touch-таргет ≥44px, галочка нарисована (без icon-font). Кнопка «Продолжить» неактивна, пока не отмечены `age18` и `tos`; `geo_pd` и `trans_border` помечены плашкой «по желанию»; `phone_pd` виден для прозрачности, но не гейтит. Для «Проверки фото» подпись прямо сообщает: «Фото вещей и примерки обрабатывают автоматические сервисы за пределами РФ (США). Нужно, чтобы публиковать вещи и пользоваться примеркой.»

**Каналы отзыва согласия** (footer `ConsentScreen.tsx`, привязка к pd-consent §7.2): «Согласие можно отозвать: напиши на support@swapswap.ru или удали аккаунт в профиле» — в коде отмечено, что обещание «в настройках» было убрано юр-аудитом 2026-07-16 как несуществующий экран.

### 8.4. Удаление аккаунта (soft-delete, ст.21 152-ФЗ, D-33)

Эндпоинт `DELETE /users/me → 204` (`api/users.py`, `delete_me`) вызывает `account_service.delete_account` (`backend/app/services/account_service.py`). Это **soft-delete, не hard-delete** (hard-delete каскадом снёс бы аудит согласия и осиротил бы живые сделки).

Флоу (в одной транзакции, строка пользователя берётся `with_for_update=True`):

1. **Блокировка при живой сделке.** Если пользователь — сторона сделки в статусе `LIVE_DEAL_STATUSES` (`REQUESTED`, `AGREED`, `GIVER_CONFIRMED`, `DISPUTED` — `enums.py`), удаление отклоняется: 409 `active_deal_exists` («Сначала заверши активные сделки, потом удаляй аккаунт.»). Это защищает холд и чат-аудит контрагента. Мобильный клиент знает про этот 409 (`api/users.ts`, `deleteAccount`).
2. **Метка soft-delete.** `deleted_at = now(UTC)` — якорь для 30-дневного воркера псевдонимизации телефона.
3. **Немедленная минимизация ПД:** `name=None`, `name_cases=None` (производные склонения, D-48), `avatar_url=None` (+ best-effort удаление объекта из хранилища после коммита), `bio=None`, `city=None`, `district=None`, `lat=None`, `lon=None`.
4. **Сброс снимка согласия:** `consent_given_at=None`, `consent_version=None` (QS-L3, B-65) — чтобы возможная реактивация потребовала **свежего** согласия; при этом append-only строки `UserConsent` остаются как доказательство прежней законной обработки.
5. **Закрытие вещей:** все ещё-не-терминальные вещи пользователя (не `HANDED_OVER`/`REJECTED`) переводятся в `REJECTED` с `rejected_reason="Владелец удалил аккаунт."` (уходят из ленты, лайфсайкл-листенер ставит `terminal_at` → ретеншн вычистит фото).
6. **Обнуление приватной точки самовывоза:** у вещей с `geo_pinned=True` координаты `lat/lon` обнуляются, `geo_pinned=False` (M2 / D-43) — истинная домашняя зона исчезает сразу.
7. **Удаление пуш-токенов:** `DELETE` всех `DeviceToken` пользователя.

Свойства: операция **идемпотентна** (уже удалённый аккаунт → просто возврат). Телефон **не удаляется сразу**, а псевдонимизируется отдельным воркером через `phone_pseudonymize_days = 30` дней (`config.py`); солёный хэш телефона хранится `phone_hash_ttl_days = 365` дней (12 мес) для анти-фрода, затем вычищается. После удаления аутентификация везде блокируется (403). Публичный профиль удалённого аккаунта отдаёт `is_deleted=true` с обнулёнными `name`/`avatar_url` (`public_profile` в `api/users.py`, зеркалит уже обнулённые в БД поля).

**Смежные окна хранения** (`config.py`, ретеншн-воркеры D-32): фото вещи удаляются через `photo_purge_days = 7` дней после терминального статуса вещи; чат — через `chat_purge_days = 90` дней после терминала сделки; session-псевдонимные аналитические строки — `analytics_session_retention_days = 365` дней.

## 9. Офлайн-события (анонсы свопов)

> Решение-источник: D-49 (см. `docs/DECISIONS.md`). Событие (`Event`) — это **анонс офлайн-свопа, который создаёт только модератор через админ-CRM**; пользователь его не создаёт, а только видит как анонс (`backend/app/models/event.py`, docstring; `backend/app/models/enums.py`, docstring `EventStatus`: «No user-generated events»). Это единственная сущность в проекте, где адрес показывается **точно, без гео-обфускации** — в отличие от вещи (`Item`), где точка самовывоза приватная (D-43). Причина: площадка события публичная и курируется командой (`backend/app/models/event.py`, docstring и комментарий к `address`: «a public, admin-curated venue»).

### 9.1. Модель `Event` (поля)

Таблица `events` (`backend/app/models/event.py`), базовые `id` + `created_at` приходят из `IdCreatedMixin` (`backend/app/models/base.py`).

| Поле            | Тип / ограничение                              | Назначение (по коду)                                                                                                                                      |
| --------------- | ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`            | BigInteger PK                                   | из `IdCreatedMixin`                                                                                                                                       |
| `created_at`    | timestamptz (server default `now()`)            | из `IdCreatedMixin`                                                                                                                                       |
| `title`         | String(120), NOT NULL                           | название (макс. `EVENT_TITLE_MAX=120`, `backend/app/schemas/event.py`)                                                                                    |
| `description`   | String(2000), nullable                          | описание, опционально (макс. `EVENT_DESCRIPTION_MAX=2000`)                                                                                                |
| `city`          | String(80), индекс, NOT NULL                    | таргет по городу; **должен совпадать с каноническим набором городов онбординга (D-17)**, иначе `Event.city` не совпадёт с `User.city` и анонс не дойдёт никому (`backend/app/models/event.py`, комментарий) |
| `address`       | String(300), NOT NULL                           | **точный публичный адрес площадки, без обфускации** (макс. `EVENT_ADDRESS_MAX=300`)                                                                        |
| `lat` / `lon`   | Float, NOT NULL                                 | координаты площадки (для маршрута)                                                                                                                        |
| `starts_at`     | timestamptz, NOT NULL                           | начало                                                                                                                                                    |
| `ends_at`       | timestamptz, индекс, NOT NULL                   | конец; предикат автоскрытия — `GET /events/active` фильтрует `ends_at > now()`                                                                            |
| `cover_image`   | String(500), nullable                           | S3-ключ обложки (Timeweb, D-06); presigned-URL строится на чтении через `storage.url()`. NULL → клиент показывает шаблонную обложку, публикацию не блокирует (комментарий в модели: «template overlay») |
| `status`        | Enum `event_status`, default/server_default `DRAFT`, индекс | статусная машина (см. 9.2)                                                                                                                    |
| `published_at`  | timestamptz, nullable                           | момент публикации (проставляется в `publish_event`)                                                                                                       |
| `cancelled_at`  | timestamptz, nullable                           | момент отмены (проставляется в `cancel_event`)                                                                                                            |
| `created_by`    | BigInteger FK → `users.id` (ON DELETE SET NULL), nullable | автор-модератор (аудит-след CRM)                                                                                                                          |
| `updated_at`    | timestamptz, server `onupdate=func.now()`        | обновляется БД при любом апдейте; роутеры делают `session.refresh(event)` перед сериализацией                                                              |

Индексы (`backend/app/models/event.py`, `__table_args__`): составной `ix_events_active (status, city, ends_at)` под запрос активных событий; плюс отдельные индексы на `city`, `ends_at`, `status` (из `index=True` на этих колонках).

### 9.2. Статусная машина `EventStatus`

Значения enum (`backend/app/models/enums.py`, `StrEnum`): `DRAFT`, `PUBLISHED`, `ENDED`, `CANCELLED`.

```
DRAFT ──publish──▶ PUBLISHED ──(воркер, ends_at прошёл)──▶ ENDED   (terminal)
  │                    │
  │                    └──────cancel───────▶ CANCELLED            (terminal)
  └──────────────────────cancel───────────▶ CANCELLED            (terminal)
```

- **DRAFT** — создан в CRM, пользователям невидим.
- **PUBLISHED** — виден пользователям своего города до `ends_at`.
- **ENDED** — авто-переход воркером после `ends_at`. Терминальный.
- **CANCELLED** — модератор отозвал до `ends_at`. Терминальный.
- **Обратных переходов нет.** Повторный запуск — это новый DRAFT, не «воскрешение» (docstring `EventStatus` в `enums.py`: сохраняет консистентность `EventSeen` и уже отправленной WS-истории `event:ended`).

Переходы в сервисе берут блокировку строки `SELECT ... FOR UPDATE` (`_locked`, `backend/app/services/event_service.py`), поэтому две конкурентные вкладки CRM сериализуются: проигравшая видит уже сдвинутый статус и получает чистый `422`, а не `500` или потерянный апдейт (docstring `event_service.py`).

| Операция сервиса     | Разрешённый исходный статус             | Ошибки (код / HTTP)                                                                                                                            |
| -------------------- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `create_event`       | — (создаёт `DRAFT`)                     | `invalid_event_dates` 422, если `starts_at >= ends_at`                                                                                          |
| `publish_event`      | `DRAFT` → `PUBLISHED`                    | `already_published` 422 (повторная публикация); `event_locked` 422 (не черновик); `event_already_ended` 422 (если `ends_at <= now`). Ставит `published_at=now` |
| `update_event`       | `DRAFT` или `PUBLISHED` (`_EDITABLE`)   | `event_locked` 422 (терминальный); `event_city_locked` 422 (смена `city` у PUBLISHED запрещена — «отмени и создай заново»); `invalid_event_dates` 422 |
| `cancel_event`       | `DRAFT` или `PUBLISHED` → `CANCELLED`   | `event_locked` 422 (уже терминальный). Ставит `cancelled_at`; возвращает id тех, кто видел, для WS `event:cancelled`                            |
| `delete_event`       | только `DRAFT` (жёсткое удаление)       | `use_cancel_instead` 422 (не-черновик удалить нельзя — только отменить); `not_found` 404                                                        |

Особенности `update_event` (`backend/app/services/event_service.py`): меняются только переданные (non-None) поля; **seen-состояние правкой никогда не сбрасывается**; «материальные» поля `_MATERIAL_FIELDS = {starts_at, ends_at, address, lat, lon}`, изменённые у PUBLISHED-события, поднимают флаг `material=True`, по которому роутер шлёт мягкий WS-нудж `event:updated` тем, кто уже видел анонс (косметические правки — молча).

### 9.3. Видимость (anti-enum)

Публично достижимы только статусы `_VISIBLE = (PUBLISHED, ENDED)` (`backend/app/services/event_service.py`). Скрытый id (`DRAFT`/`CANCELLED`) отдаёт `404` ровно так же, как несуществующий — чтобы нельзя было перечислением угадать наличие черновика. Это применяется в `get_event_detail` и `mark_seen`.

Лента активных для пользователя `list_active_for_user`: `status == PUBLISHED AND city == user.city AND ends_at > now()`, сортировка по `starts_at` по возрастанию (ближайшее по времени начала — первым), с per-user флагом `seen` (через `EXISTS` по `EventSeen`). Нет города у пользователя → пустой список. Двойной фильтр по `ends_at` **не зависит от воркера** — даже если воркер отстал, прошедшее событие в ленту не утечёт (`backend/app/models/event.py` и `event_service.py`, комментарии).

### 9.4. `EventSeen` — per-user seen-state (overlay vs плашка)

Таблица `event_seen` (`backend/app/models/event.py`): составной PK `(user_id, event_id)` + `seen_at` (server default `now()`). Обе FK — `ON DELETE CASCADE`. Отдельных `id`/`created_at` нет; `seen_at` несёт метку времени.

- Это **серверный источник правды** для выбора «полноэкранный overlay при первом показе vs плашка в ленте потом» — он переживает переустановку приложения и смену устройства (лучше, чем `AsyncStorage` на клиенте; docstring в `EventSeen` и комментарий в `store/events.ts`).
- Составной PK одновременно служит (а) ключом идемпотентности для вставки `mark_seen` (`ON CONFLICT DO NOTHING`) и (б) индексом «что этот юзер видел» (левый `user_id`).
- `mark_seen` (`event_service.py`): идемпотентная вставка `pg_insert(...).on_conflict_do_nothing(...).returning(...)`; только для видимого события (иначе `404`); при **первой** вставке эмитит аналитическое событие `event_seen` (D-60, reach офлайн-эвента), повторы не считаются.

### 9.5. Воркер авто-`ENDED`

`backend/app/workers/events_expiry.py`, функция `run_event_sweep` — ARQ-крон, зарегистрирован в `backend/app/workers/worker.py` на `minute=set(range(0, 60, 5))`, то есть **каждые 5 минут**.

- Логика в `event_service.sweep_ended`: набор-based идемпотентный `UPDATE events SET status=ENDED WHERE status=PUBLISHED AND ends_at <= now() RETURNING id` (предикат сам исключает уже-`ENDED` строки).
- Для каждого завершённого события собирает `seen_user_ids` и рассылает WS `event:ended` открытым сессиям, чтобы плашка/деталь исчезли без ожидания поллинга.
- Флип статуса в БД — «надёжный» результат; WS-рассылка здесь **best-effort** (воркер — отдельный процесс, доставка идёт через канал Valkey), как и в `deal_timeout`. Поскольку `GET /events/active` и так двойным фильтром отсекает по `ends_at`, отставший sweep не «протекает» прошедшим событием — воркер лишь приводит статус в порядок для CRM.

### 9.6. HTTP-эндпоинты

Два роутера в `backend/app/api/events.py`.

Пользовательские (`router`, префикс `/events`, требуют `CurrentUser`):

| Метод / путь                | Ответ                     | Примечание                                                                                        |
| --------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------- |
| `GET /events/active`        | `list[EventCard]`         | PUBLISHED в городе юзера, не завершённые, ближайшие первыми, с per-user `seen`. Нет города → `[]`  |
| `GET /events/{event_id}`    | `EventDetail`             | только PUBLISHED/ENDED; DRAFT/CANCELLED/неизвестный → `404`. Не помечает seen                       |
| `POST /events/{event_id}/seen` | `204`                  | идемпотентно; полноэкранный overlay показывается ровно раз на событие, дальше — только плашка       |

Админские (`admin_router`, префикс `/admin`, требуют `ModeratorUser`):

| Метод / путь                            | Ответ / статус             | Примечание                                                                                       |
| --------------------------------------- | -------------------------- | ------------------------------------------------------------------------------------------------ |
| `POST /admin/events`                    | `EventAdminRead`, `201`    | создаёт DRAFT; поля через multipart `Form`, обложка `cover` — опциональный `File`                |
| `PATCH /admin/events/{event_id}`        | `EventAdminRead`           | правка DRAFT/PUBLISHED; при материальной правке PUBLISHED шлёт `event:updated` тем, кто видел     |
| `POST /admin/events/{event_id}/publish` | `EventAdminRead`           | DRAFT → PUBLISHED; best-effort `event:published` онлайн-юзерам города                             |
| `POST /admin/events/{event_id}/cancel`  | `EventAdminRead`           | → CANCELLED; `event:cancelled` всем, кто уже видел                                                |
| `DELETE /admin/events/{event_id}`       | `204`                      | жёсткое удаление только DRAFT; любой не-черновик → `422 use_cancel_instead`                       |
| `GET /admin/events`                     | `list[EventAdminRead]`     | фильтр `status`, пагинация `page`/`limit` (limit зажат в 1..50)                                   |
| `GET /admin/events/{event_id}`          | `EventAdminRead`           | полный вид любого статуса                                                                         |

Обложка (`_store_cover`, `backend/app/api/events.py`): та же пайплайн-обработка, что у фото вещей — EXIF-strip + resize + загрузка в S3 (`process_image`, `storage.put`, префикс ключа `events`); превышение `max_photo_bytes` → `422 photo_too_large`. Даты из `Form` нормализуются к tz-aware UTC (`_as_utc`).

### 9.7. Контракт (Pydantic-схемы)

`backend/app/schemas/event.py` — источник правды, мобилка зеркалит его в `mobile/src/types/event.ts`. Тела запросов на create/update отдельной модели не имеют — приходят как multipart `Form` (см. роутер); ниже — read-схемы.

- **`EventCard`** (строка `GET /events/active`): `id`, `title`, `cover_image_url`, `city`, `starts_at`, `ends_at`, `seen`. Флаг `seen` (per-user, серверный) решает «полноэкранный первый показ vs плашка»; клиент его не угадывает.
- **`EventDetail`** (экран деталей, публичная инфо площадки): `id`, `title`, `description`, `city`, `address`, `lat`, `lon`, `starts_at`, `ends_at`, `cover_image_url`, `status`.
- **`EventAdminRead`** (полный CRM-вид): всё вышеперечисленное плюс `published_at`, `cancelled_at`, `created_by`, `created_at`, `updated_at`.

`cover_image_url` — presigned-URL, собранный в роутере (в БД лежит непрозрачный S3-ключ), никогда не сырой ключ.

### 9.8. Показ пользователю (mobile)

Хранилище `mobile/src/store/events.ts` (zustand) держит: `active[]` (ближайшее первым; плашка показывает `active[0]`), `current` (overlay на экране), `queue` (FIFO-очередь оставшихся overlay, `MAX_QUEUE = 3`). Seen-состояние — **серверное** (`EventCard.seen`); клиентский `presentedThisSession` (Set) лишь закрывает разрыв между показом overlay и появлением `seen=true` в следующем `/active`.

**Полноэкранный overlay первого показа** — `mobile/src/components/events/EventAnnouncementHost.tsx`:
- Смонтирован один раз как сосед `RootNavigator` (в `App.tsx`), его `<Modal>` плавает над табами; навигация через `navigationRef`.
- Показывается **ровно один раз на событие**: в момент показа делает `haptics.arrive()` (мягкий «пришёл анонс» — **не** `moment()`, тот зарезервирован за двумя пиковыми моментами воронки) и POST `/events/{id}/seen` (`markEventSeen`, fire-and-forget), затем запускает вход. Учитывает reduce-motion и показывается только на переднем плане (`appActive`).
- Содержимое: kicker «Офлайн-своп поблизости», Lottie-герой (велосипед), заголовок, город, время (`formatEventWhen`), CTA «Подробнее» → `EventDetail`. Закрытие — тап по подложке/крестик.
- Это **отдельный компонент** от `SignatureMomentHost` по мандату ux-gate: делит только техническую обвязку (Modal, safe-area, reduce-motion, foreground-gating), но не празднующую грамматику — никакого конфетти/full-bleed бренда (комментарии в `EventAnnouncementHost.tsx` и `store/events.ts`).

**Плашка в ленте** — `mobile/src/components/events/EventBanner.tsx`:
- Тонкая однострочная строка в собственном слоте ленты (не плавающая карточка, не в полосе тостов), мягкий rose (`accentTint`). Показывает `active[0]` (`title · formatEventShort(starts_at)`), тап → `EventDetail`.
- При маунте на ленте и возврате в foreground вызывает `refresh(true)` — **это единственный путь**, который ставит непросмотренные события в очередь на полноэкранный overlay (чтобы takeover появлялся на маунте/возврате ленты, а не посреди жеста или чужого флоу).

**Экран деталей** — `mobile/src/screens/events/EventDetailScreen.tsx`:
- Грузит `getEvent(id)`; `404` → EmptyState «Событие недоступно» (отменено/завершилось/неизвестно).
- Показывает Lottie-героя, заголовок, trust-сигнал «Организатор — команда SWAP» (либо плашку «Событие завершилось», если `status === 'ENDED'`), время (`formatEventWhen`), город + **точный адрес**, описание.
- Закреплённый футер с CTA: «Проложить маршрут» (ссылка Yandex Maps `https://yandex.ru/maps/?rtext=~<lat>,<lon>&rtt=auto`, диплинк в приложение Yandex Maps с web-фолбэком) и «Добавить в календарь» (шаблон Google Calendar — единственное напоминание, RSVP нет). У завершённого события CTA нет, показывается прощальная заметка.

**WS-разводка** (`mobile/src/ws/useRealtime.ts`):
- `event:published` / `event:updated` → `useEvents.getState().refresh(false)` — обновляет только плашку; полноэкранный overlay из WS-пуша не всплывает (чтобы фоновый нудж не выкинул takeover поверх чужого флоу).
- `event:cancelled` / `event:ended` → `removeEvent(event_id)` — мгновенно убирает событие из плашки и очереди overlay без ожидания поллинга.

## 10. Полная модель данных

> Источник правды — SQLAlchemy-модели в `backend/app/models/`. Ниже описаны только те таблицы, поля, enum-ы и индексы, которые реально существуют в коде на момент написания. Всё, чего в моделях нет (например, отдельная таблица баланса баллов, таблица `Interest`, таблица `TryonCredit`), — не существует; об этом сказано явно там, где это важно.

### 10.1 Общие соглашения

- **Базовый класс и общий mixin** (`backend/app/models/base.py`). Все модели наследуют `Base` (declarative). Почти все также наследуют `IdCreatedMixin`, который добавляет два поля:
  - `id` — `BigInteger`, первичный ключ.
  - `created_at` — `DateTime(timezone=True)`, `server_default = now()`, `NOT NULL`. Заполняется БД.
- **Единственное исключение** — `EventSeen`: у неё нет `id`/`created_at`, вместо них составной первичный ключ и собственный `seen_at` (`backend/app/models/event.py`).
- **Все временные метки — tz-aware UTC** (комментарий в `base.py`).
- **Баланс баллов не хранится колонкой нигде.** `balance(user) = Σ PointsTransaction.amount` (`backend/app/models/points_transaction.py`, `backend/app/models/user.py`). Это инвариант №1 проекта.
- Всего таблиц — **15**: `users`, `categories`, `items`, `favorites`, `deals`, `points_transactions`, `chat_messages`, `events`, `event_seen`, `user_blocks`, `user_reports`, `user_consents`, `analytics_events`, `device_tokens`, `swipe_lefts` (модели импортируются в `backend/app/models/__init__.py`).
- `backend/app/models/lifecycle.py` — **не таблица**, а один `before_flush`-слушатель SQLAlchemy, который автоматически проставляет ретеншн/аналитические временные метки при смене статусов (см. §10.4).

---

### 10.2 Таблицы

> ⚠️ **Чего здесь нет:** таблиц гардероба и образов — `wardrobe_items`, `looks`, `look_items`,
> `wardrobe_custom_categories`, `wardrobe_drawer_prefs`, `tryon_credits`, `tryon_results`. Слой
> построен и выкачен под флагом, но в этот раздел не заводился. Контракт ручек — §14.20, модель и
> продуктовая рамка — [docs/architecture/wardrobe.md](docs/architecture/wardrobe.md). Раздел
> называется «полная модель данных», поэтому пробел отмечен явно, а не оставлен молча.


#### `users` — пользователь (`backend/app/models/user.py`)

Идентификация по телефону (верификация по SMS). Баланс баллов — не поле, а сумма транзакций.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `phone` | String(80), unique, index | нет | Телефон. Длина 80 — чтобы вместить псевдонимизированную форму `pseudo:{hmac_sha256_hex}` после удаления аккаунта (D-32) |
| `name` | String(120) | да | Имя |
| `name_cases` | JSONB | да | Предвычисленные падежи имени (pytrovich, D-48): `{dative, genitive, instrumental}` для тёплых формулировок. NULL, если имени нет или оно не склоняется уверенно. Производные ПД → очищаются при удалении |
| `avatar_url` | String(500) | да | Аватар |
| `bio` | String(160) | да | «О себе» (B-04), публично участникам сделки. На уровне API ограничено 120 (минимизация ПД, ст.5 ч.1 п.5); запас колонки 160. Очищается сразу при удалении аккаунта |
| `rating` | Float, default 5.0, server_default "5.0" | нет | Рейтинг надёжности, показывается отдающей на accept-gate (D-13). Композиция MVP: `clamp(base_ratio − rating_penalty, 1.0, 5.0)` |
| `rating_penalty` | Float, default 0.0 | нет | Накопленная сумма дискретных штрафов (D-22: обман −1.0, отмена −0.1/−0.05), чтобы пересчёт рейтинга при завершении не стирал штраф |
| `banned_until` | DateTime(tz) | да | Временный бан на запрос/accept после подтверждённого спора-обмана (D-22). NULL = не забанен |
| `is_moderator` | Boolean, default false | нет | Флаг доступа к `/admin/*` (D-24). Ставится вне приложения (seed/CLI), никогда самостоятельно |
| `city` | String(80) | да | Город |
| `district` | String(120) | да | Район |
| `lat` | Float | да | Широта профиля |
| `lon` | Float | да | Долгота профиля |
| `consent_given_at` | DateTime(tz) | да | Денормализованный снимок согласия 152-ФЗ (D-28); полный аудит — в `user_consents`. Здесь — момент последнего захваченного согласия |
| `consent_version` | String(20) | да | Версия последнего согласия (денормализация) |
| `trans_border_consent` | Boolean, default false | нет | Согласие на трансграничную передачу (ст.12), гейтит загрузку вещи (фото → Gemini/нейро, D-29). По умолчанию False = загрузка заблокирована, пока не выдано |
| `geo_consent` | Boolean, default false | нет | Согласие на гео (ст.9), гейтит запись точных GPS (`lat`/`lon`) в профиль (B-08). Ручной выбор района (D-17) разрешён без него |
| `tryon_consent` | Boolean, default false | нет | Отдельное трансграничное согласие на примерку (Цель 5, B-13/D-37): фото тела — чувствительные ПД, отличны от модерации фото вещи. Захватывается в момент использования (`POST /users/me/tryon-consent`), гейтит `POST /tryon` |
| `tryon_used` | Integer, default 0 | нет | Сколько **бесплатных** примерок потрачено за всю жизнь аккаунта (лимит — env `TRYON_FREE_LIFETIME`, D-57). Счётчик не суточный, не сбрасывается. (В комментарии кода помечено, что позже будет поглощён ledger'ом `TryonCredit` (D-55), которого пока нет) |
| `public_hidden` | Boolean, default false | нет | Opt-out (#41): скрыть публичный профиль (`GET /users/{id}/public → 404`, анти-энумерация). По умолчанию виден |
| `deleted_at` | DateTime(tz), index | да | Мягкое удаление (ст.21, D-33). Ставится `DELETE /users/me`; воркер псевдонимизации телефона отсчитывает 30 дней от этой метки. Пока стоит — вход заблокирован |
| `token_version` | Integer, default 0 | нет | Версия семейства refresh-токенов (B-07). Инкремент при обнаружении повторного использования refresh (кража) → все выданные refresh проваливают проверку `tv` → форс-релогин. Stateless-отзыв |

#### `categories` — категория вещи (`backend/app/models/category.py`)

Только гардероб (MVP). Категории **атомарные** (D-44): Джинсы, Юбки…; пользователь выбирает одну.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `key` | String(40), unique, index | нет | Стабильный slug атомарной категории (напр. `BOTTOMS_JEANS`) |
| `name` | String(80) | нет | Отображаемое имя (RU) |
| `base_price_points` | Integer | нет | Базовая цена по ×3-шкале (D-02). Итоговая `Item.price_points = round(base × condition_factor)` фиксируется при публикации |
| `group_key` | String(40), index, server_default "" | нет | Slug тип-группы (напр. `BOTTOMS`). Нейромодерация классифицирует фото до **группы**, не до 40 атомик, поэтому mismatch категории судится на уровне группы (D-44) |
| `sort_order` | Integer, server_default "0" | нет | Порядок в пикере |
| `size_scale` | Enum `SizeScale` (name `size_scale`) | да | Ось размеров этой атомики (`APPAREL`/`SHOE`/`KIDS_*`), NULL = без размера (one-size). По ней рисуются чипы размера и валидируется `Item.size` (D-52) |

#### `items` — вещь (`backend/app/models/item.py`)

MVP: только `GIVEAWAY`. `condition` и `price_points` — NULL, пока не отработала модерация, затем фиксируются снимком (D-02).

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `owner_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Владелец |
| `type` | Enum `ItemType` (name `item_type`), default `GIVEAWAY` | нет | Тип (в MVP всегда GIVEAWAY) |
| `category_id` | BigInteger FK → `categories.id`, index | нет | Атомарная категория (FK без ON DELETE) |
| `condition` | Enum `ItemCondition` (name `item_condition`) | да | **Эффективное** (ценообразующее) состояние, ставит модерация. NULL пока PENDING |
| `declared_condition` | Enum `ItemCondition` (name `item_condition`) | да | Что заявил пользователь при загрузке (неизменяемо, B-05). При завышении (разрыв рангов ≥2) эффективное `condition` понижается до нейро-оценки |
| `condition_note` | String(80) | да | Опциональный текст «что стоит знать» о состоянии, показывается получателю (B-05) |
| `defect_flags` | ARRAY(String) | да | Нейро-теги дефектов (пятна/катышки…), описательная ось, **не** вход цены (B-05) |
| `price_points` | Integer | да | Итоговая цена (снимок `round(base × condition_factor)`), NULL пока PENDING |
| `size` | Enum `ItemSize` (name `item_size`) | да | Заявленный пользователем размер (namespaced, напр. `APPAREL_44`), NULL для one-size/пропущено. Чисто описательный/фильтруемый, **не** нейро-выводится, не влияет на цену (D-52) |
| `photos` | ARRAY(String) | нет | Ссылки S3 на фото |
| `photo_blurhashes` | ARRAY(String, элементы nullable) | да | Blurhash-плейсхолдеры, выровнены по индексу с `photos` (D-64, перф). Элемент может быть NULL (best-effort); вся колонка NULL = вещь до фичи |
| `title` | String(120) | нет | Заголовок |
| `description` | Text | да | Описание |
| `status` | Enum `ItemStatus` (name `item_status`), default `PENDING`, index | нет | Статусная машина (см. §10.3) |
| `rejected_reason` | String(300) | да | Причина отклонения |
| `resubmit_count` | Integer, default 0 | нет | Счётчик повторных отправок на модерацию |
| `activated_at` | DateTime(tz) | да | Метка первого перехода в ACTIVE (часы 72ч-ликвидности; не сбрасывается при повторной активации). Проставляется автоматически (см. §10.4) |
| `terminal_at` | DateTime(tz) | да | Метка перехода в HANDED_OVER/REJECTED (часы очистки фото); очищается при уходе из терминала (напр. REJECTED → PENDING на resubmit) |
| `district` | String(120), index | да | Район (гео-фильтр ленты, D-03) |
| `lat` | Float | да | **ПРИВАТНО** — истинная точка выдачи. Никогда не сериализуется в Read-схемы/публичные ответы (B-55); другие видят только обфусцированный круг |
| `lon` | Float | да | То же (приватная долгота) |
| `geo_pinned` | Boolean, default false | нет | True = `lat/lon` — точный пин, поставленный пользователем (тогда показывается обфусцированный круг); false = грубые унаследованные координаты владельца (legacy) (B-55) |
| *(вычисляемые в Read-схемах, не колонки БД)* | — | — | `ItemRead`/`FavoriteItemRead` (`backend/app/schemas/item.py`, `schemas/favorite.py`) отдают получателю обфускацию вместо истинной точки: `has_precise_location` (bool), `approx_lat`/`approx_lon` (центр смещён от `lat/lon`), `approx_radius_m` — заполняются iff `has_precise_location`; рисуются мобилкой через `PickupZoneMap` (B-55) |
| `moderation_meta` | JSONB | да | Ответ нейромодуля |
| `needs_handoff` | Boolean, default false | нет | Off-ramp §6 (D-51): живой неотвеченный оффер «передать в благотворительность». Единственный идемпотентный гейт (воркер флажит только строки, где ещё false) |
| `handoff_offered_at` | DateTime(tz) | да | Якорь кулдауна повторного оффера благотворительности (D-51) |
| `handoff_offer_count` | Integer, default 0 | нет | Ограничитель числа повторных офферов (не «вердикт измором», D-51) |
| `handoff_offer_version` | String(16) | да | Какую версию копирайта видел владелец в момент тапа (legal: доказать информированное намерение) |
| `charity_intent_at` | DateTime(tz) | да | Зафиксированное «намерение отдать в благотворительность» (под будущий партнёрский эпик) |
| `presentation_quality` | Float | да | Ранжирование ленты, Layer 2: 0..1 качество подачи лучшего фото от нейро (кадр/фокус/свет/фон), **не** состояние. NULL пока Layer-2-проход не отработал |
| `favorite_count` | Integer, default 0 | нет | Денормализованный счётчик избранного (Layer 1 ленты; источник правды — `favorites`, лечится ночью) |
| `left_count` | Integer, default 0 | нет | Денормализованный счётчик left-свайпов (источник — `swipe_lefts`) |
| `request_count` | Integer, default 0 | нет | Денормализованный счётчик заявок (источник — `deals`) |
| `impressions` | Integer, default 0 | нет | Показы в ленте |
| `feed_score` | Float, default 0.0 | нет | Материализованный ранжирующий скор (пересчёт воркером, крон 5 мин). FLOAT-эвристика ранжирования, **не** деньги (правило «только integer» — про леджер, не про это) |

**Индексы (`__table_args__`):**
- `ix_items_feed_active` — частичный по `(district, id DESC)` где `status = 'ACTIVE'` (хронологическая лента).
- `ix_items_feed_score_active` — частичный по `(district, feed_score DESC, id DESC)` где `status = 'ACTIVE'` (ранжированная лента, Layer 1). Живёт рядом с хронологическим на время выката.
- Отдельные index=True: `owner_id`, `category_id`, `status`, `district`.

#### `favorites` — правый свайп «в избранное» (`backend/app/models/favorite.py`)

Право-свайп «в избранное» (D-18). **Бесплатно, без холда баллов.** Пришёл на смену устаревшей `Interest`. Много пользователей могут добавить одну вещь; она остаётся в ленте у всех. Состояние «занято (не тобой)» выводится на запросе из `item.status` + собственной `Deal`, не хранится колонкой.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Кто добавил |
| `item_id` | BigInteger FK → `items.id` ON DELETE CASCADE, index | нет | Что добавили |

**Уникальность:** `uq_favorite_user_item (user_id, item_id)` — одно избранное на пару, повтор идемпотентен (`ON CONFLICT DO NOTHING`).

#### `swipe_lefts` — левый свайп «мимо» (`backend/app/models/swipe_left.py`)

Постоянный скип: вещь больше не появляется в ленте пользователя. Отдельно от заявки — нет баллов, нет статусной машины.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Кто скипнул |
| `item_id` | BigInteger FK → `items.id` ON DELETE CASCADE, index | нет | Что скипнули |

**Уникальность:** `uq_swipe_left_user_item (user_id, item_id)` — повторный скип идемпотентен.

#### `deals` — сделка отдающая↔получатель (`backend/app/models/deal.py`)

Получатель запрашивает («Хочу забрать»), отдающая accept-гейтит, затем двухфазное подтверждение закрывает сделку. `receiver_id` — тот, кто тапнул «Хочу забрать»; `giver_id` — владелец вещи. **HOLD баллов ставится ТОЛЬКО при accept** (REQUESTED → AGREED), ключ — id сделки. Полная машина состояний и переходы (T1a–T8) — `docs/architecture/deal-flow.md`.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `item_id` | BigInteger FK → `items.id` ON DELETE CASCADE, index | нет | Вещь |
| `giver_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Отдающая (владелец) |
| `receiver_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Получатель (тапнул «Хочу забрать») |
| `status` | Enum `DealStatus` (name `deal_status`), default `REQUESTED`, index | нет | Статусная машина (см. §10.3) |
| `accepted_at` | DateTime(tz) | да | Момент accept (REQUESTED → AGREED) |
| `giver_confirmed_at` | DateTime(tz) | да | Момент «Я отдала» |
| `receiver_confirmed_at` | DateTime(tz) | да | Момент «Я забрала» |
| `disputed_at` | DateTime(tz) | да | Момент открытия спора |
| `cancelled_at` | DateTime(tz) | да | Терминальный якорь для часов очистки чата (D-32), проставляется автоматически на → CANCELLED |
| `settled_by` | Enum `DealSettledBy` (name `deal_settled_by`) | да | Кем сделка доведена до COMPLETED (D-59): `RECEIVER`/`AUTO`/`ADMIN`. NULL = закрыта до фичи |
| `settled_at` | DateTime(tz) | да | Честный момент сеттлмента (D-59) |
| `post_dispute_opened_at` | DateTime(tz) | да | Пост-спор (только `settled_by=AUTO`, окно `settings.post_dispute_window_hours`). При открытии статус/Item/баллы не трогаются — только флаг + очередь модератору (D-59) |
| `post_dispute_reason` | Text | да | Причина пост-спора |
| `post_dispute_resolved_at` | DateTime(tz) | да | Момент разрешения пост-спора (one-shot; повтор после resolved → 409) |
| `post_dispute_outcome` | Enum `PostDisputeOutcome` (name `post_dispute_outcome`) | да | Вердикт пост-спора: `REJECTED`/`FRAUD_CONFIRMED` (D-59) |

**Индекс (`__table_args__`):** `uq_deal_live_item` — **частичный уникальный** по `item_id` где `status <> 'CANCELLED'`. Single-slot-гвардия: одна живая-или-завершённая сделка на вещь, но повторный запрос разрешён после CANCELLED. Плюс отдельные index=True: `item_id`, `giver_id`, `receiver_id`, `status`.

#### `points_transactions` — журнал баллов (`backend/app/models/points_transaction.py`)

Append-only. **Единственный источник баланса** (`balance = SUM(amount)`), никогда не мутируется/не удаляется.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Владелец транзакции |
| `type` | Enum `PointsTxType` (name `points_tx_type`) | нет | Тип (см. §10.3) |
| `amount` | Integer | нет | Знаковое целое. Знаки по D-07 (см. enum). Всегда целые баллы, никогда float |
| `related_item_id` | BigInteger | да | Связанная вещь (обычный id, **не** FK) |
| `related_interest_id` | BigInteger | да | Legacy-поле, ретайрится вместе с `Interest` (D-18) |
| `related_deal_id` | BigInteger | да | Связанная сделка (обычный id, **не** FK) — преемник `related_interest_id` |
| `idempotency_key` | String(120), unique | нет | Стабильный ключ на логическую мутацию (напр. `"signup:42"`, `"hold:deal:99"`). Делает любую мутацию безопасной для повтора (`ON CONFLICT DO NOTHING`) |

**Индекс (`__table_args__`):** `ix_points_tx_user_created (user_id, created_at)`. FK на `related_*` пока нет (комментарий в модели).

#### `chat_messages` — чат сделки (`backend/app/models/chat_message.py`)

Открывается на AGREED; неизменяемо (нет API редактирования/удаления), пригодно как доказательство для модерации спора (D-21/D-25). Доступ — только двум участникам сделки (на уровне сервиса). Persist-before-broadcast: строка коммитится, затем идёт WS-рассылка.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `deal_id` | BigInteger FK → `deals.id` ON DELETE CASCADE | нет | Сделка |
| `sender_id` | BigInteger FK → `users.id` ON DELETE CASCADE | да | Отправитель. **NULL = системное сообщение платформы** (напр. seed на AGREED «договоритесь о встрече»); переживает удаление аккаунта участника |
| `text` | String(2000) | нет | Текст сообщения |

**Индекс (`__table_args__`):** `ix_chat_deal_id (deal_id, id)` — курсорная пагинация внутри сделки.

#### `events` — офлайн-анонс свопа (`backend/app/models/event.py`)

Публикуется **только модератором** (D-49), не пользователями. Пользователь видит как анонс (первый раз полноэкранно, потом плашкой на ленте). Адрес **точный** (публичная кураторская площадка) — без D-43-обфускации, в отличие от приватного пина вещи.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `title` | String(120) | нет | Заголовок |
| `description` | String(2000) | да | Описание |
| `city` | String(80), index | нет | Город-таргет. Должен быть из того же канонического набора, что и пикер онбординга (D-17), иначе `Event.city` не совпадёт с `User.city` |
| `address` | String(300) | нет | Точный публичный адрес (без обфускации) |
| `lat` | Float | нет | Широта площадки (точная) |
| `lon` | Float | нет | Долгота площадки (точная) |
| `starts_at` | DateTime(tz) | нет | Начало |
| `ends_at` | DateTime(tz), index | нет | Конец. Предикат авто-скрытия: `GET /events/active` фильтрует `status=PUBLISHED AND ends_at>now`, поэтому отставший воркер не «протечёт» прошедшее событие |
| `cover_image` | String(500) | да | S3-ключ (Timeweb, D-06); presigned при чтении. NULL → клиент падает на шаблонную обложку |
| `status` | Enum `EventStatus` (name `event_status`), default `DRAFT`, server_default `DRAFT`, index | нет | Статусная машина (см. §10.3) |
| `published_at` | DateTime(tz) | да | Момент публикации |
| `cancelled_at` | DateTime(tz) | да | Момент отмены |
| `created_by` | BigInteger FK → `users.id` ON DELETE SET NULL | да | Модератор-автор (CRM-аудит) |
| `updated_at` | DateTime(tz), server_default now(), onupdate now() | нет | Момент обновления |

**Индекс (`__table_args__`):** `ix_events_active (status, city, ends_at)` — запрос активных событий города.

#### `event_seen` — per-user состояние «видел событие» (`backend/app/models/event.py`)

Server-side источник правды overlay-vs-плашка (D-49). Переживает переустановку/смену устройства. **Не использует `IdCreatedMixin`** — вместо `id`/`created_at` составной PK + собственный `seen_at`.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, **PK** | нет | Пользователь |
| `event_id` | BigInteger FK → `events.id` ON DELETE CASCADE, **PK** | нет | Событие |
| `seen_at` | DateTime(tz), server_default now() | нет | Когда увидел |

Составной PK `(user_id, event_id)` служит и ключом идемпотентности вставки (`ON CONFLICT DO NOTHING`), и индексом «что видел пользователь» (leftmost `user_id`).

#### `user_blocks` — «не хочу видеть этого человека» (`backend/app/models/user_block.py`)

D-63 (Play UGC). Строка направленная (`blocker → blocked`), но **энфорсмент симметричный**: блок в любую сторону прячет вещи пары друг у друга из ленты, 404-ит публичные профили и блокирует новые запросы — не раскрывая, кто кого заблокировал (анти-энумерация). **Живые сделки и их чат намеренно не трогаются** (BA FR-1.3/1.5).

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `blocker_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Кто заблокировал |
| `blocked_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Кого заблокировали |

**Уникальность:** `uq_user_block_pair (blocker_id, blocked_id)` — повторный блок идемпотентен.

#### `user_reports` — жалоба на пользователя (`backend/app/models/user_report.py`)

D-63 (Play UGC). Питает CRM-очередь (`/admin/user-reports`); модератор разрешает каждую строку один раз. Скрытый (`public_hidden`) или мягко-удалённый пользователь остаётся жалобопригодным. Анти-абьюз-тормоза (суточная квота, 24ч дедуп по паре) живут в Valkey, не здесь.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `reporter_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Кто пожаловался |
| `reported_user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | На кого |
| `reason` | Enum `UserReportReason` (name `user_report_reason`) | нет | Причина (см. §10.3) |
| `note` | Text | да | Свободный текст (≤280 на границе API); **обязателен для `OTHER`** (иначе 422) |
| `source_deal_id` | BigInteger FK → `deals.id` ON DELETE SET NULL | да | Опциональный якорь-сделка (жалоба с экрана сделки). SET NULL — удалённая сделка не должна унести жалобу на человека. Зарезервировано под точку входа с экрана сделки (не в MVP-теле мобилки) |
| `resolved_at` | DateTime(tz) | да | Момент вердикта (one-shot; повтор → 409 `already_resolved`). NULL = открыта, в очереди |
| `resolved_by` | BigInteger FK → `users.id` ON DELETE SET NULL | да | Модератор-решатель |
| `resolution` | Enum `UserReportResolution` (name `user_report_resolution`) | да | Вердикт (см. §10.3) |

#### `user_consents` — аудит согласий 152-ФЗ (`backend/app/models/user_consent.py`)

Append-only (D-28). Одна строка на событие согласия (регистрация, ре-консент при смене версии). Per-purpose булевы доказывают, какие цели субъект принял (гео и трансграница — раздельные цели, ст.9/ст.12). Никогда не обновляется/не удаляется.

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | Авторитетный timestamp захвата согласия (из mixin) |
| `user_id` | BigInteger FK → `users.id` **ON DELETE SET NULL**, index | да | Субъект. SET NULL, а не CASCADE: аудит должен **пережить** удаление аккаунта как доказательство законной обработки (ст.9, D-33) |
| `consent_version` | String(20) | нет | Версия согласия |
| `phone_pd` | Boolean | нет | Согласие на обработку телефона (гейтит регистрацию) |
| `geo_pd` | Boolean | нет | Согласие на гео (ст.9, отделяемое) |
| `trans_border` | Boolean | нет | Согласие на трансграничную передачу (ст.12, отделяемое) |
| `age18` | Boolean | нет | Подтверждение 18+ (гейтит регистрацию) |
| `tos` | Boolean | нет | Принятие ToS (гейтит регистрацию) |
| `tryon` | Boolean, server_default false | нет | Отдельная трансграничная цель для фото-примерки (fashn.ai, Цель 5, B-13/D-37) |
| `doc_hash_pp` | String(64) | да | SHA-256 текста Политики конфиденциальности принятой версии |
| `doc_hash_tos` | String(64) | да | SHA-256 текста ToS принятой версии |
| `platform` | String(20) | да | `'android'` \| `'ios'` \| `'web'` |

#### `analytics_events` — воронка/ликвидность (`backend/app/models/analytics_event.py`)

D-34. **Анонимизировано:** нет сырого `user_id`, нет ПД в props (гарантируется guard'ом `emit()`). Без FK — события переживают удаление пользователя. First-party RF-only (без зарубежных аналитических SaaS).

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `event_type` | String(60), index | нет | Тип события |
| `session_id` | String(64) | да | `sha256(token)[:16]`, **не** сам токен, не ПД |
| `item_id` | BigInteger | да | Внутренняя ссылка на вещь (не ПД, **не** FK) |
| `deal_id` | BigInteger | да | Внутренняя ссылка на сделку (не ПД, **не** FK) |
| `props` | JSONB | да | Доп. свойства без ПД-ключей (guard `emit()`) |

**Индекс (`__table_args__`):** `ix_analytics_type_created (event_type, created_at)`.

#### `device_tokens` — цель доставки пушей (`backend/app/models/device_token.py`)

D-30. Один токен на пару (user, platform), upsert при регистрации. CASCADE-удаляется с пользователем. Токен — псевдонимный маршрутный идентификатор; payload пуша несёт только `event_type` + `entity_id` (без ПД).

| Поле | Тип | Null | Назначение |
|------|-----|------|-----------|
| `id` | BigInteger PK | — | (из mixin) |
| `created_at` | DateTime(tz) | нет | (из mixin) |
| `user_id` | BigInteger FK → `users.id` ON DELETE CASCADE, index | нет | Владелец устройства |
| `token` | String(500) | нет | Push-токен |
| `platform` | String(30) | нет | `rustore` \| `fcm` \| `ios` |
| `updated_at` | DateTime(tz), server_default now(), onupdate now() | нет | Момент обновления |

**Уникальность:** `uq_device_token_user_platform (user_id, platform)`.

---

### 10.3 Перечисления (enums) и статусные машины

Все enum-ы — `StrEnum` (значение = имя), объявлены в `backend/app/models/enums.py`. В скобках у Enum-колонок в моделях указано имя типа в PostgreSQL.

#### `PointsTxType` — типы транзакций баллов (`enums.py`)

Значения: `SIGNUP_BONUS`, `HOLD`, `RELEASE`, `CREDIT`, `DEBIT`.

Знаки (D-07):
- `SIGNUP_BONUS`, `RELEASE`, `CREDIT` — **> 0**.
- `HOLD` — **< 0**.
- `DEBIT` — по docstring enum зарезервирован под админ/штраф, **не входит в success-path MVP**. Обычная передача баллов идёт без `DEBIT`: HOLD получателя просто остаётся его постоянным дебетом, отдающей пишется `CREDIT`. По docstring `PostDisputeOutcome` `DEBIT` фигурирует только в пост-спорном пути `FRAUD_CONFIRMED` (`DEBIT` отдающему с полом на нуле).

#### `ItemType` — тип вещи (`enums.py`)

Значения: `GIVEAWAY` (активен в MVP), `BARTER`, `SALE` (зарезервированы, Этап 3). Без переходов.

#### `ItemStatus` — статус вещи (`enums.py`)

Значения: `PENDING`, `ACTIVE`, `NEEDS_REVIEW`, `PENDING_ACCEPTANCE`, `RESERVED`, `HANDED_OVER`, `REJECTED`, `CHARITY_PENDING`.

Смысл и переходы (из docstring enum, D-18/D-27/D-51):
- `PENDING` — на нейромодерации (стартовый статус вещи).
- `ACTIVE` — в ленте.
- `NEEDS_REVIEW` — модерация low-confidence (особенно по состоянию, которое задаёт цену) или провайдер флажнул → ручная очередь (D-27). Не в ленте. → `ACTIVE`/`REJECTED` по решению модератора, → `PENDING` при resubmit владельца.
- `PENDING_ACCEPTANCE` — получатель запросил («Хочу забрать»); вещь уходит из ленты, пока отдающая accept-гейтит. → `RESERVED` на accept, → `ACTIVE` на отказ/таймаут.
- `RESERVED` — сделка идёт (после accept).
- `HANDED_OVER` — передана. Терминал (питает метрику 72ч-ликвидности).
- `REJECTED` — отклонена модерацией (путь resubmit).
- `CHARITY_PENDING` — владелец тапнул «Передать в благотворительность» на невостребованной вещи (D-51). Вне ленты. **Структурно изолирован** от `HANDED_OVER` (там был реальный peer-match) и от `REJECTED`. Не терминал для очистки фото (будущему партнёрскому эпику нужны фото/точка выдачи). Реальной передачи ещё нет — только намерение.

Ретеншн-якоря `activated_at`/`terminal_at` проставляются автоматически при переходах (см. §10.4).

#### `ItemCondition` — состояние вещи (`enums.py`)

Значения (лучше→хуже): `NEW` > `LIKE_NEW` > `GOOD` > `FAIR`.

- Ось «свежести», двигает цену (D-02). Пользователь заявляет при загрузке (`declared_condition`), нейро-санитайзер верифицирует (B-05).
- Ранги для проверки завышения — `CONDITION_RANK` (`enums.py`): `NEW=3`, `LIKE_NEW=2`, `GOOD=1`, `FAIR=0`. Завышение = ранг заявленного − ранг нейро; **≥2 → материальный конфликт → понижение** эффективного `condition` до нейро-оценки.

#### `DealStatus` — статус сделки (`enums.py`)

Значения: `REQUESTED`, `AGREED`, `GIVER_CONFIRMED`, `DISPUTED`, `COMPLETED`, `CANCELLED`.

Смысл (D-19/D-20/D-21; полные переходы T1a–T8 — `docs/architecture/deal-flow.md`):
- `REQUESTED` — получатель тапнул «Хочу забрать»; **холда ещё нет**; ждём отдающую.
- `AGREED` — отдающая приняла: **поставлен HOLD**, вещь `RESERVED`, чат открыт.
- `GIVER_CONFIRMED` — отдающая тапнула «Я отдала»; ждём «Я забрала» от получателя.
- `DISPUTED` — «проблема»; таймеры заморожены, ручная модерация.
- `COMPLETED` — оба подтвердили / 72ч авто-сеттл. **Терминал** (CREDIT отдающей).
- `CANCELLED` — отказ/отмена/таймаут/спор-в-пользу-получателя. **Терминал.**

**Двухфазное подтверждение** (по полям `deal.py` + docstring): `AGREED` → («Я отдала», giver) `GIVER_CONFIRMED` → («Я забрала», receiver) `COMPLETED`. Это НЕ 4-значный код — а две кнопки-подтверждения.

`LIVE_DEAL_STATUSES` (`enums.py`) = `(REQUESTED, AGREED, GIVER_CONFIRMED, DISPUTED)` — сделки, занимающие single-slot и блокирующие удаление вещи владельцем (D-26).

#### `DealSettledBy` — кем закрыта сделка (`enums.py`, D-59)

Значения: `RECEIVER` (явное «Я забрала», финально), `AUTO` (72ч-таймаут T6, получатель не подтверждал — единственный спорный путь), `ADMIN` (вердикт модератора по обычному спору). Пост-спор доступен строго для `AUTO`.

#### `PostDisputeOutcome` — вердикт пост-спора (`enums.py`, D-59)

Значения: `REJECTED` (обман не подтверждён, ноль движения по баллам/рейтингу) и `FRAUD_CONFIRMED` («Я отдала» была ложью: `DEBIT` отдающему с полом на нуле, `RELEASE` получателю, D-22-штраф+бан, сделка исключается из completed-числителя рейтинга обманщика). В обоих случаях сделка остаётся `COMPLETED`.

#### `SizeScale` — ось размеров (`enums.py`, D-52)

Значения: `APPAREL` (RU numeric+буква, 40..56), `SHOE` (RU взрослый, 36..46), `KIDS_HEIGHT` (рост в см, 56..158), `KIDS_SHOE` (RU детский, 16..35). Хранится на `Category.size_scale`; None = без размера. Заявляется пользователем, **никогда не выводится нейро**.

#### `ItemSize` — конкретный размер (`enums.py`, D-52)

Namespaced-коды, префикс несёт шкалу (`APPAREL_44` vs `SHOE_44` — не путаются). Только целые размеры (без половинных). Чисто описательный/фильтруемый, **не** влияет на цену. Полный набор значений:
- `APPAREL_*`: 40, 42, 44, 46, 48, 50, 52, 54, 56.
- `SHOE_*`: 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46.
- `KIDS_H_*` (рост, см, шаг 6): 56, 62, 68, 74, 80, 86, 92, 98, 104, 110, 116, 122, 128, 134, 140, 146, 152, 158.
- `KIDS_S_*` (детская обувь): 16…35 (каждый целый).

Связь размеров со шкалами выводится из префикса имени — `SIZE_SCALE_MEMBERS` (`enums.py`), единый источник для валидации и списка чипов.

#### `UserReportReason` — причина жалобы (`enums.py`, D-63)

Значения: `HARASSMENT`, `SCAM_NO_SHOW`, `INAPPROPRIATE_PROFILE`, `SPAM`, `FAKE_ACCOUNT`, `OTHER`. Для `OTHER` note обязателен (иначе 422 `note_required`).

#### `UserReportResolution` — вердикт по жалобе (`enums.py`, D-63)

Значения: `DISMISSED`, `WARNED`, `BANNED`. `BANNED` переиспользует D-22-механику временного бана (`User.banned_until = now + fraud_ban_days`), без нового флага. One-shot: разрешённую жалобу нельзя перерешить (409 `already_resolved`).

#### `EventStatus` — статус офлайн-события (`enums.py`, D-49)

Значения и машина: `DRAFT` (создан в CRM, невидим) → `PUBLISHED` (виден пользователям города до `ends_at`) → `ENDED` (авто-переход воркером после `ends_at`, **терминал**) / `CANCELLED` (админ отозвал до `ends_at`, **терминал**). **Обратных переходов нет** — нужный повтор = новый `DRAFT`, не «воскрешение».

---

### 10.4 Авто-стамп жизненного цикла (`backend/app/models/lifecycle.py`)

Не таблица, а один `before_flush`-слушатель SQLAlchemy, регистрируемый импортом в `models/__init__.py`. Проставляет ретеншн/аналитические якоря при входе статуса в целевое состояние, чтобы ни один из ~16 call-site'ов `deal_service` не мог забыть:

- `Item.activated_at` — при **первом** → `ACTIVE` (часы 72ч-ликвидности; не сбрасывается при повторной активации). Одновременно засевается стартовый `feed_score = freshness_seed(...)`, чтобы новая вещь сразу ранжировалась высоко до первого пересчёта воркером.
- `Item.terminal_at` — при → `HANDED_OVER`/`REJECTED` (часы очистки фото); **очищается** при уходе из терминала (напр. `REJECTED` → `PENDING` на resubmit), чтобы вещь не была вычищена.
- `Deal.cancelled_at` — при → `CANCELLED` (часы очистки чата).

## 11. Мобильное приложение: экраны, навигация, стор, компоненты

Мобильный клиент — React Native + Expo (TypeScript). Точка входа `mobile/App.tsx`: грузит шрифты (Golos Text + Unbounded через `@expo-google-fonts`), оборачивает всё в `GestureHandlerRootView` → `ErrorBoundary` → `SafeAreaProvider` → `BottomSheetModalProvider` → `NavigationContainer`, и монтирует `RootNavigator` вместе с двумя полноэкранными хостами-сиблингами `SignatureMomentHost` и `EventAnnouncementHost` (их нативный `<Modal>` всплывает над табами и любым шитом). Там же инициализируется Yandex MapKit (`initYandexMaps()`, no-op без ключа), глобальный репортер ошибок (`installGlobalErrorReporter` → POST /client-logs) и телеметрия (`installTelemetry`; `screen_view` шлётся из `onNavStateChange` по факту смены роута) (mobile/App.tsx). Общий каркас экранов — компонент `Screen` (заголовок, опциональные `onBack`/`onClose`/`headerRight`/`titleAccessory`/`background`) (mobile/src/components/ui/Screen.tsx).

### 11.1 Корневая навигация и гейты (RootNavigator)

Один нативный стек (`createNativeStackNavigator`) с `headerShown: false`. Набор экранов и порядок гейтов определяется реактивно по стору `auth` и `onboarding` (mobile/src/navigation/RootNavigator.tsx):

- `!authHydrated` → показывается только `Splash`, пока восстанавливается сессия из refresh-токена (B-07) (mobile/src/screens/SplashScreen.tsx).
- `signedIn` → сначала (если `consentRequired`) `ConsentGate`, иначе (если `onboardingHydrated && !onboardingSeen`) `Onboarding`; оба гейта с `gestureEnabled: false`. Затем всегда доступны `Tabs`, `DealChat`, `MyItems`, `PublicProfile`, `BlockedUsers`, `EventDetail`.
- не залогинен → `Phone`, `Code`, `LegalDoc` (последний публичен, доступен без авторизации — из ссылок consent-гейта).

Типы параметров стека — `RootStackParamList` (mobile/src/navigation/types.ts): `Code` несёт `{ phone, devCode, resendIn?, channel? }` (где `channel` — `'voice' | 'flashcall' | 'dev'`); `DealChat` — `{ deal }`; `PublicProfile` — `{ userId: number }`; `EventDetail` — `{ eventId: number }`; `LegalDoc` — `{ slug }`; `Tabs` — вложенные `NavigatorScreenParams<TabParamList>`. Императивная навигация из хостов и WS-обработчиков идёт через `navigationRef` (mobile/src/navigation/ref.ts, используется в mobile/App.tsx, SignatureMomentHost, EventAnnouncementHost).

`MyItems` — не таб, а drill-in, выталкиваемый из «Профиля» и из done-состояния загрузки (B-12).

### 11.2 Табы (TabNavigator)

`createBottomTabNavigator` с четырьмя табами (mobile/src/navigation/TabNavigator.tsx, `TabParamList` в mobile/src/navigation/types.ts):

| Таб | Роут | Заголовок таба | Экран/контент | Иконка |
|-----|------|-----------|---------------|--------|
| Лента | `Feed` | «Лента» | `FeedScreen` | `albums` |
| Избранное | `Favorites` | «Избранное» | `FavoritesScreen` | `heart` |
| Отдать | `Give` | «Отдать» (заголовок самого экрана — «Отдать вещь») | `UploadItemScreen` (обычный таб, не push) | `add-circle`, всегда give-green |
| Профиль | `Profile` | «Профиль» | `ProfileScreen` | `person-circle` |

Особенности: `detachInactiveScreens={false}` (обход бага пустой сцены на iOS); анимация переключения `shift` + cross-fade (при reduce-motion — просто `fade`); таб-бар приподнят от нижнего края (`Math.max(insets.bottom, 12)`, B-27); «Отдать» перманентно окрашен в give-green прямо на иконке/лейбле, а не через `tabBarActiveTintColor`. Начальный таб — `Feed` (в dev допускается override через `EXPO_PUBLIC_DEV_TAB` при значении из белого списка `['Feed','Favorites','Give','Profile']`). Здесь же вызывается `useRealtime()` (WS живёт, только пока смонтированы табы, то есть пока пользователь залогинен) и разово подгружается профиль (`useProfile.getState().refresh()`); поверх дерева отрисован `AppToast`.

### 11.3 Экраны

**Аутентификация.** `PhoneScreen` — вход по телефону: маска RU (`+7` — несъёмный chrome, редактируются только 10 локальных цифр, отправка в E.164), `requestCode` → переход на `Code` с `dev_code`/`resend_in`/`channel` (mobile/src/screens/auth/PhoneScreen.tsx). `CodeScreen` — ввод кода; поддерживает каналы D-11 (`voice` — «робот продиктует», `flashcall` — «введи последние 4 цифры номера, с которого звонили», иначе SMS), показывает dev-код над инпутом, таймер повторной отправки (`resend`, seed из `resend_in`, по умолчанию 60с), и отдельный флоу восстановления удалённого аккаунта (`reactivation_required`/`reactivation_ticket`, D-33) через `Alert` → `reactivate`; успех → `setSession` (mobile/src/screens/auth/CodeScreen.tsx).

**Онбординг.** `OnboardingScreen` — пост-авторизационный интерстишл, один раз на установку: 2 страницы (петля баллов с тизером стартового баланса — константа `SIGNUP_BONUS = 9`, подтягивается живой баланс из `usePoints`; и «Как забрать вещь»: избранное → «Хочу забрать» → встреча). Обязательная не-денежная сноска D-14 присутствует на обеих страницах (на 2-й — общая константа `POINTS_NOT_MONEY`; на 1-й — свой литерал того же смысла: «Баллы активности — это твой показатель активности, а не деньги»). `finish` (кнопки «Начать»/«Пропустить») → `markSeen()` + `navigation.replace('Tabs', { screen: 'Feed' })` (mobile/src/screens/onboarding/OnboardingScreen.tsx).

**Consent-гейт.** `ConsentGate` — пост-логин, 152-ФЗ (mobile/src/screens/consent/ConsentScreen.tsx). Пять флагов (`ConsentFlags`): `phone_pd` (виден для прозрачности, но не гейтит — телефон = основа договора), `geo_pd` и `trans_border` (опциональные, D-28), `age18` и `tos` (обязательные — CTA «Продолжить» активна только при обоих). `trans_border` явно описывает, что фото вещей и примерки обрабатывают автоматические сервисы за пределами РФ (США). Отправка `submitConsent` (POST /users/me/consent) → `setConsentRequired(false)`; обрабатываются коды `consent_version_mismatch` / `age_required` / `tos_required`. Ссылки на юрдоки (`pd-consent`/`privacy`/`tos`/`community-rules`) открывают `LegalDoc`.

**Лента (Feed).** Главный экран (mobile/src/screens/feed/FeedScreen.tsx). Свайп-лента через `SwipeDeck`; курсорная пагинация страницами по 20 (`getFeed`, `loadMore`), с генерационным счётчиком `loadSeq` против гонок stale-фетчей. Свайп вправо = «в избранное» (`swipeRight`, БЕЗ холда баллов, D-18), влево = «мимо» (`swipeLeft`); оба — fire-and-forget идемпотентные; undo откатывает серверный эффект (take → `removeFavorite`, skip → `reclaimMissed`). Гео: soft-ask `GeoPrePrompt` один раз за сессию, затем OS-геолокация (`expo-location`) → `updateLocation` резолвит город на бэке; любой сбой (нет прав, нет geo-consent → 422, точка вне гео) → ручной `GeoPicker` (D-17). Фильтры D-42/D-52 (`FeedFilterSheet`, single-select группа/состояние + «с историей» + мультивыбор размеров) и режим «SWAP Kids» (`useFeedMode` — режим ленты, не фильтр; группа `KIDS`, фон `kids-bg.jpg`). Виртуальная примерка через `TryOnSheet`. Тап по чипу владелицы на карточке → `PublicProfile`. Слот баннера офлайн-свопа `EventBanner`. Пустые состояния: нет города / пусто с фильтрами / пусто в Kids / «в городе тихо».

**Избранное (Favorites).** Три сегмента `Segmented`, выбранный хранится в сторе `deals` (`favTab`), между ними можно свайпать по горизонтали (B-48) (mobile/src/screens/favorites/FavoritesScreen.tsx):
- **Сохранённые** — список `FavoriteCard` → `FavoriteDetailSheet` с «Хочу забрать» (`requestItem`, отправляет заявку отдающей) и удалением из избранного. Если у вещи задана точная точка выдачи, шит рисует **примерную зону самовывоза** на Yandex-карте — компонент `PickupZoneMap` (`mobile/src/components/favorites/PickupZoneMap.tsx`, react-native-yamap-plus, лениво): обфусцированный круг «примерно здесь» с центром, смещённым от истинного адреса (B-55), а не точная точка. Питается полями `has_precise_location`/`approx_lat`/`approx_lon`/`approx_radius_m` из Read-схем (см. §10, §14).
- **Сделки** — `DealRow`, активные сверху, затем разделитель «Завершённые» и терминальные (`getMyDeals('all')`, B-37). На бейдже — счётчик входящих заявок (`pending.length`). Тап по строке `REQUESTED` (отдающая) → `getIncomingRequests` → императивно открывает `AcceptCard`; иначе → `DealChat`.
- **Пропущенные** — `MissedRow` (последние 10 left-свайпов в 72-часовом окне), `reclaimMissed` возвращает вещь в ленту.

Здесь же — softask пуш-разрешения `PushPrePrompt` при первом заходе в «Сделки» (флаг в secure-store, B-30; реальная доставка отложена до Sprint 8, D-10).

**Отдать (Give / UploadItemScreen).** Форма публикации (заголовок экрана «Отдать вещь»), контент таба «Отдать» (mobile/src/screens/upload/UploadItemScreen.tsx). Поля: фото (мультивыбор, до 5 шт, до 8 МБ каждое, HEIC→JPEG в хелпере `pickItemPhotos`); название (до 60 символов); состояние (радио NEW/GOOD/FAIR — заявляется пользователем, `conditionOptions`, без дефолта) + заметка (до 80 символов); категория (`CategoryPicker`); размер (D-52, показывается только для категорий с осью размера, «Не важно» — валидный конец); опциональное «Место передачи» на карте (`PickupLocationPicker`, лениво, только при `MAPS_ENABLED`; в Expo Go скрыто). Кнопка «Отдать даром» → `createItem` → `haptics.commit()` → переход на `MyItems`. Обрабатываются `trans_border_consent_required` и `geo_consent_required` (последний — публикует без пина, привязка к городу). Если у пользователя нет города — деривация из пина (`resolveCity`) или `GeoPicker`. Пояснение под формой: категорию, баллы и перепроверку состояния делает нейромодуль по фото.

**Мои вещи (MyItems).** Push-экран с `‹ back`, список `MyItemCard` (`getMyItems`), pull-to-refresh + рефреш по фокусу (статусы меняются out-of-band: вердикт модерации, прогресс сделки) (mobile/src/screens/items/MyItemsScreen.tsx). Действия карточки: кебаб «•••» открывает **меню у самой кнопки** (`AnchoredMenu`, D-114) с двумя пунктами — «Редактировать» (кроме PENDING: правку в этом статусе бэк отклоняет) и «Убрать вещь» (подтверждение через `confirmDialog`, бэк каскадно освобождает заявку). До D-114 кебаб удалял одним тапом, хотя иконка обещала выбор. Дальше: переотправка с новыми фото (`resubmitItem` с photos, B-39); уточнение текстом (`resubmitItem` с `clarifyLabel`, B-53); переход в «Сделки»; off-ramp D-51 (`respondHandoff`: charity/keep/remove); восстановление при несовпадении категории (D-44) через общий `CategoryPicker` с пред-скроллом к предложенной модератором группе (`suggested_group`/`suggested_category_key`).

**Гардероб (Wardrobe, D-66 и далее).** Собственный таб нижней панели (D-92), рендерится по флагу `WARDROBE_ENABLED`. Экран — комод: сетка ящиков с дрилл-ином (D-95), режим редактирования, ручной порядок и расцветки (D-99…D-101), честный empty-state (пустой шкаф не показывается вместо ошибки загрузки — «false-empty читается как „гардероб пропал"»). Добавление — одна шторка `AddWardrobeSheet` с ТРЕМЯ источниками и явной иерархией (D-115): залитая «Выбрать из галереи» (мультивыбор пачкой до 10, самый быстрый способ наполнить шкаф — а наполнение и есть узкое место фичи) плюс две контурные в половину ширины, «Снять фото» (системная камера, один кадр за вызов) и «Из ленты» (импорт понравившегося). Форма (превью, шкаф, название) показывается только когда кадр есть. Отказ в разрешении камеры различается на «можно переспросить» и «система больше не спросит» — во втором случае диалог с выходом в `Linking.openSettings()`. Поворот кадра — `rotateJpeg`, как в ленте. Образы — `LooksScreen` + `LookComposerScreen` (рулетки-слоты, не drag-canvas, решение D-66) с примеркой образа. Продуктовая часть и дорожная карта — [docs/architecture/wardrobe-core.md](docs/architecture/wardrobe-core.md).

**Правка вещи (EditItem, D-114).** Тот же `UploadItemScreen`, но ОТДЕЛЬНЫМ роутом стека с параметром `itemId` — не тем же смонтированным инстансом таба «Отдать», иначе открытая правка затирала бы недописанный черновик новой вещи. Форма заполняется вещью (`getItem`); заголовок «Редактировать вещь», CTA «Сохранить». В режиме правки НЕТ: рамки «что можно отдавать», авто-определения по фото (категория уже выбрана), точки передачи (у неё своя ручка, а подставить пин нечем — бэк не отдаёт точные координаты никому, включая владелицу) и церемонии «Спасибо, что отдаёшь». Состояние показывается, но не редактируется (`declared_condition` иммутабелен с B-05, это якорь анти-фарма и через него цена). Набор фото правится позициями: кадры можно убирать и досниматься, уходит `keep_photo_idx` + новые файлы. Выход с несохранённым перехватывает `beforeRemove` → `showDialog` с тремя исходами (сохранить / уйти / остаться): `confirmDialog` тут не годится, у него закрытие жестом неотличимо от «не сохранять», то есть свайп выбрасывал бы правки. Сохранение → `resubmitItem` → тост → назад.

**Сделка + чат (DealChat).** Push-экран с параметром `deal` (mobile/src/screens/deal/DealChatScreen.tsx). Шапка-идентичность контрагента (D-40: аватар, имя, `trustLine`) → `PartnerSheet` → `PublicProfile`; отдельная полоса-контекст вещи; чип статуса. Чат — инвертированный `FlatList` с курсорной подгрузкой (`getChat`), отправка `sendChat`; сообщения мёржатся по id (WS-эхо + POST-ответ). Realtime — прямая подписка на `useChatBridge` (новое сообщение / смена статуса / reminder для этой сделки). Подтверждение передачи ДВУХФАЗНОЕ через `DealActionBar` по (status, role): отдающая жмёт «Я отдала» (`giverConfirm`), получатель — «Я забрала», что открывает `ConditionConfirmSheet` («Вещь как на фото?», D-54) → `receiverConfirm(id, ok)`. Переходы статусов AGREED → GIVER_CONFIRMED → COMPLETED (+ CANCELLED/DISPUTED). Отмена/спор — через `ConfirmSheet`; в закрытой сделке для получателя доступен пост-спор `PostDisputeSheet` (D-59) строго по серверному `post_dispute_available`. Смена статуса дёргает `refreshPoints`.

**Профиль (Profile).** Скролл с зонами (mobile/src/screens/profile/ProfileScreen.tsx):
- Публичная зона (видят участники сделки): аватар (пикер `AvatarPickerSheet` → `AvatarCropper` круглый кроп → `uploadAvatar`), имя (`EditFieldSheet`), рейтинг/число сделок (или «Новый участник · сделок пока мало» при `dealsDone < 3`), «о себе».
- Приватная зона (только ты): «Баллы активности» — `available` (через `AnimatedNumber`) + пилюля резерва `held` с замком (когда `held > 0`); обязательная не-денежная формулировка D-14 (`POINTS_NOT_MONEY`).
- Nav-строки: «Мои вещи» (счётчик по фокусу) → `MyItems`; «Заблокированные» → `BlockedUsers`.
- «Город» (`GeoPicker`), тумблер «Показывать мой профиль» (инверсия `public_hidden`, #41), блок «Как это работает» (три правила петли: +отдаёшь / −берёшь / ★приходишь), «Выйти» (`signOut`), «Удалить аккаунт» (`ConfirmSheet` → `deleteAccount`; 409 «сначала заверши активные сделки»).

**Публичный профиль (PublicProfile).** По `userId` (#41): шапка (аватар, имя, `trustLine`) + 2-колоночная сетка АКТИВНЫХ вещей человека (`FeedCard` → `ItemPreviewSheet`) (mobile/src/screens/profile/PublicProfileScreen.tsx). В футере — тихие safety-действия: «Пожаловаться» (`ReportUserSheet` → `reportUser`) и «Заблокировать» (подтверждение `Alert` → `blockUser`, D-63). Скрытый/удалённый профиль (404) → «Профиль недоступен»; удалённый аккаунт (`is_deleted`) → «Участник удалён».

**Заблокированные (BlockedUsers).** Список (`getBlockedUsers`) с «Разблокировать» (`unblockUser`, идемпотентно, D-63); после разблокировки вещи возвращаются в ленту через `useFeedSignal.bump()` (mobile/src/screens/profile/BlockedUsersScreen.tsx).

**Событие (EventDetail).** Публичная карточка офлайн-свопа (D-49): Lottie-hero (`event-bike.json`), время (`formatEventWhen`), город + точный адрес (публичная площадка, без обфускации), описание; CTA «Проложить маршрут» (deep-link в Yandex Maps через https-ссылку) и «Добавить в календарь» (Google Calendar template). Завершённое (`ENDED`) — без CTA (mobile/src/screens/events/EventDetailScreen.tsx).

**Юрдок (LegalDoc).** Ридер публичного документа по `slug` (`getLegalDocument`) с рендером Markdown; доступен до логина (mobile/src/screens/legal/LegalDocScreen.tsx).

### 11.4 Ключевые компоненты

**Свайп-дек.** `SwipeDeck` — Tinder-стопка: активная карточка сверху, следующая статично позади (тот же компонент `Card`, keyed по `item.id` → без ремаунта при продвижении). Драг на UI-потоке (reanimated + gesture-handler); порог коммита ~25% ширины (`width * 0.25`) или velocity > 800; кнопки ✕/undo/♥ (undo — один шаг назад с возвратом карточки из-за края, #3). Оверлеи «СОХРАНИТЬ» (вправо) / «МИМО» (влево). Детент-хаптик на пересечении порога, разная «тяжесть» на релизе (take = `haptics.commit`, skip = `haptics.tick`). Префетч фото (все фото текущей+следующей карточки, первое фото ещё нескольких вперёд — `PREFETCH_AT=5`, `PREFETCH_CARDS=3`). Конец колоды → экран «Ты пересмотрела всё рядом» с мостом «Отдать вещь» (#23) (mobile/src/components/feed/SwipeDeck.tsx). `SwipeCard` — фото-доминантная карточка: `PinchZoom`, `SegmentBar` (индикатор фото), пилюля баллов (`pointsLabel(item.price_points)`), `TryOnBadge` на fit-группах, чип владелицы (первый в ряду, тап-зона меряется `onLayout`), чипы размера/состояния/«рядом» (`distance_bucket === 'neighbor'`), нейро-дефекты (`defect_flags`) и заметка (`condition_note`) (mobile/src/components/feed/SwipeCard.tsx). Тап-навигация по фото (левая/правая половина) и тап-зоны примерки/владелицы разведены с паном через `Gesture.Race`.

**Примерка.** `TryOnSheet` — bottom-sheet поверх деки без консент-шага (едет на entry trans-border consent, D-46): выбор фото из галереи → `runTryOn(item.id, body)` → результат (`result_url`) с `PinchZoom` и счётчиком `remaining_today`; ошибки (403 consent / 429 квота) рендерятся инлайн; текст «Твоё фото обрабатывается и сразу удаляется — не хранится» (mobile/src/components/feed/TryOnSheet.tsx).

**Гео и категории.** `GeoPicker` — bottom-sheet ручного выбора города (`getCities` top-30 РФ, `updateDistrict`), императивно через ref (mobile/src/components/feed/GeoPicker.tsx). `CategoryPicker` — полноэкранный `Modal` (не sheet, чтобы обойти класс жест-багов), двухшаговый: type-группы (по замыслу ~10, из `catalog.groups`) крупной типографикой → атомарные категории группы; поиск короткозамыкает на плоский кросс-групповой результат; выбор селектит+закрывает (D-44) (mobile/src/components/category/CategoryPicker.tsx).

**Сделочные шиты/бар.** `AcceptCard` — accept-гейт отдающей (D-18/D-39), императивный: показывает trust-профиль заявителя, «Принять» (`acceptDeal` — ставит HOLD/резерв) / «Отклонить» (`declineDeal`); dismiss = отложить (заявка остаётся строкой в «Сделках»); строка профиля → `PublicProfile` (mobile/src/components/deals/AcceptCard.tsx). `DealActionBar` — липкий бар действий, ведомый (status, role): лиды с именем контрагента, кнопки «Я отдала»/«Я забрала», вторичные «Отменить сделку»/«Есть проблема» ниже разделителя; у AGREED-получателя ведущей строки НЕТ вовсе (owner 2026-08-21) — это единственное состояние без действия, и «договорились, потом подтвердишь» пересказывало системное сообщение из самого чата, занимая полосу над клавиатурой; разделитель там тоже снят, иначе остались бы две горизонтальные линии подряд; для GIVER_CONFIRMED у отдающей — инфо про автозачёт баллов через 72ч (mobile/src/components/deals/DealActionBar.tsx). Через DealChat используются также `ChatBubble`, `PartnerSheet`, `ConditionConfirmSheet`, `PostDisputeSheet`, `ConfirmSheet`.

**Окна: три языка, не взаимозаменяемые.** `AppDialog` — единственный ВОПРОС приложения (замена системного `Alert.alert`): шторка gorhom, порядок кнопок задаётся один раз внутри (опасное → утвердительное → выход), любое закрытие мимо кнопок = отмена (mobile/src/components/ui/AppDialog.tsx + store/dialog.ts). `AnchoredMenu` (D-114) — ВЫБОР ДЕЙСТВИЯ у нажатой кнопки: RN `<Modal>`, всплывает вплотную к «•••» по замеру `measureInWindow` в момент тапа (список прокручивается, координаты с монтирования врут), у нижнего края разворачивается вверх; геометрия считается до первого кадра из собственных стилей, замер по `onLayout` дал бы видимый прыжок; порядок пунктов авторский (сортировка вопроса вытолкнула бы деструктив над частым безопасным); поверхность чисто белая с лёгким затемнением фона — `surface` совпадает с цветом карточки под ним, а фирменная тень розовая, то есть цвета страницы (mobile/src/components/ui/AnchoredMenu.tsx + store/menu.ts). `AppToast` — сообщение без вопроса. Деструктив в меню набран токеном `danger`, а не розой: роза означает «беру».

**Событие-баннер.** `EventBanner` — слим-строка в слоте ленты (D-49): показывает `active[0]`, тап → `EventDetail`; сам синхронизирует `/events/active` (`refresh(true)`) и ставит первый показ полноэкранного оверлея при маунте/возврате в foreground (mobile/src/components/events/EventBanner.tsx).

**Полноэкранные хосты (сиблинги навигатора).** `SignatureMomentHost` — церемония двух пиков воронки: `chosen` («Тебя выбрали», получателю, WS `deal:accepted`) и `itemHome` («Вещь дома, +N», отдающей, WS `deal:completed`); Lottie + одометр `+N` (кредит берётся из WS-фрейма, не из дельты баланса), единственное место `haptics.moment()`, present только в foreground, reduce-motion деградация, CTA → чат/«Отдать» (mobile/src/components/moment/SignatureMomentHost.tsx). `EventAnnouncementHost` — первый показ анонса офлайн-свопа (D-49): отдельный компонент по ux-мандату (не переиспользует грамматику церемонии — `haptics.arrive()`, без drench/confetti), при показе POST `/events/{id}/seen` (`markEventSeen`), дальше эстафета уходит баннеру (mobile/src/components/events/EventAnnouncementHost.tsx).

### 11.5 Стор (zustand)

Тринадцать независимых срезов (mobile/src/store/); часть — «толстые» (данные), часть — bump-сигналы для перезагрузки экранного локального state:

| Стор | Файл | Что держит |
|------|------|------------|
| `useAuth` | auth.ts | `accessToken`/`refreshToken` (RT в `expo-secure-store`, THIS_DEVICE_ONLY), `signedIn`, `hydrated` (восстановление сессии B-07), `consentRequired`; single-flight refresh, обработчики 401/403; dev-автологин по `EXPO_PUBLIC_DEV_TOKEN` |
| `useProfile` | profile.ts | `userId`, `name`/`avatarUrl`/`bio`/`rating`/`dealsDone`, `district`, `tryonConsent`, `publicHidden`, `loaded`; `applyUser` (из `/users/me`) синхронит `consentRequired` в auth |
| `usePoints` | points.ts | `available` (spendable) + `held` (заморожено живой сделкой); `refresh` через `getBalance` |
| `useDeals` | deals.ts | очередь входящих заявок отдающей `pending` (бейдж «Сделки»), `onRequested`/`reconcile`/`dismiss`; выбранный сегмент «Избранного» `favTab`; bump-сигнал `listRefreshAt`/`bumpList` |
| `useChatBridge` | chat.ts | WS→экран мост чата: `message`/`status`/`reminder` (по `seq`), `pushMessage`/`pushStatus`/`pushReminder` |
| `useFeedSignal` | feed.ts | bump `refreshAt` — внешние мутации просят Feed сбросить деку и перезагрузиться |
| `useFeedMode` | feedMode.ts | `kids` (режим ленты SWAP Kids), персист в AsyncStorage |
| `useFavoritesSignal` | favorites.ts | bump `refreshAt` — realtime просит перезагрузить «Избранное» |
| `useEvents` | events.ts | `active` (баннер), `current`/`queue` (FIFO оверлея, seen-state серверный `EventCard.seen`), `refresh`/`dismissOverlay`/`removeEvent` |
| `useOnboarding` | onboarding.ts | `seen`/`hydrated`, персист в AsyncStorage (один раз на установку) |
| `useConsent` | consent.ts | пять `flags`, live-`version` юрдоков, `setFlag`/`loadVersion` |
| `useSignatureMoment` | signatureMoment.ts | `current`/`queue` двух церемоний, дедуп + частотный кап `itemHome` (окно 3 мин), `enqueue`/`dismiss` |
| `useToast` | toast.ts | одно-слотовый тост `message`/`variant` (`default`/`action`)/`onPress` |

### 11.6 WebSocket realtime-клиент

**Транспорт** (mobile/src/ws/socket.ts): один сокет на `/ws` (base из `EXPO_PUBLIC_API_URL`, `http`→`ws`). JWT едет в сабпротоколе `Sec-WebSocket-Protocol` как `['bearer', token]` (не в URL — не течёт в логи, QS-M9). Автопереподключение с экспоненциальным backoff `min(30s, 3s·2^attempts)`; успешный `onopen` сбрасывает счётчик. Набор слушателей (`onWsMessage`), парсинг JSON-фреймов, битые фреймы игнорируются. `disconnectWs` гасит сокет и таймер. Принцип: REST — источник правды, сокет — «нудж».

**Роутинг событий** (mobile/src/ws/useRealtime.ts, смонтирован в `TabNavigator`): при наличии токена `connectWs`, и сразу `getIncomingRequests().then(reconcile)` (доподтягивает заявки, пришедшие оффлайн). Обрабатываемые типы сообщений:

| Тип | Действие |
|-----|----------|
| `deal:requested` | `onRequested` (очередь + бейдж) + actionable-тост → «Сделки» + `haptics.arrive` + `bumpList` |
| `item:available` | `bumpFavorites` + тост «Вещь снова доступна» |
| `item:watched` | тост «Кто-то присматривается…» + `haptics.arrive` (§7 newcomer) |
| `item:handoff_offer` | actionable-тост → `MyItems` (off-ramp D-51) |
| `deal:accepted` | `signatureMoment.enqueue('chosen')` + `bumpList` (получателю) |
| `deal:declined` | тост + `bumpList` |
| `deal:giver_confirmed` | `pushStatus(GIVER_CONFIRMED)` |
| `deal:completed` | `pushStatus(COMPLETED)` + `refreshPoints`; отдающей — `signatureMoment.enqueue('itemHome', credit)` (кредит из фрейма), получателю — лёгкий тост |
| `deal:disputed` | `pushStatus(DISPUTED)` + тост |
| `deal:post_dispute_resolved` | `refreshPoints` + `bumpList` + тост по `role`/`outcome` (D-59) |
| `deal:cancelled` | `pushStatus(CANCELLED)` + `refreshPoints` |
| `deal:reminder` | `pushReminder` (нуджи T+4/24/48/71ч, D-26) |
| `deal:message` | `pushMessage` |
| `event:published` / `event:updated` | `useEvents.refresh(false)` (только баннер, без оверлея) |
| `event:cancelled` / `event:ended` | `useEvents.removeEvent` |

При размонтировании — отписка слушателя и `disconnectWs`. Полноэкранные оверлеи (церемонии, анонс) из WS только ставятся в очередь — сам показ инициируется в foreground хостами/`EventBanner`, чтобы фоновой пуш не перекрыл текущий флоу.

## 12. Админ-панель (CRM)

Внутренний инструмент модерации — отдельный Vue 3 SPA-кодбейс `frontend-admin/` (не связан с мобильным приложением и лендингом; общается с бэком только по HTTP). Все данные приходят от `/admin/*`-эндпоинтов бэка, каждый из которых закрыт зависимостью `ModeratorUser` (`backend/app/api/deps.py`). Дизайн CRM — не для внешних пользователей; в исходном комментарии кода прямо сказано, что кастомного UI изначально не было и эндпоинты были «поверхностью» (curl/Postman), а Vue-CRM надстроена поверх них позже (`backend/app/api/admin.py`, шапка файла).

### 12.1. Аутентификация (shared-password → JWT)

- Вход — **по одному общему паролю**, без логина/имени пользователя. Экран `LoginPage.vue` содержит единственное поле «Пароль» и кнопку «Войти» (`frontend-admin/src/pages/LoginPage.vue`).
- Пароль отправляется на `POST /admin/login`; при успехе бэк возвращает `access_token`, который кладётся в `localStorage` под ключом `swap_admin_token` и инжектится во все запросы api-клиента (`frontend-admin/src/stores/auth.ts`).
- На бэке (`admin_login`, `backend/app/api/admin.py`):
  - Rate-limit по IP на брутфорс: параметры `admin_login_ip_per_window = 10` попыток за `admin_login_ip_window_sec = 300` секунд (`backend/app/core/config.py`).
  - Пустой `ADMIN_PASSWORD` → `403 admin_login_disabled` (панель выключена). Сравнение пароля — константное по времени, по байтам (`hmac.compare_digest`).
  - Неверный пароль → `401 invalid_password`.
  - Токен выпускается для сид-пользователя `admin_user_id`; если этот пользователь отсутствует или у него нет флага `is_moderator` → `403 admin_misconfigured` (токен, который всё равно не прошёл бы гейт, не выпускается).
- Срок жизни токена — `admin_session_ttl_min = 720` минут (12 часов), с индивидуальным `jti` (`create_admin_access_token`, `backend/app/core/security.py`; `backend/app/core/config.py`).
- **Роль модератора хранится в БД (`User.is_moderator`), а не в JWT** — читается на каждый запрос (`get_moderator`, `backend/app/api/deps.py`), поэтому отзыв прав действует немедленно.
- Выход: `POST /admin/logout` кладёт `jti` токена в Valkey-денилист (`admin_revoked_key(jti)`) до истечения его срока — «Выйти» (или утёкший токен) перестаёт работать сразу, а не через 12 часов (`admin_logout`, `backend/app/api/admin.py`; `frontend-admin/src/stores/auth.ts`). Клиент отправляет отзыв beacon'ом (`postBeacon`) до очистки токена.
- Гард роутинга: любой путь кроме `/login` при отсутствии токена → редирект на `/login`; уже залогиненного на `/login` кидает на `/events` (`frontend-admin/src/router.ts`). Любой `401` в любом запросе (истёкший токен) сбрасывает сессию (`setUnauthorizedHandler` из `frontend-admin/src/api/client.ts`, регистрируется в `stores/auth.ts`).

### 12.2. Навигация и страницы

Боковое меню CRM (`frontend-admin/src/App.vue`) содержит: **Эвенты · Модерация вещей · Споры · Жалобы · Аналитика** + кнопку «Выйти». Корень `/` редиректит на `/events` (`frontend-admin/src/router.ts`).

| Путь | Страница | Назначение |
|------|----------|-----------|
| `/login` | `LoginPage.vue` | Вход по паролю |
| `/events` | `EventsPage.vue` | Список офлайн-эвентов + действия |
| `/events/new`, `/events/:id` | `EventFormPage.vue` | Создание / редактирование эвента |
| `/moderation` | `ModerationPage.vue` | Ручная очередь модерации вещей |
| `/deals` | `DealsPage.vue` | Очереди споров (обычные + пост-споры) |
| `/deals/:id` | `DealDetailPage.vue` | Разбор конкретного спора + переписка |
| `/user-reports` | `UserReportsPage.vue` | Жалобы пользователей друг на друга |
| `/analytics` | `AnalyticsPage.vue` | Дашборд метрик/воронок |
| `/analytics/events` | `AnalyticsEventsPage.vue` | Сырой лог событий аналитики |

(Источник маршрутов — `frontend-admin/src/router.ts`.)

### 12.3. Модерация вещей (`/moderation`)

Экран `ModerationPage.vue` показывает **ручную очередь** вещей в статусе `NEEDS_REVIEW` — тех, по которым нейромодерация (LIVE Claude vision) не приняла автоматического решения и требуется человек (D-27).

- Данные: `GET /admin/moderation/queue` — FIFO-страница элементов `NEEDS_REVIEW`; фото отдаются presigned-URL'ами; `limit` ограничен диапазоном 1..50 (`moderation_queue`, `backend/app/api/admin.py`).
- По каждой карточке модератор видит: фото, заголовок, заявленное состояние (`declared_condition`), уверенность нейромодели отдельно по категории и по состоянию (`confidence_category` / `confidence_condition`, показываются в процентах), число повторных отправок (`resubmit_count`).
- Действия модератора:
  - **Одобрить** → `POST /admin/moderation/items/{item_id}/approve` с телом `{condition, category_id}`. Модератор задаёт финальное **состояние** (варианты: `NEW` / `LIKE_NEW` / `GOOD` / `FAIR`) и **может исправить категорию** прямо при одобрении (селектор категорий из каталога `GET /categories`, сгруппированный по type-группам) — без цикла «отклонить → пользователь перезаливает» (B-65/QS-L22). Вещь переходит в `ACTIVE`, цена пересчитывается `round(base × condition_factor)` (D-02), владельцу шлётся WS-уведомление (`moderation_approve`, `backend/app/api/admin.py`).
  - **Отклонить** → `POST /admin/moderation/items/{item_id}/reject` с перечислимой причиной: `prohibited` (запрещёнка) / `photo_unclear` (плохое фото) / `wrong_category` (не та категория). Вещь → `REJECTED`, владельцу WS-уведомление (`moderation_reject`).
- Оба действия идемпотентны по статусу (уже разобранная вещь → `422`).
- UI-нюанс: очередь грузит только первую страницу (`limit 30` на клиенте, `frontend-admin/src/api/moderation.ts`); когда пачка разобрана, страница автоматически перезапрашивает следующую (QS-M19).

### 12.4. Споры и пост-споры (`/deals`, `/deals/:id`)

Экран `DealsPage.vue` имеет две вкладки (D-59):

- **Открытые** — сделки в статусе `DISPUTED`: `GET /admin/deals?status=DISPUTED`.
- **Пост-споры** — жалобы по авто-закрытым сделкам: `GET /admin/deals?post_disputed=true` (сделки остались `COMPLETED`, но получатель заявил, что вещь не получена; открытые пост-споры фильтруются по `post_dispute_opened_at IS NOT NULL AND post_dispute_resolved_at IS NULL`, `admin_service.list_deals`).

Список даёт по каждой сделке: фото вещи (presigned), название, имена отдающего/забирающего, дату открытия. `limit` ограничен 1..50, сортировка — сначала спорные/новые (`disputed_at DESC NULLS LAST`, `admin_service.py`).

Экран разбора `DealDetailPage.vue`:

- Данные: `GET /admin/deals/{deal_id}` — карточка сделки + **полная переписка чата** в хронологическом порядке (для решения «по доказательствам», `get_deal`/`admin_service.get_deal_detail`). Системные сообщения (`sender_id = null`) помечаются как «Система».
- **Разрешение обычного спора** (`status = DISPUTED`) → `POST /admin/deals/{deal_id}/resolve` с `outcome`:
  - `giver` — в пользу отдающего: сделка считается переданной, отдающему начисляется `CREDIT`, статус → `COMPLETED`.
  - `receiver` — в пользу забирающего: возврат баллов получателю + штраф рейтингу отдающего и его временный бан (D-22).
  - Идемпотентно по исходу; по завершении обеим сторонам шлётся WS-событие (`deal:completed` при исходе `giver` / `deal:resolved` при `receiver`), причём отдающему в кейсе `giver` передаётся роль и сумма кредита для церемонии (`resolve_deal`, `backend/app/api/admin.py`).
- **Вердикт по пост-спору** → `POST /admin/deals/{deal_id}/post-dispute/resolve` с `outcome` (D-59):
  - `REJECTED` (в UI «Отклонить») — только штамп: баллы и рейтинг не меняются, повторно открыть спор нельзя.
  - `FRAUD_CONFIRMED` (в UI «Подтверждён обман») — обманщику `DEBIT` баллов (с полом на нуле), штраф рейтинга и временный бан; получателю возврат баллов (`RELEASE`). Сделка остаётся `COMPLETED`, вещь — `HANDED_OVER`. Идемпотентно; обеим сторонам шлётся WS `deal:post_dispute_resolved` (`resolve_post_dispute`, `backend/app/api/admin.py`).
- Если сделка не в `DISPUTED` и нет открытого пост-спора — показывается «действий не требуется».

### 12.5. Эвенты — CRUD офлайн-событий (`/events`, `/events/new`, `/events/:id`)

Модератор — единственный, кто создаёт офлайн-своп-эвенты (D-49); пользователь видит их только как анонс. Все операции — на роутере `admin_router` (`prefix="/admin"`, пути `/admin/events`) под `ModeratorUser` (`backend/app/api/events.py`).

- **Список** `GET /admin/events` с фильтром по статусу (`EventsPage.vue`: чипы Все / Опубликованные / Черновики / Завершённые / Отменённые = `PUBLISHED` / `DRAFT` / `ENDED` / `CANCELLED`). Показывает обложку, название, город, время, статус. (`limit` 1..50.)
- **Создание** `POST /admin/events` (multipart-form): название, описание (опц.), город (должен совпадать с каноническим набором онбординга D-17), адрес, широта/долгота, начало/конец, обложка (опц., JPEG/PNG). Создаётся как `DRAFT` (`create_event`). Клиентская валидация формы (`EventFormPage.vue`) требует непустые координаты в допустимых диапазонах (защита от отправки `0,0` — QS-M18), начало раньше конца, и не даёт создать уже прошедшее событие (QS-L24).
- **Редактирование** `PATCH /admin/events/{id}` — только `DRAFT`/`PUBLISHED` (терминальные → `422`). Меняются только переданные (non-None) поля; seen-state пользователей не сбрасывается; материальные правки (время/место) опубликованного эвента шлют WS `event:updated` всем, кто его видел (`patch_event`).
- **Публикация** `POST /admin/events/{id}/publish` — `DRAFT → PUBLISHED`; WS `event:published` онлайн-пользователям города эвента (`publish_event`).
- **Отмена** `POST /admin/events/{id}/cancel` — `DRAFT`/`PUBLISHED → CANCELLED`; WS `event:cancelled` всем, кто видел (`cancel_event`).
- **Удаление** `DELETE /admin/events/{id}` — только `DRAFT` (никто не видел); видимый эвент можно только отменить, иначе `422` (`delete_event`).
- Кнопки в списке контекстные по статусу: у `DRAFT` — Опубликовать/Изменить/Удалить; у `PUBLISHED` — Отменить/Изменить (`EventsPage.vue`).

Адрес и координаты эвента — точные (публичная площадка, без D-43-обфускации, в отличие от координат вещей).

### 12.6. Жалобы на пользователей (`/user-reports`)

Экран `UserReportsPage.vue` — очередь жалоб пользователей друг на друга (D-63, требование Play к UGC). Две вкладки: **Открытые** / **Решённые**.

- Данные: `GET /admin/user-reports?resolved=false|true` (`list_user_reports`, `backend/app/api/admin.py`). Сортировка — **цели с бо́льшим числом уникальных репортёров выше** (несколько независимых жалоб ≈ реальная проблема, устойчиво к накрутке), затем по новизне. По каждой строке: репортёр (имя + presigned-аватар), цель (имя + аватар + счётчик `reporter_count`, если жалоб больше одной), причина, комментарий, дата.
- Причины жалоб (`UserReportReason`): `HARASSMENT` (оскорбления), `SCAM_NO_SHOW` (обман/не пришёл), `INAPPROPRIATE_PROFILE` (неприемлемый профиль), `SPAM`, `FAKE_ACCOUNT` (фейковый аккаунт), `OTHER` (другое). `OTHER` требует комментария (`422 note_required` иначе, `backend/app/models/enums.py`).
- Вердикты → `POST /admin/user-reports/{report_id}/resolve` с `resolution` (`UserReportResolution`):
  - `DISMISSED` — отклонить, по пользователю действий нет.
  - `WARNED` — предупреждение (жалоба закрывается).
  - `BANNED` — временный бан; переиспользует механизм D-22: `banned_until = now + fraud_ban_days` (= 30 дней, `backend/app/core/config.py`), забаненный не может забирать вещи (`resolve_user_report` / `user_block_service.resolve_report`).
- Вердикт одноразовый: повторный разбор уже решённой жалобы → `409 already_resolved`.

### 12.7. Аналитика (`/analytics`, `/analytics/events`)

Раздел только для чтения, поверх таблицы `analytics_events` и операционных таблиц (D-60). Все эндпоинты — `/admin/analytics/*` под `ModeratorUser` (`backend/app/api/admin_analytics.py`). Записи в аналитику из CRM нет; **обратного поиска «чей это session_id» нет и не предусмотрено** (псевдонимизация, legal-gate).

Дашборд `AnalyticsPage.vue` собирается из трёх запросов (`GET /admin/analytics/summary`, `/funnels`, `/liquidity`):

- **Ликвидность 72ч за 14 дней** — главная метрика MVP, выводится крупно с пороговой подсветкой (≥60 зелёная / 40–60 жёлтая / <40 красная): активировано вещей, сколько ушло за 72ч, процент. Считается по операционной таблице `items` (`activated_at` / `terminal_at`, `admin_analytics.summary`).
- **DAU/WAU** — по операционным таблицам с реальным `user_id` (favorites / swipe_lefts / items / chat_messages / deals), а не по анонимному `session_id`; day-бакеты — по Europe/Moscow (сознательное расхождение с UTC-когортами ликвидности, BA-gate; см. шапку `admin_analytics.py`).
- **Свайпы за 7 дней** — «беру» (favorites) и «мимо» (swipe_lefts).
- **Сделки за 7 дней** — заявки / принято / завершено + загрузки вещей.
- **Тренд ликвидности по дням** и **когортная таблица город × день** (`GET /admin/analytics/liquidity`, тот же SQL, что владелец гоняет руками — `liquidity_cohort_sql`).
- **Воронки** (`GET /admin/analytics/funnels`, окно `days`, по умолчанию 14, максимум 90):
  - Вещь: Загружено → Прошло модерацию → Отклонено → Ручная очередь (вердикты — DISTINCT по `item_id`).
  - Сделка: Хочу забрать → Договорились → Передано (по `deal_id`) + attrition (отклонено гивером / отменено-таймаут / споры).
  - Отдельным блоком — агрегатные ratio (не entity-joined воронки): SMS → вход, лента → свайп «беру».

Экран сырых событий `AnalyticsEventsPage.vue` (`GET /admin/analytics/events`) — read-only лог `analytics_events` с фильтром по `event_type`, пагинацией (limit 50) и разворачиваемым `props`. Показывает время, тип события, `item_id`, `deal_id`, укороченный `session_id` (первые 8 символов — псевдоним, деанонимизации нет). Известные типы событий перечислены в datalist (`sms_sent`, `sms_verified`, `feed_loaded`, `swipe_right`, `item_uploaded`, `item_resubmitted`, `item_moderated:active/rejected/needs_review`, `deal_requested/accepted/completed/declined/cancelled/disputed`, `post_dispute_opened/resolved`, `tryon_started/succeeded/failed`, `event_seen`, `charity_handoff`, а также серия `client:*` событий; `AnalyticsEventsPage.vue`).

Также существует эндпоинт `GET /admin/analytics/timeseries` (`admin_analytics.timeseries`), не имеющий отдельной страницы в текущем UI.

### 12.8. Чего в CRM нет

- Нет управления пользователями/ролями из интерфейса (флаг `is_moderator` и `admin_user_id` задаются на стороне БД/конфига, не через CRM).
- Нет ручного редактирования баланса баллов, ручных начислений/списаний или отдельной админ-`DEBIT`-операции из UI (в модели `DEBIT` зарезервирован; в CRM он появляется только как следствие вердикта `FRAUD_CONFIRMED` по пост-спору, а не как самостоятельное действие).
- Нет деанонимизации `session_id` / обратного поиска пользователя по событию аналитики — сознательно (legal-gate).
- Нет отдельного UI для просмотра/модерации активных `ACTIVE`-вещей вне ручной очереди `NEEDS_REVIEW` (модерация вещей работает только с очередью, требующей человека).
- Нет управления таймсерией/экспортом из интерфейса (эндпоинт `timeseries` существует, но без страницы).

## 13. Лендинг и раздача, foreign-edge

Лендинг — независимый проект `frontend-landing/` (Vue 3 SPA на Vite, отдаётся как статика через nginx; домен `https://swapswap.ru`, зафиксирован как `ORIGIN` в `frontend-landing/src/router.ts`). Его задача на альфе — объяснить механику и раздать APK; сторовые ссылки подключаются по мере готовности. Никакого шаринга типов с бэком нет (см. CLAUDE.md, «No shared package»).

### 13.1. Маршруты и SEO-обвязка (`frontend-landing/src/router.ts`)

История — `createWebHistory` (чистые пути; в комментарии прямо указано, что Google Play требует прямые shareable-URL для политики и страницы удаления аккаунта, а SPA-фолбэк обеспечивают `nginx.conf` `try_files → /index.html` и `vercel.json` rewrites).

| Путь | Компонент | Примечание |
|------|-----------|-----------|
| `/` | `HomePage.vue` (обычный import) | главная (все секции лендинга) |
| `/legal/:slug` | `LegalPage.vue` (lazy import) | `props: true`; `beforeEnter` пропускает только валидные slug (`isLegalSlug`), неизвестные редиректит на `/` |
| `/delete-account` | `DeleteAccountPage.vue` (lazy import) | статическая страница удаления аккаунта |
| `/:pathMatch(.*)*` | — | любой прочий путь редиректит на `/` |

`router.afterEach` на каждом переходе переписывает `document.title` (`«{title} — SWAP»` или дефолт из `index.html`), `link[rel=canonical]`, `meta[name=description]` (per-route, функция `routeDescription`) и `og:url`. `scrollBehavior`: при хэше скроллит с оффсетом `top: 84` под фиксированную шапку, уважая `prefers-reduced-motion` (`router.ts`).

### 13.2. Секции главной (`frontend-landing/src/pages/HomePage.vue`)

Порядок рендера на `/` (по шаблону `HomePage.vue`):

1. `SplashScreen` — брендовый первый показ; проигрывается только на первом заходе на `/`. Флаг `splashPlayed` (module-scope) инициализируется как `true`, если вход был на подстраницу (`window.location.pathname !== '/'`), а `showSplash = ref(!splashPlayed)` — чтобы не мигать сплэшем при возврате «На главную» с `/legal/*` или `/delete-account` (комментарий в `HomePage.vue` прямо называет кейс Play-ревьюера, открывающего `/delete-account` напрямую).
2. `HeroSection`
3. `StepsSection`
4. `PointsSection` — витрина экономики баллов (см. 13.3)
5. `SafetySection` — примерка/гардероб + офлайн-оффер «Заберём и выложим» (см. 13.4)
6. `InstallSection` — раздача APK + store-бейджи (см. 13.5)
7. `FaqSection` — FAQ (см. 13.6)
8. `CtaSection`
9. `MarqueeStrip` (reverse) — бегущая строка из `MARQUEE_WORDS` (`../data/marquee`)

Плюс фиксированный `dock` внизу с CTA-ссылкой «Забрать APK · бесплатно» → якорь `#download` (сам href в шаблоне; соответствующего `id="download"` в этих файлах нет — это ссылка-намерение); dock скрыт на ширине ≥521px (только мобильный). Модалка юр-документов `LegalModal` монтируется на странице через `useLegalModal()` (`HomePage.vue`).

### 13.3. PointsSection — витрина баллов (`frontend-landing/src/components/PointsSection.vue`)

Левая колонка — 4 правила экономики (текстовые пары термин/описание), правая — «кошелёк» с анимированным count-up баланса. Важно для ресёрчеров: **числа в этом компоненте — маркетинговая иллюстрация и внутренне не согласованы**, их нельзя брать как канон экономики:

- Массив `ledger` содержит видимые строки: «Бонус за старт **+30**», «Отдала пальто **+15**», «Взяла кофту **−7**». Их сумма (`target = ledger.reduce(...)`) фактически равна **38** — именно это число и анимируется count-up'ом (`balance = ref(target)`). При этом inline-комментарий в коде помечает `target` как `// 20` (устаревший), а `aria-label` того же блока озвучивает вообще другой набор: «**20** баллов активности: бонус за старт **+9**, отдала пальто **+18**, взяла кофту **−7**».
- Нижняя строка `wallet__foot`: «**30** дарим на старте».
- В правилах (левая колонка): «кофта даёт **7** баллов, почти новое пальто — **15**».

Канонический стартовый бонус проекта — **9** (D-01, см. CLAUDE.md и `docs/DECISIONS.md`); ни одно из отображаемых на лендинге чисел старта (30 в леджере/футере, 9 в aria-label) не является каноном экономики. Формула цены (round(base × condition_factor), D-02) на лендинге не раскрывается — только словами «зависит от вещи её состояния».

### 13.4. SafetySection — примерка/гардероб + офлайн-оффер (`frontend-landing/src/components/SafetySection.vue`)

Две фичи-карточки (массив `features`): «Примерь, не выходя из дома» (примерить вещь из ленты на себе до переписки) и «Свой гардероб в телефоне» (сфотографировать свою одежду, собирать образы, добавить чужую вещь из ленты в виртуальный гардероб). Отдельная карточка-оффер «Заберём и выложим сами» с CTA «Оставить заявку»: ссылка `pickupUrl` берётся из env `VITE_PICKUP_REQUEST_URL`, а при отсутствии — `mailto:support@swapswap.ru` с предзаполненными полями (город и район / сколько примерно вещей / телефон для связи). Микрокопия под кнопкой: «Пока бесплатно, для первых пользователей». Фоновое фото секции — внешний Unsplash-URL (хардкод-константа `photo` в компоненте). Блок safety-reassurance («Встреча — только после чата, место и время выбираешь ты…») в текущей версии закомментирован.

### 13.5. InstallSection — раздача APK и store-бейджи (`frontend-landing/src/components/InstallSection.vue`)

**Store-бейджи** формируются из `frontend-landing/src/lib/stores.ts`:

- Массив `STORES`: всегда `google-play` (`VITE_GOOGLE_PLAY_URL`) и `app-store` (`VITE_APP_STORE_URL`); `rustore` (`VITE_RUSTORE_URL`) добавляется в список **только если** его env задан.
- У каждого бейджа: непустой `url` → активная ссылка «Скачать в {name}»; пустой `url` → задизейбленный элемент «Скоро в {name}» (`store-btn--soon`, `pointer-events:none`, паттерн QS-L25).
- `ANY_STORE_READY` = хотя бы одна непустая store-ссылка.
- Иконки бейджей сейчас — Apple-глиф (Font Awesome Free brands, CC BY 4.0) и обобщённый play-треугольник; в коде стоит `TODO(brand)` заменить на официальные брендовые бейджи Google/Apple, когда владелец даст ссылки.

**Мостик-якорь**: если ни один стор не жив, но APK готов (`!ANY_STORE_READY && APK_READY`) — показывается строка «Сторы на модерации — рабочий способ прямо сейчас: APK напрямую →» на якорь `#apk`.

**Строка согласия**: «Скачивая приложение, вы соглашаетесь с Политикой конфиденциальности и Пользовательским соглашением» — обе ссылки открывают `LegalModal` (`open('privacy')` / `open('tos')`).

**Строка разрешений**: «Приложение просит только камеру, фото и геолокацию — без них не собрать карточку вещи. Контакты и переписку не трогаем. Данные хранятся в России, 152-ФЗ» (перенесена сюда из Safety — раскрытие пермишнов ровно перед установкой).

**APK-панель (`id="apk"`)**:

- Баннер обновления показывается, если страницу открыли из in-app промпта «новая версия» — `?from=update` (`isUpdateVisit()` из `apk.ts`, читается один раз при setup): «Вышло обновление. Скачай и установи поверх, твои данные сохранятся».
- Кнопка «Скачать APK» → `APK_URL`, если `APK_READY`; иначе задизейбленный «Скоро будет доступно».
- Мета: «Версия {APK_VERSION} · сборка от {APK_BUILD_DATE}», «Подписано ключом»; строка `SHA-256: {APK_SHA256}` показывается только если хэш задан; микрокопия «Android · ~60 МБ · 18+».
- `<details>` «Как установить APK — 4 шага» → компонент `InstallSteps.vue`. Его 4 нумерованных шага (`steps`): (1) нажать «Скачать APK», файл появится в загрузках; (2) открыть файл — Android предупредит, что не из магазина, это нормально; (3) разрешить установку (подсказка Android: Настройки → Безопасность или прямо в браузере); (4) установить и открыть SWAP, вход по номеру телефона без логинов/паролей. Отдельная заметка про Xiaomi («разреши установку из неизвестных источников один раз») лежит в самой `InstallSection`, рядом с `<details>`.

**Env-конфиг раздачи (`frontend-landing/src/lib/apk.ts`)** — всё через Vite env, без правок кода при деплое:

| Переменная | Дефолт | Смысл |
|-----------|--------|-------|
| `VITE_APK_URL` | `'#'` | прямой URL подписанного APK; `APK_READY = (APK_URL !== '#')` |
| `VITE_APK_VERSION` | `'1.0'` | отображаемая версия |
| `VITE_APK_BUILD_DATE` | `'—'` | дата сборки (прочерк = «ещё не задано») |
| `VITE_APK_SHA256` | `''` (пусто → блок скрыт) | SHA-256 подписанного APK для проверки целостности сайдлоада (B-65/QS-M11) |

Store-URL (`stores.ts`): `VITE_GOOGLE_PLAY_URL`, `VITE_APP_STORE_URL`, `VITE_RUSTORE_URL`. (Оффер-заявка из Safety: `VITE_PICKUP_REQUEST_URL`.)

### 13.6. Legal-страницы и FAQ

**Реестр юр-документов** — `frontend-landing/src/lib/legalDocs.ts` (D-14): четыре slug — `privacy` (Политика конфиденциальности), `tos` (Пользовательское соглашение), `community-rules` (Правила сообщества), `pd-consent` (Согласие на обработку персональных данных). Комментарий: slug зеркалят `backend/app/services/legal_service.py`, бэк — источник правды контракта.

**Показ документов** — два входа: модалка `LegalModal` (in-flow, вызывается из InstallSection) и standalone-страница `LegalPage.vue` по `/legal/:slug` (прямые URL для Google Play, мессенджеров, писем). `LegalPage` тянет документ через `fetchLegalDocument(slug)` (`lib/api`), рендерит `title`, пилюлю `version` и тело (markdown → `parseMarkdown` → `LegalArticle`), с состояниями loading/error/retry (`LegalPage.vue`).

**Страница удаления аккаунта** — `frontend-landing/src/pages/DeleteAccountPage.vue`, статическая, под требование Google Play (в комментарии прямо так и сказано). Содержание:

- В приложении: Профиль → «Удалить аккаунт»; вход блокируется сразу; **30 дней** на восстановление (войти снова по номеру); после 30 дней — полное удаление или обезличивание в сроки Политики.
- Без приложения: письмо на `support@swapswap.ru` с номером телефона (запрос от владельца аккаунта); обработка **в течение 10 рабочих дней**, подтверждение ответным письмом.
- Блок «Что происходит с данными» → ссылка на `/legal/privacy`.

**FAQ** — `frontend-landing/src/components/FaqSection.vue`: 6 хардкод-пар вопрос/ответ в массиве `faqs` (что если всё разберут до меня; брать б/у не стрёмно; баллы активности нельзя купить; правда бесплатно; **«В каких городах работает SWAP?» — «Сейчас — Казань, по районам»**, Москва/СПб убраны; безопасно ли скачивать мимо Play). Из того же массива инжектится `FAQPage` JSON-LD в `<head>` (зеркальность разметки и видимого текста для Google, SEO-гейт).

### 13.7. Foreign-edge (D-64) — доступ VPN-юзеров РФ (`docs/operations/foreign-edge.md`)

Это операционный слой инфраструктуры (не часть кода лендинга), но релевантен раздаче/работе приложения из-под VPN. Коротко по доке:

**Проблема**: юзеры в РФ постоянно сидят с VPN; их трафик выходит из-за рубежа и до Timeweb-Москвы доезжает нестабильно. Диагноз: блокировка не тотальная — «чистые» зарубежные IP доходят и до `api.swapswap.ru`, и до `s3.twcstorage.ru`; душатся именно диапазоны VPN-провайдеров.

**Решение (паттерн koych.me)** — GeoDNS на ориджине:

- CoreDNS на ориджине (порт `:53`), гео по IP резолвера / ECS. РФ-резолверы получают ориджин напрямую — `A = 104.171.134.81` (Timeweb Москва), нулевая добавка латентности. Все остальные (включая резолверы VPN) — `A = <VDS_IP>` KZ-релея в Алматы (nginx L4 stream + PROXY protocol v2 → Москва).
- **PROXY protocol v2** включён с первого дня: ориджин (Coolify Traefik) видит реальный IP клиента → per-IP rate-limit и аналитика работают как при прямом подключении. Traefik доверяет PP только с IP VDS (`trustedIPs`), прямые клиенты не затронуты.
- Мобилке никаких изменений — тот же `api.swapswap.ru`. TLS терминирует ориджин, релей — TCP-passthrough (прозрачен, SNI-агностичен); WebSocket проходит (`proxy_timeout 1h`).
- Релей — **тот же VDS**, что egress-прокси для AI (D-05/D-37); IP `176.12.76.71` (порты не конфликтуют: WG 51820/udp + squid на WG vs 80/443 public).
- Rollback: вернуть NS домена на reg.ru (зону там не удаляют).

**Uploads-прокси (Фаза 2, реализована 2026-07-17)**: фото под VPN не доходили из приложения при прямом S3 (браузер телефона доставал, приложение — нет). Домен `uploads.swapswap.ru` гео-ведётся так же, как api (РФ → ориджин, default → релей); на ориджине Traefik-роутер (`config/traefik/uploads-proxy.yml`) проксирует его в `https://s3.twcstorage.ru` с `passHostHeader:false` (SigV4-подпись остаётся валидной). Конфиг бэка: публичные фото — `S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<public-bucket>`; приватные presigned — `S3_PRESIGNED_HOST_OVERRIDE=uploads.swapswap.ru` (бэкенд подменяет только хост в готовой presigned-ссылке, `app/services/storage.py`; тест `tests/test_storage.py::test_s3_presigned_host_override`).

**152-ФЗ (D-64)**: релей не терминирует TLS и ничего не хранит/логирует кроме L4-метаданных — ПД идут транзитом в шифрованном виде, хранение остаётся в РФ (Timeweb). По доке это НЕ трансграничная передача в смысле получателя (получатель — тот же РФ-ориджин), Казахстан — транзитная юрисдикция (шифртекст).

**Риск/судьба**: DNS живёт на ориджине (лёг ориджин — лёг и DNS, но сайт в этот момент и так лежит; negative TTL 600s). Лёг VDS — VPN-юзеры теряют доступ (как сегодня), без VPN всё работает; заодно деградирует нейромодерация (egress на том же боксе, но она асинхронная — manual-queue подхватит).

## 14. Полный справочник API

> Справочник построен по фактическому коду роутеров в `backend/app/api/`. Каждая строка соответствует реальному декоратору `@router.<method>` в исходнике. Если эндпоинта здесь нет — его нет в проекте.

### 14.0. Общие правила

- **Глобального префикса `/api` нет.** Роутеры монтируются со своими префиксами напрямую в `backend/app/main.py` (`app.include_router(...)`). Путь эндпоинта = префикс роутера + путь маршрута.
- **Уровни авторизации** (определены в `backend/app/api/deps.py`):
  - **public** — dependency на пользователя отсутствует (эндпоинт доступен без токена).
  - **CurrentUser** — `get_current_user`: валидный bearer access-JWT; пользователь существует, не soft-deleted (иначе 403), `token_version` совпадает (`backend/app/api/deps.py`).
  - **ActiveUser** — `get_active_user`: то же, что CurrentUser, плюс пользователь НЕ под temp-баном (`banned_until`, D-22) → иначе 403 (`backend/app/api/deps.py`).
  - **ModeratorUser** — `get_moderator`: CurrentUser + `User.is_moderator=true` (роль читается из БД на каждый запрос) + проверка denylist отозванных admin-токенов по `jti` (`backend/app/api/deps.py`).
- **Единый формат ошибок** — `{ "error", "message", "status_code" }` (через `AppError`, `backend/app/core/errors.py`).
- **Мета-эндпоинт:** `GET /health` → `{"status":"ok"}`, public, объявлен прямо в `backend/app/main.py` (не в роутере).

---

### 14.1. Auth — `/auth` (`backend/app/api/auth.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/auth/request-code` | Запрос кода входа на телефон; per-IP rate-limit; в dev-режиме код возвращается в поле `dev_code` (в ответе также `resend_in` и `channel`) | public |
| POST | `/auth/verify` | Проверка кода → выдача access+refresh JWT; для нового номера — создание пользователя и стартовый бонус; для soft-deleted аккаунта — ответ с `reactivation_required` + одноразовым `reactivation_ticket` | public |
| POST | `/auth/reactivate` | Восстановление soft-deleted аккаунта по одноразовому тикету → выдача токенов, `consent_required=true` | public |
| POST | `/auth/refresh` | Обмен refresh-токена на новый access (+ ротация refresh); per-IP rate-limit; повторное использование ротированного токена отзывает семью токенов | public |

---

### 14.2. Users — без префикса (`backend/app/api/users.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/users/me` | Свой профиль (включая `consent_required`, `consent_version`, `tryon_consent`, `public_hidden`, число завершённых сделок `deals_done`) | CurrentUser |
| GET | `/users/{user_id}/public` | Публичный профиль другого участника (whitelist: имя, аватар, рейтинг, число сделок, `is_deleted`); скрытый/несуществующий/заблокированный → одинаковый 404 (анти-энумерация) | CurrentUser |
| GET | `/users/{user_id}/items` | ACTIVE-вещи пользователя для публичного профиля; offset-пагинация (`page`, `limit`, clamp 1..50) | CurrentUser |
| GET | `/users/me/blocked` | Мой список заблокированных (только исходящие блокировки) | CurrentUser |
| POST | `/users/{user_id}/block` | Заблокировать пользователя (идемпотентно; self → 422; 204) | CurrentUser |
| DELETE | `/users/{user_id}/block` | Снять свою блокировку (идемпотентно; 204) | CurrentUser |
| POST | `/users/{user_id}/report` | Пожаловаться на пользователя → очередь CRM; 24-часовой dedup по паре + дневная квота (204) | ActiveUser |
| PATCH | `/users/me` | Частичное обновление профиля: `district`, `lat`/`lon`, `name`, `bio`, `public_hidden` (меняются только присланные поля; `lat`/`lon` требуют geo-consent) | CurrentUser |
| POST | `/users/me/avatar` | Загрузка аватара (multipart `file`); EXIF-strip + resize; аватар НЕ уходит в зарубежную модерацию | CurrentUser |
| DELETE | `/users/me/avatar` | Удаление аватара | CurrentUser |
| POST | `/users/me/consent` | Пост-логин фиксация согласия 152-ФЗ (B-08, D-28); append-only аудит-строка; пересабмитабельно | CurrentUser |
| POST | `/users/me/tryon-consent` | Согласие Цель 5 на виртуальную примерку (B-13/D-37); флипает `User.tryon_consent` | CurrentUser |
| DELETE | `/users/me` | Удаление аккаунта (soft-delete + минимизация ПД, D-33); 409 если есть живая сделка (204 при успехе) | CurrentUser |

---

### 14.3. Items и лента — `/items` (`backend/app/api/items.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/items` | Публикация вещи (multipart: `photos`, `category_id`, `title`, `declared_condition`, опц. `description`/`condition_note`/`size`/`pin_lat`/`pin_lon`) → статус PENDING + постановка в нейромодерацию; требует trans-border consent (иначе 422); daily upload-quota (201) | CurrentUser |
| POST | `/items/{item_id}/resubmit` | Две роли в одной ручке (D-114): **восстановление** после отказа (REJECTED/NEEDS_REVIEW) и **правка живой вещи** (ACTIVE). Фото опциональны; `title`/`description`/`condition_note`/`category_id`/`size`/`clarify_label`; `keep_photo_idx` — ПОЗИЦИИ уже загруженных кадров, которые остаются (ключи наружу не отдаются, в ответе presigned-URL'ы). Живая сделка → 409 `item_in_deal`; статус вне allow-list → 409 `item_not_editable`. Попытку (`resubmit_count`) тратит только восстановление. Требует trans-border consent | CurrentUser |
| POST | `/items/{item_id}/request` | «Хочу забрать» (T1a, D-18): создать сделку REQUESTED (без холда — холд при accept отдающей); rate-limit; возвращает `DealRead` | ActiveUser |
| GET | `/items/feed` | Свайп-лента (cursor-пагинация: `cursor`, `limit` clamp 1..50); фильтры `category_ids`, `groups`, `conditions`, `sizes`, `include_worn`; гео-скоуп по району; ранжирование feed_ranking (при `feed_ranking_enabled`) | CurrentUser |
| POST | `/items/{item_id}/report` | Пожаловаться на ACTIVE-вещь → авто-ремодерация при пороге уникальных репортеров; своя/не-ACTIVE вещь → 404; daily report-quota (204) | ActiveUser |
| GET | `/items/mine` | Мои вещи во всех статусах (owner-scoped, с приватными полями модерации) | CurrentUser |
| GET | `/items/{item_id}` | Карточка вещи; ACTIVE — публична, прочие статусы видит только владелец (иначе 404); модерационные поля скрыты для не-владельца | CurrentUser |
| DELETE | `/items/{item_id}` | Владелец снимает вещь (каскад D-23; DISPUTED-сделка блокирует → 423) (204) | CurrentUser |
| POST | `/items/{item_id}/handoff` | Ответ на off-ramp-предложение (D-51): `keep`/`charity`/`remove`; гонка/повтор → 409 (204) | CurrentUser |

---

### 14.4. Свайпы — `/swipes` (`backend/app/api/swipes.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/swipes/right` | Свайп вправо «в избранное» (D-18): добавить в Favorite, без холда, вещь остаётся в ленте (204) | CurrentUser |
| POST | `/swipes/left` | Свайп влево «мимо»: постоянный скип вещи из ленты (204) | CurrentUser |
| GET | `/swipes/missed` | «Пропущенные» (D-31): недавние left-свайпы по ещё ACTIVE-вещам, newest-first | CurrentUser |
| POST | `/swipes/missed/{item_id}/reclaim` | Отменить left-свайп → вещь возвращается в ленту (204) | CurrentUser |

---

### 14.5. Favorites — `/favorites` (`backend/app/api/favorites.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/favorites/{item_id}` | Добавить вещь в избранное (цель right-свайпа, zero-cost); первый интерес шлёт владельцу WS `item:watched` (разово, 7д-guard) (204) | CurrentUser |
| DELETE | `/favorites/{item_id}` | Убрать из избранного (204) | CurrentUser |
| GET | `/favorites` | Список избранного с derived-состоянием карточки | CurrentUser |

---

### 14.6. Deals — `/deals` (`backend/app/api/deals.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/deals` | Мои сделки (giver или receiver); `status_filter=active` (по умолч.) или `all` | CurrentUser |
| GET | `/deals/incoming` | Входящие «Хочу забрать» на мои вещи (giver-only) | CurrentUser |
| GET | `/deals/{deal_id}/partner` | Публичный профиль второй стороны сделки (D-40; участники only, иначе 404) | CurrentUser |
| POST | `/deals/{deal_id}/accept` | Отдающая принимает запрос (accept-gate): ставится HOLD баллов получателя; при нехватке баллов → 422 | ActiveUser |
| POST | `/deals/{deal_id}/decline` | Отдающая отклоняет запрос; вещь обратно в ленту | CurrentUser |
| POST | `/deals/{deal_id}/giver-confirm` | Отдающая «Я отдала» (T2): взводит подтверждение получателя; баллы ещё не двигаются | CurrentUser |
| POST | `/deals/{deal_id}/receiver-confirm` | Получательница «Я забрала» (T3): CREDIT отдающей, вещь HANDED_OVER; опц. тело `condition_ok` (D-54) | CurrentUser |
| POST | `/deals/{deal_id}/dispute` | «Есть проблема» (T7): любая сторона; заморозка таймеров, маршрут в модерацию | CurrentUser |
| POST | `/deals/{deal_id}/post-dispute` | «Вещь не получена?» после авто-закрытия (D-59; только `settled_by=AUTO`, в окне); тело `reason` | CurrentUser |
| POST | `/deals/{deal_id}/cancel` | Отменить сделку (T4a/T4b): RELEASE, вещь в ленту, штраф D-22, без CREDIT | CurrentUser |
| GET | `/deals/{deal_id}/chat` | История чата сделки (cursor-пагинация: `cursor`, `limit`; newest-first); участники only | CurrentUser |
| POST | `/deals/{deal_id}/chat` | Отправить сообщение в чат сделки (persist + WS broadcast обоим) (201) | CurrentUser |

> «Хочу забрать» (создание запроса) реализовано как `POST /items/{item_id}/request` (см. 14.3), а не в `/deals`.

---

### 14.7. Points — `/points` (`backend/app/api/points.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/points/balance` | Баланс: `available` + `held` (вычисляется из журнала транзакций; поле `balance` = `available` для совместимости) | CurrentUser |
| GET | `/points/transactions` | История транзакций (offset-пагинация: `page`, `limit`, clamp 1..100) | CurrentUser |

---

### 14.8. Categories — без префикса (`backend/app/api/categories.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/categories` | Каталог: группы + атомарные категории + шкалы размеров (D-44/D-52) | public |

---

### 14.9. Geo — `/geo` (`backend/app/api/geo.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/geo/cities` | Список поддерживаемых городов (ручной fallback при отказе гео, D-17) | public |

---

### 14.10. Legal — `/legal` (`backend/app/api/legal.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/legal/documents` | Список юр-документов (`slug`, `title`, `version`) | public |
| GET | `/legal/documents/{slug}` | Полный текст документа (`+body`); неизвестный slug → 404 | public |

> Public по замыслу: consent-гейт должен показать документы до аутентификации.

---

### 14.11. Try-on — без префикса (`backend/app/api/tryon.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/tryon` | Виртуальная примерка (multipart: `item_id`, `file`=фото тела); требует trans-border consent (иначе 403); lifetime-лимит бесплатных примерок (`tryon_used >= tryon_free_lifetime` → 429, D-57); вещь недоступна/не в примеряемой группе → 404/422; синхронный вызов внешнего провайдера, фото тела удаляется после ответа (delete-after-fetch) | ActiveUser |

---

### 14.12. Push — `/push` (`backend/app/api/push.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/push/register` | Регистрация device-token (идемпотентный upsert по паре user+platform; `platform` ∈ `rustore`/`fcm`/`ios`, D-30) (204) | CurrentUser |

---

### 14.13. Events — пользовательские `/events` (`backend/app/api/events.py`, `router`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/events/active` | PUBLISHED-события в городе пользователя (не завершённые), с per-user флагом `seen` (D-49) | CurrentUser |
| GET | `/events/{event_id}` | Публичная карточка события (только PUBLISHED/ENDED; DRAFT/CANCELLED/неизвестный → 404) | CurrentUser |
| POST | `/events/{event_id}/seen` | Отметить событие как показанное (идемпотентно; управляет overlay-vs-плашка) (204) | CurrentUser |

---

### 14.14. Events (Admin CRM) — `/admin/events` (`backend/app/api/events.py`, `admin_router`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/admin/events` | Создать DRAFT-событие (multipart: `title`, `city`, `address`, `lat`, `lon`, `starts_at`, `ends_at`, опц. `description`/`cover`) (201) | ModeratorUser |
| PATCH | `/admin/events/{event_id}` | Редактировать DRAFT/PUBLISHED (terminal → 422; меняются только присланные поля); материальные правки шлют WS `event:updated` | ModeratorUser |
| POST | `/admin/events/{event_id}/publish` | DRAFT → PUBLISHED; WS `event:published` онлайн-юзерам города | ModeratorUser |
| POST | `/admin/events/{event_id}/cancel` | DRAFT/PUBLISHED → CANCELLED; WS `event:cancelled` видевшим | ModeratorUser |
| DELETE | `/admin/events/{event_id}` | Хард-удаление только DRAFT (видимое → 422) (204) | ModeratorUser |
| GET | `/admin/events` | Список событий для CRM (фильтр `status`, offset-пагинация `page`/`limit` clamp 1..50) | ModeratorUser |
| GET | `/admin/events/{event_id}` | Одно событие для CRM | ModeratorUser |

---

### 14.15. Admin (модерация, споры, CRM-логин) — `/admin` (`backend/app/api/admin.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/admin/login` | Вход в CRM по shared-паролю → moderator access-token; per-IP rate-limit, constant-time compare; пустой `ADMIN_PASSWORD` → 403; неверный пароль → 401 | public |
| POST | `/admin/logout` | Отзыв текущего admin-токена (denylist `jti` до истечения TTL) (204) | ModeratorUser |
| POST | `/admin/deals/{deal_id}/resolve` | Решение по DISPUTED-сделке (T8, query-параметр `outcome`): `giver` → settle (CREDIT, COMPLETED); `receiver` → refund + штраф/бан гивера (D-22) | ModeratorUser |
| POST | `/admin/deals/{deal_id}/post-dispute/resolve` | Вердикт по пост-спору авто-закрытой сделки (D-59, query-параметр `outcome`): `rejected` / `fraud_confirmed` | ModeratorUser |
| GET | `/admin/moderation/queue` | FIFO-очередь вещей NEEDS_REVIEW на ручную модерацию (D-27; `page`/`limit` clamp 1..50) | ModeratorUser |
| POST | `/admin/moderation/items/{item_id}/approve` | Ручной аппрув вещи → ACTIVE (тело: `condition`, `category_id`); WS владельцу | ModeratorUser |
| POST | `/admin/moderation/items/{item_id}/reject` | Ручной реджект вещи → REJECTED (тело: `reason`); WS владельцу | ModeratorUser |
| GET | `/admin/deals` | Очередь сделок для триажа (по умолч. `status=DISPUTED`; `post_disputed=true` → открытые пост-споры, `status` игнорируется; `page`/`limit`) | ModeratorUser |
| GET | `/admin/deals/{deal_id}` | Одна сделка + полный транскрипт чата | ModeratorUser |
| GET | `/admin/user-reports` | Очередь жалоб на пользователей (по умолч. открытые; сорт по числу уникальных репортеров; `page`/`limit`/`resolved`) | ModeratorUser |
| POST | `/admin/user-reports/{report_id}/resolve` | Вердикт по жалобе на пользователя (D-63; `BANNED` переиспользует temp-бан D-22; повтор → 409) (204) | ModeratorUser |

---

### 14.16. Admin Analytics — `/admin/analytics` (`backend/app/api/admin_analytics.py`)

Раздел «Аналитика» в CRM (D-60), только чтение. Day-бакеты — Europe/Moscow (кроме liquidity — UTC-когорты).

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| GET | `/admin/analytics/summary` | Сводка: DAU (сегодня/вчера + 14-дневный ряд), WAU 7д, свайпы 7д (take/skip), сделки 7д, загрузки, метрика ликвидности 14д | ModeratorUser |
| GET | `/admin/analytics/timeseries` | Временной ряд событий по дням (`days` clamp 1..90, опц. `event_type`) | ModeratorUser |
| GET | `/admin/analytics/funnels` | Воронки items/deals/attrition + SMS/лента/свайпы (`days` clamp 1..90) | ModeratorUser |
| GET | `/admin/analytics/liquidity` | Метрика №1 (ликвидность по когортам городов, UTC-SQL как есть) | ModeratorUser |
| GET | `/admin/analytics/events` | Сырой лог событий аналитики (offset-пагинация clamp 1..100, опц. `event_type`) | ModeratorUser |

---

### 14.17. Client analytics — без префикса (`backend/app/api/analytics.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/analytics/batch` | Приём клиентских событий (мобилка, D-60): батч `events` (1..50) + `launch_id`; per-user rate-limit; идемпотентность по `client_event_id` (48ч); невалидное событие тихо дропается, структурно кривой батч → 422; `item_id`/`deal_id` от клиента не принимаются, `session_id` считает сервер (204) | CurrentUser |

---

### 14.18. Client logs — без префикса (`backend/app/api/client_logs.py`)

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/client-logs` | Приём JS-крашей/ошибок с мобилки (батч `events` 1..20, уровни `error`/`warn`/`info`) → серверный логгер `swap.client`; per-user rate-limit (204) | CurrentUser |

---

### 14.19. WebSocket — без префикса (`backend/app/api/ws.py`)

| Тип | Путь | Назначение | Auth |
|---|---|---|---|
| WS | `/ws` | Персональная per-user комната realtime-событий. Токен передаётся на handshake через `Sec-WebSocket-Protocol` (`bearer, <jwt>`) или query `?token=...`; невалидный/отсутствующий/удалённый/забаненный → close 4001. Входящие фреймы игнорируются | JWT на handshake (не HTTP-dependency) |

Сервер → клиент шлёт события (имена — из кода источников):

- **Сделки:** `deal:requested` (`items.py`), `deal:accepted`, `deal:declined`, `deal:giver_confirmed`, `deal:completed`, `deal:cancelled`, `deal:disputed`, `deal:post_disputed`, `deal:message` (`deals.py`), `deal:resolved`, `deal:post_dispute_resolved` (`admin.py`).
- **Вещи:** `item:watched` (`favorites.py`); `item:available` (`deals.py` decline/cancel и воркер таймаута сделки `workers/deal_timeout.py`); `item:moderated` — тип формируется в `backend/app/services/moderation_service.py` и доставляется как из воркера нейромодерации, так и из ручного аппрува/реджекта в `backend/app/api/admin.py`.
- **События (офлайн-свопы):** `event:published`, `event:updated`, `event:cancelled` (`events.py`, `admin_router`); `event:ended` — авто-завершение офлайн-события, шлётся всем видевшим (`backend/app/workers/events_expiry.py`).
- **Воркер-originated напоминания/офферы:** `deal:reminder` — напоминание о таймере сделки получателю (`backend/app/workers/deal_timeout.py`); `item:handoff_offer` — off-ramp-предложение владельцу застоявшейся вещи (`backend/app/workers/feed_ranking.py`).

Доставка сокетам, удерживаемым другим процессом (worker-originated события), идёт через Valkey-fanout в `backend/app/ws/manager.py`.

### 14.20. Гардероб и образы — `/wardrobe` (`backend/app/api/wardrobe.py`)

> Целый роутер, которого в этом справочнике не было: гардероб построен и выкачен под флагом
> (`wardrobe_enabled` на бэке, `EXPO_PUBLIC_WARDROBE_ENABLED` на мобиле), а §14 объявлен полным.
> Продуктовая часть — [docs/architecture/wardrobe.md](docs/architecture/wardrobe.md) (спека фазы 1)
> и [docs/architecture/wardrobe-core.md](docs/architecture/wardrobe-core.md) (что построено, что
> заносим, замер на проде). Здесь — только контракт.

| Метод | Путь | Назначение | Auth |
|---|---|---|---|
| POST | `/wardrobe/items` | Своя вещь: multipart `photo` + опц. `group_key`/`title`/`custom_category_id`/`source` (D-115: `camera` \| `gallery_single` \| `batch`, нигде не хранится, уходит только в аналитику). Фото — СНИМОК в приватный префикс `wardrobe/`, не ссылка на `Item.photos`; ставит задачу вырезки фона. Капы: 50 своих вещей (422 `wardrobe_full`), дневная квота загрузок (429) | ActiveUser |
| POST | `/wardrobe/items/from-feed` | Импорт понравившейся вещи из ленты (идемпотентно: повтор возвращает существующую строку). Общий кап 200 вещей | ActiveUser |
| GET | `/wardrobe/items` | Список. По `?envelope=1` (D-106) — энвелоп с серверными счётчиками по шкафам и бакетам; без флага голый массив, чтобы деплой не ронял экран у не получивших OTA | CurrentUser |
| PATCH | `/wardrobe/items/{id}/display-mode` | Тумблер «с фоном / без фона» (`AUTO` \| `ORIGINAL`, D-66) | CurrentUser |
| PATCH | `/wardrobe/items/{id}/group` | Смена бакета (whitelist групп) | CurrentUser |
| PATCH | `/wardrobe/items/{id}/custom-category` | Перенос вещи на пользовательскую полку (D-94) | CurrentUser |
| PATCH | `/wardrobe/items/{id}/title` | Правка названия | CurrentUser |
| DELETE | `/wardrobe/items/{id}` | Удаление вещи из шкафа (204) | CurrentUser |
| POST | `/wardrobe/items/{id}/retry-bg-removal` | Ручной повтор вырезки фона; кап `bg_removal_max_retries` | CurrentUser |
| GET · POST · PATCH · DELETE | `/wardrobe/categories[/{id}]` | Пользовательские полки (D-94), кап 8 | CurrentUser |
| PUT | `/wardrobe/items-order` | Ручной порядок вещей (D-99…D-101) | CurrentUser |
| GET · PUT | `/wardrobe/drawer-order` · `/wardrobe/drawer-colors` | Порядок и расцветки ящиков комода (D-95, D-99) | CurrentUser |
| POST · GET | `/wardrobe/looks` | Создать образ / список. Кап 20 образов | CurrentUser |
| GET · PATCH · DELETE | `/wardrobe/looks/{id}` | Карточка образа, правка, удаление | CurrentUser |
| PUT | `/wardrobe/looks/{id}/items` | Состав слотов образа (кап 6 аксессуаров на образ) | CurrentUser |
| DELETE | `/wardrobe/looks/{id}/items/{wardrobe_item_id}` | Убрать вещь из образа | CurrentUser |
| POST | `/wardrobe/looks/{id}/tryon` | Примерка ОБРАЗА (отдельно от примерки одной вещи из ленты, `/tryon`): платная, `TryOnCredit`, идемпотентный возврат кредита при неудаче | ActiveUser |

**Вырезка фона** — self-host ONNX на CPU в ARQ-воркере (`workers/wardrobe.py`), 0 ₽ и ноль
трансбордера. Провал не фатален: `bg_status=FAILED`, интерфейс честно показывает оригинал и даёт
«повторить». С D-115 провал эмитит `wardrobe_bg_failed` — единственный измеримый признак качества
исходника (домашний кадр на ковре режется хуже галерейного).

---

## 15. Аутентификация и онбординг

### 15.1 Обзор

Вход в приложение — **без паролей**: пользователь вводит номер телефона, получает одноразовый код, подтверждает его и получает пару JWT (access + refresh). Токены и есть учётные данные — «Phone+SMS auth has no passwords — tokens are the credential» (`backend/app/core/security.py`).

Задействованные файлы:

| Слой | Файл | Роль |
| --- | --- | --- |
| Роутер | `backend/app/api/auth.py` | `/auth/request-code`, `/auth/verify`, `/auth/reactivate`, `/auth/refresh` |
| SMS-логика | `backend/app/services/sms_service.py` | генерация/сверка кода в Valkey, провайдеры, rate-limit |
| Домен | `backend/app/services/auth_service.py` | телефон → пользователь, стартовый бонус, ротация refresh, consent |
| JWT | `backend/app/core/security.py` | выпуск/валидация access + refresh |
| Контракт | `backend/app/schemas/auth.py` | Pydantic-схемы (источник правды) |
| Конфиг | `backend/app/core/config.py` | TTL, лимиты, режим SMS |
| Модель | `backend/app/models/user.py` | `User` (телефон, consent-снимок, `token_version`, `deleted_at`) |
| Mobile-экраны | `mobile/src/screens/auth/PhoneScreen.tsx`, `CodeScreen.tsx` | ввод телефона и кода |
| Mobile-сессия | `mobile/src/store/auth.ts` | хранение токенов, холодный старт, single-flight refresh |
| Mobile-транспорт | `mobile/src/api/client.ts` | bearer-заголовок, refresh-retry на 401 |

Эндпоинты (`backend/app/api/auth.py`):

| Метод | Путь | Схема ответа | Назначение |
| --- | --- | --- | --- |
| POST | `/auth/request-code` | `RequestCodeOut` | выпустить код на номер |
| POST | `/auth/verify` | `TokenOut` | проверить код → выдать токены |
| POST | `/auth/reactivate` | `TokenOut` | восстановить soft-deleted аккаунт по тикету |
| POST | `/auth/refresh` | `RefreshOut` | обменять refresh на новый access (+ ротация refresh) |

### 15.2 Нормализация телефона

Номер приводится к формату, близкому к E.164, функцией `normalize_phone` (`backend/app/services/sms_service.py`): мусор вычищается, RU-форма `8XXXXXXXXXX` (11 цифр) переводится в `+7XXXXXXXXXX`, отсутствующий `+` добавляется. Валидация — регулярка `^\+[1-9]\d{9,14}$`; при несоответствии поднимается `ValueError` («Похоже, номер введён неверно.»), что через Pydantic-валидатор (`schemas/auth.py`, `RequestCodeIn._normalize` / `VerifyIn._normalize`) отдаётся как 422. `VerifyIn` дополнительно валидирует поле `code` — только цифры (`_digits`, иначе 422).

На мобиле (`mobile/src/screens/auth/PhoneScreen.tsx`) ввод замаскирован: префикс `+7` — фиксированный, пользователь редактирует только 10 локальных цифр (`LOCAL_LEN = 10`), на бэкенд уходит `+7XXXXXXXXXX`. Маска терпит вставку форм `+7…`, `8…` и 11-значных.

### 15.3 Запрос кода — `POST /auth/request-code`

Порядок (`backend/app/api/auth.py` → `request_code`, далее `SmsService.request_code`):

1. **Per-IP лимит** перед per-phone-защитами (антипампинг SMS, QS-M2/B-65): окно `rl:reqcode:ip:{ip}` — `auth_reqcode_ip_per_window` = **15** запросов за `auth_reqcode_ip_window_sec` = **3600 с** (`config.py`).
2. **Cooldown на повтор**: `SET NX EX` ключа `sms:cd:{phone}` на `sms_resend_cooldown_sec` = **60 с**; слишком ранний повтор → 429 `sms_rate_limited` с `retry_after`.
3. **Суточная квота на номер**: ключ `sms:req:{phone}` с TTL 1 сутки (`SET NX EX` бакета + `INCR`, QS-L16), `sms_max_requests_per_day` = **3**; превышение → 429.
4. **Генерация кода**: `secrets.randbelow(10**длина)` с нулевым паддингом, длина `sms_code_length` = **4** цифры; хранится в `sms:code:{phone}` с TTL `sms_code_ttl_sec` = **600 с** (10 мин). Счётчик попыток `sms:att:{phone}` удаляется. Код живёт только в Valkey — **никогда не в БД и не в логах** (докстринг `sms_service.py`).
5. Провайдер отправляет код (`provider.send`).

Ответ `RequestCodeOut` (`schemas/auth.py`): `resend_in` (= 60 с), `dev_code` (код **только** при `sms_dev_mode`, иначе `None`), `channel`. Значение `channel`: `"voice"` при `sigma_primary_channel == "otpcall"`, `"flashcall"` в остальных sigma-случаях, `"dev"` при dev-провайдере. Событие аналитики `sms_sent` пишется без телефона (D-60).

### 15.4 SMS-провайдеры (D-11) и статус реального шлюза

Выбор провайдера — фабрика `_build_sms_provider` (`api/auth.py`): `sigma` → `SigmaSmsProvider`, иначе `DevSmsProvider`.

- **`DevSmsProvider`** (`sms_service.py`): реальный SMS не отправляет (`send` возвращает `None`) — код показывается в UI. Это и есть режим D-11 «SMS на HOLD».
- **`SigmaSmsProvider`** (`sms_service.py`): продовый шлюз SigmaSMS. Один запрос `POST {sigma_api_url}/sendings` с primary-каналом + СМС-фолбэком каскадом на стороне провайдера (`fallbacks[]`, срабатывает по статусу `failed` или таймауту `sigma_fallback_timeout_sec` = 50 с). Primary настраивается `sigma_primary_channel`: `otpcall` (робот диктует код, `type=voice`) или `flashcall` (код = последние цифры номера звонящего). Код задаём мы (`payload.text`), поэтому контракт `SmsService` (генерация/сверка в Valkey) не меняется. Data-minimization: провайдеру уходит только номер + код (ни имени, ни `user_id`); в логи не пишутся ни код, ни номер. Токен из ЛК подставляется в заголовок `Authorization` **без** префикса `Bearer`.

**Текущий статус (значения по умолчанию `config.py`):** `sms_dev_mode = True`, `sms_provider = "dev"`. То есть по умолчанию реальный шлюз выключен, код показывается в UI. Решение D-11 зафиксировано (прод-шлюз = SigmaSMS), но включается только через env. Прод-гарды (`_forbid_insecure_prod`, `config.py`):
- `SMS_DEV_MODE` в проде обязан быть `false` (иначе «утечка кодов» → отказ загрузки);
- `SMS_PROVIDER` ∈ {`dev`,`sigma`}; при `sigma` обязателен `SIGMA_API_TOKEN`; `sigma_primary_channel` ∈ {`otpcall`,`flashcall`};
- `sms_provider == "dev"` в проде — не фатально, но громкий warning: коды пользователям не доходят;
- `SMS_CODE_LENGTH >= 4` в проде (OTP — единственный фактор).

### 15.5 Проверка кода — `POST /auth/verify`

`SmsService.verify_code` (`sms_service.py`):

1. Проверка блокировки `sms:lock:{phone}` → если есть, 429 `sms_rate_limited` с оставшимся временем.
2. Чтение `sms:code:{phone}`; если нет — 400 `code_expired` («Код истёк. Запроси новый.»).
3. Сравнение **constant-time** (`hmac.compare_digest`). При несовпадении: инкремент `sms:att:{phone}` (TTL = TTL кода). По достижении `sms_max_verify_attempts` = **5** ставится блокировка `sms:lock:{phone}` на `sms_lockout_sec` = **1800 с** (30 мин), код и счётчик удаляются. Ошибка — 400 `invalid_code`.
4. При успехе код, счётчик попыток и cooldown удаляются.

Сводка лимитов (`config.py`):

| Параметр | Значение | Настройка |
| --- | --- | --- |
| Длина кода | 4 цифры | `sms_code_length` |
| TTL кода | 600 с (10 мин) | `sms_code_ttl_sec` |
| Запросов кода в сутки на номер | 3 | `sms_max_requests_per_day` |
| Cooldown повтора | 60 с | `sms_resend_cooldown_sec` |
| Попыток ввода до блокировки | 5 | `sms_max_verify_attempts` |
| Блокировка после исчерпания попыток | 1800 с (30 мин) | `sms_lockout_sec` |

Логика бэкенда `verify` (`api/auth.py`) после успешной сверки кода:

1. **Проверка на удалённый аккаунт** (QS-L3, см. §15.9): `auth_service.deleted_user_id` ищет `User` с этим телефоном и `deleted_at IS NOT NULL`. Если найден — токены **не выдаются**, возвращается `TokenOut` с `reactivation_required=True` и одноразовым тикетом (`access_token`/`refresh_token` пустые).
2. Иначе `auth_service.get_or_create_user`: upsert `User` по телефону (`INSERT … ON CONFLICT(phone) DO NOTHING`), начисление стартового бонуса (§15.6), вычисление `consent_required`. Consent 152-ФЗ **здесь не собирается** — сначала аутентификация (телефон = договорное основание ст.6 ч.1 п.5), consent — пост-логин через `POST /users/me/consent` (B-08; `VerifyIn` не содержит consent-полей).
3. Выпуск access + refresh с текущим `token_version` пользователя (`auth_service.get_token_version`).

`TokenOut` (`schemas/auth.py`): `access_token`, `refresh_token`, `token_type="bearer"`, `is_new_user`, `consent_required`, плюс `reactivation_required`/`reactivation_ticket`. Флаг `consent_required` истинен, если consent не записан или его версия устарела (`row.consent_given_at is None or row.consent_version != consent_version`, где `consent_version` = **"1.0"** по умолчанию, `config.py`).

### 15.6 Стартовый бонус (D-01)

Начисляется при **первой в жизни** верификации номера. `get_or_create_user` вызывает `grant_signup_bonus` (`backend/app/services/points_service.py`), которая пишет транзакцию `SIGNUP_BONUS` на `signup_bonus_points` = **9** баллов (`config.py`, «×3 scale») с идемпотентным ключом `signup:{user_id}` (`ON CONFLICT DO NOTHING`) — ровно один раз на пользователя. Флаг `is_new_user` в `TokenOut` равен `bonus.applied` (True только когда строка бонуса реально создана). Всё это — внутри одной атомарной транзакции (`atomic(sm)`): upsert `User` + начисление бонуса + аналитическое событие `sms_verified`. Consent-снимок в этой транзакции **НЕ** пишется — consent собирается отдельно, пост-логином (§15.5, `submit_consent` / B-08).

### 15.7 JWT: access + refresh

`backend/app/core/security.py`, алгоритм — HS256 (`jwt_algorithm`, `config.py`), подпись — `jwt_secret`.

| Токен | TTL | Claims |
| --- | --- | --- |
| access | `access_token_ttl_min` = **30 мин** | `sub` (id), `type="access"`, `iat`, `exp`, `tv` (token_version) |
| refresh | `refresh_token_ttl_days` = **30 дней** | `sub`, `type="refresh"`, `jti` (случайный, single-use), `tv`, `iat`, `exp` |

`sub` несёт id пользователя строкой. `tv` (`token_version`) в access-токене (QS-L1) позволяет отозвать и выданные access-токены при bump `token_version`. Refresh-токен PII-free (только `sub/type/jti/tv/iat/exp`). Прод-гард требует непустой не-дефолтный `JWT_SECRET` длиной ≥ 32 символов.

### 15.8 Ротация refresh — `POST /auth/refresh` (B-07)

`api/auth.py` → `auth_service.rotate_refresh`:

1. **Per-IP лимит** окна `rl:refresh:ip:{ip}`: `auth_refresh_ip_per_window` = **30** за `auth_refresh_ip_window_sec` = **300 с** (DoS / брутфорс секрета).
2. Декод refresh (`decode_refresh_token`); при невалидности — 401 `unauthorized`.
3. **Single-use через Valkey**: `jti` заявляется атомарно `SET NX EX` ключом `rt:spent:{jti}` на остаток жизни токена. Если заявить не удалось (повтор/replay уже потраченного `jti`) — это трактуется как кража: `bump_token_version` инкрементит `User.token_version`, отзывая **всю семью** токенов, и возвращается 401 `token_reuse` («Сессия отозвана из соображений безопасности…»).
4. Проверка пользователя: пользователь отсутствует или `deleted_at` не пуст → 403 `account_deleted`; несовпадение `claims.token_version` с `User.token_version` → 401 `unauthorized`.
5. Выпуск **нового** access и **нового** refresh с текущим `tv` (ротация на каждый вызов).

Ответ `RefreshOut`: `access_token`, `refresh_token`, `token_type` (без `is_new_user`/`consent_required` — это login-time факты, авторитетен `/users/me`). Поле `User.token_version` (`models/user.py`) — версия семьи refresh-токенов, инкремент = stateless-отзыв всех выданных токенов (logout-all / реакция на кражу).

### 15.9 Восстановление удалённого аккаунта (QS-L3, D-33)

Если верифицированный номер принадлежит soft-deleted аккаунту (в 30-дневном окне до псевдонимизации телефона; `phone_pseudonymize_days` = 30, `config.py`), `/auth/verify` не логинит молча: генерируется одноразовый тикет (`secrets.token_urlsafe(32)`), кладётся в `reactivate:ticket:{ticket}` на `_REACTIVATE_TICKET_TTL` = **600 с** (`api/auth.py`), и в `TokenOut` возвращаются `reactivation_required=True` + `reactivation_ticket`. Мобилка (`CodeScreen.tsx`) показывает `Alert` «Восстановить аккаунт?»; по подтверждению вызывается `POST /auth/reactivate` с тикетом. `reactivate` (`api/auth.py`) через `getdel` потребляет тикет однократно (истёк → 401 `reactivation_expired`), `auth_service.reactivate` снимает `deleted_at`, и выдаются токены с `consent_required=True` (consent обнулён при удалении → форсированный повторный consent). Отмена — без действий.

### 15.10 Клиентские сессии (SecureStore)

`mobile/src/store/auth.ts` (zustand):

- **refresh-токен** хранится в `expo-secure-store` (Keychain/Keystore) под ключом `swap.refresh_token`, с опцией `WHEN_UNLOCKED_THIS_DEVICE_ONLY` — синхронизация в iCloud Keychain отключена, чтобы credential РФ-пользователя не реплицировался на серверы Apple (B-07, license-gate). В сторе есть in-memory зеркало `refreshToken`, но durable-источник — SecureStore.
- **access-токен** держится только в памяти: `setAccessToken` (`api/client.ts`) кладёт его в модульную переменную, `api()` добавляет заголовок `Authorization: Bearer <access>`.
- `setSession(token)` сохраняет refresh в SecureStore, ставит access, выставляет `signedIn=true`, `hydrated=true`, `consentRequired`, `isNewUser`.
- `signOut()` очищает access и удаляет refresh из SecureStore, сбрасывает `consentRequired` (чтобы устаревший `true` не запер следующий аккаунт).

**Single-flight refresh** (`store/auth.ts` + `client.ts`): при 401 на авторизованном вызове `client.ts` дёргает зарегистрированный `refreshHandler`; параллельные 401 разделяют один вызов `/auth/refresh` (`inflight`); при успехе повтор запроса один раз. Определённо «мёртвая» сессия — только `ApiClientError` со статусом 401/403 (`isSessionDead`); транзиент (нет сети / VPN-дыра / 5xx) refresh-токен **не** стирает (owner-баг 2026-07-19). 403 `account_deleted` от любого вызова → форс `signOut` (`setAccountDeletedHandler`); 401, переживший refresh, → `signOut` (`setAuthExpiredHandler`). Аплоады идут через `apiForm` (XHR, таймаут 120 с) с той же логикой refresh-retry; `/auth/refresh` шлётся `postNoAuth` (без bearer и без refresh-retry, таймаут 15 с, чтобы не рекурсировать).

Есть dev-байпас: при `__DEV__` и заданной `EXPO_PUBLIC_DEV_TOKEN` стор стартует уже залогиненным (`signedIn`, `hydrated`, `consentRequired=false`); в прод/CI-сборках переменная не задаётся, `__DEV__` = false.

### 15.11 Холодный старт и восстановление сессии (B-07)

Флаг `hydrated` (`store/auth.ts`) остаётся `false`, пока не завершится попытка восстановить сессию. При старте (не dev-сборка) читается refresh из SecureStore (`loadRefresh`):

- нет токена → `hydrated=true` (уходим на экран телефона);
- токен есть → `refreshTokens` → при успехе ставим новый access/refresh, `signedIn=true`, `hydrated=true`;
- определённо мёртвая сессия (401/403) → стираем refresh, `hydrated=true` (на телефон);
- транзиент → входим в приложение без access (`refreshToken=rt`, `signedIn=true`, `hydrated=true`) — первый же 401 поднимет refresh, когда сеть вернётся (не разлогиниваем под сломанным VPN).

Пока `hydrated=false`, `RootNavigator` держит `SplashScreen` (`mobile/src/screens/SplashScreen.tsx`, `ActivityIndicator`), чтобы возвращающийся пользователь не увидел вспышку экрана телефона.

### 15.12 Маршрутизация: онбординг и consent-гейт

`mobile/src/navigation/RootNavigator.tsx` выбирает стек по `auth.hydrated`, `auth.signedIn`, `auth.consentRequired` и состоянию онбординга:

1. `!hydrated` → **Splash** (идёт восстановление сессии).
2. `signedIn` → сначала (при `consentRequired`) экран **ConsentGate** (`screens/consent/ConsentScreen`, жест «назад» отключён; переживает перезагрузки через `/users/me`, B-08), затем (при первом запуске) **Onboarding**, затем **Tabs** (+ вложенные экраны DealChat, MyItems, PublicProfile, BlockedUsers, EventDetail).
3. Не залогинен → стек **Phone → Code**, плюс публичный **LegalDoc** (без auth).

Онбординг — «once per install» (B-10): флаг `swap.onboarding.seen` персистится в **AsyncStorage** (не SecureStore — не sensitive, `mobile/src/store/onboarding.ts`); показывается только при `hydrated && !seen`, поэтому возвращающийся пользователь его не видит.

### 15.13 Экраны входа (mobile)

- **`PhoneScreen.tsx`**: логотип, заголовок «Вход по телефону», подсказка «Пришлём короткий код. Паролей нет.», маскированный ввод `+7 (XXX) XXX-XX-XX`, кнопка «Получить код» активна только при 10 цифрах. По сабмиту — `requestCode({phone})` (`mobile/src/api/auth.ts`), переход на `Code` с `devCode`, `resendIn`, `channel`.
- **`CodeScreen.tsx`**: заголовок зависит от `channel` — «Сейчас позвоним» для `voice`/`flashcall`, иначе «Код из SMS». Тексты: для `voice` — робот продиктует код, для `flashcall` — «Введи последние 4 цифры номера, с которого звонили» (совпадает с длиной кода 4). В dev-режиме над инпутом показывается «dev-код: NNNN» (из `dev_code`). Кнопка «Войти» → `verify({phone, code})`; при `reactivation_required` — `Alert` восстановления (§15.9), иначе `setSession(token)`. Повторная отправка кода блокируется таймером `resend_in` (по умолчанию 60 с, отсчёт `mmss`), по истечении — повторный `requestCode` (старый код инвалидируется на сервере, инпут очищается, dev-код пере-подставляется). Ошибки маппятся из `ApiClientError`.

Формат ошибок единый — `{error, message, status_code}` (backend `AppError`), на клиенте зеркалится классом `ApiClientError` (`mobile/src/api/client.ts`). Специфичные коды auth-флоу: `sms_rate_limited` (429), `code_expired`/`invalid_code` (400), `sms_send_failed` (502), `unauthorized`/`token_reuse`/`reactivation_expired` (401), `account_deleted` (403).

## 16. Процесс, инфраструктура, roadmap, решения, метрики

> Финальная справочная секция. Каждое утверждение опирается на конкретный файл (указан inline). Пороги и числа взяты из `backend/app/core/config.py` и кода, не из общих соображений.

### 16.1 Инфраструктура и деплой

Прод-развёртывание — Docker Compose на Timeweb Cloud (РФ); TLS терминируется на edge-прокси (Caddy / Timeweb LB) перед контейнерами (`docker-compose.yml`, шапка файла). Объектное хранилище (Timeweb S3) в compose **не входит** — это внешний сервис (D-06).

**Сервисы (`docker-compose.yml`):**

| Сервис | Образ / команда | Порт | Примечание |
| --- | --- | --- | --- |
| `postgres` | `postgres:16-alpine` | 5432 (internal) | healthcheck `pg_isready` |
| `valkey` | `valkey/valkey:8-alpine`, `--appendonly yes` | 6379 (internal) | BSD-3, НЕ Redis 8+ (SSPL, D-16); appendonly → очередь ARQ переживает рестарт |
| `migrate` | тот же backend-образ, `alembic upgrade head` | one-shot (`restart: "no"`) | применяет миграции ДО старта api/worker (`depends_on ... service_completed_successfully`) |
| `backend` | `uvicorn app.main:app --proxy-headers --forwarded-allow-ips *` | `127.0.0.1:8000` | биндится на loopback — доступен только edge-прокси; healthcheck `GET /health` |
| `worker` | тот же образ, `arq app.workers.worker.WorkerSettings` | — | без HTTP-порта |
| `landing` | build `./frontend-landing` | `127.0.0.1:8080:80` | маркетинг + APK |
| `admin` | build `./frontend-admin` | `127.0.0.1:8081:80` | внутренняя CRM (D-50), держать за VPN/basic-auth |

**Образ бэкенда (`backend/Dockerfile`):** multi-stage `python:3.12-slim`, менеджер зависимостей `uv`; **один образ обслуживает и API, и ARQ-worker** (различается только командой). Non-root пользователь uid 10001. Старт API — через `start-api.sh` (alembic + seed из этого же образа, потом сервер — комментарий про инцидент 2026-07-15: Coolify pre-deploy бежит в старом контейнере и новых миграций не видит). HEALTHCHECK в образ намеренно не зашит (worker делит образ и HTTP-порта не имеет; per-service health живёт в compose/Coolify).

**Хранилище фото (`backend/app/services/storage.py`):** интерфейс `StorageProvider` (`put/get/delete/url`); реализации — `S3StorageProvider` (Timeweb/MinIO, D-06) и `MemoryStorageProvider` (тесты). **Два бакета, роутинг по префиксу ключа:** публичный (`items/`, `events/` — стабильный прямой URL, bucket-level public-read) и приватный (`avatars/`, `tryon/`, `tryon-src/`, `chat/` — только short-TTL presigned GET). Ключи — серверные opaque UUID (`storage_key()` → `{prefix}/{uuid4().hex}.{ext}`, имя файла клиента не доверяется). Presigned-хост может подменяться на гео-ведомый через `s3_presigned_host_override` (D-64, фаза 2; подменяется только netloc, подпись SigV4 не трогается).

**Foreign Edge (D-64, статус `LIVE 2026-07-17`):** GeoDNS (CoreDNS с geoip-view) + nginx L4 TCP-passthrough на KZ-VDS для VPN-юзеров РФ (тот же VDS, что egress-прокси D-05/D-37). TLS сквозной, KZ — транзит шифртекста, не трансграничная передача. PROXY protocol v2 сохраняет реальный IP клиента для rate-limit.

### 16.2 CI (`.github/workflows/ci.yml`)

Четыре независимых джоба (no shared package — каждая сторона своя):

| Джоб | Шаги | Инфра |
| --- | --- | --- |
| `backend` | `uv sync --locked` → ruff → mypy `app` → `alembic upgrade head` → `pytest -q` | сервисы `postgres:16-alpine` + `valkey:8-alpine`, отдельная `swap_test` БД |
| `mobile` | `npm ci` → lint → typecheck (Node 22) | — |
| `landing` | `pnpm install --frozen-lockfile` → `pnpm build` (= `vue-tsc --noEmit && vite build`) | ESLint для лендинга ещё не настроен (комментарий в файле) |
| `admin` | `npm ci` → `npm run build` (= vue-tsc + vite build) | D-49 CRM |

Триггеры: push в `main` + любой pull_request.

### 16.3 Процесс гейтов (HARD RULE #1/#2/#3, `CLAUDE.md`)

- **HARD RULE #1 — voltagent-biz approval gate.** Перед любой новой фичей / нетривиальной правкой — прогон профильного `voltagent-biz`-субагента (product-manager, business-analyst, legal-advisor, ux-researcher, license-engineer, и др. по таблице в `CLAUDE.md`). Кодим только после «approve». **Закрытие спринта — отдельный gate:** спринт не закрыт, пока **оба** — `tester` (функциональный sign-off) и `security-reviewer` (0 CRITICAL + 0 HIGH) — не выдали approve. Не нужен на багфиксах без смены поведения, рефакторинге без смены контракта, патч-апдейтах, опечатках.
- **HARD RULE #2 — engineering-skills.** Любой нетривиальный код пишется с профильным `engineering-skills:*` skill'ом (senior-backend / senior-frontend / tdd-guide / senior-security и т.д.).
- **HARD RULE #3 — impeccable plugin.** Любая работа с дизайном (новый экран, компонент, токены, motion, empty/error-states) проходит через плагин `impeccable`, для мобильной специфики + skill `mobile-design`.

### 16.4 Retention-воркер (`backend/app/workers/retention.py`, D-15/D-32/D-33)

ARQ-cron **раз в сутки в 03:00 UTC** (`backend/app/workers/worker.py`: `cron(run_retention, hour=3, minute=0)`). Каждый проход идемпотентен (повтор = 0 мутаций), батчами, окна — из `Settings` (без миграции). Цель — сделать опубликованную Политику конфиденциальности честной (ст.21 152-ФЗ). Проходы (`run_retention`):

| Проход | Порог (config.py) | Что делает |
| --- | --- | --- |
| `purge_item_photos` | `photo_purge_days=7`, batch `photo_purge_batch_size=200` | удаляет S3-объекты через 7 дней после терминала вещи (HANDED_OVER/REJECTED) → `Item.photos=[]`. **Исключение:** пока по сделке вещи открыт нерешённый пост-спор (D-59) — фото не пуржатся (улики) |
| `purge_precise_geo` | тот же 7-дневный clock (`photo_purge_days`) | обнуляет `lat/lon` + `geo_pinned` истинной точки передачи после терминала (B-55/D-43) |
| `purge_chats` | `chat_purge_days=90`, batch `retention_batch_size=500` | удаляет `ChatMessage` через 90 дней после терминала сделки; anchor = `COALESCE(receiver_confirmed_at, cancelled_at, disputed_at)` — тройной coalesce закрывает дыру dispute-в-пользу-giver (B-65) |
| `pseudonymize_phones` | `phone_pseudonymize_days=30`, `phone_hash_ttl_days=365` | через 30 дней после удаления аккаунта → `phone=pseudo:{HMAC-SHA256}` + обнуление `name/avatar/city/district/lat/lon`; через 12 мес → `phone=purged:{id}`; дропает device-токены удалённых |
| `cleanup_swipe_lefts` | `swipe_left_retention_days=7` | физически чистит старые left-свайпы |
| `purge_session_analytics` | `analytics_session_retention_days=365` | удаляет строки `analytics_events` **с** session-псевдонимом старше 12 мес (D-60); чисто агрегатные (`session_id IS NULL`) — вечные by design |

Смежные cron-джобы (`worker.py`): `run_deal_timeouts` (T1c/T6 + reminder; T5 снят D-141), `recompute_feed_scores`, `run_event_sweep` — каждые 5 минут; `heal_feed_counters_cron` в 03:15, `offer_handoff_cron` в 03:30, `sweep_stuck_pending` в :00/:30. (ARQ `functions` образа — `moderate_item`, `remoderate_item`.)

### 16.5 Аналитика-воронка (D-34/D-60)

**Модель (`backend/app/models/analytics_event.py`):** таблица `analytics_events` — **анонимна**: нет raw `user_id`, `session_id` = `sha256(token)[:16]` (не сам токен, ротируется с ~30-мин access-токеном), **нет FK** (события переживают удаление юзера), `props` (JSONB) без ПД-ключей. First-party RF, без зарубежного analytics-SaaS.

**Guard (`backend/app/services/analytics.py`):** `emit()` вставляет строку в транзакцию вызывающего (событие коммитится только если бизнес-действие закоммитилось) и **бросает `ValueError`, если в `props` есть ПД-ключ**. Блок-лист двухэшелонный: точные ключи (`phone/name/lat/lon/avatar_url/text/email/district/user_id`) + подстроки (`phone/email/lat/lon/geo/district/url/photo/image/avatar/token/device/address/name`); исключения — `geo_pd`, `platform`.

**Серверные события (реально эмитятся в коде, `services/api/workers`):** `sms_sent`, `sms_verified`, `feed_loaded`, `swipe_right`, `item_uploaded`, `item_resubmitted`, `item_moderated:{active|rejected|needs_review}`, `item_reported_recheck:{outcome}`, `deal_requested`, `deal_accepted`, `giver_confirmed`, `deal_completed`, `deal_declined`, `deal_cancelled`, `deal_disputed`, `deal_condition_ok`, `deal_condition_mismatch`, `tryon_started/succeeded/failed`, `tryon_consent_granted`, `event_seen`, `charity_handoff`, `post_dispute_opened`, `post_dispute_resolved`, `account_reactivated`, `wardrobe_item_added` (D-115: props `source` = camera | gallery_single | batch, `group_key`, `kind`), `wardrobe_bg_failed` (D-115: провал вырезки фона — единственный измеримый признак качества исходника; источник на строке вещи не хранится, поэтому линия читается по тренду, а не поимённо).

**Клиентский канал (`backend/app/api/analytics.py`, D-60):** `POST /analytics/batch` (JWT + Valkey rate-limit **60/час**, батч ≤50). Структурная невалидность → 422 на батч; бизнес-невалидность одного события (тип не в allowlist / незнакомый screen/target / `schema_v` / ПД-ключ) → тихий дроп события + 204 (старый APK не роняет батч). Идемпотентность — `client_event_id` + Valkey `SET NX EX 48h`. `session_id` считает сервер (`session_hash`); `item_id/deal_id` от клиента не принимаются. Allowlist клиентских типов: `client:session_end/screen_view/feed_opened/deck_exhausted/kids_mode_toggled/tap/tryon_viewed/undo`. Значения `target` у `client:tap` тоже в allowlist (`CLIENT_TAP_TARGETS`): `upload_start`, `filter_open`, `event_banner`, `chat_open`, `tryon_open`, `look_tryon_open`, `profile_open`, `kids_layer_open`, `look_build_from_item`, `wardrobe_add_open`, `wardrobe_add_photo`, `wardrobe_drawer_open`. **Новое значение обязано попасть в этот список на бэке**, иначе событие тихо дропается и результат неотличим от «фичу не трогали» — на этом уже потеряли неделю событий по слою Kids.

**5 воронок ликвидности (D-34):** (1) sms_sent→verified; (2) feed_loaded→swipe_right(favorite); (3) deal_requested→accepted; (4) giver_confirmed→completed; (5) item_uploaded→active/rejected/needs_review. **72ч-когорта ликвидности** считается SQL (`liquidity_cohort_sql` в `services/analytics.py`) поверх прод-таблиц (`users.city` + `Item.activated_at` / `Item.terminal_at` + `status='HANDED_OVER'`), не из потока событий.

### 16.6 Roadmap (`SPRINTS.md`)

Sprint 1–8 = MVP (все 🟢 closed, оба обязательных sign-off'а `tester`+`security-reviewer`); Sprint 9–11 = post-MVP (S9/S10 — не формальные exit-гейты; S11 закрыт по HARD RULE #1, оба sign-off'а); Sprint 12 = spec, код on hold.

| # | Спринт | Статус |
| --- | --- | --- |
| 1 | Foundation: repos, auth (SMS), points-журнал, CI | 🟢 closed (2026-06-26) |
| 2 | Items + moderation stub + S3 + feed scaffold | 🟢 closed (2026-06-26) |
| 3 | Swipe → Interest → HOLD (state machine) | 🟢 closed (2026-06-26) |
| 4 | 🔁 Favorites + Request/Accept-gate → Deal (пивот D-18) | 🟢 closed (2026-06-27) |
| 5 | 🔁 Двухфазный confirm + спор (DISPUTED) + рейтинги + чат | 🟢 closed (2026-06-27) |
| 6 | 🔁 Deal-timeout воркеры (6ч/72ч×2) + cancellation + cascade | 🟢 closed |
| 7 | Реальная нейромодерация + 4 юр-документа + consent (push нет) | 🟢 closed (legal-heavy start-gate) |
| 8 | Analytics + seed + EAS/OTA + retention-воркеры + push (финал) | 🟢 closed — MVP feature-complete |
| 9 | Delight-слой (haptics, дека-физика, сигнатурные моменты) + публичный профиль (#41) | post-MVP, зелёное (2026-07-07) |
| 10 | Офлайн-анонсы (Event, D-49) + Admin CRM (D-50) | post-MVP, закрыт; CRM-фронт построен (Login/Events/Moderation/Deals/Reports/Analytics — см. §12) |
| 11 | Алгоритм ленты (feed-ranking, 4 слоя) — замена хронологии | 🟢 closed (оба sign-off'а, 2026-07-13) |
| 12 | ⚪ Гардероб (комбинирование образов + self-host bg-removal) | **spec, код НЕ начат** — блокируют 6 owner-вопросов (D-66) |

> Пивот 2026-06-27 (D-18…D-22) переписал заднюю половину петли: свайп вправо = Избранное без холда, сделку инициирует получатель, HOLD ставится при accept, закрытие — двухфазное. Interest-модель полностью снесена в Sprint 4.

### 16.7 Реестр ключевых решений (`docs/DECISIONS.md`, D-01…D-66)

> Сжатый список: ID → суть в одну строку. `superseded`/`deferred`/`spec` помечены. **D-61 не существует** (пропуск в нумерации; при этом есть D-10a) — всего 66 записей D-01…D-66 минус D-61 плюс D-10a.

| ID | Суть |
| --- | --- |
| D-01 | Стартовый бонус = **9 баллов** (`config: signup_bonus_points=9`, SIGNUP_BONUS, ровно один раз на номер за жизнь) |
| D-02 | Цена = `round(base × condition_factor)`, min 1; base ×3-грид {3,6,9,12}; состояние NEW 1.6 / LIKE_NEW 1.35 / GOOD 1.15 / FAIR 0.8; **только гардероб**; состояние declared юзером, нейро — санитар (B-05) |
| D-03 | Гео-трекер обязателен; лента по району (district + 1 сосед), fallback — город |
| D-04 | Rate-limit на **запрос вещи** (`POST /items/{id}/request`), НЕ на свайп вправо (после D-18 свайп = избранное, zero-cost): **20/user/час + burst 10/5мин + 100/IP/час**; Valkey sliding-window, `enforce_request` в `backend/app/core/ratelimit.py` (имена config `swipe_rate_*` — устаревшее наследие) |
| D-05 | Нейромодерация за интерфейсом; зарубежные LLM разрешены на старте, legal-риск — за владельцем |
| D-06 | Хранилище фото = **Timeweb Cloud Storage** (S3, РФ); MinIO в dev |
| D-07 | Signed-integer журнал: SIGNUP_BONUS/RELEASE/CREDIT > 0, HOLD < 0; **DEBIT не в success-path**; `idempotency_key` |
| D-08 | Таймаут hold/interest 72ч — *амендирован D-20* (переехал на Deal) |
| D-09 | Правила баллов при отмене — *superseded by D-22* |
| D-10 | Push отложен **в самый конец** (Sprint 8); до того — in-app WS |
| D-10a | Push-праймер оставлен, прогревает Android `POST_NOTIFICATIONS`; доставка всё равно отложена |
| D-11 | SMS = **SigmaSMS**, РФ; config `sigma_primary_channel=otpcall` (голосовой OTP-звонок — робот диктует код — primary; `flashcall` — опция) + SMS fallback; dev = `DevSmsProvider` (код над инпутом); SLA: код 10мин, 3/phone/24ч, 5 попыток→30мин lockout, resend 60с |
| D-12 | Single-party confirm — *superseded by D-19* |
| D-13 | Рейтинг = `completed / deals-reaching-AGREED × 5.0`, floor 4.0 при <3; показ «X.X (N сделок)» |
| D-14 | Баллы — **не валюта** (непередаваемы/невыводимы/непокупаемы); 4 юр-документа + consent + age-18 + РКН ст.22 filing |
| D-15 | Retention: телефон 30д псевдоним + хэш 12мес; чат 90д; фото 7д; журнал 36мес |
| D-16 | Cloud EAS Build + self-host OTA (expo-open-ota/xavia-ota, RF); **Valkey/Redis-7, никогда Redis 8+ (SSPL)** |
| D-17 | Гео-fallback = выбор города из топ-30 РФ (server-authoritative) |
| D-18 | Свайп = Favorite (без холда); Request/Accept-gate, получатель инициирует; HOLD при accept |
| D-19 | Двухфазное подтверждение (giver «Я отдала» → receiver «Я забрала»); mint/burn развязаны |
| D-20 | Таймауты сделки: accept-окно 6ч + AGREED backstop 72ч + GIVER_CONFIRMED авто-зачёт 72ч |
| D-21 | DISPUTED + кнопка «проблема» → ручная модерация (в MVP); замораживает таймеры/HOLD |
| D-22 | Штраф-матрица: giver-cancel −0.1 / receiver −0.05 / backstop −0.05 / фрод **−1.0 + врем. бан**; zero-CREDIT на любой отмене |
| D-23 | Удаление вещи с живым Deal по статусу: REQUESTED→auto-decline, AGREED/GIVER_CONFIRMED→cascade+RELEASE, DISPUTED→**423** |
| D-24 | Модератор-роль = `User.is_moderator` (DB-флаг, не JWT; отзыв мгновенен) |
| D-25 | Чат сделки: 404 не-участнику, write в живых статусах / 422 в терминальных, immutable, persist-before-broadcast |
| D-26 | Контракты таймаут-воркеров: TOCTOU-recheck под `FOR UPDATE`, distinct release-ключи, reminder Valkey-NX (highest-passed) |
| D-27 | Confidence-routing + `NEEDS_REVIEW` + ручная очередь модерации (порог `moderation_confidence_threshold=0.80`) |
| D-28 | Явный consent (ст.9): per-purpose booleans + doc-hash; *амендмент D-28a* — consent как **post-login** гейт (`POST /users/me/consent`), телефон по ст.6 |
| D-29 | Alpha-провайдер модерации = **Gemini Flash-Lite** + trans-border чеклист (data-minimization, no-train, EXIF-strip); code-default `neuro_provider=stub` (kill-switch; `neuro_endpoint`/`neuro_model_id` указывают на Gemini) |
| D-30 | Push-события перемаплены на deal-машину; `PushProvider`/`NoopPushProvider`; payload = `{event_type, entity_id}` (no PD); RuStore + FCM data-only |
| D-31 | Left-swipe recovery: `GET /swipes/missed` (10/72ч), reclaim без balance-check; 3-й сегмент «Пропущенные» |
| D-32 | Retention-воркеры (ст.21) — **блокер закрытия S8**; anchors `terminal_at`/`cancelled_at`/`deleted_at` |
| D-33 | Account-deletion Path A: `DELETE /users/me`→`deleted_at`, 409 при живом Deal, 403 после; `UserConsent` FK → SET NULL |
| D-34 | Analytics анонимны (session-псевдоним, no-PD guard); L3 — trans-border allowlist инверсия (fail-closed) |
| D-35 | Аватар = обычные ПД (не биометрия ст.11), RF-резидент; bio ≤ 120 |
| D-36 | Gemini multi-photo (≤5 за 1 вызов) + дефект-ось (цену не двигает); try-on tryon-prep захвачен, вызов отложен |
| D-37 | Try-on (fashn.ai) **размор.** + Gemini оба включены на альфе; legal полностью за владельцем (risk-acceptance <1000 юзеров) |
| D-38 | Баллы-тормоз на **request** (422 `insufficient_points`), не только на accept; accept-backstop сохранён |
| D-39 | Accept-gate закрываемый (шторка не трап); push-less страховки: бейдж-счётчик + таймер 6ч + trust-строка |
| D-40 | Профиль контрагента в сделке — whitelist `CounterpartyProfile` (id/name/avatar/rating/deal_count), без bio/phone/гео |
| D-41 | +4 гардеробных типа (SPORTSWEAR/NIGHTWEAR/SWIMWEAR/FORMAL_ACCESSORIES); «быт» отложен |
| D-42 | Фильтры ленты по типу (category) + состоянию (condition), additive AND |
| D-43 | Точка передачи на карте + Airbnb-обфускация (HMAC-SHA256 per-item, 400м); карты = **Яндекс MapKit** (`react-native-yamap-plus`) |
| D-44 | Атомарные категории: **41 атом в 10 type-группах**; нейро судит группу; рекавери `CATEGORY_MISMATCH` |
| D-45 | Публичный профиль (#41) `GET /users/{id}/public` + opt-out `public_hidden`; whitelist, anti-enum |
| D-46 | Try-on consent — под единым входным trans-border-согласием, без отдельного point-of-use (override D-37) |
| D-47 | Сигнатурные моменты #37 «Тебя выбрали» / #13 «Вещь дома +N»; `deal:completed` self-describing (role+credit) |
| D-48 | Склонение имён (падежи) через `pytrovich` на бэке при сохранении; неоднозначные → именительный |
| D-49 | Анонсы офлайн-свопов — **admin-only** `Event` + `EventSeen` (server-side per-user seen); city-таргет |
| D-50 | Admin CRM `frontend-admin` (Vue 3) + вход по **shared-password** (`ADMIN_PASSWORD`, constant-time) |
| D-51 | Off-ramp благотворительности: `CHARITY_PENDING` (intent-only, без трансфера), воркер `offer_handoff` |
| D-52 | Размер вещи (declared + фильтр); `SizeScale` {APPAREL/SHOE/KIDS_HEIGHT/KIDS_SHOE}; опционален, цену не двигает |
| D-53 | Нейромодерация «сопоставлять, не угадывать» Фаза 1 (направленный вердикт, ось M0, атомарный пост-чек); Sonnet-5 остаётся |
| D-54 | Подтверждение состояния получателем при «Я забрала» (`condition_ok`); mismatch → штраф 0.15, сеттлмент не меняется |
| D-55 | Монетизация примерок: пакеты через ЮKassa + Telegram-бот — *spec-approved*, код не стартовал (нужны owner-креды) |
| D-56 | Нижнее бельё + носки **запрещены** к передаче (купальники/пижамы/халаты/колготки — ок) |
| D-57 | Try-on: запрет для детского + **lifetime-лимит бесплатных примерок** (`tryon_free_lifetime=10`, БД-счётчик) |
| D-58 | SWAP Kids — детская лента как **режим** (не фильтр/не таб); детское исключено из общей ленты по умолчанию |
| D-59 | Пост-спор для авто-закрытых (T6) сделок; `FRAUD_CONFIRMED` → **первый DEBIT в проде** (floor at zero) + RELEASE получателю |
| D-60 | Энричмент аналитики (серверные + клиентский канал) + раздел «Аналитика» в CRM (рукописный SVG, без chart-зависимости) |
| D-62 | Боевая ревизия 4 юр-доков + реквизиты оператора (**ИП Хабирова Р.Р.**, ОГРНИП 322169000159273); NO-GO→GO |
| D-63 | Блокировка + жалоба на пользователя (`user_blocks`/`user_reports`) + владелица на свайп-карточке (Play UGC-compliance) |
| D-64 | Foreign Edge: GeoDNS + KZ-релей для VPN-юзеров РФ — **LIVE 2026-07-17** |
| D-65 | Telegram-бот: уведомления (фаза 1) + платежи на лендинге (фаза 2); **кодинг фазы 1 on hold** по owner'у |
| D-66 | Гардероб: комбинирование образов + self-host bg-removal (`rembg`+`isnet`, 0₽/0 trans-border) — **построен и выкачен под флагом** (`wardrobe_enabled` / `EXPO_PUBLIC_WARDROBE_ENABLED`); пометка «код on hold» устарела |
| D-114 | Редактирование вещи из «Моих вещей»: `ACTIVE` в allow-list `resubmit`; ре-модерация на каждое сохранение, но её цена зависит от правки (фото и категория не тронуты → только дешёвый текст-скрин, вещь возвращается в ленту за секунды); дешёвый проход возможен ТОЛЬКО из ленты, иначе отказ за фото снимался бы правкой слова; бюджет `resubmit_count` на правку живой вещи не тратится; кебаб «•••» → меню {Редактировать, Убрать вещь}. Заодно закрыта утечка фото-сирот в S3 (замена кадров не удаляла старые ключи НИКОГДА) |
| D-115 | Камера в гардеробе — системная (один кадр за вызов), вариант «А». Серия на `expo-camera` (один тап на вещь) осознанно в бэклоге: новая зависимость + нативная сборка, по OTA не долетает. Заодно: различимый отказ в разрешении с выходом в настройки (в проекте не было нигде), поворот кадра в гардеробе, первая аналитика на добавление вещи |

### 16.8 Ключевые числовые пороги системы (`config.py`)

| Параметр (config) | Значение | Решение |
| --- | --- | --- |
| стартовый бонус (`signup_bonus_points`) | 9 | D-01 |
| порог уверенности модерации (`moderation_confidence_threshold`) | 0.80 | D-27 |
| accept-окно REQUESTED (`deal_request_timeout_hours`) | 6 | D-20 |
| AGREED backstop / GIVER_CONFIRMED авто-зачёт | `deal_agreed_timeout_hours=72` / `deal_giver_confirmed_timeout_hours=72` | D-20 |
| окно пост-спора (`post_dispute_window_hours`) | 72 | D-59 |
| запрос вещи `POST /items/{id}/request` (НЕ свайп) | 20/user/час, burst 10/5мин, 100/IP/час | D-04 |
| лимит загрузок (`items_max_uploads_per_day`) | 30 | B-53 |
| бесплатные примерки lifetime (`tryon_free_lifetime`) | 10 | D-57 |
| left-swipe recovery (`swipe_missed_max`/`swipe_missed_window_hours`) | 10 вещей / 72ч | D-31 |
| retention-окна | фото 7д, чат 90д, телефон 30д/хэш 365д, analytics-session 365д | D-15/D-32/D-60 |

### 16.9 Метрики MVP

- **Главная метрика — % вещей, нашедших нового хозяина за 72 часа (ликвидность).** Считается SQL-когортой `liquidity_cohort_sql` (`services/analytics.py`) поверх прод-таблиц (`users.city` + `Item.activated_at` / `Item.terminal_at` + `status='HANDED_OVER'`), сегмент по городу и дню активации. Авто-закрытия T6 засчитываются в ликвидность структурно (метрика читает `HANDED_OVER/terminal_at`, D-60).
- **5 воронок** (см. 16.5). Пороги 72ч-ликвидности в CRM (D-60): ≥60% зелёный / 40–60% жёлтый / <40% красный.
- **DAU** = `COUNT(DISTINCT user_id)` по операционным таблицам (favorites/swipe_lefts/items/chat/deals), НЕ по `session_id` (тот ротируется с токеном) — D-60. Day-бакеты CRM — Europe/Moscow; UTC-бакет когорты ликвидности не тронут.
- **Тюнинг-мониторы:** еженедельный swipe/hold-release ratio для rate-limit (D-04); доля condition-mismatch при передаче (D-54); >30% удовлетворённых пост-споров = красный флаг (D-59); D-49 — `liquidity_72h` в когорте `event_seen` vs контроль.
- Стартовые числа D-01/D-02/D-04 — пере-валидация по телеметрии после первых ~1k юзеров.

### 16.10 Открытые параметры (`docs/DECISIONS.md` § «Остаётся открытым»)

- **SMS-шлюз (D-11)** — провайдер выбран (SigmaSMS), но на HOLD до выяснения стоимости подключения; пока `DevSmsProvider` (код над инпутом).
- **Legal по зарубежному AI (D-05/D-37)** — полностью за владельцем; owner-actions для try-on: R-08 DPA с fashn.ai (+ Google CDPA), R-09 РКН ст.22-amendment до ~1000 юзеров, re-acceptance body-photo trans-border. Альфа стартует с принятым риском.
- **Точные тексты юр-документов** — за владельцем/юристом; формулировки «баллы — не валюта» (D-14) обязательны при появлении реальных пользователей. `CONSENT_VERSION` остаётся 1.0 (прода нет, D-62).
- **«Быт» (household) как тип вещей (D-41)** — отложен (ломает ликвидность/модерацию); добавление = амендмент D-02 через product-manager gate.
- **Монетизация примерок (D-55)** — код не стартует без owner-инпутов: ЮKassa `SHOP_ID`/`SECRET_KEY` + «Чеки», `TG_BOT_TOKEN`, подтверждение прайса 29/179/449/690 ₽ и грантов 10+5; оферта `/oferta`, правка tos.md §3.4.
- **Гардероб (D-66)** — 6 owner-вопросов блокируют код; **Telegram-бот фаза 1 (D-65)** — кодинг on hold по решению владельца.
- **Owner-action checklist перед публичным запуском (S8, не код-блокеры):** заполнить реквизиты оператора в 4 доках, РКН ст.22-filing, EAS keystore + out-of-band backup, RF-OTA-деплой + code-signing, RuStore/Firebase creds, подписанный APK на лендинге, prod-secrets (`NEURO_API_KEY`, `PHONE_HASH_SALT`, `ITEM_GEO_SECRET`), seed 50–100 вещей + 20–30 тестеров, завести `support@swapswap.ru`.

Файлы-источники секции: `docker-compose.yml`, `backend/Dockerfile`, `.github/workflows/ci.yml`, `backend/app/workers/retention.py`, `backend/app/workers/worker.py`, `backend/app/services/storage.py`, `backend/app/services/analytics.py`, `backend/app/models/analytics_event.py`, `backend/app/api/analytics.py`, `backend/app/core/config.py`, `SPRINTS.md`, `docs/DECISIONS.md`, `CLAUDE.md`.
