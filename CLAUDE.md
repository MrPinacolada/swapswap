# SWAP — Architecture Spec

> Platform: мобильное приложение **SWAP 2.0** для гардероба и образов. Вкладки: **Сегодня** (образ дня на тебе по погоде), **Шкаф** (свои вещи и образы, конструктор), **Стиль** (мудборд, звёзды, «Что учитываю»), **Магазины** (лента одежды магазинов-партнёров через Admitad, женское и детское; покупка на сайте магазина, заказа внутри нет). Рядом — **Нить** (чат-стилист) и примерка на своём фото или готовой фигуре. Платное — доступ на 30 дней и пакеты примерок.
> **Линии SWAP Даром (вещи даром за баллы) и клиента 1.x больше нет** — удалены 25.10 ([29-darom-removal.md](docs/research/new-accent-2026-10-13/29-darom-removal.md)): миграция m20 перенесла живые вещи в Шкаф и дропнула таблицы. Баллов, сделок, чата сделок, модерации вещей и вывоза в коде нет.
> Подача наружу — [docs/positioning.md](docs/positioning.md); при расхождении он главнее этой шапки.
> Состав продукта: мобильное приложение (Google Play, App Store) + лендинг + внутренняя CRM + Telegram-бот. Гео: 31 город (`services/geo.py`). Аудитория: женщины 18+; только женское и детское, мужского нет.
> Метрика Shop — доля уходов в магазин от просмотров товара. Цифры — [docs/traction.md](docs/traction.md).
> 2.0: [README эпика](docs/research/new-accent-2026-10-13/README.md) и спеки волн там же · Описание по коду: [SWAP_project_spec.md](SWAP_project_spec.md) (⚠️ снимок 1.x, под 2.0 не пересобран) · Прогресс: [SPRINTS.md](SPRINTS.md) · Решения: [docs/DECISIONS.md](docs/DECISIONS.md) + D-0.x Shop в [роадмапе эпика](docs/research/shop-transition-2026-09-18/00-roadmap.md) · Техдолг: [docs/TECHDEBT.md](docs/TECHDEBT.md) · Build map: [docs/architecture/](docs/architecture/README.md) · Дизайн-система: [DESIGN.md](DESIGN.md)

---

## ⚠️ HARD RULE #1 — voltagent-biz approval gate

**Перед любой новой фичей или нетривиальной правкой обязателен прогон через профильного `voltagent-biz`-субагента.** Это не рекомендация, это процесс.

**Когда обязательно вызывать субагент перед началом работы:**

