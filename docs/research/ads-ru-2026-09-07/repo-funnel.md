# Репо: воронка, ссылки, аналитика

> Источник: **только чтение репозитория** `/Users/bob/work/swapswap` на 2026-09-07, ветка `main`, дерево чистое (`fc9d44b upd`).
> Веб НЕ использовался. Все ссылки в колонке «источник» — пути в репозитории (файл:строка).
> Даты в колонке «дата» — это даты, ЗАЯВЛЕННЫЕ в комментариях кода / DECISIONS.md, а не даты коммитов (кроме отдельно помеченных).

---

## Что проверено

| Что | Файлы |
| --- | --- |
| Лендинг целиком | `frontend-landing/index.html`, `src/router.ts`, `src/lib/{analytics,acquisition,apk,stores,device,api}.ts`, `src/pages/*.vue` (10 страниц), `src/components/{InstallSection,CtaSection,PickupRequestForm,GetAppPage}.vue`, `public/{robots.txt,sitemap.xml,swap.apk}`, `vercel.json`, `nginx.conf`, `.env.example` |
| Мобилка | `mobile/app.json`, `mobile/package.json` (полный список зависимостей), `mobile/App.tsx`, `mobile/src/lib/telemetry.ts`, `mobile/src/lib/distribution.ts`, `mobile/src/navigation/RootNavigator.tsx` |
| Бэкенд: аналитика | `backend/app/models/{analytics_event,acquisition_click,user,pickup_request}.py`, `backend/app/services/{analytics,acquisition_service}.py`, `backend/app/api/{analytics,admin_analytics,auth,items,app_version}.py`, `backend/app/workers/metrika_conversions.py`, `backend/app/core/config.py` |
| Все emit-точки | `grep -rn 'analytics.emit(' backend/app` — 60+ call sites, перечислены ниже |
| Решения | `docs/DECISIONS.md` (D-34, D-60, D-78, D-82, D-83…D-84, D-86), `docs/architecture/analytics.md` (весь, §1–§7), `CLAUDE.md` |
| Готовые маркетинговые артефакты | `marketing/README.md`, `marketing/keywords/README.md`, `marketing/{booklet,banner_universal,direct_creatives,direct_app,direct_tg,wordstat}.py` |
| Прод-конфиг | `/Users/bob/work/swapswap/.env.prod` (проверено НАЛИЧИЕ ключей, значения секретов не выписываются) |

**Не проверялось** (вне задачи или недоступно из репо): реальные значения `VITE_*` на Vercel; фактические настройки кабинетов Директа/VK; содержимое счётчика Метрики 111239095; реальный трафик и цифры.

---

## Факты

### A. Аналитика лендинга (веб-слой)

| claim | значение | источник | дата | уверенность |
| --- | --- | --- | --- | --- |
| На лендинге стоит Яндекс.Метрика | counter id `111239095`, `webvisor:false`, `clickmap:true`, `trackLinks:true`, `accurateTrackBounce:true`, `ecommerce:'dataLayer'` | `frontend-landing/index.html` (сниппет `ym(111239095,'init',…)`); дубль id в `src/lib/analytics.ts:118` (`YM_ID = 111239095`) | 2026-08-02 (выключение вебвизора) | high |
| На лендинге стоит пиксель VK Ads (Top.Mail.Ru) | id `3784172` | `frontend-landing/index.html`; `src/lib/analytics.ts:117` (`TMR_ID = '3784172'`) | — | high |
| Вебвизор Метрики выключен НАМЕРЕННО | «он пишет записи сессий вместе с вводом, а на странице есть форма заявки с именем и телефоном» | `frontend-landing/src/lib/analytics.ts:108-110`, `index.html` | 2026-08-02 (owner) | high |
| **Загрузка ОБОИХ счётчиков отложена** до `swap:mounted` или 3500 мс, что раньше | `w.setTimeout(boot, 3500)`; замеры в комментарии: `mc.yandex.ru/metrika/tag.js` — 111 КБ, `top-fwz1.mail.ru/js/code.js` — 19 КБ, наш бандл 68 КБ JS + 15 КБ CSS | `frontend-landing/index.html` (блок `__swapDeferScript`) | 2026-08-22 (owner-фидбэк «грузится очень долго») | high |
| Явно признанная цена этой отсрочки | «Что теряется: посетители, закрывшие страницу ДО того, как счётчик успел загрузиться… Верхняя граница потери — визиты короче ~3.5с» | `frontend-landing/index.html`, тот же блок | 2026-08-22 | high |
| SPA-просмотры досылаются вручную | `router.afterEach` → `trackPageView()`; ПЕРВАЯ навигация НЕ досылается (иначе двойной PageView и фальшивое улучшение отказов) | `frontend-landing/src/router.ts:477-516` | 2026-08-05 (owner, отладка Метрики) | high |
| На `/i/<токен>` адрес обезличивается до `/i/` перед отправкой в оба счётчика | зеркальные реализации: `window.__swapAnalyticsUrl` в `index.html` и `analyticsUrl()` в `analytics.ts:274-277` | `frontend-landing/index.html`, `src/lib/analytics.ts` | — | high |
| Счётчиков НЕТ в политике обработки ПД | «⚠️ Обоих счётчиков нет в политике обработки ПД: она описана про приложение, про сайт и куки там не сказано ничего» | `frontend-landing/src/lib/analytics.ts:112-113` | — | high |

### B. Цели Метрики / VK, которые уже шлёт лендинг

Все цели — из union-типа `Goal` в `frontend-landing/src/lib/analytics.ts:135-183`. Каждая шлётся в ОБА счётчика одним вызовом `reachGoal()` (`analytics.ts:185-188`).

| Цель (идентификатор) | Когда шлётся | Источник |
| --- | --- | --- |
| `download_click` | ЛЮБОЙ клик установки (общий счёт) | `analytics.ts:196-203` (`reachDownloadGoal`) |
| `download_apk` | прямая загрузка APK | `CtaSection.vue:39,69`, `InstallSection.vue:216` |
| `download_google_play` | клик по бейджу Google Play | `CtaSection.vue:32`, `InstallSection.vue:97` (через `STORES`), `GetAppPage.vue` (авто-редирект) |
| `download_app_store` | клик по бейджу App Store | те же места |
| `download_rustore` | клик по бейджу RuStore — **бейдж появляется только если задан `VITE_RUSTORE_URL`** | `lib/stores.ts:40-42` |
| `install_view` | микроконверсия «долистал до секции установки и задержался 1000 мс» | `InstallSection.vue:37-58`, `analytics.ts:144-217` |
| `pickup_request` | заявка на выезд ОТПРАВЛЕНА и сервер принял — **только из модалки на главной** | `PickupRequestForm.vue:181` |
| `pickup_request_zaberem` | то же, но с посадочной `/zaberem` — шлётся **ВМЕСТО**, не в дополнение | `PickupRequestForm.vue:181`, `analytics.ts:157-169` |
| `pickup_form_start` | первый ввод в любое поле формы (микроконверсия), один раз за жизнь формы | `PickupRequestForm.vue:138` |
| `pickup_form_start_zaberem` | то же с `/zaberem`, ВМЕСТО | `PickupRequestForm.vue:138` |

