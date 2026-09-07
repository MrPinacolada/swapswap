# 14 · Adversarial code review — бэкенд эпика «Деньги + инвайты» (BE-A + BE-B)

Дата: 2026-09-07. Рабочее дерево без коммитов (HEAD `1983c98`, ветка в чекауте — `wardrobe-home-a`;
миграции D-137 `a1f7c4e02b95` в дереве нет, `alembic heads` → одна голова `c4d5e6f7a8b9`).
Скиллы: `engineering-skills:adversarial-reviewer` (три персоны: Saboteur / New Hire / Security
Auditor) + `engineering-skills:code-reviewer`. Сверка формул — по дампу `swap_dengi_dump.txt`
(все пять листов) и BA-гейту 02 §1. Что гонял: `uv run ruff check app tests` (чисто), `uv run mypy app`
(199 файлов, чисто), read-only SELECT'ы к dev-БД `swap`. `pytest` не запускал (базы заняты).

**Вердикт: BLOCK** — одна CRITICAL-находка (C-1, регрессия у живых пользователей), остальное —
CONCERNS. После правки C-1 → CONCERNS, мержить можно с закрытием W-2/W-3/W-6.

---

## CRITICAL

### C-1 · `GET /users/{id}/public` и `/users/{id}/items` отдают 404 для ЛЮБОГО модератора, включая владельца

`backend/app/api/users.py:148-151` и `:200-203` — добавлено `or target.is_moderator`.

Сценарий: `ADMIN_USER_ID` — реальный аккаунт владельца с телефоном, `is_moderator=True`,
`public_hidden=False`. В dev-БД это `users.id=28` (`+79990000777`), у него **20 вещей** в
`items`. После выката любой человек, тапнувший по отдающему на карточке вещи владельца или в чате
сделки, получит «Профиль не найден», а «/users/28/items» — 404. На проде картина та же: владелец
раздаёт вещи со своего аккаунта (см. память про выезды).

Почему клауза лишняя даже для цели R-56: `_create_account` (`admin_account_service.py:355`)
ставит админ-строке `public_hidden=True`, и она уже попадает в существующую ветку 404 строкой выше.
То есть `is_moderator` **ничего не добавляет** для `admin:` строк и **только ломает** реальные
аккаунты модераторов. BE-B-тест `test_public_profile_and_items_404_for_admin_row` проверяет
`admin:`-строку, а «модератор с телефоном по-прежнему виден» — не проверяет, поэтому регрессия
прошла зелёной.

Правка: заменить на `is_admin_phone(target.phone)` (хелпер уже есть в `models/user.py:523`) или
вообще убрать клаузу, полагаясь на `public_hidden`; добавить тест «модератор с реальным телефоном
и `public_hidden=False` — 200».

---

## WARNING

### W-1 · Аккаунт владельца вылетает из отчёта о себестоимости и из когорт ликвидности

`services/money.py:412, :636`; `services/money_monthly.py:150-155`; `services/analytics.py:309, :370`.

Всё через `User.is_moderator`, а не через `phone LIKE 'admin:%'`. Это соответствует букве
07-decisions (§A.2) и BA №3, но BA аргументировал именно `admin:`-строками. Следствие, которое
никто не проговорил: реальный аккаунт владельца (20 вещей в dev, реальные SMS-коды, загрузки)
исчезает из `money.report()`, из `_active_30d`/`_active_in_month` **и из SQL-когорт ликвидности —
главной метрики MVP** (`liquidity_cohort_sql`, `AND u.is_moderator = false`). Метрика «% вещей,
нашедших хозяина за 72 ч» после выката молча поменяется.

Правка: либо явное owner sign-off «мои вещи не в метрике», либо фильтр по `phone NOT LIKE
'admin:%'` — ровно так уже сделано в `admin_user_service.list_users` (`:210`) и в
`retention.pseudonymize_phones` (`:305`). Один эпик — два разных критерия «учётка CRM» — это и есть
источник расхождения.

### W-2 · После первого ключа сессия «одного пароля» приглашённой учётки продолжает заводить ключи 12 часов

`api/deps.py:257-266` (allowlist пропускает `register/begin|finish` при `webauthn ∉ amr` и ключах
> 0) + `api/admin.py:662-670` (`register/finish` не гасит сессию).

