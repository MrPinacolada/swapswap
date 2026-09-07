# 08 · Отчёт BE-A — бэкенд «Деньги» (часть A)

Дата: 2026-09-07. Ветка `main` (рабочее дерево, без коммитов). Источник правды — `07-decisions.md`
«Часть A» + `06-tech-plan.md` §1–2 + `02-ba-gate.md`; формулы сверены с дампом
`swap_dengi_dump.txt` (все пять листов). Новая логика помечена в коде `D-138 (draft)`.

## Что построено

**Модели** (`backend/app/models/`, зарегистрированы в `models/__init__.py` append-блоком за
`# isort: split`): `acquisition_spend.py`, `fixed_cost.py`, `founder_hours_log.py`,
`money_setting.py`, `feature_usage.py`, `feature_quota_hit.py`. Колонки `looks.revealed_at` нет
(07). Счётчики `users_came / reached_feed / items_brought / items_brought / items_listed /
handed_14d` — NULLABLE (BA 02 §0: пустое поле ≠ 0); `money_rub`, `amount_rub`, `hours` (часы) —
NOT NULL.

**Миграция** `alembic/versions/a2b3c4d5e6f7_money_tables.py` (down `c7e4a91b60d3`): 6 таблиц,
индексы, сид `fixed_costs` («Timeweb: сервер, S3, трафик» monthly 2200; «VDS в Казахстане» monthly
600), русский докстринг, `downgrade` в обратном порядке. Прогнана на dev-БД (см. «Отклонения»).
`alembic heads` → одна голова (`c4d5e6f7a8b9` BE-B, цепочка линейная через `a2b3c4d5e6f7`).

**Сервисы**
- `services/money_tables.py` — CRUD ×3, `acquisition_totals`, `by_channel` (4 строки в
  фиксированном порядке VK → Telegram → Другая → Офлайн), `ads_totals` (реклама без офлайна),
  `monthly_equiv_rub` (`yearly` → `round(amount/12)` half-up), `fixed_costs_monthly_total` →
  `None` при пустой таблице, `hours_totals`, `hours_by_month`, `hours_per_handed_last_month`
  (последний месяц с «передано > 0», дословно Excel C51), `fill_after = worked_on + 14`,
  `is_pending`, `csv_bytes` (UTF-8 BOM, `;`, CRLF), три CSV-сборщика. Округление: деньги —
  целые ₽ half-up (`rub`, `div_rub`), часы/на активного — 2 знака (`div2`), проценты — 1 знак
  (`pct`); деление на ноль → `None` везде.
- `services/money_monthly.py` — `USAGE_SINCE = 2026-09-08`, `WARDROBE_SINCE = 2026-09-07`,
  календарные месяцы Europe/Moscow (`month_bounds_utc`, `months_window`, `last_completed_month`),
  `_active_in_month(start, end)` (union Item/TryOnResult/Look/WardrobeItem, без `is_seed` по
  умолчанию, без `is_moderator` всегда), источники по фичам (`item_upload` — по `attempts[].at`,
  `text_only` не считается, без `at` — по `items.created_at`, рубли — оценка по кадрам;
  `wardrobe_add` — `bg_packshot`; `detect` — `analytics_events.vision_detect`; `tryon_feed` —
  `tryon_results`; `tryon_look` — до `USAGE_SINCE` по `looks`, после — `feature_usage`;
  `daily_look` — `feature_usage`; `login_code` — `analytics_events.sms_sent`), «упёрлись» —
  `count(DISTINCT user_id)` по `feature_quota_hits` (для `tryon_look` — сумма
  `tryon_look_day + tryon_look_credits`, для `login_code` — прочерк), «впустую» — `daily_look`
  за прошедший MSK-день без `daily_look_revealed` на тот же `ref_id`. `features_grid()` и
  `summary()` — все блоки Сводки + `explain` (формула словами под каждой цифрой).
- `services/quota_hits.py` — `record(session, …)` и `record_detached(user_id, feature)`
  (`INSERT … ON CONFLICT DO NOTHING`, `hit_on` = MSK-дата, своя сессия, сбой — в лог).

**Роутеры** (оба `prefix=/admin/money`, `ModeratorUser`), схемы `schemas/admin_money.py`,
`schemas/admin_money_report.py`:

```
GET    /admin/money/acquisition?from=&to=       → {rows, totals, by_channel}
POST   /admin/money/acquisition                 → 201 AcquisitionRowOut
PATCH  /admin/money/acquisition/{id}            → AcquisitionRowOut (null у счётчика = стереть)
DELETE /admin/money/acquisition/{id}            → 204
GET    /admin/money/acquisition/export.csv      → text/csv; attachment
GET/POST /admin/money/fixed-costs, PATCH/DELETE /{id}, GET export.csv
       → {rows[.monthly_rub], monthly_total_rub, empty}
GET/POST /admin/money/hours, PATCH/DELETE /{id}, GET export.csv
       → {rows[.fill_after, .pending, .hours_per_handed], totals[.pending_rows], by_month}
GET    /admin/money/settings   → {capital_rub | null}
PUT    /admin/money/settings   {capital_rub: int>0 | null}
GET    /admin/money/features?months=12&seed=false  → месяцы, per-feature calls/rub/per_active/
       share/quota_hits_users/no_data_before/note, totals, active_users, daily_look_waste, rates
GET    /admin/money/summary?month=YYYY-MM&seed=false → month/partial/last_completed_month,
       acquisition, month_now, top_feature, forecast[×2/5/10/50], forecast_features_x10,
       runway, hours, explain; 422 month_in_future / invalid_month
```

**`money.report()`**: `rates(s, fx, *, infra_monthly_rub=None)` и `report(…,
infra_monthly_rub=None)`; роутер `/admin/analytics/money` передаёт
`money_tables.fixed_costs_monthly_total(session)` (пусто → прежний `cost_infra_monthly_rub`).
`report()` и `_active_30d()` исключают `User.is_moderator` всегда (R-58). `_detect_call_rub()`
вынесен из `features()`. `services/analytics.py`: обе SQL-когорты получили
`AND u.is_moderator = false`.

**Инструментовка**
- `api/vision.py`: после квоты и до провайдера — `analytics.emit("vision_detect")` (без
  session_id) + `FeatureUsage(vision_detect)`, `commit` в `try/except` с `rollback` — сбой БД
  распознавание не роняет.
- Протокол `QuotaHit(AppError)` в `core/errors.py` (`feature`, `user_id`); обработчик `_app_error`
  вешает `BackgroundTask(quota_hits.record_detached)` на любой `QuotaHit` с `user_id`.
  В `ratelimit.py` `UploadQuotaExceeded(item_upload)`, `VisionDetectQuotaExceeded(detect)`,
  `WardrobeUploadQuotaExceeded(wardrobe_add)`, `LookTryOnQuotaExceeded(tryon_look_day)`,
  `DailyLookRenderQuotaExceeded(daily_look)` — наследники; `_enforce_day_bucket(…, user_id=)`
  проставляет человека. `billing_service.NoCredits(wallet, *, user_id=None)` → `tryon_feed` /
  `tryon_look_credits`; `user_id` передан в `api/tryon.py`, `api/wardrobe.py` и в `_apply()`.
- Проглоченный `DailyLookRenderQuotaExceeded` в `_enqueue_renders` → `quota_hits.record_detached`.
- `workers/look_tryon.py`: параметр `kind` (`tryon_look` | `daily_look`; `run_daily_look_render`
  передаёт `daily_look`), счётчик `calls_made` (инкремент перед каждым `provider.run`, т.е. упавший
  у провайдера шаг считается, шаг без вещи — нет), `_record_usage()` своей транзакцией до
  ветвления по исходу — пишет и при `stale`, и при провале; сбой журнала цепочку не роняет.
- `POST /wardrobe/daily/revealed`: помимо `users.daily_look_revealed_on` — `FeatureUsage(
  daily_look_revealed, calls=0, ref_id=look.id)` на каждый образ дня с `daily_on = сегодня`,
  идемпотентно (второй вызов не находит образов без отметки).

## Отклонения от плана

