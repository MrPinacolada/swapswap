# 06 · Технический план: «Деньги» + инвайты админов + контракт для редизайна

Дата 2026-09-07. Источники: `00-brief.md`, код на `main` (проверено построчно). Гейты HARD RULE #1 (PM/BA/security/legal) и `impeccable` (HARD RULE #3) — до старта кода, вне этого документа.

## 0. Факты из кода, которые меняют бриф

1. **Alembic.** Заявленного tip `a1f7c4e02b95` в репозитории **нет** (ни в одном файле). Граф ревизий имеет **ровно одну голову — `c7e4a91b60d3`** (`c7e4a91b60d3_cost_accounting_d136.py`, down `b6d1f3a28c47`). `d44a7031cabc_atomic_categories.py` — **не сирота**: цепочка `1f090486fa45 → d44a7031cabc → c1d2e3f4a5b6 (public_profile_optout) → …`. Все новые миграции — от `c7e4a91b60d3`, линейно, с заранее назначенными id (см. §1.3), чтобы три WP писали их параллельно без merge-ревизии.
2. **Строки образов дня живут 14 дней.** `services/daily_look_service.py:133-141` физически удаляет `looks` с `daily_on < today − LOOKBACK_DAYS(14)`. Значит `looks.revealed_at` из брифа сам по себе даёт историю «впустую» на две недели, а сетка «образ дня × месяц» по `looks` невозможна старше 14 дней. Нужен **append-only журнал `feature_usage`** (§1.1), который пишет воркер в момент рендера; `looks.revealed_at` оставляем как дешёвый флаг для UI/CRM, но источник цифр — журнал.
3. **`moderation_meta.usage` копится по вещи кумулятивно** (`moderation_service.py:1080-1085`), по месяцам его не разложить. Сетка «Вещь в ленту» считает вызовы по `attempts[].at` (там есть `at` у обоих типов проходов, `moderation_service.py:912-920, 1065-1073`), а рубли — по оценке `_neuro_pass_rub(len(photos))`. На странице подпись «оценка по кадрам», как у D-136.
4. **Ручная примерка образа** (`looks.daily_on IS NULL`): `tryon_result_key` перезаписывается каждым прогоном (`workers/look_tryon.py:404-411`), даты прогона нет. История — по `looks.created_at` (приближение), дальше — из `feature_usage`.
5. **Excel `swap_dengi.xlsx` и PDF в репозитории отсутствуют.** Формулы Сводки ниже реконструированы по описанию листов в брифе; перед реализацией **сверить с xlsx** (WP2, первая задача). Шесть значений enum «что делали» для листа «Часы» в репо тоже нет — в API это `Literal[...]`, а в БД `String(32)`, чтобы список правился без миграции.
6. **`analytics_events` без `session_id` вечны** (`workers/retention.py:391-402`), с `session_id` — 12 месяцев. `sms_sent` эмитится без session_id (`api/auth.py:79`) — годится как источник «Код входа» помесячно. Новое событие `vision_detect` тоже эмитить **без** `session_id`.
7. **`count_keys` считает только включённые ключи** (`passkey_service.py:57-71`) — правило «есть ключ → пароль не даёт сессии» для приглашённых на него и опирается.
8. **`get_moderator` не получает `Request`** (`api/deps.py:207-228`) — для allowlist путей при обязательном passkey его нужно добавить в сигнатуру.
9. Квоты через `_enforce_day_bucket` (`ratelimit.py:464-475`) не имеют доступа к БД, а `DailyLookRenderQuotaExceeded` **проглатывается** в `api/wardrobe.py:601-618`. Отсюда две точки записи «упёрлись» (§2.5).
10. Frontend-admin: линтера нет, `preflight --admin` гоняет только `vue-tsc + vite build` (`scripts/preflight.sh:155`). SPA-фолбэк nginx уже покрывает `/invite/<token>` (`frontend-admin/nginx.conf`, `try_files … /index.html`).

## 1. WP1 — backend «Деньги»: данные

### 1.1 Модели (новые файлы `backend/app/models/`)

Все с `IdCreatedMixin`, timestamptz UTC; денежные поля — `Integer` (рубли), часы — `Numeric(6,1)`.

| файл | таблица | колонки |
|---|---|---|
| `acquisition_spend.py` | `acquisition_spend` | `spent_on Date NOT NULL idx`, `channel String(24) NOT NULL` (`vk_ads`/`telegram_seeding`/`other_ads`/`offline_event`), `title String(120)`, `money_rub Integer NOT NULL default 0`, `hours Numeric(6,1) default 0`, `users_came Integer default 0`, `reached_feed Integer default 0`, `items_brought Integer default 0`, `comment Text NULL`, `created_by BigInteger FK users SET NULL`, `updated_at` |
| `fixed_cost.py` | `fixed_costs` | `title String(120)`, `period String(8)` (`monthly`/`yearly`), `amount_rub Integer NOT NULL`, `comment Text NULL`, `updated_at` |
| `founder_hours_log.py` | `founder_hours_log` | `worked_on Date NOT NULL idx`, `activity String(32) NOT NULL`, `hours Numeric(6,1) NOT NULL`, `items_brought Integer default 0`, `items_listed Integer default 0`, `handed_14d Integer NULL` (NULL = ещё не заполнено), `comment Text NULL`, `created_by`, `updated_at` |
| `money_setting.py` | `money_settings` | `key String(32) PK`, `value_int BigInteger`, `updated_at` (единственный ключ сейчас: `capital_rub` — «готовы вложить всего») |
| `feature_quota_hit.py` | `feature_quota_hits` | PK `(user_id BigInteger FK users CASCADE, feature String(32), hit_on Date)`; индекс `(feature, hit_on)` |
| `feature_usage.py` | `feature_usage` | `feature String(32) NOT NULL`, `user_id BigInteger FK users SET NULL NULL`, `calls Integer NOT NULL default 1`, `ref_id BigInteger NULL`, индекс `(feature, created_at)`; значения `feature`: `vision_detect`, `tryon_look`, `daily_look`, `daily_look_revealed` (calls=0, ref_id=look_id) |
| `look.py` (правка) | `looks.revealed_at DateTime(tz) NULL` | флаг для UI/CRM; **не** источник помесячных цифр (§0.2) |