| claim | значение | источник | дата | уверенность |
| --- | --- | --- | --- | --- |
| Каждую цель надо ЗАВЕСТИ РУКАМИ в Метрике | тип «Целевое событие · ex JS-событие», идентификатор в точности равен строке из кода; **незаведённая цель не ломает сайт — событие улетает в пустоту** | `frontend-landing/src/lib/analytics.ts:120-134` | — | high |
| Правило «одно действие = РОВНО одна цель» | пара «общая + уточняющая» на одну отправку создавала ловушку: цель с условием «Содержит» ловит обе, и одна заявка считается двумя | `analytics.ts:125-133` | 2026-08-05 (owner) | high |
| Единственное осознанное исключение из этого правила — скачивание | `download_click` + конкретный путь шлются парой; цели непересекающиеся по подстроке | `analytics.ts:130-133,196-203` | 2026-08-05 | high |
| **Уже был инцидент: кампания в Директе простояла с нулями 07.08.2026** | причина зафиксирована в коде: между заходом на страницу и заявкой не было НИ ОДНОГО события, а «Максимуму конверсий» нужно **~10 конверсий в неделю**, чтобы выйти из обучения; заявка столько не набирала, и алгоритм не показывал рекламу вообще | `analytics.ts:146-156` (`install_view`), `analytics.ts:170-181` (`pickup_form_start`) | 2026-08-07 (дата инцидента), фикс позже | high (как утверждение репо) · **число «~10/неделю» — из комментария кода, НЕ из справки Яндекса, не подтверждено первоисточником** |
| Микроконверсии заведены именно как лекарство от этого | `install_view` и `pickup_form_start` ставятся в Директе **второй целью с МЕНЬШЕЙ ценностью**, главная остаётся прежней | `analytics.ts:150-155,175-177` | 2026-08 | high |
| `install_view` защищён от «конверсии = скролл» | флаг модульного уровня `installViewSent` (сбрасывается только полной перезагрузкой = визитом) + выдержка 1000 мс + `rootMargin: '0px 0px -25% 0px'` вместо threshold | `analytics.ts:205-217`, `InstallSection.vue:37-58` | — | high |

### C. Мост «реклама → регистрация» (единственная сквозная атрибуция, что есть)

| claim | значение | источник | дата | уверенность |
| --- | --- | --- | --- | --- |
| Схема моста | лендинг ловит `utm_*` из URL → `sessionStorage` → при клике «скачать» шлёт `POST /analytics/acquisition` → бэк пишет строку с **sha256(IP)** → при создании нового юзера ищет последний клик с тем же хэшем IP за **72 часа** и штампует `User.acq_*` | `frontend-landing/src/lib/acquisition.ts`, `backend/app/services/acquisition_service.py`, `backend/app/api/auth.py:132` | 2026-08-12 (owner) | high |
| **Захватываются ровно 4 UTM-ключа** | `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`. Каждый режется до 64 символов | `frontend-landing/src/lib/acquisition.ts:17` (`UTM_KEYS`); зеркало на бэке — `backend/app/api/analytics.py` (`AcquisitionIn`), `models/acquisition_click.py` | 2026-08-12 | high |
| **`utm_term` НЕ захватывается вообще** | его нет ни в `UTM_KEYS`, ни в `AcquisitionIn`, ни в колонках `acquisition_clicks`, ни в `users.acq_*` | те же файлы (отсутствие проверено грепом `utm_term` по репо — 0 совпадений) | 2026-09-07 (проверка) | high |
| **`yclid` / `gclid` / VK-clickid НЕ захватываются** | ни в лендинге, ни в схеме бэка; греп `yclid|gclid|rb_clickid|erid` по репо — 0 совпадений вне node_modules | проверка грепом | 2026-09-07 | high |
| Хранилище UTM — `sessionStorage`, last-touch | новые метки перезаписывают старые; в private-режиме недоступно → атрибуции просто нет (ошибка глотается) | `acquisition.ts:46-68` | — | high |
| Есть фолбэк по HTTP-рефереру | распознаются `vk.com`, `instagram.com`, `t.me`, `ok.ru`, `dzen.ru`, `ya.ru`/`yandex.*`, `google.*` → `utm_medium='referral'`; **явный UTM всегда побеждает реферер** | `acquisition.ts:24-44` | — | high |
| Telegram/WhatsApp реферер НЕ шлют | «их трафик без метки неотличим от прямого захода… к ссылкам в постах ТГ всегда дописывать `utm_source`» | `acquisition.ts:21-23` | — | high |
| Точки, где шлётся `acquisition` | (1) любая кнопка скачивания (через `reachDownloadGoal` → `sendAcquisition(path)`), (2) приземление QR на `/get` c `platform` = `get_android`/`get_ios`/`get_desktop` | `analytics.ts:202`, `GetAppPage.vue:31` | 2026-08-12 / 2026-08-31 | high |
| Окно матчинга | `MATCH_WINDOW = 72 часа` | `acquisition_service.py:403` | — | high |
| **Ретеншн кликов — 7 дней**, потом физическое удаление | `RETENTION_DAYS = 7` | `acquisition_service.py:404-405` | — | high |
| Штамп ставится ТОЛЬКО для нового юзера и только один раз | `.where(User.id == user_id, User.acq_source.is_(None))`, вызов только при `is_new` | `acquisition_service.py:440-471`, `api/auth.py:132` | — | high |
| Rate-limit публичного эндпоинта | 30 запросов / 60 сек на IP | `backend/app/api/analytics.py` (`Window(key=f"rl:acq:{ip}", limit=30, window_sec=60)`) | — | high |
| **Погрешность признана самими авторами** | «CGNAT оператора может свести чужие клики на один IP — для альфы **в одной Казани** это принятая погрешность, а не баг»; «атрибуция ПРИМЕРНАЯ by design», «не для биллинга» | `models/acquisition_click.py` (докстринг), `acquisition_service.py:1-13`, `models/user.py:144-152` | 2026-08-12 | high |
| Почему только IP, без user-agent | клик по QR/кнопке — в браузере телефона, регистрация — из приложения (okhttp/CFNetwork), UA никогда не совпадёт | `acquisition_service.py:9-12` | — | high |

### D. Продуктовые события в БД (что уже пишется и годится в конверсии)

Хранилище: таблица `analytics_events` — `event_type` (≤60, индекс), `session_id` (sha256(token)[:16], **не** user_id), `item_id`/`deal_id` (BigInteger **без FK**), `props` JSONB, `created_at`; составной индекс `(event_type, created_at)` (`backend/app/models/analytics_event.py`).

**Инвариант:** `emit()` кладёт строку в транзакцию вызывающего — событие коммитится тогда и только тогда, когда коммитится бизнес-действие (`backend/app/services/analytics.py:60-82`).

#### D.1 Серверные события — вся цепочка «клик → отдал вещь»

