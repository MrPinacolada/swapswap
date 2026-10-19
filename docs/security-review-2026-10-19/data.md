# Security review 2026-10-19 — HARD RULE #5, линия «Данные и ПД»

Весь код на `main` (0de79ea), акцент на дифф `601fafd..main` (830 файлов, +144 459 строк) — backend, mobile, frontend-landing, frontend-admin. Только чтение; тесты не запускались; внешних вызовов не было; значения секретов не читались и не печатаются.

### Skill applied: engineering-skills:senior-security

- STRIDE по трём новым трастам диффа: **I (Information Disclosure)** — анкета мудборда D-182 (лицо и фигура незарегистрированного человека, кука `swap_mb`), аналитика D-183 (стабильный псевдоним человека `actor_id`), автопостинг D-175/176 (копия чужого фото вещи). **R (Repudiation)** — чтение ПД операторами CRM без журнала. **D (DoS)** — чат и аватар без окон.
- OWASP: A01:2021 (чтение чужих приватных объектов — PASS везде, см. §5), A04:2021 Insecure Design (отзыв согласия не доходит до очереди модерации), A09:2021 Logging failures (телефон в access-логе, нет аудита просмотров).
- Crypto pattern: HMAC-SHA256 с серверным секретом для гео-смещения (`geo.py:159-166`), псевдонима аналитики (`analytics.py:124-142`) и псевдонимизации телефона (`retention.py:360`); токен куки мудборда `secrets.token_urlsafe(32)` + sha256 в БД (`moodboard_service.py:102-107`). Все три ключа под прод-гардом (`config.py:2170, 2337, 2343-2392`). Замечание — `scripts/core_users_dump.py` переиспользует `jwt_secret` как HMAC-ключ (L-15).

Метод: четыре параллельные линии (фото/S3; трансграничка+логи; аналитика+трекеры; CRM+чат+жалобы) плюс своя линия (удаление аккаунта, согласия, мудборд, гео). **Каждая находка агентов перепроверена руками на коде** — одну понизил (копия автопостинга: политика это прямо описывает), одну поднял (чат удалившегося: обещание политики и ст. 21 ч. 5).

---

## 1. Перепроверка находок прошлых прогонов

| Находка | Статус | Доказательство |
|---|---|---|
| 08-19 H-1 · IDOR в `from-feed` (фото снятых вещей) | **закрыта** | `services/wardrobe_service.py:572-578` — тот же предикат видимости, что в `items.py`; WITHDRAWN → 404 всем |
| 08-19 H · гео-триангуляция до 76 м (D-111) | **закрыта** | `services/geo.py:150-166` — смещение ключуется только `owner_id`; `api/items.py:249-272` `_validate_pin` (диапазоны, согласие, свой город); сырые `Item.lat/lon` наружу не сериализуются (`schemas/item.py:56-61, 80-81`), в сделках координат нет (`schemas/deal.py`) |
| 08-19 M-6 · бакеты S3 не различаются | закрыта | `config.py:2289-2293` |
| 08-19 M-1 · секреты вебхуков в access-логе | закрыта | `logging_setup.py:45-50, 150-157` (`uvicorn.access` под фильтром) |
| 08-19 M · профильные чтения без рейт-лимита | **открыта** | `api/users.py:162-297` — `CurrentUser`, ни одного `enforce`; см. M-8 |
| 09-24 A/B (shop-feed) | без регрессий | `subid` = HMAC(`SUBID_KEY`) (`analytics.py:145-157`); `shop_out` в `analytics_events` не пишется (D-183) |

---

## 2. Findings

### CRITICAL — нет
### HIGH — нет

### MEDIUM (8)

