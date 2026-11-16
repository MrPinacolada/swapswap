# 06. Что продукт умеет измерять в маркетинговой воронке (аудит кода, SWAP 2.0)

Срез кода на 2026-11-06. Все утверждения даны со ссылками `путь:строка` от корня репозитория. Цифр из прода здесь нет, только что и где пишется и читается.

## 1. AppMetrica в приложении

**Назначение и ограничения.** AppMetrica подключена только ради атрибуции установок из Директа и VK (D-165) — `mobile/src/lib/appMetrica.ts:1-22`. В коде прямо записан запрет: `setUserProfileID`, профили, revenue и ecommerce не вызываются никогда (`appMetrica.ts:15-17`). События идут только из закрытого списка и без параметров (`appMetrica.ts:17`, `42-47`).

**Флаги активации** (`appMetrica.ts:65-78`):
- `advIdentifiersTracking: true` — нужен для GAID на Android;
- выключены `locationTracking`, `crashReporting`, `revenueAutoTrackingEnabled`, `appOpenTrackingEnabled`.
- На iOS нет модуля AdSupport, IDFA не собирается, атрибуция идёт через SKAdNetwork (`appMetrica.ts:69-70`). Модули также вырезаны на сборке: `mobile/plugins/withAppMetricaAndroidModules.js:1-15`.

**Согласие и старт.**
- SDK включается только после нажатия «Получить код»: `mobile/src/screens/auth/PhoneScreen.tsx:120` → `grantAppMetricaConsent` (`appMetrica.ts:104-108`).
- На последующих холодных стартах он стартует сам: `mobile/App.tsx:56`.
- Старых пользователей SDK засчитывает как обновление, а не как новую установку (`appMetrica.ts:116-120`).
- Следствие для маркетинга: установка попадает к трекеру, когда человек нажал «Получить код». В отчёте AppMetrica видны начавшие регистрацию, а не все поставившие (`frontend-landing/src/lib/stores.ts:41-42`).

**Какие события объявлены и какие реально уходят** (тип `AppMetricaEvent`, `appMetrica.ts:43-47`):

| Событие | Где отправляется |
|---|---|
| `registration_completed` | `mobile/src/store/auth.ts:101-103`: номер подтверждён и аккаунт новый |
| `shop_out` | `mobile/src/components/shop/ShopGoSheet.tsx:92`: после открытия ссылки магазина |
| `shop_opened` | объявлено, не отправляется нигде |
| `item_uploaded` | объявлено, не отправляется нигде |

**События для ключевых действий 2.0 в AppMetrica отсутствуют.** Нет событий на открытие «Сегодня», лайк или дизлайк образа, старт и конец примерки, добавление своей вещи, вопрос Нити, сборку мудборда, карту знака, экран доступа, старт или успех оплаты, шаринг реферальной ссылки и шаринг образа. Это прямо следует из закрытого списка в `appMetrica.ts:43-47`.

**`reportRevenue` нет.** Revenue запрещён комментарием `appMetrica.ts:15` и флагом `revenueAutoTrackingEnabled: false` (`:75`).

**Атрибуты пользователя и профиль в AppMetrica не передаются** (`appMetrica.ts:15-16`). Свои атрибуты лежат в БД: `users.last_platform`, `last_app_version`, `last_update_id`, `last_app_seen_on` (`backend/app/models/user.py:172-190`). Их пишет `/analytics/batch`.

**Отложенный диплинк используется.** Это `requestDeferredDeeplinkOnce` (`appMetrica.ts:145-171`), только на Android: на iOS у AppMetrica его нет (`:141`).
- Запрос делается один раз, сразу после регистрации нового номера: `mobile/src/lib/deepLinkRuntime.ts:264-274`.
- Если ссылки нет, новичку один раз показывается последний пост канала, `source='latest'` (`deepLinkRuntime.ts:147-166`).
- Разбирается одна схема — `swap://look/<id>` (`mobile/src/lib/deepLink.ts:7-37`).
- Источник открытия уходит в своё событие `client:post_look_open {source: link|deferred|latest}`: `mobile/src/screens/shop/ShopLookScreen.tsx:275`, схема в `backend/app/services/analytics.py:934`.

**Трекеры с лендинга.** Есть два трекера, «Лендинг Android» и «Лендинг iOS», постбеков у них нет (`frontend-landing/src/lib/stores.ts:34-45`). Рекламные кабинеты из AppMetrica ничего не получают. VK оптимизируется по цели пикселя `download_click`.

## 2. Своя аналитика: allowlist, CRM, ретеншн

### 2.1. Где живёт allowlist

Весь allowlist находится в `backend/app/services/analytics.py`:
- базовый набор — `CLIENT_EVENT_ALLOWLIST` (`:409-527`);
- события 2.0 — `EVENTS_2_0` (`:987-1169`), объединяются строкой `:1170`;
- экраны — `CLIENT_SCREENS` (`:684-708`, плюс экраны 2.0 в `:1173-1189`);
- таргеты нажатий — `CLIENT_TAP_TARGETS` (`:711-742`);
- публичный канал до входа — `CLIENT_PREAUTH_EVENT_ALLOWLIST = {client:app_open, client:screen_view}` (`:664`), только для экранов Splash, Phone и Code (`:668`).

