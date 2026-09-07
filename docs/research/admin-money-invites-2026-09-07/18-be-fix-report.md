# 18 · BE-FIX — бэкенд-правки B1…B14 по фикс-плану 17

Дата: 2026-09-07. Агент BE-FIX. Ветка `main`, рабочее дерево без коммитов (git не трогал —
рядом писал FE-FIX). Скиллы: `engineering-skills:senior-backend`, `engineering-skills:senior-security`.
Источники: `17-fix-plan.md`, `14-review-backend.md` (C-1, W-1…W-8, N-1…N-10),
`13-security-verdict.md` (M-1, M-3, L-1, L-2, L-3, L-7), `16-prod-impact.md` (H-1, H-2, M-1, M-3).

Прогон — только изолированно: `TEST_DATABASE_URL=…/swap_test_money REDIS_URL=redis://localhost:6379/2`.
Пути ниже — относительно `backend/`, если не сказано иное.

## Итог

| Проверка | Результат |
|---|---|
| Полный `uv run pytest -q` (один раз, изолированная база) | **`1824 passed, 138 warnings in 190.11s`** |
| `uv run ruff check app tests` | All checks passed |
| `uv run ruff format --check` по 28 затронутым файлам | 28 files already formatted |
| `uv run mypy app` | Success: no issues found in 199 source files |
| `alembic heads` | одна голова `c4d5e6f7a8b9` |
| Миграция `a2b3c4d5e6f7` с индексом: `upgrade head → downgrade c7e4a91b60d3 → upgrade head` на чистой базе `swap_test_money_mig` | прошла, индекс `uq_feature_usage_daily_look_revealed_ref` на месте, база удалена |
| dev-БД `swap` | индекс создан через `CREATE UNIQUE INDEX IF NOT EXISTS` (0 дублей до создания), `alembic_version` не трогал |

Новых/изменённых тестов — 22 (перечислены по пунктам). Ни один тест не удалён.

## По пунктам

### B1 · критерий «учётка CRM» = префикс `admin:` (14 C-1 / W-1, 16 H-2 / M-1)

Что изменилось:
- `app/api/users.py:155, :206` — `or target.is_moderator` → `or is_admin_phone(target.phone)` в обеих
  404-ветках (`/users/{id}/public`, `/users/{id}/items`), импорт `is_admin_phone`.
- `app/services/analytics.py:312, :372` — обе SQL-когорты: `AND u.is_moderator = false` →
  `AND u.phone NOT LIKE 'admin:%'` (метрика №1 и когорта D-125).
- `app/services/money.py:414` (`report`), `:651` (`_active_30d`) — `User.phone.not_like("admin:%")`
  через `ADMIN_PHONE_PREFIX`; докстринг `report()` переписан.
- `app/services/money_monthly.py:160` (`_excluded_users`) — `User.phone.like("admin:%")` вместо
  `is_moderator`; шапка модуля.

Тесты:
- `tests/test_admin_accounts.py::test_public_profile_visible_for_moderator_with_real_phone` —
  модератор с реальным телефоном и `public_hidden=False` → 200 на профиле и вещах.
- `tests/test_admin_accounts.py::test_liquidity_cohort_counts_owner_moderator_but_not_admin_row` —
  `GET /admin/analytics/liquidity` на реальном SQL: вещь владельца-модератора в когорте, вещь
  `admin:*` — нет.
- `tests/test_money_report.py::test_отдаёт_ставки_вместе_с_числами` — возвращён к смыслу
  «владелец-модератор виден, `admin:*` — нет» (было: «модератора нет в отчёте»).
- `tests/test_money_monthly.py::TestFeaturesGrid::test_посевные_и_учётки_crm` — добавлен
  владелец-модератор с реальным телефоном: считается и в вызовах, и в активных.
- Существующий `test_public_profile_and_items_404_for_admin_row` (404 для `admin:`) не тронут — зелёный.

### B2 · CSV-инъекция (13 M-1 / 14 N-7)

- `app/services/money_tables.py:457-473` (`_cell`): строка, начинающаяся с `= + - @` (после ведущих
  пробелов) или с `\t`/`\r`, получает префикс `'`. Числа (`int`/`float`) в эту ветку не заходят —
  отрицательные суммы целы. Константа `_FORMULA_HEADS`.
