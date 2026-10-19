# HARD RULE #5 — еженедельный прогон tester, 2026-10-19

**Цель:** `main` @ `0de79ea` («upd», 2026-10-18). Рабочее дерево сессии — `feat/new-accent` @ `be95d7f`;
оно расходится с `main` по коду (118 файлов: backend 71, mobile 12, landing 35; main на 6 коммитов
впереди точки ветвления), поэтому все прогоны сделаны в отдельном detached-worktree `main`
(`scratchpad/hr5/main-wt`), ветка сессии не переключалась, файлы репозитория не менялись.
Lock-файлы четырёх проектов идентичны между веткой и `main` → `node_modules` переиспользованы
symlink'ом, backend-venv собран `uv sync --locked` в worktree.

**Skill `engineering-skills:senior-qa` загружен и применён.** Что из него пошло в дело: (1) матрица
«флоу → тест-ID» ниже собрана по его схеме coverage-gap analysis (pytest `--collect-only` как
источник test-ID, без второго прогона против общей БД); (2) принцип «фикстуры вместо живых
провайдеров» сверен с `backend/tests/conftest.py` — все четыре внешних интеграции заглушены на
singleton'е настроек плюс общий гард `_no_live_network` на `httpx.AsyncHTTPTransport`
(conftest.py:215-243), то есть прогон не делает платных вызовов по построению; (3) Playwright/MSW/Jest
scaffold-паттерны skill'а для этого репозитория неприменимы (Next.js/React-веб нет: RN-мобилка с
jest только на чистых TS-функциях, Vue-лендинг и Vue-CRM без E2E), визуальный грид «PAGES ×
VIEWPORTS» в этом проекте не заведён и в задачу недельного прогона не входил.

Security-линия: **вердикт security-reviewer ожидается от четырёх параллельных линий**, здесь не
вызывался (по условию задачи).

---

## 0. Окружение прогона (факты, не находки)

| Что | Как было |
|---|---|
| Postgres | conftest по умолчанию `postgresql+asyncpg://bob@localhost:5432/swap_test` → Homebrew PG 16.13 (на `*:5432` ещё висит docker-postgres, но `localhost` резолвится в Homebrew первым). `TEST_DATABASE_URL` в `.env` не задан. |
| Valkey | контейнер `swap-dev-valkey-1` **не поднялся**: порт 6379 занят локальным `redis-server` (PID 593) и контейнером `crm-redis`. Тесты ходили в локальный Redis на 6379 — протокол тот же, на результат не влияет (D-16 — про прод-лицензию). |
| Minio | поднят (9000/9001). |
| Внешние вызовы | `NEURO_PROVIDER` → stub, `TRYON_PROVIDER` → disabled, bg-removal → stub, погода → stub (всё autouse-фикстурами), живая сеть запрещена гардом. Платных вызовов не было. |
| Прогонов pytest | ровно один (`uv run pytest -q`), параллельных не было. |

---

## 1. Счётчики по сторонам

| Сторона | Шаг | Результат |
|---|---|---|
| backend | `ruff check .` | **чисто** |
| backend | `mypy app` | **чисто**, 309 файлов |
| backend | `alembic heads` | **один head** `a9f2c4e7d1b3` |
| backend | `alembic upgrade head` на свежей БД (`swap_hr5_mig`, вся цепочка одним прогоном, как в CI) | **прошёл** до `a9f2c4e7d1b3` |
| backend | `alembic check` (модели vs накаченная схема) | **FAILED** — дрейф, см. §3.2 |
| backend | `pytest -q` (3546 собрано) | **2 failed, 3541 passed, 3 skipped**, 311 warnings, 679.75 s (11:19), exit 1 — см. §1.1 |
| mobile | `npm run lint` | **0 errors**, 17 warnings (`import/first` в `__tests__`, `array-type`) |
| mobile | `tsc --noEmit` | **чисто** |
| mobile | `jest --silent` | **128/128 suites, 1861 passed, 13 skipped, 1874 total** |
| landing | `pnpm build` (= `vue-tsc --noEmit && vite build`) | **OK**, exit 0 |
| admin | `npm run build` (= `vue-tsc --noEmit && vite build`) | **OK**, exit 0 |

### 1.1 Падения backend