| event_type | Что означает | Где эмитится | Годится как конверсия |
| --- | --- | --- | --- |
| `sms_sent` | запрошен код входа (**pre-auth**, без телефона и коррелятора) | `api/auth.py:77` | вход воронки регистрации |
| `sms_verified` | код принят, вход состоялся; `props.is_new_user` в service-варианте | `api/auth.py:105`, `services/auth_service.py:73` | **РЕГИСТРАЦИЯ** |
| `account_reactivated` | восстановление soft-deleted аккаунта | `services/auth_service.py:103` | — |
| `consent_granted` / `tryon_consent_granted` / `trans_border_consent_granted` / `telegram_consent_granted` | согласия 152-ФЗ, `props.platform` | `services/auth_service.py:205,249,295,330` | шаг онбординга |
| `feed_loaded` | **открытие ленты** (только первая страница, не пагинация), `props.feed_mode`, с `session_id` | `api/items.py:708-714` | активация |
| `swipe_right` | свайп вправо = `Favorite`; **не инфлируется** идемпотентным повтором | `services/favorite_service.py:122` | вовлечение |
| `favorite_hint_shown` | показ баннера «сердечко ≠ заявка» | `services/favorite_service.py:142` | — |
| `item_uploaded` | **ПЕРВАЯ/любая публикация вещи** (только create, resubmit отдельным событием), `item_id`, `props.category_id` | `services/item_service.py:129` | **КЛЮЧЕВАЯ КОНВЕРСИЯ «привели ОТДАЮЩЕГО»** |
| `item_moderated:active` / `:rejected` / `:needs_review` | вердикт нейромодерации (авто и ручной, `props.manual`) | `workers/moderation.py:77,116`, `services/moderation_service.py:914,1071,1415,1451` | вещь попала в ленту |
| `item_resubmitted` | повторная подача после отказа, `props.attempt` | `services/moderation_service.py` | — |
| `deal_requested` | «Хочу забрать» → `Deal(REQUESTED)`, `item_id`+`deal_id` | `services/deal_service.py:307` | **заявка** |
| `deal_accepted` | отдающий принял → `HOLD` | `services/deal_service.py:365` | договорились |
| `giver_confirmed` | отдающий подтвердил передачу | `services/deal_service.py` (T2) | — |
| `deal_completed` | **ПЕРЕДАЧА СОСТОЯЛАСЬ**; на ВСЕХ settle-путях, `props.settled_by ∈ {receiver, auto, admin}` | `services/deal_service.py` (`_settle_to_giver`) | **«ОТДАЛ ПЕРВУЮ ВЕЩЬ»** |
| `deal_declined` / `deal_cancelled` (`props.by ∈ giver|receiver|request_timeout|agreed_timeout`) / `deal_disputed` | отвал сделки | `deal_service.py:399,450,616,1526` | знаменатель отвала |
| `deal_condition_ok` / `deal_condition_mismatch` | чек состояния при приёмке (D-54) | `deal_service.py:592,596` | качество модерации |
| `post_dispute_opened` / `post_dispute_resolved` | пост-споры D-59 | `deal_service.py:703,765` | красный флаг >30% |
| `event_seen` | первый показ офлайн-эвента, `props.event_id` | `services/event_service.py:238` | D-49 |
| `tryon_started` / `tryon_spend` / `tryon_no_credits` / `look_tryon_no_credits` | примерка; **в props только duration/error_code — НИКОГДА ключ/URL фото** | `api/tryon.py:97,129,179,185`, `api/wardrobe.py:1231` | монетизация |
| `daily_look_promo_shown`, `daily_look_hidden` | лента «Сегодня» | `services/daily_look_service.py:397`, `api/wardrobe.py:1059` | гардероб |
| `bot_linked` (`props.source`, `props.bonus_granted`), `bot_bonus_granted`, `tg_unlinked` (`props.reason`), `tg_ticket_issued`, `tg_bot_opened`, `tg_code_delivered`, `tg_ticket_expired`, `tg_phone_mismatch`, `tg_contact_spoofed`, `tg_code_expired` | Telegram-бот и фолбэк кода входа | `services/tg_bot_service.py:244,330,591,635,649`, `api/tg.py:44,80` | воронка бота |
| `bot_nudge:{sent\|send_error\|daily_cap\|cassa_off\|not_linked\|consent_off\|bot_disabled}` | платёжные нуджи бота | `services/push_service.py:207` | — |
| `wardrobe_bg_failed`, `item_takedown_restored`, `item_reported_recheck:*`, `charity_handoff {choice}` | служебные | разные | — |

#### D.2 Клиентские события (мобилка → `POST /analytics/batch`)

| claim | значение | источник | уверенность |
| --- | --- | --- | --- |
| Транспорт | JWT-only, rate-limit **60 POST/час на юзера**, батч ≤ **50** событий, dedup по `client_event_id` в Valkey **48 ч** (`SET NX EX`), `launch_id` (uuid на cold start) обязателен | `backend/app/api/analytics.py` (`_MAX_EVENTS=50`, `_DEDUP_TTL=48*3600`, `rl:analytics:{user.id}` 60/3600) | high |
| Принудительный префикс | `^client:[a-z0-9_]{1,40}$`, иначе 422 на весь батч (защита от подделки серверных воронок) | `api/analytics.py` (`ClientEventIn.type`) | high |
| `item_id`/`deal_id` от клиента НЕ принимаются | вектор подмены entity-ref в анонимном потоке | `api/analytics.py` (докстринг) | high |
| Allowlist событий | `client:session_end`, `screen_view`, `feed_opened`, `deck_exhausted`, `kids_mode_toggled`, `tap`, `tryon_viewed`, `undo`, `daily_seen`, `push_primer_shown`, `push_permission`, `push_opened`, `push_registered`, `claim_stub` | `services/analytics.py:89-145` (`CLIENT_EVENT_ALLOWLIST`) | high |
| Allowlist экранов | 24 имени, включая `Splash`, `Phone`, `Code`, `ConsentGate`, `Onboarding`, `Feed`, `Give`, … | `services/analytics.py:156-191` (`CLIENT_SCREENS`) | high |
| Allowlist tap-таргетов | 20 значений (`upload_start`, `filter_open`, `tryon_open`, `push_banner`, `wardrobe_add_*`, `daily_*`, …); **report/block/чужие профили/платёжные CTA запрещены** (trust-рамка PM) | `services/analytics.py:194-279` | high |
| Неизвестное значение = **тихий дроп события** + warn-лог, батч живёт | «мобилка живёт отдельным релизным циклом, старый APK не должен ронять весь батч» | `api/analytics.py` (`_validate_event`) | high |
| **Разъезд allowlist'ов уже стоил замеров минимум 5 раз** | зафиксированы даты: `wardrobe_add_open`/`wardrobe_drawer_open` (2026-08-25), `daily_own_open`/`daily_pick_model` (2026-08-26), `kids_layer_open` (02–09.08), `ConsentGate` (09.08), `BlockedUsers`/`Feedback` (18.08), `push_banner` (31.08–03.09) | `services/analytics.py`, комментарии по всему файлу | high |
| Рекомендованный способ сверки | `grep -rho "target: '[a-z_]*'" mobile/src \| sort -u` против набора в `CLIENT_TAP_TARGETS` | `services/analytics.py:275-276` | high |
| **`client:session_end` — единственное событие, персистящееся в AsyncStorage до подтверждённой доставки** | эмитится при уходе в фон (самый ненадёжный сетевой момент), ретрай на следующем cold start/foreground, dedup гасит дубль | `mobile/src/lib/telemetry.ts` (`sendSessionEnd`, `retryPending`) | high |
| Поля `client:session_end` | `swipes_take`, `swipes_skip`, `feed_mode`, `screens_visited_count`, `duration_sec` + счётчики недоехавших медиа | `mobile/src/lib/telemetry.ts` | high |
| Флаш | таймер 10 с, очередь ≤ 60, батч ≤ 50 | `telemetry.ts` (`FLUSH_MS=10_000`, `MAX_QUEUE=60`, `MAX_BATCH=50`) | high |
| **Pre-auth события структурно ВЫБРАСЫВАЮТСЯ** | `flush()`: `if (!useAuth.getState().accessToken) { queue.length = 0; return; }` — очередь очищается, а не копится | `mobile/src/lib/telemetry.ts` (`flush`) | high |
| Экраны `Splash`, `Phone`, `Code` — pre-auth по построению навигации | они рендерятся в ветке `signedIn === false` | `mobile/src/navigation/RootNavigator.tsx:85-90` | high |

