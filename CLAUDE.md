# SWAP — Architecture Spec

> Platform: мобильное приложение для **отдачи ненужных вещей даром** через **свайп-ленту** (механика Tinder) + **экономику баллов**, которая заставляет участников не только брать, но и отдавать.
> Состав продукта: мобильное приложение (Android → iOS) + рекламный лендинг (раздача APK).
> Гео MVP: Москва, Санкт-Петербург, Казань (гиперлокально, поэтапно по районам). Аудитория: преимущественно женская, расхламление гардероба и быта.
> Главная метрика MVP: **% вещей, нашедших нового хозяина за 72 часа** (ликвидность).
> **Позиционирование с 2026-09-28: Shop-first.** Наружу SWAP подаётся как приложение для выбора одежды свайпом (SWAP Shop → Kids → Даром); отдача даром и баллы идут вторым планом. Тексты, реклама, сторы, цель кампаний: [docs/positioning.md](docs/positioning.md), при расхождении он главнее первой строки этой шапки. Архитектура и экономика баллов ниже не меняются.
> ТЗ-источник: [SWAP_project_spec.md](SWAP_project_spec.md) · Прогресс: [SPRINTS.md](SPRINTS.md) · Решения: [docs/DECISIONS.md](docs/DECISIONS.md) · Техдолг: [docs/TECHDEBT.md](docs/TECHDEBT.md) · Build map: [docs/architecture/](docs/architecture/) · Дизайн-система: [DESIGN.md](DESIGN.md)

---

## ⚠️ HARD RULE #1 — voltagent-biz approval gate

**Перед любой новой фичей или нетривиальной правкой обязателен прогон через профильного `voltagent-biz`-субагента.** Это не рекомендация, это процесс.

**Когда обязательно вызывать субагент перед началом работы:**

