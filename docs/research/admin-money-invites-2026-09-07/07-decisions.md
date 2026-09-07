# 07 · Сводные решения после гейтов — что именно строим

Дата: 2026-09-07. Ветка `main`. Гейты: PM (01) APPROVE_WITH_CHANGES · BA (02) APPROVE_WITH_CHANGES ·
legal (03) APPROVE_WITH_CHANGES · UX (04) APPROVE_WITH_CHANGES · security-design (05) REVISE →
учтено ниже · тех-план (06). **Этот файл — источник правды для реализации; при расхождении с
06-tech-plan.md действует этот файл.**

## Разрешённые противоречия

| Вопрос | Кто что сказал | Решение |
|---|---|---|
| Токен инвайта в URL | тех-план: `GET /admin/invite/{token}`; security H-1: только фрагмент + POST body | **Security.** Ссылка `https://admin.swapswap.ru/invite#<token>`; `POST /admin/invites/preview {token}`, `POST /admin/invites/accept {token,…}`. Токен нигде не в path/query/логах |
| scrypt | тех-план: inline, n=2^14; security H-3: to_thread + Semaphore(4), n=2^15,r=8,p=3,maxmem=64MiB, self-describing формат | **Security** (R-11, R-12). Формат `scrypt$ln=15,r=8,p=3$<salt>$<dk>` |
| Живые сессии после disable | security H-2: `tv` во все админ-токены + bump при disable + проверка `disabled_at` в `get_moderator` | **Security** (R-34, R-35) |
| FK `admin_accounts.user_id` | тех-план CASCADE; security RESTRICT | **RESTRICT**; удаления учётки нет, только `disabled_at` |
| Источник «образ дня впустую» | бриф/PM: `looks.revealed_at`; тех-план: `looks` чистятся через 14 дней → append-only `feature_usage` | **`feature_usage`** (`daily_look` при рендере, `daily_look_revealed` при показе). Колонку `looks.revealed_at` **не** добавляем |
| Супер-админ и passkey | PM #3: принудить супера завести ключ; D-87 (owner): гейт спит при нуле ключей | **D-87 остаётся** для `ADMIN_USER_ID`. Обязательный ключ — только для приглашённых (security R-28) |
| Потеря единственного ключа | бриф: disable + новый инвайт; security R-30: `reset` той же учётки | **Reset** (`POST /admin/accounts/{id}/reset` → ключи off, пароль null, bump tv, инвайт с `account_id`) — один человек = один `user_id` в журнале |
| Последний ключ приглашённого | owner 2026-08-22 разрешил гасить последний ключ; security R-29 | Для **приглашённых** — 409 `passkey_last_one` на disable/delete последнего. Для супера — как было |
| Коллизия имён «Деньги» | UX 1.1 | `/analytics/money` → заголовок и ссылка **«Себестоимость»** (путь не меняем). Пункт сайдбара «Деньги» — только новый раздел `/money` |
| «Последний месяц» | BA #1 | Последний **завершённый** календарный месяц (MSK). Текущий — по явному выбору, с пометкой «месяц ещё идёт» |
| Активные за месяц | BA #2 | Новая `_active_in_month(start,end)` — union как в `_active_30d`, по календарному месяцу MSK, без seed и без `is_moderator` |
| Аудит CRUD денег | бриф вопрос; security | **Не пишем** в `admin_audit_log`. `created_by`/`updated_at` в строках |
| Новые audit-actions | BA #5: расширение закрытого списка D-113 | Фиксируем как амендмент D-113 в DECISIONS: приглашение/создание/отключение/reset админа — необратимые привилегии, подпадают под правило |
| TOTP | все | Не делаем |
| Логин-страница | UX §6 | Два таба: «Общий пароль» (по умолчанию) · «Логин и пароль», последний режим в localStorage |

## Часть A — «Деньги» (`/money`)

Реализуется по 06-tech-plan.md §1–2 с поправками:

1. Таблицы: `acquisition_spend`, `fixed_costs`, `founder_hours_log`, `money_settings`, `feature_usage`,
   `feature_quota_hits`. Без `looks.revealed_at`. Одна миграция `a2b3c4d5e6f7` (down `c7e4a91b60d3`)
   с сидом `fixed_costs` (Timeweb 2200, KZ VDS 600).
2. `money.report()` берёт «Постоянные» из Σ `fixed_costs`; пустая таблица → фолбэк на
   `cost_infra_monthly_rub`. `money.py` и `services/analytics.py` исключают `is_moderator` наравне с
   `is_seed` (security R-58).
3. Инструментовка (все три, PM): `vision_detect` (событие + `feature_usage`), `feature_quota_hits`
   через протокол `QuotaHit` в `ratelimit.py`/`errors.py` + `NoCredits` + проглоченный кап рендера,
   `feature_usage` из воркера рендера и из `POST /wardrobe/daily/revealed`.
4. Эндпоинты: CRUD ×3 + `export.csv` ×3 + `settings` + `summary` + `features` (контракты §1.4, §2.4).
   Месяцы до инструментовки — `null` по каждой фиче отдельно (`no_data_before`).
