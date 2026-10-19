# Security review 2026-10-19 (HARD RULE #5, еженедельный): новая поверхность с 24.09

Объём: `601fafd..main` (50 коммитов по first-parent, 350 файлов бэка / 409 клиентских, ≈24 k новых
строк бэка). Сверено с **main** (`0de79ea`), а не с рабочим деревом: ветка `feat/new-accent`
отстаёт от main на 6 коммитов и 118 кодовых файлов (автопостинг/зодиак, мудборд v2.4), поэтому
код main читался из read-only экспорта `git archive`. Код не правился, pytest не запускался,
платных и сетевых вызовов не было, `.env*` не открывались (только имена переменных).

Предыдущие отчёты (24.09: shop-feed A/B, promo-codes) прочитаны; принятые там риски здесь не
повторяются (TOCTOU DNS-rebinding, общий `enforce`, L-1…L-5 промокодов, юникод-цифры `\d`).

Метод: пять параллельных линий по участкам (A фиды/медиа/поиск, B автопостинг/мода, C мудборд/
аналитика v2/удаление аккаунта, D auth/config/admin-роуты/ws, E мобилка OTA + CRM + лендинг),
каждая находка перепроверена руками на пути «роут → зависимость → сервис» в коде main; регэксп
2MOOD перемерен `python -I` на синтетике в scratchpad.

### Skill applied: engineering-skills:senior-security

- STRIDE по новым трастам: единственная новая **анонимная** граница — `/moodboard/*` (D-182); все
  новые `/admin/*` стоят за `ModeratorUser`/`SuperAdminUser` (таблица ниже); аналитика v2 берёт
  человека только из JWT. Главные остатки — **D** (DoS: write-amplification анонимной заявки,
  квадратичный регэксп фида на основном воркере) и **T/R** (целостность канала: модератор может
  снять чужое сообщение канала ботом, id в аудит не пишется).
- OWASP: A04 Insecure Design (лимитеры без суточного окна на JSONB-перезапись), A05 (нет общего
  потолка тела JSON, задокументировано в коде), A01 (мутации автопостинга за модератором без
  потолка расхода — риск принят владельцем 08.10), A09 (login DataForSEO вне маскировки).
- Криптопаттерны в порядке: токен черновика `token_urlsafe(32)` → в БД только sha256; `actor_id` =
  HMAC с отдельным ключом ≥32 символов, не равным другим секретам (`_analytics_keys_guard`); коды
  кампаний D-166 — HKDF-производный HMAC от `PROMO_CODE_HMAC_KEY`; маскировка логов по именам полей
  закрывает `openai_api_key`, `yandex_wordstat_api_key`, `dataforseo_password`, токен бота в URL.

### Sprint security review (новая поверхность 24.09 → 19.10)

| Check | Result | Note |
|-------|--------|------|
| Auth/Authz | PASS | `deps.py`/`security.py` без ослаблений; WS-рукопожатие теперь проверяет `token_version` и состояние посевного токена; все новые `/admin/*` за `ModeratorUser`, деньги/ПД/шаблоны — `SuperAdminUser` (кроме автопостинга, принято владельцем) |
| Input validation | PASS с замечаниями | Поиск Shop: заголовок ≤120, токены `[a-zа-я0-9]+`, bound `to_tsquery`; мудборд: Pydantic strict + `_DbSafeInput`, TEXT_MAX 300; **M-2** регэксп 2MOOD; L-2 юникод-цифры |
| DB / атомарность | PASS с замечанием | Миграции аддитивные, f-строки только над константами enum; `hide_parameters=True`; **M-1** перезапись JSONB без суточного потолка |
| Secrets / Crypto | PASS | Новые секреты пустые по умолчанию, под маскировкой по hint-именам; L-11 `dataforseo_login`; L-10 `.env.example` неполный |
| CSRF / CORS / Cookies | PASS | Кука `swap_mb` HttpOnly + SameSite=Strict + Path=/moodboard, прод-гард на Secure; обязательный `X-Moodboard: 1` + явный CORS; остальное — Bearer |
| STRIDE на новые трасты | PASS с замечаниями | **M-3** снятие чужого сообщения канала; L-14 `test-send` без аудита |
| SWAP-specific (баллы/деньги/ПД) | PASS | D-166: SuperAdmin, аудит, локи, 503 `promo_busy`; аналитика v2 — session_id NULL в строках с человеком, PD-денилист, отвязка при удалении в той же транзакции; L-1 ключи пушей переживают удаление |
| Frontend | PASS | Нет `v-html` на API-данных, `noopener` везде, `Linking.openURL` магазинов под `^https?://`; L-8/L-9 — OTA |

