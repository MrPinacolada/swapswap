# 16 · «Что сломается на проде у живых юзеров» — эпик «Деньги» + инвайты (D-138/D-139)

Дата: 2026-09-07. Линия HARD RULE #5 («зелёные тесты про это не говорят ничего»). Ветка `main`,
рабочее дерево **без коммитов** (43 изменённых + ~40 новых файлов, `git status`). Прод = Coolify,
backend и worker — отдельные ресурсы с отдельным env; compose-файлы до сервера не доезжают
(память `prod-deploy-coolify`). Мигратор — только API: `backend/docker/start-api.sh:10` (`set -e`,
`alembic upgrade head` до uvicorn); `backend/Dockerfile.worker` миграций не гоняет.

Проверено чтением диффа и новых файлов, read-only psql к dev-БД. Тесты не запускались, git не
трогался, код не правился.

## Сводка по рангам

| # | Ранг | Что | Где |
|---|---|---|---|
| H-1 | **HIGH** | Мерж `wardrobe-home-a` (D-137) даёт **две головы alembic** → `upgrade head` падает → `set -e` → крэш-луп backend | `alembic/versions/a1f7c4e02b95_*` (ветка) `down_revision="c7e4a91b60d3"` vs `a2b3c4d5e6f7_money_tables.py:33` тот же родитель |
| H-2 | **HIGH** | Публичный профиль и вещи **любого `is_moderator`** → 404. Если `ADMIN_USER_ID` — личный аккаунт владельца с вещами в ленте, у всех юзеров его профиль «недоступен» | `backend/app/api/users.py:151`, `:203`; мобилка `PublicProfileScreen.tsx:137,222` |
| M-1 | MED | Та же причина в отчётах: `is_moderator` вычеркнут из когорт ликвидности (главная метрика MVP), из себестоимости и «активных» | `services/analytics.py:309,370`; `services/money.py:412,647`; `services/money_monthly.py:150` |
| M-2 | MED | «Постоянные» в `/admin/analytics/money` после миграции = сид 2800 из `fixed_costs`, **env `COST_INFRA_MONTHLY_RUB` на проде становится мёртвым** (фолбэк только на пустую таблицу) | `a2b3c4d5e6f7:149-155`; `api/admin_analytics.py:845`; `services/money.py:218` |
| M-3 | MED | Бейдж сайдбара дёргает `GET /admin/money/summary` (тяжёлая сводка, парсинг `moderation_meta` всех items в Python) при каждом появлении оболочки | `frontend-admin/src/App.vue` (watch showShell) → `stores/money.ts:17` → `money_monthly.summary:671` → `features_grid:416` → `_item_upload_by_month:201` |
| M-4 | MED | Каждый 429/402 с `user_id` → `BackgroundTask` → отдельная сессия + INSERT. Дешёвый путь отказа стал писать в БД | `core/errors.py:103-109`; `services/quota_hits.py:56` |
| L-1 | LOW | Рассинхрон backend/worker безвреден: сигнатура ARQ-джобов не менялась (`kind` — внутренний параметр), новый воркер на старой БД лишь шумит в лог | `workers/enqueue.py:47,61` (без изменений); `workers/look_tryon.py:134-155` |
| L-2 | LOW | `tv` в админ-токенах: replay refresh-токена мобилки того же `ADMIN_USER_ID` теперь гасит и CRM-сессию | `core/security.py` `create_admin_access_token`; `auth_service.py:140` |
| L-3 | LOW | `/vision/detect`: +1 commit на горячем пути до провайдера; сбой изолирован | `api/vision.py:80-91` |
| L-4 | LOW | Новые лог-строки с IP оператора уезжают в `/admin/logs/dump` любому модератору (в т. ч. приглашённому) | `api/admin.py` `_login_with_login` (3 строки), `api/admin_accounts.py:176`; `api/ops.py:117` |
| L-5 | LOW | `USAGE_SINCE = 2026-09-08` зашит константой | `services/money_monthly.py:53` |
| — | OK | Старт с ТЕКУЩИМ прод-env: новых обязательных переменных нет, новые гарды — только `warnings.warn` | см. §3 |
| — | OK | Миграции: NOT NULL — только на новых таблицах; CHECK на `users` проходит; enum в транзакции допустим; индексов на `items` нет; одна голова (пока D-137 не смержен) | см. §1 |
| — | OK | Формат 429/402 и коды ошибок для мобилки не изменились | см. §4 |
| — | OK | SPA-фолбэк nginx покрывает новые роуты; legacy-сессия владельца переживает выкат | см. §5 |

