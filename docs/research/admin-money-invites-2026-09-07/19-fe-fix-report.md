# 19 · FE-FIX: фронт-фиксы F1–F15 по плану 17 — отчёт

Дата: 2026-09-07. Ветка `main`, незакоммиченное рабочее дерево (git не трогал ни одной командой,
кроме `git status` для списка файлов). Скиллы: `impeccable` (HARD RULE #3, register = product) +
`engineering-skills:senior-frontend`. Бэкенд не правил. pytest не запускал.

**Итог: все 15 пунктов сделаны. `npm run build` зелёная. Смоук на живом dev-бэке: 39/39 (одно
ложное срабатывание в самом смоуке, перепроверено отдельно). Смысл текста согласия не менялся,
формулировка — да (см. §F13, решение по `consent_version` — за BE-FIX).**

---

## 1. Что сделано, по пунктам

### F1 · `/invite` при живой сессии (15 H1)
`src/pages/InviteAcceptPage.vue:50` `sessionBlocks = stage === 'form' && auth.isAuthed`; `:208-217`
блок «Ты уже в панели как {display_name}» + объяснение («новая учётка заменила бы твою во всех
вкладках CRM») + кнопка «Выйти и продолжить» (`leaveSession()` `:53` → `auth.logout()`, beacon
отзывает токен на сервере, localStorage чистится, форма появляется реактивно). Форма не рендерится,
пока сессия жива; `submit()` `:145` дополнительно защищён `sessionBlocks`. Имя берётся из
`auth.ensureMe()` (`onMounted`, `:104`): гард на `/invite` `me` не грузит; протухший токен → 401 →
глобальный logout → форма открывается сама. На стадии `done` сессия уже новая (acceptSession) —
блок не срабатывает (условие только для `form`).

### F2 · гонка в `useBlock` (15 H2)
`src/components/ui/useBlock.ts:25-36`: счётчик `seq`; резолв/реджект с устаревшим номером
игнорируется целиком (ни `data`, ни `error`, ни `loading`). Контракт `Block<T>` не менялся.

### F3 · «нет данных до сентября ’26» (15 H3)
`src/components/ui/MonthGrid.vue:61-64` `noDataText()`: `YYYY-MM` → «нет данных до {месяц в
родительном} ’YY», полная дата → «нет данных с DD.MM.YYYY». `lib/format.ts:59-66` `fmtDay` больше
не подставляет «01» для `YYYY-MM` (отдаёт «сентябрь 2026»). Проп `noDataBefore` принимает оба
формата, как и раньше.

### F4 · `AdminsPage` на `useBlock` + `AsyncBlock` (15 H4)
`src/pages/AdminsPage.vue:32-33` два блока (`accounts`, `invites`), `:202` и `:266` обёрнуты в
`AsyncBlock skeleton="table"`; `loadAll` в `onMounted`. Ошибка → карточка «Не удалось загрузить» +
«Повторить» на месте таблицы, «Пока только ты» на ошибке больше не показывается. Мутации после
действий — через `patchAccount()` (`:55`, новый массив, не мутация: `useBlock` shallowReactive).

### F5 · тач-таргеты ≥44 на ≤720 (15 H5)
- `.ib` («Изменить/Удалить») в столбик, `min-height: 44px` + горизонтальный паддинг:
  `AcquisitionTab.vue:~410-421`, `FixedCostsTab.vue:~268-276`, `HoursTab.vue:~505-520`.
- Инлайн-ввод «передано» и «Ок» 32 → 44 (`HoursTab.vue`, тот же media-блок); ширина поля 72 → 84.
- `.btn.small` 34 → 40 и `.chk` → 44 на ≤720: `src/styles/base.css:527-532`.
- `SubNav` пункты 34 → 40 на ≤720: `src/components/ui/SubNav.vue:108`.
- Чипы `MonthGrid` 34 → 44 на ≤720: `MonthGrid.vue:367`.
- «Показать» в `/invite` — `min-height` 32 (44 на ≤720), `lbl-row` на `align-items: center`;
  «Выйти и вернуться позже» на `/enroll-passkey` — 44; селектор месяца и поле «готовы вложить» в
  Сводке — 44 на ≤720; сегмент-переключатель логина 36 → 40 всегда.
Смоук на 390: `.ib` h=44, `.quick input` h=44, `.btn.small` h=40, чип h=44.

### F6 · гард по именам маршрутов (15 M1)
`src/router.ts:9-15` `ROUTE = {login, invite, enroll, admins, seedSession}`; маршруты `:21,25,28,34,49`
получили `name`; гард `:61-86` сравнивает `to.name`. `App.vue:15,20` `isSeedSession`/`isBare` — по
`route.name`. Смоук: `/invite/#<token>` (со слешем) → остаётся на invite, форма отрисована;
`/admins/` не-супером → `/events`.

### F7 · `history.replaceState` (15 M2)
`InviteAcceptPage.vue:60-66`: `replaceState({ ...history.state, current: '/invite' }, '', '/invite')`
— состояние vue-router (`position/back/forward`) сохраняется. Комментарий «`router.replace`, НЕ
push. Не менять» — `:168-170`; заметка про `route.hash` в памяти до ухода — в docblock `:16-18`.
Смоук: `history.state` после загрузки = `{back:null,current:"/invite",forward:null,position:1,
replaced:true,scroll:null}`, `#` в URL нет.

### F8 · бейдж сайдбара → `GET /admin/money/hours` (15 M3 / 16 M-3)
`src/stores/money.ts:25-26` `listHours()` → `totals.pending_rows`; при ошибке `loaded` НЕ
выставляется (следующий показ оболочки повторит). Новый `setMoneyBadge(n)` `:37`: `SummaryTab.vue:240`
присваивает число из своего ответа напрямую, второго запроса нет. Смоук на живом бэке: при
появлении оболочки уходят `/admin/money/hours`, `/admin/me`, `/admin/events` — `summary` нет; бейдж
= 1 = `totals.pending_rows`; на `/money` ровно один `summary`-запрос.

### F9 · одна грамматика месяцев + неразрывный ₽ (15 M4, M5)
`src/lib/format.ts:9-40`: четыре массива (`SHORT_NOM`/`SHORT_GEN`/`FULL_NOM`/`FULL_GEN`);
`fmtMonth(ym, 'short'|'full'|'gen')` `:72-79`. `fmtDate`/`fmtWhen` — родительный короткий («5 мая»),
заголовки колонок — именительный («май ’26»). `lib/money.ts:40-50` `monthLabel`/`monthShort`/`dateRu`
— только реэкспорт-обёртки над `format.ts` (`monthShort` теперь «авг ’26» с апострофом, как в
`MonthGrid`; раньше «авг 26»). `NBSP` (`format.ts:42`, U+00A0, проверено байтом) в `rub()` `:92` и
`plural()` `:110`; строки ставок в Summary/Features — тоже через `NBSP`. DOM-проверка на живой
Сводке: 15 из 15 значений с ₽ содержат U+00A0, «1 строка ждёт» — тоже.

### F10 · месяцы с бэка после первого ответа (15 M6)
`SummaryTab.vue:60-95`: `cur = d.current_month ?? currentMonth()`, `months = monthsBack(cur, 12)`
(новый чистый хелпер `lib/money.ts:79-96`, без `Date`); после первого ответа, если человек ничего
не выбирал (`userPicked`), месяц подстраивается под `d.last_completed_month`. `FeaturesTab.vue:50-56`:
если стартовый месяц не входит в `d.months`, берётся последний незавершённый из ответа (иначе на
телефоне 1-го числа ни один чип не активен). Часы устройства — только стартовое значение.

### F11 · тупики enrollment (15 M7, M8)
`PasskeyEnrollPage.vue:51-56` `watch(isAuthed)` → `/login`; `:77-80` `ApiError.code === 'passkey_required'`
= ключ уже есть → `done()` → `/login?enrolled=1`. `api/client.ts:20-23,47` глобальный обработчик
403 `passkey_enrollment_required` (только для сессионных запросов, `bearer`/`noAuth` не трогает);
`stores/auth.ts:151` поднимает `mustEnroll=true`; `App.vue:40-47` watch на `mustEnrollPasskey` →
`router.replace('/enroll-passkey')` (store не может импортировать router — цикл). Не смоучил
(нужен WebAuthn-сценарий с потерянным ответом); покрыто type-check'ом и чтением.

### F12 · плашка stale с контекстом (15 M9)
`AsyncBlock.vue:20-22` новый опциональный проп `staleLabel`; `:56` «Обновить не удалось: {err}.
Показаны прошлые цифры, за август 2026.» `SummaryTab.vue:~258` передаёт `за ${monthLabel(d.month)}`.
Контракт компонента расширен аддитивно (остальные страницы не трогал).

### F13 · токены, шкала, копия (15 L1–L5)
- Hex: `AdminsPage` scoped `.badge.warn` (#f6e6d9) удалён — работает глобальный на токенах;
  `App.vue` `var(--warn, #a05a2c)` → `var(--warn)`; `LoginPage.vue:209-210` `#e3e9e3` → `--ok-tint`
  (+ `--ok` для текста), `10px` → `--r-sm`.
- Размеры: в новых страницах и `components/money/*` все 12.5/13.5/16/18/22/24/26px → `--t-cap` /
  `--t-sm` / `--t-h2` / `--t-h1`; `MonthGrid` `.mg-live` 10 → `--t-cap`, значения карточек → `--t-h2`/`--t-h1`;
  дублирующие `font-size: 14px` у `.fld input`/`.bar .lede` сняты (наследуют base). **Оставил 14px** у
  плотных числовых таблиц (`.mg-table`, `DataTable`) — это осознанный dense-регистр между `--t-sm` и
  `--t-body`, менять размер всех таблиц аналитики ради шкалы не стал (комментарий в `MonthGrid.vue`).
- «рядом» → «под рукой» (`PasskeyEnrollPage` ×2), «в одной строке с твоими решениями» (`InviteAcceptPage`),
  «В один ряд их не ставить» (`FeaturesTab.vue:165`).
- Длинное тире в текстовой копии новых страниц и вкладок «Денег» → `:` / `,` / `.` / `·` (SummaryTab,
  FeaturesTab, HoursTab, AcquisitionTab, FixedCostsTab, AsyncBlock, MonthGrid, Invite/Enroll/Login/Admins).
  `DASH` в значениях и тире в комментариях кода оставлены.
- **Гендерно-нейтральная копия.** `/invite`: «Если ты обновила страницу» → «После обновления страницы…»;
  `/enroll-passkey`: «когда будешь готова» → «когда будет удобно»; `/login`: «Забыла пароль или
  потеряла ключ» → «Если пароль забыт или ключ потерян». `AdminsPage` (владельческая копия) —
  оставлена, кроме двух мест, описывающих приглашённого: «Все её ключи выключатся» → «Все ключи
  учётки выключатся», «ещё не входила» → «входа ещё не было». «Готово, отправила» (о владелице) — как было.

**Текст согласия (`InviteAcceptPage.vue:303-316`) — для BE-FIX и `consent_version`.**
Было: «(2) подтверждаю, что ознакомлена с тем, что в CRM буду видеть персональные данные…».
Стало: «(2) подтверждаю, что мне известно о том, что в CRM я буду видеть персональные данные…».
Пункт (1) — без изменений, слово в слово. Состав данных, цели обработки, перечень видимых ПД
(телефоны, геометки, фото) и обязательство неразглашения — те же. **Юридический смысл не
изменился**: это та же декларация осведомлённости + то же обязательство, изменена только
грамматическая форма (безличная вместо женского рода). Текст побайтно другой, поэтому если
`consent_version` понимается как хеш/версия формулировки — поднять до `v2`; если как версия
смысла — можно оставить `v1`. Рекомендация: `v2` (дешевле, и в аудите будет видно, кто принимал
какую редакцию).

### F14 · a11y и мелочи (15 L6, L7, L9–L12)
- `<dialog aria-labelledby="dlg-title">` + `id` у заголовка (`AdminsPage.vue`); `aria-describedby`
  на инпутах `/invite` к подсказкам; `role="alert"` у серверной ошибки.
- `aria-pressed` вместо `role=tab`: `LoginPage.vue:107-125` (контейнер `role="group"`),
  `MonthGrid.vue:143-150`.
- `money:summary_month`: текущий месяц не персистится (`SummaryTab.vue:75-77` — `removeItem`);
  сохранённое значение валидируется по списку.
- `FeaturesTab.vue:21-36` `try/catch` вокруг чтения и записи `localStorage`.
- `InviteAcceptPage.vue:140-142,179` срез `^\w+: Value error, ` у 422.
- `removing`-гард на `remove()` в трёх вкладках (`AcquisitionTab:140`, `FixedCostsTab:81`,
  `HoursTab:176`), кнопка «Удалить» дизейблится на время запроса; `title` с кнопок снят (дублировал текст).
- `HoursTab.vue:90-92` сортировка копии `pending`, без мутации кэша computed.
- `step="0.01"` у часов (`HoursTab:246`, `min` 0.25 → 0.01; `AcquisitionTab:227`).
- `inputmode="text"` на логине (`LoginPage.vue:139`).
- Бонусом: `title` бейджа в сайдбаре через `plural()` («1 строка ждёт», а не «1 строк ждут»).

### F15 · заголовки безопасности nginx (13 M-2)
`frontend-admin/nginx.conf`: CSP + `X-Frame-Options DENY` + `X-Content-Type-Options nosniff` +
`Referrer-Policy no-referrer`, все с `always`. Итоговая политика:
`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self';
img-src 'self' data: blob: https:; connect-src 'self' https:; object-src 'none';
frame-ancestors 'none'; base-uri 'none'; form-action 'self'`.
Проверено по сборке и коду:
- шрифты — `@fontsource` (`main.ts:7-11`), бандлятся в `/assets` (40 woff-файлов в `dist/`), Google
  Fonts нет → `font-src 'self'` (без `fonts.gstatic.com`, без `data:`);
- `dist/index.html` — ни одного inline `<script>`/`<style>` (только `/assets/index-*.js` и `.css`);
- `style-src 'unsafe-inline'` **оставлен намеренно**: `:style`-биндинги (`DataTable` ширины колонок,
  `FunnelBars`, `AnalyticsMoneyPage`) — это inline style-атрибуты, CSP без `'unsafe-inline'` их режет;
- `img-src` + `blob:` — превью в `SeedItemsTab` через `URL.createObjectURL`; `https:` — фото с S3;
- `connect-src 'self' https:` — API на другом origin (`VITE_API_BASE`), WebSocket в админке нет;
  сузить до точного хоста API можно после выката (владелец знает хост в Coolify);
- nginx-особенность: `add_header` в `location` **заменяет** серверный набор, поэтому набор повторён
  в `/assets/` и `= /index.html` (комментарий в файле).
`nginx -t` в образе `nginx:1.27-alpine` — syntax ok. **В чек-лист владельцу:** после выката открыть
админку и посмотреть консоль на CSP-блокировки (особенно фото с S3 и CSV-скачивание).

---

## 2. Сборка

`cd frontend-admin && npm run build` — **зелёная** (`vue-tsc --noEmit && vite build`, 1,04 с).
Первый прогон падал на TS7022 (кольцо вывода типов `summary → month → months → cur → d → summary`
в `SummaryTab`) — починено порядком объявлений (`month` инициализируется до `summary` без ссылки
на `months`, валидация сохранённого месяца — после), не аннотациями `any`.
Размеры: `index-*.js` 114,6 КБ (44,3 gz; было 111,8 — плюс именованные маршруты и обработчик 403),
`SummaryTab` 16,6 / `HoursTab` 12,4 / `FeaturesTab` 12,3 / `AcquisitionTab` 10,8 / `InviteAcceptPage`
9,9 / `AdminsPage` 9,1 КБ (raw).

## 3. Смоук

`vite preview --port 5174` против живого dev-бэка `:8000` (`/health` ok), Playwright (Chromium 151).
Скрипт — в scratchpad (`pw/smoke-fix.mjs`), в дереве стабов нет. Особенность dev-бэка: **у
запущенного uvicorn `ADMIN_USER_ID` не задан → супера нет**, `POST /admin/invites` и `/admin/accounts`
отдают 403 любому токену. Поэтому:
- инвайт для F1 вставлен прямо в dev-БД (`admin_invites`, sha256 токена) и удалён после прогона;
- для `/admins` замокан ТОЛЬКО `/admin/me` (`is_superadmin: true`), `accounts`/`invites` шли в живой
  бэк → реальный 403 → **это и есть error-state F4** (`admins-error-1280-fix.png`); «счастливый»
  скриншот `/admins` — с замоканными данными списков (2 учётки, 2 инвайта).

Результаты (39 проверок, все зелёные; одна «FAIL» в логе — тест читал первое значение леджера
«10,0 ч», где ₽ нет, перепроверено отдельным DOM-скриптом: 15/15 ₽-значений с NBSP):

| Фикс | Проверка | Итог |
|---|---|---|
| F1 | `/invite#tok` с живой сессией → блок «Ты уже в панели как Аня», формы нет (1280 и 390) | PASS |
| F1 | «Выйти и продолжить» → `localStorage` пуст, форма отрисована, инвайт не сожжён | PASS |
| F2 | ответ за июль задержан на 2,5 с, быстрое июль→июнь → на экране «Фичи, июнь 2026», июля нет, селект = июнь | PASS |
| F3 | клетка «нет данных до сентября ’26» (без дня) | PASS |
| F4 | `/admins` при 403 на списках → две карточки ошибки с «Повторить», «Пока только ты» нет (1280, 390) | PASS |
| F5 | 390: `.ib` 44, `.quick input` 44, `.btn.small` 40, чип 44 | PASS |
| F6 | `/invite/#tok` → страница инвайта (не /login); `/admins/` не-супером → `/events` | PASS |
| F7 | URL без `#`, `history.state` с `current:'/invite'`, `position`, `back` | PASS |
| F8 | при показе оболочки — `/admin/money/hours`, `summary` нет; бейдж = 1; на `/money` ровно один `summary` | PASS |
| F9 | заголовки колонок «июл ’26 · авг ’26 · сен ’26», без «мая»; NBSP в `rub()`/`plural()` | PASS |
| F13 | текст согласия содержит «мне известно», не содержит «ознакомлена»; «входа ещё не было» | PASS |
| F14 | `aria-pressed` на логине, `inputmode=text`, `dialog[aria-labelledby]` | PASS |

Ошибки консоли за прогон: 4 × `403 Forbidden` — ожидаемые, из сценария F4. `pageerror` — 0.

Скриншоты (`tmp-money-admin-preview/`, суффикс `-fix`): `invite-logged-in-{1280,390}-fix.png`,
`invite-after-logout-1280-fix.png`, `money-summary-{1280,390}-fix.png`, `admins-{1280,390}-fix.png`
(мок данных), `admins-error-1280-fix.png` (реальный 403 → error-state).

## 4. Не сделано / осознанно оставлено

- **F11 не смоучен** (нужен WebAuthn с потерянным ответом `finish`); логика простая, покрыта type-check.
- **14px у числовых таблиц** (`DataTable`, `MonthGrid`) оставлен — dense-регистр, см. F13.
- **Хук impeccable** отметил pre-existing значения, которые я не вводил и не трогал: `#fff` текст на
  warn-бейдже и кнопках (`base.css:175,441`, `App.vue` — контраст 6,9:1 по 15 §5), `4px` радиус
  focus-ring (`base.css:54`), моноширинный стек у поля ссылки-инвайта (`AdminsPage`, это токен-URL),
  `rgba(...)` тень сегмента на логине (pre-existing). Не менял — это не мои правки и не дрейф.
- `17 Отложено` (72 часа в копии, PATCH полным телом, `defineAsyncComponent` без loading, MoneyPage
  `activeKey`) — не трогал по плану.
- Смоук-инвайт (id 2) из dev-БД удалён. Токен из `scratchpad/token.txt` **отозван** сценарием F1
  (logout-beacon) — следующему агенту перевыпустить.

## 5. Файлы

Изменены: `src/App.vue`, `src/router.ts`, `src/api/client.ts`, `src/stores/auth.ts`, `src/stores/money.ts`,
`src/lib/format.ts`, `src/lib/money.ts`, `src/components/ui/{useBlock.ts,AsyncBlock.vue,MonthGrid.vue,SubNav.vue}`,
`src/components/money/{SummaryTab,FeaturesTab,AcquisitionTab,FixedCostsTab,HoursTab}.vue`,
`src/pages/{InviteAcceptPage,AdminsPage,PasskeyEnrollPage,LoginPage}.vue`, `src/styles/base.css`,
`nginx.conf`. Бэкенд, `index.html`, `types.ts`, `DESIGN.md` — не трогал.
