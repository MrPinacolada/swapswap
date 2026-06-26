# SWAP — Sprint Roadmap

> Источник: voltagent-biz approval gate (product-manager · business-analyst · legal-advisor · ux-researcher · license-engineer) → synthesis. Вердикт: **APPROVED TO BUILD with mandatory scope discipline** (все 5 линз — `approve_with_changes`, ни одна не заблокировала концепт).
> Решения, на которые ссылаются спринты, — в [docs/DECISIONS.md](docs/DECISIONS.md) (D-01…D-16). Процесс закрытия спринта — HARD RULE в [CLAUDE.md](CLAUDE.md): **оба** sign-off'а (`tester` + `security-reviewer`) обязательны.

## Headline scope decision

Sprint 1 — лазерный фокус на **ядре ликвидности**: `upload → moderate → swipe → interest → giver chooses → confirm handover → settle points`. **Points ledger** (append-only, signed-integer, per-user advisory-lock atomicity, idempotency keys) — first-class blocker-gated подсистема с первого дня. Нейромодерация — за абстракцией (`StubModerationProvider`), чтобы петля была тестируема сразу; реальный модератор (зарубежный LLM допустим на старте, D-05; RF-резидент — цель харденинга) подключается в Sprint 7.

**Cut из MVP (defer → Этап 2 / post-validation):** rating polish (MVP = completion-rate + bio + deal-count), radius-picker/heatmaps (district binary), геймификация/стрики/бейджи, реферальная программа, докупка баллов (требует **отдельного** legal-gate).

**Owner-overrides (после первичного gate, см. [docs/DECISIONS.md](docs/DECISIONS.md)):** D-01 бонус→9 · D-02 цены ×3 + **состояние двигает цену** · D-03 гео-трекер обязателен (раздача по району) · D-05 зарубежный LLM-модератор разрешён на старте (legal — за владельцем) · D-06 хранилка = Timeweb · D-10 push — **в самый конец (Sprint 8)** · D-11 SMS на HOLD, dev — код над инпутом.

**Launch-prereq (юр-блок, частично за владельцем):** 4 юр-документа + 152-ФЗ consent (гео/телефон) + Roskomnadzor ст.22 filing + «баллы — не валюта» (D-14). Push-инверсия (RuStore-primary) — больше не ранний prereq, перенесена в Sprint 8 (D-10). Legal по зарубежному LLM — на владельце (D-05).

---

## Sprint статусы

| #  | Спринт                                                | Статус   | tester | security |
| -- | ----------------------------------------------------- | -------- | ------ | -------- |
| 1  | Foundation: repos, auth, points core, CI              | 🟢 closed | ✅     | ✅       |
| 2  | Items + moderation stub + S3 + feed scaffold          | 🟢 closed | ✅     | ✅       |
| 3  | Swipe → Interest → HOLD (state machine)               | 🟢 closed | ✅     | ✅       |
| 4  | Giver chooses → Deal → mass-release atomicity         | ⚪ planned | —      | —        |
| 5  | Deal chat + confirm settlement + ratings              | ⚪ planned | —      | —        |
| 6  | Expiry workers + cancellation + balance hygiene       | ⚪ planned | —      | —        |
| 7  | Real neuro-moderation + legal docs (без push)         | ⚪ planned | —      | —        |
| 8  | Analytics + seed + EAS/OTA + **push (в самый конец)** | ⚪ planned | —      | —        |

