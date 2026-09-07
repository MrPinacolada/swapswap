# 15 · Adversarial-ревью фронта: `frontend-admin` (деньги + инвайты + редизайн)

Дата: 2026-09-07. Ветка `main`, незакоммиченное рабочее дерево. Скиллы: `engineering-skills:adversarial-reviewer`
(три персоны: Saboteur / New Hire / Security Auditor), `engineering-skills:senior-frontend`, `impeccable`
(режим `audit`, register = product). Код не правил, git не трогал.

Проверено: `git status`/`git diff` по `frontend-admin/` и `frontend-landing/src/styles/tokens.css`; все новые
файлы FE-M и FE-D прочитаны целиком; контракты сверены с `backend/app/schemas/admin_money.py`,
`admin_money_report.py`, `admin_accounts.py`, `admin.py`; поведение гарда сверено с `backend/app/api/deps.py`
(`ENROLL_ALLOWLIST`, `get_moderator`), коды ошибок — с `services/admin_account_service.py`,
`passkey_service.py`, `core/errors.py`.

**Вердикт: CONCERNS.** Блокеров, которые роняют прод у живых людей, нет: сборка и strict-typecheck зелёные,
контракт зеркалит схемы бэка без единого расхождения по именам/опциональности, R-48…R-53 выполнены. Но пять
находок уровня HIGH надо закрыть до первого реального инвайта и до того, как владелец начнёт читать сетку
«Фичи» как источник правды.

---

## 1. Находки по убыванию серьёзности

Шкала: **HIGH** = сломает флоу или обманет владельца цифрой · **MEDIUM** = сломается в реалистичном
крайнем случае / заметная UX-дыра · **LOW** = чистота, консистентность, полировка.

### HIGH

**H1. Принятие инвайта при живой сессии владельца молча перезаписывает её во всех вкладках.**
`src/pages/InviteAcceptPage.vue:134` → `src/stores/auth.ts:65-73` (`accept()` пишет `localStorage['swap_admin_token']`).
Сценарий: владелец создал инвайт и кликнул по ссылке «проверить, что работает» (самый вероятный первый
клик). Preview и accept идут `noAuth` — это честно. Но `acceptSession()` кладёт токен новой учётки в
общий `localStorage`, и **все открытые вкладки CRM владельца** дальше ходят с токеном приглашённого
(`must_enroll=true` → 403 на всё, кроме enrollment), а супер-сессия выкинута без единого слова. Комментарий
R-48 в `router.ts:49-50` («сессия её не касается и ею не трогается») в этой части неверен.
Фикс: на `/invite` при `auth.isAuthed` показывать до формы блок «Ты уже в панели как {display_name}. Выйди
или открой ссылку в приватном окне» с кнопкой «Выйти и продолжить»; форму не рендерить, пока сессия жива.

**H2. Гонка загрузок в `useBlock`: под новым селектором могут остаться цифры старого.**
`src/components/ui/useBlock.ts:19-29` — `load()` без отмены и без счётчика; побеждает тот запрос, что
ответил последним. Триггеры: `SummaryTab.vue:51-58` (`watch(month)`), `FeaturesTab.vue:26` (`watch(seed)`),
`AcquisitionTab.vue:33` (фильтр дат). `AsyncBlock` глушит `pointer-events` только внутри блока, селектор
месяца снаружи и остаётся кликабельным. Сценарий: два быстрых переключения месяца, ответ за август пришёл
после ответа за сентябрь → шапка «сентябрь», в «В месяц сейчас» — августовские числа; `d.month` в meta
секции подсказывает правду, но hero-цифра и прогноз читаются как сентябрьские.
Фикс: в `useBlock` — `seq` счётчик (игнорировать резолв с устаревшим номером) или `AbortController`.

**H3. «нет данных с 01.09.2026» — выдуманный день.**
`src/components/ui/MonthGrid.vue:65,76` печатает `fmtDay(noDataBefore[key])`; `lib/format.ts:34-37`
подставляет `d = '01'`, если дня нет. Бэк отдаёт `no_data_before` как `YYYY-MM`
(`schemas/admin_money_report.py:30-31`, сравнение `month >= no_data_before` в `money_monthly.py:412-413`
работает только с `YYYY-MM`), а реальная дата инструментовки `USAGE_SINCE = date(2026, 9, 8)`. Владелец
читает «с 1 сентября» и считает сентябрь полным месяцем, хотя счётчик включился 8-го. Отчёт FE-M §4
называет это «работает без конверсии» — работает, но врёт на неделю. Для `daily_look_waste` (`usage_since`
= `2026-09-08`) день честный.
Фикс: для `YYYY-MM` печатать «нет данных до сентября ’26» (без дня); день оставить только когда пришла
полная дата. Либо попросить BE-A отдавать `no_data_before` как дату.

