# 12 · QA-вердикт — эпик «Деньги + инвайты админов + редизайн /analytics»

Дата: 2026-09-07. Ветка `main`, незакоммиченное рабочее дерево (43 modified + ~40 new).
Это **не** закрытие спринта, а функциональный sign-off эпика. Security-линия — отдельно
(`security-reviewer`), здесь не учитывается. Git не трогал; в app-коде ничего не менял —
добавлен только `backend/tests/test_epic_edges.py`.

Skill `engineering-skills:senior-qa` загружен и применён: его инструменты (Jest/RTL-стабы,
Istanbul-анализ, Playwright-скаффолд по Next.js-маршрутам) к этому репо не прикладываются —
бэк на pytest, фронт без тестового раннера (см. F-5). Из skill'а взяты подход «AC → именованный
тест», анализ пробелов покрытия по критериям и паттерн изолированных фикстур; результат — таблица
§3 и восемь новых краевых тестов §5.

## Вердикт: **APPROVE** (с замечаниями LOW/INFO, блокеров нет)

## 1. Итоги прогонов

| Проверка | Результат |
|---|---|
| `uv run pytest -q` (полный, последовательно, `swap_test`) | **1795 passed**, 133 warnings, 255.7 s |
| `tests/test_epic_edges.py` (новые, после полного прогона) | **8 passed** → всего **1803** |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 74 «would reformat», **все 74 — вне рабочего дерева эпика** (пересечение со списком `git status -- backend` пустое). BE-A называл 45 — это те же файлы без `alembic/versions/*` (28) и `scripts/funnel_dump.py` (1): 74 − 29 = 45, сходится |
| `uv run mypy app` | Success, 199 файлов |
| `uv run alembic heads` | одна голова `c4d5e6f7a8b9` |
| `alembic upgrade head` на dev `swap` | idempotent (уже на head, no-op) |
| Round-trip на `swap_test_money` | схема пересоздана с нуля → `upgrade head` → `downgrade -1` (→ `a2b3c4d5e6f7`) → `downgrade -1` (→ `c7e4a91b60d3`, все 8 таблиц исчезли) → `upgrade head`: 8 таблиц, сид `fixed_costs` = 2 строки, 6 значений `admin_audit_action`, `ck_users_admin_phone_is_moderator` на месте |
| `frontend-admin`: `npm run build` (`vue-tsc --noEmit && vite build`) | зелёный |
| `frontend-landing`: `pnpm build` | зелёный |
| `mobile/` | не тронут — в `git status` нет ни одного пути под `mobile/` |

Регрессия прошлых спринтов — внутри полного прогона: `test_admin_passkey` 24, `test_admin_crm` 9,
`test_admin_audit` 13, `test_moderation` 135, `test_moderation_queue` 9, `test_deal_flow` 35,
`test_deal_confirm` 34, `test_tryon` 14, `test_billing` 18, `test_wardrobe_daily` 56,
`test_look_tryon` 35, `test_vision_detect` 16, `test_retention` 52, `test_ops` 41 — все зелёные.

**Переписанный тест** `test_money_report.py::TestEndpoint::test_отдаёт_ставки_вместе_с_числами` —
правка **легитимна**: старая версия утверждала, что модератор ЕСТЬ в строках отчёта, что прямо
противоречит R-58/AC-25; новая добавляет обычного пользователя, проверяет его присутствие и
отсутствие модератора. Плюс два новых теста (`fixed_costs` → `infra_monthly_rub`, передача
`infra_monthly_rub=2500`). Остальные изменения файла — переформатирование строк под line-length 100.

## 2. Живой dev-бэк (`http://localhost:8000`, uid 28, dev-JWT)

- `GET /admin/me` → 200, `is_superadmin=false` (ADMIN_USER_ID в запущенном бэке не задан), `amr=[]`.
- `GET /admin/money/summary` → 200: `month=2026-08`, `partial=false`, `last_completed=2026-08`,
  `current=2026-09` (AC-6 живьём); `fixed_rub=2800`, `fixed_costs_empty=false`, `active_users=2`,
  `per_active=1406.62`, `runway 17.77 → 2028-01`, `hours.pending_rows=1`, `hours_per_handed=1.67`.
- `GET /admin/money/summary?month=2027-01` → 422 `month_in_future`.
- `GET /admin/money/features?months=3` → 200: `detect/wardrobe_add/daily_look` за июль–август
  `null` с `no_data_before=2026-09`, `login_code.quota_hits_users` всегда `null` (по построению).