---

## 1. Миграции на прод-данных

**Цепочка.** `c7e4a91b60d3 → a2b3c4d5e6f7 → c4d5e6f7a8b9`, `alembic heads` = одна голова
`c4d5e6f7a8b9` (проверено в рабочем дереве). Но см. H-1.

**H-1 — две головы после мержа D-137.** В ветке `wardrobe-home-a` лежит
`a1f7c4e02b95_wardrobe_review_and_publish_d137.py` с `down_revision = "c7e4a91b60d3"` — тот же
родитель, что у `a2b3c4d5e6f7_money_tables.py:33`. Смерж обеих веток без перецепки →
`alembic upgrade head` отвечает «Multiple head revisions are present» → `start-api.sh:10` под
`set -e` → контейнер API не поднимается, Coolify его перезапускает — **крэш-луп прода, точно как
02–09.08**. CI это не ловит (гоняет `upgrade` на пустой базе одной ветки), preflight — тоже
(проверки `alembic heads` там нет). Отчёт BE-A (08 §Отклонения п.1) это предсказал, но только
для dev-БД. **Чинить до мержа**: перецепить `a1f7c4e02b95` на `down_revision = "c4d5e6f7a8b9"`
(или наоборот, если D-137 поедет первым) и добавить `alembic heads | wc -l == 1` в
`scripts/preflight.sh --backend`.

**NOT NULL без default на существующих строках.** Нет: обе миграции создают только новые таблицы
(`acquisition_spend`, `fixed_costs`, `founder_hours_log`, `money_settings`, `feature_usage`,
`feature_quota_hits`, `admin_accounts`, `admin_invites`). `ALTER TABLE … ADD COLUMN` не
встречается ни разу. `admin_accounts.consent_version/consent_at` NOT NULL без default
(`c4d5e6f7a8b9:59-60`) — таблица пустая, безопасно.

**CHECK `phone NOT LIKE 'admin:%' OR is_moderator`** (`c4d5e6f7a8b9:111-115`). Существующие
префиксы в `users.phone`: нормальные `+7…`, `seed:{slug}`, `pseudo:{hmac}` (D-32), `purged:`.
Ни один не начинается с `admin:`; строка `admin:*` структурно не проходит `normalize_phone`
(буквы и двоеточие вырезаются, `models/user.py:12-17`), значит через `/auth/*` появиться не могла.
`is_moderator` NOT NULL (`models/user.py:71`), NULL-ветки нет. На dev-БД: 1 строка `admin:anya.t`
(id 77, is_moderator=t) — это смоук BE-B, на проде таких нет. Создание CHECK сканирует `users`
под `ACCESS EXCLUSIVE`; при альфа-объёме (<1000 строк) — миллисекунды; `env.py:58-59` ставит
`lock_timeout`/`statement_timeout`, так что зависший лок уронит миграцию, а не прод.

**Enum `ADD VALUE IF NOT EXISTS` в транзакции** (`c4d5e6f7a8b9:106-107`). `alembic/env.py:65-66`
гоняет ВСЕ ревизии одним `context.begin_transaction()` (без `transaction_per_migration`), то есть
обе миграции — одна транзакция. На PG16 `ADD VALUE` внутри транзакции разрешён; запрет — на
*использование* нового значения в той же транзакции. Проверено: ни `a2b3c4d5e6f7`, ни
`c4d5e6f7a8b9` не пишут в `admin_audit_log`; единственный `INSERT` — сид `fixed_costs`
(`a2b3c4d5e6f7:149-155`), enum не трогает. Прецедент — 9 прошлых миграций с тем же приёмом
(`b2d4f6081c37`, `c7a4e9b21f36`, …), все прошли на проде.