Сценарий: токен `amr=[pwd]` выдан на accept/логине до первого ключа. Человек завёл ключ. R-27
говорит «logout и вход заново», но сервер это не форсит: тот же токен ещё до 12 ч проходит
allowlist и может зарегистрировать **второй** ключ. Утёкший до enrollment токен (или пароль,
перехваченный в этом окне) = постоянный ключ атакующего, который переживёт смену пароля через
reset только если супер догадается. Для супера этот путь тоже открыт, но там он был и раньше (D-87).

Правка: в `passkey_register_finish`, если `by_user_id(session, user.id) is not None` и это был
**первый** рабочий ключ — bump `token_version` (или денайлист `jti`) в той же транзакции и
вернуть фронту признак «перелогинься». Тест: после `register/finish` старый pwd-токен → 401 на
`register/begin`.

### W-3 · `GET /admin/money/summary` падает 500 на «срок жизни» и на «кривом» году

`services/money_monthly.py:764-771` (`runway_until = add_months(first, int(runway_months))`),
`:104-106` (`add_months` → `date(year + y, …)`), `:122-128` (`month_bounds_utc`),
`schemas/admin_money.py:257` (`capital_rub: int gt=0` без потолка).

Сценарии: (а) владелец очистил «Постоянные» (fixed=0), за месяц один вызов детекта (total=0.35 ₽),
capital=50 000 → runway=142 857 мес → `date(13930, …)` → `ValueError` → 500 на всей Сводке;
(б) `capital_rub=10**12` при любом расходе; (в) `?month=0001-01` → `datetime(1,1,1,MSK).astimezone(UTC)`
→ `OverflowError` → 500 (только модератору, но всё равно 500 вместо 422).

Правка: `runway_until=None` при `runway_months > 1200` (100 лет — уже «не про сроки»);
`capital_rub: le=10**10`; в `parse_month` — `1970 <= year <= 2100`, иначе 422 `invalid_month`.

### W-4 · «Вещь в гардероб» и «Примерка из ленты» считаются по живым таблицам, которые худеют задним числом

`services/money_monthly.py:230-240` (`wardrobe_add` = `count(wardrobe_items WHERE bg_packshot)`),
`:255-262` (`tryon_feed` = `count(tryon_results)`).

`wardrobe_items` физически удаляются и юзером (`api/wardrobe.py:481 DELETE`), и ретеншном
(`workers/retention.py:508 delete(WardrobeItem)`). Пэкшот оплачен в августе — вещь удалили в
октябре — «расход за август» уменьшился. Это противоречит принципу §2.2 BA («спенд = момент списания
провайдером») и докстрингу `feature_usage` («боевые таблицы историю не держат»), но именно для
`wardrobe_add` журнал не ведётся. Та же дырка у `tryon_feed`, если `tryon_results` когда-нибудь
начнут чиститься (сейчас явного delete не нашёл — только CASCADE при удалении аккаунта, что тоже
уносит историю).

Плюс расхождение двух экранов: `money.report()` для нейромодерации берёт **точные** токены из
`moderation_meta.usage`, когда они есть (`money.py:359-362`), а помесячная сетка всегда оценивает по
кадрам (`money_monthly.py:219`). С 2026-09-07 у одной и той же вещи «Себестоимость» и «Деньги» покажут
разные рубли.

Правка: писать `FeatureUsage(wardrobe_add)` в момент `bg_packshot=True` (воркер пэкшота) и
`FeatureUsage(tryon_feed)` рядом с созданием `TryOnResult`; сетка — по журналу с `USAGE_SINCE`,
до него — по таблицам с пометкой в `note`. Для `item_upload` — брать `usage`, когда он есть, той же
функцией `_neuro_cost`.

### W-5 · Ручная корректировка баланса модератором пишет ложное «упёрлись в лимит» человеку

`services/billing_service.py:188-191` (`_apply` → `NoCredits(wallet, user_id=user_id)`) и
`:1035` (`ADMIN_ADJUST` через тот же `_apply`).

Сценарий: модератор списывает через `adjust` больше, чем есть на балансе → `NoCredits` с
`user_id=target` → 402 модератору **и** `BackgroundTask` пишет `feature_quota_hits(target,
tryon_feed, сегодня)`. В сетке «Упёрлись» человек, который ни в какой paywall не упирался.

Правка: `user_id` в `NoCredits` прокидывать только из `spend()` (`:347`), а `_apply` — без него;
либо в `_apply` условие `tx_type == SPEND`.

