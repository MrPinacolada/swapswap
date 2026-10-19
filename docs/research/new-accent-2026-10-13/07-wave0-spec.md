# Спека волны 0 «Фундамент»

Версия 2, 19.10, после гейтов (business-analyst revise → учтено; senior-architect approve с правками → учтено;
security approve, 0 CRITICAL / 0 HIGH, MEDIUM → учтено). Основа: [`06-build-plan.md`](06-build-plan.md) §3, карта
нынешнего кода 19.10 (ссылки `файл:строка`), решения §8 плана. Шаги 1–2 согласованы с владельцем (19.10: Даром
после релиза просто 404, стена обновления, обувь вне цепочки и ≤ 3 вещей); шаги 3–4 на согласовании.

Что изменилось в v2 (коротко): миграции без `CONCURRENTLY` (в репо его сознательно нет) и в новом порядке — сводка
колоды первой, ε обнуляется ежедневно; у бесплатных два счётчика (открытия для стены, кредиты как предохранитель) и
растущий допуск за свои вещи; темп по неделям только у образов; списание бюджета пошагово в воркере, строка расхода
**до** вызова; кэш хранит список id шагов и категорию fashn; порядок списания бюджет → кошелёк D-55 → деградация для
образов тоже; `funding` и `plan` в строке расхода; маркер HMAC номера для бесплатных грантов; каркас подписок и
платежей достаточный для волны 6; лестница ослабления в доборе вещи магазина; события и колонки под метрики 04 §7;
стена: 0.1.0 тоже, 0.1.2 никогда, защита от опечатки в env; срок 3 недели.

## Шаг 1. Флаги и схема

### 1.1 Флаги

Бэк, `core/config.py`, рядом с `shop_feed_enabled` (:1612), все три в env **и бэка, и воркера**:

| Поле | Env | Дефолт | Что делает |
| --- | --- | --- | --- |
| `new_accent_enabled` | `NEW_ACCENT_ENABLED` | `False` | Гейт всех новых роутеров 2.0 (`/today`, `/style`, `/stars`, `/stylist`, `/me/entitlements`, `/billing/subscription`, `/users/me/fit`, …). Зависимость `require_new_accent_enabled` на `APIRouter(dependencies=…)` по образцу `require_shop_enabled` (`api/shop.py:84-95`): выключено → 404 `not_found`. Кроны 2.0, которые тратят деньги (рендер «Сегодня» при открытии, образ недели, пэкшоты магазинных вещей, выжимка памяти Нити), при `False` работают только по allowlist |
| `new_accent_user_ids` | `NEW_ACCENT_USER_IDS` | `""` | `users.id` через запятую → `frozenset[int]` в `field_validator` (мусор в env роняет старт, а не каждый запрос; парсинг как у `shop_disabled_connector_keys`). При `new_accent_enabled=False` новые ручки и кроны открыты только этим id; демо-логин сторов — отдельным флагом `new_accent_demo_enabled` и только на время ревью сборки 2.0, без своего фото тела (security). При `True` allowlist игнорируется. Настройки — `@lru_cache` singleton: смена = редеплой, это нормально |
| `darom_enabled` | `DAROM_ENABLED` | `True` | Флаг дня релиза. `False` → роутеры Даром закрыты `require_darom_enabled` на уровне `APIRouter` (они сейчас без `dependencies`: `items.py:65`, `deals.py:58`, `swipes.py:21`, `favorites.py:35`, `pickup.py:44`, чат сделок, жалобы на вещи), тот же 404 `not_found`, без переходного режима (владелец 19.10: покупок ноль, никого не ломаем, старые версии упираются в стену 1.3). **Не гейтятся:** `/ws` (общий с магазином и примеркой), `/users/me`, `/events` (офлайн-свопы остаются в 2.0), `/app/*`. Кроны `run_deal_timeouts`, `recompute_feed_scores`, `flush_signal_aggregates` (часть Даром), модерация вещей, нуджи и посты о сделках в боте — no-op |

Посевной токен CRM (`deps._seed_path_allowed`, :85-101): `_SEED_FORBIDDEN_PREFIXES += ("/stylist", "/today",
"/style", "/stars", "/me/entitlements")`, пути `fit` / `birth` в `_SEED_FORBIDDEN_PATHS` — в 2.0 у посева назначения
нет.

Строка `swap.startup`: в `logging_setup._log_effective_providers` (:161-177) сейчас нет ни одного флага ленты и
магазина; добавляем вторую строку `flags: shop_feed=… feed_signals=… feed_deck=… new_accent=… allowlist=N darom=…
min_supported=…`. Печатается и в API (`main.py:69`), и в воркере (`workers/worker.py:116`) — так ловится
расхождение env между ними (это уже случалось).

Мобилка, `src/lib/newAccent.ts` по образцу `shopFeed.ts` (:38-64): литерал `const NEW_ACCENT_RELEASE = false;`,
`NEW_ACCENT_DEV = __DEV__ && process.env.EXPO_PUBLIC_NEW_ACCENT === '1'`, экспорт `NEW_ACCENT`,
`isNewAccentOffError` (404 `not_found` = выключено, без тостов). Тест-замок на литерал
(`^const NEW_ACCENT_RELEASE = false;$`) как `onboardingGate.test.ts:22-23`; переворот в `true` — только в сборке 2.0
(волна 8). Экраны Даром в коде остаются до выпила, но при `NEW_ACCENT` недостижимы (навигация 2.0).

### 1.2 Схема: двенадцать миграций одной цепочкой

Голова на main сейчас `a9f2c4e7d1b3` (две ревизии D-184 поверх `7b3e9c1d5a24`; `alembic check` на main показывает дрейф: `ix_feedback_status` есть в модели и нет в миграциях, семь partial-индексов только в миграциях — выровнять первой ревизией волны 0), одна. Правила (architect): только добавление, nullable или
с `server_default`; **без `CONCURRENTLY` и `autocommit_block`** — в репо их сознательно нет (`b3c8d1e57a24:14-16`:
ломают атомарность ревизии), все новые индексы на новых или маленьких таблицах, обычный `CREATE INDEX` держит
`SHARE` миллисекунды; `ADD VALUE IF NOT EXISTS` в обычной транзакции, значение в той же ревизии не используется
(`b2d4f6081c37:8-9`); `CHECK` на `users` — `NOT VALID` + `VALIDATE CONSTRAINT`; на `shop_interactions` и `shop_views`
`CHECK` не ставим вовсе (расширение в волнах 4–6 = DROP+ADD со сканом большой таблицы), валидирует Pydantic; у
каждой ревизии рабочий `downgrade`; backfill только в m7 (`looks` маленькая: ≤ 20 на человека + 14 дней образов).
Порядок фиксирован, один владелец цепочки (линия А). Новых PG-enum не заводим: статусы и виды — `String` (+
`CheckConstraint` только на маленьких таблицах). FK `CASCADE` / `SET NULL` в m3–m10 — страховка на физический purge:
удаление аккаунта мягкое (`account_service.py:252-257`), реальный каскад — 3.8.