**Сид `fixed_costs` (M-2).** Две строки на 2800 ₽ — желаемо по 07-decisions §A.1. Но
`api/admin_analytics.py:845` теперь передаёт `money_tables.fixed_costs_monthly_total(session)`,
а `money.py:218` берёт env только при `None` (пустая таблица). Следствие: **что бы ни стояло в
`COST_INFRA_MONTHLY_RUB` в Coolify — после миграции цифра равна 2800**. Дефолт в коде —
`config.py:729` `cost_infra_monthly_rub: float = 2800.0`; значение прод-env из репозитория не
видно (releasing.md §«Переменные не приезжают»). Если владелец когда-то выставил там иное — цифра
«Постоянные» в отчёте прыгнет молча, а правка env перестанет на что-либо влиять. Проверить в UI
Coolify; при расхождении — поправить строки `fixed_costs` через CRM (`/money/fixed`) сразу после
выката, а переменную из env убрать, чтобы не вводила в заблуждение.

**Индексы на больших таблицах.** Только на новых пустых таблицах (`ix_acquisition_spend_spent_on`,
`ix_founder_hours_log_worked_on`, `ix_feature_usage_feature_created`,
`ix_feature_quota_hits_feature_hit_on`, unique на `admin_accounts`/`admin_invites`). На `items`,
`users`, `deals` новых индексов нет — проверено grep'ом по обеим миграциям.

**`python -m app.seed`** после миграции (`start-api.sh:11`) новые таблицы не трогает (grep по
`app/seed.py` и `seed_service.py`: ни `fixed_costs`, ни `admin:`, ни `is_moderator`).

**Откат** — не поддерживается (D-112), `downgrade` в `c4d5e6f7a8b9:118-127` enum не чистит и это
честно написано. Путь назад = бэкап **до** деплоя.

## 2. Порядок выката backend vs worker

**Сигнатуры ARQ-джобов не менялись.** `workers/enqueue.py:47` (`run_look_tryon`) и `:61`
(`run_daily_look_render`) — вне диффа, аргументы позиционные, как были. Параметр `kind` появился
только у внутренних `process_look_tryon`/`_process_look_tryon` (`look_tryon.py:170,256`), а
`run_daily_look_render:601` передаёт его сам. Старый бэк → новый воркер: джоб без `kind`
невозможен (его нет в контракте очереди). Новый бэк → старый воркер: тот же контракт, `TypeError`
нет, джобы не теряются.

**Новый воркер × старая БД** (если Coolify поднимет воркер раньше API): `_record_usage`
(`look_tryon.py:134-155`) ловит `Exception` и пишет `look_tryon: учёт расхода не записан` —
цепочка примерки не падает. `retention.py:304` добавил `User.phone.not_like('admin:%')` — обычный
WHERE, колонка есть. `models/__init__.py` импортирует новые модели без запросов. **Итог: окно
рассинхрона стоит только строк в логе и недосчёта журнала расхода** — терпимо, но воркер всё
равно катить тем же коммитом сразу за API (releasing.md §«Порядок»).

**Старый воркер × новая БД**: ничего нового не читает, CHECK на `users` его не касается (он
никогда не пишет `admin:`). **Старый API × новая БД** (перекрытие контейнеров в Coolify во время
миграции): схема аддитивна, старый код новых таблиц не знает. Безопасно.

**Порядок:** бэкап → preflight `--backend` → **backend** (миграции внутри старта) → **worker** тем
же коммитом → `frontend-admin`. Наоборот с фронтом (SPA раньше бэка) — `/admin/money/*` и
`/admin/me` отдают 404: `stores/auth.ts:53-57` это гасит (`me=null`, гард пускает), бейдж молча
ноль (`stores/money.ts:22`), страница «Деньги» покажет ошибку загрузки. Не авария, но зачем.

## 3. Стартовые гарды — бэк обязан подняться с текущим прод-env

**Новых обязательных переменных нет.** Все поля `config.py:1063-1078` (`admin_login_login_*`,
`admin_invite_*`, `admin_consent_version="v1"`) с дефолтами; `admin_invite_ttl_hours` —
`Field(72, ge=1)` — упадёт только если оператор выставит 0 (переменной в проде нет).