`models/__init__.py`: WP1 добавляет 6 импортов + `__all__`. WP3 добавит свои две строки в тот же файл — единственное пересечение, append-only, разные строки.

### 1.2 Сервис и роутер

- `backend/app/services/money_tables.py` — CRUD + агрегаты: `fixed_costs_monthly_total(session) -> float` (`monthly → amount`, `yearly → amount/12`, если строк нет — `None`, роутер/`money.report()` тогда берут `settings.cost_infra_monthly_rub` — так существующие тесты `test_money_report.py` остаются зелёными без сидов); `acquisition_totals(rows)`, `by_channel(rows)`, `hours_by_month(rows)`; `csv_bytes(headers, rows)` — UTF-8 **с BOM**, разделитель `;`, CRLF (русский Excel открывает без «импорта»).
- `backend/app/api/admin_money.py` — `router = APIRouter(prefix="/admin/money", tags=["admin-money"])`, все ручки за `ModeratorUser`; включить в `app/main.py` рядом с `admin_analytics_api.router` (одна строка).
- `backend/app/schemas/admin_money.py` — Pydantic-контракты ниже.
- Аудит CRUD **не** пишем (бриф: «не деньги пользователей, необратимости нет»); `created_by` в строке достаточно. Если security-гейт потребует — добавить `MONEY_ROW_DELETED` в enum одной строкой (WP3 всё равно правит enum).

### 1.3 Миграция

`backend/alembic/versions/a2b3c4d5e6f7_money_tables.py`, `revision="a2b3c4d5e6f7"`, `down_revision="c7e4a91b60d3"`. Создаёт 6 таблиц, добавляет `looks.revealed_at`, **сидит `fixed_costs`** двумя строками из D-136: `('Timeweb: сервер, S3, трафик','monthly',2200)`, `('VDS в Казахстане','monthly',600)` — сумма 2800 = текущий `cost_infra_monthly_rub`, цифра в дашборде не прыгает. `downgrade` — обратный порядок. Резерв id для параллельных WP: WP2 — `b3c4d5e6f7a8` (down `a2b3c4d5e6f7`), WP3 — `c4d5e6f7a8b9` (down `b3c4d5e6f7a8`). Если WP2 миграции не понадобится (все его таблицы в WP1) — WP3 ставит down `a2b3c4d5e6f7`; договорённость фиксируется в PR-описании.

### 1.4 Контракт эндпоинтов WP1

```
GET    /admin/money/acquisition?from=2026-01-01&to=2026-12-31
POST   /admin/money/acquisition            → 201 AcquisitionRowOut
PATCH  /admin/money/acquisition/{id}       → AcquisitionRowOut
DELETE /admin/money/acquisition/{id}       → 204
GET    /admin/money/acquisition/export.csv → text/csv; charset=utf-8 (attachment)
— то же для /fixed-costs и /hours (PATCH/DELETE/export.csv)
GET    /admin/money/settings   → {"capital_rub": 300000 | null}
PUT    /admin/money/settings   body {"capital_rub": 300000}  → то же
```

Пример `GET /admin/money/acquisition`:
```json
{
  "rows": [
    {"id": 1, "spent_on": "2026-08-30", "channel": "offline_event", "title": "Расхламление в Хамовниках",
     "money_rub": 4000, "hours": 6.0, "users_came": 12, "reached_feed": 7, "items_brought": 40,
     "comment": null, "rub_per_user": 333.33, "rub_per_item": 100.0, "created_at": "…", "updated_at": "…"}
  ],
  "totals": {"money_rub": 4000, "hours": 6.0, "users_came": 12, "reached_feed": 7, "items_brought": 40,
             "rub_per_user": 333.33, "rub_per_item": 100.0},
  "by_channel": [{"channel": "offline_event", "money_rub": 4000, "users_came": 12, "items_brought": 40,
                  "rub_per_user": 333.33, "rub_per_item": 100.0}]
}
```
`GET /admin/money/fixed-costs`:
```json
{"rows": [{"id": 1, "title": "Timeweb: сервер, S3, трафик", "period": "monthly", "amount_rub": 2200,
           "monthly_rub": 2200.0, "comment": null}],
 "monthly_total_rub": 2800.0}
```
`GET /admin/money/hours`:
```json
{"rows": [{"id": 3, "worked_on": "2026-08-30", "activity": "pickup_trip", "hours": 6.0, "items_brought": 40,
           "items_listed": 35, "handed_14d": null, "fill_after": "2026-09-13", "hours_per_handed": null,
           "comment": null}],
 "totals": {"hours": 6.0, "items_brought": 40, "items_listed": 35, "handed_14d": 0,
            "hours_per_handed": null, "hours_per_listed": 0.17, "handed_share_pct": 0.0},
 "by_month": [{"month": "2026-08", "hours": 6.0, "items_listed": 35, "handed_14d": 0,
               "hours_per_handed": null, "hours_per_listed": 0.17}]}
```
Валидация (Pydantic): `money_rub ≥ 0`, `hours 0..24·31`, даты не в будущем более чем на 1 день, `channel`/`period`/`activity` — `Literal`. Деление на ноль → `null`, не `0`.