#### D.3 Анти-ПД guard (ограничивает, что вообще можно измерять)

| claim | значение | источник | уверенность |
| --- | --- | --- | --- |
| Запрещённые ключи в `props` (точный список) | `phone, name, lat, lon, avatar_url, text, email, district, user_id` → `ValueError` (fail-loud на сервере, тихий дроп на клиентском канале) | `services/analytics.py:19-21` | high |
| Второй эшелон — по подстроке | `phone, email, lat, lon, geo, district, url, photo, image, avatar, token, device, address, name` | `services/analytics.py:25-40` | high |
| Исключения | `geo_pd` (булев флаг согласия), `platform` (ловится подстрокой «lat» в «p-**lat**-form») | `services/analytics.py:41-43` | high |
| `session_id` — не идентификатор юзера | `sha256(token)[:16]`, **ротируется с 30-минутным access-токеном**, гранулярность ~30 мин | `services/analytics.py:53-57` | high |
| Прямое следствие для маркетинга | «недельную дорожку одного человека склеить не из чего» → любая когорта дольше 30 минут считается **по боевым таблицам**, а не по потоку событий | `services/analytics.py:314-342` (комментарий к `daily_look_promo_cohort_sql`) | high |
| Retention строк с `session_id` | 365 дней (`analytics_session_retention_days`), агрегатные без session_id — вечные | `backend/app/core/config.py:941`, `workers/retention.py:391,838` | high |
| Внешние аналитик-SDK ЗАПРЕЩЕНЫ | license-гейт выдал DENY на GA4 / Amplitude / Mixpanel / **Firebase Analytics** (и Sentry) | `docs/DECISIONS.md` D-34, `docs/architecture/analytics.md` §1 п.1 | high |

### E. Что уже готово к чтению в CRM (не надо писать SQL)

| claim | значение | источник | уверенность |
| --- | --- | --- | --- |
| В админке есть раздел «Аналитика», moderator-only, только чтение | `GET /admin/analytics/{summary,audience,timeseries,funnels,bot,liquidity,events,daily_looks}` | `backend/app/api/admin_analytics.py` (797 строк) | high |
| **Готовый отчёт по источникам** | `AudienceOut.acquisition` — строки `(source, medium, campaign, content) → clicks_14d, users_total, users_14d`, плюс `users_unattributed` | `api/admin_analytics.py:377-433` | high |
| Разбивка по платформам | `platform_breakdown` из `users.last_platform` (`android`/`ios`/NULL = честное «неизвестно») | `api/admin_analytics.py:433-441`, `models/user.py:153-157` | high |
| Готовые воронки | items: `uploaded → active/rejected/needs_review`; deals: `requested → accepted → completed` + отвал `declined/cancelled/disputed`; плюс `sms_sent`, `sms_verified`, `feed_loaded`, `swipe_right` | `api/admin_analytics.py:495-536` | high |
| **Готовый SQL метрики №1** | `liquidity_cohort_sql` — когорты «город × день активации» за 14 дней, `HANDED_OVER` ≤ 72 ч от `activated_at`, **`u.is_seed = false`** (посев исключён, D-86) | `services/analytics.py:285-311` | high |
| Таймзона расхождения | CRM-бакеты — `Europe/Moscow`; когорта ликвидности — UTC. Расхождение СОЗНАТЕЛЬНОЕ | `api/admin_analytics.py` (докстринг), `_TZ = "Europe/Moscow"` | high |
| DAU/WAU считаются по операционным таблицам | `favorites`/`swipe_lefts`/`items`/`chat_messages`/`deals`, НЕ по `session_id` (он бы считал токен-эпохи) | `api/admin_analytics.py` (докстринг) | high |
| Пороги PM для ликвидности | ≥60 % — хорошо, 40–60 % — жёлтая, <40 % — красная | `docs/DECISIONS.md` D-60 (блок C) | high |

### F. Серверная выгрузка офлайн-конверсий в Метрику (D-84) — ПОСТРОЕНА, НО ВЫКЛЮЧЕНА

