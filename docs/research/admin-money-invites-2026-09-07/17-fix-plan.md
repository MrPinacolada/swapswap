# 17 · Фикс-план после пяти вердиктов (12–16)

Дата: 2026-09-07. Вердикты: QA APPROVE (12) · security approve 0C/0H (13) · бэк-ревью BLOCK по C-1 (14) ·
фронт-ревью CONCERNS (15) · прод-линия 2 HIGH (16). Оркестратор решил: закрываем всё, что ниже;
остальное — в «отложено» с причиной.

## BE-FIX (бэкенд)

| # | Источник | Что делать |
|---|---|---|
| B1 | 14 C-1 / 16 H-2 / 16 M-1 / 14 W-1 | Критерий «учётка CRM» везде = **префикс `admin:`**, не флаг `is_moderator`: `api/users.py` (обе 404-ветки → `is_admin_phone(target.phone)`), `services/analytics.py` (обе SQL-когорты → `u.phone NOT LIKE 'admin:%'`), `services/money.py` (`report`, `_active_30d`), `services/money_monthly.py` (`_excluded_users`). Тест «модератор с реальным телефоном и `public_hidden=False` виден в профиле и в отчёте», тест «`admin:*` — нет». `test_money_report::test_отдаёт_ставки_вместе_с_числами` вернуть к смыслу «владелец-модератор виден, admin:* нет». Причина: `ADMIN_USER_ID` на проде почти наверняка личный аккаунт владельца с вещами в ленте. |
| B2 | 13 M-1 / 14 N-7 | CSV-инъекция: в `money_tables._cell` строки, начинающиеся с `= + - @ \t \r`, префиксовать `'`. Тест. |
| B3 | 13 M-3 | Токен именной учётки (`is_admin_phone(user.phone)`) вне `/admin/*` → 403 `forbidden` в `get_current_user` (исключить `/ws`? — нет, тоже 403: оператор не пользователь). Не трогать супер-путь (у супера обычный телефон). Тест: `DELETE /users/me` токеном `admin:*` → 403, `/admin/me` → 200. Запись R-60 в `docs/TECHDEBT.md` (CRM-токен неотличим от токена приложения; правильное закрытие — `aud:"crm"`). |
| B4 | 14 W-2 / 13 L-1 | В `passkey_register_finish`: если учётка именная и это первый рабочий ключ — `bump_token_version` в той же транзакции. Тест: старый pwd-токен → 401 на `register/begin`. |
| B5 | 14 W-3 / 13 L-2 | `parse_month`: `1970 <= year <= 2100` иначе 422 `invalid_month`; `capital_rub le=10**10`; `runway_until=None` при `runway_months > 1200`. Тесты. |
| B6 | 14 W-5 | `NoCredits(user_id=…)` только из `spend()`, не из `_apply` (ADMIN_ADJUST не пишет «упёрлись»). Тест. |
| B7 | 14 W-6 | Autouse-фикстура в `tests/conftest.py`: `monkeypatch.setattr(quota_hits, "_factory", sm)`; локальную из `test_feature_usage_hooks.py` убрать. |
| B8 | 14 W-7 | `_record_usage` в `finally` цепочки `look_tryon`. |
| B9 | 14 W-8 | Прогноз ×N и «по фичам ×10» — на сырых значениях, округление только в `*Out`. Тест сверяет с формулой Excel на неокруглённом `vpa`. |
| B10 | 14 W-4 | `FeatureUsage(wardrobe_add)` при `bg_packshot=True` в воркере пэкшота; `FeatureUsage(tryon_feed)` рядом с созданием `TryOnResult`; сетка после `USAGE_SINCE` — по журналу, до — по таблицам с `note`. Тесты. |
| B11 | 14 N-1, N-2, N-5, N-6 | `is_pending` по МСК (`msk_today`); «впустую» — судить по UTC-суткам как `daily_on`; `dummy_hash` прогреть в lifespan (или `to_thread`); partial unique index `(feature, ref_id) WHERE feature='daily_look_revealed'` **прямо в миграции `a2b3c4d5e6f7`** (она ещё не выкачена) + `ON CONFLICT DO NOTHING`. |
| B12 | 13 L-3, L-7 | `label` без телефона/почты (422); `preview_invite` по `func.now()`. |
| B13 | 14 N-10 | Усилить тесты: `top_feature` при всех нулях = первая фича с rub=0; убрать `assert sid > 0`; тайминговые пороги ослабить до не-флапающих (или пометить `@pytest.mark.slow` с запасом ×4); тест C51; тест пути `_enforce_day_bucket` → строка для `wardrobe_add` и `tryon_look_day`. |
| B14 | 16 H-1 | В `scripts/preflight.sh --backend` добавить проверку `alembic heads` = 1 (строкой после ruff/mypy). Миграцию D-137 перецепляет владелец в своей ветке — только заметка в DECISIONS. |