## 2. WP2 — backend «Деньги»: вычисления и инструментовка

Файлы: **новые** `services/money_monthly.py`, `services/quota_hits.py`, `api/admin_money_report.py` (тот же префикс `/admin/money`, второй роутер — FastAPI это допускает; одна строка в `main.py`), `schemas/admin_money_report.py`; **правки** `services/money.py`, `api/admin_analytics.py` (1 строка вызова), `core/ratelimit.py`, `core/errors.py`, `services/billing_service.py`, `api/vision.py`, `api/wardrobe.py`, `api/tryon.py`, `workers/look_tryon.py`. Зависит от моделей WP1 (§1.1) — WP1 обязан закоммитить **модели + миграцию первыми**, до CRUD; WP2 до этого делает сетку по существующим таблицам и правку `money.py`.

### 2.1 Месячный бакет

Общее: `m = date_trunc('month', timezone('Europe/Moscow', <ts>))` (в ORM: `func.date_trunc("month", func.timezone("Europe/Moscow", col))`, паттерн `_msk_day` из `admin_analytics.py:68`). Окно — последние `months` (по умолчанию 12) календарных месяцев MSK, включая текущий (помечен `partial: true`). Посевные исключаются джойном на `users.is_seed = false` (`_not_seed_actor`, `admin_analytics.py:101`), `seed=true` — включает.

### 2.2 Вызовы по фичам (ключи = `money.features()`)

| key | источник (история) | SQL/ORM | с какой даты «есть данные» |
|---|---|---|---|
| `item_upload` | `items.moderation_meta->'attempts'` | `select(m((a.c.value['at']).astext.cast(TIMESTAMPTZ)), func.count()).select_from(Item).join(users…).join(a := func.jsonb_array_elements(Item.moderation_meta['attempts']).table_valued('value'), true()).where(a.c.value['pass'].astext.is_distinct_from('text_only'), a.c.value.has_key('at')).group_by(1)`; SQL: `FROM items i JOIN users u ON u.id=i.owner_id AND NOT u.is_seed, jsonb_array_elements(i.moderation_meta->'attempts') a WHERE a->>'pass' IS DISTINCT FROM 'text_only' AND a ? 'at'` | всё время; строки без `at` — фолбэк на `items.created_at` (отдельный запрос `WHERE NOT (moderation_meta->'attempts' @> '[{"at":""}]')` не нужен: считаем `attempts` без `at` через второй `jsonb_array_elements` с `NOT (a ? 'at')` и бакетом по `i.created_at`) |
| | рубли | `count × _neuro_pass_rub(len(i.photos))` — считаем в Python по строкам (`_MAX_ROWS`, как `report()`), подпись «оценка» | |
| `wardrobe_add` | `wardrobe_items` | `WHERE bg_packshot IS TRUE`, бакет `created_at` | с 2026-09-07 (до — `NULL`, «нет данных с…») |
| `detect` | `analytics_events` | `WHERE lower(event_type)='vision_detect'`, бакет `created_at` | с деплоя WP2 |
| `tryon_feed` | `tryon_results` | `count(*)`, бакет `created_at` | всё время |
| `tryon_look` | до `USAGE_SINCE`: `looks` (`daily_on IS NULL`, `tryon_result_key IS NOT NULL`) → `count(look_items)` + 1 за каждый `tryon_failed_slot IS NOT NULL AND tryon_result_key IS NULL`, бакет `looks.created_at`; после — `feature_usage.feature='tryon_look'` → `sum(calls)` | всё время (приближённо) / точно с деплоя |
| `daily_look` | `feature_usage.feature='daily_look'` → `sum(calls)` | с деплоя (история в `looks` живёт 14 дней — §0.2) |
| `login_code` | `analytics_events` `lower(event_type)='sms_sent'`, `count(*)` | всё время |

Рубли: `calls × unit` где `unit` = `rates.fashn_call_rub` для fashn-фич (для `tryon_look`/`daily_look` — за **вызов**, а не за цепочку: `calls` уже шаги), `rates.sms_rub`, `det` из `features()` (вынести расчёт `det` в функцию `_detect_call_rub(s, fx)`, сейчас он инлайн в `features()` `money.py:240-244`). Константа `USAGE_SINCE = date(2026, 9, 8)` в `money_monthly.py` (или `Settings.money_usage_since`, если хочется env) — месяцы до неё для `detect`/`daily_look` отдают `null`, а не 0.

### 2.3 Активные за месяц, «впустую», «упёрлись»

- **Активные**: `_active_in_month(session, start, end, include_seed)` — тот же union, что `_active_30d` (`money.py:612-628`), но с `created_at >= start AND < end` (границы — MSK-полночь, переведённая в UTC).
- **Впустую**: `feature_usage f WHERE f.feature='daily_look' AND f.created_at < <today MSK 00:00> AND NOT EXISTS (SELECT 1 FROM feature_usage r WHERE r.feature='daily_look_revealed' AND r.ref_id=f.ref_id)`, бакет `f.created_at`; `lost_rub = sum(calls) × fashn_call_rub`.
- **Упёрлись**: `SELECT feature, m(hit_on), count(DISTINCT user_id) FROM feature_quota_hits GROUP BY 1,2`. Маппинг `feature` в ключи фич: `item_upload`, `wardrobe_add`, `detect`, `tryon_feed` (lifetime, из `NoCredits(TRYON)`), `tryon_look` (429 дневной **и** 402 lifetime `NoCredits(LOOK)` — два разных `feature`: `tryon_look_day`, `tryon_look_credits`; в сетке показываем сумму и раскладку), `daily_look`, `login_code` (из `sms_service` дневной кап по номеру — user_id там нет, **не пишем**, в сетке прочерк с подписью).