| # | Ревизия | Что |
| --- | --- | --- |
| m1 | `shop_feed_vertical` | **Первой**, вместе с m2: ε и позиции обнуляются через 14 дней, база колоды теряется ежедневно. По [`04`](04-feed-vertical-signals.md) §3 и §5: `shop_interactions` += `ui String(8) null` (`deck` / `vertical`; NULL = старый клиент = `deck`), `gesture String(12) null`, `source String(16) null`, `view_ms_total Integer null`, `returns SmallInteger null`, `exit String(8) null`, `photos_total SmallInteger null`, `info_kind String(16) null`; `shop_swipes_left` += `gesture String(12) null`; `shop_out_clicks` и `shop_out_intents` += `surface String(16) null`, `look_id BigInteger null` (мостик по поверхностям, KPI 05 §7). Новая `shop_views` (пролёты и повторные проходы, §5): `id`, `user_id FK SET NULL`, `product_id FK CASCADE`, `session_seq`, `visible_ms`, `gesture`, `returns`, `ui`, `created_at`; индекс `(created_at)` под ретенцию 90 / 14 дней (`POSITION_COLUMNS` не трогаем). Серверная часть 04 §3 (окно скрытия 3 дня, R1, лимит skip) — **волна 2**, здесь только схема |
| m2 | `feed_daily_stats` | Сводка без `user_id` (решение 9, `04` §6–§7): `day Date`, `ui String(8)`, `explore bool`, `depth_bucket String(6)` (`1-10` / `11-30` / `31-60` / `61+` / `all`), `page_seq SmallInteger`, `shows`, `hearts`, `skips`, `wardrobe`, `out_clicks Integer`, `dwell_fast_count Integer` (< 1,2 с), `dwell_ms_sum BigInteger`, `exhausted_shows Integer` (выдача кончилась, с фильтром), `exhausted_shows_nofilter Integer`; PK `(day, ui, explore, depth_bucket, page_seq)`. Строка уходов: `depth_bucket='all'`, `page_seq=0`, `ui='all'`, `explore=false` (в PK NULL нельзя); у уходов нет `explore` — отношение к ε по уходам недоступно, принято. Крон 3.10 + разовый backfill за 14 живых дней |
| m3 | `feature_usage_credits` | `feature_usage` (`models/feature_usage.py:51-73`) += `provider String(16) null`, `model String(48) null`, `credits SmallInteger not null server_default 0`, `part String(16) null` (`look` / `new_item` / `tryon` / `tryon_sign` / `video` / `onboarding` / `stylist` / `mood` / `packshot`), `period_key String(10) null`, `plan String(8) null` (тариф в момент вызова: `life` не отличает free от бывшего подписчика), `funding String(8) null` (`budget` / `d55` / `free` / `promo`: пересборка бюджета суммирует только `budget`), `cost_usd_micro BigInteger null`. Частичный индекс `ix_feature_usage_user_period_part (user_id, period_key, part) WHERE period_key IS NOT NULL`. Старые строки не бэкфиллим: нынешние пользователи получают свежие счётчики 2.0 (покупок ноль), деньги считают старые строки по режиму (2.1) |
| m4 | `subscriptions` | Новая `subscriptions` (достаточная для волны 6 без смены схемы, BA): `id`, `user_id FK CASCADE`, `plan String(8)` (`basic` / `pro`), `plan_next String(8) null` (даунгрейд со следующего периода), `status String(12)` (`pending` / `active` / `past_due` / `cancelled` / `expired`), `period_start`, `period_end timestamptz`, `budget_period_key String(10)` (стабилен при апгрейде: «бюджет Pro минус потраченное»), `cancel_at_period_end bool default false`, `cancelled_at timestamptz null`, `cancel_reason String(16) null`, `retry_count SmallInteger default 0`, `next_retry_at`, `grace_until timestamptz null`, `amount_kop Integer`, `channel String(8)` (`site` / `bot`), `provider String(16) default 'yookassa'`, `payment_method_id String(64) null` (токен рекуррента: **ни в одной `*Out`-схеме и CRM-DTO, в логах только `external_id`**), `autopay_consent_at timestamptz null`, `autopay_doc_hash String(64) null`, `external_id String(64) null unique`, `created_at`, `updated_at`. Частичный уникальный `uq_subscription_live_user (user_id) WHERE status IN ('pending','active','past_due')`. Новая `subscription_payments`: `id String(36)` (uuid, idempotence), `subscription_id FK`, `user_id FK`, `period_start`, `period_end`, `amount_kop`, `status String(12)`, `yookassa_id String(64) null unique`, `receipt_id String(64) null`, `refunded_kop Integer default 0`, `created_at` (продления и возвраты — не в `payments` D-55: там пакеты с `product_key` / `credits`). План пользователя = план живой строки, иначе `free` |
| m5 | `render_cache` | Новая `render_cache`: `id`, `user_id FK CASCADE`, `body_hash String(64)`, `model_id String(32)`, `generation_mode String(8)`, `prefix_key String(64)` (sha упорядоченного списка `(wardrobe_item_id, garment_key, fashn_category)` шагов: смена слота вещи TOP→DRESS при том же файле даёт другой кадр), `item_ids BIGINT[]` (упорядоченные id шагов — из sha кортежи не восстановить, а подборщику нужны), `steps SmallInteger`, `s3_key String(128)` (`tryon-cache/`, приватный бакет), `bytes Integer`, `created_at`, `last_hit_at timestamptz not null default now()` (иначе свип пропускает строки без единого попадания). Уникальный `(user_id, body_hash, model_id, generation_mode, prefix_key)`, индекс `(user_id)` и `(last_hit_at)` |
| m6 | `users_fit_birth` | `users` += `figure String(16) null`, `height_cm SmallInteger null`, `size_top`, `size_bottom`, `size_shoe String(8) null` (`unknown` = «не знаю», NULL = не заполнено), `birth_day`, `birth_month`, `birth_year SmallInteger null`, `sun_sign`, `venus_sign String(12) null`, `daily_on_me_enabled bool not null server_default true`, `own_items_added Integer not null server_default 0` (монотонный счётчик своих вещей: +1 в транзакции создания `WardrobeItem OWN`, удаление не уменьшает — от него растут бесплатные допуски, 2.2). `CHECK` (день 1–31, месяц 1–12, год 1900–2020, рост 120–220) как `NOT VALID` + `VALIDATE`. Сейчас в `users` ни одного такого поля нет |
| m7 | `looks_2_0` | `looks` (`models/look.py:27-114`) += `kind String(16) not null server_default 'manual'` (`manual` / `daily` / `week` / `onboarding` / `stylist` / `stars`, `CHECK` допустим), `reaction String(8) null` (`like` / `meh`), `reaction_reasons JSONB null`, `reacted_at timestamptz null`, `shop_slot_product_id FK shop_products SET NULL null` («к образу», §27 README), `video_key String(128) null`. Индекс `(user_id, kind, created_at)`. Backfill в той же ревизии: `kind='daily' WHERE daily_on IS NOT NULL` |
| m8 | `user_consents_2_0` | `user_consents` (`models/user_consent.py:18-60`) += `oferta bool null`, `doc_hash_oferta String(64) null`. **`age18` уже есть** (`:32`, рядом `tos` `:33`) — пишем в неё, дубль не заводим (security: две колонки на одну цель ломают доказательность журнала). Отзыв согласия (волна 7) = новая строка с флагом `false`. Повторное согласие существующих в день релиза = бамп `Settings.consent_version` (`config.py:295`) до `2.0`, механизм рассинхрона уже есть (`main.py:130-169`); экран — волна 1 |
| m9 | `stylist` | Новые `stylist_messages`: `id`, `user_id FK CASCADE`, `author_kind String(8)` (`user` / `nit` / `human` — живые стилисты следующего MVP), `kind String(16)` (`text` / `look` / `chips` / `system`), `text Text null` с `CHECK (octet_length(text) <= 8000)`, `payload JSONB null` с `CHECK (pg_column_size(payload) <= 65536)`, `client_msg_id String(36) null`, `status String(12)` (`queued` / `answering` / `done` / `failed`), `model String(48) null`, `created_at`; уникальный `(user_id, client_msg_id) WHERE client_msg_id IS NOT NULL` (идемпотентная отправка, коллизий между людьми нет), индекс `(user_id, created_at)`. `stylist_memory`: `user_id PK FK CASCADE`, `summary Text` (кап 8000), `facts JSONB` (кап 64 КБ), `last_message_id BigInteger null`, `updated_at`. Pydantic-капы волны 4 — поверх |
| m10 | `style_profiles` | Новая `style_profiles`: `user_id PK FK CASCADE`, `version SmallInteger`, `answers JSONB`, `palette`, `silhouettes`, `moods`, `avoid JSONB`, `animal String(24) null`, `words JSONB null`, `collage_key String(128) null`, `built_at timestamptz null`, `rebuilt_count SmallInteger default 0`, `updated_at`. Отдельно от `moodboard_applications` (лендинг, анонимно по cookie, своя ретенция) — ту не трогаем |
| m11 | `free_grants` | Новая `free_grants`: `phone_hmac String(64) PK` (HMAC по ключу рефералки `REFERRAL_PHONE_HMAC_KEY`, как `referral.py:63`), `granted JSONB` (`onboarding`, `openings`, `tryon`, `tryon_sign`, `mood` с датами), `first_user_id BigInteger null`, `created_at`, `updated_at`. Переживает удаление аккаунта: номер псевдонимизируется через 30 дней (D-32), и без маркера каждая перерегистрация давала бы новую «новенькую» за 120 ₽ (BA; `SIGNUP_BONUS` сегодня идемпотентен по `user_id`, не по номеру — `points_service.py:176-181`). Legal: хранение HMAC номера после удаления — та же конструкция, что у рефералки; в тексты юр-доков владелец вносит в конце |
| m12 | `deal_cancel_platform_shutdown` | `ALTER TYPE deal_cancel_reason ADD VALUE IF NOT EXISTS 'PLATFORM_SHUTDOWN'` (нативный enum, `models/deal.py:53-54`) в обычной транзакции, в этой ревизии значение не используется; `downgrade` — no-op. Нужен только дню релиза, но enum-значение должно существовать до кода `deal_service` волны 8 |