**Прод-валидатор** (`config.py:1237-1248`, R-40): `admin_password and admin_user_id <= 0` →
`warnings.warn`, не `raise`. `PYTHONWARNINGS=error` нигде не выставлен (Dockerfile,
`logging_setup.py`, `pyproject.toml`) — предупреждение уйдёт в stderr при старте и всё.
WebAuthn-гард (`config.py:1257-1278`) не изменён и по-прежнему висит на `webauthn_required`.

**Ленивость:** `dummy_hash()` — `functools.cache`, зовётся только из `authenticate`
(`security.py:127-133`); семафор scrypt создаётся при первом `await` под текущим loop'ом
(`security.py:136-149`) — импорт `core.security` воркером/alembic ничего не считает.
`quota_hits._sm()` лениво берёт `SessionFactory` (`quota_hits.py:34-40`).

**`get_moderator(request, …)`** получил новый параметр `Request` — все вызовы идут через
`Depends`, прямых вызовов `get_moderator(` в `app/` нет; `_bearer_amr` переименован в
`bearer_amr`, остатков старого имени нет (grep по `app/` и `tests/`).

**Скрипт `scripts/check_prod_config.py`** новые гарды не знает (там ретеншн-окна и S3), но и
новых фатальных гардов нет — запускать всё равно стоит как регресс-чек текущего env.

## 4. Живые пользователи мобилки

**H-2 — профиль модератора → 404.** `api/users.py:151` и `:203` добавили `or target.is_moderator`
в условие 404 для `GET /users/{id}/public` и `/users/{id}/items`. Формулировка R-56 — «админ-строка
`admin:{login}` не перечисляется», но код проверяет **флаг**, а не префикс. Кто на проде
`is_moderator`: по D-24 (`DECISIONS.md:205`) флаг «выставляется через DB-seed / admin-CLI
вручную», `app/seed.py` модераторов **не создаёт** (grep пустой), в `deploy-timeweb.md:55`
`ADMIN_USER_ID=<id сид-модератора>` — то есть кто-то был поднят руками `UPDATE users SET
is_moderator=true`. Дев-паттерн ровно такой (память `dev-runtime-setup`: юзер 28, личный
дев-номер `+79990000777`), и на dev-БД у него **3 ACTIVE вещи из 20** (psql, read-only).
Если владелец на проде поступил так же со своим боевым номером (а иных модераторов до этого
эпика не существовало, D-50 §«Трейд-офф»), то после выката:

- лента и сделки его вещи показывают как раньше (`feed`/`deal_service` `is_moderator` не
  фильтруют — grep по `app/services`), но тап по отдающему из карточки
  (`FeedScreen.tsx:892` → `PublicProfile`), из шторки избранного (`FavoriteDetailSheet.tsx:391`)
  и из чата сделки (`DealChatScreen.tsx:722`) → `ApiClientError 404` →
  `PublicProfileScreen.tsx:137` `setNotFound(true)` → экран **«Профиль недоступен»** (`:222-226`);
- для юзера это выглядит как «отдающий меня заблокировал / удалился» — ровно тот сигнал, что D-63
  отдаёт при блокировке.

Ни один зелёный тест это не ловит: `test_admin_accounts` проверяет 404 на `admin:`-строке,
а не на владельце с вещами. **Правка (одна строка ×2):** заменить `target.is_moderator` на
`is_admin_phone(target.phone)` (`models/user.py:26`) — это буквально то, что требует R-56, и
владелец-как-даритель остаётся видимым. Если владелец подтвердит, что `ADMIN_USER_ID` —
отдельная сервисная учётка без вещей, ранг падает до LOW, но правку всё равно стоит сделать:
следующая ручная выдача `is_moderator` живому человеку повторит проблему.

**M-1 — та же ошибка в отчётах.** `services/analytics.py:309` и `:370` (`AND u.is_moderator =
false` в SQL когорт ликвидности по городам и неделям), `services/money.py:412` (`report`) и
`:647` (`_active_30d`), `money_monthly.py:150` (`_excluded_users`) — везде **флаг**, не префикс.
Если модератор = владелец-даритель, из **главной метрики MVP** (% вещей, нашедших хозяина за 72 ч)
исчезают его вещи и сделки, из себестоимости — его расход (примерки, детект), из «активных» —
он сам. Для приглашённых `admin:*` это правильно; для владельца — искажение отчёта, которое
он сам не заметит (цифры просто станут чуть меньше). Та же правка: фильтровать по
`phone NOT LIKE 'admin:%'` (или `is_moderator AND phone LIKE 'admin:%'`).
Смежно: `admin_user_service.py:213` («Люди») уже сделан по префиксу — вот образец.