- Тесты: `tests/test_money_tables.py::TestCsv::test_формулы_экранируются_апострофом` (чистая
  функция, 8 случаев включая `\t` и `-5`) и `::test_экспорт_нейтрализует_формулу_в_названии`
  (`POST /admin/money/acquisition` с `=HYPERLINK(...)`/`+1+1` → в `export.csv` стоит `'=HYPERLINK`).
- Отклонение от буквы плана: план предлагал `value.lstrip()[:1] in "=+-@\t\r"` — так `\t`
  стирается самим `lstrip()` и не экранируется (поймал тестом), плюс пустая строка проходила бы
  `"" in "…"` как истина. Сделал две проверки: `value[0] in "\t\r"` и `lstrip()[:1] in ("=","+","-","@")`.

### B3 · токен именной учётки вне `/admin/*` → 403 (13 M-3, R-60)

- `app/api/deps.py:201` (`get_current_user`): после проверки `tv` —
  `if is_admin_phone(user.phone) and not request.url.path.startswith("/admin"): raise AppError("forbidden", …, 403)`.
  Супер-админ (обычный телефон) под гард не попадает; `/admin/*` и `ENROLL_ALLOWLIST` работают как
  раньше (`get_moderator` идёт поверх `get_current_user`, путь начинается с `/admin`).
- `app/api/ws.py:56` — WS-handshake не ходит через `get_current_user` (свой `decode_token` +
  `session.get(User)`), поэтому зеркало гарда добавлено в его условие закрытия (`4001`) — по плану
  («исключить `/ws`? — нет, тоже 403»).
- `docs/TECHDEBT.md:200` — запись **T-13** (R-60): что стоит сейчас, почему это конвенция строки, а не
  свойство токена, и как закрывать по-настоящему (`aud:"crm"`).
- Тест: `tests/test_admin_accounts.py::test_crm_token_is_refused_outside_admin` — `DELETE /users/me`
  и `GET /users/me` токеном `admin:*` → 403 `forbidden`, `deleted_at` не поставлен, `/admin/me` → 200,
  токен супера на `/users/me` → 200.
- Проверено, что `/admin/logs/dump` и `/admin/logs/services` из `ops.py` лежат под путём `/admin/…`
  и гардом не задеты; `/health/*` через `ops._is_moderator` в `get_current_user` не заходит.

### B4 · первый ключ приглашённой учётки гасит pwd-сессию (14 W-2 / 13 L-1)

- `app/api/admin.py:673-678` (`passkey_register_finish`): если `by_user_id(...)` не `None` и
  `count_keys == 0` до регистрации — `bump_tv` в той же транзакции, что и ключ. Супер-путь не тронут.
- `app/services/admin_account_service.py:453` — `_bump_tv` → публичный `bump_tv` (те же два вызова в
  `disable_account`/`reset_account`).
- Тест: `tests/test_admin_accounts.py::test_first_passkey_kills_password_session` —
  `passkey_service.register_finish` подменён фейком, кладущим `AdminPasskey`; после 201 старый
  pwd-токен → 401 на `register/begin` и на `/admin/me`; у супера после ключа сессия жива.
- Для FE-FIX (не блокер): после `register/finish` фронт делает `POST /admin/logout` старым токеном
  — теперь это 401, а не 200. `PasskeyEnrollPage.vue` должен это игнорировать (локальный logout всё
  равно нужен). В коде это отмечено в докстринге ручки.

### B5 · 500 → 422 на «сроке жизни» и кривом годе (14 W-3 / 13 L-2)

- `app/services/money_monthly.py:109` — `parse_month`: `1970 <= year <= 2100`, иначе 422
  `invalid_month` (`MIN_YEAR`/`MAX_YEAR`).
- `app/services/money_monthly.py:66, :849` — `RUNWAY_MONTHS_CAP = 1200`; `runway_until=None`, если
  сырой `runway_months > 1200`.