Оба падения — в рубрике «Звёзды» автопостинга (D-184, `feat/zodiac-autopost`, влита в `main`
16-18.10, последний коммит по этим файлам `0de79ea`). Ни одно не лежит на пользовательском флоу
(лента, сделки, баллы, касса, гардероб) — это рендер и CRM-путь TG-постов.

**F-1. `tests/test_autopost_zodiac.py::test_header_overlay_glyph_and_daily_look_unchanged`** —
`tests/test_autopost_zodiac.py:463`:

```
>           assert _count(im, (760, 86, 767, 118), header.INK) == 0  # зазор между глифом и надписью
E           assert 18 == 0
E            +  where 18 = _count(<PIL ... RGB 1024x1280>, (760, 86, 767, 118), (39, 33, 40))
```

Пиксельный ассерт на отрисованной шапке: в зазоре 7×32 px между глифом «♏»
(`NotoSansSymbols-Zodiac.ttf`, `header.py:134`) и надписью «СКОРПИОН» — 18 чернильных пикселей
вместо 0, то есть глиф (или его трекинг, `header.py:231-234` через `getlength`) заезжает в зазор.
Детерминировано воспроизводится локально (Pillow 12.2.0, freetype 2.14.3, без raqm). Это либо
платформенная разница метрик шрифта (тогда CI на ubuntu зелёный, а ассерт `== 0` слишком хрупкий),
либо регрессия геометрии в `header.py`. **Проверить по CI на `main` не удалось — `gh` в этой сессии
не авторизован** (`gh auth login`); владельцу достаточно открыть последний run на `main`.

**F-2. `tests/test_autopost_zodiac_paths.py::test_zodiac_post_walks_every_look_path`** —
`tests/test_autopost_zodiac_paths.py:139`:

```
>       assert r.json()["creative_template_id"] == second != first_creative
E       assert 4 != 4
```

**Флак от календарной даты, не баг продукта.** Ручка `regenerate` вернула ровно запрошенный
`creative_template_id` (4 = `zodiac-scene-2`); упала вторая половина цепочки — `second !=
first_creative`: тест ждёт, что ПЕРВЫЙ сгенерированный пост выбрал не `zodiac-scene-2`. Выбор
креатива в зодиак-пути детерминирован датой: `services/autopost/service.py:2370`
`seed = d.toordinal() * 13 + profile.index` → `_shuffled_without(...)`, а тест берёт реальную дату
(`test_autopost_zodiac_paths.py:229` `scheduling.msk_date(datetime.now(UTC))`). 2026-10-19 шаффл
поставил `zodiac-scene-2` первым — тест красный; в другие дни зелёный. Чинить тест: пин даты или
выбирать `second` как любой активный креатив рубрики ≠ фактического `first_creative`.

---

## 2. Смоуки ключевых флоу (через тесты, не через UI)

Все тест-ID — из `pytest --collect-only` по `main`; статус = результат полного прогона §1.

