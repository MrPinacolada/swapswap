# 20 · Финальная верификация эпика (после 18 BE-FIX и 19 FE-FIX)

Дата: 2026-09-07. Ветка `main`, рабочее дерево без коммитов. Git не трогал (ни stash, ни checkout,
ни restore, ни commit; только `git status` / `git diff` / `git ls-files` для подсчётов и грепа).
Прогон на **дефолтной** тестовой базе, параллельных прогонов не было.

## Итог

**Всё зелёное.** Правок в этом проходе — одна строка в `config.py` (+ комментарий). Фронт не менял:
проверка п. 2 показала, что чинить нечего.

## 1. Что изменилось в этом проходе

### `admin_consent_version`: `"v1"` → `"v2"`

`backend/app/core/config.py:1080` (env-overridable `ADMIN_CONSENT_VERSION`). Основание: 19 §F13 —
FE-FIX изменил формулировку пункта (2) согласия («ознакомлена» → «мне известно»); смысл тот же,
текст побайтно другой, и 19 рекомендует `v2` ради трассируемости в аудите (`admin_accounts.consent_version`
покажет, кто какую редакцию принимал). Над строкой добавлен комментарий с датой и ссылкой на 19 §F13.

Греп тестов на зашитую версию: единственное место, где сравнивается версия согласия оператора, —
`backend/tests/test_admin_accounts.py:234` (`acct.consent_version == get_settings().admin_consent_version`),
то есть тест читает значение из настроек, а не хардкодит. Остальные `"1.0"` в
`test_auth_signup.py` / `test_retention.py` / `test_consent.py` относятся к `consent_version`
пользователя мобилки (другая настройка), не трогал. Правок тестов не потребовалось.

### Logout после первого ключа (п. 2 задания): фикс НЕ нужен

Сценарий: после `register/finish` бэк бампает `tv` (18 B4), и beacon `POST /admin/logout` старым
токеном получает 401 вместо 200.

Проверено по коду:
- `frontend-admin/src/stores/auth.ts:132-143` `logout()` — **синхронная**: берёт `bearer`, зовёт
  `postBeacon(...)` и сразу, не дожидаясь, чистит `token/pending/me/mustEnroll`, `setToken(null)`,
  `localStorage.removeItem`. Ничего не `await`-ится, исключение из сети сюда не долетает.
- `frontend-admin/src/api/client.ts:91-96` `postBeacon` — голый `fetch(...).catch(() => undefined)`,
  без `parse`/`fail`, поэтому глобальный обработчик 401 не вызывается. HTTP-401 для `fetch` — это
  успешно resolved-промис, не reject; сетевая ошибка гасится `catch`.
- `frontend-admin/src/pages/PasskeyEnrollPage.vue:58-63` `done()` — `auth.logout()` и затем
  безусловный `router.replace('/login?enrolled=1')`. Ветка `passkey_required` (повтор после
  потерянного ответа) идёт в тот же `done()`.

Итого: локальный выход и навигация не зависят от результата beacon; 401 на `/admin/logout`
проходит бесшумно. Правок нет.

### Запрещённые формулировки (п. 4): чистo

`grep -rnE "сосед|рядом|в тво[её]м районе" frontend-admin/src` — 15 совпадений, **все в комментариях
кода** (`//`, `/* … */`, docblock `*`): `router.ts:60,62`, `styles/base.css:130`, `MonthGrid.vue:66`,
`LiveItemsTab.vue:12`, `SeedItemsTab.vue:867`, `SeedDealsTab.vue:300`, `api/client.ts:58,61`,
`NeuroAuditPage.vue:14`, `PickupRequestsPage.vue:116`, `FeedbackPage.vue:22`, `SeedSessionPage.vue:82,85`,
`InviteAcceptPage.vue:21`. В пользовательских строках совпадений нет. В добавленных строках
tracked-диффа (`git diff HEAD -- frontend-admin/src`, строки `+`) — 0 совпадений. В новых
(untracked) файлах эпика единственное совпадение — docblock `InviteAcceptPage.vue:21`, не копия.
Замены 19 §F13 («рядом» → «под рукой» в `PasskeyEnrollPage`) на месте. Ничего не правил.