- `app/schemas/admin_money.py:259` — `capital_rub: le=10**10`.
- Тесты: `tests/test_money_monthly.py::TestMonths::test_год_за_границами_422_а_не_500`
  (`0001-01`, `1969-12`, `2101-01`, `9999-12` → 422; `1970-01`, `2100-12` — ок);
  `::TestSummary::test_срок_жизни_за_горизонтом_не_ломает_сводку` (капитал 10¹⁰, fixed=0, один
  вызов → `runway_until is None`, без 500); `tests/test_money_tables.py::test_капитал_с_потолком`
  (`10**12` → 422, `10**10` → 200); в `test_features_и_summary_модераторские` добавлены
  `?month=2999-01`/`0001-01` → `invalid_month`, а «будущий месяц» теперь проверяется на `2100-01`.

### B6 · `NoCredits(user_id=…)` только из `spend()` (14 W-5)

- `app/services/billing_service.py:194` — `_apply` поднимает `NoCredits(wallet)` без `user_id`;
  `:359` — `spend()` ловит и проставляет `exc.user_id = user_id`. `admin_adjust` через `_apply`
  «упёрлись» больше не пишет.
- Тест: `tests/test_feature_usage_hooks.py::test_ручная_корректировка_не_пишет_упёрлись` —
  `admin_adjust(amount=-5)` на пустом кошельке → `NoCredits.user_id is None`; `spend()` →
  `user_id == uid`, `feature == "tryon_feed"`.

### B7 · detached-писатель квот — на тестовую базу для всех тестов (14 W-6)

- `tests/conftest.py:99` — autouse `_quota_hits_on_test_db`: `monkeypatch.setattr(quota_hits, "_factory", sm)`.
  Отклонение от буквы плана: фикстура берёт `sm` через `request.getfixturevalue`, только если `sm` есть
  в замыкании теста — иначе каждый чистый unit-тест (`test_password_hash` и т.п.) поднимал бы движок БД.
- Локальная фикстура из `tests/test_feature_usage_hooks.py` убрана; там же снят бессмысленный
  `# noqa: D401` на классе (14 N-9).

### B8 · `_record_usage` в `finally` (14 W-7)

- `app/workers/look_tryon.py:350` — вызов перенесён внутрь `finally` после `storage.delete`; внутри
  он по-прежнему под `try/except`, цепочку не роняет.
- Тест: `tests/test_feature_usage_hooks.py::test_журнал_пишется_и_при_вылете_цепочки` —
  `_render_still_permitted` падает `RuntimeError` перед вторым шагом; внешняя обёртка компенсирует
  и не пробрасывает (аудит 2.5), а строка `tryon_look` с `calls=1` есть, фото тела удалено.

### B9 · прогноз и «×10» на сырых значениях (14 W-8)

- `app/services/money_monthly.py:418` — `FeatureSeries` держит сырые `rub`/`per_active_rub`/`share_pct`;
  `:461` — `round2`/`round1` для выдачи; `:713` — `_forecast_rows` считает `fixed + vpa×active×k` на
  сыром `vpa`, округляет только в ответе; в `summary()` все поля `month_now`/`top_feature`/
  `forecast_features_x10`/`runway` округляются при укладке в dict.
- `app/api/admin_money_report.py:64` — `FeatureSeriesOut`/`FeatureTotalsOut`/`DailyLookWasteOut`
  собираются через `round2`/`round1`.
- Тест: `tests/test_money_monthly.py::TestSummary::test_прогноз_на_сыром_на_активного_как_в_excel` —
  один вызов fashn по 7.31 ₽ на 7 активных: на экране `1.04`, но ×50 = `2800 + 365.5` (Excel
  `C14 + C18×C17×N` на неокруглённом C18), а не `2800 + 364.0`; «по фичам ×10» = `73.1`, не `72.8`.

### B10 · журнал для `wardrobe_add` и `tryon_feed` (14 W-4)

- `app/workers/wardrobe.py:176` — `FeatureUsage(wardrobe_add, ref_id=item.id)` в той же транзакции,
  где ставится `bg_packshot`, и только при `packshot_paid` (провайдер вернул кадр — даже если маска
  его потом не взяла).
- `app/api/tryon.py:185` — `FeatureUsage(tryon_feed, ref_id=saved.id)` рядом с `TryOnResult`
  (после `flush`, чтобы взять id).