Что в схему **не** входит и почему: `erid` вещи магазина в образе — считается в ответе API из магазина, не хранится;
«регистрация без бонуса» — проверка `darom_enabled` в `auth_service` (3.5); бюджеты тарифа — в Valkey с пересборкой из
`feature_usage` (2.3); реестры (навигация, WS-события, ключи пушей, события аналитики) — модули кода, не таблицы (3.9).

### 1.3 Стена обновления для версий до 2.0

Сейчас `/app/version` (`api/app_version.py:41-76`) отдаёт только `latest` + `url`, а клиент (`lib/appUpdate.ts:68-80`,
`components/ui/UpdateBanner.tsx`) показывает закрываемую плашку. JS 2.0 старым сборкам не доедет
(`runtimeVersion = appVersion`, `app.json:10-17`), поэтому стена уезжает на старые линии **заранее** и ждёт сигнала:

- бэк: `AppVersionOut += min_supported: str = ""`, `Settings.app_update_min_supported` (`APP_UPDATE_MIN_SUPPORTED`,
  пусто = стены нет), валидатор формата `^\d+\.\d+\.\d+$`; **защита от опечатки** (security MEDIUM): если
  `min_supported` новее `latest`, сервер отдаёт `min_supported=""` и пишет ERROR — иначе один символ в env ставит
  незакрываемую стену всем, включая только что обновившихся, а снять её можно только редеплоем; отдаётся и из
  `/app/android-version`;
- мобилка: `decideUpdate` → `kind: 'wall'` только при `isNewer(min_supported, current) && !isNewer(min_supported,
  latest)`; полноэкранный экран без закрытия «Вышла SWAP 2.0. Обнови приложение, чтобы продолжить», кнопка ведёт
  **только** на константы `STORE_URL` (`appUpdate.ts:43-46`), не на `url` из ответа; проверка на холодном старте и
  при возврате из фона (как у жёсткого OTA 12.10); решение `wall` сохраняется в AsyncStorage и сбрасывается, когда
  `min_supported` пришёл пустым — авиарежим стену не снимает;
- линии OTA по `releasing.md:327-354`: **0.1.0, 0.1.1, 0.1.3, 0.1.4**; 0.1.2 OTA не получает никогда (`:338`) и
  остаётся с закрываемой плашкой по `APP_UPDATE_*`. Публикует владелец по `releasing.md` и `preflight --ota`;
- сборка 2.0 обязана поднять `version` в `app.json` до `2.0.0` (иначе стена-OTA прилетит и ей); в день релиза
  владелец ставит `APP_UPDATE_MIN_SUPPORTED=2.0.0` и `APP_UPDATE_*=2.0.0`;
- DoD: прогон старого бандла против `DAROM_ENABLED=false` на деве — что экраны `/items`, `/deals`, `/favorites` не
  падают на 404 в окне до применения OTA (проверено только для `/shop/*`, `isShopFeedOffError`).

### 1.4 Что проверить руками после m1–m12 на дев-базе

`alembic upgrade head` → `alembic downgrade a9f2c4e7d1b3` → `upgrade head` без ошибок; `alembic heads` = одна;
`feature_usage` и `looks` старые строки читаются прежним кодом (`money.py`, `daily_look_service`) без изменений;
`pytest tests/test_points_service.py tests/test_look*.py` зелёные на новой схеме.

## Шаг 2. Экономика: учёт кредитов, допуски тарифа, бюджеты, кэш цепочки

Зачем это в волне 0: без честного учёта мы не знаем себестоимость, без бюджетов подписку включать нельзя, а без
кэша цепочки Basic не сходится (05 §3: кэш обязателен, иначе 1,0 вызова на новый образ превращается в 2–3).

### 2.1 Честный учёт расходов

Сейчас: `FeatureUsage.calls` считает вызовы, а деньги (`money.py:209, :222, :306, :616-619`,
`money_monthly.py:786-800`) умножают вызовы на **один** кредит, хотя `tryon_generation_mode="balanced"` стоит два
(`config.py:695-698`). Отчёт «Деньги» занижает fashn вдвое. Правка:

- `services/fashn_credits.py`: единственная таблица `credits_for(mode, resolution)`: `fast 1 / balanced 2 / quality 3`
  при `1k` (владелец 19.10); для `2k` / `4k` значения снять со страницы цен fashn перед первым использованием
  (сейчас `tryon_resolution="1k"`). `packshot_credits` (`config.py:1932-1939`) и `_PACKSHOT_CREDITS` (:20) —
  через неё;
- `workers/look_tryon.py`: строка `feature_usage` **на каждый вызов и до `provider.run`** (`:333-335`), не в
  `finally` после: кредит уплачен по факту отправки (решение 12), а `CancelledError` или редеплой посреди
  20-секундного вызова (урок 25.08) не теряют строку; в `finally` досверка `calls_made > recorded`. Поля: `provider`,
  `model`, `credits`, `part`, `period_key`, `plan`, `funding`, `cost_usd_micro = credits × cost_fashn_credit_usd × 10⁶`.
  `period_key` и `plan` считаются **один раз на цепочку**: API кладёт их в аргументы задачи (тариф там уже
  читается для предпроверки), `run_daily_look_render` читает живую строку `subscriptions` одним SELECT по частичному
  индексу. То же в `api/tryon.py:296` (`tryon_feed`) и `workers/wardrobe.py:220` (пэкшоты). Своей транзакцией, под
  `try`: учёт не роняет цепочку;
- **все платные части пишут строки**, не только fashn: Нить (`part='stylist'`, единица — ответ, токены в
  `input_tokens` / `output_tokens`, `cost_usd_micro` по прайсу модели), мудборд (`gpt_image`, уже пишет токены —
  добавить `part='mood'`), видео (`part='video'`), вау на входе (`part='onboarding'`);
- `money.py` и `money_monthly.py`: fashn = Σ `credits × fashn_credit_rub`, где `credits > 0`; старые строки
  (`credits = 0`) — `calls × 2` для `tryon_feed` / `tryon_look`, для `daily_look` — 1, если у образа
  `rendered_on_preset`, иначе 2. `report().look_ok` (`:519-532`) считает все `LookItem`, включая сумки и аксессуары,
  которые в fashn не ходят, — заменить на сумму вызовов из `feature_usage`. Разрез по `plan` в отчёте — волна 6,
  колонка пишется с волны 0. Комментарий `config.py:1026` («один вызов = один кредит») исправить;
- цепочка короче (**владелец 19.10: ок**, отменяет решение 2026-07-24 из `services/look_tryon.py:8`): `FOOTWEAR`
  уходит из `_CHAIN_ORDER` (:35-41), обувь и сумка показываются пэкшотом рядом с кадром; в цепочке не больше **трёх**
  вещей (низ, верх или платье, верхняя): капы 4 → 3 в `wardrobe.py:840`, `:1549`, `money.py:311`. Экономия — до
  одного вызова на образ.