Прогон: только на `TEST_DATABASE_URL=…/swap_test_money REDIS_URL=redis://localhost:6379/2`; в конце —
полный `uv run pytest -q` на этой же изолированной базе (единственный полный прогон, FE-FIX pytest не
запускает); `ruff check`, `ruff format --check` по своим файлам, `mypy app`.

## FE-FIX (frontend-admin)

| # | Источник | Что делать |
|---|---|---|
| F1 | 15 H1 | `/invite` при живой сессии: блок «Ты уже в панели как {display_name}. Выйди или открой ссылку в приватном окне» + кнопка «Выйти и продолжить»; форму не рендерить, пока сессия жива. |
| F2 | 15 H2 | `useBlock`: `seq`-счётчик, устаревшие резолвы игнорируются. |
| F3 | 15 H3 | `MonthGrid`: для `YYYY-MM` печатать «нет данных до сентября ’26» (без дня); день — только при полной дате. |
| F4 | 15 H4 | `AdminsPage` на `useBlock` + `AsyncBlock` (skeleton `table`) для обеих таблиц. |
| F5 | 15 H5 | Тач-таргеты ≥44px на ≤720 (`.ib`, `.quick`, инлайн-ввод «передано», «Показать»); `.btn.small` ≥40. |
| F6 | 15 M1 | Гард/`isBare` по `to.name` (именованные маршруты) или нормализация trailing slash. |
| F7 | 15 M2 | `history.replaceState({ ...history.state, current: '/invite' }, '', '/invite')`; комментарий «`router.replace`, не push». |
| F8 | 15 M3 / 16 M-3 | Бейдж сайдбара → `GET /admin/money/hours` → `totals.pending_rows`; `SummaryTab` присваивает `moneyBadge.pendingHours` напрямую; при ошибке `loaded` не выставлять. |
| F9 | 15 M4, M5 | Одна грамматика месяцев в `lib/format.ts` (именительный для заголовков, родительный для дат), `lib/money.ts` — только реэкспорт; ` ₽` (U+00A0) в `rub()` и в `plural()`. |
| F10 | 15 M6 | После первого ответа брать `last_completed_month`/`current_month`/`months` с бэка; локальные хелперы — только стартовое значение. |
| F11 | 15 M7, M8 | `PasskeyEnrollPage`: `watch(isAuthed)` → `/login`; `passkey_required` при повторе = «ключ уже есть» → `/login?enrolled=1`. `client.ts`: глобальный обработчик 403 `passkey_enrollment_required` → `mustEnroll=true` + `/enroll-passkey`. |
| F12 | 15 M9 | Плашка stale-данных в `AsyncBlock` с контекстом (пропс `staleLabel`, Summary передаёт «за август»). |
| F13 | 15 L1, L2, L3, L4, L5 | Остатки hex → токены; размеры на шкалу `--t-*` (без фанатизма: заменить явные 12.5/13.5/14/16/18/22/26 на ближайшие токены); **гендерно-нейтральная копия** на `/invite`, `/enroll-passkey`, `/login` (юр-текст: «мне известно, что…»; `consent_version` на бэке остаётся `v1` — текст не менял смысла, но BE-FIX пусть поднимет до `v2`, если формулировка согласия поменялась); «рядом» → «под рукой»/«в одной строке»; длинное тире в текстовой копии → `:`/`,`/`·` (в значениях DASH оставить). |
| F14 | 15 L6, L7, L9, L10, L11, L12 | `aria-labelledby` у dialog; `aria-pressed` на переключателях; `money:summary_month` не хранить бессрочно (сбрасывать, если сохранённый месяц = текущий на момент открытия... проще: не персистить выбор текущего месяца); `try/catch` вокруг localStorage в `FeaturesTab`; срезать `^\w+: Value error, ` в 422; `busy`-гард на `remove()`; не мутировать `pending.value` на месте; `step` у часов `0.01`; `inputmode="text"` на логине. |
| F15 | 13 M-2 | `frontend-admin/nginx.conf`: `X-Frame-Options DENY`, `X-Content-Type-Options nosniff`, `Referrer-Policy no-referrer`, CSP: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: https:; connect-src 'self' https:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'` — проверить по `index.html`/`main.ts`, откуда грузятся шрифты, и подправить. Флаг владельцу в чек-листе: проверить админку после выката на предмет CSP-блокировок в консоли. |

Прогон: `npm run build` в `frontend-admin`; pytest не запускать; git не трогать.

## Отложено (с причиной)

- 16 M-2 (`COST_INFRA_MONTHLY_RUB` мёртв после сида) — по дизайну 07; в чек-лист владельцу.
- 16 M-4 / 13 L-5 (INSERT на каждый 429) — на альфе ок; отметка в TECHDEBT.
- 13 L-4 / R-42 (перевод `/admin/logs/dump` и др. на супер-only) — решение владельца, в DECISIONS как открытый вопрос.
- 12 F-2 / `USAGE_SINCE` — владелец правит в день выката.
- 12 F-5 (нет тест-раннера во фронте) — отдельная задача.
- 15 L8, L11 (PATCH полным телом), L13 — косметика/осознанно.