**M-1 · Отзыв трансграничного согласия не останавливает повторную модерацию вещи Даром.**
`backend/app/api/items.py:230-236` — гейт `trans_border_consent` стоит только на загрузке/пересдаче. `backend/app/workers/moderation.py:33-60` (`process_report_recheck`) и `:86-100` (`sweep_stuck_pending`) читают только `Item`+`Category` и зовут `provider.moderate(photo_keys=item.photos)`; в `services/moderation_service.py` слова `consent` нет. `POST /users/me/consent` пишет флаг как прислали (`services/auth_service.py:192`), то есть на бампе версии согласий галку можно снять.
Сценарий: опубликовала с согласием → сняла трансграничную галку → три жалобы (`items.py:953-959`) → фото уходят в Anthropic/Gemini без согласия. Гардероб этот же случай закрыл в 09-04 (`workers/wardrobe.py:76-83`: «читается в момент задачи»); линия Даром отстала.
Fix: в `process_item_moderation` и `process_report_recheck` перед `provider.moderate`:
```python
allow = await session.scalar(select(User.trans_border_consent).where(User.id == item.owner_id))
if not allow: item.status = ItemStatus.NEEDS_REVIEW; return "manual"   # без внешнего вызова
```

**M-2 · Сообщения и фото чата удалившегося аккаунта живут 90/30 дней после сделки, а политика обещает «вместе с учётной записью».**
`backend/app/legal/privacy.md:210`: «При удалении учётной записи: сообщения и фотографии удалившегося пользователя удаляются вместе с учётной записью». Код: `services/account_service.py:108-320` — `ChatMessage` не импортируется и не трогается; `workers/retention.py:135-196` `_chat_purge_predicate` — ветки по `User.deleted_at` нет, якорь только терминал сделки (90 дней текст `chat_purge_days`, 30 дней фото `chat_photo_purge_days`, `config.py:1491-1497`). Удаление возможно лишь без живых сделок (409, `account_service.py:118-129`), поэтому окно ≤90 дней текста (лица/интерьеры на фото ≤30). Ст. 21 ч. 5 152-ФЗ даёт 30 дней на прекращение обработки — текстовое окно его превышает, и вторая сторона всё это время читает переписку удалившейся.
Fix (с учётом 30-дневной реактивации D-33): отдельный проход в ретеншне рядом с `purge_deleted_user_signals` (`retention.py:694`):
```python
gone = select(User.id).where(User.deleted_at < now - 30d)
UPDATE chat_messages SET text='', image_key=NULL, image_removed_at=now WHERE sender_id IN gone  # + storage.delete ключей
```
либо привести п. 210 политики к факту («в течение 30 дней» — тогда фото уже укладываются, текст — нет).

**M-3 · Фото отклонённых и снятых вещей остаются в ПУБЛИЧНОМ бакете ещё 7 дней.**
`workers/moderation.py:67` ставит `REJECTED` без `storage.delete`; в `moderation_service.py` и `workers/moderation.py` ни одного `.delete(` (grep). Физически объект убирает только `retention.py:92-132` через `photo_purge_days=7` (`config.py:1488`). Объект public-read с `Cache-Control: public, max-age=31536000, immutable` (`storage.py:86`), URL известен владелице (`items.py:139`) и всем, кто видел карточку до снятия. `favorite_service.py:235-242` + `favorites.py:207` отдают все `photo_keys` вещи в состоянии `gone` каждому, кто её сохранял.
Сценарий: кадр с человеком/запрещёнкой отклонён именно за это — и семь суток доступен по прямой ссылке (и в кэшах) любому, у кого она есть; снятая по жалобам вещь остаётся в «Избранном» жаловавшихся с живыми фото.
Fix: для вердиктов «человек в кадре / запрещёнка / не предмет» и для takedown удалять объекты сразу после коммита (образец — `autopost/service.py:940-955` `_deal_files` + `_delete_files`), пересдача B-53 для этих причин и так требует новые кадры; в `favorite_service` для `gone` отдавать `photo_keys=[]`.