| claim | значение | источник | уверенность |
| --- | --- | --- | --- |
| Зачем | «цель из браузера не уходит у людей с блокировщиками, а Директ на оплате за конверсии откручивает ровно пока их видит — чужой блокировщик тихо душит нашу кампанию» | `backend/app/workers/metrika_conversions.py:1-9` | high |
| Endpoint, который дёргает воркер | `https://api-metrika.yandex.net/management/v1/counter/{counter}/offline_conversions/upload` | `workers/metrika_conversions.py:44` | high (как есть в коде) · формат API веб-справкой НЕ сверялся |
| Формат CSV | колонки `ClientId, Target, DateTime, Price, Currency`; `DateTime` — unix-секунды; `Price=0`, `Currency=RUB` (услуга бесплатная, выдуманную «ценность лида» подставлять нельзя) | `workers/metrika_conversions.py:60-71` | high |
| Батч и таймаут | `_BATCH = 500`, `_TIMEOUT = 20.0` с | `workers/metrika_conversions.py:45-48` | high |
| Периодичность | каждые 10 минут | `backend/app/workers/worker.py:179` | high |
| **Отдельная цель, не та, что шлёт браузер** | `metrika_conversion_target` по умолчанию `"pickup_request_server"`; иначе одна заявка засчиталась бы дважды. Побочная выгода: расхождение двух целей = доля посетительниц с блокировщиком | `core/config.py:296-299`, `workers/metrika_conversions.py:15-19` | high |
| Максимальный возраст конверсии | `metrika_conversion_max_age_days = 18` («Метрика принимает конверсию не позже N дней от визита; берём с запасом») | `core/config.py:300-301` | high (значение в нашем коде) · **лимит самой Метрики веб-справкой НЕ сверялся** |
| Дедуп | точный: одна строка `pickup_requests` = одна конверсия (повторная заявка с того же телефона за сутки строки не создаёт), защита от повторной отправки — `conversion_uploaded_at IS NULL` | `workers/metrika_conversions.py:10-14`, `models/pickup_request.py:74-78` | high |
| **Флаг по умолчанию FALSE** | `metrika_offline_conversions_enabled: bool = False`; требуются ещё `metrika_counter_id`, `metrika_oauth_token`, `metrika_conversion_target` | `core/config.py:289-295`, `workers/metrika_conversions.py:51-58` | high |
| **В `.env.prod` НЕТ ни одной переменной `METRIKA_*`** | греп `METRIKA` по `/Users/bob/work/swapswap/.env.prod` — 0 совпадений | проверка 2026-09-07 | high |
| Явное предупреждение автора перед включением | «ПРОВЕРИТЬ ДО ВКЛЮЧЕНИЯ: формат загрузки и ограничения Метрики меняются, а главное — надо убедиться в Директе, что офлайн-конверсия доступна как цель кампании и корректно тарифицируется при оплате за конверсии. Это деньги владельца, гадать нельзя» | `workers/metrika_conversions.py:21-25` | high |
| ClientID Метрики снимается на форме ЗАРАНЕЕ, на монтировании | таймаут 1500 мс; если счётчик заблокирован, `getClientID` не вызовет колбэк ВООБЩЕ | `frontend-landing/src/lib/analytics.ts:219-253`, `PickupRequestForm.vue:87` | high |
| Валидация `ym_client_id` на бэке | только цифры, ≤32 (запятая/перевод строки дорисовали бы в CSV лишнюю колонку/строку) | `backend/app/schemas/pickup.py:43-49` + валидатор | high |

### G. Посадочные URL и ссылки дистрибуции

Все маршруты — из `frontend-landing/src/router.ts:395-464`. Домен — `https://swapswap.ru` (`ORIGIN` в `router.ts:369`).

| URL | Что | Индексируется | Годится под рекламу | Источник |
| --- | --- | --- | --- | --- |
| `https://swapswap.ru/` | главная: оффер + секция установки (`#install`) + финальная CTA (`#download`) + FAQ + PointsSection | да, `priority 1.0` | да — основная посадочная под установки | `router.ts:398`, `public/sitemap.xml` |
| `https://swapswap.ru/zaberem` | **посадочная под платный трафик Директа** на услугу выездного сбора вещей (D-82). Целевое действие ровно одно — форма; шапочные «Скачать» и якоря скрыты (`SiteHeader.focused`) | да, `priority 0.8` | **да — это ЛИД-канал «привести отдающих»** | `router.ts:446-449`, `docs/DECISIONS.md` D-82 |
| `https://swapswap.ru/get` | приземление QR «с компа на телефон»: по userAgent iOS → App Store, Android → Google Play (авто-редирект через 400 мс), телефон без стора → `/#download`, десктоп → объяснение | нет в sitemap | да — для офлайн/QR и как «умный» диплинк | `router.ts:421-425`, `pages/GetAppPage.vue` |
| `https://swapswap.ru/pricing` | публичная витрина цен (требование ЮKassa) | нет в sitemap | нет (не про установку) | `router.ts:427-431` |
| `https://swapswap.ru/pay`, `/pay/success` | касса примерок (D-55) | нет | нет | `router.ts:432-442` |
| `https://swapswap.ru/oferta` | редирект → `/legal/oferta` (короткий адрес для чеков/писем) | нет | нет | `router.ts:462` |
| `https://swapswap.ru/legal/{privacy,tos,community-rules,pd-consent,oferta}` | юр-документы; неизвестный slug → редирект на `/` | да, `priority 0.3` | **`/legal/privacy` обязателен как «ссылка на политику» в кабинетах** | `router.ts:400-406`, `sitemap.xml` |
| `https://swapswap.ru/delete-account` | удаление аккаунта (требование Google Play) | да, `priority 0.3` | нет | `router.ts:407-411` |
| `https://swapswap.ru/open` | мостик «из ТГ-бота обратно в приложение» (Telegram не пускает схему `swap://` в inline-кнопки) | нет | нет | `router.ts:414-418` |
| `https://swapswap.ru/i/<token>` | приземление реферальной ссылки (D-132). **`robots: noindex, nofollow`** ставится и СНИМАЕТСЯ на лету; адрес обезличивается до `/i/` перед отправкой в счётчики | нет | **нет — это персональная ссылка, не рекламная** | `router.ts:456-461`, `vercel.json` (`X-Robots-Tag`), `docs/architecture/referral-spec.md:17,247` |
| `https://swapswap.ru/swap.apk` | **прямой APK, 69.4 МБ**, лежит в `public/` | — | как «Android без Google-сервисов» | `frontend-landing/public/swap.apk`, коммит `9d44e38` |
| `https://play.google.com/store/apps/details?id=ru.swap.app` | Google Play, пакет `ru.swap.app` | — | **да — основная точка установки Android** | `backend/app/api/app_version.py:36`, `mobile/app.json` (`android.package`) |
| `https://apps.apple.com/app/id6793574252` | App Store, bundle `ru.swap.app` | — | **да — iOS** | `backend/app/api/app_version.py:37`, `mobile/app.json` (`ios.bundleIdentifier`) |
| RuStore | **ссылки нет**: бейдж появляется только если задан `VITE_RUSTORE_URL`, значение в репо не задано | — | нет | `frontend-landing/src/lib/stores.ts:21,40-42`, `.env.example` |

Прочее:
- `https://api.swapswap.ru` — бэкенд; `https://admin.swapswap.ru` — CRM; `https://uploads.swapswap.ru` — S3-бакет фото (`docs/`).
- Все ссылки на сторы и APK инжектятся из Vite-env на СБОРКЕ (`VITE_APK_URL`, `VITE_GOOGLE_PLAY_URL`, `VITE_APP_STORE_URL`, `VITE_RUSTORE_URL`, `VITE_APK_VERSION`, `VITE_APK_BUILD_DATE`, `VITE_APK_SHA256`) — `frontend-landing/.env.example`, `src/lib/{apk,stores}.ts`. **Значения на проде из репо не видны** (лендинг на Vercel, env в UI).
- Если `VITE_APK_URL` не задан, кнопка рендерится как disabled с объяснением, а не 404 (`APK_READY`, `lib/apk.ts:311-313`).
- `?from=update` на главной — заход из in-app баннера «вышла новая версия»; переключает секцию установки в режим обновления (`lib/apk.ts:315-324`).

### H. Уже существующие UTM-соглашения (офлайн)