**Legacy-токены CRM (без `tv`).** `deps.py:190-193`: `tv is None` → проверка пропускается,
токен валиден до своего 12-часового TTL. Дальше `get_moderator:249-252`: строки в
`admin_accounts` для `ADMIN_USER_ID` нет → старый путь `_require_passkey_factor` без изменений.
Открытая вкладка владельца после выката **не разлогинится** — `GET /admin/me` (`admin_accounts.py:254`)
отдаст 200 с `is_superadmin=true`.

**L-2 — `tv` теперь есть в новых админ-токенах.** Единственный bump вне D-139 —
`auth_service.py:140` (replay отозванного refresh-токена мобилки = «кража» → отзыв всей семьи).
Если `ADMIN_USER_ID` — тот же аккаунт, что владелец использует в приложении, гонка refresh на двух
устройствах погасит и CRM-сессию (раньше она была иммунна — `tv` в ней не было). Симптом: внезапный
логаут админки, лечится повторным входом. Принять как есть, знать.

**429/402 — тело и коды не изменились.** `_envelope` в `core/errors.py` не тронут;
`response.background` добавляется к готовому `JSONResponse` (`errors.py:103-109`) — заголовки и
JSON те же. Коды: `upload_quota_exceeded` (`ratelimit.py:184`), `vision_detect_quota_exceeded`
(`:252`), `wardrobe_upload_quota_exceeded` (`:432`), `look_tryon_quota_exceeded` (`:448`),
`tryon_no_credits` / `look_no_credits` (`billing_service.py:100-113`) — строка в строку.
`_enforce_day_bucket(…, exc: Callable[[], AppError], *, user_id=None)` — тип `exc` не менялся,
`isinstance(err, QuotaHit)` мягкий, все вызовы внутри `ratelimit.py`; чужого типа исключения
никто не получит. `NoCredits(wallet, *, user_id=None)` — новый аргумент keyword-only с
дефолтом, старые вызовы совместимы.

**M-4 — цена отказа.** Раньше 429 был самым дешёвым ответом (один `GET` в Valkey). Теперь каждый
`QuotaHit` с `user_id` → `BackgroundTask` → `SessionFactory()` → `INSERT … ON CONFLICT DO
NOTHING` (`quota_hits.py:47-62`). Клиент, долбящий `/items` после квоты (баг ретрая в мобилке или
бот с валидным токеном), превращается в поток INSERT'ов на БД — конфликт дешёвый, но соединение
из пула на каждый запрос. Per-IP окно на этих ручках отдельно не стоит (квота — дневная, по
юзеру). На альфа-нагрузке не страшно; мониторить `quota_hits: запись не прошла` в логах и, если
всплывёт, дедупить в Valkey (`SETNX user:feature:day`) до похода в БД.

**L-3 — `/vision/detect`.** `api/vision.py:80-91`: `emit` + `FeatureUsage` + `commit` **до**
`provider.detect` — плюс один round-trip к БД (единицы мс против секунд у провайдера). Обёрнуто в
`try/except Exception` с `rollback` под `suppress` — падение БД распознавание не ломает; после
`commit` сессия дальше не используется. Единственная тонкость: `emit(session, "vision_detect")`
без `session_id` — событие «вечное» (не чистится ретеншном по сессиям), это по 08-отчёту
намеренно.

**`ops._is_moderator`** (`ops.py:43-53`): +1 запрос `admin_accounts` на `/health/*` с токеном;
`/health` без токена не затронут.

## 5. Админка (SPA)

- **Роуты.** `frontend-admin/nginx.conf:21` `try_files $uri $uri/ /index.html` — покрывает
  `/money/:tab?`, `/admins`, `/invite`, `/enroll-passkey` (`router.ts`). `/invite#<token>` —
  фрагмент до nginx и до бэка не доходит вовсе.
