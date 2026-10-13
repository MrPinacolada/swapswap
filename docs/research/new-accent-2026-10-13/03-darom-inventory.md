# Инвентаризация Даром по коду (13.10.2026)

Сверка по всему репозиторию перед выпилом линии Даром (решение владельца 13.10, см. README.md).
Только чтение, ничего не менялось. Пути от корня репозитория. **Выпил начинается только после
того, как понятно, что строим** (решение владельца 13.10): этот файл — карта, а не план работ.

Чат и карта **не выпиливаются**: они понадобятся в других местах, их отвязывают от сделок (§Г).
Алгоритм ленты **остаётся**: из него уходит только то, что про Даром.

## А. Что уходит (с путями)

**Лента и вещи**
- Ядро ленты Даром: `backend/app/models/{item,item_features,item_interaction,swipe_left,favorite,lifecycle}.py`
  (lifecycle.py — слушатель before_flush: `Item.activated_at`/`terminal_at`, `Deal.cancelled_at`);
  `backend/app/services/{item_service,feed_deck,feed_ranking,feed_signal_service,item_features,swipe_service,favorite_service,pricing}.py`;
  `backend/app/api/{items,swipes}.py`; кроны `workers/feed_ranking.py` (recompute_feed_scores,
  heal_feed_counters, autohide) и в `workers/feed_signals.py` (flush_signal_aggregates,
  recompute_coec_baseline, purge_item_interactions). **Алгоритм остаётся, вычищается Даром.**
- Мобилка: `screens/feed/FeedScreen.tsx`, `screens/upload/UploadItemScreen.tsx` (роуты Give,
  EditItem, WardrobeGive), `components/feed/*` (SwipeDeck, ветка item в SwipeCard, ClaimStub,
  FeedCard, FeedFilterSheet, GeoPrePrompt), `components/upload/PickupLocationPicker.tsx`,
  `components/category/CategoryPicker.tsx`, `api/{items,swipes,swipeQueue}.ts`, таб Give в
  `navigation/TabNavigator{Floating,Classic}.tsx`, диск в `FloatingTabBar.tsx`.
- Снижение цены D-150: `components/items/LowerPriceSheet.tsx`, `lib/itemPrice.ts`.
- Жалобы на вещи: `POST /items/{id}/report`, `enforce_report_quota`, конфиги `report_*`,
  `workers/moderation.py: process_report_recheck`.
- Детский слой Даром: режим kids ленты (D-58), детская ветка модерации (D-83, флаг
  `moderation_kids_gender`), `TasteLane.KIDS_DAROM`, `golden/` (золотой набор), мобилка
  `lib/kidsSizes.ts`, `store/kidsSizes.ts`.
- Модерация вещей: `services/moderation_service.py`, `workers/moderation.py`, ручки `/moderation/*`,
  CRM `ModerationPage.vue`, `NeuroAuditPage.vue`, `LiveItemsTab.vue`; скрипты
  `backend/scripts/{text_screen_eval,vision_regress}.py`, `backend/app/scripts/{backfill_neuro,close_orphan_items}.py`,
  `scripts/gender_mix.py`.
- Гардероб, связанный с Даром: `WardrobeSourceType.FEED_ITEM`, `POST /wardrobe/items/from-feed`,
  `enforce_wardrobe_feed_quota`, `wardrobe_feed_*`, мобилка `ImportFavoritesSheet.tsx`; метка
  «Отдана» (`wardrobe_service.given_away_item_ids`, `LookStage.tsx`, `SlotReel.tsx`,
  `WardrobeItemSheet.tsx`); `published_item_id`, `item_status`, `close_superseded_publication`
  (D-142); `POST /items` с `wardrobe_item_id`; разбор «Отдать даром»: `components/wardrobe/SortSession.tsx`,
  `/wardrobe/review-deck`, `/items/{id}/review`, `WardrobeReviewDecision`, `wardrobe_review_*`.
- Примерка вещи Даром: ветка `item_id` в `api/tryon.py` (`_item_target`), `TryOnResult.item_id`.

**Сделки и баллы**
- Сделки: `services/deal_service.py`, `workers/deal_timeout.py`, `api/deals.py`, `schemas/deal.py`,
  `models/deal.py`, `services/admin_service.py`, `api/admin.py /deals/*`, CRM `pages/Deals*.vue`,
  `DealDetailPage.vue`; мобилка `components/deals/*`, `screens/deal/DealChatScreen.tsx`,
  `screens/favorites/{SwapsScreen,FavoritesTray}.tsx` (лоток D-147),
  `lib/{deal,dealGroups,swapsTray,claimStub}.ts`, `store/deals.ts`, `api/deals.ts`, `types/deal.ts`.
