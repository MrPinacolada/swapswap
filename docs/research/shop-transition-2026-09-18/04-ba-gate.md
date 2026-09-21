# 04 · Гейт business-analyst: FR импорта фида, ленты товаров, перехода, CRM (2026-09-18)

> Сводка редактора: 43 FR с приёмкой, все с привязкой к существующему коду. Ключевые решения
> агента, которые я принимаю в бриф: отдельная `ProductFavorite` (не ломать `Favorite` с FK на
> вещи), своя ручка `/shop/feed` с детерминированной сортировкой (скидка, новизна) без
> `feed_deck`, потоковый импорт фида отдельной ARQ-задачей на магазин с NX-локом и дифом по
> хешу, видимость магазина = ACTIVE ∧ enabled в CRM ∧ фид скачан, `shop_out` с subid =
> `session_hash`, allowlist первым коммитом. Пять вопросов Q-BA1…5 уходят в бриф как развилки
> (кэш фото, TTL у свайпа влево, поведение при сбое диплинка, товар без категории, рубли или
> копейки наружу). Оценка бэка + CRM: 13–15 дней. Текст агента без правок.

---

# Функциональные требования — Shop-first через Admitad, фаза 1 (BA-гейт)

Источники: `docs/research/shop-transition-2026-09-18/00-roadmap.md` (решения D-0.1–D-0.6, разведка Admitad §1, объём §2, вопросы §4), `CLAUDE.md`, `backend/app/models/item.py`, `backend/app/models/favorite.py`, `backend/app/services/favorite_service.py`, `backend/app/services/feed_deck.py`, `backend/app/api/items.py`, `backend/app/workers/worker.py`, `backend/app/models/category.py`, `docs/DECISIONS.md` (D-44), `backend/app/api/deps.py`, `backend/app/api/ops.py`, `backend/app/services/analytics.py`, `backend/app/core/egress.py`, `backend/app/services/storage.py`, `backend/app/services/admin_account_service.py`, `backend/app/models/admin_audit_log.py`, `frontend-admin/src/pages/*`.

## 1. Сущности и инварианты