- **`<meta name="referrer" content="no-referrer">`** (`index.html`) — режет Referer на исходящих
  ссылках; на API-вызовы не влияет (CORS по Origin, не Referer).
- **`VITE_API_BASE`** — `Dockerfile` не менялся, build-arg тот же.
- **`stores/auth.ts`.** `ensureMe` → `loadMe:44-63`: 401 → глобальный хендлер → logout (для
  владельца не случится, см. §4); 404/5xx/сеть → `me=null`, гард пропускает. `router.ts` ждёт
  `ensureMe()` один раз на вкладку. Для супера без ключей `mustEnroll=false`
  (`admin_accounts.py:271`), ничего не меняется.
- **M-3 — бейдж.** `App.vue` `watch(showShell)` → `refreshMoneyBadge()` → `GET /admin/money/summary`
  ради одного числа `hours.pending_rows`. Сводка — это `features_grid` (12 месяцев × 8 фич,
  `money_monthly.py:416`) плюс `_item_upload_by_month:201-228`, который **выбирает `items` и
  парсит `moderation_meta.attempts[].at` в Python** (O(items)), плюс `_active_in_month`,
  `_daily_waste_by_month`, часы, FX. Сегодня это ~20+ запросов при каждом первом открытии
  админки; `loaded`-флаг ограничивает одним вызовом на вкладку, ошибки глотаются. На альфе
  переживём, но по мере роста `items` первый рендер админки начнёт «висеть» на бейдже.
  Дешёвая замена: `GET /admin/money/hours?…` c `totals.pending_rows` (уже есть в контракте
  08 §Роутеры) или отдельный `GET /admin/money/badge`.
- **CSV-экспорт** (`admin_money.py:62,98,137`) без лимита строк — таблицы вводятся руками,
  десятки строк; `csv_bytes` строит всё в памяти (`money_tables.py:459`). Ок.

## 6. Регресс отчёта для владельца

- «Постоянные» — 2800 ₽ и до, и после (сид = дефолт кода), **если** прод-env не переопределял
  `COST_INFRA_MONTHLY_RUB` (M-2, проверить в Coolify).
- `is_moderator` вычеркнут из per-user таблицы и `active_users` (`money.py:412,647`) — правильно
  для `admin:*`, неверно для владельца-как-юзера (M-1). Рекомендация — фильтр по префиксу.
  Тест `test_money_report.py::test_отдаёт_ставки_вместе_с_числами` переписан под «модератора
  в отчёте нет» (08 §Отклонения п.8) — при правке фильтра тест придётся вернуть к разделению
  «владелец-модератор виден, `admin:*` — нет».

## 7. Прочее