- `GET /admin/money/fixed-costs` → сид 2200 + 600 = 2800 (`empty=false`).
- `GET /admin/money/acquisition/export.csv` → `text/csv`, BOM, `;`, CRLF, `167`/`100`/`80`/`138` —
  те же целые, что в JSON.
- `GET /admin/analytics/money` → `infra_monthly_rub=2800` (из таблицы), в `rows` нет uid 28/77.
- `GET /admin/accounts` → 403 `forbidden` (не супер). `POST /admin/login {login:"ANYA.TEST", pw:wrong}`
  → 401 `invalid_credentials`.

## 3. Acceptance criteria (02-ba-gate §5) → тесты

`✓` покрыто тестом · `◐` частично (бэк тестом, UI — скриншотом/кодом) · `✗` не покрыто.

| AC | Статус | Где |
|---|---|---|
| 1 пустые `fixed_costs` → 0 + баннер | ◐ | `test_money_tables::TestFixedCosts::test_пустая_таблица_это_явно_пусто`, `test_money_monthly::TestSummary::test_пусто_везде_и_не_падает` (`fixed_costs_empty=true`); баннер — `SummaryTab.vue:236` (`v-if="d.month_now.fixed_costs_empty"`), автотеста UI нет |
| 2 yearly 12000 → 1000 | ✓ | `TestRounding::test_годовая_сумма_делится_бэком`, `TestFixedCosts::test_годовая_сумма_и_итог`; + `test_epic_edges::test_годовая_тысяча_это_83_в_месяц_и_в_сводке` (1000 → 83, доезжает до `fixed_rub` сводки) |
| 3 `items_brought=0` → «—» | ✓ | `TestAcquisition::test_ноль_вещей_даёт_прочерк_а_не_ноль` |
| 4 два `vk_ads` → одна строка | ✓ | `TestAcquisition::test_по_каналам_две_строки_vk_в_одну` |
| 5 капитал 50000 / расход 0 → «—» | ✓ | `TestSummary::test_пусто_везде_и_не_падает` (`runway_months is None`) |
| 6 07.09 → «последний» = август | ◐ | `TestMonths::test_последний_месяц_это_завершённый`, `TestSummary::test_по_умолчанию_завершённый_месяц`, `TestEndpoints`; живой бэк (§2); подписи UI — `SummaryTab.vue:191-217` («· идёт», «цифры неполные»), скриншот `tmp-money-admin-preview/money-summary-1280.png` — селектор на «август 2026» |
| 7 нет инструментированных месяцев → «—», не падает | ◐ | `TestSummary::test_пусто_везде_и_не_падает`, `TestFeaturesGrid::test_null_до_инструментовки`; UI `SummaryTab.vue:137` (`top_feature` null-safe), автотеста UI нет |
| 8 три `POST /vision/detect` → detect Сен = 3 | ✓ | `test_feature_usage_hooks::test_детект_пишет_событие_и_журнал_только_при_вызове` (3 события + 3 строки) + `TestFeaturesGrid::test_null_до_инструментовки` (событие → ячейка сетки) |
| 9 два `attempts` → `item_upload`=2 | ✓ | `TestFeaturesGrid::test_ретрай_модерации_второй_проход_а_text_only_не_проход` |
| 10 рендер впустую / показан до полуночи | ✓ | `TestFeaturesGrid::test_рендер_впустую` (источник по 07 — `feature_usage`, не `looks.revealed_at`), `test_feature_usage_hooks::test_показ_образа_дня_идемпотентен` |
| 11 три 429 за день → одна строка, 1 человек | ✓ | `test_429_детекта_одна_строка_в_день`, `TestFeaturesGrid::test_упёрлись_считает_людей_а_не_разы` |
| 12 проглоченный кап → строка есть | ✓ | `test_проглоченный_кап_рендера_всё_равно_в_журнале` |
| 13 плашка «заполнить после ДД.ММ» | ◐ | бэк: `TestHours::test_строка_без_переданного` (`fill_after`, `pending`); UI — скриншот `money-hours-1280.png` («● Пора заполнить», «после 18.09»), автотеста UI нет |
| 14 `{hours:3, transferred:0}` → «—» | ✓ | `TestHours::test_строка_без_переданного`; + `test_epic_edges::test_часы_ноль_и_пусто_различаются` (0 ≠ null, `last_month_with_handed=null`, CSV) |
| 15 CSV = экран | ◐ | acquisition — `TestCsv::test_формат_и_числа_как_на_экране` (побайтно), `test_пустая_ячейка_для_прочерка`; fixed-costs/hours — только заголовок+BOM (`test_три_выгрузки_доступны`) + мой тест на нули/прочерки в hours; полной сверки чисел для двух из трёх вкладок нет |
| 16 инвайт одноразовый, `token_hash`, токен один раз | ✓ | `test_admin_accounts::test_invites_are_super_only_and_list_never_returns_token`, `test_token_never_appears_in_logs` |
| 17 истёкший → единый `invite_invalid` | ◐ | `test_invalid_invite_states_are_indistinguishable` (4 состояния, тела побайтно равны); UI — скриншот `invite-invalid-1280.png` |
| 18 гонка accept → ровно один аккаунт | ✓ | `test_concurrent_accepts_create_exactly_one_account` (8 параллельных → 1×201 + 7×404) |
| 19 `Ivan` vs `ivan` → 409 | ✓ | `test_login_taken_409_does_not_consume_invite` (`ANYA` на занятый `anya`) |
| 20 без ключа — только enrollment | ✓ | `test_gate_without_keys_allows_only_enrollment` (5 чужих ручек → 403 `passkey_enrollment_required`). Реальный allowlist шире формулировки AC — см. F-1 |
| 21 MFA обязателен при `WEBAUTHN_REQUIRED=false` | ✓ | `test_gate_with_keys_requires_webauthn_regardless_of_flag` (`assert webauthn_required is False` → 401 `passkey_required`), `test_gate_without_keys…` (`me.mfa_required=true`) |
| 22 неверный логин ≡ неверный пароль | ✓ | `test_login_failures_are_identical_and_scrypt_always_runs` (три тела равны, dummy-scrypt) |
| 23 отключённая учётка ≡ неверный пароль | ✓ | тот же тест (третий исход — `disabled`) |
| 24 приглашённый на `/admins` → 403 | ✓ | `test_disable_kills_live_session…` (403 `forbidden` на `disable`), `test_invites_are_super_only…`; + `test_epic_edges::test_приглашённый_с_ключом_не_супер` (5 супер-ручек, чтение и запись); UI-гард `router.ts:73` |
| 25 `admin:*` не в отчёте | ◐ | `test_money_report::test_учётка_crm_вне_отчёта_даже_с_посевом`, `::test_отдаёт_ставки…`, `TestFeaturesGrid::test_посевные_и_учётки_crm`, `TestSummary`; + `test_epic_edges::test_учётка_crm_не_активна_за_30_дней` (`active_users_30d`, и с `include_seed`). Не покрыты тестом SQL-когорты `services/analytics.py:310,370` (read-only SQL для прод-БД, фильтр в одну строку — проверен чтением) |