1. **Dev-БД была застампована ревизией `a1f7c4e02b95`, которой в `main` нет** — это миграция
   D-137 с ветки `wardrobe-home-a` (колонки `reviewed_at/review_decision/published_item_id` в
   `wardrobe_items` в dev-БД уже есть). `alembic upgrade`/`stamp` с такого состояния падают
   («Can't locate revision»). Сделано: `UPDATE alembic_version SET version_num='c7e4a91b60d3'`
   (схема этой ревизии в БД действительно есть), затем `upgrade head`. Лишние колонки D-137 в
   dev-БД не тронуты. **Владельцу**: при мерже D-137 его миграцию надо перецепить (down на текущую
   голову) и dev-БД либо застамповать, либо сделать `add_column … IF NOT EXISTS`, иначе
   `add_column` упадёт на уже существующих колонках.
2. **`hours` — `Numeric(6,2)`, а не `Numeric(6,1)`** из тех-плана: BA требует шаг 0.25 ч, один
   знак округлял бы 0.25 → 0.3 (поймано тестом). Схемы — `decimal_places=2`.
3. **Счётчики строк — NULLABLE**, а не `default 0` (BA 02 §0: форма обязана отличать «не
   заполнено» от «ноль»); в суммах NULL идёт как 0, на экране — прочерк.
4. **Денежные производные — целые ₽ (half-up)**, как требует BA 02 §0, а не `333.33` из примера
   тех-плана. Часы на вещь и ₽ на активного — 2 знака; проценты — 1 знак.
5. **«Упёрлись» для проглоченного капа образа дня пишется detached-сессией**, а не сессией
   запроса: в ней на этом месте лежит несохранённый слейт, коммит посреди выдачи — не место для
   учёта. Строка появляется в том же запросе (`BackgroundTask` в `httpx.ASGITransport`
   дожидается), тест AC-12 зелёный.
6. **`spent_to_date_rub` / `left_rub` / `burn_rub` в `runway` не сделаны**: 07 велел брать простую
   формулу Excel (`capital / total_rub`), а `spent_to_date` требует прогонять `money.report()`
   целиком внутри сводки — не «дёшево». Блок `runway` = `{capital_rub, monthly_total_rub,
   runway_months, runway_until}`.
7. **`services/quota_hits.py`** — новый файл сверх списка 07 (06 §2 его предусматривал).
8. **`test_money_report.py::test_отдаёт_ставки_вместе_с_числами`** изменён: раньше он
   утверждал, что модератор ЕСТЬ в строках отчёта — это прямо противоречит R-58. Теперь
   проверяет обычного пользователя и отсутствие модератора; добавлены тесты на `fixed_costs` →
   `infra_monthly_rub` и `infra_monthly_rub=2500`.
9. **Активные за месяц в «Сводке» = `_active_in_month` (календарь MSK)**, а не `_active_30d`;
   в Excel C4 подписан «за 30 дней» — это и есть правка BA №2.
10. Формула `top_feature` при всех нулях отдаёт первую фичу с `rub=0` (ties → первая, Excel
    INDEX/MATCH); при отсутствии данных за месяц (все `null`) — `null`.

## Прогон

Изолированно: `TEST_DATABASE_URL=…/swap_test_money REDIS_URL=redis://localhost:6379/2`.

- `tests/test_money_tables.py tests/test_money_monthly.py tests/test_feature_usage_hooks.py
  tests/test_money_report.py` → **`90 passed, 10 warnings in 7.46s`**
- Соседи (`test_vision_detect`, `test_look_tryon`, `test_wardrobe_daily`, `test_tryon`,
  `test_billing`, `test_tryon_compensation`) → **`146 passed, 1 warning in 16.09s`**
- Случайно (пустая переменная списка файлов) на той же изолированной базе прошёл весь набор:
  **`1795 passed, 133 warnings in 194.82s`** — чужие базы/Valkey не затронуты.
- `uv run ruff check app tests` → All checks passed; `ruff format --check` на моих 31 файле —
  чисто (45 «would reformat» в репозитории — чужие, не трогал); `uv run mypy app` → Success,
  199 файлов.
- `alembic heads` → `c4d5e6f7a8b9 (head)` — одна голова; dev-БД на ней, сид `fixed_costs` — 2 строки.

## Открытые вопросы

1. Перецепка миграции D-137 (`a1f7c4e02b95`) и состояние dev-БД — см. «Отклонения» п.1.
2. `login_code` в сетке «Упёрлись» — прочерк по построению (квота по номеру до входа); в
   `explain["null"]` это объяснено, отдельной подписи на строке нет — фронту (FE-M) стоит
   вывести `note`/`no_data_before`.
3. `tryon_feed` как «точное число» — допущение BA №6 (fashn может биллить при упавшей заливке в
   S3) унаследовано как есть; в `note` фичи не помечено.
4. Прод-выкат: `USAGE_SINCE = 2026-09-08` зашит константой; если выкат сдвинется, месяцы до
   реального включения покажут `0` вместо прочерка только внутри сентября — терпимо, но константу
   лучше поправить в день выката.
5. `frontend-admin/src/types.ts` — зеркало контрактов не моё (FE-M); имена полей — в
   `schemas/admin_money.py` и `schemas/admin_money_report.py`.