| Флоу | Чем покрыт (test-ID) | Статус |
|---|---|---|
| auth code → verify → стартовый бонус один раз | `test_auth_signup.py::test_first_verify_creates_user_grants_bonus_flags_consent`, `::test_repeat_verify_no_double_bonus`, `test_points_service.py::test_signup_bonus_issued_once` | **PASS** |
| загрузка вещи → stub-модерация → ACTIVE | `test_moderation.py::test_stub_approves_active_good_with_price`, `::test_high_confidence_routes_to_active`, `::test_approved_without_condition_routes_to_review` (161 тестов в `test_moderation*`) | **PASS** |
| «Хочу забрать» → accept (HOLD) → giver-confirm → receiver-confirm (CREDIT) | `test_deal_confirm.py::test_receiver_confirm_completes_and_credits`, `::test_receiver_confirm_idempotent_single_credit`, `::test_receiver_confirm_concurrent_single_credit`, `::test_giver_confirm_no_journal`, `::test_receiver_confirm_before_giver_422`; `test_deal_flow.py` (105 тестов в `test_deal*`) | **PASS** |
| Инварианты баланса (merge-blocker) | `test_points_service.py::test_balance_is_sum_of_ledger`, `::test_concurrent_hold_prevents_negative_balance`, `::test_hold_rejected_when_insufficient`, `::test_signup_bonus_issued_once` | **PASS** (4/4, merge-blocker зелёный) |
| Shop: колода + поиск + skip/heart + out-click | колода/пагинация `test_shop_feed_pagination.py` (21), `test_shop_live_profile.py` (27); поиск `test_shop_search.py` (20, в т.ч. `::test_feed_filters_by_axes_color_and_text`, `::test_search_parse_endpoint_counts`); skip/heart `test_shop_api.py::test_skip_hides_for_seven_days`, `::test_favorite_idempotent_hides_and_unseen_counter`; out-click `test_shop_interactions.py::test_shop_out_click_carries_the_session_hash_not_the_user`, `test_retention.py::test_shop_out_click_subid_nulled_after_ttl`, `test_shop_intents_d60.py::test_shop_out_intent_is_the_deepest_shop_stage` | **PASS** (все 539 `test_shop_*` зелёные) |
| Гардероб: добавить вещь + образ дня (slate) | `test_wardrobe_api.py::test_add_own_item_enqueues_bg_and_lists`, `::test_add_from_feed_idempotent_snapshots`; `test_wardrobe_daily.py::test_a_top_and_a_bottom_make_a_slate`, `::test_a_given_away_garment_never_enters_the_slate` (59 в файле) | **PASS** |
| Касса: идемпотентность вебхука (stub) | `test_billing.py::test_webhook_credits_exactly_once`, `::test_webhook_trusts_api_not_body`, `::test_webhook_amount_mismatch_refuses_credit`, `::test_webhook_wrong_secret_404`, `::test_spend_and_revert_idempotent` | **PASS** (67 `test_billing*`) |
| Промокод redeem | `test_promo_codes.py::test_redeem_success_balance_is_ledger_sum`, `::test_concurrent_redeem_same_code_one_row`, `::test_repeat_and_foreign_redeem_single_400`; `test_promo_campaigns.py::test_new_account_redeems_once_and_ledger_is_the_balance` | **PASS** (55 `test_promo*`) |
| Удаление аккаунта (каскад) | `test_retention.py::test_delete_account_blocks_auth_and_idempotent`, `test_profile.py::test_account_deletion_purges_avatar_and_bio`, `test_feed_profile.py::test_account_deletion_forgets_serve_meta_and_taste`, `test_feed_deck_c2.py::test_account_delete_forgets_deck_keys`, `test_analytics_v2.py::test_account_deletion_unbinds_the_person`, `test_autopost.py::test_account_deletion_rejects_pending_deal_posts`, `test_admin_audit.py::test_audit_survives_deletion_of_the_target_account` | **PASS** |

---

## 3. Линия «что сломается на проде у живых юзеров»

Прочитано: `backend/docker/start-api.sh`, `app/main.py` (lifespan, стартовые проверки),
`app/core/config.py` (прод-гарды 1944-2429), `app/workers/run.py`, `app/workers/worker.py`
(регистрация кронов), `alembic/env.py`, 22 новых файла миграций с 24.09, диф
`601fafd..main` по `config.py` / `main.py` / `docker/` / `alembic/` / `workers/` / `Dockerfile*` / `seed.py`.
Прод-сборка проверена «вживую» ровно тем шагом, которого нет в тестах: `alembic upgrade head` на
пустой БД одной сессией + `alembic check` (тесты поднимают схему через `Base.metadata.create_all`,
а не через alembic — дрейф моделей от миграций они не ловят по построению).

### 3.1 Что реально может уронить или сломать старт

**P-1 (MEDIUM). Все ожидающие ревизии бегут ОДНОЙ транзакцией, а комментарий в env.py утверждает обратное.**
`backend/alembic/env.py:56-57` пишет «ревизии бегут в своих транзакциях», но в
`context.configure(...)` (`env.py:64`) нет `transaction_per_migration=True`, и
`with context.begin_transaction(): context.run_migrations()` (`env.py:65-66`) заворачивает все
pending-ревизии в одну. Следствия на выкате, где скопилось несколько ревизий (сейчас, если бэк
аналитики v2 ещё не катали, — минимум `7b3e9c1d5a24`, `d8a1f3c6e2b7`, `a9f2c4e7d1b3`):
падение любой из них откатывает все; `ALTER TYPE … ADD VALUE` (пять новых миграций:
`b6e2d8f41a07`, `b7c3e9f14a2d`, `c4e7a2d9b1f6`, `c5e1a9f3d7b2`, `d4e7f1a9b2c6`, `e3b9c7d2a1f4`,
`e9d1f4a7c2b8`) законен в транзакции, но новое значение нельзя **использовать** в той же
транзакции — сегодня ни одна миграция этого не делает (свежая БД накатилась), следующая, которая
вставит строку с новым значением enum, упадёт только на проде. `lock_timeout=3s` /
`statement_timeout=5min` ставятся `SET` на уровне сессии (`env.py:58-59`), поэтому действуют и в
одной транзакции — это рабочее.