- `app/services/money_monthly.py:250, :282` — `_wardrobe_add_by_month`/`_tryon_feed_by_month`: до
  `USAGE_SINCE` — по таблицам (`created_at < since`), после — по журналу; общий `_merge` (`:242`),
  `note` («до … по боевым таблицам (удалённые строки выпадают), дальше — по журналу расхода»,
  `:501`). Докстринг `models/feature_usage.py` дополнен двумя значениями.
- Тесты: `tests/test_wardrobe_bg_removal.py::test_packshot_output_feeds_the_cutout` (строка
  `wardrobe_add`/uid/1/wid) и `::test_packshot_failure_falls_back_to_the_original` (строки нет);
  `tests/test_tryon.py::test_tryon_succeeds_and_deletes_body_photo` (строка `tryon_feed` с
  `ref_id = tryon_results.id`); `tests/test_money_monthly.py::TestFeaturesGrid::test_гардероб_и_примерка_из_ленты_после_инструментовки_по_журналу`
  (строка таблицы до границы + строка журнала после = 2; строка таблицы после границы без журнала —
  мимо).
- Не делал (не в B10): «для `item_upload` брать `usage`, когда он есть» из второго абзаца W-4 — это
  расхождение «Себестоимости» и «Денег» по одной вещи; оставлено как есть, стоит отдельным пунктом.
- Оговорка: `tryon_feed` пишется в транзакции с результатом, то есть если упадёт `storage.put`
  ПОСЛЕ вызова fashn, строки не будет (та же дырка, что допущение BA №6). Пишу по букве плана
  («рядом с созданием `TryOnResult`»).

### B11 · МСК/UTC, `dummy_hash`, partial unique index (14 N-1, N-2, N-5, N-6)

- N-1: `app/services/money_tables.py:102` — `today_utc()` → `today_msk(now=None)`; `is_pending` и
  `hours_list_out` — по Москве. `money_monthly` свою `msk_today` не потерял.
- N-2: `app/services/money_monthly.py:371` — `_utc_day_start`; `_daily_waste_by_month(before=…)`
  судит «впустую» по UTC-суткам, как `daily_on` в `api/wardrobe.py`.
- N-5: `app/main.py:202` — `await asyncio.to_thread(dummy_hash)` в lifespan перед `set_publisher`.
  Тестов нет: lifespan в тестах не поднимается (`httpx.ASGITransport`); это прогрев кэша, не логика.
- N-6: `app/models/feature_usage.py:33, :53` — `Index(..., unique=True, postgresql_where=feature='daily_look_revealed')`;
  `alembic/versions/a2b3c4d5e6f7_money_tables.py:135-142` — тот же индекс в **существующей** миграции
  (+ `drop_index` в downgrade); `app/api/wardrobe.py:1017-1032` — `pg_insert(...).on_conflict_do_nothing(index_elements=…, index_where=…)`
  вместо read-then-insert.
- Тесты: `tests/test_money_tables.py::TestMskToday::test_сегодня_по_москве`,
  `::test_pending_по_умолчанию_считает_по_москве`;
  `tests/test_money_monthly.py::TestFeaturesGrid::test_впустую_судится_по_utc_суткам_как_окно_показа`
  (рендер 23:00 МСК при «сейчас» 00:30 МСК — ещё не впустую, рендер за прошлые UTC-сутки — да);
  `tests/test_feature_usage_hooks.py::test_показ_образа_дня_параллельно_одна_строка`
  (два `POST /wardrobe/daily/revealed` через `asyncio.gather` → оба 204, одна строка).
- Миграция доказана на чистой базе `swap_test_money_mig` (см. «Итог»); **dev-БД `swap`** — индекс
  создан через psql `CREATE UNIQUE INDEX IF NOT EXISTS … WHERE feature = 'daily_look_revealed'`
  (дублей `daily_look_revealed` в dev не было: 0 групп), `alembic_version` остаётся `c4d5e6f7a8b9`,
  downgrade/upgrade на dev не гонял — там данные смоука в новых таблицах. Схема dev = схема миграции.

### B12 · `label` без контактов, `preview_invite` по часам БД (13 L-3, L-7)

- `app/schemas/admin_accounts.py:54` — 422, если в `label` есть `@` или ≥ 7 цифр (с любыми
  разделителями: `+7 999 123-45-67` тоже номер).