| Тип изменения                                                              | Профильный агент(ы)                                                                   |
| -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Новая фича / эпик / экран / эндпоинт                                       | `voltagent-biz:product-manager` (PRD-фит) + `voltagent-biz:business-analyst` (FR)     |
| **Изменение денег и доступа** (цены, пакеты примерок, доступ на 30 дней, бесплатные выдачи) | `voltagent-biz:product-manager` + `voltagent-biz:business-analyst` (это ядро монетизации) |
| Изменение данных пользователя, ПД, фото тела и лица, SMS-верификация, ToS, оферта | `voltagent-biz:legal-advisor` (152-ФЗ, хранение в РФ, трансграничная передача)       |
| Vision и LLM (Нить, распознавание вещей, проверка фото, коллаж): модель, сервис, пороги | `voltagent-biz:product-manager` + `voltagent-biz:license-engineer`                     |
| UX-флоу: онбординг, «Сегодня», лента магазинов, вещь в Шкаф, Нить, доступ и касса | `voltagent-biz:ux-researcher` (journey + female-persona-fit)                           |
| **Новый компонент UI / экран / отступление от design system**             | **`impeccable` plugin (HARD RULE #3)** + `voltagent-biz:ux-researcher`                 |
| Новая OSS-зависимость, новый SaaS-провайдер (Expo/EAS, FCM, S3, LLM, генерация изображений) | `voltagent-biz:license-engineer` (license + 152-ФЗ, trans-border)                      |
| Изменение онбординга / retention-метрик                                    | `voltagent-biz:customer-success-manager`                                               |
| Изменение маркетинговых формулировок / лендинга / SEO-структуры            | `voltagent-biz:content-marketer`                                                       |
| Изменение спринт-плана / релиз-окна / hiring                               | `voltagent-biz:project-manager` + `voltagent-biz:scrum-master`                         |
| Новые help-articles / FAQ / правила сообщества / banned words              | `voltagent-biz:technical-writer`                                                       |
| **Закрытие спринта** (любой Sprint N → Sprint N+1)                         | **`tester` (mandatory sign-off)** + **`security-reviewer` (mandatory sign-off)**       |

**Формат запроса.** Перед стартом работы в новой ветке / новом таске — сначала Agent-вызов профильного субагента с описанием изменения и ссылками на затрагиваемые файлы. Получаем «approve» или «revise» с конкретными правками. Только после approve начинаем кодить.

**Закрытие спринта — отдельный gate.** Спринт **не считается закрытым**, пока **оба** агента не выдали approve:

- **`tester`** (см. `.claude/agents/tester.md`) — функциональный sign-off «sprint can be closed». Минимум: все E2E-тесты Sprint N зелёные + смоки ключевых флоу (вход и согласие → «Сегодня» → вещь в Шкаф и образ → лента магазинов → примерка → доступ и касса → Нить) + регрешн-чек прошлых спринтов. Обязательно использует skill `engineering-skills:senior-qa`.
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
| Vision (распознавание вещи, проверка фото, вырезка фона) | `engineering-skills:senior-computer-vision` / `:senior-ml-engineer`|
| Промпт-инжиниринг (Нить, vision, автопостинг)            | `engineering-skills:senior-prompt-engineer`                        |
| DevOps / CI / Docker / деплой / EAS Build                | `engineering-skills:senior-devops`                                 |
| Данные / аналитика / метрики воронки                     | `engineering-skills:senior-data-engineer` / `:senior-data-scientist`|

Маппинг скиллов на спринты: [docs/engineering-skills/](docs/engineering-skills/README.md).

---

## ⚠️ HARD RULE #3 — impeccable plugin при работе с дизайном

**Любая работа с дизайном — новый экран, компонент, лендинг-секция, визуальная иерархия, токены, цвет, типографика, motion, empty/error-states — проходит через плагин `impeccable`** (skill `impeccable:impeccable`).

- Дизайн/редизайн/критика/полировка UI мобильного приложения и лендинга — **сначала `impeccable`**, потом код.
- Для мобильной специфики (touch-таргеты, жесты свайпа, платформенные конвенции iOS/Android, перформанс списков) `impeccable` дополняется skill'ом `mobile-design`.
- «Сегодня», карточка ленты магазинов, Шкаф и конструктор образа, Нить, экран доступа — это ключевые UX-узлы; их визуал и микро-взаимодействия (жесты, haptics) обязательно прорабатываются через `impeccable`.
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

> Сверено с кодом 2026-10-25 (после выпила Даром).

| Слой | Технология |
|------|-----------|
| Backend | Python 3.12 + FastAPI (async), зависимости через `uv` |
| ORM / БД | SQLAlchemy 2.0 (async) + asyncpg + PostgreSQL 16 |
| Миграции | Alembic; на проде применяются при старте backend (`backend/docker/start-api.sh`) |
| Mobile | React Native 0.85 + Expo SDK 56, dev-client (Expo Go не подходит: нативные MapKit и AppMetrica) |
| Сборки | EAS Build локально (`eas build --local`): AAB в Google Play, iOS в App Store / TestFlight, APK (профиль `preview`) — запасной путь: кнопка на лендинге появляется при заданном `VITE_APK_URL` (в репозитории лежит 0.1.0 от 29.07) |
| OTA | EAS Update (CDN Expo), `runtimeVersion = appVersion`, без подписи; процедура — [docs/operations/releasing.md](docs/operations/releasing.md) |
| Лендинг | Vue 3 SPA + Vite: главная-лента 2.0 (28.10, одна кнопка установки → `/get`, он разводит по устройству), цены и оплата доступа и примерок (`/pricing`, `/pay`), реферальная страница; `/darom`, `/zaberem`, `/mood` — 301 на главную |
| Админка | Vue 3 SPA + Vite: внутренняя CRM (D-49/D-50, учётки D-139) |
| Хранилище фото | Timeweb Cloud Storage (S3, РФ-резидент), minio в dev (D-06); раздача через прокси `uploads.` |
| Гео | Геолокация устройства → ближайший из 31 города; без разрешения — ручной выбор города. Город нужен погоде образа дня и ранжированию магазинов. Карта Yandex MapKit оставлена на будущее, без точек вещей |
| Фоновые задачи | ARQ + Valkey, две очереди (основная и `arq:queue:media`), запуск `python -m app.workers.run`: образ дня и утренний пуш, примерки (образ, сохранённое, вход), вырезка фона, ответы Нити, коллаж мудборда, анонсы, вкус ленты магазинов, снятие фидов и кадры, напоминания о доступе и сверка платежей, автопостинг, ретеншн |
| Realtime | WebSocket (FastAPI), между процессами — Valkey pub/sub: «Сегодня», примерка, Нить, мудборд, доступ и касса, анонсы |
| Кэш / брокер | **Valkey 8 (BSD-3)** — НЕ Redis 8+ (SSPL) (D-16): брокер задач, рейт-лимиты, буферы сигналов ленты магазинов |
| Vision и LLM | Anthropic: Нить (`STYLIST_PROVIDER`), распознавание вещи в Шкафу, проверка фото тела, порядок кадров Shop, стилист автопостинга; общие помощники vision — `services/moderation.py` (имя историческое, модерации вещей нет). Коллаж мудборда — Higgsfield (`MOOD_IMAGE_PROVIDER`). Зарубежные LLM разрешены (D-05), EXIF-strip до вызова, исходящие через KZ-прокси (`core/egress.py`) |
| Примерка и фон | fashn.ai (примерка, видео первого образа, пэкшот D-135); вырезка фона self-host ONNX `u2netp` |
| Магазины | Admitad (API + YML-фиды), 9 коннекторов в `backend/app/shop/` |
| Платежи | ЮKassa: доступ на 30 дней и пакеты примерок (D-55), `BILLING_ENABLED` и `ACCESS_PERIODS_ENABLED` выключены по умолчанию в коде; на iOS кассы в приложении нет (путь — бот) |
| Auth | Телефон + 4-значный код: SigmaSMS (код голосом, SMS запасным каналом), код в Telegram (D-73), демо-логин для ревью сторов; JWT access + refresh. CRM — пароль, учётки, инвайты и passkey (D-87, D-139) |
| Пуши | FCM HTTP v1 + APNs напрямую (D-129), `PUSH_PROVIDER=noop\|live`; согласие на пуши слито с трансграничным (D-131); RuStore Push нет |
| Бот | Telegram Bot API: касса и доступ, нуджи, код входа, служебные уведомления (D-65, D-73, D-88) |
| Аналитика | своя (`analytics_events`, D-34/D-60, отчёты в CRM) + AppMetrica в приложении (D-165) + Метрика и VK-пиксель на лендинге |
| Погода | OpenWeather (образ дня, D-116) |
| Мониторинг | UptimeRobot → `/health/deep`, Loki + Promtail (D-74) |
| Валидация | Pydantic v2 на бэке — источник правды; клиенты валидируют формы вручную (zod не используется) |
| Деплой | Coolify на Timeweb (РФ), каждый сервис отдельным ресурсом из своего Dockerfile; compose — эталон, до прода не доезжает |

**No monorepo shared package.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` — независимые проекты, каждый со своим менеджером зависимостей (uv, npm, pnpm, npm) и Dockerfile (где применимо). Общение только по HTTP + WebSocket, без compile-time шаринга типов. Контракт API дублируется вручную (Pydantic на бэке = источник правды, TS-типы на мобиле/лендинге/админке зеркалят его). **`frontend-admin/`** — внутренняя Vue-3 CRM: анонсы, пользователи, жалобы на Нить и мудборд, обратная связь, мудборд, магазины и карта категорий Shop, автопостинг, мода, аналитика, «Деньги», уведомления, учётки; вход по учёткам операторов (D-139), все `/admin/*` за `ModeratorUser`, часть — только супер-админу.

**Дистрибуция:** Google Play (`ru.swap.app`, живой с 08-2026, OTA-канал `play`), App Store и TestFlight. APK для Android без Google-сервисов — только если на лендинге задан `VITE_APK_URL` (`frontend-landing/src/lib/apk.ts`); по записи 31.08 в `config.py` APK с лендинга убран. Карточки RuStore нет.

---

## Требования РФ (проверять актуальность перед стартом — gate: `legal-advisor`)

1. **152-ФЗ:** ПД граждан РФ хранятся в РФ (Postgres и S3 в Timeweb). Трансграничная передача есть и оформлена согласиями пользователя по целям (`services/consent_gate.py`): Anthropic (Нить, распознавание вещей, проверка фото тела, кадры Shop), fashn.ai (фото тела для примерки и видео), Higgsfield (коллаж мудборда; фото лица — отдельная отметка), FCM и APNs, EAS, Telegram; опционально Gemini и OpenWeather (`core/egress.py`, D-05, D-131). Любой новый зарубежный сервис — gate `license-engineer` + `legal-advisor`.
2. **Обновления вне сторов:** OTA для JS (EAS Update) + плашка «Вышла новая версия» с переходом в стор для нативных изменений (`api/app_version.py`, `APP_UPDATE_*`).
3. **Ключ подписи Android** — `mobile/credentials.json` (в gitignore), сборка локальная; тот же ключ у Google Play. **Хранить как секрет, не в git.** Потеря = невозможность обновлять приложение.
4. **Пуши:** FCM и APNs напрямую (D-129), RuStore исключён. Тексты — константы (`services/push_copy.py`, `push_copy_2_0.py`), тихие часы 22:00–09:00 МСК.
5. **Юр-тексты после выпила Даром** (ToS, политика, согласия, правила сообщества, оферта, страница удаления аккаунта) ещё говорят о вещах, сделках и баллах: правятся одним юр-проходом волны 8 до релиза (`29-darom-removal.md`, шаг 2 п. 5).
6. **Shop и касса:** партнёрская ссылка — реклама (ФЗ-38): erid в ссылке и маркировка на карточке (`docs/research/shop-transition-2026-09-18/03-legal-gate.md`); лента — рекомендательная система по ст. 10.2-2 149-ФЗ (`backend/app/legal/recsys.md`); доступ и примерки продаются по оферте (`backend/app/legal/oferta.md`).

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
│   │   ├── api/                 # роутеры, тонкие; admin*.py — CRM
│   │   ├── services/            # бизнес-логика: today, wardrobe, look*, tryon*, access*, billing, stylist/, mood/, style*, shop_*, feed_profile, push*, consent_gate, account, referral…
│   │   ├── shop/                # SWAP Shop: registry.py, connectors/ (9 магазинов), networks/ (Admitad), sync.py
│   │   ├── workers/             # ARQ: run.py (две очереди), worker.py (задачи и кроны)
│   │   ├── ws/manager.py        # комнаты user:{id}, fanout через Valkey pub/sub
│   │   ├── legal/               # tos, privacy, pd-consent, community-rules, oferta, recsys
│   │   ├── ml/                  # веса u2netp для self-host вырезки фона
│   │   └── seed.py
│   ├── scripts/                 # отчёты и разовые скрипты: traction_dump, core_users_dump, feed_sim, darom_purge (день релиза)…
│   └── tests/                   # pytest
├── mobile/                      # React Native + Expo (npm)
│   ├── app.json · eas.json      # версия, runtimeVersion, профили сборок
│   └── src/
│       ├── navigation/          # RootNavigator, TabNavigator2 (Сегодня, Шкаф, +, Стиль, Магазины)
│       ├── screens/             # today, wardrobe2, shop2, style, stylist, access, profile, auth, onboarding2, consent, events, feedback, legal
│       ├── components/          # карточки ленты магазинов, шторки, ui-примитивы (через impeccable)
│       └── api/ · store/ (zustand) · ws/ · lib/ · types/ · theme.ts
├── frontend-landing/            # Vue 3 + Vite (pnpm): Home, GetApp, OpenApp, Legal, DeleteAccount, Pricing, Pay, PaySuccess, ReferralInvite; главная-лента целиком в pages/HomePage.vue
├── frontend-admin/              # Vue 3 + Vite (npm, :5174): страницы CRM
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

> Полная схема — `backend/app/models/`. Источник правды контракта — Pydantic-схемы в `backend/app/schemas/`. Таблицы Даром (`items`, `deals`, `points_transactions`, `favorites`, `chat_messages`, `promo_*`, `pickup_requests`, `user_blocks`, `user_reports` и др.) дропнуты миграцией m20 25.10; не искать и не воскрешать.

### Перечисления (ключевые; полный список — `models/enums.py`)

- Деньги: `CreditWallet` (`TRYON`, `LOOK`), `TryonCreditType`, `PaymentStatus`.
- Шкаф и образы: `WardrobeSourceType` (`OWN` / `SHOP_PRODUCT`), `BgStatus`, `WardrobeDisplayMode`, `WardrobeWarmth`, `LookSlot`.
- Shop: `ShopProductStatus` (`ACTIVE` / `UNMAPPED` / `HIDDEN` / `SOLD_OUT`), `ShopPlacement` (`MAIN` / `KIDS` / `BOTH`), `ShopCategoryMapStatus` (`AUTO` / `PENDING` / `MANUAL` / `IGNORED`), `ShopInteractionOutcome`; вкус — `TasteLane`, `TasteSeason`.
- `EventStatus` (D-49): `DRAFT` (в CRM, невидим) → `PUBLISHED` (виден юзерам своего города до `ends_at`) → `ENDED` (авто-переход воркером) / `CANCELLED` (админ). Terminal без обратных переходов.
- Прочее: `AutopostKind` (`daily_look`, `zodiac_look`), `ReferralStatus`, `MoodboardStatus`, `Feedback*`, `AdminAuditAction`.

### Модели (ключевые)

- `User` — `phone` (уникальный), `name`, `city` / `lat` / `lon`, `is_moderator`, `banned_until`, согласия по целям (ПД, гео, трансграничное, Telegram, фото лица для мудборда), фигура для примерки `tryon_model_key` (готовая или своё фото), `acq_*` (источник), `last_platform` / `last_app_version` / `last_app_seen_on` (D-161), `token_version`, `deleted_at` (мягкое удаление D-33).
- `Category` — `key`, `name`, `group_key` (атомарные подкатегории D-44), `size_scale` (D-52): каталог Shop и Шкафа.
- Шкаф — `WardrobeItem`, `Look`, `LookItem`, `WardrobeCustomCategory`, `WardrobeDrawerPref`; `TryOnResult`, `RenderCache`.
- Деньги и доступ — `Payment`, `TryonCredit` (журнал кредитов), `AccessPeriod` (оплаченные сроки доступа, m18–m19), `FreeGrant` (что номер уже получил бесплатно, ключ — HMAC номера).
- Нить и стиль — `StylistMessage`, `StylistMemory`, `StylistReport`, `StyleProfile`; мудборд — `MoodBuild`, `MoodReport`, `MoodboardApplication` (анкета `/mood`, на лендинге снята 28.10; ручки бэка за флагом).
- Shop — `ShopStore`, `ShopProduct`, `ShopSku`, `ShopCategoryMap`, `ShopFavorite`, `ShopSwipeLeft`, `ShopOutClick` (без человека, только `subid`), `ShopOutIntent` (человек без товара, сутки), `ShopInteraction`, `ShopView` ([docs/architecture/shop.md](docs/architecture/shop.md)); вкус — `UserCategoryTaste` / `UserStoreTaste` / `UserFeatureTaste`.
- `Event` (D-49, **admin-only** анонс офлайн-события) — `title`, `description?`, `city` (таргет), `address` + `lat` / `lon` (точные: публичная площадка), `starts_at` / `ends_at`, `cover_image?`, `status`, `created_by` → модератор. `EventSeen` — server-side seen-state: первый показ полноэкранный, потом плашка.
- Прочее — `DeviceToken`, `TelegramLink`, `Referral`, `AnalyticsEvent`, `Feedback`, `UserConsent`, учётки и аудит CRM. `DaromItemTransfer` / `DaromPurgeKey` — журнал переноса вещей Даром в Шкаф (m20), строки удаляет ретеншн через 30 дней.

---

## Деньги и доступ

> Любое изменение цен, пакетов, сроков доступа и бесплатных выдач — gate `product-manager` + `business-analyst` (HARD RULE #1). Спеки — `docs/research/new-accent-2026-10-13/05-subscription.md`, `24-wave6-spec.md`.

1. **Платное — доступ на 30 дней (Basic / Pro, без автопродления) и пакеты примерок.** Касса — ЮKassa (D-55); на iOS кассы в приложении нет (Apple 3.1.1), путь к оплате — Telegram-бот.
2. **Журналы, а не поля.** Кредиты примерок — append-only `tryon_credits` по кошелькам `TRYON` и `LOOK`; доступ — `access_periods`: тариф человека = период, в который попадает «сейчас», без статусов и кронов. Неверная строка не отменяется задним числом, только компенсирующей.
3. **Атомарность.** Мутация кредитов — в одной БД-транзакции с `pg_advisory_xact_lock(user_id)`, пересчётом остатка в локе и `idempotency_key ON CONFLICT DO NOTHING` (`services/billing_service.py`). Вебхук кассы и выдача срока доступа идемпотентны: один платёж — ровно один период.
4. **Цены — целые рубли**, `billing_products` в `config.py` = оферта (`scripts/check_prices.py`); на лендинге хардкода нет.
5. **Бесплатное** выдаётся один раз на номер (`free_grants`, переживает удаление аккаунта и псевдонимизацию). Числа бесплатных выдач — конфиг, в тексты не ставим.
6. **Баллов нет.** Линия Даром и её экономика удалены 25.10 (`29-darom-removal.md`); рефералка работает без награды.

---

## Realtime / WebSocket архитектура

1. Один WS-эндпоинт `/ws`, JWT в handshake (с проверкой `token_version`) → подключение в персональную комнату `user:{id}`. Между процессами (API и воркер) события идут через Valkey pub/sub (`ws/manager.py`).
2. Сервер → клиент: «Сегодня» (`today:*`), примерка (`look:tryon_step` / `partial` / `done` / `failed`), Нить (`stylist:*`), коллаж мудборда (`mood:progress` / `ready` / `failed`), доступ и касса (`access:*`, `billing:credited` / `refunded`), анонсы (`event:published` / `updated` / `cancelled` / `ended`), ответ поддержки (`feedback:replied`, D-128). Событий `deal:*`, `item:*`, `interest:*` нет.
3. Индикатора набора нет.
4. Когда приложение закрыто, ключевые события дублируются пушами (FCM / APNs, D-129).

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
| `valkey` | `valkey/valkey:8` | брокер, лимиты, сигналы ленты |
| `logs` | Loki + Promtail | хранение 30 дней ([monitoring.md](docs/operations/monitoring.md)) |

TLS держит Traefik Coolify; `uploads.` — прокси к S3; свой GeoDNS и foreign-edge для пользователей под VPN (D-64, `config/geodns/`); исходящие к зарубежным API — KZ squid поверх WireGuard ([egress-proxy.md](docs/operations/egress-proxy.md)). `mobile/` в Coolify не входит: EAS Build локально → сторы, OTA — EAS Update. Dev: `docker-compose.dev.yml` поднимает только инфру (postgres, valkey, minio); backend и worker разработчик гоняет на хосте (`uvicorn --reload`, `python -m app.workers.run`).

---

## Notes for Claude Code

1. **No shared package, no shared types.** `backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/` независимы. Pydantic-схемы на бэке — источник правды контракта; TS-типы на мобиле/лендинге/админке зеркалят их вручную; при смене контракта правим обе стороны в одном PR.
2. **Backend-валидация авторитетна.** Pydantic v2 в `backend/app/schemas/` — источник правды. Клиенты валидируют формы только для UX (zod в проекте нет).
3. **NestJS-наследия нет** — это FastAPI. Контроллеры (роутеры) тонкие, вся бизнес-логика в `services/`.
4. **Деньги — журналы, не поля.** Остаток кредитов — `Σ tryon_credits` по кошельку, доступ — `access_periods`. Любая мутация — append-only строка с `idempotency_key` внутри БД-транзакции (см. «Деньги и доступ»).
5. **Цены и кредиты — целые числа** (integer), без float. Цены — целые рубли (`billing_products` в `config.py` = оферта, сверяет `scripts/check_prices.py`).
6. **Баллов, вещей Даром и сделок в коде нет** (выпил 25.10). Старые D-решения про них (D-01, D-02, D-07, D-18, D-97, D-150 и др.) — история, не правила.
7. **Геолокация (D-03).** Точка устройства привязывается к ближайшему из 31 города (`services/geo.py`). Нет разрешения → ручной выбор города. Город — для погоды образа дня и ранжирования магазинов. Геолокация — ПД: отдельная цель в согласии.
8. **Время — UTC** в БД везде, конверсия на отображении.
9. **Используй БД-транзакции** (async SQLAlchemy) для всего, что трогает несколько таблиц (особенно деньги, доступ и переходы статусов).
10. **Идемпотентность.** Вебхуки ЮKassa (`/billing/webhook/{secret}`) и Telegram (`/tg/webhook/{secret}`), начисления кредитов и выдача срока доступа — идемпотентны; каждая строка журнала кредитов несёт `idempotency_key`.
11. **Рейт-лимиты** — `core/ratelimit.py` (Valkey): вход по коду, вещи в Шкаф, фото фигуры, примерки и образ дня, распознавание, мудборд и анкета, обратная связь, действия в ленте магазинов, рефералка, автопостинг.
12. **Формат ошибок** — единый: `{ "error": str, "message": str, "status_code": int }` плюс необязательный `details` (`core/errors.py`). На клиенте `ApiError` зеркалит форму.
13. **Пагинация** — offset для каталогов и истории (`?page=1&limit=20`), cursor (keyset) для Шкафа и ленты.
14. **Фото** — resize (1200px, фото в Нити 1600px) + EXIF/GPS-strip на бэке перед заливкой в **Timeweb Cloud Storage** (S3-совместимое, D-06; minio в dev). До 8 МБ (`max_photo_bytes`). Бакет выбирается префиксом ключа: `wardrobe/`, `tryon-model/`, `avatars/`, `chat/` — приватные.
15. **Auth** — телефон + 4-значный код, JWT (access + refresh с ротацией). `SMS_PROVIDER` = `dev` | `sigma`; прод — Sigma (код голосом, SMS запасным каналом; D-11 решён). `SMS_DEV_MODE` показывает код над инпутом только в dev, прод-гард это запрещает (иначе обход аутентификации). Запасной канал — код в Telegram (D-73).
16. **152-ФЗ** — ПД в РФ-облаке (Timeweb). Трансграничная передача (Anthropic, fashn.ai, Higgsfield, FCM/APNs, EAS, Telegram) идёт только по согласию пользователя на свою цель (D-05, D-131, `consent_gate`). Любой новый SaaS/OSS — gate `license-engineer` (как уведомление).
17. **OTA + плашка обновления.** JS — через EAS Update; нативные изменения — новая сборка, плашка «Вышла новая версия» ведёт в стор. Перед любым OTA — [releasing.md](docs/operations/releasing.md) и preflight (HARD RULE #4).
18. **Ключ подписи Android** — `mobile/credentials.json`, секрет, НЕ в git. Потеря = невозможность обновлять приложение.
19. **CI — каждая сторона независимо** (`.github/workflows/ci.yml`): `backend` (ruff + mypy + pytest), `mobile` (lint + tsc + jest + проверка, что в iOS-бандле нет кассы), `landing`, `admin`.
20. **Решения** — `docs/DECISIONS.md` (D-01…D-185) и D-0.x Shop в роадмапе эпика; решения SWAP 2.0 — в README и спеках волн `docs/research/new-accent-2026-10-13/`. Закрыты, в частности: SMS-шлюз (D-11 → Sigma), пуши (D-129). Открытое — `docs/TECHDEBT.md` и §7 роадмапа Shop. В коде ссылаться на ID решения (`# D-07`), не хардкодить молча.