**P-2 (MEDIUM). `7b3e9c1d5a24` (D-183) на живой `analytics_events` под `lock_timeout=3s` + `set -e`.**
Шесть `ADD COLUMN … NULL` (правка каталога, дёшево) + `CREATE INDEX` без `CONCURRENTLY`
(`7b3e9c1d5a24_analytics_actor_d183.py:40-45`) — SHARE-лок на всю таблицу на время скана,
плюс `UPDATE shop_out_clicks` всех строк с минутой ≠ 30 (`:46-51`). `ALTER TABLE` ждёт ACCESS
EXCLUSIVE не дольше 3 с: если в момент миграции старый API-контейнер (Coolify держит его до
health-check нового) или воркер (пишет `push_send:*` в `analytics_events`) держат вставку —
миграция падает по `lock_timeout`, `start-api.sh:24-31` даёт `exit 1`, контейнер в краш-петле до
тихой минуты. Трафик маленький, вероятность низкая, но это ровно тот сценарий, под который env.py
и писался; катить в тихое окно и смотреть `alembic.err` в логе.

**P-3 (LOW, уже на проде по памяти 04.10). `d8f1a2c4b7e9`** — `ADD COLUMN search_tsv … GENERATED
ALWAYS … STORED` + GIN на `shop_products` (`:38-45`): полная перезапись самой большой таблицы под
ACCESS EXCLUSIVE, в потолок `statement_timeout=5min`. Перечислено для полноты списка неаддитивных.

**P-4 (LOW, задокументировано). `a2cff75a5b55`** (`DELETE FROM user_*_taste`, смена PK, NOT NULL
без дефолта) — единственная ревизия, ниже которой откат образа невозможен без `alembic downgrade`;
`start-api.sh:17-20` это уже описывает.

**P-5 (LOW). `a9f2c4e7d1b3` (зодиак)** пересоздаёт CHECK `ck_*_kind` на трёх таблицах
(`:85-93`): старый `kind IN ('daily_look','deal_done')` расширяется до `+ 'zodiac_look'`
(`models/autopost.py:41`), существующие строки проходят; новые partial-unique индексы на пустой
выборке; сид шаблонов только при их отсутствии (`:66-75`). Безопасна.

### 3.2 Дрейф моделей от миграций (`alembic check` = FAILED)

- **Есть в модели, нет ни в одной миграции:** `ix_feedback_status` — `models/feedback.py:42-46`
  (`index=True` на `status`); миграция `a2f4c6b8d1e3_feedback_d72.py:52-53` создала только
  `ix_feedback_user_id` и композитный `ix_feedback_status_id`. На проде индекса нет; таблица
  маленькая, это не поломка, но любой будущий `alembic revision --autogenerate` вытащит его как
  «новую операцию», а `alembic check` в CI (если завести) будет красным.
- **Есть в миграциях, нет в моделях (7 partial-индексов):** `ix_deals_cancelled_by`,
  `uq_ops_notify_targets_chat`, `uq_ops_notify_targets_user`, `ix_payments_status_created`,
  `ix_pickup_conversion_pending`, `ix_tryon_credits_user_wallet`, `ix_users_seed` — все заведены
  `op.create_index(..., postgresql_where=…)` только в миграциях. Прод их имеет, а тестовая схема
  (`create_all`) — нет; в частности два `uq_ops_notify_targets_*` — уникальные, то есть в тестах
  уникальность целей ops-уведомлений не проверяется базой.

### 3.3 Новые прод-гарды, способные оборвать старт (и API, и воркер — `Settings` общий)

| Гард | Где | Когда падает | Дефолт безопасен? |
|---|---|---|---|
| `AUTOPOST_ZODIAC_WEEKDAYS` парсится при старте | `config.py:1959-1962` → `parse_iso_weekdays` (`:40-49`) | любое значение не из `1..7` через запятую → `ValueError` на импорте | да, `"5"` |
| `MOODBOARD_COOKIE_SECURE=false` при `MOODBOARD_ENABLED=true` | `config.py:2177-2182` | только в проде, только если оба флага выставлены так | да, `True` / `False` |
| ключи аналитики v2 (`ANALYTICS_ACTOR_KEY`, `SUBID_KEY`) | `config.py:2380-2429` | **не падает**: короткий/совпадающий ключ обнуляется, ERROR в лог, привязка выключена | да, пусто = выключено |