### 2.4 Сводка — формулы (реконструкция, сверить с xlsx)

`GET /admin/money/summary?month=2026-08&seed=false` (по умолчанию — последний **полный** месяц; `current=true` — текущий с run-rate `spend_mtd / days_elapsed × days_in_month`).

- **Привлечение** (все строки `acquisition_spend`): `acq_total_rub = Σ money_rub`, `acq_hours`, `users_came`, `reached_feed`, `items_brought`; `rub_per_user = acq_total_rub / users_came`, `rub_per_item = acq_total_rub / items_brought`, `feed_share_pct = reached_feed / users_came × 100`; `by_channel`.
- **В месяц сейчас**: `fixed_rub = fixed_costs_monthly_total`, `variable_rub = Σ feature_rub[month]`, `total_rub = fixed + variable`, `active = active_in_month`, `per_active_rub = total / active`, `variable_per_active_rub = variable / active`, `acq_month_rub` (строки за месяц).
- **Самая дорогая фича**: `argmax feature_rub[month]` → `{key, title, rub, share_pct = rub / variable × 100, calls}`.
- **Прогноз ×k**, `k ∈ {2,5,10,50}`: `active_k = active × k`, `variable_k = variable_per_active × active_k`, `fixed_k = fixed` (постоянные не масштабируются — ровно тезис D-136; подпись «сервер при ×50 придётся расширить»), `total_k = fixed + variable_k`, `per_active_k = total_k / active_k`.
- **Прогноз по фичам ×10**: для каждой фичи `{calls×10, rub×10, share_pct}`.
- **Срок жизни**: `capital_rub` (money_settings), `spent_to_date_rub = acq_total_rub + Σ_{месяцы с первой строки данных} fixed_rub + money.report().net_total_rub` (переменные за всё время минус выручка — берём из существующего отчёта, чтобы одна цифра не считалась двумя способами), `left_rub = capital − spent_to_date`, `burn_rub = total_rub (месяц) + avg(acq за последние 3 мес.)`, `runway_months = left / burn`, `runway_until = month_end + runway_months`. Если `capital_rub` null — блок `null` с подсказкой «введи сумму».
- **Часы**: `hours_total`, `items_listed`, `handed_14d` (только заполненные строки; число незаполненных — `pending_rows`), `hours_per_handed = hours / handed`, `hours_per_listed`, `handed_share_pct = handed / listed × 100`, `target_share_pct = 30`, `hours_per_handed_at_target = hours / (listed × 0.3)`; `by_month` как в WP1.

Ответ (фрагмент):
```json
{"month": "2026-08", "partial": false, "tz": "Europe/Moscow",
 "acquisition": {"total_rub": 4000, "hours": 6.0, "users_came": 12, "reached_feed": 7, "items_brought": 40,
                 "rub_per_user": 333.33, "rub_per_item": 100.0, "feed_share_pct": 58.3, "by_channel": [...]},
 "month_now": {"fixed_rub": 2800.0, "variable_rub": 1930.5, "total_rub": 4730.5, "active_users": 23,
               "per_active_rub": 205.67, "variable_per_active_rub": 83.93, "acq_rub": 4000},
 "top_feature": {"key": "daily_look", "title": "Образ дня", "rub": 1210.0, "share_pct": 62.7, "calls": 180},
 "forecast": [{"k": 2, "active_users": 46, "fixed_rub": 2800.0, "variable_rub": 3861.0, "total_rub": 6661.0, "per_active_rub": 144.8}, ...],
 "forecast_features_x10": [{"key": "daily_look", "calls": 1800, "rub": 12100.0, "share_pct": 62.7}, ...],
 "runway": {"capital_rub": 300000, "spent_to_date_rub": 41230.0, "left_rub": 258770.0, "burn_rub": 6063.8,
            "runway_months": 42.7, "runway_until": "2030-03"},
 "hours": {"hours_total": 6.0, "items_listed": 35, "handed_14d": 9, "pending_rows": 1,
           "hours_per_handed": 0.67, "hours_per_listed": 0.17, "handed_share_pct": 25.7,
           "target_share_pct": 30, "hours_per_handed_at_target": 0.57},
 "explain": {"per_active_rub": "постоянные + переменные за месяц ÷ активных за месяц", "...": "..."}}
```
`explain` — словарь «формула словами» под каждую цифру (бриф: серые комментарии Excel); фронт печатает как есть.

`GET /admin/money/features?months=12&seed=false`:
```json
{"months": ["2025-10", "...", "2026-09"], "current_month": "2026-09", "usage_since": "2026-09-08",
 "rates": {…MoneyRatesOut…},
 "features": [{"key": "daily_look", "title": "Образ дня", "unit_rub": 6.83, "unit_label": "за вызов fashn",
               "calls": [null, null, 180], "rub": [null, null, 1229.4], "per_active_rub": [null, null, 53.45],
               "share_pct": [null, null, 62.7], "quota_hits_users": [null, 0, 3], "no_data_before": "2026-09"}],
 "totals": {"calls": [...], "rub": [...], "per_active_rub": [...]},
 "active_users": [11, 19, 23],
 "daily_look_waste": {"renders": [null, null, 40], "lost_rub": [null, null, 273.2]}}
```
`null` = «нет данных», фронт рисует прочерк.