**M-4 · Текстовый чат сделки без рейт-лимита.**
`backend/app/api/deals.py:545-568` (`chat_send`) и `services/chat_service.py:83-100` — ни одного `enforce`; единственный `enforce` в файле — фото (`deals.py:675`). Каждое сообщение — строка в БД + WS-фанаут обоим (`:593-594`) + пересчёт `unread_by_deal`.
Сценарий: участник живой сделки шлёт 2000 символов в цикле → рост `chat_messages`, флуд WS контрагенту. Ограничено живой сделкой → не HIGH.
Fix: перед `post_message`: `await enforce(redis, [Window(f"rl:chat-text:user:{user.id}", 60, 60), Window(f"rl:chat-text:deal:{deal_id}", 300, 3600)])`, значения — в `config.py` по образцу `chat_photo_*` (`:602-604`).

**M-5 · Чтение ПД людей операторами CRM без журнала (телефоны, переписка, фото гардероба).**
- `api/admin.py:999-1022` `GET /admin/users` (поиск `q` по номеру, `limit` ≤100) и `:1035-1073` карточка — `phone` целиком (`schemas/admin.py:173-200`), роль `ModeratorUser` (любая приглашённая учётка), ни `enforce`, ни `audit_service.record`; `:1238-1285` `/admin/pickup-requests` — `phone` + `contact_name`.
- `api/admin.py:818-855` транскрипт сделки: текст всегда, фото при триггере (спор/жалоба) — след только `_log.info` (`:840-846`, Loki 30 дней), не `admin_audit_log` (3 года); комментарий `:837` про «общий пароль D-50» устарел с D-139.
- `api/admin_analytics.py:926` отчёт «образы дня» отдаёт `storage.url(wi.cutout_photo_key or wi.original_photo_key)` — оригинал кадра чужого гардероба (по `storage.py:9` «могут включать интерьеры квартир», D-66) любому модератору без повода и без журнала.
`AdminAuditAction` намеренно не пишет просмотры (`models/enums.py:591-593`), но для мудборда исключение уже сделано (`moodboard_service.py:514-523` `MOODBOARD_PHOTO_VIEW`) — телефон, переписка и интерьер той же чувствительности.
Fix: (1) в списке `/admin/users` отдавать маску `+7•••••1234`, полный номер — в карточке; (2) `audit_service.record(session, USER_CARD_VIEWED | DEAL_TRANSCRIPT_VIEWED | WARDROBE_PHOTO_VIEW, moderator_id=mod.id, target_id=…)` по образцу мудборда; (3) `Window(f"rl:admin-users:{mod.id}", 60, 60)` на список; (4) в `daily-looks` не отдавать `original_photo_key`, только `cutout` (без фона интерьера нет).

**M-6 · Аналитика без ключей D-183: денилист ПД не рекурсивен, props старых типов без формы и потолка.**
`api/analytics.py:73` `props: dict[str, Any] | None` без ограничений; `:177-182` `_validate_event` проверяет только верхний уровень; `:411-413` форма (`actor_props_violation`: ≤12 ключей, строки ≤64, без вложенности) — только при `actor_on`; `:414-417` схема типа — только при `actor_on` или `CLIENT_CLOSED_TYPES`. Гард `emit` тоже top-level (`services/analytics.py:263-266`). Прод-гард ключей **тихо** выключает привязку при слабом/дублирующем ключе (`config.py:2343-2392`).
Сценарий: ключи не заданы/отвергнуты → авторизованный клиент шлёт `client:claim_stub` с `{"meta":{"phone":"+7…","text":"…"}}` или строку в мегабайты → ложится в JSONB на 365 дней, читается супер-админом в `/admin/analytics/events`. 50 событий × 200 батчей/ч.
Fix: `api/analytics.py:411` убрать `and actor_on`; `:414` убрать условие; денилист сделать рекурсивным по вложенным dict/list.

**M-7 · Телефон из `?q=` поиска CRM попадает в access-лог → Loki → `/admin/logs/dump`.**
`core/logging_setup.py:45-50, 85-90` — `uvicorn.access` пишет `full_path` с query; `_RedactSecrets` маскирует только значения секретных настроек (`:127-136`). `api/admin.py:1006` `q` → `services/admin_user_service.py:200` `User.phone.ilike`; `admin.py:1574` → `ops_notify_admin.py:49` `phone.like`. `docker/start-api.sh:37` access-лог включён. Дамп — `api/ops.py:119-143` (супер-админ). Рядом в каждой строке IP клиента (`--proxy-headers`).
Fix: в `_RedactSecrets.filter` для `uvicorn.access` резать `record.args[2] = record.args[2].split("?")[0]`; либо `--no-access-log` + свой middleware с `request.url.path`.