Остальные fatal-гарды (`JWT_SECRET`, S3, `PROMO_CODE_HMAC_KEY` при `PROMO_ENABLED`, биллинг,
TG-секреты, push, `PHONE_HASH_SALT`, `ITEM_GEO_SECRET`) — старые, без изменений с 24.09.
Удалённые из `Settings` поля (`gdeslon_api_token`, `shop_w_discount`, `feed_w_sess`, `shop_w_sess`,
`shop_taste_soft_k`, `shop_store_soft_k`) старт не ломают: `extra="ignore"` (`config.py:81`), старые
переменные в Coolify молча игнорируются.

### 3.4 Новые переменные окружения с 24.09 (что обязано быть на проде и с каким дефолтом)

Обязательных для старта — **нет**: все новые поля имеют рабочие дефолты. Что меняет поведение, если
не задать:

| Переменная | Дефолт | Что делает дефолт |
|---|---|---|
| `AUTOPOST_ENABLED` | `false` | автопостинг выключен; при `true` нужны `TG_BOT_TOKEN`, `TG_CHANNEL_CHAT_ID` |
| `AUTOPOST_STYLIST_ENABLED` | `true` | при включённом автопостинге стилист ходит в Opus (`autopost_stylist_model=claude-opus-5-5`) по `NEURO_API_KEY` — платно |
| `AUTOPOST_ZODIAC_ENABLED` / `AUTOPOST_ZODIAC_WEEKDAYS` | `true` / `"5"` | рубрика знака, действует только при `AUTOPOST_ENABLED` |
| `AUTOPOST_GPT_IMAGE_ENABLED` / `OPENAI_API_KEY` | `false` / пусто | картинка через OpenAI выключена |
| `FASHION_TRENDS_ENABLED` + `YANDEX_WORDSTAT_API_KEY`, `YANDEX_CLOUD_FOLDER_ID`, `DATAFORSEO_LOGIN/PASSWORD` | `false` / пусто | тик моды пустой |
| `MOODBOARD_ENABLED` / `MOODBOARD_COOKIE_SECURE` | `false` / `true` | публичные ручки анкеты отвечают 404 |
| `ANALYTICS_ACTOR_KEY`, `SUBID_KEY` | пусто | привязка событий к человеку (D-183) выключена; `analytics_actor_retention_days=180` |
| `DEAL_REQUEST_TIMEOUT_HOURS` | **12** (было 6; амендмент D-174) | окно ответа на заявку: API рисует таймер, воркер гасит заявку — значение **обязано совпадать** в обоих env |
| `SHOP_PROFILE_V2` / `SHOP_ATTENTION` / `SHOP_ATTR_FEATURES` / `SHOP_SOFT_QUOTA` / `SHOP_OUT_COUNTER_ENABLED` | `on` / `true` / `true` / `true` / `true` | живой профиль Shop включён дефолтом |
| `FEED_PROFILE_V2` / `FEED_ATTENTION` / `FEED_ATTR_FEATURES` / `FEED_KIDS_PROFILE` | `off` / `false` / `false` / `true` | Даром на v1-профиле, Kids-профиль включён |
| `SHOP_ATTRS_ENABLED` | `false` | атрибуты Shop через Sonnet выключены (гейт 25.09) |
| `FEED_DECK_EXPLORE_DEPTH` | **0** (было 60) | принудительных ε-слотов нет |
| `SHOP_W_TASTE` / `SHOP_W_FRESH` | **28 / 0** (было 12 / 35), `SHOP_W_DISCOUNT` удалён (D-157) | веса скора Shop |
| `MODERATION_KIDS_GENDER` | `false` | пол ребёнка в модерации выключен |
| `PROMO_CAMPAIGN_MIN_ACCOUNT_AGE_HOURS` / `PROMO_CAMPAIGN_DAILY_EMISSION_MAX_POINTS` | `0` / `500` | листовочные промокоды (D-166), за `PROMO_ENABLED` |

### 3.5 Кроны воркера, которым флаг нужен в env ВОРКЕРА отдельно (Coolify раздаёт env по ресурсам)