Незнакомый тип события молча отбрасывается (`:404-406`).

### 2.2. Клиентские события 2.0: что принимает сервер и что шлёт мобилка

| Действие | Событие (схема в `analytics.py`) | Где шлёт мобилка |
|---|---|---|
| Открыта «Сегодня» | `client:today_open {open_count, cached, source}` (`:1006-1012`) | `mobile/src/screens/today/TodayScreen.tsx:258`, `:272` |
| Показ образа | `client:look_shown {kind, has_shop_slot, shop_slot}` (`:1013-1017`) | `TodayScreen.tsx:336` |
| Лайк или дизлайк образа | `client:look_reaction {kind, reaction, surface}` (`:1019-1023`) | `TodayScreen.tsx:383`, `:414`; `OnbRevealScreen.tsx:176`, `:201` |
| Стена бесплатных открытий | `client:wall_shown {trigger, open_count, plan, zero_liked}` (`:1024-1027`) | `TodayScreen.tsx:260` |
| Старт фоновой примерки | `client:tryon_bg_start {surface, funding}` (`:1118-1123`) | `mobile/src/lib/tryonSaved.ts:50` |
| Фото для примерки и просмотр результата | `client:tryon_photo_picked`, `client:look_tryon_result_viewed` (`:949-955`) | `mobile/src/components/wardrobe/LookTryOnSheet.tsx:241`, `:355`, `:370` |
| Открыт Шкаф | `client:wardrobe_open {stage, own, shop}` (`:1074-1076`) | `mobile/src/screens/wardrobe2/Wardrobe2Screen.tsx:173` |
| Своя вещь, исход съёмки и нажатия | `client:wardrobe_add_camera` (`:456`), таргеты нажатий `wardrobe_add_open` и `wardrobe_add_photo` (`:723-724`) | шторка добавления вещи |
| Нить: открыть, отправить, реакция | `client:stylist_open`, `client:stylist_send`, `client:stylist_look_reaction` (`:1039-1060`) | `mobile/src/screens/stylist/StylistScreen.tsx:157`, `:364`, `:397`, `:285-318` |
| Мудборд собран, результат, шаринг | `client:mood_built`, `client:mood_result_view`, `client:mood_share_open` (`:1063`, `:1130`, `:1153`) | `mobile/src/screens/style/MoodScreen.tsx:198`, `MoodResultScreen.tsx:148`, `MoodShareScreen.tsx:75` |
| Знак: дата и карта | `client:stars_set`, `client:stars_card_open`, `client:sign_feed_open` (`:1065`, `:1094`, `:1117`) | `mobile/src/screens/style/StarsDateScreen.tsx:136`, `StarsCardScreen.tsx:84` |
| Экран доступа (Android) | `client:access_screen_view {trigger, platform}` (`:1159-1161`) | `mobile/src/screens/access/AccessScreen.tsx:196`, значение `platform: 'android'` зашито в код |
| Нажатие «Оплатить» (Android) | `client:access_cta_tap {trigger, product_key}` (`:1162-1167`) | `AccessScreen.tsx:261` |
| Нажатие «в бота» (iOS) | `client:bot_offer_tap {trigger}` (`:1168`) | `mobile/src/lib/accessOpen.ios.ts:32` |
| Шторка «В магазин» | `client:shop_go_sheet {surface}` (`:1089`) | `ShopGoSheet.tsx:70` |

**Сервер принимает, но мобилка не шлёт** (сверка allowlist с `grep 'client:*' mobile/src`):
- `client:subscription_wall`, `client:subscription_start`, `client:subscription_cancel` (`:1067-1069`);
- `client:wall_dismissed`, `client:feed_view`, `client:new_item_rendered`, `client:video_played`;
- `client:stylist_answer`, `client:stylist_error`, `client:stylist_scope_view`;
- `client:shop_card_tap` (оставлен только для старых бандлов).

Следовательно, клиентского события «оплата прошла» нет.

**Нет никакого события** на шаринг образа «Сегодня», шаринг карточки образа в Шкафу и шаринг реферальной ссылки.

### 2.3. Серверные события 2.0

Справочник событий, которые пишутся с привязкой к человеку: `SERVER_ACTOR_EVENTS`, `analytics.py:624-656`. Места вызова:
- `wardrobe_item_added {kind: own|shop, source, group_key}` — `backend/app/services/wardrobe_service.py:497-502`, `:650-660`;
- `look_tryon_started` — `backend/app/api/wardrobe.py:1129`; `look_tryon_succeeded` — `backend/app/workers/look_tryon.py:962`;
- `tryon_bg_done {surface, outcome}` — `look_tryon.py:1277-1284`;
- `stylist_answer` и `stylist_error` — `backend/app/workers/stylist.py:179`, `:57`;
- `mood_build_done` — `backend/app/workers/mood.py:355`, `:644`;
- `catalog_fill` и `budget_soft_hit` — `backend/app/services/today_service.py:434`, `:313`;
- `onboarding_completed` — `backend/app/services/onboarding2_service.py:459`;
- `access_payment_created {channel, product_key, trigger}` — `backend/app/api/billing.py:127-138` (приложение) и `backend/app/services/tg_bot_service.py:1240-1251` (бот);
- `access_period_granted {plan, source, stacked}` — `backend/app/services/billing_service.py:706-715`. **В нём нет `trigger`.**
- `tryon_purchase_completed` — `billing_service.py:808-815`.