- Баллы и рейтинг: `services/{points_service,rating_service}.py`, `api/points.py`,
  `models/points_transaction.py`; мобилка `store/points.ts`, `api/points.ts`, `components/points/*`,
  `lib/pointsText.ts`. Инвариант `tests/test_points_service.py` (merge-blocker в CLAUDE.md).
- Промокоды и листовки в баллах: `services/{promo_service,promo_campaign_service}.py`,
  `api/promo.py`, `api/admin_promo*.py`, CRM `PromoCodesPage.vue`, `PromoCampaignsPage.vue`.

**Люди**
- Публичный профиль и «Мои вещи»: `screens/profile/{PublicProfileScreen,BlockedUsersScreen}.tsx`,
  `screens/items/MyItemsScreen.tsx`, `components/items/*`, `lib/myItemGroups.ts`; ручки
  `GET /users/{id}/public`, `/users/{id}/items`.
- Поля пользователя под Даром: `rating`, `rating_penalty`, `deals_done`, `bio` (подсказка «пара слов
  помогут договориться о встрече»), `public_hidden`, `name_cases` (`services/declension.py`, D-48),
  `favorite_hint_seen_at`, `request_hint_seen_at`, `free_disc_tip_seen_at`, `feed_position` с
  `server_default='free'` (`onboarding_service.visible_feed_position`), `OnboardingFacts`.
- Посевные: `services/seed_service.py`, `schemas/seed.py`, `api/deps.py` (`_enforce_seed_token`,
  `_seed_path_allowed`, `check_seed_token_state`, используется и в `api/ws.py`), колонки `is_seed`,
  `seed_disabled_at`, CHECK `ck_users_seed_not_moderator`; переключатель «с посевными» в аналитике;
  мобилка `components/ui/ServiceBadge.tsx`; CRM `SeedAccountsPage.vue`, `SeedSessionPage.vue`,
  `components/Seed{Items,Deals}Tab.vue`, `SeedThumb.vue`, `api/seedSession.ts`.
- Онбординг: `screens/onboarding/OnboardingScreen.tsx` (v1 целиком про Даром), слайды `free` и
  `points` в `lib/onboardingV2.ts` (бонус 20 там зашит руками).
- **Рефералка остаётся на сервере** (решение 13.10, место в мобилке позже): `services/referral_service.py`,
  `api/referrals.py`, лендинг `ReferralInvitePage.vue`; уходит только награда в баллах.

**Вокруг Даром**
- Вывоз: `models/pickup_request.py`, `services/pickup_service.py`, `api/pickup.py`, CRM
  `PickupRequestsPage.vue`, лендинг `PickupLandingPage.vue` (`/zaberem`); выгрузка конверсий в
  Метрику (D-84): `workers/metrika_conversions.py`, `run_pickup_conversion_upload`, `metrika_*`.
- **События остаются** (владелец 13.10): `models/event.py`, `services/event_service.py`,
  `api/events.py`, `workers/events_expiry.py`, CRM `Event*.vue`, мобилка `components/events/*`,
  EventAnnouncementHost в `App.tsx`, пуши и WS `event:*`. Уходит только подача как «офлайн-своп».
- Telegram: посты о сделках в канале (`services/autopost/`: `generate_deal_posts`,
  `eligible_deals_query`, `DEAL_BUTTON`, `deal_yields_to_look`, `AutopostKind.DEAL_DONE`,
  `autopost_posts.deal_id`, крон `autopost_generate_deals`, креатив `backend/assets/autopost/deal-1.*`);
  оповещения операторам `services/ops_notify.py` (`SEED_DEAL_*`, `PICKUP_REQUESTED`, `seed_notify_*`).
  Бот (`tg_bot_service.py`) про сделки не пишет — он остаётся.
- Пуши: `services/push_copy.py` — `deal:*` (11), `item:moderated:*`, `item:watched` (`event:*` остаются);
  мобилка `lib/{pushRouting,pushCopy}.ts`; WS `ws/useRealtime.ts` (`deal:*`, `item:*`; `event:*` остаются).