### 2.2 Тариф и допуски

`services/entitlements.py` — единственный источник того, что человеку положено. План: живая строка `subscriptions`
(`active` / `past_due`; `pending` = ещё `free`), иначе `free`. Числа по `05` v5.3, в коде константами с пометкой
`# 05 v5.3`, без env (меняются релизом вместе с офертой; `scripts/check_prices.py` в волне 6 сверяет их с текстом
оферты). Единицы: бюджет — в кредитах fashn, кошелёк D-55 — в вызовах (`spend` −1, `billing_service.py:337-364`);
счётчик на кнопке `tryon_left = credits // credits_for(mode)`.

| Что | free | basic | pro |
| --- | --- | --- | --- |
| Период (`period_key(user, part)`) | `life` для разовых; `reg+30d` для Нити; `reg+90d` для мудборда | 30 дней от оплаты, все части | 30 дней от оплаты, все части |
| Образ на ней: **открытия** (стена) | 2 + `min(own_items_added, 2)`, т. е. до 4; открытие = первый свежий рендер за `local_day` | каждое утро | каждое утро |
| Кредиты `look` (предохранитель у free, бюджет у платных) | 12 (4 утра × 2 кредита при холодном кэше + запас на 2–3 вызова) | 20, темпом по неделям | 32, темпом |
| Кредиты `new_item` (новая вещь на себе) | в `look` | 4, без темпа | 4, без темпа |
| Кредиты `tryon` (примерка из магазина) | 2 + 2·[`own_items_added` ≥ 3] | 8 (4 примерки), без темпа | 20 (10 примерок, целый образ из магазина), без темпа |
| `tryon_sign` (первый образ под знак на себе, 05 §4) | 2, раз в жизни | в `tryon` | в `tryon` |
| Нить, ответы | 5 за `reg+30d` (чипы бесплатно) | 60 за период, 61-й коротко | без потолка, техн. 60 в сутки |
| Видео образа недели | нет | 1 за период | каждую субботу |
| Мудборд | 1 сборка, пересборка раз в 90 дней | раз в 30 дней | раз в 7 дней |
| Образов на ней в день (кап по счёту) | 3 | 3 | 3 |
| Очередь рендера | обычная | обычная | первой (`queue_priority`) |
| Докупка D-55 | после бюджета | после бюджета | после бюджета |

Дневной мягкий потолок 05 §2.5 (≈ 0,5–0,7 вызова) **не реализуем**: его заменяет кап по счёту ≤ 3 образа в день плюс
недельный темп у `look`; решение записать в 05 §8. Допуск округляется до целых вызовов (кратно `credits_for`).

`schemas/users.py::Features` (Pydantic) и зеркальный TS-тип `Features` (`mobile/src/types`) определяются **в волне 0**,
иначе волны 1–4 разойдутся: `plan`, `period_end`, `look_left` (вызовов), `look_next_at` («покажу на тебе с…»),
`on_me_openings_left`, `wall`, `wall_tomorrow` (вечернее предупреждение накануне), `tryon_left`, `tryon_total`,
`tryon_sign_left`, `stylist_left`, `video_left`, `mood_rebuild_at`, `queue_priority`. Отдаётся блоком `features` в
`/users/me` и целиком в `GET /me/entitlements` (обновление после оплаты). Ответ `look/tryon` += `cached`,
`budget_state` (план §4). `/today` (волна 1) отдаёт `source: fresh | favorite | flatlay`. Клиент только показывает.

### 2.3 Бюджеты в Valkey

`services/budget.py`. Ключ `budget:{user_id}:{period_key}:{part}`. `take(user_id, part, credits)` — **в воркере,
пошагово**: после `storage.get(garment)` и перед `provider.run` (`workers/look_tryon.py:329-335`), так шаг, не дошедший
до провайдера, бюджет не тратит (симметрично строке расхода); число живых шагов известно только после поиска
префикса в кэше, поэтому в API — лишь предпроверка «осталось ≥ `credits_for(mode)`» без списания.

1. `EXISTS` ключа; нет — пересборка `SELECT SUM(credits) FROM feature_usage WHERE user_id, period_key, part AND
   funding='budget'` → `SET NX`. Гонка двух процессов даёт одну сумму.
2. Допуск `allowance(t)`: `life` и части без темпа (`new_item`, `tryon`) — весь потолок; `look` у платных —
   `min(total, ceil(total / 4) × (прошло недель + 1))`, округлённый до целых вызовов.
3. `MULTI`: `INCRBY credits`, `EXPIREAT period_end + 7 дней` (`life` — TTL 400 дней). Результат больше допуска →
   `DECRBY` и `BudgetExceeded(part)`; при `BudgetExceeded` один раз пересчитать SUM в Postgres и переписать ключ
   (`SET`, не `NX`) — закрывает «висящий» `INCRBY` после смерти процесса между `INCRBY` и `DECRBY`.
4. Флаш Valkey между `EXISTS` и `MULTI` — остаточный риск под техкапами, принят.
5. **Fail-closed** (security): Valkey недоступен → 503 `budget_unavailable`, не fail-open как `_limit` в `shop.py`;
   порядок всегда кап → бюджет, бюджет никогда не единственный замок.
6. Дневной кап образов: `budget:{user_id}:{local_day}:look_count` ≤ 3 по счёту; `local_day` по городу (3.3).

Порядок списания: техкап (`_enforce_day_bucket`, `tryon_daily_cap`) → бюджет части → кошелёк D-55 (`LOOK` для `look`
/ `new_item`, `TRYON` для `tryon` / `tryon_sign`; купленные пакеты обязаны тратиться, 05 §6) → для `tryon` 402
`no_credits`; для `look` / `new_item` деградация, не отказ: готовые образы на ней из `looks` с `reaction='like'` и
кадром (0 ₽; `render_cache` — промежуточные кадры, не источник) → раскладка вещами. Charge-токен задачи расширяется
значением `budget:<period_key>` (`:57-78`): иначе воркер при частичном провале вернёт D-55-кредит за бюджетный
прогон. Событие `budget_soft_hit{part}` раз за период (флаг в Valkey). Упавший у провайдера шаг бюджет
**списывает** (решение 12); возврат D-55-кредита при частичном провале остаётся (`_refund`, `:81-110`).

### 2.4 Кэш цепочки в `_process_look_tryon`

Сейчас промежуточные кадры живут только в памяти (`workers/look_tryon.py:346`), каждый новый образ — полная
цепочка. Правка:

- ключ префикса: `prefix_key(i) = sha256` упорядоченного списка `(wardrobe_item_id, garment_key, fashn_category)`
  шагов `1..i` (`garment_key` неизменяем, новый файл = новый ключ, байты читать не надо; до готовности вырезки
  используется оригинал, после — cutout (`wardrobe_service.py:1374-1384`), и образ, отрисованный до вырезки,
  промахнётся один раз — принято); `body_hash = sha256` байтов тела после `storage.get(body_key)`; `model_id =
  tryon_model_id`, `generation_mode`; в логах только `body_hash[:8]`;
- перед циклом: `SELECT s3_key, steps FROM render_cache WHERE (user_id, body_hash, model_id, generation_mode) AND
  prefix_key IN (k₁…kₙ) ORDER BY steps DESC LIMIT 1` → стартовый кадр, `last_hit_at = now`; `storage.get(s3_key)`
  упал → промах, `DELETE` строки, цепочка целиком. Шаги из кэша не ходят в fashn, бюджет и `feature_usage` не
  трогают;