**Привязка к человеку (D-183).** Ей служит колонка `actor_id` = HMAC от `user_id` (`analytics.py:203-284`, `:346-400`). По `docs/operations/releasing.md:372` ключи `ANALYTICS_ACTOR_KEY` и `SUBID_KEY` выкачены 2026-10-12. Связь с человеком хранится 180 дней (`backend/app/core/config.py:476`). Наружу через CRM `actor_id` не отдаётся (`backend/app/api/admin_analytics.py:13-16`).

### 2.4. Ручки CRM в `backend/app/api/admin_analytics.py` (префикс `/admin/analytics`, `:95`)

- **`GET /summary`** (`:138-162`): DAU сегодня и вчера, WAU, ряд DAU за 14 дней, свайпы Shop за 7 дней.
- **`GET /audience`** (`:177-446`), блок «Откуда пришли»:
  - регистрации по `acq_source/medium/campaign/content` за всё время и за 14 дней;
  - клики «скачать» по тем же меткам (`:269-331`) и число неатрибуцированных;
  - топ-30 фраз `utm_term` (`:333-360`), платформы, сборки и OTA (`:362-445`);
  - адопция: примерки вещи и образа, гардероб, свои образы, «платили за примерки».
  - Число «платили за примерки» считается по `tryon_credits` с типом PURCHASE (`:230-237`), то есть **без подписок 2.0**: период не создаёт строк `tryon_credits` (`billing_service.py:700-701`).
- **`GET /timeseries?event_type=`** (`:449-470`): число событий по дням за окно до 90 дней. Фильтровать можно только по типу, по props нельзя.
- **`GET /funnels`** (`:473-534`): «Открыли приложение → экран номера → экран кода» по запускам и рядом отдельно `sms_sent` и `sms_verified`. Ответ сам предупреждает, что делить одно на другое нельзя (`:528-531`).
- **`GET /bot`** (`:589-614`): исходы бот-нуджей за 7 дней, 14 дней и всё время; коды входа через бота; сколько людей подключили бота.
- **`GET /paid`** (`:617-635`, расчёт в `backend/app/services/paid_analytics.py`): воронка «бесплатно → упёрлись → касса → оплата» только по кошелькам 1.x `tryon` и `look` (`paid_analytics.py:1-24`, `:66-80`). **Подписок basic и pro в ней нет.**
- **`GET /events`** (`:638-672`): сырой поток событий, только супер-админу.
- **`GET /daily-looks`** (`:675-811`): образы дня с подписью и составом.
- **`GET /money`** (`:814-898`): затраты, выручка и нетто по людям.
- **`GET /payback`** (`:901-1025`): факты окупаемости за окно — новые, открывавшие, активные, уходы в магазин, медиана цены, расход на рекламу из ручной таблицы. **Плательщики и выручка считаются только по префиксам `tryon_` и `look_` (`:951-968`), подписки `basic_30` и `pro_30` сюда не попадают.**

**Рядом, раздел «Деньги»:**
- `GET /admin/money/access` (`backend/app/api/admin_access.py:264-288`, `backend/app/services/access_money.py:1-5`): выручка по продуктам basic, pro и пакетам; платящие сейчас; апгрейды; закончившиеся; доля продливших; маржа; лимит НПД.
- `GET /admin/money/purchases` и CSV (`admin_access.py:308-345`, супер-админ): платежи по людям с `user_id`, `product_key` и `channel` (`backend/app/services/money_purchases.py:36-46`).
- `GET /admin/money/budgets` (`admin_access.py:348-375`).
- `/admin/money/features` и `/admin/money/summary` (`backend/app/api/admin_money_report.py:38`, `:100`).
- Ручной ввод расходов на рекламу: `/admin/money/acquisition` (`backend/app/api/admin_money.py:52-90`). Поля строки: `channel ∈ vk_ads|telegram_seeding|other_ads|offline_event`, рубли, и вручную `users_came` (`backend/app/models/acquisition_spend.py:25-37`).

**Страницы CRM:** `frontend-admin/src/pages/AnalyticsPage.vue` («Откуда пришли» с `:213`), `AnalyticsPaidPage.vue`, `AnalyticsPaybackPage.vue`, `AnalyticsMoneyPage.vue`, `AnalyticsLooksPage.vue`, `AnalyticsEventsPage.vue`. Вызовы API — `frontend-admin/src/api/analytics.ts:17-65`.

### 2.5. Ретеншн и когорты