- Лимиты `core/ratelimit.py`: `rl:request:*`, `swipesig`, `feed_read`, `upload`, `report`,
  `user_report`, `pickup_*`, `promo_*` (`referral_*` — смотреть вместе с рефералкой).
- Диплинк `swap://darom` (`lib/deepLink.ts`, `lib/deepLinkRuntime.ts`); `dev_seed.py` целиком.
- Полноэкранные хосты в `App.tsx`: SignatureMomentHost, ItemSentHost (EventAnnouncementHost остаётся)
  (общий реестр `store/fullScreen.ts`, `lib/momentSession.ts`, `lib/uninvitedGap.ts` остаётся).
- Таблицы: items, deals, favorites, swipe_lefts, points_transactions, item_interactions,
  item_features, pickup_requests, promo_* (events и event_seen остаются; user_blocks/user_reports — см. §В).

**Аналитика и деньги**
- `services/activity.py`: виды `darom_*`, `item_upload`, `deal_*`, `chat` (группа «Даром»).
- `services/analytics.py`: экраны Give, Swaps, MyItems, EditItem, PublicProfile, DealChat,
  EventDetail, WardrobeGive, WardrobeSort, BlockedUsers; клиентские `client:claim_stub`,
  `deck_exhausted`, `kids_mode_toggled`, `undo`; лента `free` в `feed_switch`/`session_end`;
  серверные `deal_*`, `swipe_*`, `item_*`; колонки `AnalyticsEvent.item_id`/`deal_id`;
  `liquidity_cohort_sql`.
- CRM: `/liquidity`, воронки, сводка в `api/admin_analytics.py`; `services/money.py`
  (`cost_per_deal_rub`, `deals_period`); `money_monthly.py` (стоимость модерации по
  `Item.moderation_meta`); лист «Часы» (`models/founder_hours_log.py`, `services/money_tables.py`,
  `components/money/{HoursTab,SummaryTab}.vue`, бейдж в `App.vue`); `AnalyticsEventsPage.vue`,
  `AnalyticsMoneyPage.vue`, `UsersPage.vue` (колонка `deals_done`, метка «Посевной»); главная CRM
  `/` и редирект после входа ведут на `/events`.
- Скрипты: `backend/scripts/{liveness_dump,core_users_dump,traction_dump,funnel_dump,money_crosscheck}.py`.
- AppMetrica `item_uploaded` в UploadItemScreen; `.claude/skills/ads-ru/SKILL.md` и
  `.claude/agents/ads-*.md` (цель «приведённый отдающий», `/zaberem`).

**Снаружи**
- Лендинг: `pages/DaromPage.vue` (и секции HeroSection, MarqueeStrip, StepsSection, PointsSection,
  PickupSection, FaqSection, CtaSection, WardrobeSection, InstallSection), секции главной
  (HomeFeeds, HomeFaq, HomeHow, HomeHero, HomeManifesto, HomeTapes, HomeFooter), `SiteHeader.vue`,
  `lib/homeRelease.ts` (`DAROM_PATH`, SEO.darom), `lib/openTarget.ts` и `OpenAppPage.vue`
  (`?to=darom`), `DeleteAccountPage.vue`, `PricingPage.vue`, `public/sitemap.xml`, `nginx.conf`,
  `vercel.json`, `index.html`.
- Сторы: `marketing/stores/2026-09-29-shop/final.md`, `docs/appstore-listing.md` (Review Notes про
  Даром и UGC, скриншоты), `marketing/store/`, `marketing/play/screens/`, `marketing/keywords/*.txt`.
- Маркетинг: swap-event-deck/, events/, token/, booklet/, booklet-v2/, print/, insta/, vk/
  (givers-*, ads-zero-*), direct/ (givers-*), partners/2026-09-08-giver-rewards/, скрипты постов и
  листовок, планы ads/2026-09-07-plan, ads/2026-09-09-givers-launch.
- Юр-тексты `backend/app/legal/`: tos.md §2.2–7, recsys.md §2.1, oferta.md п. 2.6, pd-consent.md
  (фото вещей, точка передачи, переписка), community-rules.md, privacy.md. Правка поднимает
  `consent_version` — ConsentGate покажется всем заново. Юр-тексты правит владелец (его риск).
- Нативное (только новой сборкой): `mobile/app.json` — `locationWhenInUsePermission` («покажет
  вещи в твоём городе»), `photosPermission` («снимки вещи для публикации»).