Итого: 17 ✓ · 8 ◐ · 0 ✗ · 0 failing. Все «◐» — либо UI-часть без автотеста (F-5), либо
неполная сверка CSV (F-4), либо SQL-когорты без теста (F-6).

## 4. Findings

| # | Sev | Где | Что |
|---|---|---|---|
| F-1 | LOW | `backend/app/api/deps.py:212-220` | `ENROLL_ALLOWLIST` шире буквы AC-20: кроме `/admin/me` и `register/*` пускает `POST /admin/logout` и `GET /admin/passkeys`. Оба нужны фронту (выйти; список ключей на странице enrollment), `{key_id}`-ручек нет — эскалации не даёт. Отклонение задокументировано в 09 §«Контракт». Зафиксировать в DECISIONS вместе с амендментом D-113 |
| F-2 | LOW | `backend/app/services/money_monthly.py:53` | `USAGE_SINCE = date(2026, 9, 8)` — константа. Если выкат сдвинется, внутри сентября ячейки `detect/daily_look/quota_hits` покажут `0` вместо «—» за дни до реального включения (гранулярность — месяц, так что только сентябрь). BE-A сам поднял (08 §«Открытые вопросы» п.4) — поправить в день выката |
| F-3 | INFO | `backend/alembic/versions/c4d5e6f7a8b9_admin_accounts_invites.py:118-127` | `downgrade` не убирает 6 значений `admin_audit_action` (PG не умеет `DROP VALUE`). Round-trip от этого не ломается (`ADD VALUE IF NOT EXISTS`), в докстринге объяснено, D-112 откат не поддерживает. Ок |
| F-4 | LOW | `backend/tests/test_money_tables.py:456-466` | AC-15 «CSV = экран» побайтно проверен только для acquisition; для fixed-costs и hours существующие тесты смотрят только BOM и заголовок. Мой `test_часы_ноль_и_пусто_различаются` добавляет нули/прочерки в hours-CSV, полной сверки чисел двух вкладок по-прежнему нет. Живьём (§2) числа сходятся |
| F-5 | LOW | `frontend-admin/package.json` | Тестового раннера во фронте нет вовсе (`scripts`: dev/build/preview/typecheck), каталогов `tests/`/`e2e/` нет. UI-половины AC-1/6/7/13/17/24 подтверждены только `vue-tsc` + сборкой + скриншотами смоука FE-M (`tmp-money-admin-preview/`, 39 PNG) и чтением `SummaryTab.vue`/`router.ts`. На этот эпик достаточно; при следующем витке CRM стоит завести хотя бы Playwright-смоук по ручкам с `route.fulfill` — FE-D его уже писал вне репо |
| F-6 | INFO | `backend/app/services/analytics.py:310,370` | Фильтр `u.is_moderator = false` в двух read-only SQL-когортах тестом не покрыт (это SQL-строки для прод-БД, не эндпоинт). Проверено чтением |
| F-7 | INFO | dev-БД `swap` | После смоука FE-M в dev-БД остались артефакты: `users.id=77` (`admin:anya.test`, `is_moderator=true`), её passkey, инвайт, 2 строки acquisition, 3 строки hours, `capital_rub=50000`, запись `ADMIN_ACCOUNT_CREATED`. Не прод, но при следующем сиде/скриншотах помнить, что цифры «Сводки» на деве — от них |
| F-8 | INFO | `backend/app/api/admin.py:539` | `login=""` в теле — не супер-путь (супер-путь только при `login` отсутствующем/`null`), а именная учётка с пустым логином → 401 после dummy-scrypt. Поведение правильное (нет обхода супер-предиката через пустую строку), закреплено в `test_супер_с_явным_login_null` |