### Findings

#### CRITICAL
Нет.

#### HIGH
Нет.

#### MEDIUM

**M-1. Анонимная write-amplification через `PATCH /moodboard/application` (DoS по диску/WAL Postgres).**
`backend/app/api/moodboard.py:268-284` → `enforce_moodboard_application_quota(action="patch")`,
`backend/app/core/ratelimit.py:698` (`MOODBOARD_PATCH_PER_MINUTE = 120`) и `:782-792` — единственное
окно 120/мин на заявку, часового/суточного нет. `backend/app/services/moodboard_service.py:77`
(`MAX_ANSWERS_CHARS = 100_000`), `:198-210` — присланный раздел заменяет сохранённый, `app.answers`
переписывается целиком новым объектом. Сценарий: после одной капчи (создание — 5/сутки на адрес,
200/сутки глобально) посетитель чередует два `answers` по 25–100 КБ 120 раз в минуту трое суток
(TTL черновика): одна заявка — до ~12 МБ/мин новых версий строки и WAL, ~17 ГБ/сутки; 200 заявок
за сутки — на порядки больше; autovacuum не успевает, бэкап-архив WAL растёт, диск прод-Postgres
(общий с кассой и сделками) заполняется. Почему MEDIUM, а не HIGH: нужна капча на каждую заявку и
`MOODBOARD_ENABLED` (сейчас тест без живых людей), а это только availability. Правка:
```python
# ratelimit.py: второе окно
"patch": ((MOODBOARD_PATCH_PER_MINUTE, 60), (600, 3_600)),   # и в enforce — список Window
# moodboard_service.py:77 — 100_000 → 40_000; apply_patch: не трогать строку, если merged == app.answers
```
Закрыть ДО включения анкеты для живых людей.

**M-2. Квадратичный регэксп в коннекторе 2MOOD вешает основной ARQ-воркер (тот же класс, что M-2 SELA 24.09).**
`backend/app/shop/connectors/admitad_2mood.py:71` `_BRAND_TAIL_RE = re.compile(r"\s+2mood$", re.I)`,
`:184-186` `display_title` применяет его к `match_title(raw)` = `<name>` фида, которое адаптер только
`.strip()`-ает (`backend/app/shop/networks/admitad.py:175`); потолка длины текста у `YmlStream` нет
(только `MAX_FEED_BYTES` 256 МБ, `networks/base.py:35`). Замер `python -I`: 10k пробелов 0,15 с,
20k 0,6 с, 40k 2,4 с (×4 на удвоение) → 200k ≈ 60 с на один оффер. Снятие идёт синхронно на
основном воркере (`backend/app/workers/shop.py:170-173`, рядом с модерацией и таймаутами сделок),
CPU-цикл arq-таймаутом не прерывается: сотня таких офферов в фиде = часы простоя всей очереди.
Источник полудоверенный (магазин пишет `<name>`), включая случайную порчу фида. Правка (как
`strip_brand` у Gloria, `admitad_gloria_jeans.py:384-392`):
```python
t = " ".join(self.match_title(raw).split())
if t.lower().endswith(" 2mood"): t = t[:-6].rstrip()
```

