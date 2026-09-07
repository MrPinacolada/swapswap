# 11 · FE-M — «Деньги», «Админы», инвайт, регистрация ключа, логин в двух режимах

Дата: 2026-09-07. Ветка: рабочее дерево `main` (git не трогал — рядом писали BE-A, BE-B, FE-D).
Гейты: `impeccable` (HARD RULE #3, register = product) + `engineering-skills:senior-frontend`.
Источник правды — `07-decisions.md`; контракты сверены с реальными схемами бэка
(`schemas/admin_money.py`, `admin_money_report.py`, `admin_accounts.py`) и отчётами
`08-be-a-report.md`, `09-be-b-report.md`; компоненты — с `10-fe-d-report.md` и файлами
`components/ui/*`.

Скриншоты для владельца: `tmp-money-admin-preview/` в корне репо (1280 и 390, список в §7).

## 1. Что построено (файлы)

Новые:

| Файл | Что |
| --- | --- |
| `src/api/money.ts` | CRUD ×3 (`acquisition`, `fixed-costs`, `hours`), `export.csv` ×3 (константы путей), `settings` GET/PUT, `summary?month&seed`, `features?months&seed` |
| `src/api/admins.ts` | `GET /admin/me`, инвайты (`POST/GET`, `POST /{id}/revoke`), публичные `POST /admin/invites/preview` и `/accept` **без bearer** (`noAuth`), учётки (`GET`, `disable/enable/reset`) |
| `src/lib/money.ts` | null-терпимые `rub/int/pct/num` поверх `lib/format.ts` (FE-D — одна грамматика чисел), `plural` реэкспорт, `monthLabel/monthShort/dateRu/todayIso/lastCompletedMonth/recentMonths/daysSince`, справочники `CHANNELS/PERIODS/ACTIVITIES` (подписи из Excel-списков), `downloadCsv(path, filename)` = fetch + bearer + blob |
| `src/stores/money.ts` | бейдж «часы ждут» для сайдбара: `pending_rows` из `summary`, один запрос на появление оболочки + после правок в «Часах», ошибка — молча ноль |
| `src/pages/MoneyPage.vue` | оболочка раздела: `PageHeader` + `SubNav` (button-режим, бейдж на «Часы»), вкладка — сегмент пути `/money/:tab?` (`summary` по умолчанию) |
| `src/components/money/SummaryTab.vue` | лист «Сводка» целиком (§3) |
| `src/components/money/AcquisitionTab.vue` | «Реклама и офлайн»: фильтр по датам, форма-строка, таблица + ИТОГО, «По каналам», CSV |
| `src/components/money/FixedCostsTab.vue` | «Постоянные»: форма (сырая сумма + период, «в месяц» считает бэк), таблица + ИТОГО в месяц, CSV, EmptyState по `empty` |
| `src/components/money/HoursTab.vue` | «Часы»: ждущие строки сверху с «● Пора заполнить» и инлайн-вводом «передано», фильтр `?pending=1`, форма, ИТОГО + доля/цель 30%, «По месяцам», CSV |
| `src/components/money/FeaturesTab.vue` | «Фичи»: `MonthGrid` ×(Расход · [Вызовов · На активного · Доля] под «Показать разбивку» · Активных · Образ дня впустую/потеряно · Упёрлись в лимит), строка ставок, тумблер «с посевными» |
| `src/components/money/LedgerList.vue` | список «подпись — цифра — серое пояснение» (Excel B/C/D), не сетка карточек |
| `src/components/money/CsvButton.vue` | «Скачать CSV» одной кнопкой на вкладку |
| `src/pages/AdminsPage.vue` | учётки + приглашения, «Пригласить», ссылка ОДИН раз в `<dialog>` с копированием и readonly-fallback, disable/enable/reset |
| `src/pages/InviteAcceptPage.vue` | принятие инвайта: токен из `location.hash` → память компонента → `history.replaceState`, preview, форма, чекбокс согласия, ошибки |
| `src/pages/PasskeyEnrollPage.vue` | обязательная регистрация ключа: детект `isUserVerifyingPlatformAuthenticatorAvailable()`, копия 04 §5.3, различение «устройство не умеет» / «отменила», по успеху logout → `/login?enrolled=1` |

Правки: `index.html` (`<meta name="referrer" content="no-referrer">`, R-53), `src/api/client.ts`
(`noAuth` для публичных ручек + `apiBlob`), `src/types.ts` (зеркала схем, §2), `src/stores/auth.ts`
(`login(password, login?)`, `me`, `ensureMe/refreshMe`, `mustEnrollPasskey`, `acceptSession(token,
mustEnroll)`), `src/router.ts` (маршруты + гард), `src/App.vue` («Деньги» вторым, бейдж, «Админы»
только супер, имя оператора над «Выйти»), `src/pages/LoginPage.vue` (два таба), `src/pages/PasskeysPage.vue`
(копия для именной учётки, 409 `passkey_last_one`, клиентский стоп на последний ключ).

## 2. Роутинг и гард

- `/money/:tab?` → `summary | acquisition | fixed | features | hours`; ссылки со Сводки:
  `/money/acquisition?add=1`, `/money/hours?add=1` (форма открыта, дата — сегодня), `/money/hours?pending=1`.
- `/admins` — только `me.is_superadmin` (иначе → `/events`; бэк и так 403).
- `/invite` — вне гарда, точное совпадение пути (R-48), сессия не используется.
- `/enroll-passkey` — при `me.must_enroll_passkey` всё остальное редиректит сюда; без флага сама
  страница редиректит на `/events`. Оболочка (сайдбар) на `/login`, `/invite`, `/enroll-passkey` и
  при `mustEnroll` не рисуется (R-51).
- `me` грузится один раз на жизнь вкладки (`ensureMe` в гарде, `await`), после `acceptSession`
  и после логина; при сетевой ошибке гард пропускает (бэк решает сам), при 401 — сессия снята.
- **Пойманный при смоуке дефект гарда** (исправлен): первая редакция ждала `me` и делала
  «нет сессии → /login» и для самого `/login` → бесконечный редирект `/login → /login` у
  неавторизованного (vue-router в проде это не ловит, страница не догружалась). Теперь `/login`
  без сессии возвращается сразу.

## 3. Сводка — что и откуда

Иерархия: одна главная цифра — `StatCard hero` «Часов на одну переданную вещь» (жёлтая в Excel);
дальше — четыре `Section` с `LedgerList` (Часы · В месяц сейчас · Привлечение · Самая дорогая
фича), две `DataTable` (Прогноз ×2/5/10/50 · Прогноз по фичам ×10), «Срок жизни» с единственным
полем ввода `capital_rub` (PUT settings, пустое = null). Пояснения — `explain[key]` бэка
(`acquisition.*`, `month_now.*`, `hours.*`, `forecast*`, `runway.*`, `top_feature*`), фолбэк —
серые комментарии Excel. Плашки: «Часы: N записей ждут → Заполнить» (`hours.pending_rows`) и
«Постоянные не заполнены → Расписать» (`month_now.fixed_costs_empty`). Селектор месяца —
последние 12, по умолчанию последний завершённый, выбор запоминается в `localStorage`, текущий
помечен «идёт» + подпись «цифры неполные» (`partial`). Блоки `summary` и `settings` — независимые
`useBlock`/`AsyncBlock`. Внизу — строка ставок (курс, источник, время).

## 4. Контракты: допущения vs отчёты бэка

Стартовал с 06 §1.4/§2.4/§3.4 + 07, потом привёл `types.ts` к реальным схемам. Расхождения,
которые пришлось учесть (все — в пользу бэка):

| Было в 06/моём первом наброске | Стало по схемам BE-A / BE-B |
| --- | --- |
| `AccountOut.passkeys`, `InviteOut.used_by` | `passkeys_enabled_count`, `used_by_account_id`, плюс `no_passkey_since`, `password_set`, `invite_id`, `consent_*`, `last_login_ip` |
| `reset → InviteCreated` | `AccountResetOut {account, invite}` — таблица обновляется, ссылка из `invite` |
| `AdminMe` с `passkeys`/`mfa_passed` | `{user_id, display_name, login, is_superadmin, mfa_required, passkeys_enabled_count, amr, must_enroll_passkey}` |
| активность `shoot_and_list` | `shoot_publish` (остальные 5 ключей совпали) |
| счётчики строк — числа | `int \| null` (пустое поле ≠ 0): формы шлют `null` при пустом инпуте, `hours` в acquisition тоже nullable |
| `HoursRowOut` без флага | `pending: bool` считает бэк — фронт больше не сравнивает даты сам |
| `ChannelTotals` без подписей | `channel_title`/`activity_title`/`period_title` из бэка (локальные справочники — только для селектов и фолбэка) |
| `runway {spent_to_date, left, burn, …}` | `RunwayOut {capital_rub, monthly_total_rub, runway_months, runway_until}` (дословно Excel C42:C43) |
| `SummaryAcquisition` без разбивки | `ads_total_rub / offline_total_rub / rub_per_user_ads / rub_per_user_offline / rub_per_item_offline` готовыми; свой `splitAcquisition` удалён |
| `FeatureSeries.quota_note` | `note` (точность); подписи под сеткой «Расход» |
| `PUT settings {capital_rub ≥ 0}` | `gt=0 \| null` — форма не даёт сохранить 0, пустое поле = «не задано» |
| 409 на accept: только `login_taken` | ещё `login_mismatch` (re-enroll с чужим логином) — отдельный текст под полем |

`no_data_before` у бэка — `YYYY-MM`, у `MonthGrid` ожидается `YYYY-MM-DD`; компонент сравнивает
по `slice(0, 7)` и печатает `fmtDay` → «01.09.2026», работает без конверсии.

## 5. Безопасность (R-48…R-53, 03 п.1)

- Токен инвайта: только `location.hash` → `ref` компонента → `replaceState('/invite')` до
  первого запроса; в storage не попадает; при `hashchange` (вторая ссылка в той же вкладке)
  страница перечитывает фрагмент. Preview/accept идут без bearer даже при открытой сессии.
- Autocomplete: `/invite` — `username` + `new-password` ×2 (`type=password`, тумблер
  «Показать»); `/login` — `username` + `current-password`.
- После accept — `acceptSession(token, mustEnroll=true)` → немедленно `/enroll-passkey`; после
  первого ключа — `auth.logout()` → `/login?enrolled=1` с пояснением (R-27).
- Копирование ссылки: `navigator.clipboard.writeText` + readonly `<input>` с выделением как
  fallback, текст «действует 72 часа, одноразовая, отправь лично»; в списке — только статус.
- Чекбокс согласия — не преддефолтный, текст дословно из 03 п.1 (первое лицо), `consent: true`
  в теле; версия текста фиксируется бэком (`consent_version`, preview её отдаёт).
- `<meta name="referrer" content="no-referrer">` в `index.html`.

## 6. Что ещё осталось / интеграционные TODO

- **`PasskeysPage`**: `disable` последнего ключа у именной учётки останавливаю на клиенте до
  запроса (и 409 бэка переведён в человеческий текст); удалять — по правилу бэка H-5.
- **`components/ui` barrel**: импортирую компоненты по файлам, не через `../components/ui`
  (barrel появился позже) — на поведение не влияет, можно унифицировать одной заменой.
- **Sticky-подвал** `DataTable` в CRUD-таблицах убран: на десктопе он делает обёртку
  `overflow: visible`, и 12-колоночная таблица вылезает за карточку; UX §2.4 про липкий итог
  относился к сетке фич (там `MonthGrid` держит его сам).
- **Мобильные формы**: две колонки полей на ≤720, кнопки во всю ширину; таблицы — прокрутка
  внутри карточки (`DataTable`), сетка фич — карточки-по-фиче (`MonthGrid`).
- **Бейдж в сайдбаре** ходит в `summary` (тяжёлый запрос) один раз на оболочку — если станет
  заметно, заменить на `GET /admin/money/hours` и считать `totals.pending_rows` (уже есть в
  контракте).
- **`/analytics/money`** в `router.ts` — кривой отступ поправлен заодно (просьба FE-D).

## 7. Проверки и смоук

`cd frontend-admin && npm run build` — `vue-tsc --noEmit` strict + `vite build`: **зелёный**
(на финальном прогоне, включая файлы FE-D).

**Смоук — живой бэк**, не моки: локальный uvicorn на :8000 с новыми ручками (BE-A/BE-B, миграции
на `c4d5e6f7a8b9`), сборка `dist/` через `vite preview` на `localhost:5174` (CORS бэка пускает
только этот origin — с `127.0.0.1` всё падало «Failed to fetch»), Playwright-core + кэшированный
Chromium, скрипт в scratchpad (`pw/smoke.mjs`, в репо не кладу). Сессия модератора — dev-JWT
для uid 28 (в запущенном бэке `ADMIN_PASSWORD` пуст, супер-админа нет, поэтому инвайт для
прогона вставлен прямо в `admin_invites`; `/admins` для не-супера редиректит на `/events` — так и
снято). Данные для экрана засеяны через API: 2 строки «Реклама и офлайн», 3 строки «Часы» (одна
ждущая), `capital_rub=50000` — остались в dev-БД вместе с учёткой `anya.test` (user 77), её
ключом и записью `ADMIN_ACCOUNT_CREATED` в журнале.

Что прошло живьём (1280):

1. `/money` — Сводка с реальным `summary`: hero 1,67 ч/вещь, плашка «1 запись ждёт → Заполнить»,
   бейдж «1» в сайдбаре и на вкладке «Часы», ledger-блоки с `explain` бэка, прогнозы, «Срок жизни»
   (17,8 мес → январь 2028) после PUT settings.
2. `/money/acquisition`, `/fixed`, `/features` (+ «Показать разбивку»), `/hours` (+ `?add=1`).
3. `/login`: оба таба, `?enrolled=1`; `/invite` без фрагмента и с мусорным токеном — единый
   экран «Ссылка недействительна», фрагмент из адреса стёрт (`href` = `/invite`).
4. **Цепочка инвайта целиком**: `/invite#<token>` → preview 200 («Приглашение для Аня») →
   форма → accept 201 → `/enroll-passkey` → регистрация ключа через CDP virtual authenticator
   → `logout` → `/login?enrolled=1` → логин+пароль → «Пароль принят. Остался ключ» →
   «Подтвердить ключом» → `/events` → `/passkeys` (копия для именной учётки).
5. 390 — все страницы «Денег», логин, инвайт (после 1280 токен уже сожжён → «недействительна»,
   что и требуется от одноразовой ссылки).

В консоли — только ожидаемые 404 (`invite_invalid` на мусорный/использованный токен, favicon);
ошибок рантайма нет.

Скриншоты (`tmp-money-admin-preview/`, суффикс `-1280`/`-390`): `money-summary`,
`money-acquisition`, `money-acquisition-form`, `money-fixed`, `money-features`,
`money-features-breakdown`, `money-hours`, `money-hours-form`, `admins` (= редирект на
`/events` для не-супера), `passkeys`, `login-shared`, `login-personal`, `login-enrolled`,
`invite-invalid`, `invite-bad-token`, `invite-form`; только 1280: `invite-filled`,
`enroll-passkey` (с плашкой «устройство не умеет» — headless-Chromium честно говорит, что
платформенного аутентификатора нет), `login-after-enroll`, `login-passkey-step`,
`after-passkey-login`, `passkeys-personal`.

Замечания по скриншотам, не исправленные (мелкие, на решение владельца):

- 390, «Часы»: инлайн-ввод «передано» у ждущей строки — в колонке, до которой надо
  прокрутить таблицу вправо; плашка сверху про это говорит, но «два тапа» на телефоне
  получаются «два тапа + свайп». Вариант — дублировать ввод в плашке для первой ждущей строки.
- 390, «Фичи»: блок «Образ дня впустую / потеряно» — два `MonthGrid` подряд с двумя лентами
  чипов (у компонента один формат на сетку). Синхронизированы через общий `v-model`, но выглядит
  как повтор; если FE-D добавит `format` на строку — схлопнуть в одну сетку.
- 1280, «Фичи»: 12 месяцев не помещаются в 1120px контента — сетка прокручивается внутри
  карточки с липкой первой колонкой (так задумано в `MonthGrid`).

## 8. Открытые вопросы владельцу

1. **Прод-конфиг WebAuthn до первого инвайта** (повторяю за BE-B): `WEBAUTHN_RP_ID`/`WEBAUTHN_ORIGINS`
   должны стоять на проде до первого accept — иначе `/enroll-passkey` упадёт `SecurityError`
   (страница это объясняет словами, но человек всё равно застрянет).
2. **Супер-админ в дев-окружении**: в запущенном локально бэке `ADMIN_PASSWORD` пуст, поэтому
   `/admins` (супер-only) в смоуке проверить живьём нельзя было — инвайт для прогона сидился
   прямо в `admin_invites`. Перед первым реальным инвайтом: `ADMIN_PASSWORD` + `ADMIN_USER_ID`.
3. **Deep-link `?add=1` со Сводки** открывает форму с датой «сегодня» — по 04 §1.4. Если хочется
   «два тапа» и с телефона из ленты сайдбара, вторая кнопка на самом пункте «Деньги» не
   помещается; сейчас — Сводка → кнопка.
4. **Стоимость часа** (Excel B53) — в Сводке как пояснение, цифрой не считается: ставку владелец
   в бриф не давал.