**M-8 · (перенос с 08-19, не закрыт) публичный профиль и список вещей без рейт-лимита.**
`api/users.py:162-207` `/users/{id}/public`, `:210-297` `/users/{id}/items` — `CurrentUser` (даже не `ActiveUser`), последовательные id, ни одного `enforce`. Выгрузка имени, лица, рейтинга и вещей всей базы одним циклом; это же первый шаг любой гео-атаки.
Fix: `enforce(redis, [Window(f"rl:profile-read:{viewer.id}", 120, 60)])` в обеих ручках.

### LOW (15)

- **L-1 · Политика противоречит D-183.** `legal/privacy.md:78`: «Функция сопоставления псевдонима сеанса с конкретным пользователем в сервисе отсутствует» — при этом `services/analytics.py:133-142` `actor_id_for(user_id)` именно такая функция (стабильный на 180 дней псевдоним, `account_service.py:213-219` им и находит строки человека). `docs/DECISIONS.md:7606-7620`: владелец 12.10 сознательно не правит тексты, обещано письмо в РКН + уведомление. Фиксирую как принятый риск; срок письма не назван — назвать.
- **L-2 · Копия фото вещи для автопостинга переживает оригинал.** `services/autopost/service.py:2102-2111` кладёт `autopost-src/deals/…` (приватный бакет); `_deal_files` (`:940-950`) чистит только при отказе/снятии/истечении/удалении аккаунта; после публикации (`:1038`, `:2705`) `source_photo_key` не обнуляется; свипа `autopost-src/` в `retention.py` нет (grep = 0). Оригинал в `items/` уйдёт через 7 дней, копия — пока жива публикация. `privacy.md:143` это прямо обещает («до удаления публикации»), поэтому LOW; но после публикации источник не нужен (в канале — креатив `image_key`). Fix: при `PUBLISHED` обнулять `source_photo_key` + `storage.delete`.
- **L-3 · Аватар без рейт-лимита.** `api/users.py:447-468` — Pillow-декод + PUT + DELETE на каждый запрос, `enforce` нет.
- **L-4 · Обложка анонса читается целиком до проверки размера.** `api/events.py:70` `await cover.read()` вместо `read_upload_capped` (`ModeratorUser`, низкий риск).
- **L-5 · Нет общего потолка тела запроса** (`api/analytics.py:572-576` это признаёт): Pydantic парсит всё тело до валидации. Fix: `Content-Length`-middleware (64 КБ для `/analytics/*`) или `buffering.maxRequestBodyBytes` в Traefik.
- **L-6 · `user.id` в warn-логах дропов аналитики** рядом с типом события и значением (`api/analytics.py:429-435, 469, 475`). Fix: усечённый sha256 или ничего.
- **L-7 · Клиентские логи без скраба.** `api/client_logs.py:80-91` — `ev.msg[:4000]` как есть с `user={id}`. Fix: `re.sub(r"\+?7\d{10}|Bearer\s+\S+", "***", line)`.
- **L-8 · Тело ответа ЮKassa в лог** (`services/billing_service.py:534`, `body=%.300s`): в запросе чека лежит `receipt.customer.phone` (`:486-488`), ошибка валидации может его процитировать. Fix: логировать только `code`.
- **L-9 · Ключи приватных объектов в warning ретеншна** (`workers/retention.py:243, 333, 1058`, `moodboard_service.py:313`). Без presign не открываются; печатать id/счётчик.
- **L-10 · Энумерация id через `POST /users/{id}/report`.** `api/users.py:332-386` + `services/user_block_service.py:55-62`: несуществующий id → 404 до дедупа и квоты, существующий (в т.ч. удалённый/скрытый) → 204; квота 10/сутки тратится только на успех. У `/public` оба случая 404. Fix: при `None` отвечать 204 без строки.
- **L-11 · CSP CRM `connect-src 'self' https:`** (`frontend-admin/nginx.conf:32`) при токене в `localStorage` (`stores/auth.ts:34,78`, принято R-55) — любой XSS утащит токен на любой https-хост. Fix: точный хост API (комментарий `:12-13` это и планирует).
- **L-12 · Passkey `user_verification=PREFERRED`** (`services/passkey_service.py:113,168`) — второй фактор поверх пароля, поэтому LOW. Fix: `REQUIRED`.
- **L-13 · Фото вещи Даром в публичный TG-канал без opt-in отдающей** (`autopost/service.py:2015-2033` фильтры: не удалена, не забанена, город, есть фото). Основание — лицензия ToS 5.3 и Цель 15 политики (`privacy.md:139-144`, добавлена в этом диффе); имён/места в посте нет (`autopost/geometry.py:46`, `schemas/autopost.py:131-136`). Юридическая позиция за владельцем; технически PASS.
- **L-14 · Ключ AppMetrica закоммичен** в `mobile/eas.json:15, 28, 43, 60` — клиентский ключ, в бандле всё равно; риск — чужой спам в кабинет. Не ротировать без нужды.
- **L-15 · `scripts/core_users_dump.py:26-27` использует `jwt_secret` как HMAC-ключ псевдонима** — переиспользование секрета подписи токенов для другой цели. Fix: отдельный ключ или `ANALYTICS_ACTOR_KEY`.