## 2. Команды и результаты (дословно, финальные строки)

Порядок — последовательный, как в задании.

| # | Команда | Результат |
|---|---|---|
| 1 | `cd backend && uv run pytest -q` (дефолтная тестовая БД) | **`1824 passed, 138 warnings in 252.88s (0:04:12)`** |
| 2 | `uv run ruff check app tests` | `All checks passed!` |
| 3 | `uv run mypy app` | `Success: no issues found in 199 source files` |
| 4 | `uv run alembic heads` | `c4d5e6f7a8b9 (head)` — одна голова |
| 5 | `cd frontend-admin && npm run build` (`vue-tsc --noEmit && vite build`) | `✓ built in 978ms`; `index-R5sE3zbC.js 114.61 kB │ gzip: 44.29 kB` |
| 6 | `cd frontend-landing && pnpm build` | `✓ built in 1.00s`; `index-B8sEjhIt.js 193.41 kB │ gzip: 71.42 kB` |

Число тестов совпадает с 18 (`1824 passed` там на изолированной базе) — на дефолтной базе то же.
Время дольше (252 с против 190 с) — прогон шёл на той же машине, что и всё остальное; падений нет.

Предупреждения pytest — те же 138, что в 18; из новых заметных: два `PytestWarning` в
`tests/test_money_tables.py:480,484` — синхронные тесты `TestCsv` помечены `@pytest.mark.asyncio`
через `pytestmark` модуля. Не ошибка, косметика; в этом проходе не трогал (см. «Не сделано»).

## 3. Состояние дерева

| Что | Значение |
|---|---|
| `git status --short \| grep -v '^??' \| wc -l` (изменённые tracked-файлы) | **51** |
| Новых (untracked) файлов под `backend/` | **26** (2 миграции, 3 роутера, 8 моделей, 3 схемы, 4 сервиса, 6 тестовых файлов) |
| Новых (untracked) файлов под `frontend-admin/` | **10 записей в `git status`, 30 файлов** (`components/money/` — 7, `components/ui/` — 13, плюс `api/admins.ts`, `api/money.ts`, `lib/money.ts`, `stores/money.ts`, 4 страницы, включая `InviteAcceptPage.vue` / `PasskeyEnrollPage.vue` / `AdminsPage.vue` / `MoneyPage.vue`) |

Прочее untracked вне эпика (не трогал): `marketing/ads/`, `tmp-analytics-redesign-preview/`,
`tmp-money-admin-preview/`, `tmp-wardrobe-a-preview/`, а также сама папка
`docs/research/admin-money-invites-2026-09-07/`.

## 4. Падения / открытые хвосты

Падений нет. Осталось из 18/19, что этот проход не закрывал (не в задании):

- `tests/test_money_tables.py::TestCsv` — два синхронных теста под модульным `asyncio`-маркером
  (`PytestWarning`). Одна строка: снять `pytestmark` с класса или сделать маркер точечным.
- 18: `tests/test_tryon.py` — `ruff format --check` хочет переформатировать чужие блоки (не из
  эпика); `ruff check` при этом зелёный.
- 18 B14: перецепка миграции D-137 (`a1f7c4e02b95` → `c4d5e6f7a8b9`) — за владельцем в его ветке;
  на `main` голова одна.
- 19 F15: после выката открыть админку и посмотреть консоль на CSP-блокировки (фото с S3, CSV).
- 19: dev-токен из `scratchpad/token.txt` отозван смоуком F1 — следующему агенту перевыпустить.

Перед выкатом бэка и админки — `./scripts/preflight.sh` руками владельца (HARD RULE #4): этот проход
гонял составляющие по отдельности, а не сам скрипт.