| Тип изменения                                                              | Профильный агент(ы)                                                                   |
| -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Новая фича / эпик / экран / эндпоинт                                       | `voltagent-biz:product-manager` (PRD-фит) + `voltagent-biz:business-analyst` (FR)     |
| **Изменение экономики баллов** (бонус, hold/release/debit/credit, прайс)   | `voltagent-biz:product-manager` + `voltagent-biz:business-analyst` (это ядро продукта) |
| Изменение данных пользователя, ПД, SMS-верификация, ToS, модель дарения    | `voltagent-biz:legal-advisor` (152-ФЗ, хранение в РФ, ст. 572 ГК — дарение)            |
| Нейромодерация: выбор модели/сервиса, пороги уверенности, ручная модерация | `voltagent-biz:product-manager` + `voltagent-biz:license-engineer`                     |
| UX-флоу: онбординг, лента свайпов, загрузка вещи, выбор получателя, чат     | `voltagent-biz:ux-researcher` (journey + female-persona-fit)                           |
| **Новый компонент UI / экран / отступление от design system**             | **`impeccable` plugin (HARD RULE #3)** + `voltagent-biz:ux-researcher`                 |
| Новая OSS-зависимость, новый SaaS-провайдер (Expo/EAS, FCM, S3, neuro)     | `voltagent-biz:license-engineer` (license + 152-ФЗ, trans-border)                      |
| Изменение онбординга / retention / liquidity-метрик                        | `voltagent-biz:customer-success-manager`                                               |
| Изменение маркетинговых формулировок / лендинга / SEO-структуры            | `voltagent-biz:content-marketer`                                                       |
| Изменение спринт-плана / релиз-окна / hiring                               | `voltagent-biz:project-manager` + `voltagent-biz:scrum-master`                         |
| Новые help-articles / FAQ / правила сообщества / banned words              | `voltagent-biz:technical-writer`                                                       |
| **Закрытие спринта** (любой Sprint N → Sprint N+1)                         | **`tester` (mandatory sign-off)** + **`security-reviewer` (mandatory sign-off)**       |

**Формат запроса.** Перед стартом работы в новой ветке / новом таске — сначала Agent-вызов профильного субагента с описанием изменения и ссылками на затрагиваемые файлы. Получаем «approve» или «revise» с конкретными правками. Только после approve начинаем кодить.

**Закрытие спринта — отдельный gate.** Спринт **не считается закрытым**, пока **оба** агента не выдали approve:

- **`tester`** (см. `.claude/agents/tester.md`) — функциональный sign-off «sprint can be closed». Минимум: все E2E-тесты Sprint N зелёные + смоки ключевых флоу (свайп → заявка → выбор → передача → начисление баллов) + регрешн-чек прошлых спринтов. Обязательно использует skill `engineering-skills:senior-qa`.
- **`security-reviewer`** (см. `.claude/agents/security-reviewer.md`) — security sign-off «security approve». Запускается параллельно с tester'ом, проверяет STRIDE/OWASP/auth/crypto/secrets/rate-limit на sprint diff'е. 0 CRITICAL + 0 HIGH findings. Обязательно использует skill `engineering-skills:senior-security`.

Без подписей **обоих** — Sprint остаётся открытым, в SPRINTS.md статус не обновляется. Tester в финале своего прогона ОБЯЗАН пингануть security-reviewer'а и дождаться verdict'а; если revise — финальный tester verdict автоматически BLOCK с включением security findings.

**Когда НЕ нужно вызывать.** Багфикс без поведенческих изменений; рефакторинг без смены контракта; обновление зависимости патч-версии; правка опечаток; форматирование.

**Если сомневаешься — вызывай.** Отказ субагента дешевле, чем переделка фичи после ревью.

---

## ⚠️ HARD RULE #2 — engineering-skills при написании кода

**Любой нетривиальный код пишется с привлечением профильного `engineering-skills:*` skill'а.** Это технический пласт глубины (не заменяет HARD RULE #1, не gate, но обязателен при написании/ревью кода соответствующего слоя).

| Слой / задача                                            | Skill                                                              |
| -------------------------------------------------------- | ----------------------------------------------------------------- |
| Backend (FastAPI, SQLAlchemy, async, очереди, WS)       | `engineering-skills:senior-backend`                                |
| Mobile / Vue-лендинг (RN+Expo, Vue 3)                   | `engineering-skills:senior-frontend` + skill `mobile-design`       |
| Архитектура, выбор БД, ADR, масштабирование              | `engineering-skills:senior-architect`                              |
| Тесты (unit / integration / E2E)                        | `engineering-skills:senior-qa` или `engineering-skills:tdd-guide`  |
| Code review перед merge                                  | `engineering-skills:code-reviewer` + `:adversarial-reviewer`       |
| Security review, threat model, auth/crypto/secrets       | `engineering-skills:senior-security` / `:senior-secops`            |
| Нейромодуль (CV-классификация вещи по фото)              | `engineering-skills:senior-computer-vision` / `:senior-ml-engineer`|
| Промпт-инжиниринг для нейромодерации (если LLM-vision)   | `engineering-skills:senior-prompt-engineer`                        |
| DevOps / CI / Docker / деплой / EAS Build                | `engineering-skills:senior-devops`                                 |
| Данные / аналитика ликвидности / метрики воронки         | `engineering-skills:senior-data-engineer` / `:senior-data-scientist`|

Маппинг скиллов на спринты: [docs/engineering-skills/](docs/engineering-skills/README.md).

---

## ⚠️ HARD RULE #3 — impeccable plugin при работе с дизайном

**Любая работа с дизайном — новый экран, компонент, лендинг-секция, визуальная иерархия, токены, цвет, типографика, motion, empty/error-states — проходит через плагин `impeccable`** (skill `impeccable:impeccable`).

- Дизайн/редизайн/критика/полировка UI мобильного приложения и лендинга — **сначала `impeccable`**, потом код.
- Для мобильной специфики (touch-таргеты, жесты свайпа, платформенные конвенции iOS/Android, перформанс списков) `impeccable` дополняется skill'ом `mobile-design`.
- Свайп-карточка, лента, экран выбора получателя, чат сделки, профиль с балансом — это ключевые UX-узлы; их визуал и микро-взаимодействия (drag, undo, haptics) обязательно прорабатываются через `impeccable`.
- Отступление от design system без прогона через `impeccable` — запрещено (см. HARD RULE #1, строка «Новый компонент UI»).

---

## ⚠️ HARD RULE #4 — прогон проверок перед OTA и правкой бэка

**Любой `eas update` (OTA) и любая правка бэкенда едут только после зелёного `./scripts/preflight.sh`.**
Единственное исключение — правки, где меняется только текст и нет изменений логики (копия, тексты
писем, markdown юр-доков): для них прогон не обязателен, но об этом надо сказать явно, а не молча
пропустить.

Почему это правило, а не рекомендация: OTA прилетает пользователям без ревью, магазина и раскатки
по процентам — сломанный JS доезжает до всех за два холодных старта, и откат идёт тем же каналом.
На бэке цена ошибки выше: там деньги (D-55) и append-only журнал, где неверная транзакция не
отменяется задним числом.

```bash
./scripts/preflight.sh            # бэк + мобилка + лендинг + админка (~4 мин)
./scripts/preflight.sh --backend  # правка бэка
./scripts/preflight.sh --ota      # ПЕРЕД публикацией OTA: собирает бандл и смотрит, что внутри
```

`--ota` — не формальность: он экспортирует JS ровно как `eas update` (с `--clear`, инцидент
2026-07-30) и проверяет, что в бандле стоят прод-URL, нет dev-токена, а в iOS-бандле **нет кассы**
(Apple 3.1.1). Скрипт ничего не чинит и не публикует. Запускает его **владелец**, не агент.

Сопутствующее: `scripts/check_prices.py` — цены в `config.py` = цены в оферте, и на лендинге нет
хардкода. Расхождение = либо мы врём в потребительском договоре, либо берём не те деньги.

**Перед публикацией OTA — ЧИТАТЬ [docs/operations/releasing.md](docs/operations/releasing.md), а не
вспоминать по памяти.** Там процедура целиком: подмена `.env` на прод-набор (иначе в бандл впекутся
`localhost:8000` и dev-токен), обязательный `--clear-cache` (Metro отдаёт закэшированный бандл от
ЧУЖОГО окружения — инцидент 2026-07-30, iOS уехал с localhost), таблица проверки содержимого
бандла и карта каналов.

Почему именно «читать»: тут уже дважды ошибались по памяти. 2026-08-01 в доке пришлось исправлять
утверждение, что Android-APK сидит на канале `preview` и прод-OTA до него не долетает (неверно:
профиль переопределяет канал, одна публикация покрывает всех). 2026-08-20 та же ошибка всплыла
снова — из агентской памяти. Дока — источник правды, память и комментарии устаревают молча.

---

## ⚠️ HARD RULE #5 — еженедельный прогон tester + security-reviewer

**Раз в неделю — полный прогон `tester` и `security-reviewer` по всему коду, без повода.** Не при
закрытии спринта (это отдельный гейт в HARD RULE #1), а по календарю.

Почему это правило, а не «когда вспомним»: 2026-08-19 такой прогон делался впервые с **13 июля**.
За этот месяц в main приехало **629 файлов / +90 616 строк** без единой подписи — касса D-55,
гардероб, примерка, самовывоз, tg-бот, passkeys, admin CRM. Нашлось 8 HIGH, из них живые на проде:
код SMS переживал неудачную отправку (перебор аккаунта), IDOR утекал фото снятых чужих вещей,
`/health/deep` был открыт всем и жёг платный вызов Anthropic, гео-обфускация сжималась
триангуляцией с 400 до 76 метров. Ни одну из них не поймали ни 928 зелёных тестов, ни ruff, ни
mypy, ни CI — потому что искать их было некому.

Стоимость прогона — часы машинного времени. Стоимость месяца без него — восемь HIGH на живых
пользователях.

Практика, подтверждённая тем же прогоном:

- **Линии запускать параллельно и по разным участкам** (auth / деньги / данные и ПД / новая
  поверхность). Три находки нашли РАЗНЫЕ агенты независимо друг от друга — пересечение независимых
  линий оказалось сильным сигналом, что находка настоящая.
- **Каждую находку перепроверять руками** перед тем, как чинить. Часть отчётов содержит правдоподобные
  ошибки; ложное срабатывание дороже пропуска, потому что съедает доверие ко всему отчёту.
- **Отдельной линией — «что сломается на проде у живых юзеров»**: зелёные тесты про это не говорят
  ничего. Именно она поймала, что новый стартовый гард уронил бы контейнер, и что моя же правка
  утащила валидатор кассы за `raise`.
- Результат — в `docs/security-review-<дата>.md` + решения в `docs/DECISIONS.md`.

---

## Технологический стек

| Слой | Технология | Почему |
|------|-----------|--------|
| Backend | Python 3.12 + FastAPI (async) | Быстрый async, отличный DX, нативный для CV/ML-интеграций |
| ORM / БД | SQLAlchemy 2.0 (async) + asyncpg + PostgreSQL 16 | Type-safe, async, зрелая экосистема |
| Миграции | Alembic | Версионирование схемы, единый источник правды |
| Mobile | React Native + Expo (SDK latest) | Один кодбейс Android→iOS, OTA-обновления вне сторов |
| Сборка APK | EAS Build | APK для раздачи с лендинга без сторов на этапе гипотезы |
| OTA | Expo Updates | Обновление JS-логики вне Google Play (важно для РФ) |
| Лендинг | Vue 3 SPA + Vite | Лёгкий маркетинговый сайт, раздача APK |
| Хранилище фото | **Timeweb Cloud Storage** (S3-совместимое, РФ-резидент); minio в dev (D-06) | РФ-резидент, ко-локация с compute |
| Гео | Гео-трекер устройства (обязателен) → лента/раздача по району (D-03) | Без геолокации лента по району не строится |
| Фоновые задачи | ARQ + Valkey | Нейромодерация, пуши, истечение заявок/холдов |
| Realtime | WebSocket (FastAPI) | Новые заявки, выбор получателя, чат сделки |
| Кэш / брокер | **Valkey 8 (BSD-3)** — НЕ Redis 8+ (SSPL) (D-16) | Брокер задач + rate-limit свайпов + ephemeral typing |
| Нейромодуль | Внешний CV/LLM за `ModerationProvider`-интерфейсом; **зарубежные LLM разрешены на старте, legal — за владельцем** (D-05); EXIF-strip до вызова | Проверка категории и состояния вещи по фото (§6 ТЗ) |
| Auth | JWT, вход по телефону + SMS-код. **SMS на HOLD (D-11): dev — код над инпутом (`DevSmsProvider`)**; реальный RF-шлюз позже | Без паролей; стартовый бонус баллов при первой верификации |
| Пуши | **Отложены в самый конец (Sprint 8, D-10)**; до того realtime через WS. Потом: RuStore primary + FCM data-only | Заявки/выбор/чат; в альфе хватает in-app WS |
| Валидация | Pydantic v2 (backend) / zod (mobile + landing) | Backend — источник правды контракта |
| Деплой | Docker Compose на Timeweb Cloud (РФ); compute + storage у одного провайдера | 152-ФЗ, no trans-border |

**No monorepo shared package.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` — независимые проекты, каждый со своим менеджером зависимостей и Dockerfile (где применимо). Общение только по HTTP + WebSocket, без compile-time шаринга типов. Контракт API дублируется вручную (Pydantic на бэке = источник правды, TS-типы на мобиле/лендинге/админке зеркалят его). **`frontend-admin/`** — внутренняя Vue-3 CRM (D-49/D-50): публикация офлайн-эвентов + модерация вещей/сделок; вход по shared-password (`ADMIN_PASSWORD`), все `/admin/*` за `ModeratorUser`.

**Дистрибуция:** APK с лендинга на этапе проверки гипотезы. После валидации — RuStore / Google Play / App Store.

---

## Требования РФ (проверять актуальность перед стартом — gate: `legal-advisor`)

1. **152-ФЗ:** ПД граждан РФ хранятся на серверах в РФ. Всё облако — российское, no trans-border.
2. **Обновления вне сторов:** OTA для JS (Expo Updates) + in-app баннер «доступна новая версия APK» для нативных обновлений.
3. **Keystore для подписи APK** генерируется и сохраняется заранее (через EAS credentials) — без него невозможно обновлять приложение и выйти в Play Store позже. **Хранить как секрет, не в git.**
4. **Пуши:** отложены в самый конец (Sprint 8, D-10) — до этого уведомления ядра идут через in-app WebSocket. Когда дойдём: RuStore Push SDK (primary, RF-резидент) + FCM data-only fallback (payload без ПД). APNs для iOS в будущем.
5. **Модель дарения** (ст. 572 ГК РФ): передача вещи даром между физлицами. Баллы — внутренняя метрика геймификации, **не средство платежа и не денежный эквивалент** (формулировка для ToS — gate: `legal-advisor`).

---

## Структура директорий

```
swapswap/
├── docker-compose.yml                   # prod: postgres, valkey, backend, worker, landing
├── docker-compose.dev.yml               # dev infra: postgres, valkey, minio (S3-эмуляция)
├── .env.example                         # общие инфра-переменные (DB, Valkey, S3 creds)
├── .github/
│   └── workflows/
│       └── ci.yml                       # matrix: backend (ruff+mypy+pytest) | mobile (lint+tsc) | landing (lint+build)
│
├── backend/                             # ============== FastAPI ==============
│   ├── pyproject.toml                   # deps (uv/poetry), scripts (dev, lint, test, migrate)
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/                    # миграции
│   ├── Dockerfile                       # multi-stage: deps → runtime (python:3.12-slim)
│   ├── .dockerignore
│   ├── .env.example                     # DATABASE_URL, REDIS_URL, JWT_SECRET, SMS_*, S3_*, NEURO_*
│   ├── app/
│   │   ├── main.py                      # FastAPI app, CORS, middleware, routers, WS mount, lifespan
│   │   ├── core/
│   │   │   ├── config.py                # pydantic-settings, все env-переменные
│   │   │   ├── security.py              # JWT sign/verify, current-user dependency
│   │   │   ├── db.py                     # async engine, session factory, get_session dep
│   │   │   ├── redis.py                  # valkey pool (rate-limit, broker, ephemeral; redis-py client)
│   │   │   └── ratelimit.py              # swipe rate-limit (антибот, §5.3.4)
│   │   ├── models/                      # SQLAlchemy 2.0 declarative
│   │   │   ├── base.py                   # Base, mixins (id, created_at)
│   │   │   ├── user.py                   # User
│   │   │   ├── category.py               # Category (base_price_points)
│   │   │   ├── item.py                   # Item (статусная машина)
│   │   │   ├── interest.py               # Interest (заявка «хочу»)
│   │   │   ├── deal.py                   # Deal (сделка)
│   │   │   ├── points_transaction.py     # PointsTransaction (журнал — единственный источник баланса)
│   │   │   └── chat_message.py           # ChatMessage
│   │   ├── schemas/                     # Pydantic v2 (request/response, источник правды контракта)
│   │   │   ├── auth.py
│   │   │   ├── item.py
│   │   │   ├── interest.py
│   │   │   ├── deal.py
│   │   │   ├── points.py
│   │   │   └── user.py
│   │   ├── api/                         # роутеры (тонкие, логика — в services)
│   │   │   ├── deps.py                   # общие dependency (current_user, pagination)
│   │   │   ├── auth.py                   # POST /auth/request-code, /auth/verify
│   │   │   ├── categories.py             # GET /categories
│   │   │   ├── items.py                  # POST /items, GET /items/feed, /items/{id}, /items/{id}/interests
│   │   │   ├── swipes.py                 # POST /swipes/right (hold+rate-limit), /swipes/left
│   │   │   ├── interests.py              # POST /interests/{id}/choose
│   │   │   ├── deals.py                  # GET /deals, POST /deals/{id}/confirm
│   │   │   ├── points.py                 # GET /points/balance, /points/transactions
│   │   │   ├── users.py                  # GET /users/me
│   │   │   └── ws.py                     # WS /ws (заявки, выбор, чат)
│   │   ├── services/                    # бизнес-логика
│   │   │   ├── points_service.py         # баланс = Σ транзакций; hold/release/credit (атомарно, advisory-lock; D-07: DEBIT не в success-path)
│   │   │   ├── feed_service.py           # лента: гео-фильтр + баллы + исключение свайпнутых
│   │   │   ├── interest_service.py       # заявки, гонка, защита от дабл-свайпа
│   │   │   ├── deal_service.py           # выбор получателя → сделка → подтверждение передачи
│   │   │   ├── moderation_service.py     # постановка задачи нейромодерации, обработка результата
│   │   │   ├── rating_service.py         # рейтинг надёжности (штрафы за no-show)
│   │   │   └── sms_service.py            # отправка/проверка SMS-кода
│   │   ├── workers/                     # ARQ tasks
│   │   │   ├── worker.py                 # ARQ WorkerSettings
│   │   │   ├── moderation.py             # async нейромодерация: pending → active/rejected
│   │   │   ├── push.py                   # FCM пуши
│   │   │   └── expiry.py                 # истечение заявок/холдов, авто-release
│   │   └── ws/
│   │       └── manager.py                # ConnectionManager: rooms user:{id}, deal:{id}
│   └── tests/
│       ├── conftest.py
│       ├── test_points_service.py        # КРИТИЧНО: инварианты баланса, hold/release/debit/credit
│       ├── test_swipes.py                # rate-limit, недостаток баллов
│       └── test_deal_flow.py             # выбор → передача → начисление/списание/рейтинг
│
├── mobile/                              # ============== React Native + Expo ==============
│   ├── package.json
│   ├── app.json                         # Expo config (name, slug, android.package, updates)
│   ├── eas.json                         # EAS Build профили (preview APK / production)
│   ├── tsconfig.json
│   ├── App.tsx
│   ├── src/
│   │   ├── navigation/                  # React Navigation (стек + табы)
│   │   │   ├── RootNavigator.tsx
│   │   │   └── TabNavigator.tsx          # Лента · Загрузить · Мои вещи · Заявки · Профиль
│   │   ├── screens/
│   │   │   ├── onboarding/OnboardingScreen.tsx
│   │   │   ├── auth/PhoneScreen.tsx        # вход по телефону
│   │   │   ├── auth/CodeScreen.tsx         # SMS-код + стартовый бонус
│   │   │   ├── feed/FeedScreen.tsx         # свайп-лента (главный экран)
│   │   │   ├── upload/UploadItemScreen.tsx # фото → нейромодерация → категория/цена → публикация
│   │   │   ├── items/MyItemsScreen.tsx
│   │   │   ├── items/ChooseReceiverScreen.tsx  # список заинтересованных (рейтинг/расстояние)
│   │   │   ├── interests/MyInterestsScreen.tsx
│   │   │   ├── deal/DealChatScreen.tsx     # сделка + чат + «отдал/забрал»
│   │   │   └── profile/ProfileScreen.tsx   # рейтинг, баланс, история транзакций
│   │   ├── components/
│   │   │   ├── feed/SwipeCard.tsx          # карточка вещи (drag, like/skip, haptics)
│   │   │   ├── feed/SwipeDeck.tsx          # стопка карточек
│   │   │   ├── points/PointsBadge.tsx      # индикатор баланса
│   │   │   ├── items/InterestRow.tsx       # мини-профиль заинтересованного
│   │   │   └── ui/                         # базовые UI-примитивы (через impeccable)
│   │   ├── api/
│   │   │   ├── client.ts                   # fetch-обёртка: baseURL, JWT, обработка ошибок
│   │   │   ├── auth.ts
│   │   │   ├── items.ts
│   │   │   ├── swipes.ts
│   │   │   ├── deals.ts
│   │   │   └── points.ts
│   │   ├── store/                          # zustand (auth, points, feed)
│   │   ├── ws/socket.ts                    # WebSocket клиент, авто-reconnect
│   │   ├── types/                          # TS-типы, зеркалят Pydantic-схемы бэка
│   │   └── lib/                            # форматтеры, гео, permissions
│   └── assets/                             # иконки, splash
│
├── frontend-landing/                    # ============== Vue 3 SPA (Vite) ==============
    ├── package.json
    ├── vite.config.ts
    ├── tsconfig.json
    ├── Dockerfile                        # multi-stage: build → nginx/static
    ├── index.html
    └── src/
        ├── main.ts
        ├── App.vue
        ├── pages/
        │   ├── HomePage.vue               # лендинг: оффер + кнопка «Скачать APK»
        │   ├── DownloadPage.vue           # раздача APK + инструкция установки + баннер версии
        │   ├── FaqPage.vue
        │   └── PrivacyPage.vue            # политика ПД (152-ФЗ)
        ├── components/
        └── assets/
│
└── frontend-admin/                    # ===== Vue 3 SPA (Vite) — внутренняя CRM (D-49/D-50) =====
    ├── package.json · vite.config.ts (:5174) · tsconfig.json · index.html
    └── src/
        ├── main.ts · App.vue · router.ts     # shared-password гейт (JWT в localStorage)
        ├── api/                               # client (bearer) + events / moderation / deals / auth
        ├── stores/                            # auth (login/logout) + toast (reactive)
        ├── styles/                            # tokens.css / base.css (зеркало лендинга)
        └── pages/                             # Login · Events(+Form) · Moderation · Deals(+Detail)
```

---

## Модель данных (SQLAlchemy / PostgreSQL)

> Полная схема — `backend/app/models/`. Источник правды контракта — Pydantic-схемы в `backend/app/schemas/`.

### Перечисления (enums)

- `ItemType`: `GIVEAWAY` (активен в MVP) · `BARTER`, `SALE` (зарезервированы, §10 ТЗ — Этап 3)
- `ItemStatus`: `PENDING` (на нейромодерации) → `ACTIVE` → `PENDING_ACCEPTANCE` (кто-то попросил, отдающий решает) → `RESERVED` → `HANDED_OVER` / `REJECTED` / `NEEDS_REVIEW` / `WITHDRAWN` / `CHARITY_PENDING`. Полный перечень с историей — `models/enums.py`.
- `ItemCondition`: `NEW`, `GOOD`, `FAIR` (определяется нейромодулем)
- ~~`InterestStatus`~~ — **удалён вместе с моделью `Interest` (пивот D-18).** Роль заявки играет `Deal`; см. `DealStatus` ниже.
- `DealStatus`: `REQUESTED` (заявка ждёт ответа отдающего) → `AGREED` (принята, здесь ставится `HOLD`) → `GIVER_CONFIRMED` → `HANDED_OVER` / `CANCELLED` / `DISPUTED`
- `PointsTxType`: `SIGNUP_BONUS`, `HOLD`, `RELEASE`, `CREDIT` (+ `DEBIT` зарезервирован под админ/штрафы — **не в success-path MVP**, D-07). Знаки: SIGNUP_BONUS/RELEASE/CREDIT > 0, HOLD < 0.
- `EventStatus` (D-49): `DRAFT` (в CRM, невидим) → `PUBLISHED` (виден юзерам своего города до `ends_at`) → `ENDED` (авто-переход воркером) / `CANCELLED` (админ). Terminal без обратных переходов.

### Модели

- `User` — `id`, `phone` (уникальный, верификация по SMS), `name`, `avatar_url`, `rating` (надёжность, влияет на выбор получателя), `city`, `district`, `lat`/`lon`, `created_at`. **Баланс баллов — НЕ поле**, вычисляется из `PointsTransaction`.
- `Category` — `id`, `name`, `base_price_points` (×3-шкала, D-02). Финальная цена = `round(base × condition_factor)`, не от пользователя.
- `Item` — `id`, `owner_id` → User, `type` (ItemType), `category_id` → Category, `condition` (от нейромодуля), `price_points` (= `round(base_price_points × condition_factor)`, снимок на момент публикации после модерации, D-02), `photos` (ссылки S3, массив), `title`, `description`, `status` (ItemStatus), `district`/`lat`/`lon`, `moderation_meta` (JSON: ответ нейромодуля), `created_at`.
- ~~`Interest`~~ — **модели нет.** Пивот D-18 заменил её парой «`Favorite` (свайп вправо, без денег) + `Deal(REQUESTED)` («Хочу забрать»)». Партиал-уникальность живой сделки на вещь — `uq_deal_live_item`.
- `Deal` — `id`, `item_id`, `giver_id`, `receiver_id`, `status` (DealStatus), `accepted_at`, `created_at`. Это и есть «заявка»: создаётся на «Хочу забрать» в статусе `REQUESTED`. Подтверждение передачи триггерит `CREDIT` отдающему (HOLD получателя = его дебет) + апдейт рейтингов (D-07). Unique: `[item_id]` (одна сделка на вещь).
- `PointsTransaction` — `id`, `user_id` → User, `type` (PointsTxType), `amount` (+/–, integer), `related_item_id?`, `related_interest_id?`, `created_at`. **Append-only журнал, единственный источник баланса.**
- `ChatMessage` — `id`, `deal_id` → Deal, `sender_id` → User, `text`, `created_at`.
- `Event` (D-49, **admin-only** анонс офлайн-свопа) — `id`, `title`, `description?`, `city` (таргет по городу), `address` + `lat`/`lon` (**точные — публичная площадка, БЕЗ D-43-обфускации**, в отличие от Item), `starts_at`/`ends_at`, `cover_image?` (S3), `status` (EventStatus), `published_at?`/`cancelled_at?`, `created_by` → User (модератор, CRM-аудит), `updated_at`. Создаёт только модератор (CRM); юзер видит как анонс, не создаёт.
- `EventSeen` (D-49) — `(user_id, event_id)` PK, `seen_at`. **Server-side per-user seen-state** — источник правды overlay-vs-плашка (первый показ полноэкранный `EventAnnouncementHost`, потом плашка на ленте). Переживает переустановку/смену устройства (лучше AsyncStorage).

---

## Экономика баллов (ядро продукта — §4 ТЗ)

> Любое изменение этих правил — gate `product-manager` + `business-analyst` (HARD RULE #1).

1. **Баланс никогда не хранится «голым числом».** `balance(user) = Σ PointsTransaction.amount`. Журнал append-only, рассинхрон исключён.
2. **Цена вещи — из категории × состояние, не от пользователя.** `Item.price_points = round(Category.base_price_points × condition_factor)` (D-02: ×3-шкала + множители состояния NEW 1.6 / GOOD 1.15 / FAIR 0.8). Категория и состояние подтверждаются нейромодулем → точность состояния высоко-ставочна (двигает цену). **Отдающий может только СНИЗИТЬ её числом** (D-150): от 1 до шкалы, пока вещь `ACTIVE` без заявок; шкала — `system_price_points`, выбор — `owner_price_points`, итог в `price_points` через `pricing.apply_prices` (единственное место после модерации).
3. **Поток баллов на заявке (D-18 — ЧИТАТЬ ВНИМАТЕЛЬНО, схема менялась):**
   > ⚠️ Модели `Interest` в коде НЕТ, и свайп вправо холда НЕ ставит. Прежняя редакция этого
   > пункта («свайп вправо → `Interest(ACTIVE)` + `HOLD`») пережила пивот D-18 и 2026-08-21
   > увела в неверную сторону целый субагент-гейт. Источник правды — `services/deal_service.py`.
   - Свайп вправо → `Favorite`. Ни холда, ни заявки: это закладка, а не намерение забрать.
   - «Хочу забрать» → `Deal(REQUESTED)` + `Item → PENDING_ACCEPTANCE` в одной залоченной
     транзакции (вещь уходит из ленты, слот один — кто первый). **Холда здесь тоже нет**, но
     цена резервируется овер-коммит-гардом: `balance − Σ живых REQUESTED ≥ price` (D-97).
   - «Хочу забрать» доступно и прямо из ленты — корешком после свайпа вправо (D-133,
     [claim-prompt-spec.md](docs/architecture/claim-prompt-spec.md)): тот же `POST /items/{id}/request`,
     та же экономика. Потолка числа живых заявок нет — единственный замок это гард D-97
     (владелец 2026-09-03: «замок — это баллы»); гард считается под advisory-локом получателя.
   - Отдающий принял → `HOLD` (−price_points), `Deal → AGREED`, `Item → RESERVED`. **Вот
     единственное место, где баллы замораживаются.**
   - Отдающий отклонил / истёк таймаут → `Item → ACTIVE`, вещь возвращается в ленту.
   - Отмена после AGREED → `RELEASE` (холд возвращается).
   - Подтверждение передачи → `HOLD` получателя **остаётся** его постоянным дебетом (без отдельной DEBIT-строки), отдающему пишется `CREDIT` (+price_points), `Item → HANDED_OVER`, рейтинги обновляются (D-07).
   - Следствие, важное для правок: **у вещи в статусе `ACTIVE` чужих замороженных баллов быть
     не может** — именно поэтому её разрешено редактировать (D-107).
4. **Начисление за отдачу — только после подтверждённой передачи** (`CREDIT`), НЕ за факт загрузки (иначе зальют фейки ради баллов).
5. **Стартовый бонус** (`SIGNUP_BONUS`) при первой верификации — **20 баллов** (D-01, амендмент 2, owner-directed 2026-07-30: 9 → 30 → 20; источник правды — `signup_bonus_points` в `core/config.py`, env-overridable `SIGNUP_BONUS_POINTS`), ровно один раз на номер за всю жизнь.
6. **Атомарность.** Любая мутация баланса (hold/release/credit) — в одной serializable БД-транзакции с `pg_advisory_xact_lock(user_id)` + пересчётом баланса в локе + `idempotency_key ON CONFLICT DO NOTHING` + сменой статуса связанной сущности. Никаких частичных применений (D-07).
7. **Сгорание/возврат** при отмене сделки и истечении заявки — обрабатывает `workers/expiry.py` (правила в `docs/DECISIONS.md`).
8. **Промокоды** (`PROMO` > 0, D-151): одноразовый код из CRM (только супер-админ) → `POST /promo/redeem` → одна строка `PROMO` на код (`promo:{id}`). В БД только HMAC кода; все отказы — единый 400 `promo_invalid`; модераторы не гасят; лимиты — 20 за код, 100 на человека пожизненно, 100 эмиссии за московские сутки (под глобальным advisory-локом). За `PROMO_ENABLED` (off по умолчанию), `services/promo_service.py`.

---

## Realtime / WebSocket архитектура

1. Один WS-эндпоинт `/ws`, JWT в handshake → валидация → подключение в персональную комнату `user:{id}`.
2. Сервер → клиент: `deal:requested` (отдающему «тебя просят отдать вещь»), `deal:accepted` / `deal:cancelled`, `deal:message` (сообщение чата), `item:moderated` (результат нейромодерации), `item:withdrawn`, `feedback:replied` (D-128: команда ответила на обращение). Событий `interest:*` не существует — они из доD-18-й схемы.
3. Чат сделки: комната `deal:{dealId}`, оба участника. Сообщения **persist в БД до broadcast**.
4. Typing-индикатор — ephemeral (Valkey), не persist, авто-истечение 3s на клиенте.
5. Транспорт — WebSocket; для мобилы фолбэк на polling статусов через REST при разрыве.

---

## Нейромодерация (§6 ТЗ)

1. Загрузка фото → `Item(PENDING)` → ARQ-задача `workers/moderation.py`, через `ModerationProvider`-интерфейс.
2. Провайдер: подтверждает **категорию** (для цены/фильтра), оценивает **состояние** (`NEW`/`GOOD`/`FAIR` — двигает цену, D-02), отсеивает запрещёнку/не-вещи. MVP — `StubModerationProvider` (auto-approve + эвристики) для тестируемости петли.
3. Результат → `Item(ACTIVE)` (в ленте) или `Item(REJECTED)` (с причиной). WS `item:moderated` владельцу. Low-confidence по состоянию → ручная очередь (важно, т.к. состояние = цена).
4. **D-05:** зарубежные LLM/vision разрешены на старте (legal — за владельцем); RF-резидент-харденинг (Yandex Vision / self-hosted) — цель, не блокер. EXIF/GPS снимается до вызова в любом случае.

---

## Защита от бесконтрольных свайпов вправо (§5.3 ТЗ, 4 слоя)

1. **Баллы как тормоз** — нет баллов, нет лайка (проверка в `swipes.py` до создания заявки).
2. **Холд на активных заявках** — каждая заявка морозит баллы, бесконечно лайкать нельзя.
3. **Рейтинг надёжности** — лайкнул, выбрали, не пришёл → штраф (`rating_service.py`), рейтинг виден отдающему при выборе.
4. **Rate limit на бэке** — ограничение свайпов вправо в единицу времени (`core/ratelimit.py`, Valkey sliding-window, антибот, D-04).

---

## Логистика передачи (§7 ТЗ)

- **MVP — только самовывоз** / из рук в руки в пределах района. Согласование — через чат сделки.
- Доставка «силами пользователей» — отдельный пилот ПОСЛЕ проверки ликвидности, в ядро MVP не входит.
- Постаматы/курьер — Этап 2 монетизации.

---

## Docker Layout

| Сервис      | Build context        | Базовый образ / Dockerfile          | Порт                  |
| ----------- | -------------------- | ----------------------------------- | --------------------- |
| `backend`   | `./backend`          | `backend/Dockerfile` (python:3.12)  | 8000 (expose)         |
| `worker`    | `./backend`          | тот же образ, команда ARQ           | n/a                   |
| `landing`   | `./frontend-landing` | `frontend-landing/Dockerfile`+nginx | 80 (expose)           |
| `admin`     | `./frontend-admin`   | `frontend-admin/Dockerfile`+nginx (D-50, опц.) | 80 (internal, за VPN/basic-auth) |
| `postgres`  | —                    | `postgres:16-alpine`                | 5432 (internal)       |
| `valkey`    | —                    | `valkey/valkey:8-alpine` (BSD-3)    | 6379 (internal)       |
| `minio`     | —                    | `minio/minio`                       | 9000 (internal, dev)  |

`mobile/` не в compose — собирается через EAS Build, раздаётся APK с лендинга. `docker-compose.dev.yml` поднимает только инфру (postgres, valkey, minio); backend/worker разработчик гоняет на хосте с hot-reload (`uvicorn --reload`, `arq ... --watch`).

---

## Notes for Claude Code

1. **No shared package, no shared types.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` независимы. Pydantic-схемы на бэке — источник правды контракта; TS-типы на мобиле/лендинге/админке зеркалят их вручную; при смене контракта правим обе стороны в одном PR.
2. **Backend-валидация авторитетна.** Pydantic v2 в `backend/app/schemas/` — источник правды. zod на клиенте — только для UX-валидации форм до отправки.
3. **NestJS-наследия нет** — это FastAPI. Контроллеры (роутеры) тонкие, вся бизнес-логика в `services/`.
4. **Баланс баллов НИКОГДА не хранится полем.** Всегда `Σ PointsTransaction`. Любая мутация — append-only транзакция внутри БД-транзакции вместе со сменой статуса сущности. Это инвариант №1, покрывается тестами `test_points_service.py`.
5. **Все баллы и цены — целые числа** (integer), без float.
6. **Цена вещи — `round(Category.base_price_points × condition_factor)`** (D-02), не от пользователя. Снимок в `Item.price_points` на момент публикации (после модерации). Состояние двигает цену → точность нейро-состояния критична.
7. **Гео-трекер обязателен (D-03).** Приложение требует геолокацию устройства; лента и раздача — по `district` (текущий + 1 соседний). `lat`/`lon` + `district` в одном формате. Нет permission → fallback на ручной выбор города/района. Геолокация — ПД: отдельная цель в согласии.
8. **Время — UTC** в БД везде, конверсия на отображении.
9. **Используй БД-транзакции** (async SQLAlchemy) для всего, что трогает несколько таблиц (особенно потоки баллов и переходы статусов).
10. **Идемпотентность.** `POST /deals/{id}/confirm`, обработка результата нейромодерации и webhook'ов SMS — идемпотентны (повтор не должен дважды начислить/списать).
11. **Rate limit свайпов вправо** — обязателен (`core/ratelimit.py`, Valkey sliding-window). Параметры — D-04.
12. **Формат ошибок** — единый: `{ "error": str, "message": str, "status_code": int }`. На клиенте `ApiError` зеркалит форму.
13. **Пагинация** — offset для каталогов/истории (`?page=1&limit=20`), cursor для ленты свайпов и чата (`?cursor=...&limit=...`).
14. **Фото** — resize (1200px) + EXIF/GPS-strip на бэке перед заливкой в **Timeweb Cloud Storage** (S3-совместимое, D-06; minio в dev). Max 5 фото / 8 МБ каждое.
15. **Auth** — вход по телефону + SMS-код, JWT (access + refresh). **SMS на HOLD (D-11): `DevSmsProvider` показывает код над инпутом в dev-режиме** (`SMS_DEV_MODE`, в prod выключен — иначе обход аутентификации); весь SLA-флоу за `SmsProvider`-интерфейсом готов к реальному шлюзу. Стартовый бонус — **один раз** на первой верификации номера.
16. **152-ФЗ** — ПД в РФ-облаке (Timeweb), no trans-border — кроме **сознательного исключения D-05** (зарубежный LLM-модератор на старте, legal — за владельцем). Любой новый SaaS/OSS — gate `license-engineer` (как уведомление).
17. **Expo OTA + APK-баннер** — JS-обновления через Expo Updates; нативные — баннер «новая версия APK» в приложении (см. §3 ТЗ).
18. **Keystore APK** — генерируется через EAS, хранится как секрет, НЕ в git. Потеря = невозможность обновлять приложение.
19. **CI — каждая сторона независимо** (`backend`/`mobile`/`landing` — отдельные джобы в `.github/workflows/ci.yml`, свои install/lint/test).
20. **Открытые параметры ТЗ — зафиксированы в `docs/DECISIONS.md` (D-01…D-16):** категория→баллы ×3 + состояние (D-02), бонус 9 (D-01), гео district-binary + гео-трекер (D-03), rate-limit (D-04), нейропровайдер (D-05), Timeweb S3 (D-06), знаки журнала (D-07), expiry (D-08), отмена (D-09), рейтинг (D-13). **Остаётся open:** SMS-шлюз (D-11, HOLD по стоимости), push (D-10, в самый конец), legal по зарубежному LLM (D-05, за владельцем), тексты юр-доков. В коде ссылаться на ID решения (`# D-07`), не хардкодить молча.