**M-3. «Отметить опубликованным» + «Снять из канала» = удаление любого сообщения нашего канала ботом, без id в аудите.**
`backend/app/schemas/autopost.py:298-299` (`tg_message_url`, только `max_length=300`),
`backend/app/services/autopost/service.py:1130-1146` `mark_published`: `links.message_id_from_url`
(`services/autopost/links.py:65-72`) берёт последний числовой сегмент любого URL, хост/канал не
сверяются, `p.tg_chat_id = наш канал`, в аудит `AUTOPOST_POST_MARK_PUBLISHED` id сообщения не
пишется; `:1154-1168` `remove` для любого `PUBLISHED` зовёт `telegram.delete_message`
(`services/autopost/telegram.py:112-118`). Роуты `api/admin_autopost.py:528, 549` — `ModeratorUser`.
Сценарий: приглашённая/угнанная учётка модератора берёт любой `failed`-пост, шлёт `mark-published`
с `https://t.me/<канал>/<id закрепа владельца>` → `remove` → бот удаляет чужой пост, в аудите
только «снят пост N». Ограничено нашим каналом (бот — админ только там). Правка:
```python
# service.py mark_published: принимать только свой канал и писать id в аудит
if mid is not None and not links.is_our_channel_url(tg_message_url, s): raise AppError("bad_url", ..., 422)
_audit(..., reason=f"msg:{mid}"); p.marked_manually = True   # remove: для marked_manually не звать deleteMessage (или SuperAdminUser)
```

#### LOW

- **L-1.** Ключи «пушей по сохранённому» переживают удаление аккаунта до 120 дней:
  `backend/app/services/shop_saved_push.py:64` (`MEMORY_SEC`), `:116-132` (`shop:savedpush:{day,week,drop,look,gone}:{uid}` с id товаров); `api/users.py:685-695` и `account_service` их не трогают. Фикс: `shop_saved_push.forget(redis, uid)` рядом с `shop_profile.forget`.
- **L-2.** `admitad_2mood.py:289-291`: `left.isdigit()` истинен для «²»/«①», `int()` бросает `ValueError` (и на ≥4300 цифрах) → снятие 2MOOD падает целиком (`workers/shop.py:207`). Фикс: `parse_int` из `networks/base.py:129-135`.
- **L-3.** Общего потолка тела JSON нет (признано в `api/analytics.py:572-578`): `POST/PATCH /moodboard/application`, `/analytics/public-batch`, `/analytics/acquisition` читаются целиком до зависимостей; буферизация на edge (Coolify/Traefik) не настроена. Фикс: лимит ~1 МБ на edge для API кроме `/moodboard/application/photos`, либо ASGI-middleware по `Content-Length` как `PhotoBodyLimitMiddleware`.
- **L-4.** `api/analytics.py:411-419`: `actor_props_violation` только при `actor_on`; без ключей D-183 props авторизованного батча (вне `CLIENT_CLOSED_TYPES`) не ограничены по форме. Фикс: звать всегда.
- **L-5.** Рендер черновика декодирует кадр CDN без пробы размера: `services/autopost/render.py:53-65`, `scene.py:324-328` (`.load()` сразу), `service.py:1710-1727` качает до 15 МБ; глобальный `Image.MAX_IMAGE_PIXELS` не выставлен → 15-МБ PNG ≈ 0,6 ГБ RGBA в процессе API на `regenerate`. Фикс: проба `Image.open().size` до `.load()` как в `prepare_custom_image:224-233`, либо `Image.MAX_IMAGE_PIXELS = 30_000_000` в `images.py`.
- **L-6.** `services/autopost/stylist.py:749-766`: `foreign_client` с `follow_redirects=True` и ключом в `x-api-key` (httpx на кросс-хост снимает только `Authorization`) — тот же класс, что L-4 24.09 (`shop_frames.py:1297-1300, 2084-2088`, всё ещё открыт). Фикс: `partial(foreign_client, follow_redirects=False)`.
- **L-7.** Проверка `https://` у `OPENAI_BASE_URL` только на стороне API (`gpt_image_state.py:142-148`); воркер `gpt_image.py:458-459` шлёт Bearer по своему env. Фикс: та же проверка в начале `generate()`.
- **L-8.** `mobile/src/lib/appUpdate.ts:79,111`: `openStore` открывает `url` с бэка (`/app/version`, из env `APP_UPDATE_*_URL`) без allowlist схемы; на iOS напрямую. Фикс: принимать только `^https://(apps\.apple\.com|play\.google\.com)/`, иначе `STORE_URL[platform]`.
- **L-9.** Жёсткое OTA может перезагрузить рантайм между ответом `/auth/refresh` и `SecureStore.setItemAsync(RT_KEY)`: `OtaReloadHost.tsx:235-277`, `fullScreen.ts:164-168` (`reloadBusy` не знает о refresh), `store/auth.ts:30`; сервер уже сжёг старый RT (`auth_service.py:124-142`) → `token_reuse`, повторный вход по SMS. Фикс: `holdReload('auth-refresh')` на время single-flight refresh (`api/client.ts:105`).
- **L-10.** `backend/.env.example` без `ANALYTICS_ACTOR_KEY`, `SUBID_KEY` (SECRET), `PROMO_CAMPAIGN_*`, `MODERATION_KIDS_GENDER`, `SHOP_ATTRS_ENABLED`, `FEED_PROFILE_V2`/`SHOP_PROFILE_V2`, `AUTOPOST_ZODIAC_*`: env по примеру → привязка аналитики молча выключена.
- **L-11.** `core/logging_setup.py:53`: `dataforseo_login` не попадает ни под один hint — половина Basic-auth в логах. Фикс: hint `"login"` или переименовать поле.
- **L-12.** `api/admin.py:1455-1492` (удаление посевного) зовёт только `shop_profile.forget`; `api/users.py:685-695` ещё `feed_log.forget`, `feed_deck.forget`. Продублировать.
- **L-13.** Слово из названия товара фида попадает в подпись канала и на постер вопреки докстрингу `wording.py:3-5`: `product_word` (`:274-281`) ← `category_word(title)` (`shop_saved_push.py:143-155`). Смягчено HTML-экранированием, линтом запрещённых слов и ручным одобрением. Фикс: слово только из словаря, иначе `category_singular(category_key)`.
- **L-14.** `POST /admin/autopost/posts/{id}/test-send` (`admin_autopost.py:505-509` → `service.py:1185`) без аудита и лимита.
- **L-15.** `core/config.py` (main) `_check_weekdays`: кривой `AUTOPOST_ZODIAC_WEEKDAYS` роняет старт и backend, и worker — вразрез с принятой в том же файле политикой «громко, не фатально» (крэш-луп 02–09.08). Сделать warning + пустой список.
- **L-16.** `services/moodboard_package.py:249` `vocab.COMPARISONS[comp["id"]]` без guard → карточка CRM 500 после удаления id из словаря (устойчивость).
- **L-17 (info).** `GET /admin/moodboard/applications/{id}/export` (`admin_moodboard.py:61`) — `ModeratorUser` без аудита; на main без контактов/фото, но `answers` со свободным текстом. При живом наборе — `SuperAdminUser` как у `/package`.