| Канал | URL | Источник |
| --- | --- | --- |
| Буклет A6 для кафе Казани, по QR на каждую сторону | `https://swapswap.ru/?utm_source=offline&utm_medium=flyer&utm_campaign=cafe_kazan&utm_content={side}` | `marketing/booklet.py:96-98` |
| Многоразовый баннер 80×180 на «паука» | `https://swapswap.ru/?utm_source=offline&utm_medium=banner&utm_campaign=universal&utm_content=stand-app` | `marketing/banner_universal.py:165-166` |
| Пара баннеров «КультТорг» | `https://swapswap.ru/?utm_source=offline&utm_medium=banner&utm_campaign=kulttorg&utm_content=stand` | `docs/` (греп по репо) |
| Стилизованный QR владельца | `swapswap.ru` **БЕЗ UTM** — ассет, в буклете не используется | `marketing/README.md`, `marketing/qr-code.svg` |

Готовая семантика под Директ (собрана скриптом из Wordstat, гео — Казань): `marketing/keywords/adult.txt` (157 фраз), `kids.txt` (27), `wardrobe.txt` (200), `minus.txt`. Правила из `marketing/keywords/README.md`: файлы вставляются в Директ **целиком** (ни шапок, ни комментариев — лишняя строка уедет ключевой фразой); **нельзя минусовать города** («отдам даром москва»/«спб» стоят в верху ядра, гео задаётся кампанией) и **нельзя минусовать «бесплатно»** (несколько десятков рабочих фраз).

### I. Мобилка: что НЕ измеряется по построению

| claim | значение | источник | уверенность |
| --- | --- | --- | --- |
| **MMP / трекера установок НЕТ** | в `mobile/package.json` 33 зависимости: нет AppsFlyer, Adjust, Branch, Singular, Firebase Analytics, `expo-tracking-transparency`, install-referrer | `mobile/package.json` (прочитан целиком) | high |
| **Google Play Install Referrer НЕ читается** | греп `install_referrer\|InstallReferrer` по `mobile/` — 0 совпадений | проверка 2026-09-07 | high |
| Диплинков в манифесте нет | `mobile/app.json` объявляет только `scheme: "swap"`; `intentFilters`/`associatedDomains` отсутствуют | `mobile/app.json` | high |
| OTA-канал доступен изнутри JS | `Updates.channel`: `production` = APK с лендинга + iOS, `play` = AAB в Google Play. **Единственный способ отличить сборки изнутри JS**; `EXPO_PUBLIC_*` для этого не годится (перевпекается на каждом `eas update`) | `mobile/src/lib/distribution.ts` | high |
| Версия приложения | `app.json` → `0.1.1`; `runtimeVersion.policy = "appVersion"`; `mobile/package.json` → `0.1.0` | `mobile/app.json`, `mobile/package.json` | high |
| Лежащий на лендинге APK — **v0.1.0(3)**, при `app.json` = 0.1.1 | сообщение коммита `9d44e38`: «landing: APK v0.1.0(3) в public/» | git log | medium (версия могла быть перезалита без нового коммита сообщения) |

---

## Применимость к SWAP

### 1. Карта воронки и точки, где ТЕРЯЕТСЯ измерение

```
[1] Показ объявления (Директ / VK)          → только кабинет
[2] Клик по объявлению                       → только кабинет
     │
     ├──(A) на swapswap.ru / /zaberem ───────┐
     └──(B) сразу в Google Play / App Store ─┼─── ⛔ РАЗРЫВ №0
                                             │
[3] Загрузка лендинга                        → ЯМ 111239095 + VK 3784172
                                               ⚠ ПОТЕРЯ: визиты короче ~3.5 с не считаются вовсе
[4] Долистал до кнопок установки             → цель install_view (микроконверсия)
[5] Клик «Скачать»                           → цели download_click + download_{apk|google_play|app_store}
                                               + POST /analytics/acquisition (UTM + sha256(IP))
     │
[6] Переход в стор / скачивание APK          ⛔ РАЗРЫВ №1: конверсия «клик → установка» невидима
[7] Установка                                ⛔ РАЗРЫВ №2: install-референс не читается вообще
[8] Первый запуск, экран Splash              ⛔ РАЗРЫВ №3: pre-auth телеметрия ВЫБРАСЫВАЕТСЯ
[9] Экран Phone (ввод номера)                ⛔ тот же РАЗРЫВ №3
[10] Запрос кода                             ✅ sms_sent (сервер)
[11] Ввод кода, вход                         ✅ sms_verified (сервер) = РЕГИСТРАЦИЯ
       └─ если is_new → match_registration по sha256(IP) за 72 ч → users.acq_* (⚠ примерно)
[12] ConsentGate (152-ФЗ)                    ✅ client:screen_view (пост-авторизация — доезжает)
                                             ✅ consent_granted (сервер)
[13] Onboarding                              ✅ client:screen_view
[14] Открыл ленту                            ✅ feed_loaded {feed_mode}
[15] Свайпнул вправо                         ✅ swipe_right + строка в favorites
[16] «Хочу забрать»                          ✅ deal_requested (+ client:claim_stub)
[17] ⭐ ЗАГРУЗИЛ ПЕРВУЮ ВЕЩЬ                  ✅ item_uploaded {category_id}
[18] Вещь прошла модерацию                   ✅ item_moderated:active
[19] Кто-то попросил → принял                ✅ deal_requested → deal_accepted
[20] ⭐ ОТДАЛ (передача подтверждена)         ✅ deal_completed {settled_by}
                                             ✅ метрика №1: liquidity_cohort_sql (город × день)
```

**Четыре разрыва, по убыванию стоимости:**

- **РАЗРЫВ №0 — трафик мимо лендинга.** Если объявление ведёт прямо в Google Play / App Store (что для install-кампаний нормально), клика по кнопке лендинга нет → строки в `acquisition_clicks` нет → `users.acq_*` = NULL навсегда. Атрибуция такого трафика **нулевая**, он весь падает в `users_unattributed`. Это, вероятно, главный кандидат в объяснение «слили бюджет и не поняли».
- **РАЗРЫВ №1/№2 — «клик → установка».** Нет ни install-referrer, ни MMP. Единственная замена — мост по хэшу IP, и он: (а) требует, чтобы человек прошёл ЧЕРЕЗ лендинг; (б) на мобильном трафике за CGNAT оператора будет давать ложные склейки — авторы сами это пишут и оправдывают тем, что альфа была «в одной Казани» (`acquisition_service.py:9-12`). При трёх городах и платном мобильном трафике это допущение **перестаёт держаться**.
- **РАЗРЫВ №3 — первый запуск до логина.** `Splash`, `Phone`, `Code` есть в серверном allowlist (`CLIENT_SCREENS`), но клиент их НИКОГДА не доставляет: `flush()` очищает очередь, если нет `accessToken`. То есть шаг «поставила приложение, открыла, но не дошла до ввода номера» **не измеряется вообще ничем**, а именно там на дешёвом install-трафике теряется больше всего.
- **Скрытая потеря на самом лендинге.** Счётчики загружаются только после mount или через 3.5 с. Рекламный трафик — как раз тот, что уходит быстрее всех. Заявленная «верхняя граница потери — визиты короче ~3.5 с» на платном трафике может означать заметное занижение и трафика, и отказов.

### 2. Полный список посадочных URL под рекламу

