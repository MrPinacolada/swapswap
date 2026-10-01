# SWAP — Architecture Spec

> Platform: мобильное приложение для **выбора одежды свайпом** (механика Tinder). Три ленты: **SWAP Shop** (одежда магазинов-партнёров через Admitad; покупка на сайте магазина, заказа внутри нет), **SWAP Kids** (детское из магазинов) и **SWAP Даром** (вещи, которые люди отдают бесплатно, за **баллы активности**: чтобы забирать, надо отдавать). Вокруг лент — гардероб, образы и платная примерка по фото.
> **Подача наружу с 2026-09-28 — Shop-first.** Тексты, реклама, сторы, цель кампаний: [docs/positioning.md](docs/positioning.md); при расхождении он главнее этой шапки.
> Состав продукта: мобильное приложение (Google Play, App Store; APK — только запасной путь, если на лендинге задан `VITE_APK_URL`) + лендинг + внутренняя CRM. Гео: 31 город (`services/geo.py`), лента Даром по городу, ликвидность Даром живёт в Казани. Аудитория: женщины 18+; только женское и детское, мужского нет.
> Метрики: у Shop — доля уходов в магазин от просмотров товара; у Даром — **% вещей, нашедших нового хозяина за 72 часа** (ликвидность). Цифры — [docs/traction.md](docs/traction.md).
> Описание по коду: [SWAP_project_spec.md](SWAP_project_spec.md) · Прогресс: [SPRINTS.md](SPRINTS.md) · Решения: [docs/DECISIONS.md](docs/DECISIONS.md) + D-0.x Shop в [роадмапе эпика](docs/research/shop-transition-2026-09-18/00-roadmap.md) · Техдолг: [docs/TECHDEBT.md](docs/TECHDEBT.md) · Build map: [docs/architecture/](docs/architecture/README.md) · Дизайн-система: [DESIGN.md](DESIGN.md)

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

> Сверено с кодом 2026-09-29. Подробно — [SWAP_project_spec.md §2](SWAP_project_spec.md).

| Слой | Технология |
|------|-----------|
| Backend | Python 3.12 + FastAPI (async), зависимости через `uv` |
| ORM / БД | SQLAlchemy 2.0 (async) + asyncpg + PostgreSQL 16 |
| Миграции | Alembic; на проде применяются при старте backend (`backend/docker/start-api.sh`) |
| Mobile | React Native 0.85 + Expo SDK 56, dev-client (Expo Go не подходит: нативные MapKit и AppMetrica) |
| Сборки | EAS Build локально (`eas build --local`): AAB в Google Play, iOS в App Store / TestFlight, APK (профиль `preview`) — запасной путь: кнопка на лендинге появляется при заданном `VITE_APK_URL` (в репозитории лежит 0.1.0 от 29.07) |
| OTA | EAS Update (CDN Expo), `runtimeVersion = appVersion`, без подписи; процедура — [docs/operations/releasing.md](docs/operations/releasing.md) |
| Лендинг | Vue 3 SPA + Vite: главная Shop-first, `/darom`, оплата примерок, реферальная страница |
| Админка | Vue 3 SPA + Vite: внутренняя CRM (D-49/D-50, учётки D-139) |
| Хранилище фото | Timeweb Cloud Storage (S3, РФ-резидент), minio в dev (D-06); раздача через прокси `uploads.` |
| Гео | Геолокация устройства → ближайший из 31 города; без разрешения — ручной выбор города. Точка передачи Даром обфусцируется (D-43), карты — Yandex MapKit |
| Фоновые задачи | ARQ + Valkey, две очереди (основная и `arq:queue:media`), запуск `python -m app.workers.run`: модерация, таймауты сделок, анонсы, скор и вкус ленты, ретеншн, вырезка фона, примерка образов, снятие фидов магазинов и кадры, сверка платежей, офлайн-конверсии Метрики |
| Realtime | WebSocket (FastAPI), между процессами — Valkey pub/sub: сделки, чат, модерация, анонсы, касса, примерка образа |
| Кэш / брокер | **Valkey 8 (BSD-3)** — НЕ Redis 8+ (SSPL) (D-16): брокер задач, рейт-лимиты, колода ленты, буферы сигналов |
| Нейромодуль | `ModerationProvider` (`NEURO_PROVIDER`: `stub` \| `gemini` \| `anthropic`, дефолт в коде `stub`); текст-скрин Haiku; автоопределение вещи в гардеробе и порядок кадров Shop — Claude. Зарубежные LLM разрешены (D-05), EXIF-strip до вызова, исходящие через KZ-прокси (`core/egress.py`) |
| Примерка и фон | fashn.ai (примерка, пэкшот D-135); вырезка фона self-host ONNX `u2netp` |
| Магазины | Admitad (API + YML-фиды), 9 коннекторов в `backend/app/shop/` |
| Платежи | ЮKassa: пакеты примерок (D-55), `BILLING_ENABLED` выключен по умолчанию; на iOS кассы нет |
| Auth | Телефон + 4-значный код: SigmaSMS (код голосом, SMS запасным каналом), код в Telegram (D-73), демо-логин для ревью сторов; JWT access + refresh. CRM — пароль, учётки, инвайты и passkey (D-87, D-139) |
| Пуши | FCM HTTP v1 + APNs напрямую (D-129), `PUSH_PROVIDER=noop\|live`; согласие на пуши слито с трансграничным (D-131); RuStore Push нет |
| Бот | Telegram Bot API: касса, нуджи, код входа, служебные уведомления (D-65, D-73, D-78, D-88) |
| Аналитика | своя (`analytics_events`, D-34/D-60, отчёты в CRM) + AppMetrica в приложении (D-165) + Метрика и VK-пиксель на лендинге |
| Погода | OpenWeather (образ дня, D-116) |
| Мониторинг | UptimeRobot → `/health/deep`, Loki + Promtail (D-74) |
| Валидация | Pydantic v2 на бэке — источник правды; клиенты валидируют формы вручную (zod не используется) |
| Деплой | Coolify на Timeweb (РФ), каждый сервис отдельным ресурсом из своего Dockerfile; compose — эталон, до прода не доезжает |