| Крон (`workers/worker.py`) | Что читает | Что будет при расхождении |
|---|---|---|
| `flush_signal_aggregates` 03:20 (`feed_signals.py:1241-1256`) | `FEED_SIGNALS_ENABLED` — проверяется, что он **явно задан** в env воркера (`model_fields_set`) | не задан → `ERROR feed-signals: … не задан в окружении ВОРКЕРА`, ночной вкус не строится, ретеншн идёт |
| `autopost_generate_daily` 04:09, `_deals` 04:19, `_zodiac` 04:29, `autopost_tick` :29/:59, задача `autopost_send` | `AUTOPOST_ENABLED`, `TG_BOT_TOKEN`, `TG_CHANNEL_CHAT_ID`, `NEURO_API_KEY` (стилист), `TRYON_API_KEY` (пэкшот), `OPENAI_API_KEY` (если gpt-image) | без флага — тик только убирает; с флагом у API, но не у воркера — CRM показывает кнопки, посты не генерятся и не уходят |
| `fashion_trends_tick` :39 | `FASHION_TRENDS_ENABLED` + ключи Wordstat/DataForSEO | тик пустой |
| `send_shop_saved_pushes` :13 (без своего флага) | `PUSH_PROVIDER=live` + FCM/APNs креды в воркере | провайдер `noop` у воркера → пушей по сохранённому нет, метрики зелёные |
| `flush_shop_out_context` :04 | `SHOP_OUT_COUNTER_ENABLED` (дефолт `true`) | — |
| `run_deal_timeouts` */5 | `DEAL_REQUEST_TIMEOUT_HOURS` (теперь 12) | у API 12, у воркера 6 → UI обещает 12 ч, заявка гаснет через 6 |
| `shop_sync_all` 02:10 | Admitad-env (известно с 24.09) | — |
| `run_retention` 03:00 | `ANALYTICS_ACTOR_RETENTION_DAYS` и остальные `*_retention_days` | — |

### 3.6 Что проверено и НЕ ломается

- `start-api.sh` теперь делает `python -m app.seed` → `seed_phrases` (словарь фраз моды, `seed.py`
  диф +4) — идемпотентный `INSERT … ON CONFLICT`, таблица из `e9d1f4a7c2b8` в цепочке. ОК.
- `Dockerfile:22` / `Dockerfile.worker:28` `COPY assets ./assets`: каталог `backend/assets/`
  (autopost, fonts, moodboard, photo-guide) в репозитории есть; `.dockerignore` `*.md` по семантике
  Go `filepath.Match` исключает только корневые `.md`, вложенные `assets/autopost/gpt/*.md` и
  `assets/moodboard/prompt-en.md` в образ попадают; путь резолвится от `__file__`
  (`services/autopost/geometry.py:17` → `/app/assets`, `services/moodboard_package.py:42`). ОК.
- `main.py:233-243` в проде отключает `/docs`, `/redoc`, `/openapi.json` — внутренних потребителей
  у них нет. `PhotoBodyLimitMiddleware` (`main.py:259`) ограничен одним путём
  (`api/moodboard.py:98`), чужие загрузки не трогает.
- `workers/run.py`: `autopost_packshot` / `autopost_gpt_image` зарегистрированы в обеих очередях
  (переходное окно, как `shop_media`), `on_startup` общий. Кроны только в основном воркере.
- `_check_consent_version` (`main.py:130-169`) — только лог, не `raise`.

---

## 4. Регрессия прошлых спринтов

По `SPRINTS.md`: последний **закрытый** спринт — **11** (алгоритм ленты, оба sign-off 2026-07-13);
**12** (гардероб) и **13** (Shop-first через Admitad, выкачен 28.09) — открыты, текущий — 13.

| Спринт | Набор тестов (файлы `backend/tests/`) | Собрано | Статус |
|---|---|---|---|
| 11 — лента | `test_feed_ranking.py` 41, `test_feed_signals.py` 57, `test_feed_deck*.py` 69, `test_feed_profile.py` 30, `test_feed_learning_effect.py` 19, `test_feed_wave_e.py` 31, `test_feed_read_rate_limit.py` 2 | 279 (вместо 367 на закрытии — часть переехала в `test_shop_*` с волнами A/C/D/E) | **зелёные** (279/279) |
| 12 — гардероб | `test_wardrobe_*.py` 209, `test_look_*.py` 47, `test_tryon*.py` 56 | 312 | **зелёные** (312/312) |
| 13 — Shop | `test_shop_*.py` (26 файлов, крупнейшие `test_shop_connectors` 66, `test_shop_profile` 53, `test_shop_sync` 53, `test_shop_api` 46, `test_shop_frames` 41) | 539 | **зелёные** (539/539) |
| 11-13 мобилка | jest `src/lib`, `src/store` (128 suites) | 1874 | зелёные |