- **В CRM когорт D1/D7/D30 нет.** Есть только DAU и WAU (`/summary`).
- В скрипте `backend/scripts/liveness_dump.py:492-510` есть недельные когорты по неделе регистрации: W0–W4, последние 10 недель, вывод в JSON. Разреза по источнику нет.
- В `traction_dump.py` «d1/d7/d30» — это не когорты, а «открывали за N дней» по `last_app_seen_on` (`backend/scripts/traction_dump.py:128-138`).
- **Определение «активного» не включает действия 2.0.** `backend/app/services/activity.py:61-99` считает активностью только решения в Shop, уход в магазин, добавление вещи, свой образ и `tryon_credits SPEND`. Открытие «Сегодня», реакция на образ, Нить, мудборд и знак в «активность» не входят. Примерки по подписке (`funding: budget`, `analytics.py:1121`), вероятно, тоже не попадут в `tryon_credits`. Это нужно проверить отдельно.
- **Данные для ретеншна 2.0 при этом есть:**
  - `users.onboarding_state.today_opens` — дни открытия «Сегодня», хранятся последние 14 (`today_service.py:153-169`);
  - `looks.reaction` и `reacted_at` (`backend/app/services/look_reaction.py:1-11`);
  - события с `actor_id` за последние 180 дней.
- Отчёта поверх этих данных нет.

**Отчёта «платящие по источнику привлечения» нет нигде:** ни в CRM, ни в скриптах. Связать `payments` с `users.acq_*` можно только ручным SQL. Второй путь — CSV покупок (`user_id`) плюс карточка пользователя, где показаны `acq_source` и `acq_campaign` (`backend/app/schemas/admin.py:144-145`).

## 3. Атрибуция привлечения

**Поля `users.acq_source/medium/campaign/content/term`** — `backend/app/models/user.py:159-171`. Ставятся один раз, при создании пользователя. `click_id` в `users` намеренно не хранится (`user.py:168-170`).

**Мост по IP** — `backend/app/services/acquisition_service.py`:
- клик пишется в `acquisition_clicks` с HMAC-хэшем IP (`:59-71`, `:128-157`);
- при новой регистрации ищется последний клик с того же IP за 72 часа (`MATCH_WINDOW`, `:35`; `match_registration`, `:160-194`);
- вызывается только для `is_new` в `backend/app/api/auth.py:203-207`, это единственный путь создания пользователя.
- Атрибуция примерная: под CGNAT возможны ложные совпадения (`acquisition_service.py:7-10`).
- Клик-идентификаторы принимаются только из списка `yclid|gclid|vk_clickid` (`:46`).

**Хранение кликов.** Сырые клики живут 7 дней: `acquisition_clicks_retention_days = 7` (`backend/app/core/config.py:433`). Перед удалением они сворачиваются в бессрочную таблицу `acquisition_daily` (день × метки → клики и атрибутированные регистрации): `acquisition_service.py:259-348`, `backend/app/workers/retention.py:849-855`. Колонка `clicks_14d` в CRM фактически покрывает 7 дней (`admin_analytics.py:423-429`).

**Где лендинг записывает клики.** Отправка `POST /analytics/acquisition` (`backend/app/api/analytics.py:519-538`) идёт из двух мест:
- `sendAcquisition()` внутри `reachDownloadGoal()` (`frontend-landing/src/lib/analytics.ts:77-84`);
- `/get` при загрузке, если пришли не с главной (`frontend-landing/src/pages/GetAppPage.vue:39-42`).

Кто вызывает:
- `/get`: скан QR и кнопка главной `?from=home` (`frontend-landing/src/pages/HomePage.vue:35`, `frontend-landing/src/components/SiteHeader.vue:40`);
- `/i/:token`: кнопка стора (`frontend-landing/src/pages/ReferralInvitePage.vue:98-103`, `:307`);
- `/open`: кнопки сторов (`frontend-landing/src/pages/OpenAppPage.vue:76`, `:83`).

На самой главной клика нет: она ведёт на `/get`.

Замечание: при скане QR с телефона на `/get` пишутся две строки клика, `get_<платформа>` (`GetAppPage.vue:42`) и `download_*` из `reachDownloadGoal` (`:48`, `:58`). Клики по QR завышены, а сопоставление с регистрацией берёт последний клик и от дубля не страдает.

**UTM на лендинге.** `captureUtm` при загрузке (`frontend-landing/src/main.ts:19`) кладёт `utm_*` и клик-идентификатор в `sessionStorage['swap.utm']`. Действует правило «последнее касание»: новые метки перезаписывают старые (`frontend-landing/src/lib/acquisition.ts:96-126`). Дальше:
- при пустом `utm_source` источник достраивается по `yclid` или рефереру (`acquisition.ts:88-94`);
- без меток работает фолбэк по рефереру (`:35-58`);
- переходы из Telegram и WhatsApp реферер не передают (`:35-37`).