- **Логи (L-4).** Новые строки: `admin login login=<sha256[:8]> ip=… outcome=…` ×3
  (`admin.py` `_login_with_login`), `admin invite accepted account= user= ip=`
  (`admin_accounts.py:176`), `quota_hits: запись не прошла user=…`, `vision_detect: учёт вызова не
  записан user=…`, `look_tryon: учёт расхода не записан kind=…`. Токен, пароль, хеш — нигде
  (проверено grep'ом по `_log.`). IP оператора попадает в `GET /admin/logs/dump` (`ops.py:117`),
  доступный любому `is_moderator`, включая приглашённых, — ПД оператора у оператора; принять.
  Объём — единицы строк в день.
- **L-5.** `USAGE_SINCE = 2026-09-08` (`money_monthly.py:53`): если выкат сдвинется, сентябрь
  покажет `0` вместо прочерка по `tryon_look`/`daily_look` — поправить константу в день выката.
- **`ops_notify`** выбирает адресатов по `is_moderator` (`ops_notify.py:91`) — `admin:*`-строки
  попадут в выборку, но у них нет `telegram_consent`/линка, отправка молча пропускается.
- **Untracked `tmp-*`, `marketing/ads/`** — в build-context (`./backend`, `./frontend-admin`) не
  входят, Coolify собирает из git; на образ не влияют.
- **Ничего не выкатится, пока не закоммичено**: Coolify тянет из git, а рабочее дерево — 80+
  файлов без коммита (правило «не коммитить по привычке» — значит коммит должен быть явным
  шагом чек-листа).

---

## Чек-лист владельцу перед выкатом

**До коммита**
1. [ ] **H-2/M-1**: заменить `target.is_moderator` → `is_admin_phone(target.phone)` в
   `api/users.py:151,203`; фильтры в `analytics.py:309,370`, `money.py:412,647`,
   `money_monthly.py:150` — на префикс `admin:`. Либо подтвердить, что `ADMIN_USER_ID` на проде —
   сервисная учётка без вещей/сделок (см. проверку ниже) — тогда правку можно отложить, но не
   отменить.
2. [ ] **H-1**: решить порядок с D-137. Если `wardrobe-home-a` мержится после — перецепить
   `a1f7c4e02b95` на `down_revision="c4d5e6f7a8b9"`. Добавить в `preflight.sh --backend`
   проверку `alembic heads` = 1.
3. [ ] `USAGE_SINCE` = реальная дата выката (`money_monthly.py:53`).
4. [ ] `./scripts/preflight.sh --backend` зелёный.
5. [ ] Явный коммит + push (рабочее дерево сейчас не закоммичено).

**В Coolify (backend И worker — env раздельные)**
6. [ ] Новых обязательных переменных нет. Проверить `COST_INFRA_MONTHLY_RUB`: если задана и
   ≠ 2800 — после выката поправить строки `fixed_costs` в CRM и удалить переменную (M-2).
7. [ ] `ADMIN_USER_ID > 0` (иначе R-40-warning и нет супер-функций: `/admins`, инвайты).
8. [ ] Для **первого инвайта** (не для выката): `WEBAUTHN_RP_ID=admin.<домен>`,
   `WEBAUTHN_ORIGINS=https://admin.<домен>` — иначе enrollment ключа у приглашённого падает
   немым `SecurityError` (09 §Открытые, 11 §8.1).
9. [ ] В текущем (старом) контейнере: `docker exec <backend> python scripts/check_prod_config.py`
   и проверка H-2:
   `SELECT u.id, left(u.phone,4), u.is_seed, (SELECT count(*) FROM items i WHERE i.owner_id=u.id AND i.status='ACTIVE') AS active_items, (SELECT count(*) FROM deals d WHERE d.giver_id=u.id OR d.receiver_id=u.id) AS deals FROM users u WHERE u.is_moderator;`
   — если у модератора `active_items > 0` или `deals > 0`, H-2 реален для живых юзеров.

**Выкат**
10. [ ] Бэкап БД (D-112: отката миграций нет; `operations/backups.md`).
11. [ ] backend → worker (тот же коммит, разрыв в минуты) → frontend-admin.

**После выката — что проверить**
12. [ ] Логи API: `alembic` прошёл (`INFO … Running upgrade c7e4a91b60d3 -> a2b3c4d5e6f7`,
    `-> c4d5e6f7a8b9`), строка `swap.startup: providers: …` одинаковая у backend и worker, нет
    `ADMIN_PASSWORD is set but ADMIN_USER_ID is 0`.
13. [ ] `SELECT version_num FROM alembic_version;` = `c4d5e6f7a8b9`; `SELECT count(*) FROM
    fixed_costs;` = 2; `\d users` содержит `ck_users_admin_phone_is_moderator`.
14. [ ] CRM в уже открытой вкладке владельца **не разлогинилась**; `GET /admin/me` → 200,
    `is_superadmin=true`, пункт «Админы» виден; `/analytics/money` «Постоянные» = 2800 (или
    ожидаемая цифра).
15. [ ] Мобилка под обычным юзером: открыть вещь владельца (если он даритель) → тап по имени →
    профиль открывается, не «Профиль недоступен».
16. [ ] `POST /vision/detect` (автодетект при загрузке) — latency не изменилась заметно; в
    `analytics_events` появилась строка `vision_detect`, в `feature_usage` — `vision_detect`.
17. [ ] Упереться в дневную квоту загрузок тестовым аккаунтом → 429 с прежним телом
    `upload_quota_exceeded` → строка в `feature_quota_hits`.
18. [ ] Первые сутки смотреть в Loki: `quota_hits: запись не прошла`, `vision_detect: учёт вызова
    не записан`, `look_tryon: учёт расхода не записан` — их не должно быть; если есть — окно
    рассинхрона worker/API или проблема с пулом БД.