### W-6 · Detached-писатель квот в тестах ходит мимо тестовой базы

`services/quota_hits.py:34-40` (`_sm()` → `app.core.db.SessionFactory`), `tests/conftest.py:331`
(переопределён только `get_session_factory`), `tests/test_feature_usage_hooks.py:82-86` (патчит
`_factory` **только в своём файле**).

`test_tryon.py`, `test_billing.py`, `test_report.py`, `test_feedback.py`, `test_user_blocks.py`
получают 402/429 → обработчик ошибок вешает `BackgroundTask(record_detached)` → тот берёт
`SessionFactory` с `DATABASE_URL` процесса. Сейчас в dev-БД `feature_quota_hits` пуст (0 строк) —
значит, запись либо падает по FK и глотается (шум в логе на каждый такой тест), либо
`DATABASE_URL` в окружении тестов не смотрит на dev. Но стоит кому-то запустить тесты с
`DATABASE_URL=…/swap` (у нас `RESTART IDENTITY`, id совпадут) — тесты начнут писать строки в
dev-данные. Тот же класс ошибки, что «две базы, два прогона» из памяти.

Правка: autouse-фикстура в `conftest.py`: `monkeypatch.setattr(quota_hits, "_factory", sm)`;
локальную из `test_feature_usage_hooks.py` убрать.

### W-7 · Журнал расхода цепочки теряется ровно в том случае, ради которого он заведён

`workers/look_tryon.py:276-348` — `_record_usage` стоит **после** `try/finally`, а не внутри
`finally`.

Если `_process_look_tryon` вылетает из `try` исключением (`_render_still_permitted` упал на БД
между шагами; `CancelledError` по `job_timeout` ARQ или редеплой Coolify посреди цепочки — тот
самый инцидент 2026-08-25, когда fashn всё равно списал кредит), `calls_made` уже > 0, а строка не
пишется. Внешний обработчик компенсирует человеку кредит, но наш расход у провайдера в журнал не
попадает — недосчёт именно на дорогих сбоях.

Правка: перенести `await _record_usage(...)` в `finally` (после `storage.delete`), с тем же
`try/except` внутри — `finally` выполняется и на `BaseException`.

### W-8 · Прогноз ×N считается по округлённому «на активного», Excel — по сырому

`services/money_monthly.py:512-513, :526` (`div2` → 2 знака), `:640-668` (`vpa * active_k`),
`:750-761` (`per_active_rub[0] * active * 10`).

Excel C27–C30 = `C14 + C18*C17*N` на неокруглённом C18. У нас `vpa` уже `round(…, 2)`, потом
×active×k: при 32 активных и ×50 дрейф до 0.005×32×50 = 8 ₽; в `forecast_features_x10` — то же
на каждой строке. Мелко, но 07 §A.6 требует «пройти по каждой», а тест
`test_прогноз_не_растит_постоянные` сравнивает с `abs=0.05` от собственной формулы, не с Excel.

Правка: держать в `FeatureSeries` сырые значения, округлять только в `FeatureSeriesOut`/при
сборке `Summary`.

---

## NOTE

- **N-1** `money_tables.py:96, :310` — `is_pending`/`today_utc()` считает «заполнить после» по UTC,
  весь остальной раздел — по МСК; в окне 00:00–03:00 МСК плашка появляется на день позже.
  Использовать `money_monthly.msk_today`.
- **N-2** `money_monthly.py:359` судит «впустую» по МСК-полуночи, а `daily_on` и окно показа —
  UTC-сутки (`api/wardrobe.py:873, :999`). Рендер в 23:00 МСК в 00:01 МСК уже «вчерашний», хотя
  открыть его можно до 03:00 МСК. Одни часы на оба места.
- **N-3** `money_monthly.py:209-214` — `.limit(_MAX_ROWS)` без `ORDER BY`: на 200k вещей усечение
  недетерминированное. И: вещи без `attempts` (dev: 140 из 142) дают 0 проходов — так же, как в
  `report()`, но подпись «рубли — оценка по числу проходов» это не проговаривает.
- **N-4** `money_monthly.py:283-319` — образ, созданный 07.09 23:xx МСК с прогоном после `USAGE_SINCE`,
  считается и в `ok` (по `looks`), и в `exact` (по журналу). Разовая граница, терпимо.