**Ссылки трекеров AppMetrica** (`frontend-landing/src/lib/stores.ts:54-68`) получают те же метки визита (`acquisition.ts:153-169`). Если меток нет, ставится `utm_source=swapswap.ru&utm_medium=referral&utm_campaign=<контекст: cta|install|get|invite|hero|open>`. Для `/open` метки переопределяются на `utm_source=telegram&utm_medium=channel&utm_campaign=daily_look` и `deeplink` (`frontend-landing/src/lib/openTarget.ts:48-56`). Значение `daily_look` зашито в код: у постов рубрики знака трекер AppMetrica тоже получит `daily_look`, хотя в `acquisition_clicks` уйдут метки визита (`zodiac_look`, знак).

**Счётчики на сайте:** Яндекс.Метрика `111239095` и пиксель VK `3784172` (`frontend-landing/src/lib/analytics.ts:21-22`). Цели: `download_*`, `install_view`, `pay_step_*` (`analytics.ts:40-64`).

**Install Referrer приложение само не читает:** библиотеки нет, грепом ничего не нашлось. В комментарии прямо сказано: «приложение Install Referrer не читает» (`stores.ts:51-52`). Install Referrer читает только SDK AppMetrica ради отложенного диплинка на Android. Универсальных ссылок и App Links нет, есть только схема `swap` (`mobile/app.json:8`).

## 4. Реферальная программа

- **Награды нет.** Это записано в `backend/app/services/referral_service.py:1` и `:335-336`: «Награды нет (волна 7…)». Подтверждение создаёт только запись `Referral(CREDITED)` (`:290-341`).
- **Ссылка** имеет вид `https://swapswap.ru/i/<token>` (`referral_service.py:91-92`, `config.py:377`) и выдаётся через `GET /referrals/me` (`backend/app/api/referrals.py:60-76`).
- **Что делает ссылка.** `/i/:token` (`frontend-landing/src/router.ts:105-109`) показывает экран «Тебя пригласили в SWAP». Описание продукта на нём — из 1.x: «выбирают одежду свайпом: листаешь ленту магазинов…» (`ReferralInvitePage.vue:217-220`). Дальше на странице:
  - форма номера, ответ «Номер запомнили» → `POST /referrals/claim-phone` хранит HMAC номера (`referrals.py:99-176`);
  - кнопка стора через трекер с контекстом `invite` (`ReferralInvitePage.vue:75`);
  - сам токен в метки не передаётся (`acquisition.ts:149-151`);
  - на десктопе вместо формы показывается QR.
- **Что видит приглашённая.** После входа `GET /referrals/pending` (`referrals.py:179-186`) вызывает шторку подтверждения `mobile/src/components/referral/ReferralConfirmHost.tsx`, затем `confirm` или `decline`.
- **Где ссылка в приложении.** Только в профиле, карточка «Позвать подругу» (`mobile/src/screens/profile/Profile2Screen.tsx:269-282`, `:520-527`). Текст без награды и UTM: «Смотри, SWAP собирает образы…» плюс ссылка (`mobile/src/lib/referral.ts:13-26`). Счётчик `credited_count` в интерфейсе не выводится, он есть только в типе `mobile/src/types/referral.ts:13`.
- **Замеры.** В реферальном потоке нет ни одного `analytics.emit` (grep по `referral_service.py` пуст) и нет клиентского события шаринга. Отчёта в CRM по рефералам нет. Признак «реферал» использует только скрипт `backend/scripts/core_users_dump.py:541-548`.

## 5. Шаринг

| Где | Что уходит | Ссылка или UTM | Событие |
|---|---|---|---|
| «Сегодня», только экран первого дня (`TodayScreen.tsx:692-694`) | Сам кадр образа (`heroUrl`) файлом через `expo-sharing` (`TodayScreen.tsx:180-205`, `mobile/src/lib/nativeSharing.ts:48-55`). Фолбэк на старых сборках: iOS — картинка, Android — текст «Мой первый образ в SWAP · swapswap.ru» (`:197`) | Ссылки на картинке нет, в тексте фолбэка домен без UTM | нет |
| Карточка образа в Шкафу (`mobile/src/screens/wardrobe2/LookCard2Screen.tsx:83-93`) | Кадр примерки файлом | нет | нет |
| Мудборд и карта знака (`mobile/src/screens/style/MoodShareScreen.tsx:72-86`) | Картинка 1080×1920, которую рисует сервер; на ней напечатан адрес `swapswap.ru/m` или `/z` (`backend/app/services/mood/share.py:34-35`) | nginx отдаёт 302 на `/?utm_source=app_share&utm_campaign=mood|stars` (`frontend-landing/nginx.conf:62-68`, `router.ts:114-115`) | `client:mood_share_open {kind, face}` |
| Реферальная ссылка (профиль) | Текст плюс `/i/<token>` (`referral.ts:24-26`) | без UTM, токен в пути | нет |

Кнопки «Поделиться в Telegram» (`t.me/share`, `tg://msg`) нет ни в приложении, ни на лендинге (grep пуст). Везде используется системная шторка.

## 6. Пуши