#### Принятые риски / перенос (не находки)

- Суточные потолки автопостинга по умолчанию 0 = без потолка (`config.py` блок D-175: `autopost_out_of_turn_per_day`, `autopost_packshot_credits_per_day`, `autopost_stylist_per_day`, `autopost_gpt_images_per_day`), деньги (fashn, OpenAI, Opus) за `ModeratorUser` с аудитом — решение владельца 08.10, ручная сборка знака без потолка (владелец 16.10). Потолки проведены в коде (`packshots.py:154`, `gpt_image.py:546`, `stylist.py:1143`): при желании включаются env у backend И worker. Зафиксировать в DECISIONS.
- Свободный текст анкеты уходит дословно в промпт оператора (`moodboard_package.py:163-164, 409, 420, 436`), пакет собирает супер-админ руками — остаточный риск по дизайну.
- Из 24.09 не закрыты: L-5 (`?code=` ссылки фида Admitad в INFO httpx, `_QUERY_SECRET_RE` только `_gs_at|api_token`, `networks/base.py:44`; новый путь `feed_links`, `admitad.py:217-264`, того же класса; `HttpSession.client` без `guard_request`) и L-4 (`results_url` без сверки с эндпоинтом при `follow_redirects=True`, `shop_frames.py:1297-1300, 2084-2088`). «Недавние» поиска видны следующему аккаунту на устройстве — принято владельцем 04.10.
- Ключ AppMetrica в `mobile/eas.json` — клиентский `EXPO_PUBLIC_*`, по дизайну в бандле.

### Что проверено и в порядке (PASS, с file:line)