### 2.5 `money.report()` и «Постоянные»

`rates(s, fx, *, infra_monthly_rub: float | None = None)` — если передано, идёт в `Rates.infra_monthly_rub`; `report(..., infra_monthly_rub=None)` пробрасывает. В `api/admin_analytics.py:837` роутер вызывает `await money_tables.fixed_costs_monthly_total(session)` и передаёт. Пустая таблица → `None` → прежний `settings.cost_infra_monthly_rub`. Комментарий к `cost_infra_monthly_rub` в `config.py:729` — «фолбэк, источник правды — `fixed_costs`».

### 2.6 Инструментовка

1. **`vision_detect`** — `api/vision.py:75-78`: после `enforce_vision_detect_quota` и **до** `provider.detect` (контракт «считаем допущенные», как квота): `analytics.emit(session, "vision_detect")` (без session_id, props нет) + `session.add(FeatureUsage(feature="vision_detect", user_id=user.id))`, `await session.commit()`. Ручка сегодня в БД не пишет — коммит появляется; ошибка коммита не должна ронять ответ (`try/except` с логом).
2. **Рендеры образов** — `workers/look_tryon.py` `_process_look_tryon`, в той же транзакции, что `update(Look)…tryon_result_key` (строка ~404): `FeatureUsage(feature="daily_look" | "tryon_look", user_id, calls=<шагов выполнено: индекс failed_slot+1 либо len(plan)>, ref_id=look_id)`. Какой это вид — параметр `kind` от точек входа `run_look_tryon` (`tryon_look`) и `run_daily_look_render` (`daily_look`), ~строки 472/507. Писать и при `stale=True` (деньги уже потрачены).
3. **Показ образа дня** — `api/wardrobe.py:985-995` `mark_daily_look_revealed`: помимо `user.daily_look_revealed_on`, `UPDATE looks SET revealed_at=now() WHERE user_id=:u AND daily_on=:today AND revealed_at IS NULL RETURNING id` и на каждый id — `FeatureUsage(feature="daily_look_revealed", calls=0, ref_id=id, user_id)`. Идемпотентно (второй вызов ничего не находит).
4. **«Упёрлись в лимит»** — `services/quota_hits.py: record(session, *, user_id, feature)` = `INSERT … ON CONFLICT DO NOTHING` (`hit_on` = MSK-дата). Три точки:
   - `core/ratelimit.py`: базовый класс `class QuotaHit(AppError)` с атрибутами `feature: str`, `user_id: int | None`; `_enforce_day_bucket(redis, key, cap, exc, *, user_id, feature)` при переполнении делает `err = exc(); err.user_id = user_id; err.feature = feature; raise err`. `UploadQuotaExceeded` / `VisionDetectQuotaExceeded` (свои функции, не через `_enforce_day_bucket`, `ratelimit.py:190-200, 255-265`) — то же самое руками; `enforce_*` уже получают `user_id`.
   - `core/errors.py:_app_error`: если `isinstance(exc, QuotaHit) and exc.user_id` — `BackgroundTask` на `JSONResponse`, который через `SessionFactory` пишет строку (не в request-сессии: она может быть в откате). Так покрываются **все** 429 без правки эндпоинтов.
   - `services/billing_service.NoCredits(wallet, *, user_id=None)` наследует тот же протокол (`feature = "tryon_feed"` / `"tryon_look_credits"`); в `api/tryon.py:99` и `api/wardrobe.py:1235` передать `user_id=user.id`.
   - Проглоченный `DailyLookRenderQuotaExceeded` в `api/wardrobe.py:603-618`: в `except` явно `await quota_hits.record(session, user_id=lk.user_id, feature="daily_look")` (session в `_enqueue_renders` есть).

## 3. WP3 — backend: аккаунты и инвайты админов

Файлы: **новые** `models/admin_account.py`, `models/admin_invite.py`, `services/admin_account_service.py`, `api/admin_accounts.py` (prefix `/admin`), `schemas/admin_accounts.py`, миграция `c4d5e6f7a8b9_admin_accounts_invites.py`; **правки** `core/security.py` (хеш пароля), `api/deps.py` (`get_moderator`, `get_superadmin`), `api/admin.py` (только `admin_login`, 477-517), `schemas/admin.py` (`AdminLoginIn.login`, `AdminTokenOut.must_enroll_passkey`), `models/enums.py` (3 значения), `core/config.py` (per-login лимит, рядом с `admin_login_*`, ~1061), `models/__init__.py` (2 строки), `main.py` (1 строка).

### 3.1 Модели и миграция

- `admin_accounts`: `user_id BigInteger FK users CASCADE UNIQUE`, `login String(40) UNIQUE` (lowercase, `^[a-z0-9_.-]{3,40}$`), `password_hash String(255)`, `display_name String(60)`, `invited_by BigInteger FK users SET NULL`, `invite_id BigInteger NULL`, `mfa_required Boolean NOT NULL default true`, `disabled_at DateTime(tz) NULL`, `updated_at`.
- `admin_invites`: `token_hash String(64) UNIQUE` (sha256 hex), `label String(60)`, `created_by FK users SET NULL`, `expires_at NOT NULL` (72 ч), `used_at NULL`, `used_by_account_id BigInteger FK admin_accounts SET NULL`, `revoked_at NULL`.
- `User` для аккаунта: `phone = f"admin:{login}"` (буквы не проходят `normalize_phone`, `sms_service.py:58-68` — `/auth/*` недостижим, прецедент `seed:` `seed_service.py:52-70`), `name=display_name`, `is_moderator=True`. `ck_users_seed_not_moderator` не мешает.
- Миграция: две таблицы + `ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'ADMIN_INVITE_CREATED' | 'ADMIN_ACCOUNT_CREATED' | 'ADMIN_ACCOUNT_DISABLED'` (паттерн `f3c8b1d27a54_admin_audit_feedback_replied.py:24`; `ADD VALUE` нельзя в транзакции с другими DDL на старом PG — на 16 можно, но лучше отдельными `op.execute` после `create_table`, как в существующих файлах).