Готовы к использованию **сегодня** (см. таблицу G):
- `https://swapswap.ru/` — установки, обе платформы.
- `https://swapswap.ru/zaberem` — лиды на выездной сбор вещей = **прямой канал «привести ОТДАЮЩИХ»**, единственная страница с одним целевым действием и заведённой парой целей (`pickup_form_start_zaberem` → `pickup_request_zaberem`).
- `https://swapswap.ru/get` — умное приземление QR/офлайна с авторедиректом по платформе.
- `https://play.google.com/store/apps/details?id=ru.swap.app` — Google Play.
- `https://apps.apple.com/app/id6793574252` — App Store.
- `https://swapswap.ru/swap.apk` — прямой APK (69.4 МБ) для Android без GMS.
- `https://swapswap.ru/legal/privacy` — политика; понадобится при модерации объявлений.

**Не использовать в рекламе:** `/i/<token>` (персональная реферальная, noindex), `/pay*`, `/open`, `/delete-account`.

### 3. Какие события уже годятся как конверсии

Прямо сейчас (в БД, без доработок):
- **регистрация** → `sms_verified` (или `users.created_at`);
- **активация** → `feed_loaded`, `swipe_right`;
- **«привели отдающего»** → `item_uploaded` (и `item_moderated:active` = вещь реально в ленте);
- **заявка** → `deal_requested`; **сделка** → `deal_accepted`; **передача** → `deal_completed`;
- **метрика №1** → готовый `liquidity_cohort_sql`, город × день, посев исключён.

Разрез «по источнику» доступен только через `users.acq_source/medium/campaign/content` — то есть только для тех, кто пришёл ЧЕРЕЗ лендинг и чей IP сматчился. Готовый отчёт: `GET /admin/analytics/audience` → `acquisition[]` + `users_unattributed`.

### 4. Чего критически не хватает, чтобы честно считать CAC и ликвидность по каналам

Перечислено в порядке «что даст больше всего за меньшие деньги»:

1. **`utm_term` не собирается.** В Директе ключевая фраза уходит именно в `utm_term` (`{keyword}`). Сейчас она отрезается на лендинге (`UTM_KEYS`), в контракте API (`AcquisitionIn`), в таблице (`acquisition_clicks`) и в `users.acq_*`. **Пока это не добавлено, «какие ключи привели людей, а какие сожгли бюджет» доказать нашими данными нельзя** — только косвенно в отчётах Метрики, и только до установки.
2. **`yclid` (Директ) и clickid VK не собираются нигде.** Это единственный способ соединить строку расходов из кабинета с конкретной регистрацией в нашей БД. Без него CAC по кампании считается делением «расход из кабинета ÷ регистрации, приписанные по IP», где знаменатель заведомо неполный и частично ложный.
3. **Нет отдельной конверсии «установка» и «регистрация» для кабинетов.** Директ/VK видят максимум `download_click` и `install_view`. Что произошло ПОСЛЕ клика по стору — площадка не знает, значит алгоритм не может на это учиться. Есть готовый механизм, чтобы это починить частично: **D-84 умеет заливать офлайн-конверсии по ClientID, но выключен и не сконфигурирован** (в `.env.prod` нет ни одной `METRIKA_*`). Сейчас он привязан только к `pickup_requests`.
4. **У `pickup_requests` НЕТ полей UTM.** Лид с `/zaberem` хранит имя/телефон/город/район/оценку объёма/`ym_client_id`, но **не хранит, из какой кампании пришёл**. То есть «сколько стоил лид по кампании X» из нашей БД не считается; только из Метрики и только пока цель заведена и не блокируется.
5. **Ретеншн `acquisition_clicks` = 7 дней.** Разбор «почему слили бюджет за прошлый месяц» по этой таблице невозможен физически — старых строк уже нет. `users.acq_*` при этом остаётся навсегда, так что исторический разрез по источникам ЕСТЬ, но без кликов-знаменателя.
6. **Город у части юзеров NULL.** `users.city` проставляется только из GPS (`resolve_city`) или ручного выбора (D-17, `api/users.py:367-399`). Кто отказал в геолокации и не выбрал город — выпадает из `liquidity_cohort_sql` и из любой разбивки Москва/СПб/Казань. Для гиперлокальной кампании это прямой удар по замеру.
7. **Pre-auth телеметрия в приложении.** Дешёвая правка (снять очистку очереди в `flush()` или завести отдельный публичный канал), которая закрывает разрыв №3.
8. **Разъезд allowlist'ов — системный риск замера.** Зафиксировано минимум 5 случаев, когда мобилка слала событие, а сервер его молча выбрасывал (даты в разделе D.2). Перед любым замером кампании обязательна сверка грепом, иначе числитель окажется нулём не потому, что не работает реклама.

### Что из найденного НЕ применимо к нашему кейсу

- **`liquidity_cohort_sql` не годится как рекламная метрика в лоб.** Он группирует по `users.city` **владельца вещи**, а не по источнику; `acq_*` в нём нет. Чтобы получить «ликвидность по каналу», запрос надо дописывать джойном на `users.acq_source`.
- **`daily_look_promo_cohort_sql`** — про гардероб (D-125), к рекламе отношения не имеет; но методологически это готовый образец «как считать когорту по боевым таблицам, а не по потоку событий», и там же зафиксировано важное правило: **не смотреть когорту, у которой окно ещё не закрылось** — иначе конверсия занижается тем сильнее, чем ближе к сегодня.
- **`client:session_end`, `client:screen_view` и прочий `client:*`-поток** нельзя использовать для когорт длиннее ~30 минут: `session_id` ротируется с access-токеном, `user_id` в props запрещён политикой ПД. Для рекламных когорт годятся ТОЛЬКО боевые таблицы (`users`, `items`, `deals`).
- **Отчёты D-53/D-54/D-58/A-B ленты** — продуктовые, к каналам отношения не имеют.
- **Referral (`/i/<token>`, D-132)** — сарафан, не платный канал; более того, туда сознательно ЗАПРЕЩЕНО отдавать токен в счётчики (иначе третьему лицу уезжает граф «кто кого позвал»).
- **`marketing/store_screens.py`, `play_assets.py`** — ассеты листингов магазинов (ASO), не рекламные креативы.

---

## Открытые вопросы

1. Заданы ли на проде `VITE_GOOGLE_PLAY_URL`, `VITE_APP_STORE_URL`, `VITE_APK_URL`? Из репо не видно (Vercel-env). Если Play-ссылка НЕ задана — на лендинге вместо кнопки рендерится «Скоро в Google Play», и весь Android-трафик уходит на APK.
2. Куда именно вели объявления в уже открученных кампаниях — на `swapswap.ru`, на `/zaberem` или сразу в Google Play? От этого зависит, какая половина воронки вообще могла быть измерена.
3. Заведены ли РУКАМИ в Метрике все 10 целей из `Goal`? Незаведённая цель молча не существует — это ровно тот класс отказа, который положил кампанию 07.08.2026.
4. Комментарий в `api/app_version.py` утверждает: «APK с лендинга снят». При этом `public/swap.apk` (69.4 МБ) в репо есть и `InstallSection` его рендерит. Что из этого на проде?
5. Версия APK на лендинге (`0.1.0(3)` по коммиту) против `app.json 0.1.1` — лежит ли на сайте актуальная сборка?
6. Какая стратегия стоит в кампаниях (оплата за клики или за конверсии) и на какую цель они оптимизируются? Пункт 3 в разделе «чего не хватает» имеет смысл только для оплаты за конверсии.
7. Включён ли счётчик Метрики в политику обработки ПД? Код прямо говорит, что НЕТ (`analytics.ts:112-113`) — это отдельный юридический хвост.

