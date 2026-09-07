# 10 · FE-D: дизайн-слой админки + редизайн «Аналитики» — отчёт

Дата: 2026-09-07. Ветка: рабочее дерево `main` (git не трогал — рядом пишут FE-M, BE-A, BE-B).
Гейты: `impeccable` (HARD RULE #3, register = product) + `engineering-skills:senior-frontend` +
`dataviz` (палитра сплит-бара прогнана через `validate_palette.js`). Контракт — 06-tech-plan §4.1,
решения — 07 «Часть C», UX — 04 §2–§4.

Скриншоты для владельца: `tmp-analytics-redesign-preview/` в корне репо (список внизу).

## 1. Токены

`frontend-admin/src/styles/tokens.css`, зеркально добавлено в `frontend-landing/src/styles/tokens.css`
(лендинг собирается, свои `--step-*` не тронуты).

| Группа | Токены |
| --- | --- |
| Отступы | `--s-1` 4 · `--s-2` 8 · `--s-3` 12 · `--s-4` 16 · `--s-5` 24 · `--s-6` 32 · `--s-7` 48 · `--s-8` 64 (px) |
| Типографика (fixed rem, product-шкала) | `--t-cap` 12 · `--t-sm` 13 · `--t-body` 15 · `--t-h2` 17 · `--t-h1` 24 · `--t-kpi` 32 · `--t-kpi-hero` 44 |
| Статус | `--ok` = `--give-deep` · `--ok-tint` · `--warn` `#944f1c` (5.3:1 на бумаге) · `--warn-tint` `#f7e4d2` · `--bad` = `--danger` · `--bad-tint` |
| Тинты | `--give-tint` `#e3e9e3` · `--accent-tint` `#f3dde4` (раньше использовались с фолбэком либо голым хексом) |
| Серии графиков | `--viz-1` `#5a4d9e` · `--viz-2` `#d2718e` · `--viz-3` `#a8552e` — dataviz-валидировано (CVD ΔE ≥ 8, chroma, контраст к surface); статусные цвета сериями не используются |

Почему цифры KPI — Golos 700, а не Unbounded: dataviz + product-register запрещают display-шрифт
на hero-цифре и `tabular-nums` на крупных числах; Unbounded остаётся для h1/вордмарка.

## 2. base.css — что изменилось

- `body`/`h1`/`h2` — через `--t-*`; отступы через `--s-*` (px остались только у хайрлайнов и картинок).
- Сброс `input[type=checkbox|radio|range|file]` (`width:auto`, без рамки/паддинга, `accent-color`), глобальная `.chk`.
- `.page-head`: первый ребёнок `margin-right:auto`, остальные — группой справа (лечит 4 ребёнка через `space-between`).
- `.page-body` (grid, gap `--s-4`) + `min-width:0` у детей `.page-body/.kpi-row/.two-col/.stat-row` (лечит горизонтальный скролл страницы на телефоне: широкая таблица растягивала дорожку).
- `.shell` на ≤720 — `minmax(0,1fr)` вместо `1fr` (nowrap-SubNav растягивал колонку до 475px).
- Сетки `.kpi-row`, `.two-col`, `.stat-row`; утилиты `.hint`, `.lede`, `.link`, `.num`, `.badge.warn`.
- Бейджи `.badge.green/.rose` — на `--give-tint`/`--accent-tint`.

## 3. Компоненты `src/components/ui/` — API как реализовано

Barrel: `import { StatCard, … } from '../components/ui'`; типы — `components/ui/contracts.ts`.

| Компонент | Props | Slots | Emits |
| --- | --- | --- | --- |
| `PageHeader` | `title: string`, `subtitle?: string` | `actions` | — |
| `SubNav` | `items: SubNavItem[]` (`{key,label,to?,badge?}`), `modelValue?: string`, `ariaLabel?` | — | `update:modelValue(key)` — только для пунктов без `to`; с `to` — RouterLink, активен при `route.path === to` |
| `StatCard` | `label`, `value: string\|number`, `sub?`, `tone?: 'ok'\|'warn'\|'bad'\|'na'`, `explain?`, `hero?`, `flat?` (без рамки, для рядов внутри Section), `wide?` (2 колонки) | default (под цифрой: график/список), `sub`, `explain` | — |
| `Section` | `title`, `explain?`, `meta?` (мелкая подпись после заголовка) | default, `explain`, `actions` | — |
| `DataTable<T extends object>` | `columns: Column[]` (`{key,label,align?,width?,format?:'int'\|'rub'\|'pct',nowrap?}`), `rows: T[]`, `rowKey?: keyof T \| (row,i)=>key`, `stickyFooter?`, `rowClass?: (row)=>string`, `empty?: string`, `dense?` | `cell-<key>` `{row,value,index,column}`, `cell` (фолбэк для всех колонок), `footer` `{columns}` — содержимое `<tfoot>` (свой `<tr>`) | — |
| `Pager` | `page`, `hasNext`, `hasPrev?` (по умолчанию `page>1`), `pages?`, `disabled?` | — | `change(page)` |
| `FilterBar` | `submitLabel?` (= «Обновить»), `busy?` | default (`<label class="fld [narrow\|grow\|wide]">`, `<label class="chk">`), `actions` | `submit` |
| `EmptyState` | `text`, `hint?` | default (действие) | — |
| `MonthGrid` | `months: string[]` (YYYY-MM), `rows: {key,title,values:(number\|null)[],sub?}[]`, `format: 'int'\|'rub'\|'pct'`, `currentMonth?`, `noDataBefore?: Record<key, 'YYYY-MM-DD'>`, `totals?: {title?,values}`, `modelValue?` (выбранный месяц на телефоне) | — | `update:modelValue(month)` |
| `AsyncBlock` | `block: Block<unknown>`, `skeleton?: 'kpi'\|'table'\|'chart'\|'text'` | default (рендерится при `data != null`) | — |

`DataTable` рендерит ровно `columns.length` ячеек в каждой строке; `null` → «—»; на ≤720 —
горизонтальная прокрутка внутри обёртки. `stickyFooter` липкий только на десктопе.

`MonthGrid`: десктоп — таблица, липкая первая колонка + липкий подвал `totals`; соседние клетки
«нет данных с DD.MM.YYYY» схлопнуты в одну с colspan; `null` без правила → «—»; текущий месяц —
чип «идёт». Телефон (≤720) — лента чипов-месяцев (по умолчанию последний завершённый), плашка
«сентябрь ещё идёт — цифры неполные», итог отдельной карточкой НАД списком, карточка на строку.

Хелперы: `useBlock(loader): Block<T>` (`{data,error,loading,load()}`, `load` не бросает, старые
данные при перезагрузке не сбрасываются), `loadAll(...blocks)` = `Promise.allSettled`.
`ANALYTICS_SUBNAV` — четыре пункта раздела.

`lib/format.ts` дополнен: `int()`, `rub()`, `pct()`, `plural()`, `fmtDay()`, `fmtMonth(ym, 'short'|'full')`.

Графики: `LineChart` — hit-круги с `<title>`-подсказкой, базовая линия `--line`, размеры через токены;
`FunnelBars` — токены, `title` на ступени.

## 4. Страницы

`AnalyticsPage` (Обзор), `AnalyticsMoneyPage` (заголовок **«Себестоимость»**, путь `/analytics/money`),
`AnalyticsLooksPage`, `AnalyticsEventsPage` — на `PageHeader` + одной `SubNav`
(Обзор · Себестоимость · Образы дня · Сырые события), блоки в `.page-body`, контент/пояснялки
владельца сохранены дословно.

## 5. Закрытые дефекты (список из разведки)

1. 9 `<th>` / 8 `<td>` на странице денег — `DataTable` с 9 колонками, `fashn_rub` рендерится.
2. Нет `v-else`/пустого состояния и невидимый refresh на странице денег — `AsyncBlock` (скелет / ошибка с «Повторить» / полупрозрачный прежний рендер с полоской при обновлении) + `empty` в таблице.
3. `.chk` не объявлен — глобальный в base.css.
4. `input{width:100%}` без сброса чекбокса — сброс в base.css.
5. `.link` отсутствовал на одной странице — глобальный.
6. Хардкод `#6d5ae0/#d2694b/#8a8f98/#1a7f37/#2f8f5b/#a05a2c` и два фолбэка `--ok/--warn` — убраны, токены определены.
7. rem/px микс — токены; в страницах px только у хайрлайнов/картинок.
8. Нулевой зазор между `.card.block` — `.page-body` grid gap.
9. `.page-head` с 4 детьми через `space-between` — починен.
10. Три призрачные кнопки как единственный путь к подстраницам — `SubNav` на всех четырёх.
11. Подстраницы не в сайдбаре — внутри раздела через `SubNav` (сайдбар — файл FE-M, см. §7).
12. `Promise.all` на 5 эндпоинтов — независимые `useBlock` + `loadAll`, ошибка одного блока локальна (снято на `*-desktop-error.png`).
13. `LooksPage` переопределял `.card` — своя `.look`.
14. Нет spacing/type токенов — есть.
15. Горизонтальный скролл страницы на телефоне (585px на дашборде, 85px на всех — сайдбар) — 0px на всех четырёх страницах при 390.
16. Сплит-бар: серии по dataviz — фиксированный порядок, 2px зазор, легенда с числами.

## 6. Проверки

- `npm run typecheck` (vue-tsc strict) — в файлах FE-D (`components/ui/*`, `components/charts/*`, `pages/Analytics*.vue`, `lib/format.ts`) ошибок нет; в момент отчёта весь `frontend-admin` типчекался чисто, пока FE-M не начал писать `components/money/*`.
- `npm run build` в `frontend-admin` — **падает вне моей зоны**: на момент отчёта ошибки только в незавершённых файлах FE-M (`components/money/HoursTab.vue`, `SummaryTab.vue`, экспорт `lib/money.ts`, `MoneyPage.vue` → `FeaturesTab.vue`). Перегнать `npm run build` после того, как FE-M закончит.
- `frontend-landing` `npm run build` — чисто.
- Рендер: dev-сервер на :5199, бэк не логинил — API подменён на уровне Playwright (`route.fulfill`), в дереве стабов нет. `MonthGrid`/`StatCard`-тона/`EmptyState`/`SubNav` (с `badge` и button-режимом) — на scratch-harness вне репо.

Скриншоты (`tmp-analytics-redesign-preview/`): `analytics|money|looks|events-{desktop,mobile}.png`,
те же с суффиксом `-error` (блок `bot` отдаёт 500 — остальные живут), `components-desktop.png`,
`components-mobile.png`, `components-mobile-current-month.png`.

## 7. Заметки для FE-M

- `rub()/plural()` теперь в `lib/format.ts` — в `lib/money.ts` реэкспортируй, не дублируй. Там же `int/pct/fmtDay/fmtMonth`.
- Для вкладок «Денег» внутри одной страницы — `SubNav` без `to` + `v-model`; `badge` для «Часы · N».
- `router.ts`: маршрут `/analytics/money` всё ещё с кривым отступом (одна строка) — поправь заодно.
- `App.vue`: подстраницы аналитики в сайдбар не нужны — они в `SubNav`. Пункт «Аналитика» подсвечивается и на подстраницах (`router-link-active` не exact) — это правильно.
- `App.vue` дёргает `/admin/me` и `/admin/money/summary` при каждом заходе (видно в мок-логе) — ок, но на 404/500 бейдж должен молчать.
- Скелеты: `AsyncBlock` держит прежние данные при перезагрузке — не сбрасывай `block.data` перед `load()`.
- `useBlock` — `shallowReactive`: замена `data` целиком триггерит рендер, мутация внутри — нет.
- Sticky-подвал `DataTable` работает при `overflow: visible` у обёртки (десктоп); на телефоне — прокрутка без липкости (UX §2.4 для сетки решает `MonthGrid`, итог сверху).
- Импорт: `import { PageHeader, SubNav, … } from '../components/ui'`.