### 3.2 `core/security.py`

`hash_password(pw) -> str` = `scrypt$n=16384,r=8,p=1$<salt b64url>$<dk b64url>` (`hashlib.scrypt(pw.encode(), salt=os.urandom(16), n=2**14, r=8, p=1, dklen=32)`); `verify_password(pw, stored) -> bool` парсит параметры, `hmac.compare_digest`. `DUMMY_HASH` (константа) для прогонa `verify_password` на неизвестном логине — одинаковое время ответа. Политика: 12..128 символов, без других требований (passkey — второй фактор).

### 3.3 Логин и гейт

- `AdminLoginIn`: `login: str | None = None`, `password`. `admin_login`: per-IP окно как есть; если `login` задан — дополнительно `Window(f"rl:adminlogin:login:{sha256(login)[:16]}", s.admin_login_per_login_per_window(5), s.admin_login_per_login_window_sec(900))`; аккаунт по `login`; неизвестный логин / выключенный / неверный пароль → **один** `AppError("invalid_credentials", "Неверный логин или пароль.", 401)`. Дальше: `count_keys(user_id) > 0` → `mfa_required=True, pending_token` (как супер); иначе `access_token` с `amr=["pwd"]` и `must_enroll_passkey=True`. Супер-путь (`login is None`) — без изменений.
- `get_moderator(request: Request, …)`: после `is_moderator` — `acc = await admin_account_service.by_user_id(session, user.id)` (одна выборка; супер строки не имеет → `None` → старая логика `_require_passkey_factor`). Если `acc`: `disabled_at` → 403 `account_disabled`; `keys = count_keys`; `keys == 0` → путь не в `_ENROLL_ALLOWED = {("GET","/admin/me"), ("GET","/admin/passkeys"), ("POST","/admin/passkeys/register/begin"), ("POST","/admin/passkeys/register/finish"), ("POST","/admin/logout")}` → 403 `passkey_enrollment_required`; `keys > 0 and "webauthn" not in amr` → 401 `passkey_required` **независимо от `webauthn_required`** (для приглашённых ключ обязателен всегда).
- `get_superadmin(user: ModeratorUser)`: `user.id == settings.admin_user_id` иначе 403 `superadmin_only`; `SuperadminUser = Annotated[User, Depends(get_superadmin)]`.
- Следствие для фронта: после регистрации ключа текущий токен (`amr=["pwd"]`) перестаёт проходить → страница enrollment по успеху делает `auth.logout()` и ведёт на логин «войди с ключом». Это осознанно проще, чем минтить новую сессию из `register/finish` (см. §4.3 риск).

### 3.4 Контракт эндпоинтов WP3

```
POST   /admin/invites            [super] {"label":"Аня"} → 201
       {"id":4,"label":"Аня","token":"<43 url-safe символа, показывается один раз>","expires_at":"2026-09-10T12:00:00Z"}
GET    /admin/invites            [super] → [{"id":4,"label":"Аня","created_at":"…","created_by":28,"expires_at":"…",
       "used_at":null,"used_by":null,"revoked_at":null,"status":"pending"|"used"|"expired"|"revoked"}]
DELETE /admin/invites/{id}       [super] → 204 (revoked_at=now; used → 409 invite_used)
GET    /admin/invite/{token}     [public, rl:invite:ip 20/15м] → {"label":"Аня","expires_at":"…"} | 404 invite_invalid (один код на просрочен/использован/отозван/неизвестен)
POST   /admin/invite/{token}/accept [public, 5/15м] {"display_name":"Аня","login":"anya","password":"…"} → 201
       {"access_token":"…","mfa_required":false,"pending_token":null,"must_enroll_passkey":true}
       409 login_taken · 404 invite_invalid · 422 валидация
GET    /admin/accounts           [super] → [{"id":1,"user_id":41,"login":"anya","display_name":"Аня","created_at":"…",
       "invited_by":28,"disabled_at":null,"passkeys":1}]
POST   /admin/accounts/{id}/disable|enable [super] → AccountOut
GET    /admin/me                 [любой модератор, разрешён при enrollment] →
       {"user_id":41,"display_name":"Аня","login":"anya","is_superadmin":false,"passkeys":0,
        "must_enroll_passkey":true,"mfa_passed":false}
```
Accept — одна транзакция: `UPDATE admin_invites SET used_at=now() WHERE id=:id AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now()` → 0 строк = 404; `INSERT users`, `INSERT admin_accounts` (IntegrityError по `login` → 409), `used_by_account_id`, аудит `ADMIN_ACCOUNT_CREATED` (`moderator_id` = новый user, `target_type="admin_account"`, `reason=f"invite:{id}"`) и `ADMIN_INVITE_CREATED` при создании (`moderator_id` = супер). `disable` → `ADMIN_ACCOUNT_DISABLED`; `enable` в журнал не пишем по правилу D-113 (спорно — enable возвращает доступ; оставить на security-гейт).

## 4. WP4 — admin frontend