---

## 3. Что проверено и держится (PASS)

**Фото и S3.** Все загрузки — `read_upload_capped` + проверка длины ДО декода, `process_image` (формат по декоду, EXIF/GPS-strip, 50 Мп), ключ только `storage_key`/серверный (items, wardrobe, chat `deals.py:675-720`, tryon, look, model, avatar, vision, moodboard, autopost). Ни одна Pydantic-схема не принимает storage-ключ от клиента; `tryon_model_key` ставится только сервером (пресет или свой кадр). IDOR на чтение закрыт: чат — `_assert_participant` на send/read (`chat_service.py:80, 87, 122, 170`), presigned только в `ready` (`deals.py:419-436`), при жалобе `hidden` без ссылки; гардероб — `_owned`; `tryon_results.user_id`; WITHDRAWN → 404. Жизненный цикл фото тела: `tryon-src/` delete-after-fetch + свип 24 ч; свой кадр модели удаляется при замене и удалении аккаунта (`account_service.py:140-145`). Прокси `uploads.` подменяет только netloc, SigV4 валиден (`storage.py:257-264`, Traefik `passHostHeader=false`); прод-гард https (`config.py:2050`). Мудборд в CRM: контакты и фото только супер-админу, presign 600 с, `no-store` (`storage.py:72-86`), каждая выдача → `MOODBOARD_PHOTO_VIEW`.

**Трансграничная передача.** `core/egress.py:23-78` — Anthropic/Gemini/fashn/OpenAI/DataForSEO через KZ CONNECT-прокси, Telegram и пуши — под флагами; голые клиенты только у РФ-резидентов (Sigma, ЮKassa, Метрика, SmartCaptcha, Loki, Wordstat) и CDN магазинов (с SSRF-хуком). Минимизация: vision-модерация — байты фото + категория (`moderation.py:1363, 1454, 1486`), текст-скрин — title/description/condition_note в nonce-ограждении (`:1714-1760`); `stylist.py:6`, `gpt_image.py:19-21`, `shop_frames`, `vision_detect`, `look_caption`, `outfit_service`, `daily_look_service` — ни телефона, ни имени, ни user_id, ни города человека; погода — центр города из `CITY_CENTERS` (`weather.py:495, 526-528`). Гейты согласия: автоопределение `api/vision.py:53` и `workers/wardrobe.py:81-83`; примерка `api/tryon.py:177`, `look_tryon.py:138`, `tryon_model.py:106`; пэкшот там же; пуши `push_service.py:418-428`; Telegram `tg_bot_service.py:57, 271`; код входа — только код в `chat_id`, телефон ОТ Telegram сверяется HMAC-ом (`tg_code_service.py:120-128, 212-215`). Вырезка фона — self-host, без httpx. Мудборд: зарубежных вызовов нет (`moodboard_package`/`bridge.py` локальные).