## Не подтверждено

Эти утверждения встречаются в репозитории, но **веб-источниками (справка Яндекса/VK) не сверялись** — веб в этой задаче не использовался. Перед тем как строить на них решения, проверить в официальной справке:

- «Стратегии "Максимум конверсий" нужно ~10 конверсий в неделю, чтобы выйти из обучения» — `frontend-landing/src/lib/analytics.ts:147-149,172-174`. Число из комментария кода, первоисточник не приложен.
- «Метрика принимает конверсию не позже N дней от визита» с нашим значением 18 дней — `backend/app/core/config.py:300-301`. Явно помечено «берём с запасом», реальный лимит Метрики не сверялся.
- Формат CSV офлайн-конверсий (`ClientId, Target, DateTime, Price, Currency`) и адрес `api-metrika.yandex.net/management/v1/counter/{counter}/offline_conversions/upload` — `workers/metrika_conversions.py:44,60-71`. Сам автор кода предупреждает: «формат загрузки и ограничения Метрики меняются… ПРОВЕРИТЬ ДО ВКЛЮЧЕНИЯ».
- «Офлайн-конверсия доступна как цель кампании Директа и корректно тарифицируется при оплате за конверсии» — прямо назван непроверенным в `workers/metrika_conversions.py:21-25`.
- «Ссылка на ресурс Meta (Instagram) ломает модерацию РФ-рекламы» — `docs/DECISIONS.md` D-82. Реализовано в коде (`AD_ROUTES` в `SiteFooter.vue`), но нормативный источник не приложен.
- Квота Wordstat API «100 запросов в час» — `marketing/keywords/README.md`.
- Размер APK: в копии лендинга написано «~60 МБ» (`CtaSection.vue:80`), фактический файл — 69.4 МБ. Расхождение измерено, но причина (какая сборка лежит на проде) не установлена.

### Устарело в документации (нашлось попутно)

- `CLAUDE.md`, блок «Структура директорий» для `frontend-landing/` перечисляет `HomePage.vue`, `DownloadPage.vue`, `FaqPage.vue`, `PrivacyPage.vue`. **Реально существуют** `HomePage`, `GetAppPage`, `OpenAppPage`, `PricingPage`, `PayPage`, `PaySuccessPage`, `PickupLandingPage`, `LegalPage`, `DeleteAccountPage`, `ReferralInvitePage`. Страниц `DownloadPage`/`FaqPage`/`PrivacyPage` нет: FAQ — секция главной (`FaqSection.vue`), политика — `/legal/:slug`.
- `docs/architecture/analytics.md` §7 всё ещё начинается словами «Сейчас в мобилке аналитики нет» (помечено как исходное обоснование, реализовано D-60) — при быстром чтении вводит в заблуждение.
- `mobile/src/lib/distribution.ts` помечен автором как «КАНДИДАТ НА УБОРКУ (2026-08-31): потребителей у файла НЕ ОСТАЛОСЬ».

---

## Проверка фактов (adversarial)

> Проверял: адверсариальный фактчекер, 2026-09-07. Установка — опровергать, а не подтверждать; по умолчанию «не подтверждено», пока не увиден официальный первоисточник.
> **Ограничение прогона (важно для доверия к таблице):** в этой сессии **веб-источники Яндекса получить не удалось физически** — `yandex.ru`, `yandex.com`, `ads.yandex.com`, `direct.yandex.com` дают connection timeout и через WebFetch, и через `curl` (проверено по 4 хостам), а бюджет веб-поиска сессии был исчерпан до начала задачи. Поэтому по яндексовой части вердикт — `unverifiable`, и это НЕ означает «скорее верно».

| утверждение | вердикт | поправка | источник |
| --- | --- | --- | --- |
| «Стратегии "Максимум конверсий" нужно ~10 конверсий в неделю, чтобы выйти из обучения» | **unverifiable** | Первоисточник (справка Яндекс.Директа) в этом прогоне получить не удалось — все хосты Яндекса недоступны из среды, веб-поиск исчерпан. Статус утверждения не изменился: это по-прежнему **число из комментария кода без ссылки на справку**. Строить на нём решения о бюджете нельзя, пока кто-то не откроет справку Директа руками. Что именно смотреть: раздел справки Директа про автостратегии и отдельно про оплату за конверсии — там разнесены (а) рекомендация по объёму статистики для работы автостратегии и (б) минимальный порог для модели «оплата за конверсии»; в комментарии кода они склеены в одно число. | попытки: `https://yandex.ru/support/direct/ru/strategies/automatic-strategies`, `https://yandex.com/support/direct/`, `https://ads.yandex.com/helppages` — все timeout 2026-09-07 |
| Локация этого утверждения в коде — `frontend-landing/src/lib/analytics.ts:147-149,172-174` | **refuted** | Ссылка неверна. По этим строкам лежит совсем другой код: 147-149 — тело `metrikaClientId` (`setTimeout`/`getClientID`), 172-174 — комментарий про `analyticsUrl()` и токен реферала. Фактические места утверждения: **`analytics.ts:53-58`** (докстринг цели `install_view`) и **`analytics.ts:78-82`** (докстринг `pickup_form_start`). Та же ошибка продублирована выше в разделе B (строка про инцидент 07.08.2026 ссылается на `analytics.ts:146-156` и `analytics.ts:170-181`) — при правке исправить оба места. | `grep -n "конверсий в неделю" frontend-landing/src/lib/analytics.ts` → строки 54 и 79; файл всего 191 строка |
| Смежное, всплыло при проверке: «дыра положила кампанию 07.08.2026» подаётся как факт площадки | **corrected (в части статуса)** | Проверяемо только как утверждение репозитория. Причинно-следственная связь («не было промежуточных целей → алгоритм не открутил») — **гипотеза автора кода**, а не диагноз из интерфейса Директа: в репозитории нет ни скриншота кабинета, ни выгрузки, ни ID кампании. В таблице B это стоит с уверенностью high — корректный статус «high как цитата кода, low как объяснение инцидента». | `frontend-landing/src/lib/analytics.ts:53-58,78-82` (только комментарии) |

**Вывод по разделу «Не подтверждено» выше:** первый пункт списка (~10 конверсий/неделю) остаётся неподтверждённым и после этой проверки. Прочие пункты того же списка (лимит дней офлайн-конверсии Метрики, формат CSV и адрес `api-metrika.yandex.net`, тарификация офлайн-цели в Директе, норматив по ссылкам на Meta, квота Wordstat) в этой задаче **не проверялись** и по той же причине проверены быть не могли.