- **N-5** `core/security.py:126-132`, `admin_account_service.py:410` — первый `dummy_hash()`
  считает scrypt (~150 мс) **синхронно в event loop** внутри `authenticate` (`stored or
  dummy_hash()`). Прогреть в lifespan или `await asyncio.to_thread(dummy_hash)`.
- **N-6** `api/wardrobe.py:1012-1031` — «идемпотентность» показа — read-then-insert без unique:
  два параллельных POST дадут две строки `daily_look_revealed` на один `ref_id`. Для `EXISTS`
  безвредно, но заявленный инвариант не держится. Partial unique index `(feature, ref_id) WHERE
  feature='daily_look_revealed'` + `ON CONFLICT DO NOTHING`.
- **N-7** `money_tables.py:449-456` — CSV-инъекция: `title`/`comment`, начинающиеся с `=`, `+`,
  `-`, `@`, при двойном клике в Excel исполняются как формулы. Ввод только модераторский, но файл
  предназначен для открытия «двойным кликом». Экранировать апострофом.
- **N-8** `api/deps.py:249` — +1 индексный SELECT на каждый админ-запрос (+1 `count_keys` для
  приглашённых), `ops._is_moderator` +1. На текущем масштабе — нормально, кэшировать не надо.
- **N-9** `# noqa`/`type: ignore` в диффе: все по делу (`BLE001` — сознательное глотание учёта,
  `type: ignore[assignment]` — monkeypatch модульных функций, `call-arg` — `Settings(_env_file=None)`),
  кроме `tests/test_feature_usage_hooks.py:393` — `noqa: D401` на классе бессмыслен (D401 —
  императив в докстринге). Косметика.
- **N-10** Слабые/отсутствующие тесты:
  - `test_money_monthly.py:292` — `assert out.top_feature is None or out.top_feature["rub"] == 0.0`
    пропускает оба исхода; спецификация (08 п.10) говорит «первая фича с rub=0» — так и утверждать.
  - `test_admin_accounts.py:504` — `assert sid > 0` ничего не проверяет.
  - Тайминговые пороги `< 0.5 с` / `< 0.25 с` (`test_admin_accounts.py:740`,
    `test_password_hash.py:176`) на CI-раннере будут флапать.
  - Нет теста Сводки C51 (`hours_per_handed_last_month` — последний месяц с `handed > 0`, а не «с
    любыми данными»), нет сверки прогноза с посчитанной вручную строкой Excel, нет теста пути
    `_enforce_day_bucket` → обработчик → строка для `wardrobe_add`/`tryon_look_day` (покрыты только
    detect, 402 и проглоченный daily_look), нет теста «модератор с телефоном виден в публичном
    профиле» (поймал бы C-1), нет теста W-3.
- **N-11** Сверх Excel: `feed_share_pct`, `reached_feed`/`hours` по каналам,
  `hours_per_handed_at_target`, `runway_until`, `acq_rub` за месяц — допустимо (BA сам рекомендовал
  `reached_feed`), `explain` их описывает.

---

## Что проверил и нашёл в порядке

**Формулы (Сводка/Реклама/Постоянные/Фичи/Часы) — 1:1 с дампом**, с точностью до
`IF(x>0, a/b, "") → None`:
- C6 = Σ VK+TG+другая (`ads_totals`), C7 = офлайн, C8 = сумма, C9 = C6 / Σпользователей **тех же
  трёх каналов** (офлайн не входит — `money_monthly.py:706`), C10/C11 — из строки канала
  `offline_event`, не пересчёт.