**H4. Ошибка загрузки списков в «Админах» показывается как пустое состояние «Пока только ты».**
`src/pages/AdminsPage.vue:44-52, 259-262, 305`. `load()` на reject ставит тост (гаснет за 4,2 с) и оставляет
`accounts = []` → рендерится «Пока только ты. Пригласи первого человека…» и «Приглашений ещё не было». При
5xx/сетевой ошибке владелец решит, что учёток нет, и выпишет второй инвайт. Все остальные новые экраны
сидят на `AsyncBlock` с карточкой ошибки и «Повторить»; этот — единственный на голом `ref`.
Фикс: `useBlock` + `AsyncBlock` (skeleton `table`) на обе таблицы, как в «Деньгах».

**H5. Тач-таргеты в таблицах «Денег» ниже 44px, а раздел задуман как «вписать с телефона после ивента».**
`AcquisitionTab.vue:368-377`, `FixedCostsTab.vue:237-246`, `HoursTab.vue:468-477` — `.ib` «Изменить/Удалить»
— текстовые кнопки без `min-height` (≈18px в dense-строке), «Удалить» стоит вплотную к «Изменить»;
`HoursTab.vue:444-453` — инлайн-ввод и «Ок» по 32px; `.btn.small`/SubNav/чипы `MonthGrid` — 34px
(`base.css:189`, `SubNav.vue:70`, `MonthGrid.vue:282`); `InviteAcceptPage.vue:341-348` «Показать» — без
высоты. DESIGN.md: «Тап-таргеты ≥44px». Удаление необратимо, промах по соседней кнопке дорог.
Фикс: на ≤720 — `min-height: 44px` и горизонтальный паддинг у `.ib`/`.quick`, кнопки действий в столбик
(как уже сделано в `PasskeysPage.vue:270-278`); `.btn.small` ≥40.

### MEDIUM

**M1. Гард и `isBare` сравнивают `to.path` со строкой — `/invite/` со слешем ломает флоу.**
`src/router.ts:51,53,68,70,73`, `src/App.vue:16-18`. vue-router в нестрогом режиме сматчит `/invite/` на
маршрут, но `to.path` останется `/invite/` → для неавторизованного: `!isAuthed` → редирект на `/login`,
**фрагмент с токеном при редиректе теряется**, инвайт не сожжён, но человек видит логин и не понимает,
что делать. Для авторизованного: страница откроется **внутри оболочки** (сайдбар), а гард ещё и дождётся
`ensureMe`. Тот же класс: `/admins/` для не-супера проходит гард. Слеш в конце появляется при ручном
копировании и у некоторых мессенджеров-превью.
Фикс: именованные маршруты и `to.name === 'invite'` (или `to.matched[0]?.path`), либо нормализация
`to.path.replace(/\/+$/, '')` в одном месте.

**M2. `history.replaceState(null, …)` стирает состояние vue-router; токен живёт в `route.hash`.**
`src/pages/InviteAcceptPage.vue:47`. Замена state на `null` убивает `{position, back, forward, current}`
vue-router — дальнейшие `popstate` (кнопка «назад») обрабатываются в degraded-ветке. Побочно это
полезно: vue-router на первой навигации сам записал `current: '/invite#<token>'` в `history.state`, и
`null` это подчищает. Но правильнее `history.replaceState({ ...history.state, current: '/invite' }, '',
'/invite')`. Второе: `route.hash`/`route.fullPath` у текущего маршрута до ухода со страницы содержат
токен (в памяти, не в storage — приемлемо, но стоит сказать в комментарии). Третье: переход дальше сделан
`router.replace` (`:135`) — именно поэтому токен не попадает в `history.state.back` следующей записи;
это не случайность, зафиксировать комментарием «не менять на push».