**Логи.** `_RedactSecrets` по именам полей `token/secret/password/api_key/_key` ≥12 символов, на корневых хендлерах + `httpx/arq/hpack/h2` + `uvicorn.*` (`logging_setup.py:52-55, 127-157`); `hpack/h2` на WARNING; в auth/SMS телефон и код не логируются (`sms_service.py:202` маскирует), рефералка — HMAC телефона; `AppError`/422 — только метод/путь/код, без значений (`errors.py:97-98, 126-142`). Catch-all хендлера нет, `debug` выключен — стек клиенту не уходит. `/docs`, `/redoc`, `/openapi.json` в проде сняты (`main.py:233-243`).

**Аналитика D-183.** `actor_id` = HMAC(`ANALYTICS_ACTOR_KEY`, "actor:v1:"+user_id)[:24], только из JWT (`api/analytics.py:393, 454`), в `ClientEventIn` поля нет, `CLIENT_RESERVED_PROP_KEYS` роняют подделку (`:177-178`); наружу не отдаётся ни одной ручкой (`EventRow` `admin_analytics.py:792-801`); сырой поток — только `SuperAdminUser` (`:767-769`); учётки CRM человеком не становятся. В actor-режиме props: ≤12 ключей, `[a-z_]{1,40}`, строки ≤64, без вложенности, `product_id`/`store_id` вырезаются, `dwell_ms` режется до схемы. Рейт-лимиты: 200 батчей/ч на пользователя, суточные капы по заходам/событиям, публичный батч по /24 + глобальный суточный. IP/UA в `analytics_events` нет (`models/analytics_event.py:27-56`). Ретеншн: 365 дней строки с session/actor, 180 дней снятие привязки, смена версии ключа отвязывает; удаление аккаунта — `DETACH_VALUES` в той же транзакции (`account_service.py:213-225`). SQL — ORM; `text()` только у `liquidity_cohort_sql` из констант.

**AppMetrica D-165 и лендинг.** Четыре события без параметров, `setUserProfileID` не вызывается, `locationTracking:false`, crash/revenue/appOpen off (`mobile/src/lib/appMetrica.ts:43-78`); телефон/имя/user_id/координаты не уходят. Метрика: `webvisor:false`, `trackForms` нет, `clickmap:true` (`frontend-landing/index.html:172-184`); `/mood` на тех же настройках, цели без параметров; `userParams`/`setUserID` нигде. VK pixel — `pageView` + `reachGoal`, URL с `/i/<token>` обезличивается. Кука `swap_mb`: случайный токен, HttpOnly, SameSite=Strict, Secure (прод-гард роняет старт при `False` с включённым набором — `config.py:2140-2145`), Path=/moodboard, 3 дня (`api/moodboard.py:164-175`).

**CRM.** Нет basic-auth в nginx — защищает API-auth; CSP `script-src 'self'`, `X-Frame-Options DENY`, `nosniff`, `Referrer-Policy no-referrer` во всех `location` (`nginx.conf:32-61`); `v-html` в `src/` нет; все `target="_blank"` с `noopener`; `lib/download.ts` — blob-URL, имена константы. Auth: роль из БД per-request, jti-денайлист, passkey обязателен приглашённым (`deps.py:245-300`), супер-админ `:324-330`; scrypt + dummy-hash (`core/security.py:69-127`); инвайт `token_urlsafe(32)`/sha256/72 ч; отключение — `bump_tv` в той же транзакции; passkeys: челлендж GETDEL, rp_id/origins из settings, clone-counter. `/admin/logs/*` — супер-админ.