- `app/services/admin_account_service.py:211-221` — `preview_invite` фильтрует `used_at IS NULL`,
  `revoked_at IS NULL`, `expires_at > func.now()` в WHERE (как `accept_invite`), а не по часам приложения.
- Тест: `tests/test_admin_accounts.py::test_invite_label_rejects_contacts` (три контакта → 422,
  «Аня из 3-й группы» → 201). Для L-7 отдельного теста нет — поведение на синхронных часах то же;
  существующий `test_invalid_invite_states_are_indistinguishable` (истёкший/использованный/отозванный
  → один 404) зелёный.

### B13 · усиление тестов (14 N-10)

- `tests/test_money_monthly.py::TestSummary::test_пусто_везде_и_не_падает` — `top_feature` при всех
  нулях = `item_upload` с `rub == 0.0` (было «`None` или 0» — пропускало оба исхода).
- `tests/test_admin_accounts.py::test_super_path_d87_unchanged_with_zero_keys` — `assert sid > 0` убран.
- Тайминги: `test_event_loop_stays_responsive_under_login_storm` `0.5 с → 2.0 с`,
  `tests/test_password_hash.py::test_concurrency_is_bounded_and_loop_stays_free` `0.25 с → 1.0 с`
  (×4, без `@pytest.mark.slow` — маркеры в `pyproject.toml` не зарегистрированы, а
  `--strict-markers` дал бы ошибку).
- C51: `tests/test_money_tables.py::TestMskToday::test_c51_последний_месяц_с_передачей` (чистая
  функция) и `tests/test_money_monthly.py::TestSummary::test_часов_на_переданную_за_последний_месяц_с_передачей`
  (Сводка: июль с передано=2, август с 0, сентябрь без — `last_month_with_handed == "2026-07"`, 2.0).
- Путь `_enforce_day_bucket` → обработчик → строка:
  `tests/test_feature_usage_hooks.py::test_429_гардероба_и_образа_идут_через_обработчик` —
  `POST /wardrobe/items` при капе 1 → 429 `wardrobe_upload_quota_exceeded`;
  `POST /wardrobe/looks/{id}/tryon` при капе 1 → второй вызов 429 `look_tryon_quota_exceeded`;
  в `feature_quota_hits` ровно `(uid, wardrobe_add, сегодня)` и `(uid, tryon_look_day, сегодня)`.

### B14 · `alembic heads` = 1 в preflight (16 H-1)

- **Уже было в дереве до меня**: `scripts/preflight.sh:93-95` — `run "alembic: одна голова" …
  grep -c "(head)" … == 1`, закоммичено в `66b8d19` (после написания 16-prod-impact). Ничего не
  добавлял; прогнал сниппет отдельно — `heads=1`, проверка живая.
- Заметка о перецепке D-137 (`a1f7c4e02b95` → `c4d5e6f7a8b9`) уже стоит в `docs/DECISIONS.md`
  (D-138, «Гейты», строка ~5241). Владелец перецепляет в своей ветке — не трогал.

## Чего не сделал и почему

- **`admin_consent_version` остаётся `"v1"`** (`app/core/config.py:1080`). На момент завершения
  `19-fe-fix-report.md` в папке нет. По коду `InviteAcceptPage.vue:304-305` FE-FIX сменил
  «ознакомлена» → «мне известно» с пометкой «состав данных, цели и обязательства те же» — юридический
  смысл не менялся, бампать нечего. Если в 19 будет сказано обратное — одна строка: `"v1"` → `"v2"`
  в `config.py:1080` (это env-overridable `ADMIN_CONSENT_VERSION`, тесты версию не зашивают).
- `tests/test_tryon.py` — `ruff format --check` хочет переформатировать **чужие** пред-существующие
  блоки (строки 115, 206, 221, 231 — не мои). Свою вставку в этом файле держу в формате; файл целиком
  не форматировал, чтобы не трогать чужой код. Он один из «45 would reformat» из отчёта BE-A.
- `docs/TECHDEBT.md` — markdownlint ругается на отсутствие пустых строк вокруг заголовков по всему
  файлу (стиль файла такой с самого начала); T-13 написан в том же стиле.
- Второй абзац W-4 (`item_upload` по `usage`, когда он есть) — не в B10, не делал (см. выше).