**M3. Бейдж сайдбара ходит в самый тяжёлый отчёт, и не один раз.**
`src/stores/money.ts:15-29`, `src/App.vue:35-41`, `src/components/money/SummaryTab.vue:203-208`.
При появлении оболочки — `GET /admin/money/summary` (полный расчёт сводки, сетки фич, курса) для **каждого**
модератора, включая операторов, которым «Деньги» не нужны. Заход на `/money`: второй `summary` из
`SummaryTab`, а если `pending_rows` разошёлся с кэшем — третий из `watch` (`:206`). При ошибке `loaded=true`
и повторов нет до перезагрузки вкладки. FE-M сам отметил это в 11 §6.
Фикс: `GET /admin/money/hours` → `totals.pending_rows` (уже в контракте) — это простая выборка одной
таблицы; в `SummaryTab` присваивать `moneyBadge.pendingHours = n` напрямую вместо повторного запроса; при
ошибке не выставлять `loaded`.

**M4. Две грамматики месяцев, и в одной из них баг «мая ’26».**
`src/lib/format.ts:3-16` — массив `MONTHS` в родительном падеже («мая») для дат вида «5 мая»;
`fmtMonth(ym, 'short')` (`:58`) берёт тот же массив для **заголовка колонки** → в мае сетка «Фичи» покажет
«мая ’26». Параллельно `lib/money.ts:52-79` держит свои `MONTHS_SHORT` («май», без апострофа: «сен 26») и
`MONTHS_GEN`; `monthShort` используется в `HoursTab` «По месяцам», `fmtMonth` — в `MonthGrid`. На одной
странице два написания одного месяца. `dateRu` (`lib/money.ts:82`) дублирует `fmtDay` (`format.ts:34`).
FE-D в 10 §7 просил реэкспортировать, не дублировать — выполнено только для `rub/int/pct/plural`.
Фикс: один источник в `format.ts` с двумя массивами (именительный для заголовков, родительный для дат);
`lib/money.ts` — только реэкспорт.

**M5. `rub()` склеивает число и «₽» обычным пробелом.**
`src/lib/format.ts:71`. `toLocaleString('ru-RU')` ставит между разрядами U+202F, а перед «₽» стоит U+0020 —
строка может перенестись «12 345 / ₽». В `LedgerList` и правых колонках `DataTable` спасает `nowrap`, но в
плашках (`SummaryTab.vue:229-239`), подсказках, строке ставок (`:199`, `FeaturesTab.vue:99`) и мобильных
карточках `MonthGrid` перенос возможен.
Фикс: ` ₽` (или U+202F). Проверить заодно `plural()` — там `${int(n)} ${word}`, для «3 строки ждут»
неразрывность тоже желательна.

**M6. Даты и «последний завершённый месяц» — по часам устройства, бэк считает по Москве.**
`src/lib/money.ts:92-121` (`todayIso`, `currentMonth`, `lastCompletedMonth`, `recentMonths`);
`FeaturesTab.vue:30` инициализирует `month` тем же `lastCompletedMonth()`. Владелец не всегда в MSK
(память: Бали, UTC+8). 1-го числа с 00:00 до 05:00 по Бали устройство уже в новом месяце, Москва — ещё нет:
`SummaryTab` дефолтом запрашивает месяц, который в MSK «ещё завершён» не до конца; в `FeaturesTab` на
телефоне `month` может не входить в `months` бэка → ни один чип не активен, все клетки «—». Для
`spent_on`/`worked_on` бэк даёт +1 день запаса — там нормально.
Фикс: после первого ответа брать `d.last_completed_month`/`d.current_month`/`d.months` и `tz` с бэка;
локальные хелперы — только как стартовое значение до ответа.

**M7. Страница регистрации ключа не умеет выходить из тупика после протухшей сессии.**
`src/App.vue:26-31` (watch `isAuthed` пропускает `isBare`, включая `/enroll-passkey`),
`src/pages/PasskeyEnrollPage.vue:43-60`. Сценарии: (а) токен истёк, пока человек искал телефон → 401 →
`auth.logout()` → редиректа нет, кнопка «Завести ключ» шлёт запрос без bearer → снова 401 → тишина плюс
тост «Unauthorized»; (б) `registerFinish` на бэке прошёл, ответ потерян сетью → повтор → бэк: ключ есть,
`amr=pwd` → 401 `passkey_required` (`deps.py:266`) → logout без объяснения, хотя ключ заведён.
Фикс: в `PasskeyEnrollPage` — `watch(() => auth.isAuthed, v => !v && router.replace('/login'))`; на
`ApiError.code === 'passkey_required'` считать регистрацию состоявшейся → `/login?enrolled=1`.