**Чат D-80, жалобы, блоки, сделки.** Участие на send/read, терминальная сделка read-only, фото 20/ч + 40/сделку/сутки + 5/мин, текст ≤2000, WS только двум сторонам (`deals.py:593-594`, `ws/manager.py:53`). Жалоба: self → 422, `ActiveUser`, 24-ч дедуп по паре/сообщению, 10/сутки с откатом ключа при 429; ответ 204 ничего не раскрывает; в CRM — id/имя/аватар, телефона нет. Сделки: все мутации проверяют сторону (`deal_service.py:351, 406, 445, 554, 591, 646, 728, 908, 1014, 1183`); `/partner` — whitelist без телефона/гео, недоступен в REQUESTED/CANCELLED.

**Удаление аккаунта D-33 и ретеншн.** `delete_account` (`account_service.py:108-320`) в одной транзакции: `deleted_at`, имя/склонения/аватар/bio/гео/согласия → NULL, свой кадр модели, вещи → REJECTED с `terminal_at`, гео-пин снят, device tokens, TG-привязка (`chat_id` NULL, DISABLED), намерения/вкус/журнал Shop, аналитика отвязана, примерки, гардероб + копии в чужих шкафах, незапущенные автопосты; объекты S3 после коммита. Ретеншн: телефон → `pseudo:HMAC` через 30 дней, `purged:` через 12 мес (`retention.py:337-388`); сигналы/закладки удалённых — через 30 дней grace (`:694-789`); мудборд — 30 дней с отправки (контакты, IP, фото → NULL, `anonymized_at`), черновик 3 дня, свип сирот 24 ч (`:960-1059`). Реактивация — явная, одноразовый тикет, согласие заново (`auth.py:160-169`, `auth_service.py:89-103`). Миграция `c7d4a9e1f2b3` добрала бэклог TG-привязок удалённых.

**Согласия.** `PATCH /users/me` пишет lat/lon только при `geo_consent` (`users.py:411-415`); `_validate_consent` требует точного совпадения версии; стартовая сверка `_check_consent_version` (`main.py:130-169`, лог, не raise). Правило §12.2 (цели на договорном основании без бампа `consent_version`) применено к Целям 12-15 в этом диффе — задокументировано в самих текстах (`pd-consent.md`, редакция 26.09), юридическая позиция за владельцем.

**Мудборд D-182 (публичная часть).** `X-Moodboard: 1` + CORS-список + `SameSite=Strict`; honeypot/тайминг → тихий 201 с пустышкой; квоты по IP/подсети/глобальная, капча дважды с путём `captcha_unavailable`; `PhotoBodyLimitMiddleware` режет тело до разбора multipart (`api/moodboard.py:79-148`); размер исходника по заголовку до декода (`moodboard_service.py:232-242`), лок одной загрузки на заявку; после отправки `resume_token_hash` = NULL — по старой куке ничего не открыть; ПД в логи не пишутся (только id и флаги). Ключ `moodboard/{id}/{kind}-{sha256[:16]}.jpg` — приватный бакет.

---

## 4. Только владелец — в UI Coolify (из репозитория не видно)

1. `ANALYTICS_ACTOR_KEY` / `SUBID_KEY` заданы и приняты гардом (строка `swap.startup`: `actor_enabled=true`) — иначе действует M-6.
2. `TRUST_PROXY_HEADERS=true` — иначе все пер-IP окна (вход, мудборд, жалобы) обходятся одним заголовком, а `consent_ip` мудборда — IP Traefik (08-19 H-6, гард только warn).
3. `MOODBOARD_ENABLED` — если набор закрыт, выключить: публичная форма с заливкой фото без auth.
4. `TRUSTED_HOSTS` не `["*"]`.
5. Письмо в РКН по D-183 (L-1) — дата.

---

## 5. Вердикт

**security approve** по линии «Данные и ПД»: 0 CRITICAL, 0 HIGH, 8 MEDIUM, 15 LOW.

Порядок закрытия MEDIUM (по цене/риску): M-1 (3 строки в воркере, закрывает незаконную передачу) → M-7 (1 строка в фильтре) → M-2 (решить: код или текст политики) → M-3 → M-4/M-8 (по одному `enforce`) → M-6 (два условия) → M-5 (аудит + маска).