**Каталог пушей 2.0** — `backend/app/services/push_copy_2_0.py`:
- `today:ready`, `today:week`, `today:ready_things` (`:15-21`);
- `look:tryon_saved_ready`, `shop:taste_drop`, `shop:taste_new` (`:26-34`);
- `stylist:answered` (`:38-40`);
- `mood:ready`, `mood:failed` (`:44-47`);
- `access:granted`, `access:ending`, `access:ended`, `access:revoked`, `tg:linked` (`:52-66`);
- разовые пуши о закрытии Даром (`:71-78`).

**Утренний пуш «Сегодня»** — `backend/app/workers/today_push.py`:
- крон каждые 15 минут (`backend/app/workers/worker.py:237`);
- отправка в 9:00–9:14 по часовому поясу города, без города — Москва (`today_push.py:39-40`, `:85-87`);
- только тем, кто включил утренние пуши (`push_ask_state.morning`, `:59`);
- только тем, кто открывал «Сегодня» за последние 7 дней: «молчащим не напоминаем каждый день» (`:9-10`, `:89-91`);
- не на стене бесплатных открытий (`:95-100`).

**Тихие часы** 22:00–09:00 по местному времени (`config.py:1200-1202`, `backend/app/services/push_service.py:134-145`). Пуш в тихие часы отбрасывается, а не откладывается (`push_service.py:152-153`).

**Пуши по сохранённому и по вкусу:**
- окно 9–11 по городу, потолок «1 в день, 3 в неделю» (`backend/app/services/shop_saved_push.py:4-6`);
- пуши вкуса уходят только в будни (`backend/app/services/taste_push.py:5-8`);
- крон раз в час (`worker.py:291`).

**Напоминание о конце доступа:** крон раз в час (`worker.py:269`), `access:ending` за 3 дня (`backend/app/services/access.py:89`).

**Пуша для неактивных (реактивации) нет.** Утренний пуш прямо исключает тех, кто не открывал «Сегодня» 7 дней (`today_push.py:9-10`). Другого механизма реактивации нет: grep по `push*` и `workers` пуст.

**Как замерить пуши.** На сервере пишется `push_send:*` с `event_type` и платформой (`push_service.py:9-16`, `:345-467`), на клиенте — `client:push_opened {event_type}` (`analytics.py:889`). Долю открытий по типу пуша можно посчитать только ручным SQL: `/timeseries` по props не фильтрует.

## 7. Telegram: бот и канал

**Бот** (`backend/app/services/tg_bot_service.py:1-20`):
- привязка аккаунта;
- платёжный контур: кнопки `buy:*` создают PENDING-платёж ЮKassa;
- на iOS через бота идёт весь «доступ на 30 дней» (`mobile/src/lib/accessOpen.ios.ts:14-35`);
- коды входа как запасной путь вместо SMS (`backend/app/services/tg_code_service.py:1-11`);
- бонус за подключение бота (`bot_bonus_granted`, `tg_bot_service.py:1096`);
- рассылок по расписанию нет (`tg_bot_service.py:18-19`).

**Канал** (`backend/app/workers/autopost.py:1-20`):
- черновик «образа дня» в 04:09 UTC (07:09 МСК) и рубрика «образ для знака» в 04:29 UTC (`worker.py:296-305`);
- публикация после одобрения в CRM (`backend/app/api/admin_autopost.py:262`), окно 09:00–21:00 МСК, интервал 2 часа (`backend/app/services/autopost/scheduling.py:1-11`).

**Формат кнопки под постом** (`backend/app/services/autopost/links.py:17-29`, база `config.py:184`):
`https://swapswap.ru/open?look=<public_id>&utm_source=telegram&utm_medium=channel&utm_campaign=daily_look|zodiac_look[&utm_content=<ключ знака>]`.
Страница `/open` открывает `swap://look/<id>`, а если приложения нет — показывает кнопки сторов через трекер с диплинком (`OpenAppPage.vue:15-30`).

**Статистика канала** (подписчики, просмотры) в БД не импортируется: grep по `getChatMemberCount`, `views` пуст. Заход из канала в приложение виден только как `client:post_look_open {source}`.

## 8. Admitad и переходы в магазин

**Импорта статистики Admitad (конверсии, комиссия) нет.**
- По `admitad|advcake|postback|conversion|commission` в `backend/app` находятся только коннекторы фидов. Адаптер Admitad — это OAuth, карточка программы и YML-фид (`backend/app/shop/networks/admitad.py:1-6`).
- Скрипт трекшна говорит прямо: «Выручки партнёров нет: статистика Admitad в базу не импортируется» (`backend/scripts/traction_dump.py:27`).

**`shop_out_clicks`** (`backend/app/models/shop.py:471-504`): строка на каждый переход, без человека. Поля: `product_id`, `sku_id`, `subid` (HMAC для сверки с Admitad), `surface`, `explore`.

**`shop_out_intents`** (`backend/app/models/shop_out_intent.py:87-104`): человек, `product_token`, магазин, категория, `surface`. Время огрублено до суток, хранение 120 дней (`config.py:983`).