**M8. `ensureMe` при сетевой ошибке пускает именную учётку без ключа в разделы, где всё 403.**
`src/stores/auth.ts:44-63` (любая не-401 ошибка → `null`, гард пропускает), `src/router.ts:63-70`.
Обоснованно для старого бэка без `/admin/me`, но для `must_enroll` учётки означает: `/events` со всеми
блоками в ошибке `passkey_enrollment_required`, без редиректа на enrollment, и `me` не перезапрашивается.
Фикс: обработчик 403 с кодом `passkey_enrollment_required` в `client.ts` по образцу 401-хендлера: выставить
`mustEnroll=true` и увести на `/enroll-passkey`.

**M9. Плашка «показаны прошлые цифры» не говорит, за какой месяц.**
`src/components/ui/AsyncBlock.vue:51-54`. Вместе с H2/M3: селектор снаружи уже показывает новое значение,
блок — старые данные. Текст плашки должен нести контекст («показаны цифры за август»), иначе она читается
как «всё нормально, чуть подождать».

### LOW

**L1. Остатки хардкода цвета.** `AdminsPage.vue:366-369` — `background: #f6e6d9` + `var(--warn, #a05a2c)`;
при этом `base.css:369-372` уже объявляет глобальный `.badge.warn` на токенах, scoped-копия лишняя и
другого оттенка. `App.vue:107` — фолбэк `#a05a2c` устарел (токен `--warn = #944f1c` есть). `LoginPage.vue:209`
— `#e3e9e3` вместо `--ok-tint`. `LoginPage.vue:227` — `border-radius: 10px` = `--r-sm`.

**L2. Размеры шрифта мимо шкалы.** 103 «голых» px в `components/money/*` + новых страницах: 12.5 / 13.5 /
14 / 16 / 18 / 22 / 26px при шкале `--t-cap 12 · --t-sm 13 · --t-body 15 · --t-h2 17`. `MonthGrid.vue:245`
`.mg-live` — 10px. Не баг, но FE-D токены вводил ровно от этого.

**L3. Гендерные формы в копии, обращённой к приглашённому.** Текст согласия
`InviteAcceptPage.vue:264` «ознакомлена» — это юридическое заявление произвольного оператора, должно быть
нейтральным («ознакомлен(а)» или «мне известно, что…»; при смене — новая `consent_version` на бэке).
Там же `:171` «обновила»; `PasskeyEnrollPage.vue:70` «готова»; `LoginPage.vue:149-150`
«Забыла… потеряла»; `AdminsPage.vue:139` «Все её ключи», `:241` «ещё не входила», `:324` «Готово,
отправила». Персона бренда женская — для владелицы это ок (`AdminsPage`), но инвайт/enroll/личный логин
читает кто угодно.

**L4. Слово «рядом» — не в запрещённом смысле, но ловится грепом владельца.**
`PasskeyEnrollPage.vue:103,109` «телефон рядом» → «телефон под рукой»; `InviteAcceptPage.vue:198` «рядом с
твоими решениями» → «в одной строке с твоими решениями»; `FeaturesTab.vue:142` «Рядом их не ставить» → «в
один ряд не ставить». «Сосед/район» — нет.

**L5. Длинное тире в копии.** DESIGN.md Don'ts: «Длинное тире в копирайте». В новых файлах ≈150 (`SummaryTab`
34, `HoursTab` 21, `PasskeyEnrollPage` 16, `AdminsPage` 15, `InviteAcceptPage` 14, `FeaturesTab` 14). Часть —
легитимный `DASH` в значениях; текстовые — «Реклама всего — …», «идёт — цифры неполные» — на `:`/`,`/`·`.

**L6. A11y.** `AdminsPage.vue:308` `<dialog>` без `aria-labelledby` (заголовок есть, `id` нет). Подсказки
`hint bad` не привязаны `aria-describedby` к инпуту. Три словаря для одного контрола: `LoginPage` табы
`role=tab` без `tabpanel` и стрелок, `MonthGrid` чипы тоже `role=tab`, `SubNav` кнопки — `aria-pressed`.
Достаточно `aria-pressed` везде (это переключатели, не табы).

**L7. `localStorage`.** Три схемы ключей: `money:*`, `swap_admin_*`, `swap.moderatorLabel` — коллизий
нет, но префикс стоит унифицировать. `money:summary_month` хранится бессрочно: 1-го числа страница
откроется на месяце, который вчера был «явно выбранным текущим», а не на новом последнем завершённом
(07: «текущий — только по явному выбору»). `FeaturesTab.vue:21-22` пишет без `try/catch` (Safari private →
исключение в watcher), `SummaryTab.vue:42-56` — с ним.