CRITICAL/HIGH/MEDIUM — нет.

## 5. Новые тесты: `backend/tests/test_epic_edges.py` (8, все зелёные)

1. `test_граница_месяца_доезжает_до_сводки` — `2026-08-31T21:30Z` в сентябрьской сводке (активный 1, `tryon_feed`), в августовской — 0; `spent_on` 31.08/01.09 по календарю.
2. `test_расход_без_активных_не_делится` — три `sms_sent` без человека: `variable>0`, `active=0`, `per_active=null`, весь прогноз `null`, `runway=null`, HTTP 200.
3. `test_годовая_тысяча_это_83_в_месяц_и_в_сводке` — 1000/год → 83, `monthly_total=83`, `fixed_rub=83` в сводке.
4. `test_часы_ноль_и_пусто_различаются` — `handed_14d=0` (pending=false, «—») vs `null` 20-дневной давности (pending=true); `pending_rows=1`; `hours_per_handed_last_month=null`; CSV: `;0;` и `;;`.
5. `test_логин_в_верхнем_регистре_это_та_же_учётка` — `"  ANYA "` → та же учётка; окно на логин общее для `ANYA`/` Anya `/`anya` → `[401, 401, 429]`.
6. `test_супер_с_явным_login_null` — `{login:null, password}` → супер-путь, `tv=0`, `must_enroll=false`, `pending=null`; `login:""` → 401.
7. `test_приглашённый_с_ключом_не_супер` — webauthn-токен приглашённого: `/admin/deals`, `/admin/money/summary` 200; `GET/POST /admin/invites`, `GET /admin/accounts`, `enable`, `reset` → 403 `forbidden`.
8. `test_учётка_crm_не_активна_за_30_дней` — `admin:anya` с примеркой 2 дня назад не в `active_users_30d` ни без, ни с `include_seed`.

Не написаны (уже покрыты соседями): consent=false → 422 (`test_accept_requires_explicit_consent_and_valid_login`), pending-токен отключённой учётки (`test_pending_token_path_checks_disabled_at`), супер `{password}` без `login` (`test_super_password_path_is_unchanged_and_carries_tv`), граница месяца в сетке (`test_граница_месяца_по_москве`).

## 6. Что не делал (по заданию)

`./scripts/preflight.sh` — за владельцем. Git — не трогал. App-код — не правил.
Security-вердикт — отдельная линия, здесь не включён; функциональный APPROVE не заменяет его.