- после каждого удачного шага, порядок строгий: PUT в S3 `tryon-cache/{uuid}.jpg` → `INSERT … ON CONFLICT DO NOTHING
  RETURNING id`; нет `id` (параллельная цепочка успела: образ дня под `_SLATE_LOCK`, ручная под `inflight_key`, они
  не пересекаются) → удалить свой объект сразу, не ждать свипа (это ПД). Своей транзакцией, ошибка — в лог, цепочку
  не роняет. Итоговый кадр кладётся под `tryon/` (как сейчас) и копией под `tryon-cache/`, чтобы
  `purge_orphan_tryon_composites` (`retention.py:849-907`, слушает только `tryon/`) не трогать; каскады 3.8 чистят оба
  префикса, отзыв трансграничного согласия — только `tryon-cache/` (подпись 19.10: итоговые кадры `tryon/` лежат в
  РФ, отзыв касается передачи за рубеж, D-123 держит кадры после смены фигуры, оферта п. 2.8–2.9 обещает результат
  в учётной записи). Частичный провал сохраняет удачные шаги;
- инвалидация `DELETE render_cache WHERE user_id` + объекты (строки в транзакции, объекты после commit, сироты
  добирает свип — как `account_service.py:313-320`): смена фото тела (`PUT /wardrobe/model`, `POST
  /wardrobe/model/photo`), отзыв `tryon_consent` **и `trans_border_consent`** (фактический гейт зарубежной передачи,
  `look_tryon.py:138`; гаснет через `auth_service.submit_consent:186-195` — хук там и в `consent_gate`), удаление
  аккаунта, DELETE фото тела (волна 7). Версия модели и режим сидят в ключе: смена `TRYON_MODEL_ID` промахивается
  сама;
- свой свип в `run_retention`: `last_hit_at < now − 14 дней` → объекты и строки; сироты в `tryon-cache/` без строки
  (грейс 24 ч) по образцу `purge_orphan_tryon_composites`. Срок 14 дней — в privacy (владелец, в конце);
- `outfit_service.generate(..., cached_prefixes: frozenset[tuple[int, ...]])`: API строит множество из `item_ids`
  строк пользователя одним SELECT; среди кандидатов с одинаковым погодным баллом впереди те, у кого длиннее
  совпадение (вторичный ключ `-cache_depth` в уже устойчивом `outfits.sort`, `outfit_service.py:≈418`). Ротация
  `_bag` и погода главнее, кэш не фильтрует;
- серверное событие `look_render_cache{hit_steps, total_steps, calls}` на каждый рендер; замер §7 плана: вызовов на
  образ ≤ 1,2 ко второй неделе на своих.

### 2.5 Тесты шага 2

`tests/test_fashn_credits.py` (таблица, пэкшот через неё); `tests/test_money*.py` (новые строки по кредитам, старые
по режиму, `look_ok` по вызовам); `tests/test_entitlements.py` (таблица 2.2, `period_key(user, part)`, рост допусков
от `own_items_added`, `Features`); `tests/test_budget.py` (темп только у `look`, кратность вызовам, пересборка только
`funding='budget'`, откат при переборе, пересчёт при `BudgetExceeded`, fail-closed, порядок кап → бюджет → кошелёк
→ деградация, charge-токен без ложного возврата D-55); `tests/test_look_tryon_cache.py` (самый длинный префикс,
категория в ключе, упавший `get` кэша = промах + `DELETE`, конфликт вставки удаляет свой объект, частичный провал
кэширует удачные шаги, инвалидация при смене тела и отзыве `trans_border`, свип); `tests/test_outfit_service.py`
(кэш как вторичный ключ, ротация не ломается, обувь вне цепочки, кап 3). `test_points_service.py` не трогается.

## Шаг 3. Сервисы фундамента

Всё ниже — бэк, без новых экранов; поведение нынешнего приложения не меняется, кроме отмеченных мест.

| # | Что | Где и как |
| --- | --- | --- |
| 3.1 | Гейты флагов | `api/deps.py`: `require_new_accent_enabled` (флаг, allowlist, демо-флаг; иначе 404 `not_found`) и `new_accent_allowed(user) -> bool` для крон; `require_darom_enabled` на `APIRouter(dependencies=…)` роутеров Даром (1.1) сейчас с дефолтом `True` (ничего не меняется), чтобы день релиза был одной переменной; `/ws`, `/users/me`, `/events`, `/app/*` без гейта. Кроны Даром в `workers/worker.py` обёрнуты проверкой флага. Посевной токен — запреты из 1.1 |
| 3.2 | `atomic` → `core/db.py` | Определение переезжает из `points_service.py:71-75` (без импортов моделей, `core/db.py` тянет только `config` — цикла нет); в `points_service` остаётся реэкспорт, импорты `auth_service`, `chat_service`, `deal_service`, `referral_service`, `promo_service` переводятся на `core.db` |
| 3.3 | `local_day` | Карта 31 города `shop_saved_push.CITY_TZ` (:72-104) переезжает в `services/geo.py` как `city_tz`, рядом `local_now(city: str \| None, now)` и `local_day(city, now)`: `geo.py` остаётся без единого импорта из `app`, фолбэк Москва без `push_service` (`shop_saved_push.py:107-112` сейчас падает в него); `shop_saved_push` и `api/shop.py:668` читают оттуда. **Меняется поведение:** дата образа дня (`api/wardrobe.py:1123`, `:1249`) становится местной вместо UTC; в 00:00–03:00 МСК местная дата обгоняет UTC у всех городов, в день переключения возможен один лишний образ — принято. Тихие часы пушей остаются на московской карте (`push_service._CITY_TZ`) |
| 3.4 | Добор вещи магазина (§27 README) | `services/catalog_fill.py` на кирпичах `shop_look_card` (`_transient` :136, `_saved` :152, `_picks` :173): `fill(session, user, items, conditions, *, missing_slot, surface, limit=1, exclude_ids) -> list[ShopProduct]` — лестница ослабления: строго (сохранённое → размер из мерок → палитра стиль-профиля → вкус `UserStoreTaste`) → без палитры → без вкуса → безразмерные категории (сумка, аксессуар, обувь без размера, если мерок нет или `unknown`) → пусто. Только в наличии; смахнутое влево никогда; `exclude_ids` — антиповтор вчерашнего; Нити нужно `limit` 1–3. Результат в `Look.shop_slot_product_id`; в `LookItem` временные вещи не создаются (FK на шкаф); при открытии наличие проверяется заново. Пусто → образ без слота и событие `catalog_fill{result: none, reason: size \| stock \| palette}`; KPI «доля системных образов со слотом» ≥ 95 %, слово «всегда» в README §27 заменить на эту цель. На ней рендерится только если закрывает слот скелета и у товара есть пэкшот (волна 2); иначе плашка «К образу» |
| 3.5 | Регистрация без бонуса и маркер грантов | `auth_service`: `SIGNUP_BONUS` только при `darom_enabled=True` (баллы — метрика Даром); поля бонуса в ответах остаются со значением 0. `services/free_grants.py`: `claim(phone_hmac, kind)` под `ON CONFLICT` — проверяется перед выдачей вау на входе, открытий, бесплатной примерки, сборки мудборда; перерегистрация после удаления не даёт второй «новенькой» (m11) |
| 3.6 | Мерки и дата рождения | `services/fit_service.py`: `set_fit(user, figure, height_cm, sizes)` и `set_birth(user, day, month, year \| None)` с валидацией Pydantic (`schemas/users.py`); знаки Солнца и Венеры — `services/stars.py` (`astronomy-engine` MIT 2.1.19, эклиптика даты; без года — только Солнце по таблице границ) в `users.sun_sign` / `venus_sign`. Младше 18 — не сохраняем (422 `too_young`). `own_items_added` +1 в транзакции создания `WardrobeItem OWN` (`wardrobe_service`). Аналитика: `_FORBIDDEN_PROP_KEYS` (`analytics.py:36-57`) += `birth_day`, `birth_month`, `birth_year`, `height_cm`, `size_top`, `size_bottom`, `size_shoe`, `sun_sign`, `venus_sign` и подстрока `birth` — условие legal «дата в аналитику не уходит» не должно держаться на дисциплине схем. Ручки — волна 1 |
| 3.7 | Согласия | `auth_service.submit_consent` (:159) принимает `age18` (существующая), `oferta` и хэш оферты (`legal_service.document_hash`), снимок на `users` не расширяем; `consent_gate(user, purpose)` — единая **fail-closed** проверка перед любым зарубежным вызовом (`tryon`, `stylist`, `mood_generation`): сейчас это разрозненные `if` по `tryon_consent` / `trans_border_consent`; при `trans_border=false` — хук очистки `render_cache` (2.4). Бамп `consent_version` → `2.0` не здесь, в день релиза |
| 3.8 | Каскады удаления | Удаление мягкое, FK не срабатывают — явные `DELETE` в `account_service.delete_account` в той же транзакции: `render_cache` (строки; объекты обоих префиксов после commit), `stylist_messages` / `stylist_memory`, `style_profiles` (+ объект коллажа), **`shop_views`** (иначе лог просмотров с `user_id` живёт 90 дней после удаления, тогда как `ShopInteraction` чистится сразу, `:200`), живая `subscriptions` → `cancelled` (`cancel_reason='account_deleted'`; автосписание останавливается в волне 6), обнуление мерок, даты, знаков, `own_items_added` не трогаем (маркер — в `free_grants`); `feature_usage.user_id` уже SET NULL. Сервисная `drop_tryon_photo(user)` (фото тела + кэш) — ручка в волне 7 |
| 3.9 | Реестры и allowlist аналитики | Реестры как модули с секциями по волнам, один владелец (линия А), чтобы волны 1–4 не дрались за один файл: `services/analytics_events.py` (события 2.0, приложение А) → подключается в `CLIENT_EVENT_ALLOWLIST` (:306), `CLIENT_SCREENS` (:685), `CLIENT_PROP_SCHEMAS` (:973); `ws/events.py` (имена `stylist:*`, `today:*`, `mood:*`); `services/push_copy_2_0.py` (ключи и тексты по волнам); `mobile/src/navigation/registry.ts` (экраны 2.0 за `NEW_ACCENT`). Серверные события `budget_soft_hit`, `look_render_cache`, `catalog_fill`, `subscription_paid` / `renewed` — через `analytics.emit`. `feed_view` — без миллисекунд и порядковых номеров (бакеты), как `dwell_ms` на сервере (`api/analytics.py:405-409`): join-ключ псевдоним → человек закрыт 25.09, не открываем заново. Владелец `outfit_service` на волны 1–4 — линия А; точка расширения слагаемых для стиль-профиля (`score_hooks`) закладывается здесь |
| 3.10 | Сводка колоды | `workers/feed_stats.py`: крон 03:30 МСК за вчера → `feed_daily_stats` (m2): показы = `shop_interactions` с `dwell_ms ≥ 500`, разрез `ui` (NULL → `deck`), `explore`, бакет глубины по `deck_position`, `page_seq`; сердца / крестики / в шкаф по `outcome`; `dwell_fast_count` (< 1200 мс), `dwell_ms_sum`; `exhausted_shows` по признаку конца выдачи (с `scope_fixed` и без); уходы — `shop_out_clicks` по дню строкой-сентинелом. Идемпотентно (`ON CONFLICT DO UPDATE`), разовый backfill за 14 живых дней сразу после m1–m2, пересчёт за дату скриптом. Отчёт в CRM — не сейчас |
| 3.11 | Стена обновления | §1.3: `AppVersionOut.min_supported`, `Settings.app_update_min_supported` с валидатором и защитой от опечатки; мобилка `decideUpdate` + экран `UpdateWall` на холодном старте и возврате из фона, только `STORE_URL`, решение в AsyncStorage; тест-замок на литерал `NEW_ACCENT_RELEASE` |