- C14 = Σ `monthly_equiv` (`yearly` → half-up /12, `rub()` — `ROUND_HALF_UP`, не banker's); пустая
  таблица → `None` → фолбэк на env в `rates()` — как решено в 07 (не как в BA).
- C15/C17/C18 — за **выбранный** месяц (по умолчанию последний завершённый), C18 ≡ total/active
  (Excel суммирует построчные доли — то же число), C19 = fixed/total.
- C22–C24: MAX по расходу, ties → первая (строгое `>`), все `null` → блока нет; доля = rub/variable,
  0 → `None`.
- C27–C30: `fixed + vpa×active×N`, постоянные не масштабируются (W-8 — только округление).
- C33–C39: per-feature `per_active × active × 10`; месяца нет → `None`, не `0` (BA §0 против
  `IFERROR(…,0)`).
- C43: `capital / total`, `total=0` → `None` (не ∞, не 500 — кроме W-3 на другом краю).
- C46–C51: Σ по всем строкам; G123 = Σчасов/Σпередано; C50 = передано/выложено; **C51 — последний
  месяц, где `handed_14d > 0`**, а не «есть строки» (`money_tables.py:374-380`).
- Реклама I/J построчно, ИТОГО, «По каналам» — SUMIF по четырём каналам в фиксированном порядке,
  строка есть всегда.
- Часы G построчно (часы ЭТОЙ строки / передано ЭТОЙ строки — дословно), ИТОГО, «По месяцам» — по
  `worked_on`, без текстовых дат.

**Бакетирование месяцев:** `ZoneInfo("Europe/Moscow")`, все datetime tz-aware (naive нет);
`month_bounds_utc("2026-09")` = `[08-31T21:00Z, 09-30T21:00Z)`; `months_window` зажат 1..24 и
включает текущий; `partial`/`partial_last`; `last_completed_month` на 1 января 00:30 МСК → декабрь;
SQL-источники через `to_char(timezone('Europe/Moscow', col), 'YYYY-MM')`; `attempts[].at` —
ISO с `+00:00` (dev-БД), парсится с фолбэком на `items.created_at`; `sms_sent`/`vision_detect` —
события без `session_id` (в dev все 8 `sms_sent` — `NULL`), ретеншн их не трогает
(`retention.py:396-403`).

**Инструментовка:** `_enforce_day_bucket` — все три вызова с `user_id=`; наследники `QuotaHit` —
keyword-only, `RateLimited(retry_after)` и остальные `AppError` не тронуты; `NoCredits(wallet)`
позиционный сохранён, оба `raise` в API и `_apply` обновлены. `kind`: реестр воркера не менял
сигнатур, `run_look_tryon` → дефолт `tryon_look`, `run_daily_look_render` → `daily_look`, других
вызывающих `process_look_tryon` нет. `errors.py`: `BackgroundTask` после ответа, своя сессия,
исключения глотаются в лог; `Retry-After` цел; в WS-хендлерах `QuotaHit` не поднимается (квоты —
только REST), так что «не сработает для WS» — не про этот код. `vision.py`: `expire_on_commit=False`
(`core/db.py:26`) — `user.id` после `commit()` безопасен, `rollback` под `suppress`, детект идёт
даже при сбое журнала. `POST /daily/revealed`: `daily_on` и `today` — обе UTC-даты, как и
существующее `daily_look_revealed_on`.

**Инвайты/учётки:** `accept_invite` — `UPDATE … WHERE used_at IS NULL … RETURNING` под READ
COMMITTED даёт ровно один 201 (тест на 8 параллельных); `IntegrityError` → `AppError` внутри
`session.begin()` → откат целиком, инвайт остаётся pending; логин lower + regex + резерв + «не из
одних цифр»; `consent: Literal[True]`. Логин: rate-limit до БД, окно на логин для любого логина,
dummy-scrypt на неизвестном, один 401 на три исхода; `tv` во всех админ-токенах (супер, логин,
`verify/finish`); `passkey_verify_finish` читает `user` внутри транзакции, `expire_on_commit=False`
→ доступ после безопасен. `disable`/`reset` — `disabled_at` + bump `tv` одной транзакцией;
`get_moderator` — belt-and-braces `disabled_at`; `ops._is_moderator` — и `tv`, и `disabled`.
`ENROLL_ALLOWLIST` — точные `(method, path)`, ручек с `{key_id}` нет. `_parse_hash` — потолки
`ln≤20, r≤32, p≤16`, `ValueError/MemoryError` → `False`, `hmac.compare_digest`; `maxmem` 64 MiB при
потребности 32 MiB (`128·r·N` = 128·8·2¹⁵); семафор на loop — старый просто собирается GC,
в проде loop один. `users.py` 404 — см. C-1. `retention.pseudonymize_phones` и
`admin_user_service.list_users` фильтруют по `admin:%` — правильный критерий (W-1).

**Миграции:** одна голова; `ADD VALUE IF NOT EXISTS` отдельными `execute` — на PG16 в транзакции
допустимо, значения в той же миграции не используются; CHECK `phone NOT LIKE 'admin:%' OR
is_moderator`; сид 2200 + 600 = прежние 2800.

**Линтеры:** `ruff check` — чисто, `mypy app` — чисто.