- Документы: CLAUDE.md, SWAP_project_spec.md, positioning.md, traction.md (ликвидность),
  DESIGN.md (зелёный = «отдаю»), PRODUCT.md, README.md, DEV-WALKTHROUGH.md, SPRINTS.md,
  `docs/architecture/` (deal-flow, claim-prompt-spec, doors-card-spec, feed-algorithm,
  feed-deck-spec, feed-signals, kids-layer-spec, moderation*, referral-spec,
  wardrobe-home-variants §5), `docs/ux/sprint-{2,3,6}*`, `docs/operations/feed-v2-rollout.md`,
  `docs/research/` (pickup, kids-deck, favorites, feed-switcher).

## В. Общее с тем, что остаётся (не сломать)

1. **Вкус ленты Shop учится на данных Даром.** `services/feed_profile.py`: линия ADULT общая,
   `events_stmt` объединяет item_interactions, deals, FEED_ITEM и shop_interactions;
   `workers/feed_signals.py`: COEC-кривая считается только по item_interactions, читает её Shop;
   `services/feed_log.py` общий; `services/shop_profile.py` берёт размер из `items.size`.
2. **Экраны Shop собраны из компонентов ленты Даром.** `components/shop/ShopSwipeCard.tsx` —
   обёртка над `feed/SwipeCard`; ShopFeedScreen берёт FeedStage, FeedSkeleton, FeedSwitcher,
   KidsLayerSheet, TryOnSheet; ShopGridCard — константы FeedCard; ShopProductScreen — PhotoDashes,
   TryOnSheet; ShopSwipeDeck — `lib/feedSignals`, `lib/deckTail`; CardChrome у избранного и
   TgNudgeCard. FeedScreen — запасной вариант при выключенном Shop. Тесты-замки:
   `screens/shop/__tests__/shopFeedLock.test.ts`, `store/__tests__/qaShopFeedOff.test.ts`,
   `components/shop/__tests__/qaShopFeedOffSource.test.ts`.
3. **`services/moderation.py` — общая библиотека:** vision_detect.py (автоопределение гардероба),
   shop_frames, shop_features, shop_attr_lexicon, shop_color_map, `fashion/vocab.py`,
   `autopost/stylist.py`, wardrobe_service; `ops_service.py` (`CANARY_MODEL`, `anthropic_base` для
   `/health/deep`); `neuro_api_key`/`neuro_endpoint` общие; `job_timeout` обоих ARQ-воркеров считается
   из `moderation_service.MAX_VISION_CALLS_PER_PASS`; крон `sweep_stuck_pending` внутри зовёт
   `sweep_stuck_wardrobe_bg`.
4. **Category нужна Shop и шкафу:** FK `ShopProduct.category_key`, `ShopCategoryMap.category_key`;
   `category_service` в коннекторах, shop_search, admin_shop_service, vision_detect; `GET /categories`
   читает ShopFeedScreen. Уходят только `base_price_points` и детские KIDS_TOYS/KIDS_BOOKS. PG-enum
   `item_size` общий с `shop_skus.size`.
5. **Избранное:** `/favorites/all`, `/unseen`, `/seen` — это Shop; полка «Мимо» (`lib/missedTiles.ts`)
   смешивает вещи Даром и товары.
6. **Баны:** `ActiveUser` стоит на ручках Shop, гардероба, billing, tryon, vision; `api/ws.py`
   закрывает сокет забаненному.
7. **Город:** пишется через `district` (`PATCH /users/me` синхронизирует `city`); читают shop_profile,
   погода образа дня, тихие часы пушей, shop_saved_push, autopost; `GeoPicker` в `components/feed`
   берут ProfileScreen и UploadItemScreen; GPS (`expo-location`) — в FeedScreen и GeoPrePrompt.
8. **Стартовый бонус = признак новой регистрации:** `auth_service.get_or_create_user` →
   `is_new_user = grant_signup_bonus(...).applied`; от него `acquisition_service.match_registration`,
   прибытие по диплинку (`deepLinkRuntime`), AppMetrica `registration_completed`;
   `points_service.atomic` — транзакционный хелпер auth_service и chat_service.
9. **Удаление аккаунта** (`services/account_service.py`): 409 при живой сделке, закрытие вещей
   (`retire_items_stmt`), снятие точки (`unpin_geo_stmt`), удаление FEED_ITEM в чужих шкафах,
   `autopost.on_account_deleted`.
