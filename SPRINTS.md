# SWAP — Sprint Roadmap

> **Сверено 2026-09-29.** Это журнал спринтов 1–13. Шапка ниже (headline scope, owner-overrides,
> launch-prereq) — история июня: стартовый бонус теперь 20 (`signup_bonus_points`), SMS работает
> через SigmaSMS (D-11 решён), пуши построены (D-129), решения дошли до D-167, а решения Shop ведутся
> как D-0.x в [роадмапе эпика](docs/research/shop-transition-2026-09-18/00-roadmap.md). После Sprint 11
> работа идёт эпиками: их журнал — [docs/DECISIONS.md](docs/DECISIONS.md), здесь только эпики-спринты
> 12–13 и формальные закрытия. Текущее устройство продукта — [SWAP_project_spec.md](SWAP_project_spec.md).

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
| 4  | Favorites + Accept-gate → Deal (pivot)                | 🟢 closed | ✅     | ✅       |
| 5  | Двухфазный confirm + спор + ratings (pivot)           | 🟢 closed | ✅     | ✅       |
| 6  | Deal-timeout (72ч×2) + cancellation + hygiene (pivot) | 🟢 closed | ✅     | ✅       |
| 7  | Real neuro-moderation + legal docs (без push)         | 🟢 closed | ✅     | ✅       |
| 8  | Analytics + seed + EAS/OTA + **push (в самый конец)** | 🟢 closed | ✅     | ✅       |
| 9  | Delight + публичный профиль (post-MVP)                | ✅ сделано, без формального гейта | — | — |
| 10 | Офлайн-анонсы + Admin CRM (post-MVP)                  | ✅ сделано, без формального гейта | — | — |
| 11 | Алгоритм ленты свайпов                                | 🟢 closed | ✅     | ✅       |
| 12 | Гардероб                                              | 🟡 открыт | —      | —        |
| 13 | Shop-first через Admitad                              | 🟡 открыт: выкачен 28.09, закрывающего гейта нет | — | — |