**Что показывает CRM.** Только общее число переходов и уникальных `subid` за окно в «Окупаемости» (`admin_analytics.py:938-944`; `frontend-admin/src/pages/AnalyticsPaybackPage.vue:191`, `:409`). Разбивки по магазинам и поверхностям в CRM нет: в `backend/app/services/admin_shop_service.py` переходы не считаются. Разбивку по магазинам и местам нажатия даёт только `traction_dump.py:290-296`, `:495-502`. Колонку `surface` ни один отчёт не читает: grep пуст.

## 9. `backend/scripts/traction_dump.py` — что даст первый срез

Запуск в контейнере, только чтение (`:5-13`). Из людей вычтены CRM-учётки, модераторы, команда и демо-аккаунт (`:15-17`, `:107-115`).

**Люди:**
- живые и удалённые аккаунты, дата первой регистрации (`:119-127`);
- открывали приложение сегодня, за 7 и 30 дней и хоть раз — по `last_app_seen_on` (`:128-139`);
- новые по месяцам и по неделям, 10 недель (`:141-158`);
- платформа, версия сборки, топ-10 городов (`:160-179`);
- прошли онбординг v2 (`:180-184`);
- новые за 7 дней и сколько из них свайпали Shop (`:185-192`);
- «откуда пришли», топ-8 по `acq_source` (`:200-207`), доля размеченных по неделям (`:208-217`);
- токены пушей и их доля среди открывавших за 7 и 30 дней (`:218-235`).

**Shop:**
- магазины и товары в ленте (`:239-268`);
- переходы в магазин: всего, за 7 и 30 дней, по неделям, по магазинам (`:270-296`);
- люди с переходами из `shop_out_intents` (`:298-309`);
- решения по карточкам и исходы (`:310-327`);
- разрез людей с решениями (`:330-351`);
- сердечки и движение цен (`:352-370`);
- цепочка Shop по неделям (`:388-425`), сессии до экрана товара (`:426-443`), источники открытия товара (`:444-450`);
- покрытие примерки товаров, переходы после примерки и по месту нажатия (`:455-502`).

**Гардероб, примерка, деньги:**
- люди со шкафом от 1, 3 и 10 вещей, медиана, источники вещей (`:506-522`);
- удачные примерки вещи и образа за всё время и за 30 дней по `tryon_succeeded` и `look_tryon_succeeded` (`:523-537`);
- оплаты, сумма, возвраты, число платящих, PENDING по всем продуктам без разбивки (`:538-551`).

**Чего в скрипте нет для 2.0:**
- открытий «Сегодня», реакций, Нити, мудборда, знака;
- платежей с разбивкой по продуктам basic, pro и пакетам;
- платящих по источнику;
- рефералов;
- фоновых примерок 2.0 (`tryon_bg_done`).

Кроме того, колонка «сохран. открыт» смотрит на экран `Favorites` (`:412-413`), которого в клиенте 2.0 нет (`analytics.py:673-674`), поэтому она будет нулевой.

## 10. Пейволл и платёжные триггеры

**`OFFER_TRIGGERS`** (`backend/app/services/access.py:72-81`): `wall`, `tryon_out`, `video`, `ending`, `profile`, `mood`, `stylist`, `wardrobe`. Зеркало на сервере аналитики — `_OFFER_TRIGGERS` (`analytics.py:980-982`).

**Цены:** `basic_30` 399 ₽ и `pro_30` 699 ₽ (`access.py:45-49`). Бесплатно до 5 своих вещей (`:84`).

**События от открытия пейволла до оплаты:**
1. Стена: `client:wall_shown {trigger: openings, plan: free, zero_liked}` (`TodayScreen.tsx:260`).
2. Экран доступа на Android: `client:access_screen_view {trigger, platform}` (`AccessScreen.tsx:196`). На iOS вместо этого `client:bot_offer_tap {trigger}` (`accessOpen.ios.ts:32`).
3. Нажатие «Оплатить»: `client:access_cta_tap {trigger, product_key}` (`AccessScreen.tsx:261`).
4. Платёж создан: `access_payment_created {channel: app|bot, product_key, trigger}` (`billing.py:127-138`, `tg_bot_service.py:1240-1251`).
5. Оплата прошла: `access_period_granted {plan, source: payment|upgrade, stacked}` (`billing_service.py:706-715`), **без `trigger`**. Колонки `trigger` нет и в `payments` (`backend/app/models/payment.py:34-62`). Клиентского `client:subscription_start` нет (см. п. 2.2).
6. Пакеты примерок 1.x: `tryon_purchase_initiated` → `tryon_purchase_completed`. Касса 1.x отдаёт `client:paywall` (`mobile/src/lib/paywallTelemetry.ts:42`).

**Ни одна ручка CRM не читает** `access_screen_view`, `access_cta_tap`, `access_payment_created` и `access_period_granted`. Grep по `admin*.py`, сервисам и `frontend-admin` находит только места записи. Деньги по подпискам есть в `/admin/money/access`, но воронки «повод → экран → оплата» нет.

## Пробелы замера