5. Часы: `fill_after = worked_on + 14`, `pending_rows` в summary для плашки и бейджа.
6. Формулы Сводки сверены с Excel-дампом (`scratchpad/swap_dengi_dump.txt`, BA 02 §1) —
   реализатор обязан пройти по каждой.

## Часть B — инвайты (по 05-security-design.md, все MUST)

Ключевое: R-1…R-9 (токен), R-11…R-19 (пароль/логин/лимиты), R-20…R-24 (`User admin:{login}`,
`public_hidden=True`, никогда `deleted_at`, защитный `not_like('admin:%')` в `pseudonymize_phones`),
R-25 (`GET /admin/me`), R-26…R-32 (гейт, allowlist точных `(method,path)`, reset, re-enroll),
R-34…R-36 (`tv`), R-39, R-41, R-43 (супер-предикат `admin_user_id > 0 and user.id == admin_user_id`),
R-44…R-45 (аудит: `ADMIN_INVITE_CREATED`, `ADMIN_INVITE_REVOKED`, `ADMIN_ACCOUNT_CREATED`,
`ADMIN_ACCOUNT_DISABLED`, `ADMIN_ACCOUNT_ENABLED`, `ADMIN_ACCOUNT_RESET`), R-48…R-52 (фронт),
R-56, R-58 (публичный профиль 404, отчёты), R-61 (тесты).
SHOULD, которые берём: R-13 (rehash), R-22 (CHECK), R-40 (прод-гард warn), R-46 (лог входа +
`last_login_at/ip`), R-47 (display_name в журнале — только бэк-поле, UI позже), R-53 (`no-referrer`
meta), R-59 (пометка «оператор» в «Люди»). Не берём сейчас: R-15 (блок-лист паролей), R-33, R-38
(смена пароля = reset супером, задокументировать), R-42 (перевод старых ручек на super — отдельное
решение владельца), R-57, R-60 (техдолг-запись).
Legal: чекбокс согласия (не преддефолтный) на accept + `consent_version`/`consent_at` в
`admin_accounts`. Смена пароля самим админом — не в этой итерации.
UX: детект `isUserVerifyingPlatformAuthenticatorAvailable()` до церемонии; копия из 04 §5; «докончить
с другого устройства» = войти логином+паролем с другого устройства → enrollment там же (это уже
следует из гейта: без ключа доступ только к enrollment); в `/admins` — «ключа нет, N дней».

## Часть C — редизайн (`impeccable`, HARD RULE #3)

Токены (spacing, type, `--ok`/`--warn`), компоненты `components/ui/*` по контракту 06 §4.1,
переписать четыре `Analytics*.vue` на них, чинить дефекты из разведки (9/8 колонок, v-else,
чекбоксы, `.link`, off-palette, rem/px, нулевые отступы, независимая загрузка блоков). Подстраницы
аналитики — в `SubNav` внутри раздела. `AnalyticsMoneyPage` → заголовок «Себестоимость».
Лендинг `tokens.css` — зеркально.

## Рабочие пакеты и владение файлами

| Агент | Владеет | Не трогает |
|---|---|---|
| **BE-A** (деньги) | новые модели/сервисы/роутеры/схемы денег, миграция `a2b3c4d5e6f7`, `money.py`, `services/analytics.py` (только фильтр is_moderator), `ratelimit.py`, `errors.py`, `billing_service.py`, `vision.py`, `wardrobe.py`, `tryon.py`, `workers/look_tryon.py`, `admin_analytics.py` (1 строка), тесты денег | `deps.py`, `admin.py`, `security.py`, `enums.py`, `models/user.py` |
| **BE-B** (инвайты) | `models/admin_account.py`, `models/admin_invite.py`, миграция `c4d5e6f7a8b9` (down `a2b3c4d5e6f7`), `security.py`, `deps.py`, `admin.py` (login), `api/admin_accounts.py`, схемы, `enums.py`, `config.py` (admin_*), `models/user.py` (константа префикса), `workers/retention.py`, `api/users.py` (404), `ops.py`, тесты инвайтов | файлы BE-A; `money.py` (BE-A сам исключит is_moderator) |
| **FE-D** (дизайн-система + аналитика) | `styles/tokens.css`, `styles/base.css`, `components/ui/*`, `pages/Analytics*.vue`, `components/charts/*`, `frontend-landing/src/styles/tokens.css` | `router.ts`, `App.vue`, `types.ts`, `stores/*`, `api/*`, новые страницы |
| **FE-M** (деньги + админы + инвайт + логин) | `api/money.ts`, `api/admins.ts`, `types.ts`, `router.ts`, `App.vue`, `stores/auth.ts`, `pages/LoginPage.vue`, `pages/PasskeysPage.vue`, `pages/MoneyPage.vue` + `components/money/*`, `pages/AdminsPage.vue`, `pages/InviteAcceptPage.vue`, `pages/PasskeyEnrollPage.vue`, `lib/money.ts`, `index.html` (meta referrer) | файлы FE-D (использует их компоненты по контракту; до их появления — `.card/.table`) |

Общие append-only файлы: `models/__init__.py`, `main.py` (BE-A и BE-B добавляют свои строки, не
переупорядочивают чужие).