- **Мудборд (аноним):** токен `token_urlsafe(32)`, в БД sha256, TTL 3 дня, после отправки хэш обнуляется; `_set_cookie` HttpOnly/SameSite=Strict/Path=/moodboard (`api/moodboard.py:164-175`), прод-гард `MOODBOARD_COOKIE_SECURE` (`config.py:2140-2153`); CSRF — `X-Moodboard: 1` + явный CORS; фото: `PhotoBodyLimitMiddleware` 10 МБ до multipart (`main.py:259`), `read_upload_capped` 8 МБ, размеры до декода, EXIF-strip, приватный префикс, presigned 600 с, 30/ч + лок одной загрузки; создание 2/5 мин, 5/сутки на адрес, 120/сутки /24, 200/сутки глобально после капчи, путь «капча недоступна» 1/ч на адрес; платных вызовов от анонима нет; honeypot/тайминг → тихий 201. CRM: `ModeratorUser`, ПД и фото только супер-админу, просмотр фото в журнал, `/package` SuperAdminUser + аудит; ретеншн 30 дней после отправки чистит контакты и фото; в админке нет `v-html`.
- **Аналитика v2 (D-183):** человек только из JWT (`_actor_mode`), `CLIENT_RESERVED_PROP_KEYS` отбивают подделку, PD-денилист, `launch_id`/`episode_id` по паттерну, батч ≤50, 200/ч, дедуп 48 ч, суточные потолки на `actor_id`; pre-auth связывание только при экране `Code` в том же запуске, ≤30 мин, ≤10 строк, `UPDATE … WHERE actor_id IS NULL`; `_analytics_keys_guard` (≥32, ≠ другим секретам, ≠ друг другу, старт не падает); `/admin/analytics/events` — `SuperAdminUser`, `EventRow` без `actor_id`; `subid` = HMAC с отдельным ключом.
- **Удаление аккаунта** (`account_service.py` diff): `TelegramLink.chat_id` обнуляется + `DISABLED`, `telegram_consent=False`; `UserFeatureTaste`; `AnalyticsEvent` → `DETACH_VALUES` по `actor_id` в той же транзакции; `autopost.on_account_deleted` (черновики → rejected, ключи фото в purge); Valkey `shop_profile`/`feed_log`/`feed_deck` в `users.py:685-695`. «Недавние» поиска Shop живут только на клиенте (`mobile/src/store/shopSearchRecents.ts`), чистятся в `ProfileScreen.tsx:358`.
- **Поиск Shop:** `X-Search-Query` ≤120 после `unquote` (`api/shop.py:114-130`), токены `[a-zа-я0-9]+` (`connectors/base.py:43,76`), `func.to_tsquery("russian", filters.q)` bound (`shop_service.py:616`), без ILIKE, оси только коды словарей (`:326-357`), лимитер `search` и `Cache-Control: no-store`.
- **Фиды и медиа:** единственный XML-путь `YmlStream` (expat, потолок по байтам); `MAX_PICTURES=8`, фильтр http(s); все скачивания с CDN через `shop_media.guarded_client` с хуком на редиректах, `image/*`, потоковый потолок; `out_url` в JSON, не 30x; `parse_money` регэксп до `Decimal`; регэкспы описаний линейные (замерено), кроме M-2.
- **Пуши по сохранённому:** `deleted_at`/согласие/токен, идемпотентность по дню + ZSET на неделю, окно 9–11 по городу, текст без цены ≤90 символов.
- **Автопостинг:** все 28 ручек `ModeratorUser`, шаблоны/`generate` без `out_of_turn`/настройки моды — `SuperAdminUser`; аудит на каждой мутации (кроме L-14); `FeatureUsage` у стилиста/GPT/fashn; промпт-инъекция: `clean_title` режет кавычки/переводы/латиницу/80 символов, ответ только `tool_use` строгой схемы с валидацией id/слотов/магазина, подпись через `substitute` с экранированием и белым списком тегов; SSRF: фото через `guarded_client`, OpenAI `b64_json`, фиксированные хосты; секреты: `_RedactSecrets` на root + httpx; воркер: `job_id` + advisory lock + `SKIP LOCKED` + `publishing` до сети; raw SQL без интерполяции.
- **D-166 промокампании:** 5 ручек `SuperAdminUser`; аудит create/reveal/revoke (`promo_campaign_service.py:196,397,427`); HKDF-производный HMAC (`:96-104`), в списке `last4`; `pg_advisory_xact_lock(user_id)` + глобальный лок эмиссии (`:231,246`), ожидание → 503 `promo_busy`; `no-store` на выдаче.
- **Auth/WS:** `deps.py` — только вынос `check_seed_token_state` + enqueuer-зависимости; `security.py` без изменений; WS-рукопожатие проверяет `token_version` и посевной токен; `/docs`/`/openapi.json` выключены в проде; `core/db.py` `hide_parameters=True`.
- **Лимитеры проведены:** `enforce_feed_read` → `items.py:613`; `enforce_post_look_read` → `post_looks.py:25,33`; `tryon_target` → `tryon.py:201`; `look_card`/`duel`/`search`/`filters` → `shop.py`; мудборд — `moodboard.py:206,237,250,280,304-305,328,350`; `enforce_fixed` атомарен.
- **SMS/TG/push:** код в Valkey только после ответа шлюза; `code_for_verified_telegram` под `SET NX`/`GETDEL`, кулдаун 30 с + кап 20/сутки; бот игнорирует удалённые аккаунты; вебхук-секреты не менялись; кодов/телефонов в новых логах нет.
- **Мобилка (forced OTA):** один показ на запуск, 2 неудачи → пауза 24 ч, таймауты 2,5/8/5/3 с, уход в фон отменяет, офлайн → `return`; бэк forced-OTA не управляет (`/app/version` только плашка), источник — EAS; `ErrorBoundary` перезагружает только по кнопке. Диплинки строгие (`lib/deepLink.ts:17-38`), `Linking.openURL` магазинов под `^https?://`, токены в SecureStore/памяти, AppMetrica без ПД.
- **CRM/лендинг:** нет `v-html` на API-данных, `noopener` везде, CSV только серверные, override API-базы нет; лендинг `/mood` без доступа к токену из JS, `/open` только `swap://…`, ссылки сторов на фиксированные трекеры, `?next=` нет.
- **Миграции:** 21 новая, аддитивные; `op.execute(f"ALTER TYPE … ADD VALUE IF NOT EXISTS '{value}'")` только над константами enum; GRANT/REVOKE нет.