Файлы: **новые** `src/api/money.ts`, `src/api/admins.ts`, `src/pages/MoneyPage.vue` (оболочка с `SubNav`, `?tab=summary|acquisition|fixed|features|hours` или дочерние пути `/money/:tab`), `src/components/money/{SummaryTab,AcquisitionTab,FixedCostsTab,FeaturesTab,HoursTab}.vue`, `src/pages/AdminsPage.vue`, `src/pages/InviteAcceptPage.vue`, `src/pages/PasskeyEnrollPage.vue`, `src/lib/money.ts` (`rub()`, `plural()` — вынести из `AnalyticsMoneyPage.vue:57-72`, `downloadCsv(path, filename)` через `fetch` + bearer + blob); **правки** `src/types.ts` (зеркало §1.4/§2/§3.4 + `AdminMe`), `src/router.ts` (`/money`, `/admins`, `/invite/:token` вне гарда как `/seed-session/`, `/enroll-passkey`; гард: `auth.me?.must_enroll_passkey` → всё, кроме `/enroll-passkey` и `/login`, редиректит на enrollment; `/admins` → `is_superadmin`), `src/stores/auth.ts` (`login(password, login?)`, поле `me: AdminMe | null`, `loadMe()` при старте и после `acceptSession`, обработка `must_enroll_passkey`), `src/App.vue` (пункты «Деньги» и «Админы» (v-if super), «Аналитика → Деньги» остаётся ссылкой на `/analytics/money` = «по людям»), `src/pages/LoginPage.vue` (переключатель «общий пароль / логин+пароль», поле `login` с `autocomplete="username"`).

Ключевые правила UI (из брифа): ввод — только синие ячейки Excel (три таблицы + `capital_rub`); одна строка = одна форма (мобильный ввод); прочерк на `null`; формулы словами из `explain`; CSV-кнопка на каждой вкладке; блоки грузятся независимо (`Promise.allSettled`, а не `Promise.all` как в `AnalyticsPage.vue:29-31`).

### 4.1 Контракт, который WP4 ждёт от WP5 (design-system, `impeccable`)

`src/styles/tokens.css`: `--s-1…--s-8` (4/8/12/16/24/32/48/64 px), `--t-kpi/--t-h2/--t-body/--t-cap`, `--ok`, `--warn` (сейчас используются с фолбэками `AnalyticsMoneyPage.vue:418,474`), зеркально в `frontend-landing` тем же PR. Компоненты `src/components/ui/`:
- `PageHeader { title, subtitle? } slot actions`
- `SubNav { items: {key,label,to?}[], modelValue }`
- `StatCard { label, value, sub?, tone?: 'ok'|'warn'|'bad'|'na', explain? }`
- `Section { title, explain? } slot`
- `DataTable { columns: {key,label,align?,width?}[], rows, stickyFooter?: bool } slots cell-<key>, footer` — обязан рендерить ровно `columns.length` ячеек (лечит 9/8 в `AnalyticsMoneyPage.vue:214-246`)
- `Pager { page, hasNext, @change }`, `FilterBar` slot, `EmptyState { text }`
- `MonthGrid { months: string[], rows: {key,title,values:(number|null)[]}[], format: 'int'|'rub'|'pct', currentMonth?, noDataBefore?: Record<key,string> }` — прочерк на `null`, подпись «нет данных с …».
Порядок: WP5 отдаёт компоненты с этими пропсами первыми (день), WP4 до этого делает `types/api/store/router` и логику страниц на `.card/.table` из `base.css`, затем меняет обёртки.

## 5. WP6 — тесты

Backend (`backend/tests/`, паттерны: `api` + `sm` фикстуры из `conftest.py`, хелперы `_moderator/_user` как в `test_admin_crm.py`, `create_admin_access_token(uid, with_passkey=…)` из `test_admin_passkey.py:45`):
- `test_money_tables.py` (WP1): CRUD трёх таблиц + settings; валидация (`channel` вне списка → 422, `money_rub<0` → 422); `totals/by_channel/by_month`; `handed_14d=null` → `hours_per_handed=null`, `fill_after = worked_on+14`; CSV: BOM, `;`, заголовки, `Content-Disposition`; `fixed_costs_monthly_total` — `yearly/12`, пустая таблица → `None`.
- `test_money_monthly.py` (WP2): граница месяца MSK (`created_at = 2026-08-31T21:30Z` → `2026-09`); `attempts` с `text_only` не считаются, без `at` — фолбэк на `items.created_at`; посевные исключены/включены; `null` до `usage_since` для `detect`/`daily_look`; «впустую» — рендер без `daily_look_revealed`, сегодняшний не считается; quota hits — `count(DISTINCT user_id)`; сводка: `per_active`, прогноз ×k (fixed не растёт), runway при `capital_rub=null` → `null`, деление на 0 → `null`; `money.report(infra_monthly_rub=2500)` → `infra_monthly_rub=2500`, без аргумента — из settings.
- `test_feature_usage_hooks.py` (WP2): `/vision/detect` пишет `analytics_events.vision_detect` (session_id NULL) и `feature_usage`, только при реальном вызове (нет согласия → нет строки); воркер пишет `daily_look` с `calls=len(plan)` и `tryon_look`; `POST /wardrobe/daily/revealed` дважды → одна строка `daily_look_revealed` и `looks.revealed_at`; 429 `/vision/detect` при капе → строка в `feature_quota_hits`, второй 429 в тот же день — та же одна строка; 402 `tryon_no_credits` → `tryon_feed`; проглоченный кап рендера → `daily_look`.
- `test_admin_accounts.py` (WP3): invite только у супера (обычный модератор → 403); `GET /admin/invite/{token}` живой / просроченный / отозванный / использованный → 200/404/404/404 с одним кодом; accept создаёт `users` (`phone=admin:login`, `is_moderator`) + `admin_accounts`, второй accept → 404, занятый логин → 409, invite → `used`; логин: неверный пароль и несуществующий логин — одинаковый `{error, status}`; per-login окно → 429; выключенный → тот же 401; после accept токен ходит в `/admin/me` и `/admin/passkeys/register/begin`, но `/admin/deals` → 403 `passkey_enrollment_required`; с заведённым ключом токен `amr=["pwd"]` → 401 даже при `webauthn_required=False`; `with_passkey=True` → 200; disable → 403 `account_disabled` немедленно; супер-путь `{password}` не меняется; аудит — три записи с правильными `action/target`.
- `test_password_hash.py` (WP3): round-trip, разные соли, неверный пароль, повреждённая строка → `False`, `DUMMY_HASH` валидный формат.
- Прогон: `./scripts/preflight.sh --backend` (ruff + mypy + pytest на живом Postgres/Valkey).