Приложение А, события 2.0 (`services/analytics_events.py`, имена зеркалятся в `mobile/src/lib/analytics`, менять
только парой; пропсы плоские и короткие, без миллисекунд у `feed_view`):
`onboarding_step {step}`, `onboarding_photo {ok, reason}`, `reveal_shown {kind}`, `reveal_reaction {reaction, reasons}`,
`today_open {open_count, cached, source}`, `look_shown {kind, has_shop_slot}`, `wall_shown {trigger, open_count,
plan}`, `wall_dismissed {trigger}`, `tryon_counter_shown {left, total, surface}`, `new_item_rendered {reserve,
own_item_n}`, `look_reaction {kind, reaction}`, `video_played {kind}`, `push_primer_shown {trigger}`, `feed_view
{bucket, gesture, source}` (04 §5, без `ms`), `shop_swipe_left {gesture}` и `shop_out {surface}` (события есть, добавляется
проп), `stylist_open {entry}`, `stylist_send {kind}`, `stylist_answer {model}`, `stylist_report`, `mood_step {step}`,
`mood_built`, `mood_refine {kind}`, `stars_set {has_year}`, `stars_tryon`, `subscription_wall {trigger, plan}`,
`subscription_start {plan}`, `subscription_cancel`, `fit_set`, `consent_renewed`; серверные: `budget_soft_hit {part}`,
`look_render_cache {hit_steps, total_steps, calls}`, `catalog_fill {result, reason, surface}`, `subscription_paid
{plan}`, `subscription_renewed {plan}`.

## Шаг 4. Порядок, DoD, подписи

Порядок внутри волны (линия А на бэке; стена 3.11 и каскады 3.8 — отдельным потоком, можно параллельно): **m1–m2 +
крон 3.10 + backfill первыми** (данные колоды теряются ежедневно) → флаги (1.1, 3.1) → m3–m12 → учёт (2.1) →
`entitlements` + бюджеты (2.2, 2.3) → кэш цепочки (2.4) → добор из каталога (3.4) → `atomic`, `local_day`, бонус и
маркер (3.2, 3.3, 3.5) → мерки, согласия (3.6, 3.7) → реестры и allowlist (3.9) → каскады (3.8) → стена (3.11, OTA
на старые линии — владелец). Ветка `feat/new-accent`, коммиты — владелец. Срок **3 недели** (BA: две нереальны при
таком составе).

Готово, когда:

1. `alembic upgrade head` / `downgrade a9f2c4e7d1b3` / `upgrade head` чистые на дев-базе, `alembic heads` = 1;
2. тесты §2.5 плюс `tests/test_catalog_fill.py` (лестница, `exclude_ids`, событие), `test_fit_service.py`,
   `test_stars.py`, `test_free_grants.py` (перерегистрация), `test_consents.py` (`consent_gate` fail-closed, хук
   очистки), `test_account_delete.py` (все каскады 3.8, включая `shop_views` и подписку), `test_feed_stats.py` (сводка
   и backfill), `test_app_version.py` (`min_supported`, защита от опечатки), `test_analytics_forbidden_keys.py`,
   `test_settings_allowlist.py` (мусор роняет старт), мобильные `appUpdate.test.ts` (стена, `STORE_URL`, AsyncStorage)
   и замок `newAccent.test.ts` — зелёные; `ruff`, `mypy`, `tsc`, `jest` чистые; полный `pytest` и
   `./scripts/preflight.sh --backend` — владелец;
3. старый бандл 0.1.4 против `DAROM_ENABLED=false` на деве: экраны `/items`, `/deals`, `/favorites` не падают;
4. на проде за флагом на своих (allowlist) неделю: `look_render_cache` даёт ≤ 1,2 вызова на образ, учёт кредитов в
   `feature_usage` сходится с журналом fashn ± 1 кредит, бюджеты пересобираются после сброса ключа, сводка колоды
   наполняется ежедневно;
5. подписи: **tester** и **security-reviewer** на диффе волны (ключи бюджета без гонок и fail-closed, `tryon-cache/`
   приватный и чистится по обоим префиксам, allowlist по id не обходится заголовком, `consent_gate` перед каждым
   зарубежным вызовом, стена не обходится и не ставится опечаткой, запрещённые ключи аналитики); **HARD RULE #5** —
   полный прогон по main до старта линии (последний 24.09), открытые HIGH августа сверены;