Легенда: 🟡 в работе · ⚪ planned · 🟢 closed (оба sign-off'а получены).

---

## Sprint 1 — Foundation: repos, auth, points core, CI

**Goal.** Поднять три независимых проекта (backend/mobile/landing), SMS-авторизацию, append-only points-журнал с пуленепробиваемым инвариантом баланса, миграции и CI — хребет, на который вешается всё остальное.

**Scope**
- Скаффолд трёх проектов: backend (FastAPI async + SQLAlchemy 2.0 + asyncpg + Alembic), mobile (RN + Expo), landing (Vue 3 + Vite). Раздельные пакетные менеджеры/Dockerfile, без shared package.
- `docker-compose.dev.yml`: postgres:16-alpine, **valkey:8-alpine (BSD-3, НЕ Redis 8+ SSPL — D-16)**, minio (dev S3).
- Alembic-миграции: `User` (phone, name, avatar, city, district, lat/lon, rating, consent_given_at, consent_version, created_at), `Category` (base_price_points), `PointsTransaction` (user_id, type enum, **signed** amount, related_item_id, **idempotency_key UNIQUE**, created_at).
- SMS-auth: `POST /auth/request-code`, `POST /auth/verify`. **D-11 (SMS на HOLD):** `DevSmsProvider` за `SmsProvider`-интерфейсом — реальные SMS не шлём, код возвращается/показывается **над инпутом** (флаг `SMS_DEV_MODE`, в prod off). SLA-логика готова к реальному шлюзу: код 10 мин, rate-limit 3/phone/24h, max 5 verify → 30-мин lockout, resend 60s countdown. `SIGNUP_BONUS` ровно один раз на номер.
- `points_service.py` — обязательный паттерн атомарности: serializable txn + `pg_advisory_xact_lock(user_id)` + баланс пересчитывается как `SUM(amount)` внутри лока + reject если post-mutation баланс < 0 + `INSERT … ON CONFLICT(idempotency_key) DO NOTHING`. Знаковая конвенция (D-07): `SIGNUP_BONUS/RELEASE/CREDIT` положительные, `HOLD` отрицательный; `DEBIT` исключён из success-path MVP.
- `GET /points/balance`, `GET /points/transactions`, `GET /users/me`, `GET /categories` (seed по D-02: base ×3 + condition-factor в расчёте цены).
- JWT issuance + auth middleware; `SmsProvider`-интерфейс (`DevSmsProvider` сейчас, реальный RF-шлюз позже — D-11).
- `.github/workflows/ci.yml`: matrix backend (ruff+mypy+pytest) | mobile (lint+tsc) | landing (lint+build).
- `test_points_service.py` с первого дня: `concurrent_hold_prevents_negative_balance` (10 параллельных свайпов, balance ровно на одну вещь → ровно 1 успех), `signup_bonus_issued_once`, `balance_formula_consistency` (система нетит в ноль кроме SIGNUP_BONUS/CREDIT).

**Exit criteria**
- Пользователь запрашивает код (dev: виден над инпутом), верифицируется, получает **9-балльный** `SIGNUP_BONUS` (D-01), `GET /points/balance` = 9.
- Все concurrency + idempotency + signup-once + zero-sum тесты зелёные в CI на каждом коммите.
- Баланс **никогда** не хранится колонкой; каждое чтение — `SUM(PointsTransaction)`.
- CI зелёный на всех трёх джобах; valkey (не Redis 8+) запинён.
- **tester + security-reviewer sign-off** (secrets handling, SMS rate-limit, JWT, корректность advisory-lock).

**Skills:** `engineering-skills:senior-backend` · `:tdd-guide` · `:senior-devops` · `:senior-security`

**✅ Closed 2026-06-26.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy strict · pytest 15/15` зелёные против реальных Postgres+Valkey; e2e auth-смоук (request-code → verify → bonus 9 → balance 9, replay → code_expired); mobile `tsc · eslint` зелёные; все exit-criteria выполнены.
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. 3 LOW (не блокеры): negative-`limit` clamp — **применён**; 4→6-значный SMS-код — отложен в Sprint 7 (с реальным шлюзом, D-11); DB pool-ceiling — отложен в Sprint 2.

---

## Sprint 2 — Items + moderation stub + S3 + feed scaffold

**Goal.** Дать заливать вещи в RF-резидентный S3, прогонять их через сменяемую абстракцию модерации (stub авто-аппрувит), чтобы петля была тестируема, и отдавать базовую гео-фильтрованную ленту.

**Scope**
- `Item` + миграции: owner_id, type (giveaway active; barter/sale reserved), category_id, condition, **price_points = round(base × condition_factor)** (снимок после модерации, D-02), photos[], title, description, status (PENDING→ACTIVE→RESERVED→HANDED_OVER / REJECTED), rejected_reason, resubmit_count, geo, created_at.
- S3: **интерфейс Timeweb Cloud Storage** (minio в dev, D-06). EXIF/GPS-strip + resize до 1200px по длинной стороне **до** заливки; max 5 фото, max 8 МБ каждое.
- Модерация за `ModerationProvider`-интерфейсом. MVP — `StubModerationProvider` (auto-approve + эвристики: формат JPG/PNG, размер, aspect 0.66–1.5). **D-05: реальный модератор может быть зарубежным LLM (legal — за владельцем)**; провайдер должен классифицировать **состояние** (двигает цену). ARQ-воркер на valkey; карточка «На проверке — обычно меньше минуты».
- `POST /items`, `GET /items/{id}`, `GET /items/feed` (district + 1-neighbor по гео-трекеру D-03, исключает свои + уже свайпнутые).
- `GET /categories` seed (D-02, **только гардероб**, base ×3): ACCESSORIES=3, TOPS_BOTTOMS=6, KIDSWEAR=6, DRESSES=9, FOOTWEAR=9, BAGS=9, OUTERWEAR=12. Condition-factor NEW 1.6 / GOOD 1.15 / FAIR 0.8.
- `REJECTED→PENDING` re-submit, max 2 попытки.
- Mobile: экран загрузки, MyItems с pending-состоянием, базовый рендер ленты.

**Exit criteria**
- Заливка вещи → ARQ-задача модерации → ACTIVE → появляется в ленте чужого района, EXIF снят, resize сделан.
- Stub инжектится через интерфейс; смена провайдера не трогает call-site.
- Re-submit REJECTED работает до 2 раз; 3-й заблокирован.
- Лента исключает свои вещи и прошлые свайпы; уважает district-фильтр.
- **tester + security-reviewer sign-off** (валидация загрузки, приватные S3 ACL, SSRF/file-type abuse, проверка EXIF-strip).

**Skills:** `engineering-skills:senior-backend` · `:senior-frontend` · `mobile-design` · `:senior-security`

**✅ Closed 2026-06-26.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy strict · pytest 40/40` зелёные против реального Postgres+Valkey; live give→feed смоук (upload EXIF-JPEG → PENDING+enqueue → **stored 1200px, 0 EXIF-тегов** → ACTIVE → виден из чужого района, свою не видит); resubmit #1/#2 → 200, #3 → 422, без лишней строки Item; pricing-матрица D-02 (NEW 1.6 / GOOD 1.15 / FAIR 0.8, целочисленный half-up); Sprint 1 регрессия 15/15; mobile `tsc · eslint` зелёные; dev auto-login harness (`mobile/src/dev.ts` с захардкоженным JWT) **удалён**, дефолт — реальный Phone/Code-флоу. «Already-swiped»-исключение корректно отложено в Sprint 3 (нет Interest-модели до Sprint 3 — by design).
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. Названная exit-поверхность (валидация загрузки, приватные S3 ACL, SSRF/file-type, EXIF-strip) — вся PASS; `url()` http-passthrough — **не** SSRF (сервер не фетчит, prod-ключи всегда UUID). Не блокеры → backlog Sprint 3 (где уже трогаем `/items` + добавляем `CurrentUser`-scoping):
  - **MEDIUM** IDOR/unauth-read на `GET /items/{id}` (`api/items.py:155`) — нет `CurrentUser`, отдаёт чужие PENDING/REJECTED по перебору id → добавить auth + visibility-scope (ACTIVE или owner).
  - **MEDIUM** geo self-assertion (`api/items.py:61-63`) — клиент сам задаёт `district`/`lat`/`lon` → выводить из `owner` / валидировать против allowed-set; клампить lat∈[-90,90], lon∈[-180,180].
  - **LOW** `description` без max-length (storage-DoS) → cap (~2000); upload без throttle → влить в Sprint 3 rate-limiter.

> UX-polish долги (не блокеры, в Sprint 3): feed/MyItems — 3 skeleton-карточки вместо спиннера (F-09/F-12); geo-denied баннер + district-picker (F-07/F-08); client-side copy для >8МБ / неподдерж. формата (U-02/U-03); mobile resubmit-флоу для REJECTED.

---

## Sprint 3 — Swipe → Interest → HOLD (state machine)

**🟡 Start gate (HARD RULE #1) — APPROVED to build (2026-06-26).** `product-manager` + `business-analyst` + `ux-researcher` → все `approve_with_changes`. UX-спека: [docs/ux/sprint-3-swipe-interest.md](docs/ux/sprint-3-swipe-interest.md) (acceptance S-/B-/I- + carried F-/U-). **Решения, зафиксированные на гейте:**
- Отдельная таблица `SwipeLeft (user_id, item_id, created_at)` — НЕ статус Interest (чистое разделение).
- Отмена интереса: `POST /interests/{id}/cancel` (action-verb, как `/choose`, `/confirm`).
- Гео при создании Item: `district` всегда из `owner.district`; client `lat`/`lon` опц. + серверный clamp lat∈[-90,90]/lon∈[-180,180].
- `held` = `ABS(Σ HOLD где related Interest=ACTIVE)` (JOIN-based, `# D-07`); `available` = `Σ amount`. `GET /points/balance` → `{available, held}`.
- `InsufficientPoints` контракт меняется **400 → 422** (синхронно правим `test_points_service.py`).
- Rate-limit (D-04) параметры — поля `Settings` (тюнинг без миграции); swipe-rate новый, upload-throttle переиспользует ту же утилиту. Re-interest разрешён сразу — глобальный тормоз = rate-limit, не per-item lockout.
- Rating-visibility (слой 3 антибота) = placeholder; полная логика в Sprint 5 (никакой rating-работы в Sprint 3).
- WS `ws/manager.py` + `api/ws.py` создаются с нуля, mount в `main.py`; JWT на handshake, close 4001 при невалидном.

**Goal.** Связать right/left-свайп с атомарным HOLD-on-interest, 4-слойную антибот-защиту и Interest-state-machine с partial unique index, разрешающим повторный интерес после отмены.

**Scope**
- `Interest`: status (ACTIVE/CHOSEN/REJECTED/CANCELLED), created_at. Partial unique index `(item_id, user_id) WHERE status IN ('ACTIVE','CHOSEN')` — разрешает re-interest после CANCELLED/REJECTED.
- `POST /swipes/right`: balance pre-check внутри advisory-locked serializable txn, append HOLD (negative), create Interest ACTIVE — атомарно. 422 «нужно N баллов, у тебя M» при нехватке.
- `POST /swipes/left`: persist skip, вещь больше не показывается.
- Антибот (4 слоя): (1) points-as-brake, (2) hold-on-active-interest, (3) rating-видимость (placeholder), (4) Valkey sliding-window — 20 right/user/час + burst 10/5мин + 100/IP/час (D-04). Тюнинг без миграции.
- WS `/ws`: `interest:created` владельцу («N человек хотят твою вещь»).
- Mobile: двухстрочный header баланса «[N] доступно / [M] заморожены» + tooltip когда available=0.
- **Перенос из Sprint 2 (security/UX harden, sign-off-находки):** auth + visibility-scope на `GET /items/{id}` (отдаём только ACTIVE или вещь owner'а — IDOR-фикс); серверная деривация/валидация гео при создании Item (`district` из `owner` / allowed-set, `lat`∈[-90,90] / `lon`∈[-180,180] — geo self-assertion); cap `description` (~2000, storage-DoS); upload-throttle вливается в этот же valkey rate-limiter. UX: feed/MyItems skeleton-загрузка вместо спиннера (F-09/F-12), geo-denied баннер + district-picker (F-07/F-08), client-side copy для >8МБ / неподдерж. формата (U-02/U-03).

**Exit criteria**
- Right-свайп холдит баллы атомарно; нехватка → 422 с точным copy; header показывает available vs held.
- Два параллельных right-свайпа при balance=2 → ровно один HOLD.
- Rate-лимиты через valkey sliding-window; left-свайп навсегда фильтрует вещь.
- Владелец получает WS `interest:created` в реалтайме.
- Перенос из Sprint 2 закрыт: `GET /items/{id}` требует auth + не отдаёт чужие PENDING/REJECTED по перебору id; гео при создании Item не задаётся клиентом произвольно; `description` ограничен по длине.
- **tester + security-reviewer sign-off** (обход rate-limit, WS-auth на handshake, IDOR на swipe- **и** item-эндпоинтах, geo-tamper).

**Skills:** `engineering-skills:senior-backend` · `:senior-frontend` · `:tdd-guide` · `:senior-security`

**✅ Closed 2026-06-26.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy strict · pytest 60/60` зелёные против реального Postgres+Valkey; все 5 exit-criteria PASS + независимый ledger-смоук (5-way concurrent right-swipe при balance=одна вещь → ровно 1 HOLD, баланс не уходит в минус; cancel → RELEASE, held→0; re-interest → новый distinct HOLD, не съеден идемпотентностью); Sprint 1+2 регрессия зелёная; mobile `tsc · eslint` зелёные; dev auto-login harness (`mobile/src/dev.ts`) **удалён**, дефолт — реальный Phone/Code; owner-amendment (баланс не на ленте, в Профиле) подтверждён.
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. Ledger race-safe (advisory-lock + recompute-in-lock + dual-axis идемпотентность hold/release), WS-auth на handshake (close 4001), IDOR на cancel/get-item закрыт (404), gen-секреты чисты. **Обе перенесённые Sprint 2 MEDIUM-находки ЗАКРЫТЫ:** IDOR на `GET /items/{id}` + geo self-assertion. 4 LOW (не блокеры) → backlog: (1) uvicorn `--proxy-headers --forwarded-allow-ips` для per-IP rate-limit (Sprint 8 deploy); (2) WS token-in-query → subprotocol/first-frame при чате (Sprint 5); (3) two-phase sliding-window may over-admit (acceptable, ledger-lock независимо блокирует overdraft); (4) `Field(gt=0)` на `item_id` (cosmetic).

> **Перенос в Sprint 4** (mobile-UX долги из UX-спеки, бэк-контракт не нарушают — естественно ложатся на interest/deal-экраны): «Мои заявки» + cancel-UI (эндпоинт `/interests/{id}/cancel` готов + покрыт тестами); WS-пейлоад `item_title` + `interest_count` и поле `interest_count` в `GET /items/mine` (нужно ChooseReceiver, I-01/I-09); rate-limit/stale-422/network тосты на свайпе (S-12/S-14/S-15); InsufficientSheet — копи «Нужно [N] баллов» + D-14 «баллы не деньги» (S-04/S-07/§3.3); geo sticky-banner + pre-prompt и inline file-validation копи (F-07/U-02/U-03).

---

## Sprint 4 — Giver chooses → Deal → mass-release atomicity

**Goal.** Реализовать самую сложную атомарную операцию — отдающий выбирает одного получателя, все прочие холды освобождаются в одной транзакции, создаётся Deal и открывается чат.

**Scope**
- `GET /items/{id}/interests`: список заинтересованных с мини-профилем (avatar, name, bio-однострочник, completion-count, distance).
- `POST /interests/{id}/choose`: `SELECT FOR UPDATE` на Item, re-check status==ACTIVE (иначе 409), атомарно: выбранный Interest→CHOSEN, все прочие ACTIVE→REJECTED + RELEASE каждому, Item→RESERVED, create Deal (AGREED), open chat. Unique[item_id] на Deal как финальная сетка.
- `Deal`: item_id, giver_id, receiver_id, status (AGREED→HANDED_OVER/CANCELLED), chat_id, confirmed_at, created_at.
- Bio-поле в онбординге: опциональное «О себе в одной строке» (max 60) → `User.bio`.
- WS: `interest:chosen` / `interest:rejected` соответствующим юзерам.
- Mobile: `ChooseReceiverScreen` (avatar + name + bio + «X сделок» + distance).

**Exit criteria**
- Отдающий выбирает одного; все прочие интересы REJECTED, холды RELEASED атомарно; Deal создан; вещь RESERVED.
- Два параллельных choose → ровно один Deal, второй чисто 409 (не 500).
- Экран выбора показывает гуманизирующие trust-сигналы (avatar/name/bio/deal-count), не голое число рейтинга.
- **tester + security-reviewer sign-off** (только владелец может выбирать, атомарный mass-release проверен, обработка гонок).

**Skills:** `engineering-skills:senior-backend` · `:adversarial-reviewer` · `:senior-frontend` · `:senior-security`

---

## Sprint 5 — Deal chat + confirm settlement + ratings

**Goal.** Single-party giver-confirms расчёт (CREDIT отдающему, HOLD — постоянный дебет получателя), идемпотентный confirm, чат сделки и прозрачный completion-rate рейтинг.

**Scope**
- `ChatMessage` + WS chat-события; `GET` сообщений сделки; чат открывается на Deal AGREED.
- `POST /deals/{id}/confirm`: `SELECT FOR UPDATE` Deal, check status==AGREED, append CREDIT (+price_points) отдающему с idempotency_key `deal:{id}:credit`, set Item→HANDED_OVER, Deal→HANDED_OVER, update ratings — в одной serializable txn. Второй вызов — идемпотентный 200 no-op. HOLD получателя остаётся постоянным дебетом (без отдельной DEBIT-строки) (D-07, D-12).
- UX confirm: отдающий тапает «Я отдал» = единственный триггер расчёта. Получатель опционально подтверждает за 48h (разблокирует рейтинг). Нет подтверждения за 48h → авто-закрытие HANDED_OVER, рейтинг получателя нейтральный.
- Рейтинг (D-13): `(completed_deals / total_chosen) × 5.0`, floor 4.0 для <3 сделок, no-show −0.5 (floor 1.0). Показ «X.X (N сделок)».
- `GET /deals` (мои как giver и receiver).

**Exit criteria**
- Отдающий подтверждает один раз → CREDIT, вещь HANDED_OVER; двойной confirm → ровно одна CREDIT-строка.
- Чат сделки в реалтайме; рейтинг вычислен и показан с числом сделок.
- E2E-петля закрывается: upload→moderate(stub)→swipe→hold→choose→confirm→баллы рассчитаны корректно, журнал нетит в ноль.
- **tester + security-reviewer sign-off** (идемпотентность под retry, авторизация чата scoped к участникам сделки, защита рейтинга от подделки).

**Skills:** `engineering-skills:senior-backend` · `:tdd-guide` · `:senior-frontend` · `:senior-security`

---

## Sprint 6 — Expiry workers + cancellation + balance hygiene

**Goal.** Закрыть пробелы гигиены баланса — истечение холда/интереса, отмена сделки с возвратом вещи в ACTIVE, правила баллов/рейтинга при отмене.

**Scope**
- `workers/expiry.py` ARQ-cron: HOLD авто-release через 72h после ACTIVE если нет choose → Interest→CANCELLED + RELEASE + WS `interest:expired`. Interest EXPIRED через 7 дней (D-08).
- Deal no-action timeout: авто-отмена через 7 дней после создания; push-предупреждение на 5-й день.
- Правила отмены (D-09): giver отменяет → receiver RELEASE, no CREDIT, giver −0.1; receiver отменяет → RELEASE, no CREDIT, receiver −0.05; авто-отмена (нет активности чата 48h) → RELEASE обоим, без штрафа если был чат. **Zero CREDIT** на любой отмене (анти cancel-farming).
- RESERVED→ACTIVE откат при отмене: вещь возвращается в ленту, прежние ACTIVE-интересы восстановлены с сохранёнными холдами — защищает 72h-метрику.
- Удаление вещи при активном интересе → авто-reject всех + RELEASE всех холдов.
- Giver-nudge push: через 24h после появления интересов без choose.

**Exit criteria**
- Expiry-воркер освобождает холды на 72h и восстанавливает ликвидность ленты; баллы не зависают навсегда.
- Отменённая сделка возвращает вещь в ACTIVE с восстановленными интересами; правила рейтинга/баллов применены по матрице.
- Zero CREDIT подтверждён на каждом пути отмены (cancel-farming заблокирован).
- **tester + security-reviewer sign-off** (идемпотентность воркера, no double-release, time-based race safety).

**Skills:** `engineering-skills:senior-backend` · `:tdd-guide` · `:senior-security`

---

## Sprint 7 — Real neuro-moderation + legal docs (push — в Sprint 8)

**Goal.** Заменить stub на реальный модератор (D-05: можно зарубежный LLM, legal — за владельцем; RF-резидент — цель харденинга), выпустить 4 юр-документа + consent-гейты. **Push здесь НЕ делаем — перенесён в Sprint 8 (D-10).**

**Scope**
- Реальный `ModerationProvider` (зарубежный LLM-vision допустим на старте, D-05; RF-резидент Yandex Vision / self-hosted — цель): классификация **категории + состояния** (состояние двигает цену!) + скрининг запрещёнки. p90 < 60s, p99 < 5min. Ручная очередь для <80% уверенности (~5–10%, особенно по состоянию). EXIF/GPS-strip **до** вызова.
- 3 enumerated reject-причины: «Фото не показывает предмет» / «Предмет не соответствует категории» / «Содержимое не разрешено»; WS `item:moderated` на смену статуса.
- 4 юр-документа: Политика конфиденциальности, Пользовательское соглашение (information-intermediary + no-warranty + ЗоЗПП disclaimer + ст.572 ГК), Правила сообщества (banned-list: оружие/наркотики/Rx-лекарства/алкоголь/табак/контрафакт/18+/санкционка), Согласие на обработку ПД.
- Consent-гейты на PhoneScreen: PD-consent (**гео-трекер** + телефон, unchecked default) + age-18 + ToS; хранить consent_given_at + consent_version. Landing DownloadPage: «Устанавливая приложение, вы соглашаетесь с Политикой конфиденциальности».
- Non-monetary framing баллов в ToS + footer истории; UI «баллы активности», никогда «кошелёк/счёт/деньги» (D-14).
- Roskomnadzor ст.22 152-ФЗ notification подан (pre-launch).

**Exit criteria**
- Реальные фото идут через выбранный модератор; EXIF снят до модерации; low-confidence (вкл. состояние) → ручная очередь.
- Все 4 документа опубликованы; consent (гео+телефон) + age + ToS блокируют регистрацию до принятия; consent версионируется server-side.
- Roskomnadzor filing подан; формулировки «баллы — не валюта» на месте.
- **tester + security-reviewer + legal-advisor sign-off** (banned-list энфорсится, аудит consent, гео-consent корректен). *Примечание: trans-border по LLM — сознательно принят владельцем (D-05).*

**Skills:** `engineering-skills:senior-ml-engineer` · `:senior-computer-vision` · `:senior-backend` · `:senior-security`

---

## Sprint 8 — Analytics funnel + seed supply + EAS/OTA + push (финал)

**Goal.** Инструментировать 5 воронок ликвидности, построить cold-start seed-план, захардить дистрибуцию APK (EAS Build + self-hosted OTA на RF-облаке) и **последним шагом — подключить push** (D-10, «в самый конец»).

**Scope**
- 5 funnel-событий: (1) sms_sent→sms_verified по carrier; (2) feed_loaded→swipe_right_attempted→success/blocked_no_points по номеру сессии; (3) interests_received→receiver_chosen (latency p50/p90 отдающего); (4) deal_created→giver_confirmed (latency + drop); (5) item_uploaded→active/rejected (pass-rate + retry).
- 72h-liquidity cohort dashboard по city + signup-day + initial-item-count; ежедневно 2 недели, потом еженедельно.
- Cold-start seed: 50–100 командных вещей по районам (одежда/быт/книги/электроника), expire day-7; набрать 20–30 early-access тестеров (женщины 25–45, локальные).
- Left-swipe recovery: последние 10 left-свайпов хранятся 72h, вкладка «Пропущенные», one-tap reclaim с balance-check.
- EAS Build cloud для APK (только build-time data, без ПД); keystore как EAS secret, бэкап out-of-band, никогда в git. Self-host Expo Updates через expo-open-ota/xavia-ota (MIT) на RF-облаке + RF CDN, с expo-updates code signing.
- **Push (D-10, финальный шаг): RuStore Push SDK PRIMARY + FCM data-only fallback** (payload = тип-события + entity-id, без ПД; контент тянется с RF-бэка). События: `interest:created`, `interest:chosen`, deal-nudge. До этого момента всё работало через in-app WS.
- Landing (Vue 3) страница загрузки APK завязана на подписанный APK + privacy-ссылку.
- Онбординг-интерстишл: 2 скиппабельных экрана, объясняющих петлю баллов до первой ленты.

**Exit criteria**
- Все 5 funnel-событий эмитятся с первого дня альфы; 72h-liquidity cohort dashboard живой и сегментирован по городу.
- Seed-supply живой по районам; 20–30 тестеров онбордированы; качественный cold-start фидбек собран.
- OTA отдаётся с RF-резидентного self-hosted эндпоинта с code-signing; keystore защищён out-of-band; подписанный APK скачивается с лендинга.
- Push доставляет (RuStore primary), FCM-fallback несёт ноль ПД.
- **tester + security-reviewer + license-engineer sign-off** (OTA RF-резидент, keystore handling, push без trans-border ПД, MIT-лицензии чисты).

**Skills:** `engineering-skills:senior-data-scientist` · `:senior-devops` · `:senior-frontend` · `:senior-security`

---

## Риски (из gate, полностью — в [docs/DECISIONS.md](docs/DECISIONS.md#риски))

1. **HIGH** — дрейф баланса/double-credit/negative из гонок (ledger IS the product). Митигейт: D-07 + advisory-lock паттерн + `test_points_service.py` как merge-blocker с 7 кейсами.
2. **HIGH→accepted(part)** — trans-border ПД. Хранилка/SMS — RF (D-06/D-11), push отложен (D-10). **Зарубежный LLM-модератор — риск сознательно принят владельцем (D-05, «легал за мной»)**; митигейт-харденинг (RF Vision) — позже, не блокер.
3. **HIGH** — запуск без юр-фундамента (ст.13.11 КоАП). Митигейт: 4 документа + consent (вкл. гео) как hard Sprint-7 prereq + «баллы не валюта» (D-14).
4. **HIGH** — cold-start chicken-and-egg. Митигейт: D-01 bonus + seed + trust-сигналы (D-13) + cohort-dashboard.
5. **MEDIUM** — гонки choose/confirm. Митигейт: SELECT FOR UPDATE + 409 + idempotency_key.
6. **MEDIUM** — зависшие холды/zombie-deals. Митигейт: D-08 expiry-воркеры.
7. **MEDIUM** — single-channel SMS-фейл. Митигейт: D-11 SLA + видимый countdown + per-carrier инструментация.
8. **LOW** — false-positive reject убивает вещь. Митигейт: re-submit ×2 + ручная очередь + stub-first.

---

## Tech-debt / scale backlog (не блокеры; всплыло по ходу)

> Эти пункты НЕ требуются для MVP-альфы, но зафиксированы, чтобы не потерять. Триггер — рост ленты/коннектов.

- **Feed «бесконечный дек минус увиденное» на масштабе** (Sprint 3). Сейчас фид-запрос отфильтровывает `swipe_lefts` + активные `interests` через `NOT EXISTS` (индекс-бэкед) + partial index `ix_items_feed_active (district, id DESC) WHERE status='ACTIVE'`. Свайпер O(1) (3 карточки) + курсорная пагинация (prefetch за 5 карт). **Предел:** если юзер просвайпал ~90% района, запрос сканирует много отфильтрованных индекс-строк, прежде чем набрать 20 свежих. Лечится при необходимости: «last-seen позиция» / кандидатный набор / частичная материализация фида. Преждевременно до реального объёма supply.
- **WS fanout — single-process** (Sprint 3). `ws/manager.py` — in-memory комнаты `user:{id}`, рассчитан на один backend-контейнер альфы. На несколько воркеров/инстансов → вынести в Valkey pub/sub fanout (call-site'ы не меняются). Плановый дом — **Sprint 8** (scale/деплой).