Условия QA-гейта 24.09 по Shop (`docs/qa-review-2026-09-24-shop-feed.md` §6): M-1 (SSRF через
редирект в «товар в шкаф») — **закрыто**: качальщик консолидирован в `services/shop_media.py:252-253`
(`follow_redirects=True` + `event_hooks={"request": [guard_request]}`, гард на каждом хопе), старого
`_shop_frame_bytes` в `wardrobe_service.py` больше нет. M-2 (решение владельца по подсказке пэкшоту
на OWN-вещах) — в коде не проверялось, решение за владельцем. Закрывающего гейта Sprint 13 по
итоговому состоянию по-прежнему не проводилось (SPRINTS.md:510).

---

## 5. Вердикт

**BLOCK** — «sprint can be closed» выдать нельзя. Как недельный прогон HR5: ядро продукта зелёное
(3541/3546 + 1874 jest + обе сборки + ruff/mypy/tsc), все девять смоук-флоу и регрессия спринтов
11-13 — PASS; красное — только новая рубрика «Звёзды» и дрейф схемы.

Почему BLOCK (по пунктам гейта):

1. **П.1 — pytest `main` красный**: F-1 (рендер шапки зодиака, 18 px в зазоре, нужна проверка в
   CI) и F-2 (флак от даты в `test_autopost_zodiac_paths.py`). Пока `main` не зелёный, закрывать
   спринт нельзя, даже если F-2 завтра сам позеленеет.
2. **П.6 — security-вердикт ожидается** от четырёх параллельных линий; без «security approve»
   спринт открыт по определению.
3. **П.2 — визуальный грид PAGES × VIEWPORTS** в этом проекте не заведён (Vue-лендинг и Vue-CRM
   без Playwright); для недельного прогона это не блокер, для закрытия Sprint 13 — решение
   владельца, нужен ли он здесь вообще.
4. Sprint 13: закрывающего гейта по итоговому состоянию не было (SPRINTS.md:510); из условий
   24.09 M-1 закрыт, M-2 — за владельцем.

Что чинить (в порядке цены):

- **F-2** — пин даты или выбор `second` ≠ фактического первого креатива
  (`tests/test_autopost_zodiac_paths.py:127-139`).
- **F-1** — посмотреть run CI на `main`; если зелёный — ослабить `== 0` до допуска по платформе
  или сдвинуть `glyph_box`; если красный — геометрия глифа в `services/autopost/header.py`.
- **P-1** — `transaction_per_migration=True` в `alembic/env.py:64` (или исправить комментарий
  `:56-57`, который обещает то, чего нет); до этого — ни одной миграции, использующей только что
  добавленное значение enum.
- **P-2** — выкат бэка аналитики v2 (`7b3e9c1d5a24`) в тихое окно, после выката смотреть
  `alembic.err` в логе старта; при `lock_timeout` — повторный деплой, не правка `set -e`.
- **Дрейф §3.2** — миграция с `ix_feedback_status` либо снять `index=True`
  (`models/feedback.py:46`); завести `alembic check` шагом CI после `alembic upgrade head`.
- **Env воркера при выкате** (§3.5): `FEED_SIGNALS_ENABLED` задан явно; `DEAL_REQUEST_TIMEOUT_HOURS`
  одинаков у API и воркера (дефолт стал 12); `PUSH_PROVIDER=live` у воркера, иначе
  `send_shop_saved_pushes` молча noop; `AUTOPOST_*` + `TG_*` — у обоих.

---

## 6. Артефакты прогона

- `scratchpad/hr5/pytest.log` — полный лог backend pytest
- `scratchpad/hr5/mobile.log` — lint / tsc / jest
- `scratchpad/hr5/mypy.log`, `landing.log`, `admin.log`
- `scratchpad/hr5/collect.txt` — 3546 test-ID (`--collect-only`)
- scratch-БД `swap_hr5_mig` на локальном Postgres (можно дропнуть), worktree `scratchpad/hr5/main-wt`
  (снять `git worktree remove`)