6. гейты до кода — **пройдены на v2**: business-analyst (revise → учтено), senior-architect (approve с правками →
   учтено), security (approve, MEDIUM → учтено). PM по волне 0 не нужен — продуктовых решений здесь нет, все сняты в
   плане §8 и 19.10.

### Поток правок по прогону HR5 от 19.10 (D-185), в DoD волны 0

Отдельным потоком линии А, без гейтов (это багфиксы без смены контракта), каждая со своим тестом:
`mark-published` принимает только ссылки своего канала и пишет id сообщения в аудит, `remove` не зовёт
`deleteMessage` для помеченных вручную; `_BRAND_TAIL_RE` 2MOOD → линейный `strip_brand`, `parse_int` на остатке;
`workers/moderation.py` читает `trans_border_consent` перед вызовом (до `consent_gate` 3.7); удаление объектов при
`REJECTED` по причинам «человек / запрещёнка» и takedown, `photos=[]` для `gone` в избранном; окно на текстовый
чат сделки; аудит просмотра транскрипта, фото гардероба и аватаров в CRM по образцу `MOODBOARD_PHOTO_VIEW`;
`actor_props_violation` всегда и рекурсивный денилист ПД; маскировка `?q=` в access-логе; часовое окно и потолок
`MAX_ANSWERS_CHARS` у анкеты мудборда; повтор устаревшего refresh не бампает `token_version` живой семьи; аудит и
`moderator_id` на разрешении споров; `PATCH /admin/notify-targets` под те же гарды, что DELETE; блок-лист без
скрытых профилей и операторов + окно на block; лимит на профильные чтения и `GET /items/{id}`, там же блоки и
`public_hidden`; `transaction_per_migration=True` в `alembic/env.py` и ревизия выравнивания дрейфа (первой).

## Ход сборки линии А

**19.10, заход 1** (владелец: код пишу сам, не агентами; всё в рабочем дереве `feat/new-accent`, без коммитов).

Сделано, с тестами (затронутые сьюты зелёные, ruff / mypy / tsc / eslint чисто):

- §1.1 / §3.1 флаги: `NEW_ACCENT_ENABLED`, `NEW_ACCENT_USER_IDS` (мусор → пустой allowlist и
  error, без падения старта — громко, но не фатально, по правилу проекта), `NEW_ACCENT_DEMO_ENABLED`,
  `DAROM_ENABLED`; `core/flags.new_accent_open`, `require_new_accent_enabled`, `require_darom_enabled`
  на `items`, `deals` (с чатом), `swipes`, `pickup`, `points`, `promo`, сердце и список вещей в
  `favorites`, `/users/{id}/items`; `/favorites/all` при выключенном Даром отдаёт только товары;
  кроны Даром за `_darom_only` (имена кронов прежние); строка `flags:` в `swap.startup`; запреты
  посевному токену.
- §1.3 / §3.11 стена: `min_supported` в `/app/version` и legacy-адресе, защита от опечатки
  (стена новее `latest` → пусто + error), формат `X.Y.Z`; мобилка — `decideWall`, `UpdateWallHost`
  в корне после `OtaReloadHost`, решение в AsyncStorage, кнопка только на `STORE_URL`, тап
  `update_wall` в allowlist; `lib/newAccent.ts` с тестом-замком.
- §3.2 `atomic` → `core/db` (реэкспорт в `points_service`). §3.3 `geo.CITY_TZ`, `local_now`,
  `local_day`; образ дня по местной дате. §3.5 бонус за регистрацию только при `DAROM_ENABLED`,
  «новичок» из RETURNING вставки. §3.6 ключи мерок, даты и знаков запрещены в props аналитики.
- Поток HR5: 2MOOD (линейный хвост бренда, `parse_int` на остатке), автопостинг (ссылка только на
  свой канал, id в аудите, отмеченное вручную бот не удаляет), повтор refresh бампает только живую
  семью, выключение адресата ops-алертов только супер-админу и не последнего, блок-лист без
  скрытых профилей и операторов + окно 30/ч, форма props аналитики при любом режиме, значения
  query вырезаются из access-лога. H-1 и `ActiveUser` на вещах — раньше, в том же дереве.

Не делается и почему:

- HR5 по линии Даром (повторная модерация при отозванном согласии, фото снятых вещей, чат без
  лимита, аудит споров, лимит `GET /items/{id}`): правки этой ветки доедут до прода только с
  релизом 2.0, где Даром уже закрыт — чинить нечего.
- Анкета мудборда (часовое окно, потолок `answers`) и аудит просмотров ПД в CRM: код анкеты в ветке
  старше, чем в `main`, а новые значения аудита — это `ALTER TYPE admin_audit_action`, то есть
  миграция. Ждут вливания `main` и цепочки миграций.

Ждёт решения владельца: влить `main` в `feat/new-accent` (в `main` две миграции D-184 и сильно
поменялись автопостинг, мудборд, `enums.py`, `worker.py`, `config.py`). До этого миграции m1–m12
и правки в пересекающихся файлах не начинаю.

**19.10, заход 2.** Владелец: влить `main` — да (коммит дерева `adb3bbd «upd»`, merge `843ce66`,
конфликты в `worker.py` и `DECISIONS.md` разобраны); перебор кода входа живёт на проде до релиза
2.0, отдельного патча на `main` не надо.

- Дрейф схемы закрыт без миграции: семь частичных индексов из старых ревизий описаны в моделях,
  у `feedback.status` снят `index=True` (его покрывает `ix_feedback_status_id`); `alembic check`
  чистый. `alembic/env.py`: `transaction_per_migration=True`.
- Ревизии волны 0 `5e82ae606297` → `027589e52391` (двенадцать, поверх `a9f2c4e7d1b3`), модели —
  `app/models/new_accent.py` + колонки в существующих. На чистой базе: вверх, вниз до
  `a9f2c4e7d1b3`, снова вверх, `alembic check` без расхождений, CHECK на `users` провалидированы.
  Отличие от спеки: в `shop_out_clicks` только `surface`, без `look_id` — образ знает человека,
  и клик снова сводился бы с ним (D-183); `look_id` лёг в `shop_out_intents`.
- После enum-ревизии дописан аудит: переключение адресатов ops-алертов (`NOTIFY_TARGET_TOGGLED`),
  просмотр фото шкафов в CRM (`WARDROBE_PHOTO_VIEW`, одна строка на страницу отчёта).
- Анкета мудборда: часовое окно сохранений 300, повторное сохранение того же ответа строку не
  переписывает. Потолок `answers` (100 тыс. символов) не снижал: реальный максимум анкеты v2.4
  не проверен, а ложный 422 на живом ответе дороже.
- §2.1 сделан: `config.FASHN_CREDITS_1K` — одна таблица (пэкшот, шаг цепочки, примерка из ленты),
  `services/fashn_credits.credits_for` / `cost_usd_micro`. Воркер цепочки пишет строку расхода на
  каждый вызов ДО вызова (провайдер, модель, кредиты, часть `look`, источник оплаты), остаток
  досверяется в `finally`; отмена посреди вызова строку не теряет (тест). Примерка из ленты и
  пэкшоты пишут кредиты. «Деньги»: `Rates.tryon_credits` / `tryon_call_rub`, примерка по режиму,
  шаги образов — из журнала (старые строки по режиму, образ дня на фигуре — по дешёвому),
  сетка «Фичи» — по режиму примерки. Обувь вне цепочки, кап 3. Тесты денег обновлены под честный
  счёт (вызов balanced — два кредита); бэкфилл истории остался на прежнем капе 4.
- §3.10 сводка колоды: `workers/feed_stats.py`, крон 00:33 UTC, московский день, сентинел уходов и
  «выдача кончилась» (`client:deck_end`, без деления на фильтр — у колоды его нет), первый запуск
  на пустой таблице добирает 14 дней.
- §3.8 каскады: кэш рендера (строки и объекты), тред и память Нити, стиль-профиль с коллажем,
  `shop_views`, живая подписка → `cancelled`, мерки и дата обнуляются.