1. **В AppMetrica нет событий 2.0.** Из ключевых событий уходят только `registration_completed` и `shop_out`; `shop_opened` и `item_uploaded` объявлены, но не отправляются (`appMetrica.ts:43-47`). Нет revenue и постбеков в кабинеты (`stores.ts:35-40`). Рекламные кабинеты не могут оптимизироваться на активацию или оплату, видна только регистрация, да и то лишь в самой AppMetrica.
2. **Атрибуция только по IP с окном 72 часа и без вклада AppMetrica в БД.** Связи «установка из трекера AppMetrica → пользователь в нашей БД» нет. На iOS отложенного диплинка нет. Сырые клики хранятся 7 дней.
3. **Нет когорт ретеншна D1/D7/D30** ни в CRM, ни по источнику. Есть только недельные W0–W4 в `liveness_dump.py` без разреза по `acq_*`.
4. **«Активный» в CRM не учитывает действия 2.0** (`activity.py:61-99`): «Сегодня», реакции, Нить, мудборд, знак. DAU и WAU для 2.0 занижены.
5. **Нет отчёта «платящие и выручка по источнику привлечения».**
6. **«Окупаемость» и «Платные функции» не видят подписок**: префиксы `tryon_` и `look_` (`admin_analytics.py:951-968`), `paid_analytics.py:66-80`. Число «Платили за примерки» в `/audience` тоже без подписок.
7. **Нет воронки от повода пейволла к оплате.** Триггер теряется между «создан» и «оплачен»: в `access_period_granted` и `payments` его нет. Клиентское `subscription_start` не шлётся.
8. **Нет импорта Admitad** (конверсии и комиссия), поэтому выручка Shop и доход по поверхностям неизвестны. В CRM нет разбивки переходов по магазинам и поверхностям.
9. **Рефералы не замеряются**: нет событий и нет отчёта. Шаринг ссылки не логируется, ссылка без UTM. Лендинг `/i/` описывает продукт 1.x.
10. **Шаринг образа («Сегодня», Шкаф) без ссылки и без события.** Измерим только шаринг мудборда и знака: короткий адрес `/m`, `/z` и `utm_source=app_share`.
11. **Нет реактивационного пуша.** Утренний пуш уходит только тем, кто открывал «Сегодня» за последние 7 дней.
12. **Канал Telegram:** нет подписчиков и просмотров постов в БД. Трекер AppMetrica для постов знака получает `utm_campaign=daily_look` (`openTarget.ts:54`).
13. **Мелочи с цифрами:**
    - клик по QR на мобильном `/get` пишется дважды;
    - `clicks_14d` в CRM фактически за 7 дней;
    - `traction_dump` считает экран `Favorites`, которого в 2.0 нет;
    - клиентские события 2.0, которые принимает сервер, но не шлёт мобилка: `feed_view`, `video_played`, `new_item_rendered`, `wall_dismissed`, `subscription_*`.

## Что можно снять уже сейчас без кода

- **CRM → «Аналитика»** (`/admin/analytics/summary`, `/audience`, `/funnels`): DAU и WAU; регистрации по дням; «Откуда пришли» (метки → клики → регистрации) и топ фраз; число неатрибуцированных; платформы и сборки; воронка входа «открыли → номер → код» и SMS.
- **`/admin/analytics/timeseries?event_type=<тип>`**: дневной ряд по любому событию 2.0, например `client:today_open`, `client:look_reaction`, `client:stylist_send`, `client:mood_built`, `client:access_screen_view`, `access_payment_created`, `access_period_granted`, `push_send:sent`, `client:push_opened`. Без разреза по props.
- **CRM → «Деньги» → «Доступ»** (`/admin/money/access`): выручка basic, pro и пакетов, платящие сейчас, продления, апгрейды. **«Покупки»** с CSV (`/admin/money/purchases/export.csv`, супер-админ): платежи с `user_id` и каналом. Источник у отдельного человека можно сверить по карточке пользователя (`acq_source`, `acq_campaign`).
- **CRM → «Аналитика» → «Бот»** (`/admin/analytics/bot`): подключения бота, нуджи, коды входа.
- **Скрипты в контейнере, только чтение:**
  - `python scripts/traction_dump.py` — срез из п. 9;
  - `python scripts/liveness_dump.py` — активные по дням, недельные когорты W0–W4, давность последнего действия, запуски по дням;
  - `python scripts/core_users_dump.py` — ядро возвращающихся, со источником `utm` или реферала у каждого.
- **Внешние кабинеты:** Яндекс.Метрика `111239095` (цели `download_*`, `install_view`, `pay_step_*`, метки `app_share` и `telegram/channel`); пиксель VK `3784172`; AppMetrica, трекеры «Лендинг Android» и «Лендинг iOS», где установка засчитывается на «Получить код».
- **Ручной SQL** (только чтение, кода не требует): связать `users.acq_*` с `payments` (платящие по источнику), ретеншн по `analytics_events.actor_id` для `client:today_open` и `client:episode_start` с 12.10, `looks.reacted_at`, долю открытий пушей (`push_send:sent` против `client:push_opened` по `props.event_type`).