Frontend: `cd frontend-admin && npm run build` (vue-tsc strict, `noUnusedLocals`); линтера нет — не изобретать. Ручной смоук: `/invite/<token>` без сессии открывается, после accept редирект на `/enroll-passkey`, после ключа — logout → логин с ключом.

## 6. Порядок и матрица файлов

| WP | создаёт | правит | блокирует / зависит |
|---|---|---|---|
| WP1 | 6 моделей, `money_tables.py`, `api/admin_money.py`, `schemas/admin_money.py`, миграция `a2b3…` | `models/look.py`, `models/__init__.py`, `main.py` (1 стр.) | модели+миграция — **первыми** (полдня); от них зависит WP2 |
| WP2 | `money_monthly.py`, `quota_hits.py`, `api/admin_money_report.py`, `schemas/admin_money_report.py` | `money.py`, `admin_analytics.py` (1 стр.), `ratelimit.py`, `errors.py`, `billing_service.py`, `vision.py`, `wardrobe.py`, `tryon.py`, `workers/look_tryon.py`, `main.py` (1 стр.) | старт сразу: сетка по старым таблицам + `rates()`; инструментовка — после моделей WP1 |
| WP3 | 2 модели, `admin_account_service.py`, `api/admin_accounts.py`, `schemas/admin_accounts.py`, миграция `c4d5…` | `security.py`, `deps.py`, `admin.py` (login), `schemas/admin.py`, `enums.py`, `config.py`, `models/__init__.py`, `main.py` | независим; миграция ставит down на id WP2 (или WP1, если у WP2 миграции нет) |
| WP4 | api/pages/components из §4 | `types.ts`, `router.ts`, `stores/auth.ts`, `App.vue`, `LoginPage.vue` | контракты §1.4/§2/§3.4 — параллельно с бэком; обёртки — после WP5 |
| WP5 | `components/ui/*`, `tokens.css` | `base.css`, страницы `Analytics*.vue`, лендинг `tokens.css` | не трогает файлы WP4; `AnalyticsMoneyPage.vue` правит WP5 (фикс 9/8) |
| WP6 | 5 тест-файлов | — | по готовности каждого WP |

Пересечения только append-only: `models/__init__.py` (WP1/WP3), `main.py` (WP1/WP2/WP3), `config.py` (WP2 у `cost_*`, WP3 у `admin_*` — если WP2 берёт константу в модуле, конфликта нет).

## 7. Риски и что в брифе не сходится

1. **`looks.revealed_at` как источник «впустую» — не работает** (чистка 14 дней, §0.2). Решение — `feature_usage`. Бриф поправить.
2. **Помесячная стоимость нейромодерации — оценка**, факт (`usage`) кумулятивен по вещи. Честная подпись на сетке; менять формат `usage` на список по проходам — отдельное решение, не в этом эпике.
3. **Формулы Сводки реконструированы**: xlsx не в репо. Первая задача WP2 — сверка; расхождения фиксировать в `explain` и в DECISIONS.
4. **Enum «что делали» (6 значений)** — из PDF, в коде `Literal` + `String(32)`.
5. **WebAuthn-конфиг прода**: прод-гард `config.py:1218-1235` проверяет `rp_id/origins` только при `webauthn_required=True`. Для приглашённых ключ обязателен всегда → до первого инвайта на проде должны стоять `WEBAUTHN_RP_ID`/`WEBAUTHN_ORIGINS` (и лучше `WEBAUTHN_REQUIRED=true`), иначе enrollment упадёт немым `SecurityError`.
6. **После регистрации ключа приглашённому нужен повторный вход** (токен `amr=["pwd"]`). Альтернатива — минтить сессию в `register/finish` — расширяет `PasskeyOut`; отложено.
7. **Квота кодов входа** живёт по номеру до аутентификации — «упёрлись» для `login_code` не считается; в сетке прочерк с подписью.
8. **Раздел «Люди» покажет `admin:*`-аккаунты** (как `seed:*`); фильтр — мелкая правка `admin_user_service`, вне WP.
9. **`analytics.emit` в `/vision/detect` добавляет коммит в ручку, которая раньше в БД не писала** — оборачивать в `try/except`, чтобы сбой БД не ронял распознавание.
10. **Утечка токена инвайта** — в БД только `sha256`, в аудит/логи токен не пишется; на `GET /admin/invite/{token}` — rate-limit по IP и единый 404.
11. `feature_quota_hits.user_id` — FK CASCADE на `users`: при удалении аккаунта строки уйдут (агрегат «человек» — ПД-нейтрален, но legal-гейт должен кивнуть, как для `feature_usage.user_id SET NULL`).