**L8. Числа в копии, которые протухнут.** «72 часа» (`AdminsPage.vue:181,315`) при `admin_invite_ttl_hours`
в конфиге; «около 2 800 ₽/мес» (`FixedCostsTab.vue:154`) — снимок дашборда.

**L9. 422 показывается сырым.** `InviteAcceptPage.vue:146` печатает `e.message`; для валидаторов бэка это
«password: Value error, Пароль короче 12 символов.» (`core/errors.py:129`). Клиент предвалидирует, случай
редкий, но NFKC-нормализация на бэке может укоротить пароль ниже 12 после того, как клиент насчитал 12.
Срезать `^\w+: Value error, `.

**L10. `remove()` в трёх вкладках без `busy`-гарда** (`AcquisitionTab.vue:139`, `FixedCostsTab.vue:80`,
`HoursTab.vue:173`) — второй клик после `confirm` даёт 404-тост. `HoursTab.vue:90` сортирует
`pending.value` на месте (мутация кэша computed). `MoneyPage.vue:55` `activeKey` дублирует `tab`;
`defineAsyncComponent` без `loadingComponent` — пустой экран на медленном чанке. `daysSince` живёт в
`lib/money.ts`, а нужен `AdminsPage`.

**L11. Формы чисел.** `HoursTab.vue:237` `step="0.25"` — браузер не пропустит 0,3, хотя бэк принимает два
знака; `AcquisitionTab.vue:220` `step="0.5"`. Смесь нативной валидации (`required`, `min`, `step`) и своих
тостов — два разных вида ошибки на одной форме. `money_rub` стартует с «0», который надо стереть. PATCH шлёт
полное тело формы (`updateAcquisition(id, body)` типизирован `Partial`, по факту всегда всё) — при двух
операторах последняя запись молча перетирает чужие правки; для одного владельца приемлемо.

**L12. `LoginPage.vue:138` `inputmode="email"`** на логине без «@» — лишняя клавиша на мобильной клавиатуре;
`inputmode="text"` (autocapitalize уже `none`).

**L13. Дублирование констант бэка.** `LOGIN_RE {3,32}`, 12/128, `maxlength=60` — совпадают с
`LOGIN_MAX_LEN=32`, `DISPLAY_NAME_MAX_LEN=60`, `LABEL_MAX_LEN=60`, `PASSWORD_MIN/MAX=12/128`. Зеркало
осознанное, но комментарий-ссылка на источник есть не везде.

---

## 2. Контракт: `types.ts` против Pydantic

Сверено поле за полем. **Расхождений по именам, типам и опциональности нет.**

| Схема бэка | TS-зеркало | Итог |
| --- | --- | --- |
| `AcquisitionRowIn/Out`, `AcquisitionTotals`, `ChannelTotals`, `AcquisitionListOut` | `AcquisitionRowIn/Out`, … (`types.ts:821-870`) | ✔ `hours: number\|null`, счётчики `int\|null`, `title/comment` nullable |
| `FixedCostIn/Out`, `FixedCostsListOut` | `types.ts:872-893` | ✔ `empty: boolean`, `monthly_rub` |
| `HoursRowIn/Out`, `HoursTotals`, `HoursMonthRow`, `HoursListOut` | `types.ts:895-942` | ✔ `pending`, `fill_after`, `hours_per_handed` |
| `MoneySettingsOut/In` | `types.ts:944-946`, `putMoneySettings` | ✔ `gt=0 \| null` — форма не даёт 0 (`SummaryTab.vue:84`) |
| `SummaryAcquisitionOut`, `SummaryMonthOut`, `TopFeatureOut`, `ForecastRowOut`, `ForecastFeatureOut`, `RunwayOut`, `SummaryHoursOut`, `MoneySummaryOut` | `types.ts:948-1046` | ✔ включая `explain: dict[str,str]` |
| `FeatureSeriesOut`, `FeatureTotalsOut`, `DailyLookWasteOut`, `MoneyFeaturesOut` | `FeatureMonthlyRow`, `FeaturesMonthlyOut` (`types.ts:1048-1083`) | ✔ имена типов другие, поля 1:1 |
| `AdminMeOut`, `AdminLoginOut` (+`must_enroll_passkey`), `InviteAcceptOut` | `AdminMe`, `AdminLoginOut` | ✔ accept использует `AdminLoginOut` с nullable `access_token` — безопаснее, чем бэк |
| `InviteOut`, `InviteCreated`, `InvitePreviewOut`, `InviteAcceptIn` (`consent: Literal[True]`) | `InviteRow`, `InviteCreated`, `InvitePreviewOut`, `AcceptInviteIn` (`consent: true`) | ✔ |
| `AccountOut`, `AccountResetOut` | `AccountRow`, `AccountResetOut` | ✔ |
| Query: `from`/`to` (alias), `month`, `seed`, `months` | `api/money.ts` | ✔ `qs()` не шлёт пустые |
| Коды ошибок: `invite_invalid` 404, `login_taken` 409, `login_mismatch` 409, `passkey_last_one` 409, `passkey_enrollment_required` 403, `passkey_required` 401 | ветвления в `InviteAcceptPage`, `PasskeysPage` | ✔ (кроме M8: 403 `passkey_enrollment_required` глобально не обрабатывается) |