- §3.6 часть: `own_items_added` +1 атомарным UPDATE при добавлении своей вещи (удаление не
  уменьшает).
- §3.7: `services/consent_gate.foreign_allowed` (fail-closed) в цепочке, примерке из ленты,
  примерке образа и детекте; снятое трансграничное согласие чистит кэш рендера, смена своего фото
  — тоже.
- §3.5: `services/free_grants` — маркер и счётчики по HMAC номера на `PHONE_HASH_SALT` (не на ключе
  рефералки: тот может быть пустым и выключать рефералку, а маркер выключаться не должен).
- §2.2: `services/entitlements` (числа 05 v5.3, периоды, темп только у образа, кратность вызовам),
  `services/entitlements_view` + схема `Features`; `GET /me/entitlements` за гейтом 2.0, поле
  `features` в `/users/me` только тем, кому 2.0 открыт. Утра на ней у бесплатных считаются по
  номеру (`free_grants.openings_used`), не по аккаунту.
- §2.3: `services/budget` — ключ в Valkey, пересборка из журнала только по `funding='budget'`,
  откат и разовый пересчёт при переборе, fail-closed (503).
- §2.4: `services/render_cache` (ключ префикса, поиск самого длинного, запись кадра с удалением
  своего объекта при конфликте, очистка, свип в ретеншне); воркер стартует с кэша и пишет каждый
  удачный шаг, перечитав согласие; подборщик и слейт образа дня предпочитают при равной погоде
  то, что дешевле дорисовать; поток 2.0 (`budget_ctx`) списывает бюджет пошагово.
- §3.4: `services/catalog_fill.fill` — лестница (сохранённое → вкус → свежее, всё в её размере →
  безразмерное → пусто с причиной `size` / `stock`), смахнутое влево и вчерашнее исключены.
  Палитра встанет в волне 3. Мерки — коды шкалы D-52 (`APPAREL_44`), колонки расширены до 16.
- §3.6: `services/stars` (`astronomy-engine==2.1.19`, полдень UTC, без года — календарь рубрики
  «Звёзды» канала), `services/fit_service` (фигура из пресетов, рост 120–220, коды размеров или
  `unknown`; младше 18 не сохраняется).
- §3.9: 27 событий клиента 2.0 в allowlist с закрытыми схемами и примерами payload в тесте-зеркале,
  экраны 2.0 заранее; TS-зеркало `Features` в мобилке. Пустые реестры WS / пушей / навигации не
  заводил: в них нечего класть до волн, которые их наполнят.
- Не сделано в волне 0 и перенесено: «неделя на проде за флагом на своих» (DoD п. 4) возможна
  только после вливания ветки в `main` — по решению владельца это в конце, поэтому замер
  «≤ 1,2 вызова на образ» и сверка с журналом fashn переезжают в предрелизную проверку.
- Подписи: tester и security на диффе волны 0 запущены 19.10.

**19.10, заход 3: правки по подписям.** Tester: «wave can be closed», BLOCKER нет, два MAJOR. Security:
revise (один HIGH, три MEDIUM, девять LOW). HIGH и MEDIUM закрыты во втором заходе, остальное здесь.

- Tester MAJOR-1: мобильное зеркало цепочки — порядок `BOTTOM → TOP → DRESS → OUTERWEAR` и кап 3
  переехали в `mobile/src/lib/wardrobe.ts` (`TRYON_CHAIN_ORDER`, `TRYON_CHAIN_MAX`), подсказка «до 3
  вещей, обувь не считается», тест `tryonChain.test.ts` читает `look_tryon._CHAIN_ORDER` и
  `wardrobe_tryon_chain_max_garments` из исходника бэка.
- Tester MAJOR-2 и security L-3: кэш кадров только тем, кому 2.0 открыт; кадры с разового фото
  `tryon-src/` (ручная примерка, D-37) в кэш не пишутся; у оплаченного прогона (D-55 или квота)
  последний шаг рисуется всегда, полное попадание бесплатно только образу дня и потоку бюджета 2.0.
  Отступление от §2.4: отзыв трансграничного согласия чистит только кэш, итоговые кадры остаются
  (причины — в §2.4).
- Tester MINOR: образ дня пишется с `kind='daily'`; «рендеров впустую» — `count(distinct ref_id)` и
  граница «сутки назад» вместо UTC-полуночи (окно показа местное); добор из каталога не кладёт
  вторую сумку; `reveal_reaction {reasons}`, `shop_swipe_left {gesture}` в схеме,
  `look_render_cache` событием через `analytics.emit` без человека; строка расхода примерки из
  ленты — своей транзакцией до вызова, `ref_id` после успеха; тест стены не зависит от порядка;
  устаревшие комментарии. Гонка OTP из MINOR-1 воспроизводилась на первой версии правки H-1, на
  текущей запрос с верным кодом после замка отклоняется.
- Security LOW: L-2 согласие перечитывается в транзакции вставки кэша; L-4 `figure` в денилисте;
  L-5 ревизия `a0b26751bbf3` (m13) проставляет `marked_manually` по журналу аудита; L-6 кусок query
  без `=` маскируется целиком; L-7 демо-логин 2.0 примеряет только на готовой фигуре, подпути мерок
  и даты закрыты посеву префиксом; L-8 «не последний адресат» под `FOR UPDATE`; L-9 — в плане дня
  релиза (06 §6).
- Тесты на пробелы из отчёта тестера: конфликт вставки в кэш, отзыв согласия до вставки, смена
  фото тела чистит кэш, полное попадание, строка аудита `NOTIFY_TARGET_TOGGLED`, тот же ответ
  анкеты не переписывает JSONB, вторая сумка. Компонентного теста `UpdateWallHost` нет: стену
  владелец смотрит на симуляторе.
- Открыто и перенесено:
  - security L-1 (пересборка бюджета `SET` без NX может стереть INCR параллельной цепочки, перерасход
    до шага) — волна 1, когда у бюджета появятся вызывающие;
  - проп `surface` у серверного `shop_out` и запись `gesture` / `surface` в таблицы — волна 1, вместе
    с ручками ленты 2.0; событие `catalog_fill` — с первым вызывающим добора;
  - поверхности Даром без гейта (tester MINOR-11): `/users/{id}/public` с рейтингом Даром, добавление
    вещи из ленты Даром в шкаф, `/referrals` с наградой баллами, отправка уже одобренных постов о
    сделках (`autopost_tick` / `autopost_send`) — волна 8 (выпил);
  - DoD п. 3, старый бандл 0.1.4 против `DAROM_ENABLED=false`, — прогон на симуляторе у владельца.
- Прогоны: затронутые сьюты бэка 1182 зелёных, ruff и mypy по `app` чисто; миграции на скретч-базе
  вверх, вниз на одну, вверх, `alembic check` чистый, голова `a0b26751bbf3`; мобилка — tsc, eslint,
  jest по `lib` и гардеробу (1207) зелёные.

**Подписи волны 0, 19.10: обе есть.** Tester — «wave can be closed» (BLOCKER нет, оба MAJOR закрыты в
заходе 3). Security, повторная проверка — **approve**, 0 CRITICAL / 0 HIGH: стенды H-1 со сдвигом дают
ровно 5 сравнений на код. Замечание повторной проверки закрыто сразу: кадр в кэш не встаёт, если своё
фото сменили посреди шага (сверка `tryon_model_key` с телом прогона в той же блокировке). Перенесено в
волну 1 по вердикту security:
- H-1, остаток LOW: возврат попытки `DECR` может увести счётчик в −1, если новый код выпущен посреди
  потока догадок (стенд: до 7–9 сравнений на свежий код, ≈ 0,27 % в сутки на 4-значный код).
  Заменить связку INCR / GET / DECR одним Lua-скриптом без `DECR`;
- M-3 и L-1 — путь бюджета, к которому пока никто не подключён;
- решение «итоговые кадры `tryon/` при отзыве трансграничного согласия остаются» — записать в privacy
  вместе с остальными юр-правками в конце 2.0 (06 §6).