**No monorepo shared package.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` — независимые проекты, каждый со своим менеджером зависимостей (uv, npm, pnpm, npm) и Dockerfile (где применимо). Общение только по HTTP + WebSocket, без compile-time шаринга типов. Контракт API дублируется вручную (Pydantic на бэке = источник правды, TS-типы на мобиле/лендинге/админке зеркалят его). **`frontend-admin/`** — внутренняя Vue-3 CRM: модерация вещей и сделок, магазины и карта категорий Shop, промокоды, анонсы, пользователи и жалобы, аналитика, «Деньги»; вход по учёткам операторов (D-139), все `/admin/*` за `ModeratorUser`, часть — только супер-админу.

**Дистрибуция:** Google Play (`ru.swap.app`, живой с 08-2026, OTA-канал `play`), App Store и TestFlight. APK для Android без Google-сервисов — только если на лендинге задан `VITE_APK_URL` (`frontend-landing/src/lib/apk.ts`); по записи 31.08 в `config.py` APK с лендинга убран. Карточки RuStore нет.

---

## Требования РФ (проверять актуальность перед стартом — gate: `legal-advisor`)

1. **152-ФЗ:** ПД граждан РФ хранятся в РФ (Postgres и S3 в Timeweb). Трансграничная передача есть и оформлена согласиями пользователя: Anthropic (модерация, автоопределение, кадры Shop), fashn.ai (фото тела для примерки), FCM и APNs, EAS, Telegram; опционально Gemini и OpenWeather (`core/egress.py`, D-05, D-131). Любой новый зарубежный сервис — gate `license-engineer` + `legal-advisor`.
2. **Обновления вне сторов:** OTA для JS (EAS Update) + плашка «Вышла новая версия» с переходом в стор для нативных изменений (`api/app_version.py`, `APP_UPDATE_*`).
3. **Ключ подписи Android** — `mobile/credentials.json` (в gitignore), сборка локальная; тот же ключ у Google Play. **Хранить как секрет, не в git.** Потеря = невозможность обновлять приложение.
4. **Пуши:** FCM и APNs напрямую (D-129), RuStore исключён. Тексты — константы (`services/push_copy.py`), тихие часы 22:00–09:00 МСК.
5. **Модель дарения** (ст. 572 ГК РФ): передача вещи Даром между физлицами. Баллы — внутренняя метрика геймификации, **не средство платежа и не денежный эквивалент** (D-14; формулировка для ToS — gate: `legal-advisor`).
6. **Shop и касса:** партнёрская ссылка — реклама (ФЗ-38): erid в ссылке и маркировка на карточке (`docs/research/shop-transition-2026-09-18/03-legal-gate.md`); лента — рекомендательная система по ст. 10.2-2 149-ФЗ (`backend/app/legal/recsys.md`); примерки продаются по оферте (`backend/app/legal/oferta.md`).

---

## Структура директорий

```text
swapswap/
├── backend/                     # FastAPI (Python 3.12, uv)
│   ├── Dockerfile · Dockerfile.worker · docker/start-api.sh   # прод: миграции + сид + uvicorn; воркер
│   ├── alembic/versions/        # миграции
│   ├── app/
│   │   ├── main.py              # приложение, роутеры, WS, lifespan
│   │   ├── core/                # config (все env), security (JWT), db, redis, ratelimit, egress (KZ-прокси), errors
│   │   ├── models/              # SQLAlchemy 2.0; enums.py — все перечисления
│   │   ├── schemas/             # Pydantic v2 — источник правды контракта
│   │   ├── api/                 # 35 модулей роутеров, тонкие; admin*.py — CRM
│   │   ├── services/            # бизнес-логика: points, deal, pricing, rating, moderation, feed_*, shop_*, wardrobe, look*, tryon, billing, push*, promo*, referral…
│   │   ├── shop/                # SWAP Shop: registry.py, connectors/ (9 магазинов), networks/ (Admitad), sync.py
│   │   ├── workers/             # ARQ: run.py (две очереди), worker.py (задачи и кроны)
│   │   ├── ws/manager.py        # комнаты user:{id}, fanout через Valkey pub/sub
│   │   ├── legal/               # tos, privacy, pd-consent, community-rules, oferta, recsys
│   │   ├── ml/                  # веса u2netp для self-host вырезки фона
│   │   └── seed.py · dev_seed.py
│   ├── scripts/                 # отчёты и разовые скрипты: funnel_dump, traction_dump, feed_sim…
│   └── tests/                   # pytest; test_points_service.py — инварианты баланса (merge-blocker)
├── mobile/                      # React Native + Expo (npm)
│   ├── app.json · eas.json      # версия, runtimeVersion, профили сборок
│   └── src/
│       ├── navigation/          # RootNavigator, TabNavigator (Classic / Floating за флагом)
│       ├── screens/             # shop, feed, favorites, upload, items, deal, wardrobe, profile, auth, onboarding, consent, events, feedback, legal
│       ├── components/          # карточки лент, колода, шторки, ui-примитивы (через impeccable)
│       └── api/ · store/ (zustand) · ws/ · lib/ · types/ · theme.ts
├── frontend-landing/            # Vue 3 + Vite (pnpm): Home, Darom, GetApp, OpenApp, Legal, DeleteAccount, Pricing, Pay, PaySuccess, PickupLanding, ReferralInvite; новая главная — src/components/home/
├── frontend-admin/              # Vue 3 + Vite (npm, :5174): 29 страниц CRM
├── scripts/                     # preflight.sh, check_prices.py
├── ops/                         # loki.yml, promtail.yml (эталон; на проде — копии в Coolify)
├── config/                      # geodns, egress-proxy, traefik (инфра вне приложения)
├── docker-compose.yml           # эталон прод-состава; путь деплоя — Coolify
├── docker-compose.dev.yml       # dev-инфра: postgres, valkey, minio
├── .github/workflows/ci.yml     # джобы backend | mobile | landing | admin
├── docs/                        # positioning, DECISIONS, TECHDEBT, traction, architecture/, operations/, research/
└── marketing/                   # генераторы креативов, рекламные пакеты
```

---

## Модель данных (SQLAlchemy / PostgreSQL)

> Полная схема — `backend/app/models/` и [SWAP_project_spec.md §13](SWAP_project_spec.md). Источник правды контракта — Pydantic-схемы в `backend/app/schemas/`.

### Перечисления (ключевые; полный список — `models/enums.py`)

- `ItemType`: `GIVEAWAY` (единственный используемый) · `BARTER`, `SALE` — зарезервированы.
- `ItemStatus`: `PENDING` (на нейромодерации) → `ACTIVE` → `PENDING_ACCEPTANCE` (кто-то попросил, отдающий решает) → `RESERVED` → `HANDED_OVER`; плюс `REJECTED` / `NEEDS_REVIEW` / `WITHDRAWN`. `CHARITY_PENDING` остался только у старых записей: off-ramp снят (D-51).
- `ItemCondition`: `NEW`, `LIKE_NEW`, `GOOD`, `FAIR`. Заявляет пользователь, нейромодуль сверяет и может понизить (B-05).
- ~~`InterestStatus`~~ — **удалён вместе с моделью `Interest` (пивот D-18).** Роль заявки играет `Deal`.
- `DealStatus`: `REQUESTED` (заявка ждёт ответа отдающего) → `AGREED` (принята, здесь ставится `HOLD`) → `GIVER_CONFIRMED` → `COMPLETED`; `CANCELLED`, `DISPUTED`. **`HANDED_OVER` — статус вещи, не сделки.** Рядом: `DealCancelReason`, `DealSettledBy`, `PostDisputeOutcome`.
- `PointsTxType`: `SIGNUP_BONUS`, `HOLD`, `RELEASE`, `CREDIT`, `DEBIT` (штраф при пост-споре с подтверждённым мошенничеством, D-59), `REFERRAL_REWARD` / `REFERRAL_CLAWBACK` (D-132), `PROMO` (D-151, D-166). Знаки: SIGNUP_BONUS / RELEASE / CREDIT / REFERRAL_REWARD / PROMO > 0, HOLD < 0.
- `EventStatus` (D-49): `DRAFT` (в CRM, невидим) → `PUBLISHED` (виден юзерам своего города до `ends_at`) → `ENDED` (авто-переход воркером) / `CANCELLED` (админ). Terminal без обратных переходов.
- Деньги — отдельный журнал: `TryonCreditType`, `CreditWallet` (`TRYON`, `LOOK`), `PaymentStatus`.
- Shop: `ShopProductStatus` (`ACTIVE` / `UNMAPPED` / `HIDDEN` / `SOLD_OUT`), `ShopPlacement` (`MAIN` / `KIDS` / `BOTH`), `ShopCategoryMapStatus` (`AUTO` / `PENDING` / `MANUAL` / `IGNORED`).
- Гардероб: `WardrobeSourceType` (`OWN` / `FEED_ITEM` / `SHOP_PRODUCT`), `LookSlot`.

### Модели (ключевые)

- `User` — `phone` (уникальный), `name`, `bio`, `rating` + `rating_penalty`, `city` / `district` / `lat` / `lon`, `is_moderator`, `is_seed` (посев D-86), `banned_until`, согласия (ПД, гео, трансграничное, Telegram), `acq_*` (источник), `feed_position` (`main` / `kids` / `free`), `last_platform` / `last_app_version` / `last_app_seen_on` (D-161), `token_version`, `deleted_at` (мягкое удаление D-33). **Баланс баллов — НЕ поле**, вычисляется из `PointsTransaction`.
- `Category` — `key`, `name`, `group_key` (10 групп, атомарные подкатегории D-44), `size_scale` (D-52), `base_price_points` (×3-шкала, D-02).
- `Item` — `owner_id`, `category_id`, `condition` + `declared_condition`, `system_price_points` / `owner_price_points` / `price_points` (D-150), `size`, `photos`, `title`, `description`, `status`, `district` / `lat` / `lon` (обфусцированная точка D-43), `moderation_meta`, счётчики и `feed_score` ленты, `activated_at` / `terminal_at` (часы ликвидности 72 ч).
- `Favorite` — свайп вправо, закладка без денег. ~~`Interest`~~ — **модели нет** (D-18).
- `Deal` — `item_id`, `giver_id`, `receiver_id`, `status`, `accepted_at` / `giver_confirmed_at` / `receiver_confirmed_at` / `settled_at` / `settled_by`, `cancel_reason`, поля пост-спора (D-59). Это и есть «заявка»: создаётся на «Хочу забрать» в `REQUESTED`. Уникальность живой сделки на вещь — частичный индекс `uq_deal_live_item` (`status <> 'CANCELLED'`).
- `PointsTransaction` — `user_id`, `type`, `amount` (+/–, integer), `related_item_id` / `related_deal_id` / `related_referral_id`, `idempotency_key` (unique). `related_interest_id` — мёртвая колонка от доD-18. **Append-only журнал, единственный источник баланса.**
- `ChatMessage` — `deal_id`, `sender_id`, `text`, фото (`image_key`, D-80).
- `Event` (D-49, **admin-only** анонс офлайн-свопа) — `title`, `description?`, `city` (таргет), `address` + `lat` / `lon` (**точные — публичная площадка, БЕЗ D-43-обфускации**), `starts_at` / `ends_at`, `cover_image?`, `status`, `created_by` → модератор. `EventSeen` — `(user_id, event_id)`, server-side seen-state: первый показ полноэкранный, потом плашка на ленте.
- Shop — `ShopStore`, `ShopProduct`, `ShopSku`, `ShopCategoryMap`, `ShopFavorite`, `ShopSwipeLeft`, `ShopOutClick` (без человека, только `subid`), `ShopOutIntent` (человек без товара, сутки), `ShopInteraction` ([docs/architecture/shop.md](docs/architecture/shop.md)).
- Гардероб — `WardrobeItem`, `Look`, `LookItem`, `WardrobeCustomCategory`. Деньги — `Payment`, `TryonCredit`. Лента — `ItemInteraction`, `ItemFeatures`, `UserCategoryTaste` / `UserStoreTaste` / `UserFeatureTaste`. Прочее — `DeviceToken`, `TelegramLink`, `PromoCode`, `PromoCampaign`, `Referral`, `AnalyticsEvent`, `UserBlock`, `UserReport`, `Feedback`, `PickupRequest`, учётки и аудит CRM.

---

## Экономика баллов (ядро линии Даром)

> Любое изменение этих правил — gate `product-manager` + `business-analyst` (HARD RULE #1). Подробно — [SWAP_project_spec.md §5–§6](SWAP_project_spec.md).

1. **Баланс никогда не хранится «голым числом».** `balance(user) = Σ PointsTransaction.amount`. Журнал append-only, рассинхрон исключён.
2. **Цена вещи — из категории × состояние.** `Item.price_points = round(Category.base_price_points × condition_factor)` (D-02: ×3-шкала + множители NEW 1.6 / LIKE_NEW 1.35 / GOOD 1.15 / FAIR 0.8, `services/pricing.py`). Категория и состояние подтверждаются нейромодулем → точность состояния высоко-ставочна (двигает цену). **Отдающий может только СНИЗИТЬ её числом** (D-150): от 1 до шкалы, пока вещь `ACTIVE` без заявок; шкала — `system_price_points`, выбор — `owner_price_points`, итог в `price_points` через `pricing.apply_prices` (единственное место после модерации).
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
   - Отдающий отклонил / истекло окно ответа / получатель отозвал заявку → `Item → ACTIVE`, вещь
     возвращается в ленту.
   - Отмена после AGREED → `RELEASE` (холд возвращается). Принятая сделка по времени не
     закрывается (D-141): напоминания, а не таймаут.
   - Подтверждение передачи («Я отдала» → «Я забрала» или автозачёт через 72 ч) → `HOLD`
     получателя **остаётся** его постоянным дебетом (без отдельной DEBIT-строки), отдающему
     пишется `CREDIT` (+price_points), `Deal → COMPLETED`, `Item → HANDED_OVER`, рейтинги
     обновляются (D-07).
   - Следствие, важное для правок: **у вещи в статусе `ACTIVE` чужих замороженных баллов быть
     не может** — именно поэтому её разрешено редактировать (D-107).
4. **Начисление за отдачу — только после подтверждённой передачи** (`CREDIT`), НЕ за факт загрузки (иначе зальют фейки ради баллов).
5. **Стартовый бонус** (`SIGNUP_BONUS`) при первой верификации — **20 баллов** (D-01, амендмент 2, owner-directed 2026-07-30: 9 → 30 → 20; источник правды — `signup_bonus_points` в `core/config.py`, env-overridable `SIGNUP_BONUS_POINTS`), ровно один раз на номер за всю жизнь.
6. **Атомарность.** Любая мутация баланса — в одной БД-транзакции (READ COMMITTED; SERIALIZABLE сознательно не используется) с `pg_advisory_xact_lock(user_id)` + пересчётом баланса в локе + `idempotency_key ON CONFLICT DO NOTHING` + сменой статуса связанной сущности. Никаких частичных применений (D-07, `services/points_service.py`).
7. **Таймеры сделки** — `workers/deal_timeout.py` (крон каждые 5 минут): окно ответа на заявку, автозачёт через 72 ч после «Я отдала», напоминания по принятой сделке (D-141). Значения — `config.py`, правила — `docs/DECISIONS.md`.
8. **Промокоды** (`PROMO` > 0):
   - одноразовые (D-151): код из CRM (только супер-админ) → `POST /promo/redeem` → одна строка `PROMO` на код (`promo:{id}`). В БД только HMAC кода; все отказы — единый 400 `promo_invalid`; модераторы не гасят; лимиты — 20 за код, 100 на человека пожизненно, 100 эмиссии за московские сутки (под глобальным advisory-локом);
   - коды для листовок (D-166): один код на многих, каждому один раз; отдельные таблицы, свой суточный бюджет всех кампаний и потолок на код в сутки; при конкуренции за код — 503 `promo_busy` (`services/promo_campaign_service.py`, CRM «Промокоды для листовок»).
   Всё за `PROMO_ENABLED` (off по умолчанию), `services/promo_service.py`.
9. **Рефералка** (D-132): `REFERRAL_REWARD` приглашающему; награда `REFERRAL_REWARD_POINTS` по умолчанию 0, пустой `REFERRAL_PHONE_HMAC_KEY` выключает приём заявок (`services/referral_service.py`).
10. **Деньги — не баллы.** Касса продаёт только кредиты примерки (журнал `tryon_credits`, кошельки `TRYON` и `LOOK`, D-55); баллы за деньги не продаются и в деньги не выводятся (D-14).

---

## Realtime / WebSocket архитектура

1. Один WS-эндпоинт `/ws`, JWT в handshake → валидация → подключение в персональную комнату `user:{id}`. Между процессами (API и воркер) события идут через Valkey pub/sub (`ws/manager.py`).
2. Сервер → клиент:
   - сделки: `deal:requested`, `deal:accepted`, `deal:declined`, `deal:cancelled`, `deal:giver_confirmed`, `deal:completed` (с `role` / `credit` для получателя события), `deal:disputed`, `deal:resolved`, `deal:post_disputed`, `deal:post_dispute_resolved`, `deal:reminder`, `deal:request_expiring`, `deal:message`, `deal:read` (галки прочтения, D-174: только второй стороне, без пуша);
   - вещи: `item:moderated`, `item:withdrawn`, `item:available`, `item:watched` (первый лайк → тост «Кто-то присматривается»);
   - прочее: `event:published` / `updated` / `cancelled` / `ended`, `billing:credited` / `refunded`, `look:tryon_step` / `partial` / `done` / `failed`, `feedback:replied` (D-128).
   Событий `interest:*` не существует — они из доD-18-й схемы.
3. Чат сделки: сообщения **persist в БД до отправки** и уходят в личные комнаты обоих участников; отдельной комнаты `deal:{id}` нет. Фото в чате — D-80.
4. Индикатора набора нет.
5. Когда приложение закрыто, ключевые события дублируются пушами (FCM / APNs, D-129).

---

## Нейромодерация (линия Даром)

1. Загрузка фото → `Item(PENDING)` → ARQ-задача `workers/moderation.py` → `ModerationProvider`. Сначала текст-скрин Haiku (название, описание, заметка о состоянии), затем vision-лестница по фото.
2. Лестница осей: запрещёнка и не-предмет → требование человека → нет вещи заявленной группы (M0) → несколько вещей → мужское (D-104) → порванное (D-105) → мисматч группы → атомик → нечитаемое фото (хард-бар D-70) → оценка **состояния** (двигает цену, D-02). Бельё, носки, купальники запрещены (D-56, D-71). Для игрушек и книг — детская ветка (D-83).
3. Результат → `ACTIVE` (в ленте), `REJECTED` (с кодом причины, есть пересдачи) или `NEEDS_REVIEW` (ручная очередь CRM: флаг модели, негодные фото, исчерпанная лестница). Неуверенное состояние оценивается консервативно и к человеку не уходит (D-44). Владельцу — WS `item:moderated` и пуш.
4. Жалобы (от 3 разных людей) → повторная модерация. Вердикты разбираются в CRM (D-85), живые вещи снимаются и возвращаются модератором (D-103).
5. **D-05:** зарубежные LLM разрешены (legal — за владельцем); EXIF/GPS снимается до вызова. За рубеж уходят фото и тексты вещи. Подробно — [docs/architecture/moderation.md](docs/architecture/moderation.md).

---

## Тормоза и злоупотребления (линия Даром)

Свайп вправо бесплатен: это закладка (`Favorite`), без холда и без проверки баланса (D-18). Тормоза стоят на заявке «Хочу забрать»:

1. **Баллы** — гард D-97: `balance − Σ живых REQUESTED ≥ price`, под advisory-локом получателя (`services/deal_service.py`).
2. **Холд** — ставится, когда отдающий принимает заявку.
3. **Рейтинг надёжности** (`services/rating_service.py`) виден отдающему при приёме заявки: доля завершённых сделок среди принятых минус штрафы, в пределах 1..5, у новичков (меньше 3 сделок) база 4.0, из которой штрафы тоже вычитаются. Штрафы и квоты — `config.py` (отмена после принятия, «вещь хуже, чем на фото» D-54, фрод с баном; отмена отдающей не штрафуется, D-81).
4. **Рейт-лимит заявок** (D-04, `core/ratelimit.py`, Valkey): в час, за 5 минут и с IP. У `/swipes/*` только анти-DoS, и только при `FEED_SIGNALS_ENABLED`.

---

## Логистика

- **Даром — только самовывоз** / из рук в руки в пределах города. Согласование — через чат сделки; точка передачи на Яндекс-карте с обфускацией (D-43), её можно поправить после публикации (D-91).
- **Вывоз «Заберём и выложим сами»** — форма на лендинге и заявки в CRM (D-78, `api/pickup.py`).
- **Shop** — логистики у нас нет: покупку и доставку делает магазин.
- Доставка силами пользователей, постаматы, курьер — не построены.

---

## Деплой и сервисы

Прод — **Coolify на Timeweb**, каждый сервис отдельным ресурсом. `docker-compose.yml` в корне — эталон состава, путь деплоя не он: метки traefik, env и монтирования настраиваются в UI Coolify. Env у backend и worker задаётся отдельно — расхождение флагов между ними уже случалось, проверять строкой `swap.startup` в логах обоих.

| Сервис | Сборка | Запуск |
| --- | --- | --- |
| `backend` | `backend/Dockerfile` | `docker/start-api.sh`: `alembic upgrade head` → сид → uvicorn :8000 |
| `worker` | `backend/Dockerfile.worker` | `python -m app.workers.run` (две очереди ARQ) |
| `landing` | `frontend-landing/Dockerfile` + nginx | `VITE_*` — Build Variables |
| `admin` | `frontend-admin/Dockerfile` + nginx | защищает вход CRM; basic-auth в `nginx.conf` нет |
| `postgres` | ресурс Coolify, Postgres 16 | бэкапы в отдельный S3-бакет ([backups.md](docs/operations/backups.md)) |
| `valkey` | `valkey/valkey:8` | брокер, лимиты, колода |
| `logs` | Loki + Promtail | хранение 30 дней ([monitoring.md](docs/operations/monitoring.md)) |

TLS держит Traefik Coolify; `uploads.` — прокси к S3; свой GeoDNS и foreign-edge для пользователей под VPN (D-64, `config/geodns/`); исходящие к зарубежным API — KZ squid поверх WireGuard ([egress-proxy.md](docs/operations/egress-proxy.md)). `mobile/` в Coolify не входит: EAS Build локально → сторы, OTA — EAS Update. Dev: `docker-compose.dev.yml` поднимает только инфру (postgres, valkey, minio); backend и worker разработчик гоняет на хосте (`uvicorn --reload`, `python -m app.workers.run`).

---

## Notes for Claude Code

1. **No shared package, no shared types.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` независимы. Pydantic-схемы на бэке — источник правды контракта; TS-типы на мобиле/лендинге/админке зеркалят их вручную; при смене контракта правим обе стороны в одном PR.
2. **Backend-валидация авторитетна.** Pydantic v2 в `backend/app/schemas/` — источник правды. Клиенты валидируют формы только для UX (zod в проекте нет).
3. **NestJS-наследия нет** — это FastAPI. Контроллеры (роутеры) тонкие, вся бизнес-логика в `services/`.
4. **Баланс баллов НИКОГДА не хранится полем.** Всегда `Σ PointsTransaction`. Любая мутация — append-only транзакция внутри БД-транзакции вместе со сменой статуса сущности. Это инвариант №1, покрывается тестами `test_points_service.py`.
5. **Все баллы и цены — целые числа** (integer), без float. Цены примерок — целые рубли (`billing_products` в `config.py` = оферта, сверяет `scripts/check_prices.py`).
6. **Цена вещи — `round(Category.base_price_points × condition_factor)`** (D-02); отдающий может только снизить её (D-150). Снимок в `Item.price_points` после модерации. Состояние двигает цену → точность нейро-состояния критична.
7. **Геолокация (D-03).** Точка устройства привязывается к ближайшему из 31 города (`services/geo.py`); лента Даром строится по городу (районные кольца заготовлены, но не работают). Нет разрешения → ручной выбор города. Точка передачи обфусцируется (D-43). Геолокация — ПД: отдельная цель в согласии.
8. **Время — UTC** в БД везде, конверсия на отображении.
9. **Используй БД-транзакции** (async SQLAlchemy) для всего, что трогает несколько таблиц (особенно потоки баллов и переходы статусов).
10. **Идемпотентность.** Подтверждения сделки (`POST /deals/{id}/giver-confirm`, `/receiver-confirm`), обработка результата нейромодерации, вебхуки ЮKassa (`/billing/webhook/{secret}`) и Telegram (`/tg/webhook/{secret}`), погашение промокодов — идемпотентны; каждая строка журнала баллов несёт `idempotency_key`.
11. **Рейт-лимиты** — `core/ratelimit.py` (Valkey): заявки (D-04), загрузка, жалобы, лента, промокоды, вывоз, рефералка. Свайпы — только анти-DoS при `FEED_SIGNALS_ENABLED`.
12. **Формат ошибок** — единый: `{ "error": str, "message": str, "status_code": int }` плюс необязательный `details` (`core/errors.py`). На клиенте `ApiError` зеркалит форму.
13. **Пагинация** — offset для каталогов и истории (`?page=1&limit=20`), cursor для чата и ленты; колода Даром отдаёт страницы снапшота ([feed-deck-spec.md](docs/architecture/feed-deck-spec.md)).
14. **Фото** — resize (1200px, в чате 1600px) + EXIF/GPS-strip на бэке перед заливкой в **Timeweb Cloud Storage** (S3-совместимое, D-06; minio в dev). Max 5 фото / 8 МБ каждое (`max_photos`, `max_photo_bytes`).
15. **Auth** — телефон + 4-значный код, JWT (access + refresh с ротацией). `SMS_PROVIDER` = `dev` | `sigma`; прод — Sigma (код голосом, SMS запасным каналом; D-11 решён). `SMS_DEV_MODE` показывает код над инпутом только в dev, прод-гард это запрещает (иначе обход аутентификации). Запасной канал — код в Telegram (D-73). Стартовый бонус — **один раз** на первой верификации номера.
16. **152-ФЗ** — ПД в РФ-облаке (Timeweb). Трансграничная передача (Anthropic, fashn.ai, FCM/APNs, EAS, Telegram) идёт только по согласию пользователя (D-05, D-131). Любой новый SaaS/OSS — gate `license-engineer` (как уведомление).
17. **OTA + плашка обновления.** JS — через EAS Update; нативные изменения — новая сборка, плашка «Вышла новая версия» ведёт в стор. Перед любым OTA — [releasing.md](docs/operations/releasing.md) и preflight (HARD RULE #4).
18. **Ключ подписи Android** — `mobile/credentials.json`, секрет, НЕ в git. Потеря = невозможность обновлять приложение.
19. **CI — каждая сторона независимо** (`.github/workflows/ci.yml`): `backend` (ruff + mypy + pytest), `mobile` (lint + tsc + jest + проверка, что в iOS-бандле нет кассы), `landing`, `admin`.
20. **Решения** — `docs/DECISIONS.md` (D-01…D-167) и D-0.x Shop в роадмапе эпика. Закрыты, в частности: SMS-шлюз (D-11 → Sigma), пуши (D-129), бонус 20 (D-01, амендмент 2). Открытое — `docs/TECHDEBT.md` и §7 роадмапа Shop. В коде ссылаться на ID решения (`# D-07`), не хардкодить молча.