Нюансы формата (не расхождения):

- `no_data_before` — `YYYY-MM`; `MonthGrid` сравнивает `slice(0, 7)` корректно, но печатает выдуманный день
  (**H3**). `usage_since` — `date.isoformat()` = `YYYY-MM-DD`, там всё честно.
- Даты `created_at`/`expires_at` идут в `fmtDate` → `new Date(iso)`; бэк отдаёт tz-aware datetime — ок.
- Числа нигде не приходят строками: `hours` — `float`, деньги — `int`; на фронте `Number()` только над
  значениями инпутов.

---

## 3. Гард роутера и `stores/auth.ts` — что проверял и что вышло

| Кейс | Результат |
| --- | --- |
| Неавторизованный на `/login` | пускается сразу (`router.ts:57-58`), петли нет ✔ |
| Неавторизованный на `/enroll-passkey`, `/money/hours?add=1` | → `/login`; `redirect`-параметра нет, после входа — `/events` (было и раньше) |
| Протухший токен в storage, заход на `/login` | → `/events` → `ensureMe` 401 → `logout` → `/login`: один лишний прыжок, петли нет ✔ |
| `ensureMe` сеть/5xx | гард пропускает; для `must_enroll` учётки — мёртвая панель (**M8**) |
| `ensureMe` 401 | глобальный хендлер снял сессию, гард видит `!isAuthed` ✔ |
| Отключённая учётка (`disabled_at`) | бэк отдаёт 401 (`deps.py:255-256`) → logout ✔ |
| 403 `passkey_enrollment_required` | не обрабатывается глобально (**M8**) |
| `/invite` точное совпадение, `/invite/` | со слешем — ломается (**M1**) |
| `hashchange` (вторая ссылка в той же вкладке) | `boot()` перечитывает ✔ (`InviteAcceptPage.vue:69-73`) |
| `must_enroll` после регистрации ключа до logout | `PasskeyEnrollPage` делает `logout()` сразу после `registerFinish` ✔; бэк после первого ключа всё равно режет pwd-сессию 401 (`deps.py:263-266`) — самовосстановление |
| Повторная регистрация после потерянного ответа | 401 `passkey_required` → logout без объяснения (**M7**) |
| 401 внутри флоу инвайта | `noAuth` → `fail(data, res, silent401=true)` → `onUnauthorized` **не** вызывается (`client.ts:32-33, 58, 62`) ✔; `previewInvite`/`acceptInvite` оба `noAuth` ✔ |
| accept при живой сессии в соседней вкладке | перезаписывает её (**H1**) |
| `acceptSession` → `router.replace('/enroll-passkey')` → гард ждёт `ensureMe` | `meInflight` дедуплицирует, флаг `mustEnroll` стоит до ответа `me` ✔ |
| Не-супер на `/admins` | → `/events` ✔; `/admins/` — проходит (**M1**) |
| Mid-session 401 на `/enroll-passkey` | `App.vue` watch пропускает `isBare` → редиректа нет (**M7**) |

---

## 4. Безопасность на клиенте (R-48…R-53) — выполнено

- Токен читается **только** из `location.hash` (`InviteAcceptPage.vue:45`), `replaceState` — **до** первого
  запроса (`:47`, ещё до проверки `raw`) ✔.
- В `localStorage`/`sessionStorage` не пишется; `console.*` в новых файлах нет; `toast.err` печатает только
  `e.message` (`stores/toast.ts:25`); `main.ts` без внешних SDK, URL никуда не уходит ✔.