10. **Ретеншн и обещания политики:** `purge_item_photos`, `purge_precise_geo`, `cleanup_swipe_lefts`,
    `purge_pickup_requests`, `purge_referral_claims`, чистка item_interactions/favorites удалённых.
    Не выключать раньше, чем уйдут данные.
11. **Пуш-каналы Android** (`lib/pushChannels.ts`, `services/push.py`): набор deal/chat/items/billing
    после первой сборки не меняется; `deal` — канал по умолчанию, `feedback:replied` едет в `chat`.
12. **CASCADE:** `deals.item_id` и `chat_messages.deal_id` — физическое удаление сделок унесёт
    переписку, фото в S3 останутся сиротами.
13. **Пуши и бот живут в ленте Даром:** PushBanner только в FeedScreen; праймер `first_item`/
    `first_request`/`second_chance` в UploadItemScreen, FeedScreen, FavoritesTray, SwapsScreen,
    FavoritesScreenClassic; `TgNudgeCard` только в SwipeDeck — а на iOS бот единственный путь к
    оплате примерок.
14. **Тесты и CI:** `.github/workflows/ci.yml` гоняет pytest и jest целиком; `conftest.py` —
    заглушка нейро и фикстуры; общие тесты с Даром: test_auth_signup, test_retention,
    test_analytics_v2, test_admin_users, test_public_profile, test_wardrobe_{publish,review},
    test_tryon, test_autopost, test_money_monthly.
15. **Сторы и UGC:** листинг заявляет жалобу, блокировку и модерацию (Apple 1.2) и 13+ «из-за чата».
    Чат остаётся — жалобы и блокировка нужны дальше.

## Г. Чат и карта: что отвязать от сделок

**Чат.** `chat_messages.deal_id` NOT NULL, FK на deals с CASCADE, индекс `ix_chat_deal_id`;
системное `SEED_AGREED_TEXT`; прочтения в `Deal.giver_read_up_to`/`receiver_read_up_to`
(D-110/D-174). `services/chat_service.py`: писать и читать только giver/receiver, только в AGREED,
GIVER_CONFIRMED, DISPUTED, транзакции через `points_service.atomic`. API в `api/deals.py`:
`/deals/{id}/chat`, `/chat/photo`, `/chat/read`, пуш и WS `deal:message`, `deal:read`, лимиты
`rl:chat-photo:deal:{id}`. Жалобы: `UserReport.source_message_id`/`source_deal_id`,
`blocked_message_ids`, доступ модератора к фото только при споре/жалобе, `DELETE
/admin/chat-messages/{id}/photo`. Ретеншн `_chat_purge_predicate` на статусах сделки,
`purge_chat_photos`, `purge_chats`, `purge_orphan_chat_photos`. Мобилка: роут `DealChat: { deal }`,
`ChatMessage` в `types/deal.ts`, `api/chat.ts` по путям `/deals/...`, `components/deals/Chat*`,
`store/chat.ts`, `lib/{chatPhotoState,pickChatPhoto}.ts`; список чатов = список сделок. Тексты:
tos.md §5.7, community-rules §4.9, privacy/pd-consent (90 дней после сделки).

**Карта.** На сервере точка висит на вещи: `Item.lat`/`lon`/`geo_pinned`, `PATCH /items/{id}/geo`
(D-91), `approx_*`, `has_precise_location`, `geo.obfuscate_point(item_geo_secret, owner_id, …)`
(прод-проверка `item_geo_secret`), `distance_bucket`, `feed_districts`, круг в `api/favorites.py`.
Со сделкой: `GET /items/{id}` отдаёт чужую не-ACTIVE вещь стороне сделки (B-87), так
`DealItemSheet.tsx` рисует карту в чате. Жизненный цикл: `purge_precise_geo`, `unpin_geo_stmt`,
обнуление точек при отзыве геосогласия. Мобилка: `lib/maps.ts` (`MAPS_ENABLED`), `initYandexMaps()`
в `App.tsx`, `components/favorites/PickupZoneMap.tsx`, `PickupLocationPicker.tsx`,
`lib/cityCenters.ts`. Нативное: `react-native-yamap-plus ^6.9.1`, плагин в `app.json`,
`patches/react-native-yamap-plus+6.9.1.patch`, `EXPO_PUBLIC_YANDEX_MAPKIT_KEY`. Город по координате
считает сервер (`services/geo.py: resolve_city`), `/geo/cities` и `CITY_CENTERS` общие. Тесты
`test_items_geo_pin.py`, `test_users_geo.py`.