- **FR-1.** `Store` (программа Admitad): `campaign_id` UNIQUE NOT NULL, `name`, `site_url`, `logo_url`, `legal_entity` (`advertiser_legal_info`), `description`, `admitad_status` enum{PENDING,ACTIVE,DECLINED,DISABLED}, `enabled` bool default false, `placement` enum{MAIN,KIDS} nullable, `sort_order`, `products_xml_link`/`products_csv_link` (не отдаются наружу API), `last_synced_at`, `last_feed_import_at`, `last_feed_error`, счётчики фида. Приёмка: миграция с UNIQUE(campaign_id); ни один мобильный ответ не содержит products_xml_link/products_csv_link.
- **FR-2.** `Product`: `store_id` FK CASCADE, `offer_id` (Admitad `offer id`), `url`, `available` bool, `price_kopecks`/`old_price_kopecks` int (целые, правило CLAUDE.md #5 распространяется и на деньги фида), `category_id` FK `categories.id` NULL, `category_raw`, `name`, `description`, `vendor`, `vendor_code`, `model`, `size`/`color` (сырые `param`), `photos` ARRAY, `content_hash`, `first_seen_at`/`last_seen_at`/`gone_at`. UNIQUE(store_id, offer_id). Приёмка: повторный импорт с тем же offer_id обновляет, не дублирует.
- **FR-3.** `ProductPrice` (append-only): `product_id`, `price_kopecks`, `old_price_kopecks`, `recorded_at`; строка пишется ТОЛЬКО при реальном изменении цены (не на каждый импорт) — витринная история, без экономического веса (в отличие от `PointsTransaction`). Приёмка: 10 импортов без изменения цены → 1 строка.
- **FR-4.** Избранные товары — **отдельная таблица `ProductFavorite`**, не расширение `Favorite` (`backend/app/models/favorite.py:16-27`). Аргумент: `item_id` там — non-nullable FK на `items.id` с UNIQUE(user_id,item_id); полиморфизм сломал бы это ограничение и заставил переписать каждого потребителя — `favorite_service.list_favorites` (derive `state` из Item/Deal-машины, которой у товара нет), `items.py:641` (исключение избранного из ленты вещей), `feed_deck.py:251-253` (affinity по Category вещей-дарения). Приёмка: `ProductFavorite(user_id, product_id)` UNIQUE, существующие тесты Favorite/feed не трогаются.
- **FR-5.** `state` для ProductFavorite — своя простая функция (available|sold_out|price_drop), НЕ переиспользует ветку `favorite_service.py:198-231` (6 состояний на ItemStatus/DealStatus, у товара их нет). Приёмка: available=false → sold_out; цена ниже цены сохранения → price_drop.
- **FR-6.** Категории фида маппятся в существующую таблицу `categories` (`backend/app/models/category.py`, D-44 атомарные + group_key) — новую таксономию не заводим. Товар без category_id не участвует в категорийных фильтрах. Приёмка: импорт не создаёт Category-строк сам.
- **FR-7.** Partial-индекс (store_id, id) WHERE available AND category_id IS NOT NULL — аналог `ix_items_feed_active` (`item.py:158-163`). Приёмка: EXPLAIN без Seq Scan на 10×20k офферов.
- **FR-8.** Product с available=false дольше `shop_gone_retention_days` (default 30) — физически удаляется ежедневным ARQ-кроном, паттерн D-32 (`docs/DECISIONS.md:325-329`), но БЕЗ легального мотива (не ПД) — чистая гигиена индекса. ProductPrice каскадом. Приёмка: idempotent повтор = 0 мутаций.
- **FR-9.** Крон ретеншна — свой слот рядом с `run_retention` (`backend/app/workers/worker.py:164`), отдельная функция, не смешана с 152-ФЗ-очисткой. Приёмка: зарегистрирован в `WorkerSettings.cron_jobs`.

## 2. Синк программ

- **FR-10.** Hourly cron `sync_admitad_programs` (паттерн `worker.py:149-183`) тянет `GET /advcampaigns/website/{id}/` без фильтра статуса, upsert Store по campaign_id; новый campaign → PENDING, enabled=false. Приёмка: новый магазин не виден в ленте до ручного enabled=true.
- **FR-11.** PENDING→ACTIVE не флипает `enabled` автоматически; ACTIVE→DECLINED/DISABLED прячет магазин из ленты немедленно, Product-строки не удаляются (на случай переподключения). Приёмка: смена статуса в фикстуре → исчезновение из `/shop/feed` без потери строк.
- **FR-12.** Видимость = `admitad_status==ACTIVE AND enabled AND last_feed_import_at IS NOT NULL`. Приёмка: тест на все 8 комбинаций трёх условий.
- **FR-13.** Kill-switch `SHOP_ENABLED` (Settings) глушит `/shop/*` на пустой ответ — это backend-рубильник поверх мобильных `SHOP_FEED`/`SHOP_DEFAULT` (roadmap §2 п.10, те про раскатку клиента). Приёмка: SHOP_ENABLED=false → `[]` без похода в БД/Admitad.

## 3. Импорт фида

- **FR-14.** Своя ARQ job `import_store_feed(store_id)` на каждый ACTIVE-магазин, крон раз в 6ч только enqueue'ит (паттерн отдельных функций `moderate_item`/`remove_background`, `worker.py:143-147`), не один блокирующий цикл по всем. Приёмка: N job-id за один тик крона на N активных магазинов.
- **FR-15.** Лок `SET NX EX shop:import:lock:{store_id}` (паттерн `deck_merge_lock_key`, `feed_deck.py:102-108`), TTL ~20 мин. Приёмка: параллельный повтор пропускается.
- **FR-16.** Скачивание — потоковое (httpx stream), не `.content` целиком в память; для внешних вызовов в кодовой базе прецедента такого объёма нет (все текущие — мелкий JSON/фото) — новый паттерн, gate `license-engineer` на парсер (roadmap фаза 1). Приёмка: RSS воркера не растёт линейно с размером фида (замер на первом реальном).
- **FR-17.** Парсинг потоковый (iterparse для XML / построчный csv), commit пачками (~500), не одна транзакция на весь фид. Приёмка: ни одна БД-транзакция импорта не держится дольше нескольких секунд.
- **FR-18.** Admitad, вероятно, достижим напрямую из РФ (в отличие от Anthropic/Telegram/FCM, `egress.py:1-14`) — `foreign_client()`/KZ-прокси не нужен. Приёмка: подтвердить первым реальным скачиванием (сейчас 400, пока PENDING).
- **FR-19.** Диф по offer_id+content_hash: новый→INSERT+первая цена; изменился хеш→UPDATE+ProductPrice только при смене цены; пропал в проходе→available=false, gone_at=now() (не удаление, забирает FR-8); не изменился→только last_seen_at. Upsert тем же приёмом, что `on_conflict_do_nothing` в `favorite_service.py:107-112`. Приёмка: неизменный фид не плодит ProductPrice-строк.
- **FR-20.** Лимит `shop_feed_max_products_per_store` — тот же дух, что QS-L10 в `items.py:608-609` (untrusted-size внешний вход). Приёмка: искусственно раздутый фид обрезается, не валит импорт.
- **FR-21.** Идемпотентность/повтор: сбой на середине — откат пачки, `last_feed_error` пишется; HTTP 400 (программа ещё PENDING) — не ошибка, без алерта. Приёмка: 400 не плодит error-строки; 5xx/timeout — плодит и виден в health/deep.
- **FR-22.** Метрики — одна строка на проход в стиле `feed-deck build:` (`feed_deck.py:419-446`): `shop-feed import: store=<id> offers=<n> new=<n> updated=<n> gone=<n> errors=<n> duration_ms=<n>`. Приёмка: парсится тем же grep-принципом.
- **FR-23.** `/health/deep`: `checks.shop_feed`=warn при последнем импорте активного магазина старше `shop_feed_stale_hours` (default 18) — мягкая проверка, паттерн `_SOFT_CHECKS` (`ops.py:80-83`), видна только модератору (`ops.py:97-99`). Приёмка: состаренный `last_feed_import_at` → warn, без обязательного 503 на весь сервис.

## 4. Фото

- **FR-24.** Первое фото обязательно: без `photos[0]` товар не входит в ленту/фильтры, но остаётся в БД. Приёмка: фикстура без `picture` не в `/shop/feed`, не роняет импорт пачки.
- **FR-25.** По умолчанию — хотлинк оригинала (Product.photos = URL мерчанта как есть), без прохода через `storage.py` (контраст с `Item.photos`, которые всегда наши S3-ключи, `items.py:850`). Приёмка: `ShopProductRead.photos` отдаёт внешние URL напрямую.
- **FR-26.** Кэш миниатюр — опционально (Q5 открыт), только первое фото, только при первом появлении offer_id, в публичный бакет под новым префиксом `shop/` (требует добавить в `_PUBLIC_PREFIXES`, `storage.py:42`). Приёмка: решение "всегда/по проблеме" — за senior-backend после первого реального фида.

## 5. Лента товаров

- **FR-27.** `GET /shop/feed` — отдельная ручка, не переиспользует `/items/feed`; `ShopProductRead`: id, name, price_rub, old_price_rub, discount_percent (5–95%), photos, store_id/name/logo, category_name, size, color — без condition/defect_flags/district/owner (половина полей `FeedItemRead`, `schemas/item.py:77-116`, товару не нужна). Приёмка: схема-тест не содержит geo/condition/owner-полей.
- **FR-28.** Первый срез — явная детерминированная формула (скидка убыв., затем новизна убыв.), без affinity/session_boost/ε-пинов `feed_deck.py`. Приёмка: юнит-тест сортировки на фикстуре.
- **FR-29.** Курсорная пагинация, тот же контракт `?cursor=&limit=`, что у `/items/feed` (`items.py:593-594`), keyset на (сортировочный ключ, id). Приёмка: вставка новых товаров между страницами не дублирует/не пропускает уже отданное.
- **FR-30.** Исключение свайпнутых влево — `ProductSwipeLeft` с TTL ~14 дней (а не навсегда, как `SwipeLeft` у Item, `items.py:634`): бесконечно обновляемый каталог не масштабируется на постоянный skip — отклонение от прецедента, нужен явный product-manager sign-off (§10 Q-BA2). Приёмка: товар возвращается в ленту через 14 дней.
- **FR-31.** Main/Kids на уровне `Store.placement` (FR-1), не Product; `?placement=main|kids`; авто-правил категоризации нет — оператор проставляет вручную (FR-38); 0 kids-магазинов → пустой список. Приёмка: `[]`, не 404/500.
- **FR-32.** Фильтры: category_id/group_key (FR-6), size (точное совпадение по сырой строке), price_range, store_id, discount_only — аддитивные AND, принцип "фильтр не расширяет скоуп" (`items.py:601-604`). Приёмка: пустые фильтры = ответ без query-параметров.

## 6. Переход к магазину

- **FR-33.** `POST /shop/products/{id}/out` → `services/admitad.py` строит диплинк (`GET /deeplink/{website_id}/advcampaign/{campaign_id}/?ulp=<Product.url>&subid=...`), возвращает URL; переход во внешний браузер, не WebView (атрибуция по редиректу через домен Admitad, roadmap §1). Приёмка: ответ не содержит секретов Admitad.
- **FR-34.** subid = `analytics.session_hash(token)` — тот же хелпер, что уже даёт `session_id` в `feed_loaded` (`items.py:830`), а не сырой user_id. Приёмка: один subid на сессию, разные — на разных.
- **FR-35.** Серверное событие `shop_out` (`analytics.emit`, паттерн `favorite_service.py:122`), props: store_id, product_id, campaign_id, first_out (по аналогии с `first_interest_owner_id`, `favorite_service.py:113-115`). Приёмка: повторный тап той же сессией не даёт второй `first_out=true`.
- **FR-36.** Поведение при сбое Admitad (404/timeout) — retry один раз, затем `Product.url` без subid ИЛИ отказ: НЕ чисто техническое решение — у Befree/Finn Flare/Love Republic/Ostin запрещён «мотивированный трафик» (roadmap §1), частая подмена без атрибуции искажает отчётность перед сетью. Открытый вопрос product-manager+legal-advisor (§10 Q-BA3), BA не закрывает в одиночку.
- **FR-37.** Rate-limit на ручку — тот же `core/ratelimit.py` Window/enforce (`ops.py:90`), отдельное окно от свайпов. Приёмка: превышение → AppError в едином формате `{error,message,status_code}`.

## 7. CRM

- **FR-38.** `StoresPage.vue`+`StoreDetailPage.vue` по образцу пары `EventsPage.vue`+`EventFormPage.vue`: статус, юрлицо, описание, enabled-тумблер, placement, счётчики/ошибка фида. Приёмка: ModeratorUser видит PENDING-магазины, enabled недоступен без заполненного юрлица.
- **FR-39.** Категорийный маппинг — **новый тип экрана**: ни `ModerationPage.vue` (очередь на одну вещь), ни другие страницы `frontend-admin/src/pages/` не дают прецедента "внешний ключ фида → наша категория". Приёмка: учтено как новая фича в оценке объёма (§10), не «переиспользовать существующее».
- **FR-40.** Права: `ModeratorUser` (`deps.py:367`) — просмотр/вкл-выкл/правка/маппинг; `SuperAdminUser` (`deps.py:368`, `get_superadmin`, `deps.py:300-306`) — подключение ключей, удаление магазина, просмотр `products_xml_link`/`products_csv_link` (тот же принцип, что супер-only `/admin/logs/dump`, `ops.py:119-135`). Приёмка: приглашённый оператор — 403 на удаление и на эти поля в ответе.
- **FR-41.** Аудит через существующий `audit_service.record(...)` (паттерн `ADMIN_ACCOUNT_ENABLED`/`DISABLED`, `admin_account_service.py:321-323,476-478`) с новыми `AdminAuditAction`: STORE_ENABLED/STORE_DISABLED/STORE_CATEGORY_MAPPED. Приёмка: строка в `admin_audit_log` на каждое такое действие.

## 8. Аналитика

- **FR-42.** Серверные: `shop_out` (FR-35), `shop_favorite_add`/`remove` (паттерн `swipe_right`, `favorite_service.py:122`), `shop_feed_loaded` (аналог `feed_loaded`, `items.py:827-832`). Клиентские — расширить `CLIENT_EVENT_ALLOWLIST` (`analytics.py:100`): `client:shop_card_tap`, `client:shop_swipe_left`, `client:shop_filter_applied`, `client:shop_out_confirm_shown`/`confirmed`. Приёмка: неизвестное значение молча дропается, не 422.
- **FR-43.** Allowlist — первым коммитом, до мобильной части (roadmap §2 п.5), иначе повторится потеря событий, описанная в `analytics.py:132-136,155-160` ("шестой зафиксированный разъезд"). Приёмка: событие существует в allowlist до мержа мобильного клиента фазы 4.

## 9. Переиспользование

**Берём:** `Category`/`group_key` (D-44) для маппинга; upsert-паттерн `ON CONFLICT` (`favorite_service.py:107-112`); `ModeratorUser`/`SuperAdminUser`+`audit_service` (`deps.py`, `admin_account_service.py`); `analytics.emit`+allowlist; `core/ratelimit.py`; Valkey NX-лок-паттерн (`feed_deck.py:102-108`); ARQ cron/job-паттерн (`worker.py`); `_PUBLIC_PREFIXES` (`storage.py`) при кэше миниатюр; partial-индекс ленты (`item.py:158-163`); инвариант «цены целыми».

**НЕ берём:** `feed_deck.py` целиком (Valkey-снапшот, affinity по вещам-дарению, session_boost, ε-пины, Herfindahl) — построен под дефицитную district-scoped ленту чужих вещей с 5-минутным `feed_score`-кроном (`item.py:110-152`, `worker.py:159`); у магазина нет географии, а «аффинность» к дарению не связана со вкусом к покупкам — сам roadmap уже отвечает на Q4 явно («свой контур не переиспользуем на первом срезе», §2 п.4). Не берём derived-`state` из `favorite_service.py:198-231` (завязан на Deal-машину). Не берём `FeedItemRead`/`/items/feed` контракт целиком (вдвое больше полей, district/SwipeLeft-логика вещей). Не берём KZ-прокси `egress.py`, пока не доказано, что Admitad недостижим напрямую.

## 10. Открытые вопросы (≤5) и оценка

- Q-BA1: хотлинк фото vs кэш в S3 (roadmap Q5) — senior-backend после первого реального фида.
- Q-BA2: TTL-skip (14 дн.) vs вечный skip для `ProductSwipeLeft` (FR-30) — product-manager.
- Q-BA3: поведение диплинка при сбое у программ с запретом мотивированного трафика (FR-36) — product-manager + legal-advisor.
- Q-BA4: товар без маппинга категории — скрыт целиком или виден без категорийного фильтра (FR-6) — product-manager.
- Q-BA5: цена наружу — целые рубли или копейки (влияет на `ShopProductRead`, FR-27) — product-manager/frontend.

**Оценка (дни, бэкенд+CRM, без мобилки):** модели/миграции — 1.5; `services/admitad.py`+sync-крон — 2; импорт фида (потоковый парсинг, диф, лимиты, health/deep) — 3–4 (самый рискованный участок, зависит от реального размера/полей 5 фидов); API ленты+фильтры+избранное — 2; `/shop/products/{id}/out`+диплинк+аналитика — 1; CRM (список+карточка+новый экран маппинга) — 2–3; тесты — 1.5. Итого ≈ 13–15 дней плюс буфер на сюрпризы первого реального фида.