- `<meta name="referrer" content="no-referrer">` (`index.html:10`) ✔.
- `autocomplete`: `/invite` — `name` / `username` / `new-password` ×2; `/login` — `username` /
  `current-password`; `autocapitalize="none"`, `spellcheck="false"` на логине ✔. Пароль — `type=password` с
  тумблером «Показать» на оба поля ✔.
- Список инвайтов — без токена (`InviteOut`), показ один раз в `<dialog>`, `navigator.clipboard` с фолбэком
  на `select()` readonly-инпута (`AdminsPage.vue:84-94`) ✔.
- `ENROLL_ALLOWLIST` (`deps.py:212-220`) содержит `/admin/me` и `/admin/logout` → `postBeacon` при выходе с
  enrollment реально отзывает токен ✔.
- Чекбокс согласия не преддефолтный, `consent: true` литералом, `consent_version` фиксирует бэк ✔.
- `apiBlob` (CSV) ходит с bearer и **не** глушит 401 — правильно.
- Замечания: H1 (перезапись сессии), M2 (`history.state`), L9 (сырой 422).

---

## 5. Impeccable audit (register = product)

### Anti-Patterns verdict — PASS

AI-теллов нет: без gradient-text, side-stripe, глассморфизма, одинаковых карточных сеток; `LedgerList` —
именно бухгалтерский список, а не плитки; единственный hero-KPI на «Сводке» — осознанное решение UX-гейта
(04 §3), не шаблон; кикеров над секциями нет; шрифты по системе (Golos в цифрах, Unbounded только в h1/бренде);
motion — 160/280 мс, `ease-out`, reduced-motion учтён в `AsyncBlock`/`LoginPage`.

### Health score

| # | Измерение | Балл | Ключевая находка |
| --- | --- | --- | --- |
| 1 | Accessibility | 3 | focus-ring, `aria-invalid`, `role=status/alert`, подписи у инпутов есть; нет `aria-labelledby` у dialog, три словаря ролей у переключателей (L6), тач-таргеты (H5) |
| 2 | Performance | 3 | скелеты вместо спиннеров, ленивые чанки; `summary` ×2-3 на визит (M3), `MonthGrid` держит оба DOM-варианта (desktop+mobile) сразу |
| 3 | Responsive | 2 | таблицы скроллятся в обёртке, формы 2 колонки, сетка → 1 колонка; но кнопки строк <44px, инлайн-ввод «передано» в далёкой колонке на 390 (FE-M сам отметил), «Показать» без высоты |
| 4 | Theming | 3 | токены `--s-*`/`--t-*`/статусы применены системно; 3 остатка hex (L1), ~100 голых px размеров (L2) |
| 5 | Anti-Patterns | 4 | чисто |
| | **Итого** | **15/20** | **Good** — добить слабые измерения |

Контраст проверен расчётом: `--warn #944f1c` на `--bg #f4ebef` ≈ 5,3:1, на `--warn-tint #f7e4d2` ≈ 5,0:1,
белый на `--warn` (бейдж сайдбара) ≈ 6,9:1 — AA везде, в т.ч. для 12px `.partial`. `--muted` на `--surface`
≈ 5,3:1 ✔. Единственное сомнение — `.mg-live` 10px bold на тинте: контраст проходит, размер ниже разумного.

### Копия

Тон «ты» выдержан, объяснялки под цифрами (`.hint`, `explain`) всегда видимы — как просил владелец. Замечания:
гендерные формы к приглашённому и юридический текст (L3), «рядом» для грепа (L4), длинное тире (L5),
«₽» через обычный пробел (M5), склонения через `plural()` ✔ («3 строки ждут»), `title` бейджа сайдбара «N
строк ждут» без склонения (`App.vue:61`).

### Состояния

Каждый блок «Денег» на `AsyncBlock`: скелет / ошибка с «Повторить» / обновление с полоской / stale-баннер ✔;
`EmptyState` с действием на трёх вкладках ✔; «Админы» — единственный без error-state (H4); `/invite` —
loading/invalid/form/done ✔; `/enroll-passkey` — детект платформенного аутентификатора до церемонии, три
разных текста ошибок ✔.

### Recommended actions