Легенда: 🟡 в работе · ⚪ planned · 🟢 closed (оба sign-off'а получены). Пуши, заявленные в Sprint 8,
по факту построены позже (D-129, 2026-08-31). Еженедельные прогоны tester + security-reviewer (HARD
RULE #5) — не закрытия спринтов: отчёты в `docs/security-review-*.md` и `docs/qa-review-*.md`.

---

## ⏸️ PIVOT 2026-06-27 — «Избранное + сделка с защитой» (разработка на паузе)

> Owner-вводные 2026-06-27 переписали заднюю половину петли. Прогон HARD RULE #1 gate (`product-manager` + `business-analyst` + `ux-researcher` → все `approve_with_changes`). Полная блок-схема + переходы — [docs/architecture/deal-flow.md](docs/architecture/deal-flow.md); решения — D-18…D-22 (амендят/заменяют D-07/D-08/D-09/D-12).

**Суть пивота:**
- **Свайп вправо = Избранное** (`Favorite`), без холда, вещь остаётся в ленте у всех. (`Interest` + HOLD-на-свайпе из Sprint 3 **переключаются** на favorite.)
- **Сделку инициирует получатель** кнопкой «Хочу забрать» → **запрос** (Deal(REQUESTED), без холда, item→PENDING_ACCEPTANCE). **Accept-gate** (owner-выбор 2026-06-27): Маша видит профиль/рейтинг Лены и **принимает** (→AGREED + HOLD + item→RESERVED + чат) либо **отклоняет без штрафа**. «Отдающий выбирает из N» (ChooseReceiver) удаляется.
- **Закрытие — двойное последовательное** подтверждение: Маша «Я отдала» → Лена «Я забрала». Защита от no-show: accept-gate (для Маши) + **72ч авто-зачёт в пользу Маши** + **кнопка «проблема» (спор → ручная модерация)** у каждой стороны.

**Статус:** все решения залочены (R1–R8 + R-new — см. «Открытые решения» ниже, все ✅). **Sprint 4, 5 и 6 построены и 🟢 закрыты 2026-06-27** (оба sign-off'а у каждого; S5 = двухфазное подтверждение/спор/рейтинги/чат, S6 = таймаут-воркеры/отмены/cascade/reminders). **Пивот-петля сделки реализована end-to-end**; дальше Sprint 7 (реальная нейромодерация + legal).

**Re-scope (кратко):** Sprint 4 → Favorites + Request/Accept + Deal (удалить ChooseReceiver/choose/mass-release; добавить `/items/{id}/request` + `/deals/{id}/accept` + `/decline` + `PENDING_ACCEPTANCE`; правка Sprint-3: `swipes.py`, `interest_service.py`, mobile-дек, header баланса). Sprint 5 → двухфазный confirm + DISPUTED + очередь модерации + авто-зачёт-воркер. Sprint 6 → `deal_timeout` (accept-окно + 72ч ×2) + заморозка таймеров на DISPUTED.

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

## ⚠️ Открытые решения перед кодом Sprint 4–6 (gate, HARD RULE #1) — adversarial-review 2026-06-27

> Пивот прошёл PM+BA+UX gate, но пере-сборка + adversarial-проверка плана вскрыли решения, **блокирующие код** (экономика/рейтинг → owner + профильный sign-off). До их закрытия — планирование, не код.

1. ✅ **Штраф-фрод Маше** (T8) — **−1.0 / временный бан** (owner 2026-06-27). Записано в D-22.
2. ✅ **Знаменатель рейтинга D-13** — `rating = completed / (сделки достигшие AGREED с участием юзера) × 5.0`, floor 4.0 <3 (owner). Отдельного −0.5 no-show нет (см. D-13 amend). Записано.
3. ✅ **Удаление вещи с живым Deal** (D-23) — по статусу: REQUESTED → auto-decline; AGREED/GIVER_CONFIRMED → cascade-cancel+RELEASE; DISPUTED → блок (423). S4 interim-guard, S6 cascade (owner).
4. ✅ **T5 безусловный −0.05** (убрать чат-поблажку) — **BA+PM approve 2026-06-27** (геймится «приветом»; симметрия с T4b). D-22 / deal-flow.md §T5 обновлены. PM-гардрейл: WS-копи нейтральная (D-14).

**Owner-locks (подтверждены, при коде НЕ трогать):** accept-окно **6ч** (НЕ 2ч); T6 авто-зачёт — получатель **нейтрально** (НЕ −0.5). Оба черновик-агента пытались их нарушить — отклонено adversarial-проверкой.

---

## Sprint 4 — 🔁 Favorites + Request/Accept-gate + Deal(REQUESTED→AGREED)

> Re-scope под пивот (D-18). Старый scope (giver-chooses / ChooseReceiver / mass-release) **удалён**. Полная машина переходов — [docs/architecture/deal-flow.md](docs/architecture/deal-flow.md).

**Goal.** Перевести свайп-вправо на zero-hold Favorite; ввести Request → Accept-gate (получатель запрашивает, отдающая вет́ит и принимает/отклоняет); atomic HOLD-на-accept; single-slot Deal. Полностью снести Interest. Фундамент для двухфазного закрытия (Sprint 5).

**Scope**
- Модели: `Favorite (user_id,item_id,created_at; UNIQUE(user_id,item_id); INDEX(item_id))` — без холда; `Deal (item_id, giver_id, receiver_id, status, accepted_at?, giver_confirmed_at?, receiver_confirmed_at?, disputed_at?, created_at)` + **partial unique `(item_id) WHERE status NOT IN ('CANCELLED')`**; `ItemStatus.PENDING_ACCEPTANCE`; `PointsTransaction.related_deal_id`.
- **Снос Interest (G5):** Alembic дропает таблицу `interests`, эндпоинты `/interests/*`, swipe-путь `interest_service`, partial-unique индекс Interest. HOLD-on-swipe удаляется целиком (никакого deprecated-хвоста).
- Эндпоинты: `POST/DELETE /favorites/{item_id}` (idempotent), `GET /favorites` (+ деривация badge из item.status); `POST /items/{id}/request` (T1a: `SELECT item FOR UPDATE` → Deal(REQUESTED), item→PENDING_ACCEPTANCE, удалить Favorite, WS `deal:requested` с trust-профилем Лены); `POST /deals/{id}/accept` (T1b: advisory-lock(receiver)+balance-check+HOLD(−P)+item→RESERVED+accepted_at; баланс<P → 422 + откат в ACTIVE); `POST /deals/{id}/decline` (T1c: item→ACTIVE, без штрафа/холда, **без points-строки** — у REQUESTED холода не было, C5).
- Правка Sprint-3: `POST /swipes/right` → Favorite (no HOLD); header баланса упрощается (held вернётся на AGREED в Sprint 5).
- **held-баланс переезжает на Deal (G3):** `held = ABS(Σ HOLD where related Deal.status IN (AGREED, GIVER_CONFIRMED))` вместо старого Interest-JOIN (в Sprint 4 held=0, появляется с первым accept).
- **Удаление вещи с живым Deal — interim guard (G2):** `DELETE /items/{id}` → 423 при наличии Deal в REQUESTED/AGREED (полный cascade — Sprint 6). Закрывает дыру orphaned-HOLD.
- **WS fanout (G6):** при возврате item→ACTIVE (T1c) — `item:available` всем, у кого вещь в избранном (по INDEX(item_id)). Чистит stale-badge.
- Mobile: FavoritesScreen (badge «На рассмотрении»/«Забронировано»/«Отдано», disabled-кнопка, toast «снова доступна» на T1c); accept-карточка (модаль на WS `deal:requested`) с профилем Лены (avatar/name/bio/rating/N сделок D-13) + countdown 6ч + «Принять»/«Отклонить»; `User.bio` (max 60) в онбординге; снос ChooseReceiverScreen.
- Survives-долги (Phase 1): geo-denied banner + district-picker (F-07/08), skeleton-загрузка (F-09/12), upload inline-валидация (U-02/03), resubmit-флоу REJECTED; rate-limit/network-тосты переезжают со свайпа на `/items/{id}/request` (D-04 → request-путь).

**Exit criteria**
- Свайп-вправо = Favorite (no HOLD); request (T1a) атомарно, дабл-request → 409; accept (T1b) атомарно HOLD+RESERVED, баланс<P → 422 + откат; decline (T1c) → ACTIVE без штрафа, re-request разрешён.
- single-slot partial-unique держит ≤1 живой Deal; таблица `interests` и эндпоинты снесены; HOLD-on-swipe удалён.
- DELETE item с живым Deal → 423 (no orphaned HOLD); `item:available` fanout чистит чужие badge.
- **Регрессия Sprint 1–3 ledger зелёная** (advisory-lock путь теперь через accept, не свайп — проверить, что не «мёртв»).
- **tester + security-reviewer sign-off** (гонки request/accept, IDOR на deal-эндпоинтах, balance-under-lock, no orphaned HOLD).

**Tests:** request-race (`SELECT FOR UPDATE` → ≤1 Deal); accept atomic HOLD+RESERVED; accept insufficient → 422+откат; decline no-penalty+re-request; single-slot; swipe→Favorite (no Interest/HOLD); **concurrent-accept одному receiver при balance=P → ровно 1 HOLD** (новый эквивалент D-07-инварианта); held-recompute против Deal; delete-with-live-deal → 423; `item:available` fanout; badge-деривация; **decline→немедленный re-request** (ordering, single-slot).

**Skills:** `engineering-skills:senior-backend` · `:senior-frontend` · `:senior-qa` · `:adversarial-reviewer` · `:senior-security` · `mobile-design` · `impeccable:impeccable`

**✅ Closed 2026-06-27.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy (64) · pytest 69/69` зелёные против реального Postgres+Valkey; обе миграции (`d7a3f4b1c2e8` favorites/deals + `e8b4c5d2f1a9` drop-interests) round-trip на scratch-БД; новый flow покрыт (no-hold-at-request, hold-on-accept, single-slot гонка → ровно один, insufficient-at-accept откат, accept идемпотентен + **concurrent → ровно 1 HOLD**, IDOR-404, decline без штрафа + re-request, **DELETE→423 guard**, favorites badge-states, held-on-Deal, rate-limit 429); mobile `tsc · eslint` зелёные; Sprint 1-3 регрессия 46/46. **Interest полностью снесён** (таблица/enum дропнуты).
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. IDOR-safe accept/decline (404 не-гиверу), hold-on-accept atomicity (advisory-lock + recompute-in-lock + idempotency), no-orphan-hold на insufficient-rollback, single-slot `FOR UPDATE` + partial-unique, held→Deal, PD-clean WS trust-profile, item-delete orphan-risk закрыт guard'ом. 1 MEDIUM (`IntegrityError`→409 на узком interleave — **исправлено в gate**) + 2 LOW → backlog.

> **Перенос в Sprint 5** (non-blocking, не гейтят): снести dead Interest-scaffolding на мобиле (`InterestToast` / `useNotifications.unseenInterests` — продюсера больше нет) + 2 cosmetic docstring в `ws.py`/`manager.py`; N4 — выровнять `_LIVE` (excl. COMPLETED) с индексом (`<>CANCELLED`). N3 (pre-existing, НЕ S4) — Sprint-1 initial-миграция downgrade не дропает enum-типы (re-up-after-full-down dev-ergonomics).

---

## Sprint 5 — 🔁 Двухфазное подтверждение + спор + рейтинги

> Re-scope (D-19/D-21/D-13). Заменяет single-party D-12. Полная машина — deal-flow.md (T2/T3/T7/T8).

**🟡 Start gate (HARD RULE #1) — APPROVED to build (2026-06-27).** `product-manager` + `business-analyst` + `ux-researcher` → все три `approve_with_changes`, **ноль `revise`, ноль концептуальных блокеров**; ни одно залоченное решение (accept-окно 6ч, T6-нейтрально, T5 −0.05, штраф-фрод −1.0) не переоткрыто. «Major»-находки = уточнения контракта/гард-предикатов, **зафиксированы в код-план до старта:**
- **Чат-доступ (D-25):** `GET/POST /deals/{id}/chat` guard `current_user ∈ {giver,receiver}` иначе **404**; write в AGREED/GIVER_CONFIRMED/DISPUTED, **422** в COMPLETED/CANCELLED; read во всех статусах; `ChatMessageRead`={id,sender_id,text,created_at}, immutable (no edit/delete); persist-before-broadcast; системное seed-сообщение на AGREED.
- **T3 атомарность (BA-major):** advisory-lock на **`giver_id`** (CREDIT Маше, зеркалит accept); рейтинг Лены — одиночный `UPDATE…SET rating=(подзапрос)`, без второго лока (D-13 уточнён).
- **Dispute actor-guard (BA-major):** `current_user ∈ {giver,receiver}` иначе **404**; именованные тесты `third_party_dispute_404`, `giver_cancel_after_giver_confirmed_422`.
- **Рейтинг D-13 (BA-major):** знаменатель = `Deal` с `accepted_at IS NOT NULL` (giver|receiver); числитель = COMPLETED; floor 4.0 при <3.
- **Модератор-роль (D-24):** `User.is_moderator` bool (миграция S5); guard `/admin/deals/{id}/resolve` → 403; тест `non_moderator_resolve_403`.
- **GET /deals (BA-minor):** DealRead расширить (`giver_confirmed_at, disputed_at, item_title, item_photo_url`) + `?status_filter=active|all` (default active).
- **Cross-path дедуп без S6-воркера (BA-major):** тест предвставляет `credit:deal:{id}` (симуляция committed T6) → T8-giver → **0 новых CREDIT** + COMPLETED.
- **UX → impeccable-фаза (HARD RULE #3, 4 major):** GIVER_CONFIRMED info-banner Маше + спокойный таймер (timer только <24ч); dispute-confirmation shim перед T7 (ставка −1.0, «Есть проблема» = ghost, не co-equal); чат empty/DISPUTED/COMPLETED/CANCELLED states + системные сообщения; My Deals как сегмент внутри «Избранного» с чипом «Твой ход»; held-tooltip под Deal-семантику (старые Interest-«если не выберут» удалить). UX-спека: `docs/ux/sprint-5-deal-confirm.md` (создаётся в impeccable-фазе). T5/T6 microcopy register фиксируется здесь, применяется воркерами в Sprint 6.

**Goal.** Двойное последовательное подтверждение (Маша «отдала» → Лена «забрала»); DISPUTED + ручная модерация с **именованным** выходом; рейтинги под новую семантику; чат сделки; возврат held на UI.

**Scope**
- `ChatMessage` + WS чат (открывается на AGREED); `GET /deals/{id}/chat` (cursor); `GET /deals` (мои giver/receiver).
- `POST /deals/{id}/giver-confirm` (T2: AGREED→GIVER_CONFIRMED, **журнал: ничего**, idempotent `SELECT FOR UPDATE`).
- `POST /deals/{id}/receiver-confirm` (T3: GIVER_CONFIRMED→COMPLETED, CREDIT(+P) Маше `key=credit:deal:{id}`, item→HANDED_OVER, рейтинги; 422 если до giver-confirm; idempotent).
- `POST /deals/{id}/dispute` (T7: AGREED/GIVER_CONFIRMED→DISPUTED, заморозка таймеров).
- **`POST /admin/deals/{id}/resolve?outcome=giver|receiver` (T8, G1) — именованный auth-scoped эндпоинт модератора:** giver → CREDIT `key=credit:deal:{id}`, COMPLETED; receiver → RELEASE `key=release:deal:{id}:dispute`, CANCELLED, **Маше штраф-фрод** (величина — открытое решение #1).
- Рейтинг D-13 под новую модель (G4): числитель = COMPLETED-сделки, **знаменатель = сделки достигшие AGREED с участием юзера** (замена Interest-эры «chosen» — открытое решение #2); floor 4.0 <3; показ «X.X (N сделок)».
- held снова показывается на UI (появляется на AGREED).
- Mobile: DealChatScreen (sticky action-bar, кнопки по статусу); GIVER_CONFIRMED — «Я забрала» + **co-equal** «Есть проблема» + countdown; My Deals вкладка (Активные сделки giver/receiver); T+0 immediate banner Лене (T+4/24/48/71ч — ARQ в Sprint 6).

**⚠️ Owner-lock:** T6 авто-зачёт оставляет получателя **нейтральным** (D-22), НЕ штраф −0.5 (adversarial поймал ошибочный −0.5 в черновике).

**Exit criteria**
- T2 без журнала; T3 атомарно CREDIT+HANDED_OVER+рейтинги, дабл → 1 CREDIT; 422 если Лена раньше Маши; Маша после T2 отменить не может (422).
- DISPUTED замораживает T5/T6; модератор-resolve — именованный эндпоинт, два idempotent-выхода.
- Рейтинг по новому знаменателю; held виден.
- E2E: upload→accept→giver-confirm→receiver-confirm → CREDIT/HANDED_OVER/рейтинги, журнал нетит в ноль.
- **tester + security-reviewer sign-off** (idempotency T3 vs T6 same-key; per-transition actor-guard; dispute-выход auth; T2-zero-journal).

**Tests:** T2 zero-journal; T2 `giver_confirm_no_revert` (idempotent, stays GIVER_CONFIRMED — нет giver-cancel-пути в S5, явный `giver_cancel_after_giver_confirmed_422` едет в Sprint 6 вместе с cancel-эндпоинтом); T3 idempotent/concurrent → 1 CREDIT; receiver-before-giver 422; dispute freezes timers; T8 оба выхода idempotent + **cross-path CREDIT-дедуп через предвставленный `credit:deal:{id}`** (симуляция committed T6 без S6-воркера → 0 новых CREDIT + COMPLETED); per-transition actor-guard (receiver≠`/accept`, giver≠`/receiver-confirm`); `third_party_dispute_404`; `third_party_chat_read_404`; `non_moderator_resolve_403`; fraud→ban→`request 403`; held-recompute (accept→{available,held}, complete→held=0); рейтинг floor(<3)/denominator(`accepted_at IS NOT NULL`); чат seed/cursor/immutable/terminal-422.

**Skills:** `engineering-skills:senior-backend` · `:tdd-guide` · `:senior-frontend` · `mobile-design` · `impeccable:impeccable` · `:senior-security` · `:code-reviewer`

**✅ Closed 2026-06-27.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy (68) · pytest 96/96` зелёные против реального Postgres+Valkey; миграция `f1a2b3c4d5e6` (chat_messages + user is_moderator/rating_penalty/banned_until) round-trip на scratch-БД; mobile `tsc · eslint (65)` зелёные; Sprint 1-4 регрессия зелёная (recompute-on-accept и `ActiveUser` на `/request` не сломали прошлые петли). 27 новых тестов покрывают T2 zero-journal, T3 single-CREDIT/idempotent/concurrent, receiver-before-giver 422, dispute actor-guard, T8 оба исхода + non-moderator 403 + invalid-outcome 422, cross-path CREDIT-дедуп, fraud→ban→request 403, chat seed/third-party-404/terminal-422, рейтинг floor + ratio-at-3 (3.33), held. 6 adversarial-проб (third-party chat write→404, stranger giver-confirm→404, penalty persists, resolve-replay→1 RELEASE, conflicting-resolve→409 no-mint, banned giver заблокирован и на accept) — все защищены.
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. Все 9 поверхностей PASS — per-transition IDOR-guard'ы (404 не-участнику, 403 не-модератору), модератор DB-read без self-promotion, чат-scoping (404/422/immutable), ledger-идемпотентность (shared `credit:deal:{id}` → no double-credit, distinct `release:…:dispute`, no mint-without-hold, no cross-outcome flip), fraud-ban энфорсится на request+accept, рейтинг race-safe (row-lock + READ COMMITTED), PD-изоляция (per-user WS fanout, no PD logging), no secrets, mobile clean (URLSearchParams, no token leak). 2 LOW (не блокеры) → backlog Sprint 6.

> **Перенос в Sprint 6** (non-blocking, из closure-gate): **L1** — rate-limit на `POST /deals/{id}/chat` (Valkey sliding-window `enforce_chat`, анти-spam/DoS; `/request` уже лимитирован, chat-send нет); **L2** — отдельный `PublicUserRead` без `phone` когда появится counterparty-profile-эндпоинт (сейчас `UserRead.phone` отдаётся только себе на `/users/me`, не утечка); **док-нота** — задокументировать в D-22, что temp-ban гейтит request/accept, но НЕ in-flight confirm/dispute (сознательно, чтобы не застрять контрагент). Карты-долг: tab-badge «Твой ход» на «Избранное» (живой счётчик) — отложен, не блокер.

---

## Sprint 6 — 🔁 Deal-timeout воркеры + cancellation + гигиена

> Re-scope (D-20/D-22). Interest-expiry удалён. Полная машина — deal-flow.md (T1c/T5/T6).

**🟡 Start gate (HARD RULE #1) — APPROVED to build (2026-06-27).** `product-manager` + `business-analyst` + `ux-researcher` → все три `approve_with_changes`, **ноль `revise`, ноль концептуальных блокеров**; залоченные решения (6ч окно, 72ч×2, T6-нейтрально, штраф-матрица D-22) не переоткрыты. «Blocker»-находки = контракты реализации + копи-регистр, **зафиксированы в код-план до старта (D-26):**
- **TOCTOU (BA B-1):** re-check `disputed_at IS NULL` + статус **под** `SELECT FOR UPDATE` строки Deal, не до — в T5 и T6. **Lock-order (B-2):** deal `FOR UPDATE` → потом advisory-lock (зеркалит `receiver_confirm`).
- **Distinct release-ключи (B-3/M-2/M-4):** T5 `release:deal:{id}:timeout` (advisory-lock **receiver**) · T8 `:dispute` · cascade `:cascade` · T4a/T4b bare `release:deal:{id}`. T6 CREDIT `credit:deal:{id}` (shared с T3/T8-giver → ON CONFLICT дедуп, advisory-lock giver).
- **Cancel идемпотентен по статусу (M-4):** при повторе (двойной tap) `cancel` возвращает до `apply_penalty` → нет двойного −0.1/−0.05. actor-guard 404; Маша после giver-confirm → 422.
- **Reminder dedup (M-1):** Valkey `SET reminder:{deal_id}:{tp} EX 7d NX`; шлём только **highest-passed** timepoint за прогон (не backfill всех сразу).
- **`LIVE_DEAL_STATUSES` в enums (m-2):** дедуп `_LIVE`/`_LIVE_DEAL`/cascade — один источник.
- **Cascade — единый исполнитель (PM M-2):** логика в `deal_service` (не раздвоена с `items.py`).
- **UX → impeccable-фаза (HARD RULE #3, 5 копи/UI-blocker'ов):** «Отменить сделку» = destructive **link** между primary и «Есть проблема» (не co-equal, divider); cancel-confirm-shim (параметризовать `DisputeSheet` → generic `ConfirmSheet`, CTA «Да, отменить» vs «Да, открыть спор»); **нет countdown'а Лене** (только Маше); reminder-баннер занимает слот lead-text (не поверх action-bar). Полный нейтральный микрокопи-регистр (T5/T6/cascade/T4a/T4b/4 reminder'а) — [docs/ux/sprint-6-microcopy.md](docs/ux/sprint-6-microcopy.md), применяется воркерами/экранами.
- **WS-контракт (PM M-1):** T1c/T5 → `deal:cancelled` сторонам + `item:available` фаворитерам; T6 → `deal:completed` обеим; cascade → `deal:cancelled` получателю.

**Goal.** Воркеры таймаутов под новую машину (accept-окно, AGREED-backstop, GIVER_CONFIRMED авто-зачёт); заморозка на DISPUTED; zero-CREDIT на отменах; user-cancel (T4a/T4b); полный cascade удаления вещи; reminder-каденс Лене.

**Scope**
- `workers/deal_timeout.py` (ARQ-cron, poll 5мин).
- **T1c accept-окно = 6ч (owner-locked, C1):** REQUESTED старше `DEAL_REQUEST_TIMEOUT_HOURS` (default **6**; тюнинг — отдельный gate, НЕ 2ч) → CANCELLED, item→ACTIVE, **без штрафа, без points-строки** (холода не было — T1c НЕ несёт release-ключ, C5). WS `deal:declined` + `item:available` fanout.
- **T5 AGREED-backstop 72ч** от accepted_at → CANCELLED, RELEASE(+P `key=release:deal:{id}:timeout`) Лене, item→ACTIVE, **Лена −0.05 безусловно** (чат-поблажка убрана — BA+PM approve 2026-06-27, D-22).
- **T6 GIVER_CONFIRMED 72ч** от giver_confirmed_at (no receiver_confirmed, no dispute) → COMPLETED, CREDIT(+P `key=credit:deal:{id}`) Маше, item→HANDED_OVER, **получатель нейтрально** (owner-lock: НЕ −0.5).
- Заморозка: T5/T6 re-check `disputed_at IS NULL` + статус **под** `SELECT FOR UPDATE` строки Deal (TOCTOU-guard, D-26 B-1); lock-order deal-row → advisory-lock (B-2).
- **User-cancel `POST /deals/{id}/cancel` (T4a/T4b, перенос из S5):** T4a (AGREED, любая сторона) / T4b (GIVER_CONFIRMED, **только Лена**; Маша → 422 `giver_cannot_cancel`). RELEASE(+P bare `key=release:deal:{id}`) Лене, item→ACTIVE, штраф D-22 (giver −0.1 / receiver −0.05), zero-CREDIT. actor-guard 404. **Идемпотентен по статусу** — повтор возвращает до `apply_penalty` (нет двойного штрафа, D-26 M-4).
- **Cascade удаления (G2/G7, единый исполнитель в `deal_service`):** полный `DELETE /items/{id}` с живыми Deal — auto-cancel REQUESTED/AGREED/GIVER_CONFIRMED (**DISPUTED → 423**; терминальные не блокируют), RELEASE(+P `key=release:deal:{id}:cascade`) получателю, **без штрафа** (не его вина), item удаляется (Deal/chat cascade-FK).
- zero-CREDIT на всех cancel-путях (T4a/T4b/T5/cascade/T8-receiver); **distinct release-ключи:** `:timeout` (T5) · `:dispute` (T8) · `:cascade` (D-23) · bare (T4a/T4b).
- ARQ reminder-задачи T+4/24/48/71ч Лене (guard `status==GIVER_CONFIRMED & receiver_confirmed_at IS NULL & disputed_at IS NULL`); **Valkey-NX dedup** `reminder:{deal_id}:{tp}` (D-26 M-1), шлём только highest-passed timepoint за прогон (no backfill); до Sprint 8 (push) — через WS + sticky-banner; **нет countdown'а Лене** (UX L-3). Микрокопи — [docs/ux/sprint-6-microcopy.md](docs/ux/sprint-6-microcopy.md).
- `LIVE_DEAL_STATUSES` вынесен в `models/enums.py` (дедуп `_LIVE`/`_LIVE_DEAL`/cascade, D-26 m-2).
- Config (Settings, без миграции, `ge=1`): `DEAL_REQUEST_TIMEOUT_HOURS=6`, `DEAL_AGREED_TIMEOUT_HOURS=72`, `DEAL_GIVER_CONFIRMED_TIMEOUT_HOURS=72`, `deal_reminder_hours=[4,24,48,71]`, `giver_cancel_penalty=0.1`, `receiver_cancel_penalty=0.05`, `agreed_timeout_penalty=0.05`.

**Exit criteria**
- T1c/T5/T6 атомарны, idempotent (ON CONFLICT), guard-by-status под локом; повторный прогон → 0 изменений.
- Заморозка на DISPUTED работает; cascade исключает DISPUTED (423); zero-CREDIT на отменах подтверждён.
- Гонка воркер-vs-user-action детерминирована (один выигрывает txn, второй — no-op).
- **tester + security-reviewer sign-off** (idempotency воркера, no double-release/credit, time-race, cascade-целостность).

**Tests:** T1c (no journal-строки, item→ACTIVE); T5 (−0.05 безусловно, idempotent повторный прогон → 0); T6 (CREDIT idempotent, **получатель нейтрально**); `worker_t5_dispute_race` / `worker_t6_dispute_race` (T7 завершился до воркера → no-op, TOCTOU под локом); `worker_t6_t3_concurrent` (T3 ∥ T6 → ровно 1 CREDIT, оба 200); freeze-on-disputed (статика); `cancel_t4a` (любая сторона, −0.1/−0.05, RELEASE, zero-CREDIT); `cancel_t4b_receiver` + `giver_cancel_after_giver_confirmed_422`; `cancel_idempotent_single_penalty` (двойной tap → 1 штраф); `cascade_delete_with_requested_deal` (item→ACTIVE, no journal); `cascade_agreed_releases_hold`; `cascade_disputed_blocks_delete_423`; reminder idempotent (Valkey-NX, highest-passed) + no-backfill; zero-CREDIT × 5 путей; config-lever (monkeypatch).

**Skills:** `engineering-skills:senior-backend` · `:tdd-guide` · `:senior-security` · `:senior-devops`

**✅ Closed 2026-06-27.** Оба обязательных sign-off'а получены (HARD RULE #1):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy (69) · pytest 113/113` зелёные против реального Postgres+Valkey; миграция — single head `f1a2b3c4d5e6` (Sprint 6 = Settings-only, без новой миграции); mobile `tsc · eslint` зелёные; Sprint 1-5 регрессия цела (recompute/cancel/cascade не сломали прошлые петли). 17 новых тестов (T1c/T5/T6 idempotent + freeze-on-disputed + T6-after-T3 no-double-credit + cancel T4a/T4b + 422 + idempotent-single-penalty + non-participant 404 + cascade REQUESTED/AGREED/DISPUTED + reminder NX/highest-passed + config-lever). 7 adversarial race-проб защищены (T5∥cancel→1 RELEASE, T6∥dispute→never-both/≤1 CREDIT, double-tap→1 штраф, non-owner delete→404, timeout-on-DISPUTED→no-op, all-4-timepoints→только `[71]`, cascade сохраняет ledger).
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. Все поверхности PASS — IDOR owner/participant→404; double-release **структурно невозможен** (row-lock + status-machine + distinct ключи `:timeout`/`:dispute`/`:cascade`/bare); TOCTOU re-check под локом; cancel idempotent-by-status (return до `apply_penalty`); reminder Valkey-NX без flood; mobile auto-escape (no XSS), no secrets/token-leak. 2 LOW → backlog.

> **Перенос в Sprint 7+** (non-blocking, из closure-gate): **L1** — `apply_penalty` сделать idempotency-keyed per (deal, action) ИЛИ держать комментарий-якорь (страхует cancel-double-penalty при будущем рефакторе; пока закрыто status-guard'ом + комментарием); **L2** — worker→client WS = best-effort в multi-process (надёжная доставка = Valkey pub/sub, **Sprint 8**); мобила реконсилит на focus-refetch. Перенос из S5 ещё открыт: rate-limit на `POST /chat`, `PublicUserRead` без phone.

---

## Sprint 7 — Real neuro-moderation + legal docs (push — в Sprint 8)

**🟡 Start gate (HARD RULE #1) — APPROVED to build (2026-06-27).** Самый тяжёлый гейт: `product-manager` + `business-analyst` + `legal-advisor` + `ux-researcher` + `license-engineer` → все пять `approve_with_changes`, **ноль revise, ноль концептуальных блокеров**. Owner-вводные 2026-06-27 (AskUserQuestion): провайдер = **Gemini Flash-Lite** (зарубежный, owner принимает trans-border-риск D-05); retention-воркеры → **Sprint 8** + честная оговорка в Политике. Контракты залочены как **D-27/D-28/D-29** (+ нота к D-15):
- **D-27 (PM+BA):** `ModerationResult` расширен (`confidence_category`/`confidence_condition`/`needs_manual_review`); порог `moderation_confidence_threshold=0.80`; роутинг в `process_item_moderation` → `NEEDS_REVIEW` (новый `ItemStatus`, миграция S7) при low-confidence/needs-review; manual-queue эндпоинты (`GET /admin/moderation/queue`, `POST .../{id}/approve`, `.../{id}/reject`, `ModeratorUser`-guard, FOR-UPDATE-идемпотентность, цена через `compute_price_points`); **custom moderator-UI НЕ строим** (альфа → curl/Postman); latency = config-knob, timeout→ручная очередь, p99>5min→stub kill-switch.
- **D-28 (legal HIGH#2 + BA + UX):** неявный consent-at-verify заменён явным — `POST /auth/verify` несёт `consent:{version,phone_pd,geo_pd,trans_border,age18,tos}`; gate 422 на `phone_pd&age18&tos` + version-mismatch; `geo_pd=false`→D-17 fallback (не блокирует рег); `trans_border=false`→`POST /items` 422 (Gemini обязателен для публикации, ст.12); append-only `user_consents` (per-purpose bool + `doc_hash_pp`/`doc_hash_tos` + server `given_at`).
- **D-29 (owner + license-engineer + legal):** `GeminiModerationProvider` за интерфейсом (`make_moderation_provider` ветвится на `neuro_provider`; `stub`=kill-switch+dev/test-дефолт). **Trans-border чеклист обязателен:** EXIF-strip+assert, data-minimization (только байты+category-hint, без user-полей), no-train флаг (prod-guard refuse boot), фото по значению/short-TTL, audit `trans_border:true` в `moderation_meta`, timeout/cap→ручная очередь. Config `neuro_*` env-only, prod-guarded.
- **Legal HIGH#1 (ст.12 trans-border):** в силе из-за Gemini → отдельный `trans_border`-consent (D-28) + раскрытие передачи в Google (US) в Политике.
- **Legal HIGH#3 (retention):** воркеры → Sprint 8; Политика с временной оговоркой (legal: honest & defensible для альфы). Sprint 8 — блокер закрытия.
- **4 документа — clause-checklist'ы legal-advisor'а** (Политика: цели/ст.18.1/retention=D-15/RF-storage/processor-list+Gemini-disclosure/субъект-права; ToS: инфо-посредник/ст.572 ГК/ЗоЗПП-disclaimer/161-ФЗ non-monetary 6 пунктов/no-warranty; Правила сообщества: banned-list + ст.222/228/238.1/171.1/180/242 hooks; Согласие на ПД: ст.9 ч.4). Тексты — alpha-skeleton (owner/юрист финализирует, D-05).
- **UX → impeccable-фаза (HARD RULE #3, 5 поверхностей):** `ConsentScreen` **перед** PhoneScreen (4 required + geo/trans-border-нюанс, unchecked-default, ссылки на 4 дока, CTA-gating); geo pre-prompt sheet (rationale = Политика, D-03; ghost «выбрать вручную» = D-17); manual-review item-states («Проверяем»/«На проверке»/«Не прошла», low-signal не warning-color); revised PROHIBITED-копи; non-monetary points-копи (D-14 footer). Микрокопи — `docs/ux/sprint-7-microcopy.md`.

**Goal.** Заменить stub на реальный модератор (D-05/D-29: Gemini Flash-Lite, legal — за владельцем; RF-резидент — цель харденинга), выпустить 4 юр-документа + consent-гейты. **Push здесь НЕ делаем — перенесён в Sprint 8 (D-10).**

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

**✅ Closed 2026-06-27.** Все **три** обязательных sign-off'а получены (Sprint 7 exit-criteria требует ещё и legal-advisor):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy (72) · pytest 147/147` зелёные против реального Postgres+Valkey; миграция `a1b2c3d4e5f7` (NEEDS_REVIEW + user_consents + trans_border_consent) round-trip на scratch-БД, single head; mobile `tsc · eslint` зелёные; landing `pnpm build` (vue-tsc+vite) зелёный; регрессия Sprints 1-6 цела (stub-default kill-switch → give→feed-петля не сломана). 34 новых теста: confidence-routing (low-cond/cat/needs-review/no-condition→NEEDS_REVIEW, high→ACTIVE+цена D-02, prohibited→REJECTED), Gemini parse + **data-minimization** + timeout/unreadable→manual-queue, manual-queue approve(idempotent 422)/reject/non-moderator-403/404/only-NEEDS_REVIEW, consent verify-gates (4 кода 422 + version-mismatch + valid), trans-border upload-gate (no-consent 422 / consent 201), consent-capture (audit-row + snapshot + re-consent), legal-API, neuro prod-guards. **16/16 adversarial-проб** (consent-bypass→no-user, trans-border не обойти, moderator-403, manual-approve double-tap→[200,422], Gemini-timeout→никогда не auto-approve, kill-switch-default, mis-config→fallback-stub).
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. **Trans-border data-minimization подтверждён честным** — провайдеру уходят только байты фото + category-hint, НИКАКИХ user-полей (`_build_request` без доступа к User; EXIF снят upstream; audit `trans_border:true`); `neuro_api_key` env-only + prod-guarded (fail-closed: gemini-no-key/ no-train-false refuse boot, stub warns); manual-queue `is_moderator`-gated (403); consent-gate server-authoritative + append-only audit; `/legal/*` public без утечек/path-traversal. 2 LOW (исправлен MIME-from-key; allowlist-polarity → S8).
- `legal-advisor` → **legal approve** (alpha-stage): все 4 документа проходят clause-checklist; **HIGH#1 (ст.12 trans-border), HIGH#2 (явный consent), HIGH#3 (retention temporal-qualifier) — все RESOLVED**; consent-механизм (per-purpose + doc-hash + server-timestamp + unchecked-default) переживёт ст.9-аудит РКН; trans-border-гейт на загрузке корректен. Pre-launch owner-items (не блокеры): Роскомнадзор ст.22-filing, заполнить плейсхолдеры оператора, финал юр-прозы (D-05).

> **Перенос в Sprint 8** (non-blocking, из closure-gate): **L1** — retention-воркеры D-15 (фото-S3-purge + псевдонимизация телефона) — **блокер закрытия S8** (до публичного теста; Политика обещает это с temporal-qualifier'ом). **L2** — `UserConsent.user_id` FK сейчас `ondelete=CASCADE`; consent-аудит должен переживать удаление аккаунта (proof of lawful processing) → снять CASCADE/архив при появлении account-deletion (S8). **L3** — `neuro_is_trans_border` инвертировать в RF-резидент-allowlist (новый foreign-провайдер должен fail-closed). Перенос из S5/S6 ещё открыт: rate-limit на `POST /chat`, `PublicUserRead` без phone, `apply_penalty` idempotency-key, worker→client WS = Valkey pub/sub.

---

## Sprint 8 — Analytics funnel + seed supply + EAS/OTA + push (финал)

**🟡 Start gate (HARD RULE #1) — APPROVED to build (2026-06-27).** Финальный спринт MVP. `product-manager` + `business-analyst` + `legal-advisor` + `license-engineer` + `ux-researcher` → все пять `approve_with_changes`, **ноль концептуальных блокеров**. Каждый scope-item разделён buildable-code / owner-action. Контракты залочены как **D-30…D-34**:
- **D-30 (PM+BA+license):** push-события перемаплены на deal-машину (Interest-era ретайрнуты): `deal:requested`/`deal:accepted`/`deal:giver_confirmed`/`deal:completed`/`deal:cancelled`/`item:moderated`, payload `{event_type, entity_id}` **только** (no PD). `PushProvider`-абстракция + `NoopPushProvider` (kill-switch, реальная доставка = owner) + `device_tokens` + `POST /push/register` + no-PD-инвариант. RuStore Universal SDK + FCM data-only (license-clean; trans-border-safe).
- **D-31 (PM+BA+UX):** left-swipe recovery — `GET /swipes/missed` (10/72ч/ACTIVE) + `POST /swipes/missed/{id}/reclaim` (no balance-check, D-18); mobile **3-й сегмент «Пропущенные»** (не таба).
- **D-32 (legal+BA) — БЛОКЕР ЗАКРЫТИЯ S8:** retention-воркеры (photo-S3 7д / chat 90д / phone-pseudonymize 30д+12мес hash) — делают published-Политику честной (закрывает HIGH#3). Колонки `Item.terminal_at`/`activated_at`, `Deal.cancelled_at`, `StorageProvider.delete`, secret `phone_hash_salt`. Idempotent, daily-cron.
- **D-33 (legal+BA):** account-deletion Path A (`DELETE /users/me` → `deleted_at`, null профиль, 409 при живом Deal, 403 после) — якорь для phone-pseudonymize; **UserConsent FK CASCADE→SET NULL** (consent-аудит переживает удаление, ст.9).
- **D-34 (BA+legal+security):** analytics `analytics_events` **анонимны** (session-псевдоним, no raw user_id/PD, forbidden-key guard) → Политика «обезличенно» честна; 72ч-cohort = SQL поверх prod-таблиц; **L3** `neuro_is_trans_border` → RF-allowlist (fail-closed).
- **License (license-engineer):** OTA = `expo-open-ota` (MIT, Timeweb S3 D-06, code-signing); все deps MIT/Apache/BSD; Valkey-8 BSD-3 (no Redis SSPL); keystore `.gitignore` уже чист. Trans-border = ровно {Gemini, FCM-data-only}.
- **UX (impeccable, HARD RULE #3):** онбординг 2 экрана (post-auth/pre-feed/one-time, SIGNUP_BONUS-teaser); «Пропущенные»-сегмент; push pre-prompt (на первом `deal:requested`) + per-event копи; лендинг-download (install-инструкции + версия + privacy-links + update-баннер). Микрокопи — `docs/ux/sprint-8-microcopy.md`.
- **Owner-action (не код, pre-launch):** плейсхолдеры оператора; Политика +Цель-7 push; РКН ст.22-filing; EAS keystore + backup; RF-OTA-деплой; RuStore/Firebase creds; подписанный APK; prod-compose Valkey-8; seed + тестеры.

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

**✅ Closed 2026-06-27.** Все **три** обязательных sign-off'а получены (Sprint 8 exit-criteria — tester + security-reviewer + **license-engineer**):
- `tester` → **APPROVE** «sprint can be closed»: backend `ruff · mypy (81) · pytest 169/169` зелёные против реального Postgres+Valkey; миграция `b2c3d4e5f6a7` (retention-anchors + deleted_at + phone→80 + UserConsent SET NULL + analytics_events + device_tokens) round-trip на scratch-БД, single head; mobile `tsc · eslint` зелёные; landing `pnpm build` зелёный; **регрессия Sprints 1-7 цела** (59/59 deal-flow зелёные с analytics.emit + push_service.notify; ledger merge-blockers 4/4). 22 новых теста + **35/35 adversarial-проб** (double-delete→403, retention re-run→0-мутаций, reclaim-replay→404, token-upsert→1-строка, E2E-settle с analytics+push→ровно 1 CREDIT+1 HOLD, PushPayload отвергает PD, lifecycle-listener не мисфайрит). lifecycle `before_flush` верифицирован (нормальный create не стампит anchors).
- `security-reviewer` → **security approve**: 0 CRITICAL · 0 HIGH. **(a) FCM-push payload PD-free / trans-border-clean** (`PushPayload` extra=forbid, только event_type+entity_id — структурно); **(b) phone-pseudonymize необратима + salt-protected** (keyed HMAC-SHA256, `phone_hash_salt` prod-guarded refuse-boot, нуллит весь профиль, никогда не логируется); **(c) account-deletion не обойти** (403 в shared `get_current_user` на всех authed-роутах, self-only no-IDOR, live-deal 409) **+ consent переживает** (SET NULL, ст.9). L3 fail-closed inversion корректна. 2 LOW (forward-looking: push-provider singleton при реальном провайдере, orphan-cleanup `purged:` >3г).
- `license-engineer` → **license approve**: все deps MIT/Apache/BSD, **no SSPL/copyleft**, **no analytics SaaS** (first-party), no native push-dep (абстракция-only). Keystore `.gitignore` чист (0 tracked secret-артефактов); push/neuro/salt creds env-only + prod-guarded. EAS/OTA config (app.json `updates`+runtimeVersion, eas.json channels+remote). **Trans-border = ровно {Gemini, FCM-data-only}**, третьего нет (шрифты self-hosted, не Google CDN). Valkey-8 BSD-3 (dev).

> **🏁 MVP feature-complete (код).** Все 8 спринтов 🟢. Полная петля: onboard→consent→upload→neuro-moderate→swipe→favorite→request→accept-gate→two-phase-confirm→settle→rating, + dispute/timeout/cancel/cascade, + retention/account-deletion/push/analytics/left-swipe-recovery. **Перенос в Sprint 9+** (non-blocking): push-provider construction-after-settings + orphan-consent-cleanup >3г + `analytics.session_id` wiring; перенос из S5/S6: rate-limit на `POST /chat`, `PublicUserRead` без phone, `apply_penalty` idempotency-key, worker→client WS = Valkey pub/sub; N3 (pre-existing): Sprint-1 initial-миграция enum-downgrade.

> **🔑 Owner-action checklist (pre-launch, НЕ код-блокеры):** (1) заполнить плейсхолдеры оператора в 4 юр-доках + Политика +Цель-7 push + retention профиль-полей; (2) Роскомнадзор ст.22-filing (Google как trans-border процессор — покрывает Gemini+FCM); (3) EAS keystore-gen + **out-of-band backup** (потеря = нельзя обновлять/выйти в стор); (4) RF-OTA-деплой (expo-open-ota на Timeweb S3 + RF CDN) + expo-updates code-signing; (5) RuStore Console + Firebase creds → wire `withRustorePush.js`; (6) подписанный APK на лендинге (`VITE_APK_URL`); (7) prod `docker-compose.yml` с `valkey/valkey:8-alpine` (D-16); (8) prod-secrets `NEURO_API_KEY` + `PHONE_HASH_SALT`; (9) seed 50-100 вещей + 20-30 тестеров (женщины 25-45, локальные).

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

> Статусы на 2026-09-29: OSS-нотисы — частично (`mobile/THIRD_PARTY_NOTICES.md`, `mobile/licenses/`,
> экрана «Лицензии» нет). OTA публикуется регулярно с зарубежного CDN Expo; подписи нет — она
> требует EAS Enterprise ([releasing.md](docs/operations/releasing.md)). `registerForPush` —
> заменён пушами D-129. Лента с 08-2026 — колода `feed_deck` по городу, а не keyset по району.
> Вход через VK ID / Яндекс ID в коде так и не появился; решение о его судьбе после 07-17 не записано.

- **OSS-нотисы (third-party licenses)** — license-гейт 2026-07-17 (по поводу `blurhash`, MIT): в проекте нет NOTICE/экрана лицензий, а зависимостей MIT/BSD уже десятки. Перед публикацией в сторах собрать: backend — список из pyproject (pip-licenses), mobile — `npx react-native-oss-licenses` / expo-ready аналог + экран «Лицензии» в профиле. Час работы, не блокер альфы.
- **Снапшот ленты (stale-while-revalidate)** — предложение из D-64-perf-разбора 2026-07-17: мгновенный показ последней первой страницы из AsyncStorage на холодном старте, свежие данные подменяют только до первого свайпа; протухший свайп глотается как 404-кейс. Требует короткий PM/UX-гейт (поведенческое изменение). ~полдня.
- **OTA: RF-хостинг + code signing — ОБЯЗАТЕЛЬНО до первого реального OTA-пуша.** Сейчас `updates.url` = CDN Expo (зарубеж, противоречит D-16/D-30 — план был self-hosted expo-open-ota на RF) и подпись обновлений не включена (TODO в app.json `_otaNotes`) — без неё скомпрометированный OTA-хост может катить произвольный JS. Пока OTA не публикуем — риск спит; активация канала = сначала этот пункт (полдня-день).
- **Мелкий инфра-долг (2026-07-17):** (а) фото-байты идут через ориджин-Traefik (D-64 фаза 2) — при росте вернуть RU-ветке прямую отдачу с S3 или CDN; (б) релей-VDS 1 ядро — узкое горло VPN-пути при росте, лечится тарифом; (в) mobile `store/consent.ts` FALLBACK_VERSION='1.0' — убрать, когда legal-API стабильно доступен до логина; (г) `registerForPush` — заглушка до D-10.
- **Feed «бесконечный дек минус увиденное» на масштабе** (Sprint 3). Сейчас фид-запрос отфильтровывает `swipe_lefts` + активные `interests` через `NOT EXISTS` (индекс-бэкед) + partial index `ix_items_feed_active (district, id DESC) WHERE status='ACTIVE'`. Свайпер O(1) (3 карточки) + курсорная пагинация (prefetch за 5 карт). **Предел:** если юзер просвайпал ~90% района, запрос сканирует много отфильтрованных индекс-строк, прежде чем набрать 20 свежих. Лечится при необходимости: «last-seen позиция» / кандидатный набор / частичная материализация фида. Преждевременно до реального объёма supply.
- **WS fanout — single-process** (Sprint 3). `ws/manager.py` — in-memory комнаты `user:{id}`, рассчитан на один backend-контейнер альфы. На несколько воркеров/инстансов → вынести в Valkey pub/sub fanout (call-site'ы не меняются). ~~Плановый дом — Sprint 8.~~ **✅ Сделано 2026-07-07 (B-58):** `send_to_user` публикует в Valkey-канал, web-процесс подписан и раздаёт локально; in-process fallback без publisher'а (тесты). Вытащено раньше, т.к. `item:moderated` из воркера (#12) молчал кросс-процессно.
- **Вход через VK ID + Яндекс ID — РЕАКТИВИРОВАНО owner'ом 2026-07-17 (ресёрч реализации в работе).** Юзер по внешней идентичности (149-ФЗ способ №4 — оба провайдера легальны; «вход через Telegram» — запрещён и штрафуем с 07.07.2026, не делать никогда). Ресёрч-база: [docs/research/social-login-2026-07.md](docs/research/social-login-2026-07.md); **имплементационный ресёрч готов: [docs/research/social-auth-implementation-2026-07.md](docs/research/social-auth-implementation-2026-07.md)** (флоу PKCE без SDK, endpoint'ы, кнопки, Apple-4.8-развилка, лид-таймы, ~6-8 дней разработки).
  **Owner-решения 2026-07-17 (зафиксированы, менять только новым решением):**
  1. **VK — БЕЗ телефона.** Не требуем и не досылаем SMS после соцвхода; scope `phone` VK не блокер (заявку подать можно, но флоу от него не зависит).
  2. **Все инварианты вешаются на `User.id`**, а не на номер: идентичность входа — ровно одна из {phone, vk, yandex} (`auth_identities (user_id, provider, external_id, UNIQUE(provider, external_id))`, «либо-либо», мульти-линковка = отдельное будущее решение). SIGNUP_BONUS — «раз на юзера» (анти-фарм делегируется провайдеру: VK/Яндекс-аккаунты сами телефонные и стоят злоумышленнику как SIM); псевдонимизация при удалении, реактивация D-33, баны banned_until — переезжают с phone-ключей на user_id/identity-ключи. `User.phone` → nullable (одна из идентичностей, не обязательный атрибут).
  3. UX: две кнопки «VK» и «Яндекс» ПОД «Продолжить» на текущем экране телефона (на iOS — вероятно, +Sign in with Apple: соцлогины снимают исключение guideline 4.8, ресёрч подтвердит).
  **Перед кодом — HARD RULE #1 гейты заново** (PM+BA+legal+ux+license; особо PM: «бонус раз-на-юзера» = изменение экономики). **Owner заранее (лид-таймы!):** VK Бизнес ID по ИНН ИП + приложение (без верификации бизнес-профиля блок через 60 дней); приложение на oauth.yandex.ru. Смежное (отдельно от входа): `telegramcode`/`vk`-каналы SigmaSMS как доставка кода — легально (канал ≠ авторизация).

---

## Sprint 9 — Delight + публичный профиль (post-MVP, 2026-07-07)

> Не формальный спринт с exit-гейтами (MVP уже feature-complete на S8) — рабочий заход по «оживлению» продукта + одна новая фича. Всё зелёное (бэк ruff/mypy/**285 pytest**, мобилка tsc/eslint).

- **Delight-слой (B-57, брейншторм → 13 фич):** хаптик-грамматика (`lib/haptics.ts`); дека-физика (#1 детент с гистерезисом + вес беру≠мимо, #2 дыхание задней карточки, #3 undo-пружина); #23 конец деки → «Отдать вещь»; #12 живой вердикт модерации на «Готово»; #38/#39/#32 тёплые именные вехи в сделке + `commit`-хаптика подтверждения; жизнь баллов (#16 резерв-🔒, #15 одометр, #47 дефицит-пара); #25 pull-to-refresh; #10 выпилен мёртвый `rn-swiper-list`. Через `impeccable`+`mobile-design` (HARD RULE #3). **Owner-owned:** #37 «Тебя выбрали» + #13 «Вещь дома» — signature-анимация.
- **WS Valkey pub/sub fanout (B-58):** см. выше — чинит доставку #12 + таймаутов сделок из воркера.
- **#41 публичный профиль (D-45, B-59):** `GET /users/{id}/public` + `/items` (whitelist, anti-enum, opt-out `public_hidden`); мобилка `PublicProfileScreen` + входы из карточки заявителя и шапки сделки + opt-out-тумблер. Гейт PM+BA+ux+legal-lite.
- **Sprint-closure аудит (B-60):** favorites IDOR→404; geo re-key per-(owner+snapped) от триангуляции (правит инвертированный B-55); BUG-1 stale reason/meta; M1/M2 гео-purge при отзыве согласия/удалении аккаунта.
- **Открыто / отложено:** try-on на свайп-карточке (D-46, план готов — нужен `FeedItemRead`+`group_key`, consent под входным согласием, gesture-зона, вынос `TryOnSheet`); signature-анимации #37/#13 (owner, ✅ сделаны позже — D-47); ~~preexisting-дыра из BA — `delete_account` не закрывает ACTIVE-вещи удалённого~~ ✅ закрыто (account_service переводит не-терминальные вещи в REJECTED «Владелец удалил аккаунт», проверено 2026-07-17).

---

## Sprint 10 — Офлайн-анонсы + Admin CRM (post-MVP, 2026-07-08)

> Продолжение post-MVP-захода (не формальный спринт с exit-гейтами). В этом же окне ранее: D-44 атомарные категории, **D-47** сигнатурные моменты #37/#13, **D-48** склонение имён (все ✅ — DECISIONS/BUGFIXES B-61/B-62). Ниже — текущая история.

- **D-49 — Анонсы офлайн-свопов (B-63, ✅):** owner-пивот от user-generated эвентов (тот UGC-разбор → BUILD-SLICE) к **admin-only анонсам** — снял ОРИ/149-ФЗ + UGC-модерацию + female-safety-риск. Гейт PM (BUILD-NOW) + ux (APPROVE-WITH-CHANGES) + BA (FR, 12 тестов). Бэк `Event`+`EventSeen` (миграция `b8d3f0a91c47`, lifecycle DRAFT→PUBLISHED→ENDED(ARQ)/CANCELLED, city-таргет + per-user server-`seen`, admin CRUD/publish/cancel, best-effort WS `event:*`). Мобилка: **отдельный** `EventAnnouncementHost` (НЕ signature-moment — `haptics.arrive()`, фото-first, показ 1 раз/эвент по server-`seen`) + `EventBanner` (лента, свой слот) + `EventDetailScreen` (маршрут-диплинк Яндекс + «в календарь»). Побочно починены 2 бага: city-picker не ставил `city` (city-таргет не доходил бы до гео-денай); миграция enum double-create. 16 тестов (311), **вживую на iOS-симе**.
- **D-50 — Admin CRM `frontend-admin` (B-64, 🚧 бэк готов + каркас):** внутренняя Vue-3 CRM (модерация вещей/сделок + публикация эвентов). Вход по **shared-password** (owner-choice, не phone+SMS): `POST /admin/login` (constant-time `hmac`, per-IP rate-limit, 12h-JWT для `ADMIN_USER_ID`) — трейд-офф: нет пер-модераторного аудита. Единственный gap на бэке: `POST /admin/login` + `GET /admin/deals` (список споров) + `/deals/{id}` (детали+чат для resolve на evidence); остальное реюз `/admin/events*`+`/admin/moderation/*`+`/geo/cities`. **8 тестов (319 всего)**, ruff/mypy зелёные. Фронт: каркас (Vite/TS/tokens) + data-слой готовы; **страницы Login/Events(+Form)/Moderation/Deals(+Detail) + router/App.vue — доделать** (продолжение). Форма эвента — ручной lat/lon (owner-choice).
- **Гейт-режим:** owner-directed momentum («приступай без вопросов — данные есть»); self-applied `senior-security` на `/admin/login` (secret env-only, constant-time, rate-limit, prod-guard length). Полный мультиагент-гейт по shared-password отдельно не прогонялся — сейфгарды заложены в код.
- **Итог на 2026-09-29:** CRM достроена и выросла до 29 страниц (магазины, промокоды, аналитика, «Деньги», учётки); есть `frontend-admin/Dockerfile` и CI-джоба `admin`. Shared-password дополнен учётками, инвайтами и passkey (D-87, D-139). Ниже — исходный хвост.
- **Остаётся (продолжение):** доделать страницы `frontend-admin` + router/App.vue + `vue-tsc`/`vite build` зелёные; опц. `frontend-admin/Dockerfile`(nginx) + CI-джоба `admin` (lint+build) + compose-сервис (за VPN/basic-auth); нативный «в календарь» (`expo-calendar`) вместо Google-template; встроенная Яндекс-карта на деталях (сейчас диплинк). PM-метрика D-49: `liquidity_72h` в когорте `event_seen` vs контроль.

---

## Sprint 11 — Алгоритм ленты свайпов (post-MVP, 2026-07-13)

> Замена хронологической ленты (`ORDER BY id DESC`, грабли Дарудара) на воронку приоритизации по [docs/architecture/feed-algorithm.md](docs/architecture/feed-algorithm.md). Гейт алгоритма пройден 2026-07-08 (PM BUILD-NOW · ux · BA · senior-data-scientist). Весь документ §2–§9, Слои 1–4 закодён. `feed_ranking_enabled` дефолт **True** (owner «делай сразу с алгоритмом»).

- **Слой 1 — ранжирование (ядро):** материализованный `Item.feed_score` (Float) + денорм-счётчики (`favorite_count`/`left_count`/`request_count`/`impressions`), индекс `(district, feed_score DESC, id DESC) WHERE ACTIVE`, keyset-пагинация (курсор = id, сервер резолвит score → **мобилу не трогали**, poison-field §3), воркер `recompute_feed_scores` (5-мин cron: flush impressions-буфера Valkey RENAME-swap + rescore). Сигналы: свежесть (2^-age/30) · состояние · **Beta-сжатие спроса** · **Wilson-LB отказов** (гейт ≥20 показов) · newcomer-floored репутация · застой-рампа · фрод. Миграция `c9f4a1e2b7d0`.
- **Слой 2 — presentation_quality:** апгрейд промта **LIVE Claude vision** (step 7, `senior-prompt-engineer`) → 0..1 качество подачи фото, ортогонально состоянию, откалиброван (обычное фото ≈ 0.5). Миграция `d1a4e7c93f52`.
- **§4 FAIR-гейт:** worn за тумблером `include_worn` + авто-подмешивание на тонком инвентаре. Мобилка: тумблер «Показывать и вещи с историей» в `FeedFilterSheet`.
- **§5 анти-хлам/анти-гейминг:** авто-hide crowd-rejected `ACTIVE→NEEDS_REVIEW` (impr≥20 ∧ WLB≥0.60 ∧ уник-left≥8) + self-favorite блок (422) + young-account дампер favorite ×0.5 (fake-farm, логика AND: молодой И без сделок).
- **§8 healing-job:** ночной пересчёт счётчиков из source-таблиц (дрейф ≤24ч).
- **§6 санитария:** жалоба → авто-ре-модерация без «смотрителя» (demote-only, ≥2 разных жалобщика, раз/окно); **off-ramp (D-51, гейт BA+legal; снят вместе с кодом 2026-08-03)** — воркер `offer_handoff` (ACTIVE ≥7д без отклика, кап 2), `POST /items/{id}/handoff` (keep/charity/remove, race-guard, durable-идемпотентность), `CHARITY_PENDING` изолирован от `HANDED_OVER`/`REJECTED`. Мобилка: 3-опционный промпт в `MyItemCard`.
- **§7 cold-start:** ε-greedy разведка (page-1, cursor-safe) + newcomer «кто-то присматривается» WS на первый favorite (once-guard). Мобилка: toast.
- **Слой 4 — персонализация:** per-viewer аффинность по группам (favorites+requests), Valkey-кэш, **within-page re-rank** с сохранением хвоста-курсора (фильтр-пузырь ≤1 страницы).
- **Зелёное:** backend **367 passed**, ruff + mypy чисто · mobile `tsc` чисто · миграции применены на дев · воркер 9 функций · живой фид 200. Миграции: `c9f4a1e2b7d0`, `d1a4e7c93f52`, `e2c7b419a6f3`.
- **🟢 ЗАКРЫТ (HARD RULE #1, оба sign-off'а, 2026-07-13):**
  - `security-reviewer` → **SECURITY APPROVE**: 0 CRITICAL + 0 HIGH. 8 load-bearing инвариантов проверены (poison-field whitelist, IDOR на `/report`+`/handoff`, параметризованный heal-`text()` SQL + affinity-union, race/idempotency, CHARITY_PENDING-изоляция, 152-ФЗ). **2 MEDIUM пофикшены в этом же спринте:** M1 — `needs_handoff` owner-gated в `GET /items/{id}` (не течёт «эту вещь никто не хочет» чужому); M2 — `/report` под per-user daily cost-guard (`enforce_report_quota` 20/день) + threshold 2→3 + `CurrentUser`→`ActiveUser` (temp-banned не может гнать платные ре-чеки). 3 LOW не-блокеры (L2 CHARITY_PENDING photo/geo-retention — осознанно за будущим partner-эпиком).
  - `tester` → **SPRINT CAN BE CLOSED**: 367/367 зелёные (real Postgres+Valkey), ruff/mypy/tsc чисто, регрессия ядра (свайп→заявка→выбор→передача→баллы) зелёная, cursor-safety (explore+persona) / off-ramp race-guard / dampener AND-логика / report dedup / FAIR thin-vs-thick — инварианты **ассертятся**, не просто прогоняются. 4 LOW coverage-gaps (не-блокеры).
- **Остаётся (не-код):** polish-чип «Активна · её видят соседи» на первой вещи новичка (WS-сигнал уже есть); телеметрия/switchback-A-B калибровка весов (§12, все параметры в `Settings` без миграции); опц. Sprint-N+1 coverage: единый тест explore+persona на одной странице, e2e moderation→pq→seed seam.

## Sprint 12 — 🔁 Гардероб (ядро построено; механики поверх шкафа заморожены замером)

> Эпик owner'а: свой гардероб с комбинированием образов + self-host удаление фона + примерка лука. Спека — [docs/architecture/wardrobe.md](docs/architecture/wardrobe.md), карта работ — [docs/architecture/wardrobe-core.md](docs/architecture/wardrobe-core.md); решение — [D-66](docs/DECISIONS.md#d-66). Закрывает vaporware-обещание лендинга («Свой гардероб в телефоне»).

- **Гейты пройдены (2026-07-19):** `product-manager` REVISE (retention-фича, не ликвидность → минимум под обещание лендинга), `business-analyst` APPROVE_WITH_SPEC (полная FR-декомпозиция), `ux-researcher` APPROVE по флоу, `license-engineer` APPROVE self-host bg-removal.
- **6 owner-вопросов закрыты 2026-07-20** (§7 доки, детали в D-66): примерка — **вариант A** (цепочка вызовов), не B+C; отдельная квота примерок под гардероб; лимиты 50 вещей / 20 луков / 6 аксессуаров; отданная вещь серая с плашкой только у giver'а; мини-тег из 4 групп; роллаут фичефлагом.
- **Построено:** модели `WardrobeItem`/`Look`/`LookItem` + CRUD; self-host удаление фона (`rembg` + `isnet-general-use`) в ARQ-воркере; композер на трёх рулетках; примерка лука; полки и комод (D-94/D-95/D-99…D-101); **вход ТАБОМ, а не строкой в профиле** (D-92 — коачмарк из D-66 этим же решением отменён, «в бэклоге не держать»); мультивыбор из фотоплёнки с пакетной вырезкой; камера (D-115); энвелоп списка с серверными счётчиками (D-106); обнаружимость примерки — вход из вещи + префилл композера (D-107).
- **⏸ Заморожено замером на проде 2026-08-19 (D-108):** журнал носки (§3.2), мост «не носишь → отдать» (§3.4), образ дня (§3.3). Причина не в сроках: шкаф завели 6 человек из 74, медиана 2 вещи, пользовательских полок ноль — все три механики работают ПОВЕРХ шкафа, которого ещё нет. Условие разморозки — повторный замер (окно 2026-09-02…09-16) показал наполненность. Заморожено по данным, не отменено.
- **Остаётся из §3.1** (единственное подтверждённое схождение категории — дешёвое заведение вещей): приём картинок через share-sheet (нативка: Android — intent-filter, iOS — отдельный таргет, то есть новая сборка и ревью). Вставка из буфера **вычеркнута** — скриншот в буфер не попадает, а «копировать картинку» аудитория не делает. Засеянный каталог (§3.6) не строим: нечем наполнить.
- **Остаётся из §4.7:** производительность списка (`getItemLayout`, `windowSize`, `removeClippedSubviews`, статичный вариант плитки) — во всём `mobile/src` нет ни одного из них. Обязательно ДО поднятия лимита в 50 вещей: иначе тормоза достанутся ровно тем, кто наполнил шкаф первым.
- **Что изменилось после заморозки (сверено с кодом 2026-09-29):**
  - Потолок 50 вещей снят (D-142, 2026-09-08): вместо него суточные квоты (30 своих кадров, 20 из ленты, 20 товаров магазина) и пагинация списка. Потолок 20 сохранённых образов остался (`wardrobe_max_looks`). Оптимизаций списка из §4.7 в сетке гардероба так и нет — есть только в `FavoritesTray.tsx`.
  - Вырезка фона — не `rembg`: сначала платный пэкшот fashn (D-135), затем self-host ONNX `u2netp` напрямую, в отдельной медиа-очереди.
  - Главный экран гардероба — «Витрина» (D-137); мост «не носишь → отдать» построен через разбор шкафа (D-137, D-142); образ дня построен как пассивная поверхность с погодой (D-116, D-125, D-134). Журнала носки нет.
  - Появились товары магазина в шкафу (Shop, D-0.47) и платная примерка образа (кошелёк LOOK, D-55).
  - Подробно — [wardrobe-core.md](docs/architecture/wardrobe-core.md), [look-of-the-day.md](docs/architecture/look-of-the-day.md).

## Sprint 13 — Shop-first через Admitad (эпик, 2026-09-18)

> Эпик владельца: три ленты «Основная · SWAP Kids · SWAP Даром», магазины через Admitad (путь А,
> уход к магазину по диплинку), кнопка «Отдать» только в Даром (D-149). Живой документ:
> [docs/research/shop-transition-2026-09-18/00-roadmap.md](docs/research/shop-transition-2026-09-18/00-roadmap.md).

- **Фазы 1–2 (гейты, бриф, концепты) — закрыты:** `07-brief.md`, `08-ui-final.md`.
- **Бэк** (Admitad-клиент, магазины и товары, снятие фида, CRM, лента, переход в магазин) — в `main`
  с 2026-09-24 (роадмап §7). **Мобилка** (бар, три ленты, карточка, товар, магазин, фильтры,
  сохранённые, первая сессия) — в `main`, `SHOP_FEED_RELEASE = true` (`mobile/src/lib/shopFeed.ts`).
  **Лендинг** Shop-first — на проде с 2026-09-28, старая главная переехала на `/darom`.
- **Магазины:** 9 коннекторов Admitad (`backend/app/shop/registry.py`); Gate31 и befree добавлены
  2026-09-29; GdeSlon и Zarina удалены (D-167). Описание по коду — [docs/architecture/shop.md](docs/architecture/shop.md).
- **Лента:** волны плана A, C, D, E слиты (D-156, D-158, D-159); волна B и аудит по прод-данным впереди.
- **Гейты 2026-09-24:** security — approve по линиям A и B
  ([A](docs/security-review-2026-09-24-shop-feed-A.md), [B](docs/security-review-2026-09-24-shop-feed-B.md));
  QA — BLOCK с тремя мелкими условиями ([отчёт](docs/qa-review-2026-09-24-shop-feed.md)), роадмап
  пишет, что MEDIUM закрыты.
- **Открыто:** витрина `shop_out` в CRM, уборка сирот в S3, аудит ленты по прод-данным, запись
  ЭКОНИКИ, Gate31 и befree в журнал роадмапа (за владельцем).
- Закрытие спринта: tester + security-reviewer (HARD RULE #1) по итоговому состоянию — не проводилось;
  preflight за владельцем.


## Sprint 14 — SWAP 2.0 «Новый акцент» (эпик, 2026-10-13 → 2026-10-26)

> «Сегодня» (образ дня на ней по погоде), Шкаф, Стиль, Магазины, Нить, примерка, доступ на 30 дней;
> линия Даром и клиент 1.x удалены 25.10 (m20). README эпика и спеки волн —
> [docs/research/new-accent-2026-10-13/](docs/research/new-accent-2026-10-13/README.md).

- **Волны 0–7 собраны и подписаны** (tester PASS + security APPROVE по каждой; итоги — в конце спек
  волн), сверены с холстом. Выпил Даром — `29-darom-removal.md`.
- **Сверка 2.0 с планом и правки 26.10** — [30-v2-build-audit.md](docs/research/new-accent-2026-10-13/30-v2-build-audit.md).
- **Гейт закрытия 2.0 и HR5 (26.10)** — [security-review-2026-10-26.md](docs/security-review-2026-10-26.md):
  tester PASS (4-й заход, полный pytest 2814 passed, jest 976/976), security «вход и данные»,
  «деньги», «новая поверхность», «прод» — APPROVE. Миграция m21 (`shop_favorites.by_system`).
- **Юр-тексты 2.0** переписаны в существующих документах; legal-advisor — approve с правками (внесены).
- **Открыто за владельцем:** preflight, OTA со стеной на 0.1.x, нативные сборки 2.0.0, прогон m20/m21 на
  копии прода, живой eval Нити (`nit-2`), env Coolify, ручные шаги дня релиза; AppMetrica, Data safety /
  App Privacy, уведомление РКН; лендинг под подачу 2.0.