### Таблица новых `/admin/*`-ручек окна

| Маршрут | Зависимость |
|---|---|
| `/admin/promo-campaigns`: `POST ""`, `GET ""`, `POST /{id}/reveal-code`, `POST /{id}/revoke`, `GET /{id}/redemptions` | `SuperAdminUser` |
| `/admin/autopost`: `POST /text-templates`, `PATCH /text-templates/{id}` | `SuperAdminUser` |
| `/admin/autopost`: остальные 26 (очередь, `regenerate/approve/unapprove/reject/packshot/layout/image/gpt-image/test-send/retry/mark-published/remove`, `GET /zodiac`, `POST /generate`) | `ModeratorUser` (аудит, кроме `test-send`) |
| `/admin/fashion`: `GET ""`, `GET /phrases` | `ModeratorUser` |
| `/admin/fashion`: `PUT /guide`, `PUT /overrides`, `POST /phrases`, `PATCH /phrases/{id}`, `POST /rebuild` | `SuperAdminUser` + аудит |
| `/admin/moodboard`: `GET /applications`, `GET /applications/{id}`, `GET /applications/{id}/export` | `ModeratorUser` (ПД/фото только супер-админу; export без аудита — L-17) |
| `/admin/moodboard`: `GET /applications/{id}/package` | `SuperAdminUser` + аудит |
| `/admin/analytics`: `GET /paid`, `GET /payback` | `ModeratorUser` |
| `/admin/analytics`: `GET /events` | `SuperAdminUser` |

Ручек под `/admin` без `ModeratorUser`/`SuperAdminUser` — нет.

### Verdict

**security approve** (0 CRITICAL, 0 HIGH, 3 MEDIUM, 17 LOW).

Условия: **M-1** закрыть до включения анкеты для живых людей (анонимный диск-DoS на общем Postgres);
**M-2** закрыть до ближайшего снятия 2MOOD (три строки, тот же класс, что уже чинили у SELA);
**M-3** — в ближайший спринт (sверка хоста ссылки + id в аудит). LOW — в `docs/TECHDEBT.md`.
Решения владельца (потолки автопостинга 0, свободный текст анкеты в промпт) — записать в
`docs/DECISIONS.md`. Следующий еженедельный прогон — не позже 26.10.