1. **[P1] `/impeccable harden`** — H1, H4, M7, M8: сессия при accept, error-state «Админов», тупики enrollment.
2. **[P1] `/impeccable adapt`** — H5: тач-таргеты в таблицах и инлайн-вводе на ≤720.
3. **[P1] `/impeccable clarify`** — H3, M5, L3, L4, L5: «нет данных до …», неразрывный ₽, нейтральное согласие.
4. **[P2] `/impeccable typeset`** — M4, L2: одна грамматика месяцев, размеры на шкалу.
5. **[P2] `/impeccable optimize`** — M3: бейдж на `hours.totals.pending_rows`.
6. **[P3] `/impeccable polish`** — L1, L6, L7, L10-L12.

---

## 6. Сборка

- `cd frontend-admin && npm run build` — **зелёная** (`vue-tsc --noEmit && vite build`, 216 модулей, 1,15 с),
  предупреждений Vite нет.
- `./node_modules/.bin/vue-tsc --noEmit` отдельно — **exit 0** (`npx vue-tsc` хук RTK переписал в
  `npm run vue-tsc`, поэтому вызван бинарь напрямую).
- Размеры: `dist/` 1,2 МБ, из них ≈600 КБ шрифты (Unbounded latin-ext woff 69 КБ — самый крупный ассет).
  `index-*.js` 111,79 КБ (43,17 gz), `index-*.css` 19,89 КБ (6,58 gz). Новые чанки: `SummaryTab` 16,3 /
  `HoursTab` 12,2 / `FeaturesTab` 11,9 / `AcquisitionTab` 10,7 / `AdminsPage` 9,2 / `InviteAcceptPage` 8,6 /
  `FixedCostsTab` 6,4 / `PasskeyEnrollPage` 4,7 / `MoneyPage` 2,7 КБ (raw). Все ленивые — на холодный старт
  не влияют.
- Дельту к `HEAD` не измерял: для этого нужен `stash`/`worktree`, а git трогать запрещено.

---

## 7. Проверено — в порядке

- Контракт `types.ts` ↔ Pydantic: без расхождений (§2).
- `noAuth` реально пропускает `onUnauthorized`; `bearer` — тоже; `apiBlob`/`apiForm` — нет (правильно).
- `ENROLL_ALLOWLIST` покрывает всё, что дергает `/enroll-passkey` и `logout`.
- Отключённая учётка → 401 → клиентский logout; `passkey_required` после первого ключа → 401 → logout.
- Роутер: `/invite` и `/seed-session/*` вне гарда; `/login` без петли; не-супер не видит «Админы» ни в меню, ни по прямой ссылке.
- Фрагмент стирается до первого запроса; при отсутствии фрагмента — отдельный текст про перезагрузку.
- Инвайт: логин фиксирован при re-enroll (readonly + подсказка), `login_mismatch`/`login_taken`/`invite_invalid`/429 разведены по текстам.
- `AdminsPage`: «Сбросить вход» недоступен при `password_set=false` (второй reset не сожжёт первый инвайт); `no_passkey_since ?? created_at` для «ключа нет N дней»; disable с явным предупреждением про живые вкладки.
- `PasskeysPage`: клиентский стоп на последний ключ именной учётки + перевод 409 `passkey_last_one`.
- Формы «Денег»: пустой инпут → `null`, не 0 (`optInt/optNum`); `capital_rub` пустое = `null`, ноль не сохраняется; `feed ≤ users`, `handed ≤ listed` проверяются до запроса; после каждой мутации — `list.load()`; бейдж обновляется после правок в «Часах».
- `AsyncBlock` держит старые данные при обновлении (без прыжка вёрстки) и показывает stale-баннер при ошибке.
- `MonthGrid`: три вида пустоты разведены; colspan-схлопывание «нет данных»; на телефоне итог над списком, текущий месяц помечен «идёт».
- `DataTable` рендерит ровно `columns.length` ячеек; `tfoot` в трёх вкладках совпадает по числу колонок (12 / 6 / 9).
- Токены: `--warn`, `--ok`, `--bad` с тинтами, `--s-*`, `--t-*`, `--viz-*` определены в обеих `tokens.css` зеркально; лендинг свои `--step-*` не трогает.
- `prefers-reduced-motion` — в `AsyncBlock`, `LoginPage`, `base.css`.
- `<dialog>` нативный: Esc закрывает, `@close` чистит `created`, backdrop есть.
- Горизонтального скролла страницы нет: таблицы и `MonthGrid` скроллятся внутри обёртки, `.shell` на `minmax(0,1fr)`.
- Слов «сосед», «район» в новых файлах нет; «рядом» — только в техническом смысле (L4).
