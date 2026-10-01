# SWAP — исчерпывающее описание проекта (ground-truth spec)

> **Назначение.** Описание **реально реализованного** проекта SWAP по состоянию на 2026-09-30 —
> источник правды для ресёрча, гейтов и анализа. Пересобрано из кода и целиком заменяет сборку
> 2026-07-20. Как продукт подаётся наружу — [docs/positioning.md](docs/positioning.md) (Shop-first
> с 2026-09-28).
>
> **Как этим пользоваться (важно для AI-ассистентов).** Каждое утверждение сверено с исходным кодом
> четырёх кодбейсов (`backend/`, `mobile/`, `frontend-landing/`, `frontend-admin/`), в скобках —
> файлы-источники. **Если представление о проекте расходится с документом — верен документ**, а
> представление, скорее всего, галлюцинация. Не додумывайте фич, ручек, полей и механик, которых
> здесь нет. Числа, пороги и лимиты — дефолты из кода и `backend/app/core/config.py`; прод-значения
> флагов в коде не видны и указаны только там, где записаны с датой и источником. Если код разошёлся
> с документом — прав код, а раздел надо пересобрать.
>
> **Метод сборки.** 2026-09-29…30: 20 тематических разделов, каждый написан агентом по реальным
> файлам и затем **независимо перепроверен** вторым агентом против тех же исходников (около 290
> исправлений на перепроверке). Модель данных дополнительно сверена скриптом с `Base.metadata`,
> справочник API — с роутерами `main.py`.
>
> **Ключевые реалии одной строкой** (детали — в разделах): три ленты — SWAP Shop (одежда магазинов
> через Admitad, покупка на сайте магазина, заказа внутри нет), SWAP Kids, SWAP Даром; Даром —
> передача даром (ст. 572 ГК) за баллы активности, баллы не деньги; свайп вправо — избранное без
> списания; заявку создаёт получатель, отдающий принимает, и только тогда ставится HOLD; передача
> подтверждается в два шага; модерация — Claude vision плюс текст-скрин; гардероб, образы, образ
> дня; примерка — fashn.ai, платно пакетами через ЮKassa, на iOS кассы нет; лента Даром —
> персональная колода, Shop — скор по вкусу; 31 город; Google Play и App Store; прод — Coolify на
> Timeweb. Цифры трекшна — [docs/traction.md](docs/traction.md).

## Оглавление

- [1. Концепция, позиционирование, аудитория, гео, дистрибуция](#1-концепция-позиционирование-аудитория-гео-дистрибуция)
- [2. Технологический стек и инфраструктура](#2-технологический-стек-и-инфраструктура)
- [3. SWAP Shop: магазины, снятие фида, каталог, переход в магазин](#3-swap-shop-магазины-снятие-фида-каталог-переход-в-магазин)
- [4. Ленты и ранжирование](#4-ленты-и-ранжирование)
- [5. Экономика баллов активности](#5-экономика-баллов-активности)
- [6. Механика Даром: свайп → избранное → заявка → сделка → подтверждение → спор → рейтинг](#6-механика-даром-свайп--избранное--заявка--сделка--подтверждение--спор--рейтинг)
- [7. Нейромодерация вещей по фото](#7-нейромодерация-вещей-по-фото)
- [8. Гардероб, образы, образ дня](#8-гардероб-образы-образ-дня)
- [9. Примерка и платные функции](#9-примерка-и-платные-функции)
- [10. Безопасность и доверие: блокировки, жалобы, согласия, удаление аккаунта](#10-безопасность-и-доверие-блокировки-жалобы-согласия-удаление-аккаунта)
- [11. Офлайн-события (анонсы свопов)](#11-офлайн-события-анонсы-свопов)
- [12. Уведомления: WebSocket, пуши, Telegram-бот](#12-уведомления-websocket-пуши-telegram-бот)
- [13. Полная модель данных](#13-полная-модель-данных)
- [14. Мобильное приложение: навигация, экраны, компоненты, состояние](#14-мобильное-приложение-навигация-экраны-компоненты-состояние)
- [15. Админ-CRM](#15-админ-crm)
- [16. Лендинг, раздача, foreign-edge](#16-лендинг-раздача-foreign-edge)
- [17. Полный справочник API](#17-полный-справочник-api)
- [18. Аутентификация и онбординг](#18-аутентификация-и-онбординг)
- [19. Аналитика и метрики](#19-аналитика-и-метрики)
- [20. Процесс, roadmap, решения, пороги](#20-процесс-roadmap-решения-пороги)

---

## 1. Концепция, позиционирование, аудитория, гео, дистрибуция

> Собрано по коду на 2026-09-29. Подача наружу: `docs/positioning.md` (действует с 2026-09-28). Прод-значения переменных окружения из репозитория не видны: где раздел говорит о проде, указан датированный документ-источник. Остальное — код и дефолты `backend/app/core/config.py`.

### 1.1. Что за продукт

SWAP — мобильное приложение для выбора одежды свайпом (`docs/positioning.md` §1). В продукте три ленты, и в подаче они всегда идут в этом порядке:

| Лента | Позиция в коде | Что в ней | Подробно |
| --- | --- | --- | --- |
| **SWAP Shop** | `main` | одежда из магазинов через партнёрскую сеть Admitad; «В магазин» открывает сайт магазина | §3 |
| **SWAP Kids** | `kids` | детское из магазинов: те же ручки `/shop/*`, ветка каталога `kids` | §3 |
| **SWAP Даром** | `free` | вещи, которые люди отдают бесплатно, экономика баллов активности | §5, §6 |

Позиция ленты задана типом `FeedPosition = 'main' \| 'kids' \| 'free'` в `mobile/src/lib/shopFeed.ts`, на бэке хранится в `users.feed_position` (дефолт `free`, `backend/app/models/user.py`).

**Shop-first с 2026-09-28.** Владелец: «мы теперь более ориентированы на shop нежели на отдай-забери» (`docs/positioning.md`, шапка). Первым планом подаётся Shop, Даром и баллы идут вторым («а ещё тут отдают бесплатно»). Архитектура, экономика баллов и правила Даром при этом не менялись, поменялся только порядок подачи (`docs/positioning.md` §5). Главная лендинга Shop-first (`NEW_HOME_RELEASE = true`, `frontend-landing/src/lib/homeRelease.ts`), прежний лендинг «Отдай, что не носишь» переехал на `/darom`.

**Как Shop включается в коде.** Замков два:

1. **Мобилка:** константа `SHOP_FEED_RELEASE = true` (`mobile/src/lib/shopFeed.ts`; по комментарию поднята 2026-09-28 по команде владельца и едет по OTA). С ней новая установка стартует на позиции `main`, без неё на `free` (`defaultFeedPosition`). В шторке выбора ленты три строки: SWAP Shop · SWAP Kids · SWAP Даром.
2. **Бэк:** `SHOP_FEED_ENABLED` (дефолт `false`, `backend/app/core/config.py`). Пока он выключен, весь `/shop/*` отвечает 404 `not_found`, ночное снятие фидов не работает, онбординг v2 никому не показывается (`onboarding_service.required`), а `GET /users/me` отдаёт позицию `free` при любом сохранённом значении (`onboarding_service.visible_feed_position`). Клиент с поднятой константой на таком бэке работает как приложение без Shop (`isShopFeedOffError` в `mobile/src/lib/shopFeed.ts`, `mobile/src/store/shopAvailability.ts`).

Датированной записи о включении `SHOP_FEED_ENABLED` на проде нет. Последняя запись — 24.09: «держать `false` до OTA» (`docs/architecture/shop.md` §9).

**Навигация.** На магазинных лентах в таб-баре нет диска «Отдать»: вход в отдачу есть только на позиции `free` (D-149 п. 2, D-0.2; `barLayout` в `mobile/src/lib/shopFeed.ts`). Исключение — вкладка «Гардероб»: там диск возвращается, но добавляет вещь в шкаф, а не отдаёт её (владелец 22.09, комментарий к `barLayout`). Инвариант D-92 («отдать в один тап с любого места») для магазинных лент снят.

### 1.2. SWAP Shop в двух абзацах

Путь А (D-0.1, D-149, `docs/research/shop-transition-2026-09-18/00-roadmap.md`) устроен так: лента → экран товара → «В магазин» → сайт магазина во внешнем браузере по партнёрской ссылке из фида, к которой дописывается `subid` (хэш сессии, не `user_id`). Шторки подтверждения нет (D-0.22). Корзины, оплаты, заказа и самовывоза внутри приложения нет, баллов за покупки нет. Цена показывается финальная, из фида магазина, SWAP к ней ничего не добавляет (`docs/architecture/shop.md` TL;DR, §8; `docs/positioning.md` §2). Свайп вправо сохраняет товар (без баллов, D-0.21), свайп влево скрывает его на `shop_skip_days` = 7 дней (D-0.9). Товар можно до покупки положить в гардероб и примерить (D-0.47; §8, §9). Рекламная пометка «Реклама · <рекламодатель> · erid» стоит только на экране товара (D-0.31).

Сеть в коде одна, Admitad, и 9 коннекторов, по одному на магазин (`backend/app/shop/registry.py`): Finn Flare, O'STIN, LOVE REPUBLIC, Спортмастер, The Cultt, SELA, ЭКОНИКА, Gate31, befree. GdeSlon и Zarina удалены из кода (D-167). В магазинных лентах только женское и детское: мужскую ветку фида отбрасывает коннектор (D-0.19, D-0.37). Лента `main` читает ветку `women`, `kids` читает `kids` (`_BRANCH` в `backend/app/services/shop_service.py`). Устройство целиком описано в §3.

### 1.3. SWAP Даром в двух абзацах

Свайп вправо создаёт `Favorite`, то есть закладку без холда и без баллов (D-18). «Хочу забрать» создаёт `Deal(REQUESTED)` и переводит вещь в `PENDING_ACCEPTANCE`: вещь уходит из ленты, живая заявка на вещь одна (частичный уникальный индекс `uq_deal_live_item`, `backend/app/models/deal.py`). Холда на этом шаге нет, но цена резервируется гардом `баланс − Σ живых REQUESTED ≥ цена` (D-97). Заявку можно отправить прямо из ленты «корешком» после свайпа вправо (D-133). Отдающая решает сама (accept-gate). «Принять» ставит `HOLD`, сделка переходит в `AGREED`, вещь в `RESERVED`, открывается чат. Отказ или истечение окна `deal_request_timeout_hours` = 6 возвращают вещь в ленту.

Передача подтверждается в два шага кнопками: «Я отдала» (`GIVER_CONFIRMED`), затем «Я забрала» (`COMPLETED`, отдающей начисляется `CREDIT`). Если получатель не нажал, через `deal_giver_confirmed_timeout_hours` = 72 сделка закрывается в пользу отдающей. Авто-отмены `AGREED` по времени больше нет (D-141). Есть спор `DISPUTED` (D-21). Цена вещи = `round(base_price_points × condition_factor)` (D-02), отдающая может только снизить её числом (D-150). Стартовый бонус `signup_bonus_points` = 20 (D-01, амендмент 2026-07-30). Передача — самовывоз из рук в руки в своём городе. Подробности в §5 и §6.

### 1.4. Что ещё есть в продукте (указатели)

| Что | Коротко | Раздел |
| --- | --- | --- |
| Гардероб, образы, образ дня | личный шкаф с вырезкой фона, сборка образов, ежедневный образ по погоде; сервер за `WARDROBE_ENABLED` (дефолт `false`), мобильные профили сборки задают `EXPO_PUBLIC_WARDROBE_ENABLED=1` (`mobile/eas.json`) | §8 |
| Примерка и платные функции | виртуальная примерка через fashn.ai, пакеты через ЮKassa (`BILLING_ENABLED`, дефолт `false`), на iOS касса вырезана из бандла | §9 |
| Офлайн-события | анонсы свопов по городу из CRM (D-49) | §11 |
| Рефералка | привязка по HMAC номера (D-132); `referral_reward_points` = 0, то есть связи копятся, а баллы не начисляются. Пустой `referral_phone_hmac_key` (дефолт) выключает приём заявок целиком | §5, §18 |
| Промокоды на баллы | одноразовые (D-151) и кампании для листовок (D-166), за `PROMO_ENABLED` (дефолт `false`) | §5 |
| Выездной сбор вещей | публичная заявка «приедем и заберём» (D-78), посадочная `/zaberem` (Казань, `frontend-landing/src/router.ts`) | §16 |
| Посевные аккаунты | служебные аккаунты, которыми оператор публикует вещи из CRM (D-86) | §15 |
| Обратная связь | «Написать нам» (D-72), лимит `feedback_max_per_day` = 10 | §15 |

### 1.5. Правовая модель и статус баллов

- **Даром — дарение между физлицами** (ст. 572 ГК РФ). Оператор выступает информационным посредником (`backend/app/legal/tos.md` §2.1, §3.1; D-14).
- **Баллы активности** не являются ни вознаграждением, ни денежным эквивалентом. Они действуют только внутри платформы, не передаются, не выводятся и не покупаются за деньги (`tos.md` §3.3, §4.1–4.6). В интерфейсе пишется «баллы активности», слова «кошелёк», «счёт», «деньги», «монеты», «токены» не используются (`tos.md` §4.8; D-14).
- **Shop:** SWAP не продавец, магазин платит сети за переход (D-0.22, `docs/research/shop-transition-2026-09-18/03-legal-gate.md`). Раздела ToS «Партнёрские предложения магазинов» пока нет, `tos.md` по-прежнему пишет «специализируется на безвозмездной передаче одежды»; правка за владельцем (`docs/positioning.md` §6).
- **Юр-документы:** шесть файлов в `backend/app/legal/` (`tos`, `privacy`, `community-rules`, `pd-consent`, `oferta`, `recsys`; `legal_service.KNOWN_SLUGS`). Отдаются через `GET /legal/documents` и `/legal/documents/{slug}`, на лендинге по адресам `/legal/:slug`. Подробнее в §10.
- **Возраст:** только 18+. При согласии обязательна галка «Мне исполнилось 18 лет» (`mobile/src/screens/consent/ConsentScreen.tsx`), без неё сервер отвечает 422 `age_required` (`backend/app/api/users.py`, `_validate_consent`). Подробнее в §18.

### 1.6. Аудитория

- **Цель позиционирования** — преимущественно женская аудитория, которая выбирает одежду и разбирает гардероб (`CLAUDE.md`, шапка; `docs/positioning.md`). Продуктовые рамки в коде: в Shop только женское и детское (D-0.19, D-0.37). В Даром нейромодерация отклоняет мужские вещи (`moderation_menswear_enabled` = `true`, порог `moderation_menswear_threshold` = 0.85; D-104). Детская одежда для мальчиков разрешена (`scripts/gender_mix.py`, шапка; D-0.37 для Kids).
- **SWAP Kids** рассчитан на взрослых, которые выбирают и отдают детские вещи. Детские признаки ленты описывают вещи, а не ребёнка: «признаки вещей, с которыми взаимодействует взрослый пользователь (приложение 18+)», владелец 25.09 (комментарий к `feed_kids_profile`, `backend/app/core/config.py`).
- **В данных пола и возраста нет.** Колонок пола и даты рождения у `User` нет (`backend/app/models/user.py`). pytrovich определяет род имени только для того, чтобы склонить имя, и сам род не сохраняет (`backend/app/services/declension.py`, D-48). О возрасте известен только факт галки 18+.

### 1.7. Гео

| Параметр | По коду | Источник |
| --- | --- | --- |
| Поддерживаемые города | **31**: топ-30 городов РФ по населению и Сочи (добавлен владельцем 2026-09-15) | `backend/app/services/geo.py` `CITY_CENTERS` / `SUPPORTED_CITIES`; зеркало `mobile/src/lib/cityCenters.ts` |
| GPS → город | ближайший центр в радиусе `_CITY_MATCH_KM` = 120 км, расстояние по равнопрямоугольной формуле, без внешнего геокодера; найденный город пишется и в `users.city`, и в `users.district`; дальше 120 км от всех центров город не меняется, и клиент показывает ручной выбор | `geo.resolve_city`; `PATCH /users/me` (`backend/app/api/users.py`) |
| Ручной выбор | `GET /geo/cities` → список из 31 города; `PATCH /users/me {district}` проверяется по списку (422 `invalid_city`). Для него согласие на геолокацию не нужно, для точных `lat/lon` нужно (422 `geo_consent_required`) | `backend/app/api/geo.py`, `backend/app/api/users.py` |
| Лента Даром | по городу: `WHERE district IN feed_districts(user.district)` = `[город]`; без города лента пустая | `backend/app/api/items.py`, `geo.feed_districts` |
| Районы | кольца соседних районов `_ADJACENCY` существуют как целевая форма D-03, но не используются (три московских района-образца; комментарий «DORMANT at alpha») | `geo.py` |
| Точка передачи | метку можно поставить только в своём городе (422 `geo_pin_out_of_city`). Другие видят круг радиусом 400 м, центр которого сдвинут на 140–260 м; сдвиг — HMAC по `item_geo_secret` от `owner_id`, один на все вещи владелицы | `items.py`; `geo.obfuscate_point` |
| Shop | лента не фильтруется по городу. Город — слагаемое ранжирования `shop_w_city` = 5: у магазина задан список городов, а города пользователя в нём нет → −5; магазин без данных по городам не штрафуется. Город спрашивают на онбординге для всех лент (D-0.28, `onboarding_needs_city`) | `backend/app/services/shop_profile.py`; `onboarding_service.py` |
| Офлайн-события | анонс видят пользователи своего города | §11 |

Маркетинговая география — не код: главная лендинга перечисляет «Москва · Санкт-Петербург · Казань» (`frontend-landing/src/components/home/HomeCities.vue`). Кампании Даром остаются в Казани, потому что «там живёт ликвидность», кампании Shop к Казани не привязаны (`docs/positioning.md` §4). SEO-описание страницы Даром говорит «Больше всего вещей в Казани» (`homeRelease.ts`). Тихие часы пушей считаются через `zoneinfo`, но карта `_CITY_TZ` знает только Москву, Санкт-Петербург и Казань; остальные 28 городов (включая Новосибирск, Иркутск, Владивосток) идут по `Europe/Moscow` (`backend/app/services/push_service.py`, `local_now`; комментарий «все три города UTC+3» в `config.py` отстал от списка городов).

### 1.8. Метрики

- **Даром:** % вещей, нашедших хозяина за 72 часа (ликвидность; `CLAUDE.md`). В CRM это `GET /admin/analytics/liquidity` и `liquidity_cohort_sql` (`backend/app/api/admin_analytics.py`, `backend/app/services/analytics.py`). С 2026-09-28 это метрика линии Даром, а не всего продукта (`docs/positioning.md` §5).
- **Shop:** доля уходов в магазин от просмотров товара, событие `shop_out` (D-0.47). Витрины под эту метрику в CRM нет (`docs/positioning.md` §4–5).
- **Реклама:** цель в кабинетах — `download_click` на лендинге (Метрика и VK-пиксель, `frontend-landing/src/lib/analytics.ts`). С 0.1.4 для кампаний на установку есть AppMetrica (D-165). Подробнее в §19.
- Трекшн: `docs/traction.md`.

### 1.9. Дистрибуция

| Канал | Состояние | Источник |
| --- | --- | --- |
| **Google Play** | опубликовано, id `ru.swap.app`. D-129 от 31.08: «раз мы уже в Google Play»; D-148 (разбор логов на 2026-09-17) называет магазинную сборку 0.1.1, собранную 31.08. Сборка 0.1.2 в Play не отправлялась. 0.1.3 (versionCode 8) на ревью с 24.09. 0.1.4 (versionCode 9) собрана 29.09 и пойдёт сначала во внутреннее тестирование. Выход 0.1.3 в стор не записан | `docs/DECISIONS.md` D-129, D-148; `docs/operations/releasing.md`; `docs/operations/build-0.1.2.md` |
| **App Store / TestFlight** | ссылка по умолчанию `apps.apple.com/app/id6793574252` (`backend/app/api/app_version.py`). D-148 (разбор логов на 2026-09-17) называет магазинную сборку 0.1.1 в App Store, собранную с коммита `420f66e` от 31.08; дата выхода в стор не записана. 0.1.2 только в TestFlight. 0.1.3 (build 30) на ревью с 24.09. 0.1.4 (build 31) отправлена в TestFlight 29.09. Аккаунт разработчика индивидуальный и чужой (Team ID `4SD7ASZ9R8`, комментарий к `push_apns_key_p8` в `config.py`). Для App Review есть демо-вход `demo_login_phone`/`demo_login_code`: пусто = выключено, код фиксированный, звонок не отправляется | `releasing.md`; `config.py` |
| **APK** | запасной путь. Файл `frontend-landing/public/swap.apk` лежит в git (последняя правка 2026-07-29, по `build-0.1.2.md` это 0.1.0). Лендинг показывает APK, только если на сборке задана `VITE_APK_URL`: при заданной `VITE_GOOGLE_PLAY_URL` строкой «Android без Google Play - скачай APK напрямую», без неё главной кнопкой «Скачать для Android» (`frontend-landing/src/components/home/HomeCta.vue`). Ключ подписи APK и Play один и тот же, и по тому же комментарию «APK с лендинга убран» (`config.py`, 2026-08-31). Прод-значения `VITE_*` из репозитория не видны | лендинг; `config.py` |
| **RuStore** | не опубликовано (D-129). При пустой `VITE_RUSTORE_URL` бейджа RuStore нет (`frontend-landing/src/lib/stores.ts`); прод-значение из репозитория не видно. Из скоупа пушей RuStore исключён (D-129: «не факт что мы будем туда публиковаться»). `mobile/plugins/withRustorePush.js` — мёртвый артефакт, подключать его нельзя (`mobile/app.json` `_otaNotes.pushPlugin`) | D-129 |

Тексты карточек в сторах переписаны 2026-09-29 под Shop (`marketing/stores/2026-09-29-shop/final.md`), в сторы их вносит владелец (`docs/positioning.md` §6). Посадочная `/get` по userAgent отправляет iOS в App Store, Android на `#download` (`frontend-landing/src/router.ts`).

**Сборки** (`mobile/eas.json`, `mobile/app.json`):

| Профиль | Что собирает | Канал OTA | Креды | Примечание |
| --- | --- | --- | --- | --- |
| `production` | Android AAB для Play | `play` | local | `autoIncrement: true` |
| `production-ios` | iOS, `distribution: store` (TestFlight → App Store) | `production` | remote | `autoIncrement: true`; `eas submit` с ASC API-ключом |
| `local` | Android APK (`extends: preview`) | `production` (переопределён) | local | без `autoIncrement`, поэтому Play собирают первым (`releasing.md`) |
| `preview` | APK, `distribution: internal` | `preview` | — | — |

Во всех четырёх профилях заданы `EXPO_PUBLIC_API_URL=https://api.swapswap.ru`, `EXPO_PUBLIC_MEDIA_ORIGIN=https://uploads.swapswap.ru`, ключи MapKit и AppMetrica и `EXPO_PUBLIC_WARDROBE_ENABLED=1`. Версия приложения: `version` = **0.1.4** в `mobile/app.json`, `appVersionSource: remote`. Android собирается локально (`eas build --local`, JDK 17), iOS в облаке EAS (`releasing.md`, «Команды»).

**OTA.** Обновления идут через EAS Update CDN (`updates.url` = `https://u.expo.dev/<projectId>`). Свой RF-хостинг OTA (`expo-open-ota`, D-16) не сделан и в текущих сборках не планируется (`app.json` `_otaNotes.url`). Настройки:

- `runtimeVersion.policy = appVersion`: обновление применяется только к установкам той же версии. Бамп версии означает новую линию и новую нативную сборку;
- `fallbackToCacheTimeout: 3000` (с 0.1.2, D-148): на холодном старте приложение до 3 с ждёт скачивания, затем стартует; `checkAutomatically: ON_LOAD`;
- при возвращении из фона обновление применяется само, если человек отсутствовал не меньше `OTA_MIN_AWAY_MS` = 60 с и с прошлой перезагрузки прошло не меньше `OTA_MIN_INTERVAL_MS` = 6 ч. Проверка на сервере не чаще `OTA_CHECK_INTERVAL_MS` = 30 мин (`mobile/src/lib/otaReload.ts`, `components/update/OtaReloadHost.tsx`). Пока идёт примерка, набран текст в чате, заполнена форма отдачи или летит аплоад, применение блокируется (`releasing.md`);
- публикация одна: `eas update --branch production`. Каналы `production` и `play` смотрят в одну ветку `production` (`releasing.md`; привязка канала к ветке хранится в EAS, а не в репозитории).

**Живые линии на 2026-09-29:** `0.1.4`, `0.1.3`, `0.1.2`, `0.1.1`, `0.1.0` (`releasing.md`). Одна публикация закрывает одну линию, поэтому цикл публикует боевую 0.1.4, а затем 0.1.3, 0.1.1 и 0.1.0, временно подменяя `version` в `app.json`. **Линия 0.1.2 OTA не получает никогда:** в ней вшит сертификат подписи, а подпись требует тарифа EAS Enterprise, которого у аккаунта нет. Людей с 0.1.2 выводит только стор (`releasing.md`, 2026-09-24). В `app.json` 0.1.4 блока подписи нет. Комментарий `extra._otaNotes.codeSigning` («подпись ВКЛЮЧЕНА») устарел и настройкой не является (`build-0.1.2.md`, «Что сейчас иначе» п. 4). Нативный модуль, которого нет в старых линиях, грузится только через проверку наличия, например AppMetrica через `TurboModuleRegistry.get` (`mobile/src/lib/appMetrica.ts`).

**Плашка «Вышла новая версия».** `GET /app/version?platform=android|ios` отдаёт `APP_UPDATE_ANDROID_VERSION` / `APP_UPDATE_IOS_VERSION` и ссылку на стор (пустая версия означает, что плашки нет; пустая ссылка — ссылка по умолчанию из `backend/app/api/app_version.py`). Legacy `ANDROID_APK_VERSION` / `ANDROID_APK_URL` читаются как запасной источник для Android, старая ручка `GET /app/android-version` жива. Клиент сравнивает с `Updates.runtimeVersion` (`mobile/src/lib/appUpdate.ts`). Какие версии выставлены на проде, из репозитория не видно.

### 1.10. Состав продукта

Четыре независимых кодбейса без общего пакета: `backend/` (FastAPI), `mobile/` (React Native + Expo), `frontend-landing/` (Vue 3, лендинг и юр-страницы), `frontend-admin/` (Vue 3, внутренняя CRM). Общаются только по HTTP и WebSocket. Стек, версии и инфраструктура описаны в §2.

### 1.11. Явное закрытие частых галлюцинаций

| Неверно | Как на самом деле |
| --- | --- |
| «SWAP — только приложение для отдачи вещей даром» | С 2026-09-28 подача Shop-first: Shop → Kids → Даром (`docs/positioning.md`). Даром работает, но идёт вторым планом |
| «В Shop можно оформить заказ, оплатить, забрать в магазине» | Только уход на сайт магазина по партнёрской ссылке. Корзины, оплаты, заказа и самовывоза нет (D-0.1). «Корзина» в избранном — макет за `SHOP_PREVIEW = false` (`docs/architecture/shop.md` §1) |
| «Баллы можно потратить в Shop» / «кэшбэк баллами за покупку» | Баллы действуют только в Даром, за покупки не начисляются (`docs/positioning.md` §2–3) |
| «Фильтр Shop "Со скидкой"», «скидка в ранжировании» | Удалены по D-157 (`docs/positioning.md` §2: «"Со скидкой" снят»). Показывается только финальная цена (D-0.25) |
| «Kids — детский режим ленты Даром» | При живом Shop SWAP Kids — магазинная лента (`kids`). Детское от людей стало фильтром в ленте Даром (`docs/architecture/kids-layer-spec.md`, «Что сейчас иначе»; `mobile/src/screens/feed/FeedScreen.tsx`) |
| «Гео — только Казань» / «лента по районам» | В коде 31 город, лента Даром строится по городу, кольца районов не используются (`geo.py`). Казань — география маркетинга Даром, а не ограничение кода |
| «Стартовый бонус 9» (или 30) | `signup_bonus_points` = 20 (`config.py`, D-01 амендмент 2026-07-30) |
| «Свайп вправо замораживает баллы» | Нет. Холд ставится только на «Принять» у отдающей (D-18, §6) |
| «Сделка завершается статусом `HANDED_OVER`» | `HANDED_OVER` — статус **вещи**. Терминальные статусы сделки — `COMPLETED` / `CANCELLED` (`DealStatus`, `backend/app/models/enums.py`) |
| «Код передачи из 4 цифр» | Передача подтверждается двумя кнопками, «Я отдала» и «Я забрала», плюс спор (D-19, D-21) |
| «Мужская одежда в SWAP есть» | В Shop мужская ветка не импортируется (D-0.19). В Даром модерация отклоняет мужские вещи (D-104) |
| «В профиле хранятся пол и возраст» | Не хранятся. Есть только галка 18+ (`models/user.py`, `api/users.py`) |
| «Приложение только для Android, раздаётся APK» | Основные каналы — Google Play и App Store (магазинные сборки 0.1.1 на обеих платформах, D-148). APK — запасной путь |
| «Приложение опубликовано в RuStore» | Нет (D-129: RuStore исключён из скоупа) |
| «OTA подписаны» / «OTA на собственном РФ-сервере» | Не подписаны: EAS Enterprise нет, линия 0.1.2 OTA не получает. Хостинг OTA — EAS Update CDN (`releasing.md`, `app.json`) |
| «Ликвидность 72 ч — главная метрика продукта» | С 2026-09-28 это метрика линии Даром. У Shop своя метрика: уходы в магазин (`docs/positioning.md` §5) |
| «Партнёрство с магазинами» | Это партнёрская (CPA) программа через Admitad. Слова «партнёрство» и «официальный партнёр» во внешних текстах запрещены (`docs/positioning.md` §3) |

---

## 2. Технологический стек и инфраструктура

> Источники: манифесты зависимостей и Dockerfile каждого кодбейса, `backend/app/core/config.py`, `backend/app/workers/`, `.github/workflows/ci.yml`, а также `docs/operations/*.md` (сверены с кодом 2026-09-29). Версии указаны двумя способами: объявленная граница в манифесте и, для бэка, фактическая версия из `backend/uv.lock`.

### 2.1. Четыре кодбейса и контракт

| Кодбейс | Что это | Сборка | Стек |
| --- | --- | --- | --- |
| `backend/` | API, WebSocket, фоновые задачи; Pydantic-схемы — источник правды контракта | uv, hatchling | Python 3.12, FastAPI, SQLAlchemy 2.0 async + asyncpg, Alembic, ARQ, Valkey |
| `mobile/` | приложение iOS и Android | npm, EAS Build (Android локально) | React Native 0.85 + Expo SDK 56, TypeScript 6 |
| `frontend-landing/` | лендинг, юр-страницы, касса на вебе, реферальная и посадочные страницы | pnpm@9, Vite | Vue 3 + vue-router |
| `frontend-admin/` | внутренняя CRM | npm, Vite | Vue 3 + vue-router + `@simplewebauthn/browser` |

Общего пакета и общих типов нет. TS-типы клиентов вручную зеркалят Pydantic-схемы, при смене контракта обе стороны правятся в одном изменении (`CLAUDE.md`, Notes 1–2). Формат ошибок единый: `{error, message, status_code}` (`backend/app/core/errors.py`).

### 2.2. Backend (`backend/pyproject.toml`, `backend/uv.lock`)

Python `>=3.12`, образы на `python:3.12-slim`. Зависимости ставит uv (`uv.lock` закоммичен, в образе `uv sync --no-dev --no-install-project`), build-backend — hatchling.

| Назначение | Объявлено | В `uv.lock` |
| --- | --- | --- |
| Web-фреймворк | `fastapi>=0.115` | 0.138.1 |
| ASGI | `uvicorn[standard]>=0.32` | 0.49.0 |
| ORM (async) | `sqlalchemy[asyncio]>=2.0.36` | 2.0.51 |
| Драйвер PG | `asyncpg>=0.30` | 0.31.0 |
| Миграции | `alembic>=1.14` | 1.18.5 |
| Контракт / настройки | `pydantic>=2.10`, `pydantic-settings>=2.6` | 2.13.4 / 2.14.2 |
| JWT, подпись пушей (RS256 для FCM, ES256 для APNs) | `pyjwt[crypto]>=2.10` | 2.13.0 |
| Клиент Valkey | `redis>=5.2` (redis-py) | 5.3.1 |
| Очередь задач | `arq>=0.26` | 0.28.0 |
| HTTP наружу (HTTP/2 нужен APNs) | `httpx[http2]>=0.28` | 0.28.1 |
| Изображения, resize, EXIF-strip | `pillow>=11.0` | 12.2.0 |
| SVG-логотипы магазинов → растр | `resvg-py>=0.5` | 0.5.0 |
| S3 | `boto3>=1.35` | 1.43.36 |
| Вырезка фона (U2Net локально) | `onnxruntime>=1.27.0` | 1.27.0 |
| Passkey для CRM (WebAuthn) | `webauthn>=2.5` | 3.0.0 |
| Склонение имён | `pytrovich>=0.2.0` | 0.2.0 |
| BlurHash | `blurhash>=1.1.5` | 1.1.5 |
| Часовые пояса (тихие часы пушей) | `tzdata>=2024.1` | 2026.3 |
| Multipart | `python-multipart>=0.0.12` | 0.0.32 |

Модель вырезки фона вендорится файлом `backend/app/ml/u2netp.onnx` (4,4 МБ, U2Net Apache-2.0). Библиотека `rembg` не используется (`config.py`, блок `bg_removal_*`).

**Инструменты** (`[dependency-groups].dev`): `ruff>=0.8` (правила `E, F, I, B, UP, ASYNC, S`, длина строки 100), `mypy>=1.13` (`strict`, `warn_unreachable`, pydantic-plugin), `pytest>=8.3`, `pytest-asyncio>=0.24` (`asyncio_mode = "auto"`), `asgi-lifespan`, `fakeredis`. На 2026-09-30 в `backend/alembic/versions/` 118 ревизий, в `backend/tests/` 133 тестовых модуля `test_*.py`.

**Настройки** (`backend/app/core/config.py`, класс `Settings`): это единственный источник env. Префикса нет (`env_prefix` не задан), имя переменной совпадает с именем поля в верхнем регистре. Читается `.env`, лишние переменные игнорируются (`extra="ignore"`, поэтому удалённая настройка, оставшаяся в Coolify, не роняет старт). Объект кэшируется через `get_settings()` (`lru_cache`). Прод определяется условием `environment ∈ {prod, production}` (`is_prod`).

**Прод-гард `_forbid_insecure_prod`.** При `is_prod` процесс **не стартует**, если нарушено любое из условий ниже:

- `JWT_SECRET` не равен дев-дефолту и не короче 32 символов;
- `SMS_DEV_MODE=false`; `SMS_PROVIDER ∈ {dev, sigma}`; при `sigma` задан `SIGMA_API_TOKEN`; `SIGMA_PRIMARY_CHANNEL ∈ {otpcall, flashcall}`; `SMS_CODE_LENGTH ≥ 4`;
- `EGRESS_PROXY_URL` пуст или начинается с `http(s)://`;
- `STORAGE_BACKEND=s3`; ключи S3 не `minioadmin`; оба бакета заданы и **различаются**; `S3_PUBLIC_URL_BASE` на `https://`;
- `ADMIN_PASSWORD` пуст или не короче 16; при `WEBAUTHN_REQUIRED` `WEBAUTHN_RP_ID` не пуст и не `localhost`, все `WEBAUTHN_ORIGINS` на `https`, и хотя бы один из них лежит под этим `rp_id`;
- `ITEM_GEO_SECRET` не дефолт и не короче 32; `PHONE_HASH_SALT` задан;
- при не-`stub` нейропровайдере заданы `NEURO_API_KEY` и `NEURO_ENDPOINT`, для трансграничного `NEURO_NO_TRAIN=true`; при включённой примерке заданы `TRYON_API_KEY` и `TRYON_ENDPOINT` и `TRYON_NO_TRAIN=true`;
- при `BILLING_ENABLED` заданы `YOOKASSA_SHOP_ID` и `YOOKASSA_SECRET_KEY`, `BILLING_WEBHOOK_PATH_SECRET` не короче 16, `BILLING_RETURN_URL` на `https`, у продуктов кредиты и цена больше 0;
- при заданном `TG_BOT_TOKEN` оба `TG_WEBHOOK_*_SECRET` не короче 16;
- `PUSH_PROVIDER ∈ {noop, live}`; при `live` хотя бы один транспорт настроен полностью и ни один не настроен наполовину (проверяется содержимое кред, а не только непустота); `PUSH_COPY_MODE ∈ {data, alert}`;
- при `PROMO_ENABLED` `PROMO_CODE_HMAC_KEY` не короче 32.

**Только предупреждение в лог:** `SMS_PROVIDER=dev` в проде, `TRUSTED_HOSTS=["*"]`, `TRUST_PROXY_HEADERS=false`, `ADMIN_PASSWORD` без `ADMIN_USER_ID`, `CAPTCHA_ENABLED` без ключа, дефолтный `ACQUISITION_IP_HMAC_SECRET`, `NEURO_PROVIDER=stub`, `VISION_DETECT_PROVIDER` не `anthropic` или без ключа. Раскол между «падать» и «предупреждать» осознанный: после крэш-петли биллинга 02–09.08 дополнительные гарды не роняют контейнер (комментарии в `config.py`).

**Процесс API** (`backend/app/main.py`). `FastAPI(title="SWAP API")`, `TrustedHostMiddleware` включается, только если `trusted_hosts` не `["*"]`, дальше CORS (`cors_origins`; в дефолте localhost-порты 5173/5174/8081/19006 и `swapswap.ru`). Lifespan делает пять вещей: сверяет `CONSENT_VERSION` с версией первого юр-документа (при расхождении ERROR в лог, без падения), пишет строку состояния пушей, в отдельном потоке прогревает dummy-хеш scrypt для входа в CRM (D-139), подписывается на WS-фанаут через Valkey и раз в интервал пишет `heartbeat uptime=`. Кроме того, есть `GET/HEAD /health` → `{"status":"ok"}`.

### 2.3. Хранилища

- **PostgreSQL 16**: образ `postgres:16-alpine` в compose и CI, DSN `postgresql+asyncpg://…` (`database_url`). На проде Postgres — отдельный ресурс Coolify со встроенными бэкапами (`docs/operations/backups.md` §0). Минорную версию прод-ресурса по репозиторию не установить.
- **Valkey 8** (`valkey/valkey:8-alpine`, BSD-3; сознательно не Redis 8+ под SSPL, D-16). Клиент — redis-py. Роли:
  - брокер ARQ, две очереди: основная (имя по умолчанию в arq) и медиа `arq_media_queue` = `arq:queue:media` (§2.4);
  - rate-limit окна и суточные бакеты (`backend/app/core/ratelimit.py`);
  - WS-фанаут между процессами через pub/sub (`backend/app/ws/manager.py`), воркер публикует события, API доставляет в свои сокеты;
  - эфемерные ключи ленты: колоды и снапшоты Даром, множества отданного Shop, счётчики ухода, лог выдачи (§4);
  - пульс воркера для `/health/deep`, ключи дедупа и идемпотентности.

  В compose Valkey запущен с `--appendonly yes`, в dev без персиста. На проде Valkey — отдельный контейнер (`docs/operations/deploy-timeweb.md` п. 1), его флаги по репозиторию не установить. Eviction недопустим: брокер общий, поэтому у каждого deck-ключа обязателен TTL (комментарий `feed_deck_ttl_sec`).
- **Объектное хранилище S3** (`backend/app/services/storage.py`). Реализации — `S3StorageProvider` (Timeweb Cloud Storage `s3.twcstorage.ru` на проде, MinIO в dev) и `MemoryStorageProvider`, переключатель `storage_backend` (дефолт `memory`, в проде обязательно `s3`). Бакетов два, выбор по префиксу ключа:

  | Бакет | Префиксы | Доступ |
  | --- | --- | --- |
  | публичный | `items/`, `events/`, `models/` (готовые фигуры примерки), `guide/` (иллюстрации инструкций), `shop/` (превью товаров) | прямой URL от `s3_public_url_base` |
  | приватный (по умолчанию для всего остального) | `avatars/`, `chat/`, `wardrobe/`, `tryon/`, `tryon-src/`, `tryon-model/` | presigned GET, TTL `presigned_url_ttl_sec` = 3600 |

  Ключ генерирует сервер (`storage_key`: `{prefix}/{uuid4().hex}.{ext}`; кадры Shop — `shop/{store_id}/{product_id}/{digest}.{ext}`), имени файла клиента не доверяем. С 2026-07-17 фото отдаются через `uploads.swapswap.ru`: `S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<bucket>` и `S3_PRESIGNED_HOST_OVERRIDE=uploads.swapswap.ru`. В presigned-ссылке подменяется только хост, подпись SigV4 остаётся валидной. Traefik проксирует в S3 с `passHostHeader:false` (`docs/operations/foreign-edge.md`, фаза 2). Лимиты фото: `max_photos` = 5, `max_photo_bytes` = 8 МБ, `image_max_dimension` = 1200.

### 2.4. Фоновые задачи (ARQ)

**Процесс.** Воркер — отдельный образ `backend/Dockerfile.worker` с командой `python -m app.workers.run`: **один процесс держит две очереди ARQ** (D-142, `backend/app/workers/run.py`). Команда `arq app.workers.worker.WorkerSettings` умеет читать только одну очередь и на проде не используется. Кроны живут только в основном воркере, сигналы обрабатывает тоже только он. Воркеру нужен тот же набор env, что и API.

| Очередь | Функции | Зачем отдельно |
| --- | --- | --- |
| основная | `moderate_item`, `remoderate_item`, `run_look_tryon`, `run_daily_look_render`, `shop_sync_store` (таймаут 1800 с, `keep_result=0`), `shop_frames_tick`, `shop_media_backfill_tick`, `shop_media_orphans_sweep`, кроны (ниже) | — |
| медиа `arq:queue:media` | `remove_background`, `shop_media`, `shop_store_logo`, `shop_frames_submit`, `shop_frames_collect` (у четырёх задач Shop таймаут 300 с, у `remove_background` общий `job_timeout`) | пачка вырезок фона не задерживает публикацию вещей всей платформы (D-142) |

`remove_background`, `shop_media`, `shop_store_logo`, `shop_frames_submit` и `shop_frames_collect` на время переходного окна зарегистрированы и в основной очереди (`backend/app/workers/worker.py`). Бюджеты: `job_timeout = 2 × (1 + MAX_VISION_CALLS_PER_PASS) × neuro_timeout_sec` = 2 × 7 × 30 = 420 с при дефолтах, `max_tries = 2`. На старте воркер собирает хранилище, провайдеров модерации, вырезки и пэкшота и пишет строки `bg-removal:` и `worker push:`.

**Кроны** (`WorkerSettings.cron_jobs`, время по часам контейнера, UTC):

| Крон | Расписание | Что делает |
| --- | --- | --- |
| `worker_heartbeat` | каждую минуту | пульс для чека `worker` в `/health/deep` |
| `run_deal_timeouts` | каждые 5 мин | таймауты сделок (T1c, T6) и напоминания (D-20, D-26, D-141) |
| `run_event_sweep` | каждые 5 мин | завершение опубликованных событий после `ends_at` (D-49) |
| `recompute_feed_scores` | каждые 5 мин | показы и `feed_score` вещей Даром |
| `flush_signal_aggregates` | каждые 5 мин со сдвигом +1 | слив буферов dwell/zoom из Valkey в `Item` |
| `reconcile_payments` | каждые 5 мин со сдвигом +2 | подбор платежей ЮKassa без вебхука |
| `shop_frames_tick` | каждые 10 мин со сдвигом +3 | сбор партий нейросети по кадрам Shop, в начале часа отправка (без `SHOP_FRAMES_ENABLED` крон ничего не делает) |
| `run_pickup_conversion_upload` | каждые 10 мин со сдвигом +7 | офлайн-конверсии в Метрику (D-84, за флагом) |
| `shop_media_backfill_tick` | каждые 2 мин | шаг прогона «обработать все фото магазина», темп задаётся глубиной медиа-очереди |
| `sweep_stuck_pending` | в :00 и :30 | зависшие `PENDING` → ручная очередь (B-53) |
| `shop_sync_all` | ежедневно `shop_sync_hour_utc` (2):10 | раскладывает снятие фидов по коннекторам; при выключенном `SHOP_FEED_ENABLED` не работает |
| `run_retention` | 03:00 | ретеншн и псевдонимизация (D-32, §10) |
| `heal_feed_counters_cron` | 03:15 | пересчёт счётчиков ленты из источников |
| `recompute_taste_profiles` | 03:20 | агрегат вкуса и ретеншн сырья сигналов |
| `recompute_coec_baseline` | пн 03:40 | недельный COEC-baseline |
| `shop_media_orphans_sweep` | 04:30 | сироты медиа магазинов (удаление только при `shop_media_orphan_delete`, дефолт `false`, иначе сухой прогон) |

Отдельного пуш-воркера нет: пуши отправляются внутри запроса, а из воркера — внутри его задач и кронов: итог модерации (`services/moderation_service.py`), примерка образа (`workers/look_tryon.py`), таймауты сделок (`workers/deal_timeout.py`) (§12). Крон `offer_handoff` снят вместе с off-ramp благотворительности (D-51 ретайрнут 2026-08-03).

### 2.5. Realtime

Один эндпоинт `WS /ws`. Токен передаётся в подпротоколе `Sec-WebSocket-Protocol: bearer, <jwt>`, запасной вариант — `?token=`. Невалидный токен закрывает соединение с кодом 4001 (`backend/app/api/ws.py`). Входящие фреймы сервер игнорирует. События от воркера доходят до сокетов API через Valkey pub/sub (`manager.set_publisher`, `run_fanout`). События и чат описаны в §12.

### 2.6. Внешние сервисы

Серверные провайдеры в основном стоят за интерфейсом и выключателем в `Settings` с безопасным дефолтом (stub/off), боевой провайдер включается через env; исключения видны в таблице. Колонка «Прод» опирается только на датированные записи.

| Сервис | Зачем | Где в коде | Выключатель, дефолт | Маршрут | Прод (датированные записи) |
| --- | --- | --- | --- | --- | --- |
| **Anthropic Claude** | модерация фото (`AnthropicModerationProvider`; если `neuro_model_id` оставлен на Gemini-дефолте, берётся модель `claude-sonnet-5`), текстовый прескрин и канарейка здоровья (`claude-haiku-4-5-20251001`), автодетект фото (по умолчанию Haiku, переопределение `vision_detect_model_id`), порядок кадров и атрибуты товаров Shop через Message Batches (`shop_frames_model` = `claude-sonnet-5`) | `services/moderation.py`, `services/vision_detect.py`, `services/shop_frames.py`, `services/ops_service.py` | `neuro_provider`=`stub`, `vision_detect_provider`=`stub`, `shop_frames_enabled`=`false`, `shop_attrs_enabled`=`false`; ключ `NEURO_API_KEY` общий | `foreign_client` (KZ) | комментарий к ставкам себестоимости в `config.py` (2026-09-07): «Модерация — claude-sonnet-5 (NEURO_MODEL_ID на проде), текстовый прескрин и детект — claude-haiku-4-5» |
| Google Gemini | запасной провайдер модерации (`GeminiModerationProvider`) | `services/moderation.py` | `neuro_provider=gemini` | `foreign_client`; хоста нет в allowlist squid | использования не записано |
| **fashn.ai** | примерка (`tryon-max`, `balanced`, `1k`), цепочка образа (до `wardrobe_tryon_chain_max_garments` = 4 вызовов), кадры образа дня (`fast`), пэкшот перед вырезкой, остаток кредитов в `/health/deep` (`health_fashn_min_credits` = 100) | `services/tryon.py`, `services/packshot.py`, `workers/look_tryon.py` | `tryon_provider`=`disabled`, `bg_removal_packshot_enabled`=`false` | `foreign_client` (KZ) | — |
| **ЮKassa** | пакеты примерок и образов (D-55) | `services/billing_service.py`, `api/billing.py` | `billing_enabled`=`false`, `yookassa_send_receipt`=`false` | напрямую | `monitoring.md`: в неделю 02–09.08 у API было `billing=on` |
| **SigmaSMS** | код входа: голосовой OTPcall и каскадом SMS | `services/sms_service.py` | `sms_provider`=`dev`, `sms_dev_mode`=`true`, `sigma_primary_channel`=`otpcall` | напрямую (РФ) | D-73 (2026-07-27) и его амендмент (2026-08-18) разбирают прод-отказы Sigma |
| **Telegram Bot API** | касса в боте, фолбэк кода входа (D-73), служебные уведомления оператора (D-78, D-88); вебхук `POST /tg/webhook/{path_secret}` | `services/tg_bot_service.py`, `services/tg_code_service.py`, `services/ops_notify.py`, `api/tg.py` | бот включён, если задан `tg_bot_token`; `telegram_code_fallback_enabled`=`false`; `seed_notify_enabled`=`false` | `telegram_client` через KZ при `telegram_via_proxy`=`true` | `egress-proxy.md`: через туннель с 27.08 |
| **FCM HTTP v1 / APNs** | пуши: Android через FCM по сервис-аккаунту, iOS через APNs напрямую по `.p8` (D-129) | `services/push.py`, `services/push_service.py` | `push_provider`=`noop` | `push_client` напрямую (`push_via_proxy`=`false`) | D-148: по логам за 03–17.09 95 `push_send:sent` |
| **Admitad** | каталоги магазинов (YML) и партнёрские ссылки, OAuth2 client_credentials | `shop/networks/admitad.py`, `shop/connectors/admitad_*` | креды пусты; `shop_feed_enabled`=`false` | напрямую | `docs/architecture/shop.md` §9 |
| CDN магазинов | скачивание кадров товаров | `services/shop_media.py` (`guarded_client`, SSRF-гард на каждом редиректе) | — | напрямую | — |
| **OpenWeather One Call** | погода для образа дня и гардероба | `services/weather.py` | `weather_provider`=`stub`, `weather_onecall_version`=`3.0` | напрямую (`weather_via_proxy`=`false`) | комментарий в `config.py`: «Прод стаб не использует вовсе — там `weather_provider=openweather`». По `releasing.md` подписка на версию 4.0, так что без выставленной `WEATHER_ONECALL_VERSION` погоды нет |
| Яндекс.Метрика API | серверные офлайн-конверсии заявок на вывоз (D-84) | `workers/metrika_conversions.py` | `metrika_offline_conversions_enabled`=`false` | напрямую | — |
| Yandex SmartCaptcha | капча публичных форм (D-77) | `services/captcha_service.py` | `captcha_enabled`=`false` | напрямую | — |
| open.er-api.com | курс USD/RUB для себестоимости в CRM (D-136) | `services/fx.py` | `fx_usd_rub_override`=0, запасной курс `fx_usd_rub_fallback`=86.0 | напрямую | — |
| **Timeweb Cloud** | серверы и S3 (РФ) | `services/storage.py` | `storage_backend` | — | весь прод (`deploy-timeweb.md`) |
| Yandex MapKit | карта зоны передачи в мобилке | `mobile/src/lib/maps.ts` (`MAPS_ENABLED` = ключ + нативный модуль) | `EXPO_PUBLIC_YANDEX_MAPKIT_KEY` | — | ключ во всех профилях `eas.json` |
| Яндекс AppMetrica | атрибуция рекламных установок (D-165), события без параметров: `registration_completed`, `shop_opened`, `shop_out`, `item_uploaded` | `mobile/src/lib/appMetrica.ts`, `@appmetrica/react-native-analytics` 4.2.0 | `EXPO_PUBLIC_APPMETRICA_API_KEY` + нативный модуль (с 0.1.4) | — | ключ во всех профилях `eas.json` |
| Яндекс.Метрика `111239095` + пиксель VK Ads `3784172` | веб-аналитика лендинга | `frontend-landing/src/lib/analytics.ts`, `frontend-landing/index.html` | — | — | — |
| Expo EAS | сборки и OTA (`u.expo.dev`) | `mobile/eas.json`, `mobile/app.json` | — | — | — |
| UptimeRobot | внешний монитор `GET /health/deep` | в коде нет | — | — | `monitoring.md` |
| ImprovMX | почта `support@swapswap.ru` (MX-записи в зонах GeoDNS) | `config/geodns/zones/` | — | — | `foreign-edge.md` |

**Локально, без внешних вызовов:** вырезка фона U2Net через onnxruntime (`bg_removal_provider` = `onnx`, модель `u2netp`, `bg_removal_input_px` = 1024), склонение имён pytrovich, растеризация SVG через resvg.

**Нет в коде** (есть только спеки или ресёрч): RuStore Push, Yandex Vision (упомянут лишь в `neuro_is_trans_border` как нетрансграничный вариант), флэш-звонки SMSProfi и Stream Telecom, GdeSlon (удалён, D-167).

### 2.7. KZ-egress (D-05, D-37)

Зарубежные HTTP-вызовы идут через `backend/app/core/egress.py`. Это CONNECT forward-proxy (squid) на VDS в Казахстане. TLS сквозной: бокс видит только `CONNECT host:443` и не видит ни ключей, ни фото. На прокси два ограничения: пускать только с адреса бэка и только на allowlist, в котором сейчас `api.anthropic.com`, `.fashn.ai` и `api.telegram.org` (`config/egress-proxy/squid.conf`; `docs/operations/egress-proxy.md`).

| Клиент | Кто | Когда через туннель |
| --- | --- | --- |
| `foreign_client` | Anthropic (модерация, прескрин, автодетект, кадры Shop, канарейка), fashn (примерка, образ, пэкшот) | всегда, если задан `EGRESS_PROXY_URL` (дефолт пусто = напрямую) |
| `telegram_client` | бот, фолбэк кода, проба `tg_bot` | при `telegram_via_proxy` = `true` (дефолт) |
| `push_client` | FCM и APNs, пуш-пробы | при `push_via_proxy` = `true` (дефолт `false`). Хостов пушей в allowlist нет |

Погода по умолчанию идёт напрямую: 2026-08-27 она упала на туннеле с `ProxyError`, отсюда `weather_via_proxy` = `false`. Прокси решает проблему достижимости, а не 152-ФЗ: трансграничная передача остаётся за legal и владельцем (D-05). Если VDS ляжет, модерация уйдёт в ручную очередь, примерка даст повтор, а ядро (лента, сделки, баллы) продолжит работать (`egress-proxy.md`). Env `EGRESS_PROXY_URL` должен стоять и у backend, и у worker: модерация, кадры Shop, пэкшот и цепочка образа выполняются в воркере, автодетект и примерка в API. Как контейнеры Coolify достают WG-адрес прокси, в репозитории не записано.

### 2.8. Mobile (`mobile/package.json`, `mobile/app.json`)

- **Ядро:** `react-native` 0.85.3, `react` 19.2.3, `expo` 56.0.16 (точная версия), TypeScript ~6.0.3.
- **Навигация и состояние:** `@react-navigation/native` ^7.3.4, `native-stack` ^7.17.6, `bottom-tabs` ^7.18.3, `react-native-screens` 4.25.2, `zustand` ^5.0.14.
- **Жесты и анимация:** `react-native-gesture-handler` ~2.31.1, `react-native-reanimated` 4.3.1, `react-native-worklets` 0.8.3, `expo-haptics`, `lottie-react-native` ~7.3.4, `@gorhom/bottom-sheet` ^5.2.14, `expo-blur` ~56.0.4.
- **Медиа, гео, хранилище:** `expo-image`, `expo-image-manipulator`, `expo-image-picker`, `expo-camera` (в `expo.autolinking.buildFromSource`), `expo-location`, `@react-native-async-storage/async-storage` 2.2.0, `expo-secure-store` (JWT).
- **Уведомления и обновления:** `expo-notifications` ~56.0.25, `expo-updates` ~56.0.22.
- **Карты:** `react-native-yamap-plus` ^6.9.1 (Yandex MapKit, lite на обеих платформах). Нужен dev-client, в Expo Go не работает.
- **Аналитика:** `@appmetrica/react-native-analytics` 4.2.0 (точная версия, D-165).
- **Шрифты и иконки:** `@expo-google-fonts/golos-text`, `@expo-google-fonts/unbounded`, `@expo/vector-icons` ^15.
- **Dev:** `eslint` ^9 + `eslint-config-expo`, `jest` ^30 + `ts-jest` (только чистые TS-функции, `src/**/__tests__/**/*.test.ts`, большая часть в `src/lib` и `src/store`; RN не рендерится, `mobile/jest.config.js`), `patch-package` (postinstall). Патчи лежат в `mobile/patches/`: `@appmetrica/react-native-analytics` (podspec урезан до ядра и Crashes), `expo-modules-core`, `expo-modules-jsi`, `react-native-yamap-plus`.
- **Нативная конфигурация** (`app.json`): `ios.bundleIdentifier` и `android.package` = `ru.swap.app`, iPad не поддерживается, `ITSAppUsesNonExemptEncryption: false`, только портретная ориентация, светлая тема, схема `swap`. Android: `minSdkVersion` 26; разрешения `ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION`, `POST_NOTIFICATIONS`; заблокированы `RECORD_AUDIO` и `SYSTEM_ALERT_WINDOW`; `googleServicesFile` = `./google-services.json` (файл в `.gitignore` и попадает в архив EAS через корневой `.easignore`). Плагины: `expo-notifications` (канал по умолчанию `deal`, `mode: production`), `withPushNativeGuards.js` (гасит auto-init Firebase до согласия), `withAppMetricaAndroidModules.js` (вырезает лишние модули SDK), `withDisableMainThreadChecker.js`, `expo-build-properties`, `expo-splash-screen`, `expo-navigation-bar` (скрыт), `expo-camera` и `expo-image-picker` без микрофона.
- **Касса на iOS** вырезана на уровне платформенного файла `src/lib/payments/index.ios.ts` (Apple 3.1.1). В CI есть проверка, что код биллинга не выходит за `src/lib/payments/` (§2.13).

### 2.9. Лендинг и CRM

- **Лендинг** (`frontend-landing/package.json`, `Dockerfile`): Vue ^3.5.13, vue-router ^4.6.4, Vite ^6.0.7, `@vitejs/plugin-vue` ^5.2.1, vue-tsc ^2.2.0, TypeScript ~5.6.3; шрифты `@fontsource/golos-text`, `unbounded`, `pangolin`. `build` = `vue-tsc --noEmit && vite build`. Скрипт `lint` объявлен, но eslint в devDependencies нет. Образ: `node:22-alpine` + pnpm@9 → `nginx:1.27-alpine`. `VITE_*` инлайнятся на сборке (Build Variables в Coolify): `VITE_API_BASE`, `VITE_APK_URL/VERSION/BUILD_DATE/SHA256`, `VITE_GOOGLE_PLAY_URL`, `VITE_APP_STORE_URL`, `VITE_RUSTORE_URL`, `VITE_SMARTCAPTCHA_CLIENT_KEY`. SEO главной подставляется в `index.html` плагином Vite на сборке (`vite.config.ts`). В репозитории есть и `vercel.json` (альтернативная сборка: Vercel собирает Vite сам и Dockerfile не читает, комментарий в `frontend-landing/Dockerfile`). По `deploy-timeweb.md` на проде лендинг — ресурс Coolify из Dockerfile. Подробнее в §16.
- **CRM** (`frontend-admin/package.json`, `Dockerfile`): Vue ^3.5.13, vue-router ^4.5.0, `@simplewebauthn/browser` ^13.3.0, Vite ^6, vue-tsc, TS ~5.6.3. Сборка через npm (`npm ci`), `node:22-alpine` → `nginx:1.27-alpine`, инлайнится только `VITE_API_BASE`. Отдельного `lint` нет, есть `typecheck`. Dev-порт 5174. Подробнее в §15.

### 2.10. Прод: Coolify по ресурсам

**Путь деплоя — Coolify, каждый сервис отдельным ресурсом из своего Dockerfile** (как минимум с 2026-07-15). `docker-compose.yml`, `ops/*.yml` и корневой `.env` до сервера не доезжают (`docs/operations/deploy-timeweb.md`, «Что сейчас иначе»; `docs/operations/releasing.md`).

| Ресурс | Из чего | Команда и детали |
| --- | --- | --- |
| backend | `backend/Dockerfile` (multi-stage: `python:3.12-slim` + uv → runtime, пользователь uid 10001) | `CMD sh ./start-api.sh` (`backend/docker/start-api.sh`): `alembic upgrade head` → `python -m app.seed` (идемпотентный upsert каталога категорий, ничего не удаляет) → `uvicorn app.main:app --proxy-headers --forwarded-allow-ips '*'` на :8000. Если база впереди кода («Can't locate revision», то есть откат образа), старт не падает, в лог пишется предупреждение (D-142). Любая другая ошибка миграции останавливает старт. Отдельного сервиса `migrate` на проде нет. `HEALTHCHECK` в образ не зашит. Образ копирует `backend/scripts/` с пометкой «ВРЕМЕННО (2026-08-19)» |
| worker | `backend/Dockerfile.worker` (зеркало стадий backend, без `scripts/` и без порта) | `CMD python -m app.workers.run`. Команда живёт в Dockerfile, поле «Custom Start Command» в Coolify пустое. Миграции воркер не гоняет, единственный мигратор — API |
| landing, admin | свои `Dockerfile` (nginx) | `VITE_*` заданы как Build Variables |
| Postgres | отдельный ресурс Coolify | встроенные бэкапы (ниже) |
| Valkey | отдельный контейнер | — |
| logs | Loki + Promtail | ниже |
| GeoDNS | compose-ресурс из `config/geodns/` | §2.11 |

- **Env задаются в UI Coolify отдельно для backend и для worker.** Разъезд между ними уже приводил к тихим поломкам: касса у API `on`, у воркера `off`; воркер 2 часа в крэш-петле 09.08 (`monitoring.md`). Перед деплоем конфиг сверяется с `backend/scripts/check_prod_config.py`. `CONSENT_VERSION` не выставлять: значение сверяется с версией, которую шлёт клиент, и при расхождении вход закрывается всем (`releasing.md`).
- **TLS и домены.** TLS терминирует Traefik Coolify на ориджине, Caddy на проде нет. Домены: `swapswap.ru`, `www`, `api.`, `uploads.`, `admin.`, `coolify.` (`deploy-timeweb.md` п. 5; `foreign-edge.md`). Админка есть в открытом DNS, вход в неё — общий пароль плюс passkey (D-87) или именные учётки по инвайту (D-139). Есть ли перед ней basic-auth, по репозиторию не видно.
- **`ENVIRONMENT`.** Код считает продом и `prod`, и `production`, но чек `worker` в `/health/deep` краснеет только при `production` ровно (`ops_service._worker_ok`). Что стоит на проде, не видно.
- **Порядок выката** (`releasing.md`): S3-ассеты → env в Coolify → `./scripts/preflight.sh --backend` → backend (миграции внутри старта) → worker тем же коммитом с разрывом в минуты → `./scripts/preflight.sh --ota` → `eas update`. Отставший воркер молча дропает задачи с новыми именами, опередивший падает на `UndefinedColumn`. Откат идёт в обратном порядке.
- **Миграции назад не поддерживаются** (D-112): единственный путь назад — бэкап. Исключение одно, узкий `alembic downgrade 43432f3470ca` для неаддитивной волны feed-v2 (D-152, `releasing.md`).
- **Бэкапы** (`docs/operations/backups.md`): встроенный планировщик Coolify, ежедневно `0 3 * * *`, в отдельный S3-бакет `swap-backup`. Настроено и проверено восстановлением 2026-08-20. Не подтверждены отдельные ключи к бакету, выгрузка env вне Coolify и retention 30. В бэкапе базы нет фото (S3) и переменных окружения.
- **Стоимость инфраструктуры** (ставка для себестоимости в CRM, D-136): `cost_infra_monthly_rub` = 2800 (Timeweb 2200 + VDS в Казахстане 600, владелец 2026-09-07; `config.py`). По комментарию к блоку вырезки фона (D-66, `config.py`) сервер общий, 8 ГБ.

**Мониторинг и логи** (`docs/operations/monitoring.md`, `backend/app/api/ops.py`, `backend/app/services/ops_service.py`):

- UptimeRobot опрашивает `GET/HEAD /health/deep`: 200 = всё живо, 503 = что-то лежит или скоро ляжет. Анонимно отдаётся только `{"status"}`, тело с `checks` и `balances` видно только с JWT модератора. Лимит 6 запросов в минуту с IP. Чеки: `db`, `valkey`, `landing`, `admin`, `egress`, `neuro`, `tryon`, `payments`, `worker`, `tg_bot`, `push_fcm`, `push_apns`. Статус `unreachable` у заграничных проб `tg_bot`, `neuro`, `tryon`, `push_fcm`, `push_apns` получает грейс `_FLAP_GRACE_SEC` = 900 с, остальные статусы краснеют сразу (`_SOFT_CHECKS`).
- Логи: Loki и Promtail 3.4.2. Ретеншн 720 ч (30 дней), Loki пишет свои логи на уровне `warn` (`ops/loki.yml`). Promtail переводит UUID ресурсов Coolify в имена `backend/worker/landing/admin/postgres/valkey/…`, остальное отбрасывает (`ops/promtail.yml`). Какой конфиг реально смонтирован на проде, по репозиторию не проверить. Дамп: `GET /admin/logs/dump` (только супер-админ, до 100 000 строк), список меток `GET /admin/logs/services`. Grafana нет.

### 2.11. Foreign Edge (D-64, live с 2026-07-17)

Пользователи из РФ с VPN не достукивались до Timeweb. Решение (`docs/operations/foreign-edge.md`): GeoDNS на CoreDNS (ресурс на ориджине, зоны в `config/geodns/zones/`). РФ-резолверы получают адрес ориджина, остальные — адрес релея на том же KZ-VDS, что и egress. Релей — nginx stream, L4 TCP-passthrough (`config/foreign-edge/`), TLS не терминирует, реальный IP передаёт через PROXY protocol v2. Traefik принимает PP только с IP VDS (`trustedIPs`). Гео-ведутся записи `@`, `www`, `api`, `admin`, `uploads`, с 2026-09-11 ещё и `coolify`. Мобилке изменения не нужны, на холодном старте она прогревает соединение `HEAD` на `EXPO_PUBLIC_MEDIA_ORIGIN` (`mobile/App.tsx`). Если VDS ляжет, VPN-пользователи потеряют доступ, а заодно деградируют модерация и Telegram, потому что egress на том же боксе. Живое состояние DNS и релея по репозиторию не проверить.

### 2.12. docker-compose: эталон и локальный стенд

- **`docker-compose.yml`** — эталон состава, на проде не используется: `postgres:16-alpine`, `valkey:8-alpine --appendonly yes`, `migrate` (`alembic upgrade head && python -m app.seed`, одноразовый), `backend` (прямой uvicorn на `127.0.0.1:8000`), `worker` (`python -m app.workers.run`), `landing` (`127.0.0.1:8080`), `admin` (`127.0.0.1:8081`), `loki`, `promtail`. Шапка файла про Caddy/Timeweb LB и `deploy-timeweb.md` §2–§5 описывают compose-вариант, а не прод.
- **`docker-compose.dev.yml`** поднимает только инфраструктуру: `postgres:16-alpine`, `valkey:8-alpine` без персиста, `minio/minio` (порты `${MINIO_PORT:-9000}` и консоль `${MINIO_CONSOLE_PORT:-9001}`). Бэк и воркер разработчик запускает на хосте.

### 2.13. CI и проверки перед выкатом

**CI** (`.github/workflows/ci.yml`). Запускается на push в `main` и на любой pull request. Четыре независимых джоба:

| Джоб | Шаги | Инфра |
| --- | --- | --- |
| `backend` | `uv sync --locked` → создание БД `swap_test` → `ruff check .` → `mypy app` → `alembic upgrade head` → `pytest -q` | сервисы `postgres:16-alpine`, `valkey:8-alpine` |
| `mobile` | `npm ci` → lint → typecheck → `npm test` (jest) → проверка «iOS bundle purity»: `'/billing` и `confirmation_url` не встречаются вне `src/lib/payments/`, а в `index.ios.ts` нет цен и чекаута | Node 22 |
| `landing` | `pnpm install --frozen-lockfile` → `pnpm build` (ESLint не настроен) | Node 22, pnpm 9 |
| `admin` | `npm ci` → `npm run build` | Node 22 |

**Preflight** (`scripts/preflight.sh`, HARD RULE #4). Запускает его владелец, а не агент. Режимы: без флагов (бэк, мобилка, лендинг, админка), выборочно `--backend` / `--mobile` / `--landing` / `--admin`, `--all`, и `--ota` (проверки мобилки плюс экспорт JS с `--clear --no-bytecode` на прод-окружении и проверка, что в бандле есть прод-URL, нет dev-токена и нет кассы в iOS). Скрипт ничего не чинит и не публикует. Рядом лежит `scripts/check_prices.py`, он сверяет цены в `config.py` с офертой и лендингом. Перед локальной сборкой нужно чистить кэш Metro: 2026-09-29 две APK вышли с `localhost:8000`, и готовый артефакт проверяется байтовым поиском (`releasing.md`).

### 2.14. Явное закрытие частых галлюцинаций

| Неверно | Как на самом деле |
| --- | --- |
| «Прод поднимается `docker compose up`» | Прод — Coolify, ресурсы из Dockerfile. Compose-файлы, `ops/*.yml` и корневой `.env` до сервера не доезжают |
| «Воркер запускается `arq app.workers.worker.WorkerSettings`» | `python -m app.workers.run`, один процесс и две очереди (D-142) |
| «Миграции гоняет сервис `migrate`» | На проде их гоняет `start-api.sh` внутри старта backend. `migrate` есть только в compose |
| «TLS терминирует Caddy» | Traefik Coolify. Caddy упоминается только в compose-варианте документа |
| «Используется Redis» | Valkey 8 (BSD-3). redis-py только клиент (D-16) |
| «Typing-индикатор чата живёт в Valkey» | В коде его нет: входящие WS-фреймы игнорируются (`backend/app/api/ws.py`) |
| «Пуши через RuStore Push» / «пуши отложены до Sprint 8» | Транспорт — FCM HTTP v1 и APNs напрямую (D-129), RuStore исключён. Выключатель `push_provider` (дефолт `noop`), на проде доставка была по логам 03–17.09 (D-148) |
| «Пуш-уведомления отправляет отдельный воркер» | Отдельного пуш-воркера нет. Пуши уходят из запроса или из задач и кронов основного воркера (модерация, примерка образа, таймауты сделок) |
| «Модерация на Gemini» / «на Yandex Vision» | Дефолт `stub`. Боевой вариант — Anthropic (`claude-sonnet-5`). Класс Gemini в коде есть, но хоста нет в allowlist. Класса Yandex Vision нет |
| «Вырезка фона через rembg» / «через внешний API» | onnxruntime + вендорный U2Net `u2netp.onnx` локально. Платный пэкшот fashn — опциональный шаг перед вырезкой, по дефолту выключен |
| «Прокси в Казахстане решает 152-ФЗ» | Прокси решает только достижимость. Трансграничная передача остаётся (D-05, `egress-proxy.md`) |
| «Все зарубежные вызовы идут через KZ» | Через туннель идут Anthropic, fashn и Telegram. Пуши и погода по дефолту идут напрямую, ЮKassa, Sigma, Admitad, Метрика, капча и FX тоже напрямую |
| «Бэкенд собирается из GdeSlon и Admitad» | Сеть одна, Admitad. GdeSlon удалён (D-167); значение `ShopNetwork.GDESLON` осталось в enum (`backend/app/models/enums.py` и enum PostgreSQL), потому что из enum Postgres его не удалить |
| «Крон `offer_handoff` предлагает сдать вещь в благотворительность» | Снят 2026-08-03 (D-51 ретайрнут). `CHARITY_PENDING` остался только для старых строк |
| «`alembic downgrade` — штатный откат» | Не поддерживается (D-112), кроме одного узкого исключения D-152 |
| «Env у воркера наследуется от бэкенда» | В Coolify это два ресурса с раздельными env. Любая переменная, которую читает воркер, задаётся ему отдельно |

---

## 3. SWAP Shop: магазины, снятие фида, каталог, переход в магазин

> Сверено с кодом 2026-09-29. SWAP Shop — лента одежды магазинов-партнёров внутри SWAP. С 2026-09-28 это главная подача продукта: порядок «SWAP Shop → SWAP Kids → SWAP Даром» (`docs/positioning.md` §1; §1 этого документа). Товары магазинов живут в своих таблицах `shop_*`, а не в `items`: у них нет владельца, состояния, баллов, холдов и сделок, есть цена в рублях и внешняя ссылка. С вещами Даром их связывает одно поле — атомарная категория `categories.key` (`backend/app/models/shop.py`, докстринг; D-0.36).
>
> **Одной строкой:** товар листается свайпом, свайп вправо — бесплатная закладка, «В магазин» открывает сайт магазина во внешнем браузере по партнёрской ссылке из фида Admitad; заказа, корзины, оплаты и баллов внутри SWAP нет; каталог снимается раз в сутки из YML-фидов девяти программ Admitad; магазин попадает в ленту только после необратимой галки в CRM. Ранжирование ленты Shop описано в §4, здесь — только правила видимости.

### 3.1. Путь пользователя

Путь А (D-0.1 в `docs/research/shop-transition-2026-09-18/00-roadmap.md` §0): лента → экран товара → «В магазин» → сайт магазина во внешнем браузере. Три ленты (D-0.3, D-0.26): позиция `main` = SWAP Shop, `kids` = SWAP Kids, `free` = SWAP Даром (`mobile/src/lib/shopFeed.ts`, `FeedPosition`). На позициях `main` и `kids` мобилка показывает `ShopFeedScreen`, на `free` — ленту Даром (`mobile/src/screens/feed/FeedScreen.tsx`).

| Шаг | Что происходит | Ручка (`backend/app/api/shop.py`) |
| --- | --- | --- |
| Лента | колода товаров позиции `main` или `kids`, фильтры шторки | `GET /shop/feed?position=main\|kids&cursor&limit&categories&sizes&price_max&stores` |
| Свайп вправо | закладка в `shop_favorites`, +1 к счётчику на сердце в баре (D-0.21); без холда, без баллов, без «корешка» | `POST /shop/products/{id}/favorite` |
| Свайп влево | товар скрыт на `SHOP_SKIP_DAYS` = 7 дней (D-0.9), повтор сдвигает срок | `POST /shop/products/{id}/skip` |
| Тап по карточке | экран товара: галерея, финальная цена, размеры, цвета, состав или описание, строка «Реклама · … · erid …» | `GET /shop/products/{id}` |
| Листание фото | сигнал «доготовь остальные кадры», ответ 202 | `POST /shop/products/{id}/photos` |
| «В магазин» | ссылка с `subid` → системный браузер без шторки подтверждения (D-0.22); товар автоматически сохраняется, экран товара закрывается шагом назад по стеку (`nav.goBack()`) | `POST /shop/products/{id}/out` {`sku_id?`} |
| «В гардероб» | снимок кадра товара в шкаф до покупки (D-0.47), только при `WARDROBE_ENABLED` | `POST` / `DELETE /shop/products/{id}/wardrobe` |
| Строка магазина | экран магазина: широкий логотип, «юрлицо · ИНН», условия, сетка товаров (D-0.23) | `GET /shop/stores/{id}` |
| Шторка фильтров | категории, размеры, цена (пресеты 2 000 / 5 000 / 10 000 ₽), магазины | `GET /shop/filters?position` |
| Избранное | товары вместе с вещами Даром одним списком, штамп «РАСПРОДАНО», чип «Дешевле на N ₽» | `GET /favorites/all`, `GET /favorites/unseen`, `POST /favorites/seen` (`backend/app/api/favorites.py`) |

Мобилка: `ShopFeedScreen` (колода `components/shop/ShopSwipeDeck.tsx`, шторка `components/shop/ShopFilterSheet.tsx`), `ShopProductScreen`, `ShopStoreScreen` (`mobile/src/screens/shop/`); сеть — `mobile/src/api/shop.ts`, терпимый разбор ответов — `mobile/src/lib/shopApi.ts`, тексты экранов — `mobile/src/lib/shopScreen.ts`. Избранное — `mobile/src/screens/favorites/FavoritesTray.tsx` и `mobile/src/lib/favoriteEntries.ts`.

Рядом с Shop, но в других разделах:

- на магазинных позициях в баре нет слота и диска «Отдать» (D-0.2, D-0.18; `barLayout` в `mobile/src/lib/shopFeed.ts`), кроме вкладки «Гардероб», где диск означает «в шкаф» (§14);
- онбординг v2 требуется только при `SHOP_FEED_ENABLED`; серверная позиция ленты `GET/PUT /users/me/feed-position` при выключенном флаге всегда `free`, а `PUT` с `main`/`kids` отвечает 422 `shop_disabled` (`backend/app/services/onboarding_service.py`, `backend/app/api/users.py`; §18);
- ответ 404 `not_found` на первую страницу `GET /shop/feed` (или на пробник `GET /shop/filters?position=main`) переводит клиент в режим «без Shop»: развилка лент ведёт в Даром, позиция на диске не трогается; пока режим включён, на каждом выходе приложения на передний план клиент перепроверяет сервер тем же пробником (`mobile/src/store/shopAvailability.ts`, `ShopFeedScreen.tsx`).

### 3.2. Карта слоёв и таблицы

```text
Admitad API ─► shop/networks/admitad.py     OAuth2, карточка программы, потоковый YML → RawOffer
            ─► shop/connectors/admitad_*.py StoreConnector: ветка, исключения, категория, размеры, кадры
            ─► shop/sync.py                 build_products → NormalizedProduct (без БД)
            ─► services/shop_sync_service   apply_products → shop_* (одна транзакция на магазин)
workers/shop.py   крон снятия, превью, логотип, порядок кадров, прогон фото, уборка сирот
api/shop.py       → services/shop_service.py       → mobile
api/admin_shop.py → services/admin_shop_service.py → frontend-admin «Магазины» (подстраницы «Магазины», «Категории»)
```

Контракт между коннекторами и воркером — `backend/app/shop/ports.py`, DTO — `backend/app/shop/dto.py`. Таблицы:

| Таблица | Модель | Что хранит |
| --- | --- | --- |
| `shop_stores` | `ShopStore` (`models/shop.py`) | магазин = коннектор (UNIQUE `connector_key`): данные сети (имя, юрлицо, ИНН, сайт, логотип) и CRM (`enabled`, `ready_for_feed`, `placement`, `cities`, `media_backfill`), `ai_processing_disabled` (ставит скрипт `purge-store`, §3.10), `last_sync_at`, `last_sync_stats` |
| `shop_products` | `ShopProduct` | карточка = модель × цвет (UNIQUE `store_id, external_key`): цена в целых рублях, `old_price`, `pictures`, `frame_analysis`, `attrs`, `has_sizes`, `sizes_in_stock`, `out_url`, `destination_url`, `erid`, `available`, `status`, `missing_streak`, `content_hash`, `category_key`, `category_from_title`, `exclusion_reason` |
| `shop_skus` | `ShopSku` | размер внутри карточки: `size_label` как в фиде, наш `size` (`ItemSize`) или NULL, `stock`, `price`, `out_url` |
| `shop_category_map` | `ShopCategoryMap` | узел фида → атомик, статус AUTO / PENDING / MANUAL / IGNORED, `decided_by`, `decided_at` |
| `shop_favorites` | `ShopFavorite` | сохранённое: `saved_price`, `seen_at` (UNIQUE `user_id, product_id`) |
| `shop_swipes_left` | `ShopSwipeLeft` | скрытое до `until`, признак `filtered` |
| `shop_out_clicks` | `ShopOutClick` | журнал уходов в магазин: только `subid`, без FK на `users` |
| `shop_out_intents` | `ShopOutIntent` (`models/shop_out_intent.py`) | «ушла в магазин» с `user_id`, но с товаром только в виде HMAC-токена |
| `shop_frame_batches` | `ShopFrameBatch` | партии Message Batches для порядка кадров, рамок и атрибутов |
| `shop_interactions`, `shop_product_features`, `shop_attr_cache`, `user_store_taste` | `models/shop_interaction.py`, `models/shop_product_features.py`, `models/user_store_taste.py` | журнал решений, признаки товара, кэш атрибутов по картинке, вкус по магазину — входы ранжирования (§4) |

Строки `shop_products` в коде приложения не удаляются: на них ссылаются сохранённое, шкаф и журналы; выбывшая карточка меняет статус (`backend/app/services/shop_sync_service.py`). Сеть в enum `ShopNetwork` две (`ADMITAD`, `GDESLON`), но `GDESLON` оставлен только потому, что значение нельзя удалить из PG-enum (`backend/app/models/enums.py`; D-167).

### 3.3. Магазины: реестр коннекторов

Реестр — `CONNECTORS` в `backend/app/shop/registry.py`, девять коннекторов, по одному на пару «сеть × магазин» (D-0.32). Сеть у всех одна — Admitad (`network = "admitad"`). Общая нормализация — `backend/app/shop/connectors/base.py`.

| Ключ | Магазин (`display_name`) | Программа Admitad (`external_id`) | Начальное размещение | Размеры (`has_sizes`) | Ключ карточки | Ветка | Описание | Особенности |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `admitad_finn_flare` | Finn Flare | 115422 | `main` | да: оффер = размер, остаток из `<count>`; XS…3XL и 40…56 → `APPAREL_*`, обувь 36…41 → `SHOE_*` | `group_id:цвет` (базовое правило) | корень дерева «Женщинам» → women, «Детям» → kids | нет | узел = имя листа дерева; «Зонты», «Лямки для куртки», «Ключницы» не импортируются |
| `admitad_ostin` | O'STIN | 78693 | `both` | нет | база `vendorCode` до дефиса + `~` + 12 hex от (товарная группа, название); прежние ключи в `legacy_keys` (M11) | корень «Женщины» → women, «Девочки»/«Мальчики» → kids | нет | узел = `param[Товарная группа]` (D-0.39), `node_id` = `корень\|группа`; склейка цветов (D-0.38); группы «Белье» и «Плавки, купальники» исключены; название без хвоста «, Цвет»; цена и ссылка — представителя подгруппы (цвет с наименьшим кодом артикула, если в продаже) |
| `admitad_love_republic` | LOVE REPUBLIC | 14725 | `main` | нет | id оффера (базовое правило) | все `women`; слово на «мужск» в названии отбрасывает | да | превью `/thumb/<w>_<h>/` заменяется оригиналом; «Корсеты \| Топы» в `allowed_node_names` (D-0.41); неизвестный узел — атомик по слову из всего лексикона |
| `admitad_sportmaster` | Спортмастер | 14647 | `both` | да: строка `param[Размер]` раскладывается в SKU (диапазоны «44-46», половинки «42.5», «46/R»), `stock` всегда NULL, наличие по `available` оффера | базовое правило (`group_id` в фиде нет) | по `param[Возраст]` и `param[Пол]`: дети → kids, женское и унисекс → women, мужское отбрасывается | нет | **незнакомый узел не импортируется** (`ignored_node`), а не уходит в очередь; `node_id` = `ветка\|узел`; сумки, головные уборы, очки, аксессуары, спортивная обувь не для улицы — `None`; «плавательные…» в названии исключает |
| `admitad_thecultt` | The Cultt | 144624 | `main` | только обувь: один SKU на оффер, «38,5» → «38.5», `size` — нижний целый, шкала SHOE 35…46 | id оффера | `param[Пол]` = «женский», остальное отбрасывается | нет | ресейл, вещь = оффер; импортируются только корни «Сумки» (`BAGS_BAGS`) и «Обувь» (`FOOTWEAR_SHOES`); «Аксессуары», «Украшения», «Часы», «Ювелирные изделия» — `None`; английский `extra_lexicon` |
| `admitad_sela` | SELA | 6476 | `both` | нет | id оффера (базовое правило) | корни «Женщины», «Девушки» → women, «Дети» → kids; «Мужчины» и «Дом» отбрасываются | да, без сноски про температурный режим | заголовок и слова — из `<name>` (в `<model>` артикул); ключ узла — подпуть без корня и сегмента пола, разрешение по убывающим префиксам; `node_id` = `categoryId`; носки исключаются токеном узла |
| `admitad_ekonika` | ЭКОНИКА | 8725 | `main` | да: SKU на каждое значение `param[Размер]`, `stock` NULL, наличие по `available`; половинка обуви → нижний целый | id оффера | товарные корни («Обувь», «Сумки», «Аксессуары», «Уход за обувью») → women; слово на «мужск» отбрасывает | да | название из `<name>` без первого «женск…» и хвоста-бренда; превью `/resize/w<N>/` → оригинал, повтор первого кадра снимается по имени файла; «Состав» из `param[Материал верха]`; мюли, сабо, украшения, очки, ремни — `None` |
| `admitad_gate31` | Gate31 | 22489 | `main` | да: оффер = размер; XXS = 40 … XL = 50, XXL = 52; джинсы `W27L30` → наш размер по формуле `42 + 2·⌊(W−25)/2⌋`; «ONE SIZE» — метка без размера | slug страницы товара `/product/<slug>` из `ulp`, иначе id | корни «ЖЕНСКОЕ»/«КОЛЛЕКЦИИ» → women; `param[gender]` = male отбрасывает | да | `title_first`; параметры `size`/`color`/`gender` получают русские синонимы; «корсет», «боди» разрешены и уходят в `TOPS_TOPS`; «манишка» исключена; аксессуары, «Другое», «Сертификат» — `None` |
| `admitad_befree` | befree | 28532 | `main` | нет (в фиде один размер на цвет) | id оффера («модель/код цвета») | плоское дерево; `param[Пол]` = male или «мужск…» в имени узла отбрасывает, иначе women | да | `title_first`; кадры `/rest/V1/images/<N>/` → ширина 1024; название из `<name>` с заглавной буквы; «Кросс-боди» в `allowed_node_names`; «галстук» исключён; перчатки, ремни, шопперы, поясные сумки, рюкзаки, домашнее и спортивное — `None` |

Источники строк — одноимённые файлы `backend/app/shop/connectors/admitad_*.py`.

**Размещение и SWAP Kids.** Колонка «Начальное размещение» — это `placement` коннектора, который пишется в `shop_stores.placement` только при создании строки магазина; дальше размещение и города правит CRM, а снятие фида их не трогает (`shop_sync_service.upsert_store`). Лента `main` берёт магазины с `placement` MAIN или BOTH и товары ветки `women`, лента `kids` — магазины KIDS или BOTH и товары ветки `kids` (`shop_service._visible_where`, `_PLACEMENTS`). Ни у одного коннектора начальное размещение не `kids`; `both` — у O'STIN, Спортмастера и SELA. Детские карточки магазина с MAIN (ветка «Детям» у Finn Flare) не видны ни в одной ленте. Текущие значения `placement` в прод-базе из кода не видны.

**Имя магазина наружу** — `display_name` коннектора, а не имя программы в сети (`shop_service.brand_name`); имя сети хранится в `shop_stores.name` для CRM.

**Новый магазин** — коннектор и строка в `CONNECTORS` одним изменением (иначе импорт реестра падает), фикстура в `backend/tests/fixtures/shop/`, тест в `backend/tests/test_shop_connectors.py`. Первое снятие создаёт строку магазина с `enabled = true` и `ready_for_feed = false`: в ленту он не попадает, пока его не выпустят (§3.9).

### 3.4. Снятие фида: сеть и расписание

**Сеть** (`backend/app/shop/networks/admitad.py`, `backend/app/shop/networks/base.py`):

- OAuth2 `client_credentials` на `https://api.admitad.com/token/`, секрет только в Basic-заголовке, токен кэшируется до истечения минус 60 с. Запрашиваемые scope: `public_data websites advcampaigns advcampaigns_for_website deeplink_generator`.
- Карточка программы — `GET /advcampaigns/{external_id}/website/{ADMITAD_WEBSITE_ID}/`: из неё берутся имя, `site_url`, логотип (`image`), юрлицо и ИНН (разбор `advertiser_legal_info`) и `products_xml_link`. Нет `products_xml_link` → ошибка снятия («программа не подключена или фид не выдан»). `ad_mark_text` и `erid_default` Admitad не отдаёт: у всех магазинов они NULL.
- Каталог — YML по `products_xml_link`, потоковый разбор `XMLPullParser`; потолок `MAX_FEED_BYTES` = 256 МБ. Генератор диплинков и API товаров Admitad код не вызывает.
- HTTP: таймаут 30 с (соединение 10 с), 3 попытки с экспоненциальной паузой от 0,5 с на 5xx, таймаут и обрыв соединения; 4xx без повторов. В текстах ошибок и логах URL без query.
- Разбор оффера (`parse_offer`): оффер без `id`, `url` или цены пропускается. Цена приводится к целым рублям (дробь округляется), формат — до 9 цифр с дробью до 6 знаков; ноль, минус, экспонента — «кривой» оффер (`parse_money`). `title` = `<model>` или `<name>`; если `<name>` отличается, он кладётся в `attrs["name"]`. `available` = атрибут `available` и (`<count>` не задан или > 0). `erid` берётся из query `url`, `ulp` из той же ссылки становится `destination_url`.

**Расписание и задачи** (`backend/app/workers/shop.py`, регистрация в `backend/app/workers/worker.py`):

- `shop_sync_all` — крон в `SHOP_SYNC_HOUR_UTC`:10 (дефолт 02:10 UTC). **Спит, пока выключен `SHOP_FEED_ENABLED`.** Ставит `shop_sync_store` на каждый коннектор реестра, включая выключенные (их каталог надо погасить), `_job_id` `shop_sync:{key}:{дата}`.
- `shop_sync_store` — одно снятие под Valkey-локом `shop:sync:lock:{key}` (SET NX, TTL `SYNC_LOCK_TTL_SEC` = 3600 с), таймаут задачи `SYNC_JOB_TIMEOUT_SEC` = 1800 с. Её же ставит CRM «Снять фид сейчас» (`_job_id` `shop_sync:{key}`), и этот путь мастер-флагом не гейтится.
- Порядок `sync_store`: магазин выключен окружением или в CRM → весь каталог в HIDDEN без обращения к сети. Иначе сеть и `build_products` вне транзакции, затем одна транзакция (`upsert_store` под `FOR UPDATE`, `apply_products`, запись `last_sync_stats`). После коммита: медиа-задачи новым и изменённым карточкам, перепроверка кадров, широкий логотип при смене адреса, служебное уведомление `SHOP_CATALOG_DROP` (`services/ops_notify.py`), если активных карточек стало меньше половины от прошлого снятия (`CATALOG_DROP_RATIO` = 0,5), и постановка `shop_frames_submit` при `SHOP_FRAMES_ENABLED`.
- Ошибка снятия наружу не выбрасывается: она ложится в `last_sync_stats.error` без известных секретов, до 200 символов текста. Если строки магазина ещё нет, заводится минимальная, чтобы причина была видна в CRM.

### 3.5. Нормализация: `StoreConnector`

`backend/app/shop/sync.py` (`build_products`) и `backend/app/shop/connectors/base.py`. Порядок фиксирован:

1. **Ветка** (`branch_of`). По умолчанию по корню дерева категорий: «женщинам» → `women`, «детям» → `kids`, всё прочее (мужское, спорт, дом) отбрасывается до группировки (D-0.19). Коннекторы без таких корней берут ветку из параметров (см. таблицу §3.3). Повтор оффера с тем же `id` считается один раз.
2. **Группировка**: `grouping_key` → `regroup` (склейка цветов, сейчас только O'STIN) → `product_key`.
3. **Исключения D-0.35** (`is_excluded`): сначала токены имён узлов на всём пути (`EXCLUDED_NODE_TOKENS`: белье, термобелье, бюстгальтеры, трусы, боди, корсеты, купальники, плавки, бикини), потом точные слова названия (`EXCLUDED_TITLE_TOKENS`: бюстгальтер(ы), бра, бралет(т), лиф, трусы, трусики, стринги, слипы, боди, корсет(ы), купальник(и), плавки, бикини, носки, носок, термобелье). Совпадение по токену целиком, не по префиксу. Исключения из правила — `allowed_node_names` и `allowed_title_tokens` коннектора; добавки — `extra_excluded_node_tokens` и `extra_excluded_title_tokens`.
4. **Категория** (`resolve_category`). `category_map` коннектора даёт узлу атомик, ключ группы или `None` («знаем и не импортируем»); узла в словаре нет → карточка без категории (очередь CRM). Атомик уточняется первым словом названия, известным лексикону, внутри группы узла; лексикон = `ATOMIC_LABEL_LEXICON` модерации + `SHOP_TITLE_LEXICON` + `extra_lexicon` коннектора (одна форма на два атомика — ошибка при импорте). С флагом **`title_first`** (Gate31, befree) порядок другой: узел `None` → не импортируем; иначе слово названия по всему лексикону; иначе атомик или группа узла; иначе очередь. Детская ветка O'STIN, Спортмастера и SELA переводит взрослый атомик в детский (`kids_resolution`, D-0.40: TOPS → `KIDS_TOPS`, BOTTOMS → `KIDS_BOTTOMS`, `BOTTOMS_SKIRTS` и DRESSES → `KIDS_DRESSES`, OUTERWEAR → `KIDS_OUTERWEAR`, FOOTWEAR → `KIDS_FOOTWEAR`, BAGS и ACCESSORIES → `KIDS_ACCESSORIES`, UNDERWEAR_HOME → `KIDS_CLOTHING`). Итоговые атомики `ACC_JEWELRY`, `ACC_GLASSES`, `UNDER_TIGHTS` не импортируются ни от какого магазина (`EXCLUDED_ATOMICS`, D-0.43); это правило магазинных лент, в Даром эти категории есть.
5. **Размеры** (D-0.36). Шкала — из `size_scale` итогового атомика (D-52); у атомика без оси размера (шапки, сумки) метка остаётся текстом. Без атомика: группа FOOTWEAR → SHOE, KIDS → KIDS_HEIGHT, иначе APPAREL. Таблицы соответствия у каждого коннектора свои; нераспознанная метка остаётся `size_label` без `size` — видна на экране, но не фильтруется.
6. **Цена** — минимум по доступным SKU; без SKU — цена «представителя» (доступный оффер с минимальной ценой; у O'STIN — представитель подгруппы). `old_price` — `oldprice` того же оффера, только если она больше цены; хранится, но не показывается, не входит в скор и фильтры (D-0.25, D-157).
7. **Кадры**: не больше `MAX_PICTURES` = 8 на карточку; первый оффер отдаёт все кадры, каждый следующий — по одному. `attrs.head_frames` — сколько первых кадров принадлежат цвету-представителю (для склеенных карточек).
8. **Атрибуты** (`attrs`): `branch`, `color` и `color_rgb` из `param[Цвет]`, `colors` (все цвета склейки), `materials` (по умолчанию `param[Материал]`), `season` (`param[Сезон]`), `head_frames`, у детских — `audience`: по сегменту фида у O'STIN и SELA (GIRL / BOY), по `param[Пол]` у Спортмастера (GIRL / BOY / UNISEX), у остальных не задаётся.
9. **Описание** — только через `description_of` коннектора (D-0.42): Love Republic, SELA, ЭКОНИКА, Gate31, befree; обрезка до 1500 символов (`MAX_DESCRIPTION`). У Finn Flare, O'STIN, Спортмастера, The Cultt описания нет.
10. **`content_hash`** — sha256 значимых полей карточки вместе с SKU. `legacy_keys` в хэш не входят.

### 3.6. Запись каталога и жизненный цикл карточки

`apply_products` в `backend/app/services/shop_sync_service.py`, батчи по 500 карточек в одной транзакции магазина.

**Статусы** (`ShopProductStatus`, `backend/app/models/enums.py`):

| Статус | Когда |
| --- | --- |
| `ACTIVE` | категория известна, карточка есть в снятии и в продаже |
| `UNMAPPED` | категории нет, узел в очереди CRM; дефолт колонки |
| `HIDDEN` | магазин выключен (CRM или env), узел IGNORED, карточка исключена (`exclusion_reason`) или слита при смене ключа |
| `SOLD_OUT` | распродана по фиду (`available="false"` или ни одного SKU в наличии, M10) либо два снятия подряд отсутствует в фиде |

| Ситуация в снятии | Итог |
| --- | --- |
| есть, категория есть, в продаже / распродана | ACTIVE / SOLD_OUT |
| есть, категории нет | UNMAPPED, узел PENDING |
| исключена (D-0.35, D-0.43, узел `None`, ссылка не `http(s)` → `bad_out_url_scheme`) | новая не создаётся; существующая → HIDDEN с `exclusion_reason`, CRM её не оживит |
| **нет в снятии** | `missing_streak += 1`; из ленты уходит сразу (`SHOP_FEED_HIDE_AFTER_MISSES` = 1); на втором пропуске подряд (`SOLD_OUT_AFTER_MISSES` = 2) ACTIVE/UNMAPPED → SOLD_OUT, в сохранённом штамп «РАСПРОДАНО»; вернулась → статус заново, `missing_streak = 0` |
| пустое снятие при живом каталоге | пропуски не ставятся: считается сбоем выгрузки |
| магазин выключен | весь каталог HIDDEN, снятие не применяется |

**Категория по приоритету** (`_resolve_category`): узел IGNORED → HIDDEN; MANUAL → атомик модератора, кроме карточек, чей атомик пришёл из слова названия (`category_from_title = true`); атомик дал сам узел → строка карты AUTO (создаётся или поднимается из PENDING; AUTO идёт за словарём коннектора); атомик только из слова → карточка ACTIVE, а узел остаётся PENDING; атомика нет → UNMAPPED. Ключ, которого нет в `categories`, даёт UNMAPPED (`unknown_category_key`).

**Хэш.** Совпал → меняются только `last_seen_at`, `missing_streak`, статус, категория и наличие; не совпал → все поля, upsert SKU по `external_id` (отсутствующие удаляются), пересчёт `sizes_in_stock`. Снятый фидом SKU пишется с `stock = 0` (колонки наличия у SKU нет). `sizes_in_stock` = коды `ItemSize` SKU в наличии (`stock > 0` или NULL); NULL — данных о размерах нет, `[]` — размеры есть, но в наличии ни одного.

**Смена ключа (M11).** Карточка без строки по новому ключу, но со строкой по одному из `legacy_keys`, получает эту строку (id, сердца, скипы, вещи шкафа, журнал, разметка кадров сохраняются). Несколько старых строк сливаются в старшую по id; остальные гаснут с `exclusion_reason = merged_into:<id>`.

Тем же проходом `shop_features.refresh_store_feed` пишет признаки фида для ленты (семья цвета по слову, пол детской вещи, ценовая полоса) — только расхождения (`backend/app/services/shop_features.py`). В `last_sync_stats` ложатся счётчики `SyncStats` (офферы, карточки, созданные, обновлённые, без изменений, пропавшие, дубли, статусы, `rekeyed`, `merged`, причины исключений, до 20 несматченных узлов с 3 примерами, длительность, ошибка).

### 3.7. Медиа товара

- **Превью** (`backend/app/services/shop_media.py`): задача `shop_media` в медиа-очереди `ARQ_MEDIA_QUEUE` (D-142). Снятие готовит первые `FEED_PREFETCH_FRAMES` = 3 кадра в порядке показа; остальные — по `POST /shop/products/{id}/photos` (мобилка шлёт его один раз за запуск на первый тап вперёд по фото у карточки, где кадров больше `SHOP_PREFETCH_FRAMES` = 3; `mobile/src/lib/shopCard.ts`, `components/shop/ShopSwipeDeck.tsx`). Ключ `shop/{store_id}/{product_id}/{sha256(src)[:16]}.{ext}` в публичном бакете, идемпотентно по `src`. Кадр ужимается до `IMAGE_MAX_DIMENSION` = 1200 px, скачивание с SSRF-гардом на каждом редиректе, только `image/*`, потолок `MAX_PHOTO_BYTES` = 8 МБ, до 3 параллельных скачиваний на карточку, таймаут 20 с.
- **Мёртвые кадры**: после `MEDIA_DEAD_AFTER` = 3 неудач снятие перестаёт ставить кадр в очередь; временные сбои (DNS, таймаут, 5xx) в счётчик не идут. Необработанный кадр отдаётся клиенту прямой ссылкой на CDN магазина.
- **Полоса под стеклом** (D-0.20) с 28.09 не генерируется: `SHOP_MEDIA_BANDS` = `false`.
- **ETag**: в запись кадра кладётся ETag или Last-Modified. Если фид обновил карточку без смены адресов кадров, задача с `recheck` спрашивает HEAD и перекачивает изменившийся кадр (не чаще раза в сутки на карточку).
- **Сироты** (`backend/app/services/shop_media_orphans.py`, крон 04:30 UTC): ключи `shop/<store_id>/` без ссылки из `pictures` и старше `SHOP_MEDIA_ORPHAN_GRACE_HOURS` = 24. По умолчанию только считает; удаляет при `SHOP_MEDIA_ORPHAN_DELETE` = `true`.
- **Логотип** (D-0.45, `backend/app/services/shop_logo.py`): широкий логотип из логотипа сети, ключ `shop/stores/{store_id}/…`, до 2 МБ; показывается только в шапке экрана магазина.
- **«Обработать все фото»** (D-0.48, `backend/app/services/shop_media_backfill.py`): запускается из CRM (`start` / `stop` / `resume`); крон каждые 2 минуты докладывает порцию `SHOP_MEDIA_BACKFILL_BATCH` = 100, пока медиа-очередь короче `SHOP_MEDIA_BACKFILL_QUEUE_TARGET` = 300. Курсор по id карточек, прогресс считается по `pictures`, статусы ACTIVE, UNMAPPED, SOLD_OUT; выключенный магазин ставит прогон на паузу. Мастер-флагом не гейтится.

### 3.8. Карта категорий и очередь CRM

Узел в карте — `external_category_id` = `connector.node_id(оффер)`: по умолчанию `categoryId` фида; у O'STIN `корень|товарная группа`, у Спортмастера `ветка|узел`. Уникальность — (`store_id`, `external_category_id`).

| Статус (`ShopCategoryMapStatus`) | Кто ставит | Смысл |
| --- | --- | --- |
| AUTO | снятие | атомик из словаря коннектора, идёт за словарём |
| PENDING | снятие | решения нет, карточки узла UNMAPPED, узел в очереди |
| MANUAL | модератор | сильнее словаря; не трогает карточки с атомиком из слова названия |
| IGNORED | модератор | узел не показываем, карточки HIDDEN |

CRM — `frontend-admin/src/pages/ShopStoresPage.vue` и `frontend-admin/src/pages/ShopCategoryMapPage.vue`; API — `backend/app/api/admin_shop.py`, логика — `backend/app/services/admin_shop_service.py`. Все ручки за `ModeratorUser`, кроме `PUT /admin/shop/frames` (`SuperAdminUser`); мастер-флагом `SHOP_FEED_ENABLED` раздел не гейтится. Каждое действие пишется в журнал аудита (`SHOP_STORE_TOGGLED`, `SHOP_SYNC_REQUESTED`, `SHOP_CATEGORY_DECIDED`, `SHOP_FRAMES_BUDGET`).

| Ручка | Что делает |
| --- | --- |
| `GET /admin/shop/stores` | все коннекторы реестра, включая ни разу не снимавшиеся (`enabled = null`): статус, env-выключатель, последнее снятие, счётчики по статусам, города, размер очереди, логотип, `ready_for_feed`, состояние прогона фото |
| `PATCH /admin/shop/stores/{key}` | `enabled` (сразу гасит или оживляет каталог одним UPDATE), `cities` (только города из `SUPPORTED_CITIES`, до 50), `placement` (MAIN / KIDS / BOTH), `ready_for_feed: true`. 409 — магазин ни разу не снимался, включение поверх env-выключателя, попытка снять `ready_for_feed` |
| `POST /admin/shop/stores/{key}/sync` | ручное снятие, 202; 409 — выключен окружением или снятие уже идёт; 503 — очередь не приняла |
| `POST /admin/shop/stores/{key}/media-backfill` | `start` / `stop` / `resume` прогона фото |
| `GET /admin/shop/category-map?connector_key&status&page&limit` | очередь узлов (limit до 100): путь, число карточек, до 5 примеров названий, справочник групп и атомиков для выбора |
| `PUT /admin/shop/category-map/{id}` | атомик → MANUAL, `null` → IGNORED; применяется к карточкам узла сразу: MANUAL переводит их в ACTIVE (если магазин живой, иначе HIDDEN; распроданные остаются SOLD_OUT; карточки с атомиком из слова и с `exclusion_reason` не трогаются), IGNORED — в HIDDEN |
| `GET` / `PUT /admin/shop/frames` | бюджет нейросети на порядок кадров в долларах на московские сутки: `null` — не задан, `0` — стоп, потолок 1000 |

Включение магазина из CRM (`revive_store_products`) возвращает HIDDEN-карточки: с категорией → ACTIVE, без неё → UNMAPPED, распроданные и пропавшие дважды → SOLD_OUT; карточки узлов IGNORED и с `exclusion_reason` остаются HIDDEN.

### 3.9. Выпуск магазина в ленту: три выключателя

Видимость магазина складывается через «И» (D-0.48; `shop_service._store_live_where` и `_store_live`):

| Выключатель | Где | Обратимость | Смысл |
| --- | --- | --- | --- |
| `SHOP_DISABLED_CONNECTORS` | env, ключи через запятую, без учёта регистра и пробелов | перезапуск бэка | аварийный: коннектор не трогать вовсе; из CRM не включить (409); снятие прячет каталог; нейросеть его фото не получает |
| `shop_stores.enabled` | CRM | обратимо | показывать ли прямо сейчас; выключение гасит каталог одним UPDATE |
| `shop_stores.ready_for_feed` | CRM, галка «Выпустить в ленту» | **односторонне**: 409 `shop_store_ready_is_one_way` в сервисе и триггер `shop_store_ready_one_way` в базе | можно ли показывать когда-либо; ставит человек (`ready_for_feed_at`, `ready_for_feed_by`) |

Невыпущенный магазин не виден в ленте, фильтрах, на экране магазина и в сетке; его товар по прямому id отвечает 404. Перед выпуском CRM спрашивает подтверждение и показывает, у скольких карточек кадры ещё не обработаны; жёсткого порога нет (`ShopStoresPage.vue`, `release`). Миграция `backend/alembic/versions/d1f4a7c92b60_shop_store_ready_for_feed.py` поставила `ready_for_feed` трём магазинам, чьи строки уже были в базе: Finn Flare, O'STIN, Love Republic. Какие магазины выпущены на проде сейчас, из кода не видно.

### 3.10. Порядок кадров нейросетью (D-0.46)

`backend/app/services/shop_frames.py`. Магазин часто ставит первым кадр в рост, а карточка кропит фото по верху. Нейросеть **только переставляет** кадры ленты; кропить ленту запрещено. Кроп применяется только к снимку для шкафа (§3.13).

- **Одна партия Message Batches, три вида запросов**, ответ заперт forced tool: `p{id}` — порядок кадров и флаги кадра (`view`, `item_visible`, `item_fit`, `tryon_fit`, `packshot_fit`, `other_items`), к каждому кадру прикладывается «вид на карточке» (верхние 55 %); `b{id}` — рамка вещи на кадре для шкафа (один кадр, координаты в пикселях → проценты); `a{id}` — атрибуты для ленты (цвет, принт, силуэт, стиль, тепло, пол детской вещи; только при `SHOP_ATTRS_ENABLED` и бюджете CRM > 0, D-155).
- **Что уходит**: название, ключ категории, кадры, пережатые до `SHOP_FRAMES_IMAGE_WIDTH` = 512 px; в `p{id}` ещё имя магазина. Ни ссылок, ни `erid`/`subid`, ни данных о людях (D-155). Модель `SHOP_FRAMES_MODEL` = `claude-sonnet-5`, эндпоинт `SHOP_FRAMES_ENDPOINT` = `https://api.anthropic.com`, ключ `NEURO_API_KEY`, через зарубежный egress (`foreign_client`).
- **Применение при чтении** (`ordered_pictures`): `pictures` всегда хранятся в порядке магазина; перестановка действует, пока набор `src` тот же и уверенность ≥ `SHOP_FRAMES_MIN_CONFIDENCE` = 0,6. У склеенной карточки кадры чужого цвета первыми не встают.
- **Кандидаты**: ACTIVE, магазин `enabled`, не выключен окружением, без `ai_processing_disabled`; перестановка — от 2 кадров, рамка — и для одного. Галка выпуска не нужна: кадры готовят заранее. Allowlist — `SHOP_FRAMES_STORES` (пусто = все). До `SHOP_FRAMES_MAX_ATTEMPTS` = 3 попыток на набор кадров, одна партия в полёте; в партии до `SHOP_FRAMES_MAX_PER_BATCH` = 100 перестановок и столько же рамок плюс до `SHOP_ATTRS_MAX_PER_BATCH` = 400 атрибутов; брошенной партия считается через `SHOP_FRAMES_ABANDON_AFTER_H` = 26 ч.
- **Бюджет** (`is_active`): бюджет из CRM (`money_settings`) сильнее env. Задан и > 0 — работает даже при `SHOP_FRAMES_ENABLED = false`; 0 — остановлено; не задан — по `SHOP_FRAMES_ENABLED` с потолком `SHOP_FRAMES_DAILY_CAP` = 2000 позиций в сутки. Расход считается по партиям за московские сутки. Оценки в комментариях кода: ≈ $0,0075 за позицию на 384 px и ≈ $0,012 на 512 px (`core/config.py`), «весь каталог около 74 $» (`schemas/admin_shop.py`).
- **Расписание**: `shop_frames_tick` в минуты 3, 13, 23… ставит `collect`, в первом тике часа ещё и `submit`; `submit` ставится также после снятия (при `SHOP_FRAMES_ENABLED`) и после каждой собранной партии.
- **Снос по претензии**: `python -m app.scripts.shop_features purge-store <key>` стирает порядок кадров, рамки и Sonnet-признаки магазина и ставит `ai_processing_disabled`; снимается только руками в SQL (`backend/app/scripts/shop_features.py`).

### 3.11. Видимость, карточка, экран товара и магазина, фильтры

Ранжирование, квоты, разведка и пагинация ленты — в §4. Здесь правила, общие для всех поверхностей (`backend/app/services/shop_service.py`).

**Товар виден в ленте**, если: статус ACTIVE; `available = true`; `missing_streak < SHOP_FEED_HIDE_AFTER_MISSES`; магазин выпущен, включён и не выключен окружением; `placement` подходит позиции; ветка (`attrs.branch`, без неё — по размещению) совпадает с позицией; товар не сохранён и не скрыт этим человеком. Сервер режет страницу до `SHOP_LIVE_PAGE_SIZE` = 10 (запрос `limit` 1…50, дефолт 20).

**Карточка** (`ShopProductCard`, `backend/app/schemas/shop.py`): id, название, цена (целые рубли, только финальная), кадры с метаданными (`crop` и `wardrobe` только у кадра для шкафа), магазин (id, имя бренда), `has_sizes`, метки размеров в наличии, число фото, статус, `group_key` категории, `in_wardrobe`. В ленте `explore` отмечает ε-карточку.

**Экран товара** (`GET /shop/products/{id}`): открывается для ACTIVE и SOLD_OUT у живого магазина, иначе 404. Сверх карточки: SKU (`size_label`, `size`, `stock`, `price`), `vendor`, `attrs` (материалы, сезон, цвет, цвета), описание, `ad_mark_text`, `erid` (товара или магазина), магазин с юрлицом, ИНН, сайтом и строкой условий «Продавец и условия покупки на сайте магазина» (`STORE_CONDITIONS_TEXT`), `destination_host`. У магазина без размеров мобилка пишет «Размеры на сайте магазина» (`SHOP_COPY.sizesOnSite`).

**Экран магазина** (`GET /shop/stores/{id}?cursor&limit`, limit до 60, дефолт 30): шапка (имя бренда, юрлицо, ИНН, сайт, широкий логотип, строка условий, `cities`), число ACTIVE-товаров в продаже и сетка тех же карточек, keyset по id от новых.

**Фильтры** (`GET /shop/filters?position`): категории, размеры (коды SKU в наличии), магазины — по видимому каталогу позиции без личных исключений; пресеты цены 2 000 / 5 000 / 10 000 ₽ (`PRICE_PRESETS`); `only.my_size` — есть ли в позиции хоть один товар с размерами. Фильтра «Со скидкой» нет. **«Мой размер»** (D-162, `_size_filter`) прячет только точный промах: `sizes_in_stock IS NULL` проходит, `[]` не проходит, по каждой шкале с выбранным размером товар с размерами этой шкалы обязан иметь выбранный. Поэтому товары Love Republic, SELA, O'STIN, befree проходят при любом размере. Своего размера в профиле нет: мобилка присылает выбранные чипы, чип «Мой размер» появляется после выбора размера (`ShopFilterSheet.tsx`).

**Анти-DoS** (`backend/app/core/ratelimit.py`, фиксированные окна на человека и действие): `GET /shop/feed` — `SHOP_FEED_RATE_PER_MIN` = 120 и `SHOP_FEED_RATE_PER_DAY` = 5000; `favorite`, `skip`, `out`, `wardrobe`, `photos` — `SHOP_ACTION_RATE_PER_MIN` = 60 и `SHOP_ACTION_RATE_PER_DAY` = 1500 каждое. Упавший Valkey лимитер пропускает.

### 3.12. Закладки, скрытие, избранное

- **Сохранить** (`favorite_add`): только ACTIVE (распроданный — 422 `sold_out`, невидимый — 404), идемпотентно, `saved_price` = цена на момент сохранения; ответ — `unseen_count`. **Убрать** (`favorite_remove`) — идемпотентно, без лимитера.
- **Скрыть** (`skip`): upsert `until = now + SHOP_SKIP_DAYS`, повтор сдвигает срок и `created_at`; `filtered` — скип под активным фильтром. Истёкшие строки не чистятся; строки `shop_swipes_left` удаляет только проход удалённых аккаунтов после 30-дневного окна (`purge_deleted_user_signals`, `backend/app/workers/retention.py`).
- **Избранное одним списком**: `GET /favorites/all` склеивает вещи Даром и товары по времени сохранения; товары добавляются только при `SHOP_FEED_ENABLED`. У товара: `saved_price`, `current_price`, `price_drop` = `saved − current`, если > 0 (чип «Дешевле на N ₽»), `sold_out` = не ACTIVE или магазин не живой (штамп «РАСПРОДАНО»), `seen`. Распроданное и скрытое из списка не выпадает (`shop_service.list_saved`).
- **Счётчик на сердце** (D-0.21): `GET /favorites/unseen` считает только сохранённые товары с `seen_at IS NULL`; вещи Даром в него не входят. `POST /favorites/seen` гасит всем разом. При выключенном Shop счётчик 0 (`backend/app/api/favorites.py`).
- **«Корзина»**: в коде есть только вымышленное превью слоя Shop в избранном (`components/favorites/ShopPreview.tsx`, строки `cartTray`/`shopCard` в `FavoritesTray.tsx`), и оно выключено константой `SHOP_PREVIEW = false` (`mobile/src/lib/favoritesLayout.ts`). Лоток «Свопы» относится к сделкам Даром (§6).

### 3.13. Товар в гардероб (D-0.47)

`POST /shop/products/{id}/wardrobe` (только `ActiveUser`, требует `WARDROBE_ENABLED`; дефолт `false`) кладёт в шкаф снимок кадра товара до покупки; `DELETE` убирает (идемпотентно). Добавить можно только ACTIVE-товар (`load_addable`: распроданный — 422 `sold_out`). Идемпотентность держит advisory-лок по пользователю и партиальный уникальный индекс `uq_wardrobe_user_shop_product` (`backend/app/services/wardrobe_service.py`, `add_shop_product`).

- **Какой кадр** (`shop_frames.wardrobe_frame`): лучший `packshot_fit ≥ 2`, иначе лучший `tryon_fit ≥ 1`, иначе первый в порядке показа. Если у этого кадра есть рамка вещи, снимок режется по ней с отступом `SHOP_FRAMES_CROP_PAD` = 0,08 от размера рамки; лента этого кропа не видит.
- **Деньги**: если кадр не пэкшот, воркер заплатит fashn за пэкшот; такая постановка идёт с задержкой `WARDROBE_FEED_BG_DELAY_SEC` = 6 с и списывает общий с импортом из ленты бакет `WARDROBE_FEED_ADDS_MAX_PER_DAY` = 20 в сутки. Бесплатный путь (кадр уже пэкшот) — свой бакет `WARDROBE_SHOP_ADDS_MAX_PER_DAY` = 20 (`backend/app/core/ratelimit.py`, `enforce_wardrobe_shop_quota`). Подробности шкафа — §8.
- В ответах ленты, сетки, товара и избранного `in_wardrobe` считается одним запросом на страницу; при выключенном `WARDROBE_ENABLED` всегда `false`.

### 3.14. Переход в магазин

**Откуда ссылка.** `out_url` карточки — `url` оффера из YML Admitad, уже партнёрская, с `erid` в query и страницей товара в `ulp`; мы её не собираем и трекинговый домен не переписываем (`networks/admitad.py`, `shop_service.build_out_url`). У SKU своя ссылка там, где оффер = размер (Finn Flare, Gate31); у остальных SKU несут ссылку оффера. Ссылка не `http(s)` при снятии гасит карточку (`bad_out_url_scheme`).

**`POST /shop/products/{id}/out` {`sku_id?`}** (`backend/app/api/shop.py`, `shop_service.out`):

1. Товар ACTIVE или SOLD_OUT у живого магазина, иначе 404; чужой `sku_id` — 404 «Размер не найден».
2. `build_out_url`: если в ссылке есть плейсхолдер `{subid}`, он заменяется (коннекторы его не ставят); иначе для Admitad существующий `subid=` в query заменяется или дописывается. Итог не `http(s)` → 404.
3. Пишется `ShopOutClick(product_id, sku_id, subid)` и событие `shop_out` (`session_id` = subid, `store_id`, `sku`, `in_wardrobe`; `product_id` только если товара нет в шкафу). Коммит.
4. **Отдельной транзакцией** — `ShopOutIntent`: `user_id`, `product_token` = HMAC-SHA256 пары (человек, товар) на ключе, выведенном из `JWT_SECRET`, `store_id`, снимок `category_key`, `created_at` огрублён до суток UTC, случайный 63-битный id. Ни одна строка не содержит одновременно `user_id` и `subid` (D-60; `backend/app/models/shop_out_intent.py`, тест `backend/tests/test_shop_intents_d60.py`).
5. После коммитов — эфемерный счётчик ухода в Valkey для живого профиля без `product_id` (только при `FEED_SIGNALS_ENABLED` и `SHOP_OUT_COUNTER_ENABLED`; срок — `EXPIREAT` на второй границе сетки `SHOP_OUT_COUNTER_TTL_SEC` = 1800 с, то есть 30–60 мин; `shop_signal_service.bump_out`). Ответ — `{url}`.

**`subid`** = `analytics.session_hash(bearer)`: первые 16 hex от sha256 access-токена; живёт, пока живёт токен (`ACCESS_TOKEN_TTL_MIN` = 30); никогда не `user_id`. В `shop_out_clicks` `subid` обнуляется через `ANALYTICS_SESSION_RETENTION_DAYS` = 365 дней, строка остаётся для сверки с кабинетом сети. `shop_out_intents` живут `SHOP_INTENT_RETENTION_DAYS` = 120 дней и удаляются сразу при удалении аккаунта (`backend/app/services/account_service.py`, `backend/app/workers/retention.py`).

**Клиент** (`goOut` в `mobile/src/screens/shop/ShopProductScreen.tsx`): получает ссылку, повторно проверяет `http(s)`, открывает `Linking.openURL` во внешнем браузере, затем шлёт событие AppMetrica `shop_out` (D-165), сохраняет товар, если он не был сохранён, и делает шаг назад по стеку (`nav.goBack()`: из ленты — к ленте, из сетки магазина — к магазину). Любая ошибка — тост «Не получилось открыть. Попробуй ещё раз.» (`SHOP_COPY.openFailed`); перехода по прямому URL без атрибуции нет.

### 3.15. Маркировка рекламы (D-0.31)

- На экране товара под кнопкой «В магазин» одна строка (`adMarkLine`, `mobile/src/lib/shopScreen.ts`): готовый `ad_mark_text` магазина, если он есть (у Admitad его нет), иначе «Реклама · <юрлицо или имя магазина> · erid <…>». Долгое нажатие копирует erid.
- `erid` — из query партнёрской ссылки оффера; на экран уходит `erid` товара или `erid_default` магазина (у Admitad всегда NULL).
- В карточке ленты пометки нет. На экране магазина — «юрлицо · ИНН» и строка условий (`ShopStoreScreen.tsx`).

### 3.16. Флаги и дефолты

Дефолты — `backend/app/core/config.py` (`get_settings()` кэшируется: смена env доезжает перезапуском процесса). Env бэка и воркера на проде раздельный (§2): всё, что читает воркер (снятие, кадры, медиа, `ADMITAD_*`), должно быть и в его окружении.

| Флаг | Дефолт | Что за ним |
| --- | --- | --- |
| `SHOP_FEED_ENABLED` | `false` | мастер: все `/shop/*` → 404, ночное снятие спит, товары в избранном и счётчик выключены, онбординг v2 и позиции `main`/`kids` недоступны. CRM и ручное снятие не гейтятся |
| `SHOP_DISABLED_CONNECTORS` | `""` | аварийный выключатель коннекторов |
| `SHOP_SYNC_HOUR_UTC` | `2` | час ночного снятия (минута 10) |
| `SHOP_FEED_HIDE_AFTER_MISSES` | `1` (1…2) | пропусков до ухода из ленты |
| `ADMITAD_CLIENT_ID` / `ADMITAD_CLIENT_SECRET` / `ADMITAD_WEBSITE_ID` | `""` / `""` / `0` | креды; без любого из трёх снятие падает с `NetworkNotConfigured` |
| `SHOP_FRAMES_ENABLED` | `false` | прогон кадров без бюджета в CRM |
| `SHOP_FRAMES_MODEL` / `SHOP_FRAMES_ENDPOINT` / `SHOP_FRAMES_STORES` | `claude-sonnet-5` / `https://api.anthropic.com` / `""` | модель, эндпоинт, allowlist |
| `SHOP_FRAMES_MAX_PER_BATCH` / `SHOP_FRAMES_DAILY_CAP` | `100` / `2000` | партия, потолок позиций в сутки без бюджета |
| `SHOP_FRAMES_MIN_CONFIDENCE` / `_MAX_ATTEMPTS` / `_IMAGE_WIDTH` / `_MAX_FRAMES` / `_CROP_PAD` / `_ABANDON_AFTER_H` | `0.6` / `3` / `512` / `8` / `0.08` / `26` | порог, попытки, ширина кадра, кадров на позицию, отступ кропа для шкафа, срок партии |
| `SHOP_ATTRS_ENABLED` / `SHOP_ATTRS_DISABLED_STORES` / `SHOP_ATTRS_MAX_PER_BATCH` | `false` / `""` / `400` | атрибуты от Sonnet |
| `SHOP_ATTRS_STORE_PRIORITY` | `admitad_sela,admitad_love_republic,admitad_ostin` | очередь атрибутов |
| `SHOP_COLOR_FEED_FALLBACK` | `true` | цвет из слова фида, пока Sonnet не разметил |
| `SHOP_MEDIA_BANDS` / `SHOP_MEDIA_ORPHAN_DELETE` / `SHOP_MEDIA_ORPHAN_GRACE_HOURS` | `false` / `false` / `24` | полоса под стеклом; удаление сирот; окно |
| `SHOP_MEDIA_BACKFILL_QUEUE_TARGET` / `SHOP_MEDIA_BACKFILL_BATCH` | `300` / `100` | пейсинг прогона фото |
| `SHOP_SKIP_DAYS` | `7` | срок скрытия |
| `SHOP_OUT_COUNTER_ENABLED` / `SHOP_OUT_COUNTER_TTL_SEC` / `SHOP_INTENT_RETENTION_DAYS` | `true` / `1800` / `120` | эфемерный счётчик ухода; хранение намерений |
| `SHOP_ACTION_RATE_PER_MIN` / `_PER_DAY` | `60` / `1500` | анти-DoS записи |
| `SHOP_FEED_RATE_PER_MIN` / `_PER_DAY` | `120` / `5000` | анти-DoS чтения ленты |
| `SHOP_LIVE_PAGE_SIZE` | `10` | страница ленты |
| `FEED_SIGNALS_ENABLED` | `false` | общий с Даром мастер сбора сигналов: журнал решений и живой профиль (§4) |

Флаги ранжирования Shop (`SHOP_PROFILE_V2`, `SHOP_SOFT_QUOTA`, `SHOP_EXPLORE_EPSILON`, `SHOP_SMART_EXPLORE`, веса `SHOP_W_*`, квоты `SHOP_STORE_*`) — в §4.

Не env, а данные CRM: `shop_stores.enabled`, `ready_for_feed`, `placement`, `cities`; бюджет кадров в `money_settings`. `ai_processing_disabled` — тоже данные, но из CRM не правится (скрипт `purge-store` и SQL, §3.10).

Мобилка, константы, едущие по OTA: `SHOP_FEED_RELEASE = true` (`mobile/src/lib/shopFeed.ts`; по комментарию поднят 2026-09-28 по команде владельца), дев-переключатель `EXPO_PUBLIC_SHOP_FEED=1` только в `__DEV__`; `FAVORITES_TRAY = true`, `SHOP_PREVIEW = false` (`mobile/src/lib/favoritesLayout.ts`); `SHOP_PREFETCH_FRAMES = 3` (`mobile/src/lib/shopCard.ts`).

**О проде — только датированные записи, не код:**

- 23.09, `docs/research/shop-transition-2026-09-18/00-roadmap.md` §7 п. 6: со слов владельца `FEED_SIGNALS_ENABLED` и `FEED_DECK_ENABLED` на проде `true`.
- 24.09, тот же роадмап §7: бэк Shop в `main`, `SHOP_FEED_ENABLED` держать `false` до OTA.
- 29.09, D-167: Zarina на проде не включалась.
- Датированной записи о включении `SHOP_FEED_ENABLED` на проде в `docs/DECISIONS.md` и `docs/operations/` нет; `docs/operations/feed-v2-rollout.md` описывает включение как шаг «затем `SHOP_FEED_ENABLED=true` и OTA».

### 3.17. Явное закрытие частых галлюцинаций

- **Заказа, корзины, оплаты и баллов в Shop нет.** Покупка только на сайте магазина. «Корзина» в коде — вымышленное превью за `SHOP_PREVIEW = false`. Товары не участвуют в экономике баллов (§5) и механике сделок (§6).
- **GdeSlon и Zarina удалены** (D-167): адаптера `networks/gdeslon.py` и коннектора `gdeslon_zarina` нет, сеть одна — Admitad. Значение `GDESLON` осталось только в PG-enum.
- **Ссылки на товары не собираются нами.** `out_url` — `url` оффера из фида Admitad как есть; генератор диплинков не вызывается (scope `deeplink_generator` запрашивается, но не используется), API товаров Admitad не используется. Мы только дописываем `subid`.
- **Единого трекингового домена нет**: домен ссылки — тот, что в фиде конкретной программы; код его не подставляет и не проверяет. Какие домены у каких программ, по коду не установить.
- **У befree размеров нет** (`has_sizes = False`): в фиде размер один на цвет и не является набором; на карточке «Размеры на сайте магазина». Также без размеров O'STIN, Love Republic, SELA; у The Cultt размер есть только у обуви.
- **SWAP Kids — не отдельный набор магазинов, а ветка `kids`** магазинов с размещением KIDS или BOTH. По реестру BOTH стоит у O'STIN, Спортмастера и SELA, KIDS — ни у кого. Детские вещи Finn Flare в Kids не показываются.
- **Мужского нет**: мужская ветка отбрасывается коннектором (D-0.19), фильтра по полу нет.
- **Нейросеть не кропит ленту**: она только переставляет кадры; кроп есть только у снимка в шкаф. Модель — Sonnet 5, не Haiku.
- **Скидок в Shop нет**: `old_price` хранится, но не показывается, не входит в скор и фильтры; фильтра «Со скидкой» нет (D-0.25, D-157).
- **«Реклама · erid» только на экране товара**, не на карточке ленты (D-0.31).
- **`user_id` в партнёрскую ссылку не уходит**: `subid` = хэш access-токена, в журнале уходов нет `user_id`, в намерениях нет `subid`.
- **Каталог не живой**: снятие раз в сутки; наличие и цена — по последнему фиду. Товар, пропавший из фида, уходит из ленты после первого пропуска и становится SOLD_OUT на втором.
- **Выпуск магазина необратим**: убрать магазин из ленты можно только `enabled = false` или env-выключателем, не снятием галки.
- **Свайп влево в Shop скрывает на 7 дней**, а не навсегда; свайп вправо — бесплатная закладка без холда и без корешка заявки.
- **«Мой размер» не прячет товары без данных о размерах** (D-162).
- **Перехода по прямому URL при сбое нет**: ошибка ухода — тост.
- **CRM магазинов не гейтится `SHOP_FEED_ENABLED`**: снятие, решения по узлам, прогон фото и кадры готовятся при выключенной ленте.

### 3.18. Где решения и комментарии расходятся с кодом

- D-0.10 (роадмап §0): «сбой диплинка → переход по прямому url без атрибуции». В коде фолбэка нет, ошибка ухода показывается тостом (`ShopProductScreen.tsx`, `goOut`).
- D-0.1 говорит «уход по диплинку»; в коде ссылка берётся из фида, диплинк-генератор не вызывается. Комментарий к `admitad_website_id` в `core/config.py` про подстановку в диплинк устарел: id площадки используется только в запросе карточки программы.
- D-0.21: счётчик на сердце описан как «сохранённые свайпом и события сделок»; код считает только несмотренные сохранённые товары (`/favorites/unseen`).
- D-0.12 (порог флипа дефолта на SWAP Shop: 200 товаров и два магазина) в коде не реализован: при `SHOP_FEED` позиция по умолчанию `main` без порогов (`defaultFeedPosition`).
- D-0.25 упоминает фильтр «Со скидкой»; его нет, решение заменено D-157.
- D-0.28 ставит цель «видеть, что вещь можно забрать в магазине своего города»; в коде `cities` используется только как штраф в ранжировании (город человека не в списке непустых городов магазина → −`SHOP_W_CITY`, `services/shop_profile.py`) и отдаётся в ответе `GET /shop/stores/{id}`, но мобилка его не показывает (`ShopStoreScreen.tsx`).
- Докстринг `shop_frames.py` и комментарий к `shop_frames_enabled` в `core/config.py` говорят «Claude Haiku», докстринг считает ≈ 300 токенов на кадр (так было на 384 px); дефолт — `claude-sonnet-5` и 512 px.
- Докстринг `shop_service.build_out_url` говорит, что плейсхолдер `{subid}` «ставит коннектор»; ни один коннектор его не ставит.
- `models/shop.py` описывает `out_url` «с плейсхолдером subid»; коннекторы плейсхолдер не ставят. `ports.py`, `dto.py`, `models/shop.py` и комментарий к `SHOP_ATTRS_STORE_PRIORITY` ещё упоминают GdeSlon и Zarina.
- Комментарий к `shop_soft_quota` в `core/config.py` говорит о свежести 20 вместо 35; дефолт `SHOP_LIVE_W_FRESH` = 0 (D-163).
- `registry.enabled_connectors` входит в `ShopPackage`, но крон его не зовёт: выключенные коннекторы гасятся внутри `sync_store`.

---

## 4. Ленты и ранжирование

> Источник (сверено с кодом 2026-09-29). Бэкенд, пути от `backend/app/`: `api/items.py` (`GET /items/feed`, функция `feed`), `services/feed_ranking.py` (intrinsic-скор, чистые функции), `workers/feed_ranking.py` (5-минутный крон и ночной пересчёт счётчиков), `services/feed_deck.py` (персональная колода Даром), `services/feed_profile.py` (живой профиль), `services/feed_log.py` (лог выдачи и холдаут), `services/feed_signal_service.py` и `api/swipes.py` (сигналы Даром), `services/shop_service.py` (`feed`), `services/shop_profile.py`, `services/shop_signal_service.py`, `api/shop.py`, `workers/feed_signals.py` (ночной вкус, подложка профиля, COEC, ретеншн сырья), `services/geo.py`, `services/onboarding_service.py` (позиция ленты), `core/config.py` (все веса, пороги и флаги). Мобилка, пути от `mobile/src/`: `screens/feed/FeedScreen.tsx`, `components/feed/SwipeDeck.tsx`, `screens/shop/ShopFeedScreen.tsx`, `components/shop/ShopSwipeDeck.tsx`, `lib/shopFeed.ts`, `lib/feedPaging.ts`, `lib/deckTail.ts`, `lib/feedSignals.ts`, `lib/wornFilter.ts`, `store/feedMode.ts`, `store/feedModeSync.ts`, `store/shopAvailability.ts`, `api/items.ts`, `api/shop.ts`.
>
> Все числа ниже — дефолты из `core/config.py` (имя параметра в скобках; env-имя = то же имя в верхнем регистре). Прод-значения из кода не видны. Единственная датированная запись о прод-флагах ленты: владелец 23.09 — `FEED_SIGNALS_ENABLED`, `FEED_DECK_ENABLED`, `FEED_DECK_SHADOW` = `true` (`docs/research/shop-transition-2026-09-18/21-feed-personalisation.md` §0). Записи о прод-значениях `SHOP_FEED_ENABLED`, `FEED_PROFILE_V2` и прочих флагов волн C–E нет.
>
> Сквозные правила: «лучшее сверху, хлам вниз» и «не скрывать, а сортировать» (алгоритмы только переставляют; скрывают лишь явные фильтры человека, исключения своего/свайпнутого/заблокированного и автоскрытие §4.6 — перевод в ручную модерацию при дефекте или жалобе). Скор, ранг, счётчики отказов и поведенческие метрики наружу не отдаются ни в одной ручке (ux hard-rule: в `FeedItemRead` и `ShopFeedCard` таких полей нет).

### 4.1. Три позиции ленты: `main` | `kids` | `free`

| Позиция | Имя в UI | Что за ней | Экран |
|---|---|---|---|
| `main` | SWAP Shop | лента магазинов, `GET /shop/feed?position=main` (§4.12) | `ShopFeedScreen` |
| `kids` | SWAP Kids | детское из магазинов, `GET /shop/feed?position=kids` (§4.13) | `ShopFeedScreen` |
| `free` | SWAP Даром | вещи людей даром, `GET /items/feed` (§4.2–4.9) | `FreeFeedScreen` |

- **Мобилка.** Тип `FeedPosition = 'main' | 'kids' | 'free'`, порядок в шторке выбора ленты Shop · Kids · Даром (`lib/shopFeed.ts`, `components/feed/KidsLayerSheet.tsx`, имена — `lib/layerWordmark.ts`). Флаг `SHOP_FEED_RELEASE = true` — литерал в `lib/shopFeed.ts`, по комментарию поднят 2026-09-28 по команде владельца; дев-переключатель `EXPO_PUBLIC_SHOP_FEED=1` работает только в `__DEV__`.
- **Развилка.** `FeedScreen`: если `SHOP_FEED` и `useShopLive()` и позиция не `free` → `ShopFeedScreen`, иначе лента Даром. `useShopLive()` = флаг клиента поднят И сервер не ответил на `/shop/*` 404 `not_found` (`store/shopAvailability.ts`). После такого 404 приложение живёт «без Shop» до следующего пробника на выходе на передний план: `kids` становится детским режимом Даром, `main` — всей лентой Даром; позиция на диске и сервере не меняется.
- **Дефолт на клиенте:** `main` при `SHOP_FEED`, иначе `free` (`defaultFeedPosition`). Диск: ключ `swap.feedMode.position` + прежний булев `swap.feedMode.kids` для отката OTA (`store/feedMode.ts`).
- **Сервер.** Колонка `users.feed_position` (`String(8)`, default `free`, `models/user.py`). `GET /users/me/feed-position` и поле `feed_position` в `GET /users/me` отдают нормализованное значение: при `SHOP_FEED_ENABLED=false` всегда `free` (`onboarding_service.visible_feed_position`). `PUT /users/me/feed-position {position}` при выключенном Shop принимает только `free`, иначе 422 `shop_disabled` (`set_feed_position`). Колонка при выключении флага не трогается.
- **Синхронизация** (`store/feedModeSync.ts`, ставится только при `SHOP_FEED`): ответ `/users/me` перекрывает диск, но не выбор человека в текущей сессии; каждая реальная смена позиции уходит `PUT` fire-and-forget. Завершение онбординга v2 ставит `main` (`screens/onboarding/OnboardingV2Screen.tsx`, `finish`). Онбординг v2 требуется только при `SHOP_FEED_ENABLED` (`onboarding_service.required`).
- **Бар.** На `main` и `kids` нет слота и диска «Отдать» (`barLayout`, D-0.2 / D-0.18); исключение — вкладка «Гардероб», там диск есть без слота.
- **Детское в Даром** (H7): при живом Shop детское от людей — не позиция, а чип «Детское» в шторке фильтров Даром (пара «Вся лента» / «Детское», `components/feed/FeedFilterSheet.tsx`), запрос с `groups=KIDS`, позиция остаётся `free`. Без Shop детское остаётся режимом, как до эпика (чип подписан «SWAP Kids · детское»).

### 4.2. Лента Даром: порядок обработки `GET /items/feed`

Параметры: `cursor: int` (id последней карточки), `limit` (дефолт 20), `category_ids[]`, `groups[]` (D-44), `conditions[]`, `sizes[]` (D-52), `include_worn: bool`, `keep[]` (курсор решения, §4.7). Ответ — голый `list[FeedItemRead]` плюс заголовки `X-Feed-Decision` / `X-Feed-Replace` на deck-ветке.

1. **Потолок чтения** `enforce_feed_read`: 120 в минуту и 5000 в сутки на человека (`feed_read_rate_per_min` / `_per_day`), фиксированные окна `rl:feed:min|day:{uid}` (`core/ratelimit.py`, `enforce_fixed`). Без флага. Упавший Valkey лимитер пропускает с warning, 429 отдаётся честно.
2. **`limit`** зажимается в 1..50, затем режется до `feed_live_page_size` = 10 (0 — без обрезки). Мобилка просит 20 (`api/items.ts`), фактическая страница — 10.
3. Каждый массив фильтров обрезается до 50 значений (`_MAX_FILTER_VALUES`, QS-L10), `keep` — до 4 (`_MAX_KEEP`).
4. `districts = feed_districts(user.district)`; пусто → `[]` (§4.4).
5. Жёсткий фильтр `base_where` (§4.3).
6. **Ветка.** `feed_deck_enabled=true` → колода (`feed_deck.serve_page`, §4.7–4.8); `serve_page` вернул `None` (Valkey недоступен) → legacy. Иначе legacy (§4.9): при `feed_ranking_enabled=true` keyset по `feed_score`, при `false` хронология `id DESC`.
7. **Shadow** (`feed_deck_shadow=true` И колода выключена И первая страница): колода собирается и пишется в Valkey, отдаётся legacy-ответ, в лог — строка `feed-deck shadow: … overlap@20=…`. При включённой колоде флаг ничего не делает.
8. **Буфер показов:** если ранжирование или колода отдали строки — best-effort `HINCRBY feed:impressions:pending {id} 1` по отданным карточкам (при курсоре решения — только по впервые отданным в этой сессии колоды, §4.7).
9. Первая страница (`cursor is None`) → серверное событие `feed_loaded` с `props.feed_mode` = `kids`, если `groups == ['KIDS']`, иначе `all` (D-60).
10. Пилюли владелиц — одним запросом по странице; у `public_hidden` поля владелицы `None`.

### 4.3. Жёсткий фильтр (`base_where` в `api/items.py`)

| Условие | Смысл |
|---|---|
| `Item.status == ACTIVE` | только прошедшее модерацию и не в живой заявке/сделке: `PENDING_ACCEPTANCE`, `RESERVED`, `NEEDS_REVIEW` и прочие отсекаются статусом |
| `Item.owner_id != user.id` | не своя вещь |
| `Item.district IN districts` | город зрителя (§4.4) |
| `~EXISTS SwipeLeft(user, item)` | не свайпнута влево. Строки `swipe_lefts` физически удаляются через `swipe_left_retention_days` = 7 дней (`workers/retention.py`, `cleanup_swipe_lefts`), после этого вещь может вернуться. Вернуть раньше можно вручную — «Пропущенные» (`POST /swipes/missed/{id}/reclaim`, окно `swipe_missed_window_hours` = 72, список до `swipe_missed_max` = 10) |
| `~EXISTS Favorite(user, item)` | своё избранное из своей ленты уходит (D-90, 2026-08-13). У других смотрящих вещь остаётся. Снятие лайка возвращает её |
| `~pair_blocked_clause` | блокировка пары в любую сторону, молча (D-63) |
| `~owner_deleted_clause` | владелица не удалила аккаунт (B-85) |
| `category_ids`, `groups`, `conditions`, `sizes` | явные фильтры — аддитивные AND-условия, из скоупа не выводят (D-42/D-44/D-52; размеры — OR внутри) |
| `Category.group_key != 'KIDS'`, если `groups` не передан | детское не смешано с общей лентой (D-58); любой явный `groups` снимает исключение |
| только legacy: `Item.id NOT IN shown_explore` и FAIR-гейт | §4.9 |

Мобильная шторка Даром (`FeedFilterSheet`): категории (вариант H: группа разворачивается в id своих атомиков и уходит `category_ids`), «Состояние» single-select без чипа FAIR, размеры multi-select, чип «Детское» (`groups=KIDS`), тумблер «Показывать и вещи с историей» — только если `UserRead.feed_worn_filter_supported` (§4.7).

### 4.4. Гео: лента по городу

- Гранулярность — **город** (B-46). `User.district` хранит название города: ближайший центроид из `CITY_CENTERS` в пределах `_CITY_MATCH_KM` = 120 км (`resolve_city`) либо ручной выбор; `PATCH /users/me` принимает только значения из `SUPPORTED_CITIES` — 31 город (топ-30 РФ + Сочи) (`services/geo.py`, `api/users.py`).
- `feed_districts(district)` = `[district, *соседи из _ADJACENCY]`. `_ADJACENCY` содержит три района Москвы и «спит»: название города кольца соседей не имеет, поэтому на деле всегда `[город]`. Нет города → пустая лента.
- На карточке вместо координат — `distance_bucket`: `own` (тот же `district`) или `neighbor`; `lat`/`lon` в `FeedItemRead` нет. При городской гранулярности все карточки ленты — `own`.
- Индексы: `ix_items_feed_score_active (district, feed_score DESC, id DESC) WHERE status='ACTIVE'` и прежний `ix_items_feed_active (district, id DESC) WHERE ACTIVE` (`models/item.py`).
- Лента Shop гео-фильтра не имеет (§4.12, только слагаемое города).

### 4.5. Intrinsic `Item.feed_score` и его пересчёт

`feed_score` (Float) — одинаков для всех зрителей, основа обеих формул колоды и legacy. Модель — points-budget: каждый сигнал ограничен и умножен на вес (`services/feed_ranking.compute_feed_score`).

| Слагаемое | Формула | Параметры |
|---|---|---|
| Свежесть | `+35 · 2^(−age_h/30)`, `age_h` от `activated_at` | `feed_w_fresh` 35, `feed_fresh_halflife_h` 30 |
| Сезон | `−100`, если группа/атомик сильно не в сезоне: `SWIMWEAR` в X–IV; `OUTERWEAR` и атомик `KIDS_OUTERWEAR` в VI–VIII | `feed_w_season` 100; таблицы `_OFF_SEASON_MONTHS`, `_OFF_SEASON_ATOMS` |
| Состояние | NEW +15, LIKE_NEW +10, GOOD 0, FAIR −30 | `feed_cond_new` / `_like_new` / `_fair` |
| Презентация фото | `+15 · presentation_quality` (клип 0..1), NULL → 0 | `feed_w_photo` 15 |
| Спрос, лайк | `+10 · min(shrunk/0.35, 1)`, `shrunk = (favorite_count + 3)/(D + 3 + 17)` | `feed_w_fav` 10, `feed_fav_prior_alpha/beta` 3/17, `feed_fav_saturation` 0.35 |
| Спрос, заявка | `+15 · min(shrunk/0.08, 1)`, `shrunk = (request_count + 0.6)/(D + 0.6 + 14.4)` | `feed_w_req` 15, α 0.6, β 14.4, `feed_req_saturation` 0.08 |
| Отказы | только при `D_crowd ≥ 20`: `−40 · min(excess/0.5, 1)`, `excess = max(WLB − base, 0)/(1 − base)`, WLB — Wilson-95 % (z = 1.96) по `(left_count, D_crowd)` | `feed_w_rej` 40, `feed_rej_min_impressions` 20, `feed_rej_saturation` 0.5 |
| Репутация отдающей | только при `deal_denom ≥ 3`: `+10 · ((rating − 1)/4) · deals/(deals + 3)` | `feed_w_rep` 10, `feed_rep_min_deals` 3 |
| Застой | `−30 · ramp`, линейно 0 при 72 ч → 1 при 168 ч | `feed_w_stale` 30, `feed_stale_start_h` 72, `feed_stale_full_h` 168 |
| Фрод | `−15`, пока `owner.banned_until > now` | `feed_fraud_penalty` 15 |

Детали, которые легко перепутать:

- **Знаменатели — решения, а не показы (M6, аудит 25.09).** `D = seen_denominator(решения, favorite_count, left_count) = max(решения, favorite_count + left_count)`, где «решения» — строки `item_interactions` с исходом FAVORITE/SKIP по вещи. `D_crowd` — то же, но решения только после `feed_reset_at`, и лайки в нижнюю границу не идут, если сброс был. Строки `item_interactions` пишутся только при `FEED_SIGNALS_ENABLED` (§4.10); без них знаменатель — сумма счётчиков. `Item.impressions` (отдано карточек) в скоре не участвует — только потолок ε-разведки.
- **База отказов пула:** `base = (Σ left_count + 0.80·200)/(Σ D_crowd + 200)` по всем ACTIVE (`feed_rej_baseline_prior` 0.80, `feed_rej_baseline_strength` 200). Обычная для колоды доля «мимо» штрафа не даёт.
- `deal_denom` — число сделок владелицы (любой стороной), дошедших до `accepted_at` (D-13). Гейт по числу сделок, не по `rating`: до первой сделки `rating` = 5.0.
- **Сид при активации.** Первый переход в ACTIVE ставит `feed_score = 35 + condition_offset + photo_term` (`models/lifecycle.py` `_stamp_lifecycle` → `feed_ranking.freshness_seed`); каждый вход в ACTIVE ставит `reactivated_at` (окно вливания в колоду, L26). `activated_at` ставится один раз.
- **Единственный регулярный писатель** — ARQ-крон `recompute_feed_scores` каждые 5 минут (`workers/worker.py`), одна транзакция: (1) `flush_impressions` — `RENAME feed:impressions:pending → flushing`, построчный `UPDATE impressions += delta`; (2) решения по ACTIVE одним запросом; (3) `autohide_rejected` (§4.6); (4) `rescore` — bulk-UPDATE `feed_score` всех ACTIVE. Возвращает `{impressions_flushed, auto_hidden, scored}`.
- Фора новизны `explore_rebate` из первой редакции спеки **не построена**.

### 4.6. Автоскрытие, счётчики, жалобы

- **Автоскрытие** (`workers/feed_ranking.autohide_rejected`, в том же кроне): ACTIVE → `NEEDS_REVIEW`, если ВСЁ сразу: `D_crowd ≥ 20`; `left_count ≥ 8` (`feed_autohide_min_unique`); `WLB(left_count, D_crowd) ≥ max(0.60, base + 0.5·(1 − base))` (`feed_autohide_wlb`, `feed_autohide_excess`); и есть предметный признак — непустые `defect_flags` от нейромодуля ИЛИ ≥ 1 разный жалобщик в Valkey-сете `report:reporters:{item_id}` (`feed_autohide_min_reports`; Valkey недоступен → 0 жалоб). UPDATE с предикатом `status='ACTIVE'`. Молча для владелицы. Нишевая вещь без дефектов и жалоб не скрывается, а тонет сортировкой (M5).
- **Сброс толпы** `feed_ranking.reset_crowd`: ручное одобрение из очереди (`moderation_service`) и возврат снятой вещи модератором (`deal_service`) обнуляют `left_count`, `left_count_archived`, `impressions` и ставят `feed_reset_at = now`; админка стирает сет жалобщиков (`api/admin.py`, `_forget_reports`). Лайки и заявки не трогаются.
- **Быстрые счётчики.** `favorite_count` +1 на реальную вставку лайка, −1 (не ниже 0) на снятие (`favorite_service`); 422 `self_favorite` на лайк своей вещи. `left_count` +1 на реальный скип, −1 на reclaim (`swipe_service`). `request_count` +1 на «Хочу забрать» (заявка удаляет лайк, если он был, и `favorite_count` −1), −1 на отзыв получательницей (`deal_service`).
- **Ночной пересчёт** `heal_feed_counters_cron`, 03:15 UTC, по ACTIVE и NEEDS_REVIEW, пишет только разошедшиеся строки, отдаёт `{counters_fixed, items_checked}`: `left_count = left_count_archived + живые swipe_lefts после feed_reset_at`; `request_count` = все сделки по вещи кроме `CANCELLED + RECEIVER_WITHDRAW`; `favorite_count` = `round(Σ весов)`, где лайк аккаунта моложе 72 ч (`feed_heal_young_hours`) без единой сделки с `accepted_at` весит 0.5 (`feed_favorite_young_damp`).
- **Архив отказов.** `cleanup_swipe_lefts` (ретеншн 03:00, 7 дней) одним стейтментом сворачивает удаляемые строки в неперсональный `Item.left_count_archived`, иначе числитель штрафа обнулялся каждую неделю.
- **Жалоба → ре-модерация** (`POST /items/{id}/report`; подробно §10): разные жалобщики копятся в `report:reporters:{id}` (TTL `report_dedup_ttl_sec` = 7 дней); при 3 разных (`report_remoderate_threshold`) один раз за окно (`SET NX report:fired:{id}`) ставится платная перепроверка; потолок 20 жалоб на человека в сутки (`report_max_per_user_per_day`); своя/не-ACTIVE вещь → 404. Тот же сет читает автоскрытие.
- Off-ramp благотворительности (`needs_handoff`, `POST /items/{id}/handoff`, воркер `offer_handoff`) **снят вместе с кодом** (D-51, 2026-08-03); остались только колонка `items.charity_intent_at` и статус `CHARITY_PENDING` для уже записанных намерений (`models/item.py`, `models/enums.py`). Отдельного воркера авто-протухания нет: протухание — только штраф застоя.

### 4.7. Персональная колода Даром (`feed_deck_enabled`)

Колода — снапшот отсортированного под человека списка id в Valkey на сессию; пагинация по снапшоту, контракт клиента прежний (курсор = id последней карточки). Intrinsic `feed_score` колода только читает.

**Линии и ключи.** Линия колоды `feed_deck.lane_of(groups)`: `kids`, если `groups == ['KIDS']`, иначе `darom`. Профиль линии: `kids` → `KIDS_DAROM`, иначе `ADULT`. Ключи на (человек, линия): `feed:deck:{uid}:{lane}` (LIST id), `feed:deck:tmp|explore|built_at|born|shown|scope|merge:{uid}:{lane}`, отданное `feed:served:{uid}:{lane}`. TTL колоды 1800 с, sliding: продлевается на каждой отданной странице (`feed_deck_ttl_sec`). Удаление аккаунта сразу сносит ключи колоды и отданного обеих линий (кроме 5-секундного лока `merge`), `feed:sess:{uid}` и `feed:affinity:{uid}` (`feed_deck.forget`).

**Сборка** (`build_snapshot`; на первой странице, при протухшем ключе или чужой подписи скоупа):
1. Кандидаты — топ по `feed_score DESC, id DESC` в скоупе, не больше `feed_deck_candidate_cap` = 300 (0 — без кэпа).
2. Политика v2 и пул упёрся в кэп → срез до `feed_deck_profile_slice` = 100 вещей тех атомиков, которые профиль ставит в плюс (кэп не меняется, срез добавляет).
3. **ε-пины.** Позиции `range(step − 2, depth, step)`, `step = min(max(⌈1/ε⌉, 2), страница)` = 7 при `feed_explore_epsilon` 0.15 → 5, 12, 19, …; глубина — вся колода (`feed_deck_explore_depth` = 0), не меньше страницы. Кандидаты берутся мимо кэпа из всего скоупа, кроме верхних `min(feed_deck_explore_skip_top = 20, len/2)` по intrinsic: две случайные половины через одну — «холодные» (`impressions < feed_explore_impr_ceiling` = 5) и из всего пула. Пин только поднимает вещь (естественная позиция кандидата должна быть не выше слота), слоты заполняются с самого глубокого. Встало в пины → `feed:deck:explore:{uid}:{lane}`. Пропенсити в лог: `n_pins / (len(колоды) − skip_top)`.
4. Скор: v1 или v2 (§4.8), сортировка по `(скор, id)` убыв.; при v2 — расстановка с квотами и холодным стартом.
5. Монитор пузыря: Herfindahl по группам в топ-20 и FAIR-доля@20 на каждую сборку; строка `feed-deck build: user build_ms herfindahl20 fair20 deck`; WARNING `feed-deck: herfindahl20=… > 0.60`, только если колода ≥ 20 карточек.
6. Запись одной транзакцией: `RPUSH tmp` → `RENAME` в ключ колоды → `EXPIRE`; метки `built_at` и `born`, подпись скоупа (`scope_signature` — sha256[:12] от городов, категорий, групп, состояний, размеров; `include_worn` в неё не входит). Сбой записи → `None` → роутер уходит в legacy.

**Лесенка пагинации** (`serve_page`):
1. `cursor=None` → свежая колода (троттлинг пересборок `feed_deck_min_rebuild_sec` = 0, выключен).
2. Курсор есть, подпись скоупа совпала, `LPOS` нашёл id → продолжение с позиции +1.
3. Ключ протух / подпись чужая → пересборка.
4. Колода жива, id нет (и после пересборки ступени 3) → страница с позиции 0 **минус отданное** (`feed:served`, последние `feed_deck_served_keep` = 20 id, TTL `feed_deck_served_ttl_sec` = 86 400 с), отданное вынимается и из самой колоды (`LREM`) (H6).
5. Valkey недоступен на чтении → `None` → legacy-ветка. 500 внутри лесенки не бывает.

**Граница страницы** (`refresh_tail`, при продолжении по существующей колоде): лок `feed:deck:merge:{uid}:{lane}` (SET NX PX 5000, ждём до `feed_deck_lock_wait_ms` = 100 мс; не взяли — страница без вливания, строка `feed-deck lock: … taken=0`). Под локом: вливание вещей, чей `activated_at` или `reactivated_at` позже метки `built_at`, в непоказанную зону по их скору; вернувшиеся в ACTIVE вещи из показанной зоны (кроме отданных) переезжают в непоказанную (L26); при политике с пересортировкой — пересортировка всего непоказанного хвоста (§4.8). Запись — один Lua-CAS по `built_at` и длине колоды; конфликт (второе устройство пересобрало колоду) → курсор ищется заново. Без свежих вещей и без пересортировки колода целиком не читается, сдвигается только метка.

**Гидрация.** Следующие id колоды → `SELECT … WHERE id IN (…) AND <весь скоуп>` порциями, в порядке колоды, с дедупом; выпавшее (не ACTIVE, свайпнутое, сохранённое, заблокированное) не отдаётся, добор следующими id до `limit`.

**Курсор решения** (волна E, `feed_decision_cursor`, дефолт `false`). Доступен запросу только при флаге И политике v2 с пересортировкой И построенном профиле; об этом говорит заголовок каждой страницы `X-Feed-Decision: 1|0`. Клиент каждые 2 решения шлёт `keep` (2 карточки на экране) и `limit=6`; сервер перекладывает колоду «решённое после сборки (`feed:deck:born`) → keep → пересортированное остальное, включая отданные, но не показанные» и отдаёт замену буфера с `X-Feed-Replace: 1`. В `keep` принимаются только id этой колоды из `feed:served`; негодный `keep` → обычная страница. Показ при курсоре решения считается один раз за сессию колоды (`feed:deck:shown:{uid}:{lane}`).

**«Похожие»** (`feed_similar`, дефолт `false`; `feed_similar_n` = 2). Только на пересортировке с политикой v2: якоря — лайки и заявки Даром с прошлого ранжирования (новые первыми, не больше `feed_similar_n`); к ним подбираются вещи пула того же атомика, ближе — совпавшие пол и размер детской вещи, основной цвет, стиль, принт, силуэт, второй цвет (веса 4 / 1.5 / 2 / 1 / 1 / 0.5 / 0.5, `_SIMILAR_W`); им ставится скор выше всего хвоста, квоты окна действуют, ε-вещи не трогаются. В логе выдачи у таких карточек `policy_version = …+sim`.

**FAIR в колоде** растворён в сортировке (−30 intrinsic), `include_worn` принимается и игнорируется. `UserRead.feed_worn_filter_supported = not feed_deck_enabled and feed_fair_blend_min > 0` (`api/users.py`); при `false` мобилка прячет тумблер и не считает фильтр активным, значение не сбрасывая (`lib/wornFilter.ts`).

**Метки свайпа.** При `feed_deck_enabled` запись решения ставит `deck_position` (LPOS) и `explore` (SISMEMBER по ε-набору), ища сначала колоду линии вещи, потом вторую (`swipe_deck_marks`); не нашли → оба NULL.

### 4.8. Формулы колоды: v1 и v2

**Политика запроса** (`feed_deck.deck_policy`, плечо — §4.14):

| Режим | Условие | Сборка / вливание | Пересортировка хвоста на курсоре |
|---|---|---|---|
| v1 | все при `FEED_PROFILE_V2 ≠ on` или `FEED_SIGNALS_ENABLED=false`, холдаут, сбой профиля | `deck_score_v1` | нет |
| shadow | `FEED_SIGNALS_ENABLED` И `FEED_PROFILE_V2 = shadow` И не холдаут | `deck_score_v1` (свежие вещи вливаются по v1) | при `FEED_RERANK_ON_PAGE`: считается, пишется только строка лога `mode=shadow`, выдача не меняется |
| v2 (live) | `FEED_SIGNALS_ENABLED` И `FEED_PROFILE_V2 = on` И не холдаут (`feed_log.uses_live_profile`) | `deck_score_v2` + квоты | при `FEED_RERANK_ON_PAGE=true` |

- **v1:** `feed_score + 12 · affinity[group]` (`feed_w_pers` 12). Аффинность (`affinity_by_group`): лайки (`favorites`) + заявки получательницы (`deals.receiver_id`, кроме отозванных самой, `CANCELLED + RECEIVER_WITHDRAW`) за всё время, по `Category.group_key`; взрослые группы нормированы на пик взрослых (= 1.0), KIDS — `min(kids/пик, 1)` или 1.0 без взрослых. Кэш `feed:affinity:{uid}` на `feed_pers_cache_ttl` = 120 с, пустая карта не кэшируется; сброс кэша — лайк, снятие лайка, заявка, отзыв заявки (`api/swipes.py`, `api/favorites.py`, `api/items.py`, `api/deals.py`). Сессионного буста (§12.4 feed-signals) нет: снят в волне C (D-156), `feed_sess_enabled` мёртв.
- **v2:** `feed_score + 40·tanh(x/40)`, `x` — персональная часть живого профиля (§4.11) по признакам вещи (группа, атомик, атрибуты из `item_features`, если нужны: `FEED_ATTR_FEATURES`, `FEED_SIMILAR` или детская линия при `FEED_KIDS_PROFILE`). Thompson-сид — от времени ранжирования, пишется в лог.
- **Квоты v2** (`feed_deck.arrange`): в первых `feed_rerank_window` = 40 ячейках — в любых `feed_quota_block` = 10 подряд не больше `feed_quota_atom` = 3 одного атомика и `feed_quota_color` = 4 одного цвета (цвет у кандидата есть только при `FEED_ATTR_FEATURES`); выбор среди 60 лучших оставшихся; квота, которую пулом не выполнить, ячейку не держит — идёт лучшая вещь. Квоты считаются через границу страницы. ε-пины стоят на своих абсолютных позициях. Глубже окна — порядок по скору.
- **Холодный старт v2** (только при сборке, `cold_start_label`: затухающая сумма решений линии `n_lane < 10`): первая страница (10 ячеек) — сначала не меньше `min(feed_cold_distinct_atoms = 8, 10)` разных атомиков, дальше MMR: скор минус `feed_cold_mmr_penalty` = 20 за каждый уже стоящий на странице тот же атомик.
- **Пересортировка** (`rerank_tail`): на каждом запросе по курсору непоказанный хвост (с влитыми свежими) пересчитывается по профилю на этот момент и расставляется с квотами (без холодного старта). Строка `feed-deck rerank: user lane mode(on|shadow|replace) tail kendall_tau top10_changed staleness rank_ms ms lock_wait_ms seed similar`; τ считается на каждой `feed_rerank_tau_every` = 5-й странице по сиду, иначе −9; `staleness` — решений линии с прошлого ранжирования.
- Сбой построения профиля → страница по v1 без пересортировки, в логе выдачи метка v1.

### 4.9. Legacy-ветка (откат и фолбэк без Valkey)

Работает при `feed_deck_enabled=false` или когда колода вернула `None`.

- **FAIR-гейт** (§4 feed-algorithm): если `feed_fair_blend_min` = 12 > 0, нет `include_worn` и FAIR не запрошен в `conditions`, считается число не-FAIR вещей в скоупе; ≥ 12 → `condition != FAIR` добавляется к фильтру, меньше → FAIR остаётся (тонкий инвентарь).
- **Ранжированный режим** (`feed_ranking_enabled=true`, дефолт): keyset по `(feed_score, id)`; сервер резолвит `feed_score` курсорной вещи, исчезнувшая курсорная вещь → `[]`. `feed_ranking_enabled=false` → `WHERE id < cursor ORDER BY id DESC`.
- **ε только на первой странице:** `round(0.15 · limit)` слотов (при странице 10 — 2) случайным запросом среди `impressions < 5`; id пишутся в `feed:shown_explore:{uid}` на `feed_explore_shown_ttl_sec` = 3600 с и исключаются из всех следующих legacy-запросов (только при выключенной колоде); reclaim из «Пропущенных» делает `SREM`. `mix_explore` вмешивает их равномерно, последний слот страницы — всегда ранжированная вещь (валидный курсор).
- **Слой 4 внутри страницы:** `personalize` пересортировывает все строки, кроме последней, по `feed_score + 12·affinity[group]`; no-op при < 3 строках.
- Чтение и запись shown-сета обёрнуты best-effort: без Valkey возможен повтор ε-карты, но не 500.

### 4.10. Поведенческие сигналы

Мастер-флаг сбора — `feed_signals_enabled` (дефолт `false`; на проде `true` по записи владельца 23.09, без уточнения, у backend или worker). Выключен → сигнальные поля принимаются и молча игнорируются, строки не пишутся (D-127: основание договорное, opt-in нет).

**Даром** (`POST /swipes/right|left`, тело `SwipeSignalIn`, `schemas/swipe.py`). Все поля необязательные, мусор клэмпится, а не даёт 422: `interaction_id` (8..64 символа), `dwell_ms` 0..120 000, `photo_views` 0..20 (сервер ещё клэмпит до числа фото вещи), `zoomed`, `position` и `session_seq` 0..32 767, `info_opened`. `record_swipe` (`services/feed_signal_service.py`) в транзакции самого свайпа:
- только на реальную вставку (повтор свайпа — не решение), не по своей вещи, только по ACTIVE-вещи;
- дедуп ретраев `SET NX feed:sig:dedup:{uid}:{interaction_id}` на 48 ч;
- строка `item_interactions`: снимки `category_key`/`group_key`, `outcome` (FAVORITE / SKIP; `DELETE /favorites/{id}` пишет UNFAVORITE — `record_unfavorite`), телеметрия, `lane` (`KIDS_DAROM` для группы KIDS, иначе `ADULT`), `color_family` (семья цвета вещи с уверенностью ≥ 0.5 на момент решения), `deck_position`/`explore` (§4.7), серверный лог выдачи (`page_seq`, `explore_propensity` — только у ε-карточки, `variant`, `policy_version`, `cold_start_variant`, §4.14), `client_version` (по последнему пуш-токену устройства);
- «труба A» — анонимный агрегат внимания на вещи: `HINCRBYFLOAT` в `feed:signals:dwell_ms|dwell_n|zoom:pending`, вклад аккаунта моложе 72 ч без сделок с `accepted_at` × 0.5; крон `flush_signal_aggregates` каждые 5 минут (минуты 1, 6, …) сливает в `Item.dwell_ms_sum`, `dwell_samples`, `zoom_count` с округлением half-up. **В `feed_score` не входит.**
- Индексы `item_interactions`: `(user_id, created_at)` и BRIN по `created_at`; уникальности `(user, item)` нет (вещь может вернуться и получить второе решение).

**Shop** (`POST /shop/products/{id}/favorite|skip|wardrobe`, `DELETE …/favorite`; тело `ShopDecisionIn` — те же поля плюс `explore`, у скипа ещё `filtered`). `shop_signal_service.record_decision` пишет строку `shop_interactions` (HEART / UNHEART / SKIP / WARDROBE) только на настоящую смену состояния и только при флаге: `store_id`, `lane` (`KIDS_SHOP` для ветки `kids`, иначе `ADULT`), атомик и группа, `color_family` по правилу источников `shop_features.trusted_color` (порог 0.5), `price_band` (границы 1000 / 2000 / 3500 / 6000 / 10 000 / 20 000 ₽ → полосы 0…6), `filtered`, внимание, серверный лог (у Shop `deck_position` — сквозная позиция среди отданного). ε-метку берёт из меты выдачи, клиентскую — только если меты нет.
- **Уход в магазин в журнал не пишется** (M-1/D-60). Живому профилю он доступен эфемерным счётчиком `feed:shop:out:{uid}`, поле `линия|атомик|магазин|семья цвета` без `product_id`, срок по сетке `EXPIREAT` через `shop_out_counter_ttl_sec`..2× (1800..3600 с), только при `FEED_SIGNALS_ENABLED` И `SHOP_OUT_COUNTER_ENABLED` (дефолт `true`). Долгая память об уходе — `shop_out_intents` (живут `shop_intent_retention_days` = 120 дней), её читает ночь.

**Ретеншн.** Сырьё `item_interactions` и `shop_interactions` живёт `interaction_retention_days` = 90 дней; технические поля (`POSITION_COLUMNS`: у Даром `position`, `session_seq`, `explore`, `deck_position`, `page_seq`, `explore_propensity`, `lane`, `variant`, `policy_version`, `client_version`, `cold_start_variant`; у Shop то же без `lane`) обнуляются через `interaction_position_ttl_days` = 14. Для `item_interactions` это делает `finally` ночной джобы 03:20 при любом значении флага, для `shop_interactions` — ретеншн 03:00 (`workers/retention.py`). Сырьё удалённых аккаунтов — `retention.purge_deleted_user_signals`.

**Анти-DoS:**

| Что | Потолок | Окно | Когда действует |
|---|---|---|---|
| `/swipes/*` | 90/мин, 3000/сут (`swipe_signal_rate_*`) | скользящее | только при `FEED_SIGNALS_ENABLED` (`api/swipes._enforce_signal_limit`) |
| `GET /items/feed` | 120/мин, 5000/сут (`feed_read_rate_*`) | фиксированное | всегда |
| `GET /shop/feed` | 120/мин, 5000/сут (`shop_feed_rate_*`) | фиксированное | всегда |
| сердце, скип, «в гардероб», «доготовить фото», уход в Shop | 60/мин, 1500/сут (`shop_action_rate_*`), по действию | фиксированное | всегда (снятие сердца без лимита) |

Все лимитеры best-effort по Valkey: 429 уходит клиенту, упавший Valkey действие не роняет. Префикс `swipe_rate_*` занят тормозом заявок «Хочу забрать» (D-04, §6) и к свайпам отношения не имеет.

**Мобилка** (`lib/feedSignals.ts`): dwell-часы верхней карточки на паузе при фоне приложения, уходе ленты с экрана, шторках и полноэкранных хостах, tg-нудже (корешок «Хочу забрать» паузой не считается); `info_opened` засчитывается после 400 мс открытого второго экрана в Даром и 1000 мс экрана товара в Shop; `position` — индекс карточки внутри своей страницы на момент фетча; `session_seq` сбрасывается на каждом выходе на передний план (эпизод D-60). Решения едут через очередь ретраев `swipeQueue` с тем же `interaction_id`.

### 4.11. Вкус: ночные агрегаты и живой профиль

**Линии** (`TasteLane`, выбираются по вещи, а не по экрану): `ADULT` — взрослое Даром и Shop, один профиль на обе ленты; `KIDS_DAROM` — детское от людей; `KIDS_SHOP` — детское из магазинов. Линии изолированы в обе стороны.

**Ночная джоба `recompute_taste_profiles`** (03:20 UTC). Пересчёт идёт только при `feed_signals_enabled` в окружении **воркера** (не задан в env → ERROR в лог, L30). Ретеншн сырья (§4.10) стоит в `finally` и идёт всегда. Охват — живые аккаунты (`deleted_at IS NULL`). Шаги:

1. **`user_category_taste`** (вкус волны A, H5; ключ `user, lane, category_key, season, season_year`). Одно решение на пару (человек, вещь/товар) — глубочайшая стадия: Даром лайк w1, заявка w3, передача (`deals.status = COMPLETED`) w6, «в гардероб» поверх передачи w8 (y = 1); отказ получательницы после AGREED — y = 0, w2; сделка в статусе `DISPUTED` решения не даёт; отмена дарительницей, таймаут и отзыв на REQUESTED меткой не считаются — пара остаётся на стадии заявки (w3, y = 1); пары без стадии — последний свайп журнала (лайк y1 / скип y0, w1). Shop: сердце w1, гардероб w2, уход (из `shop_out_intents`) w4 (y = 1); скип y0, w1, под фильтром ×0.5 (`taste_filtered_skip_w`). Хранятся `p = Σ w·y`, `e = Σ w`, `e_hat = Σ w·r_u`, `n` с затуханием `2^(−дни/30)`; `r_u` — личная база по (источник, линия), сглаженная к популяционной с весом `taste_base_prior_n` = 10 (дефолт базы `taste_base_rate_default` 0.2). Сезоны по заходам: текущий и только что закончившийся (ещё `taste_season_freeze_days` = 7) пересчитываются целиком, прошлые заморожены, старше прошлогоднего того же сезона удаляются. Колонки `favorite_rate`, `skip_rate`, `dwell_avg_ms`, `zoom_rate`, `ladder_*`, `taste_score` пишутся, но ранжированием не читаются. **Читатель один — формула волны A ленты Shop** (§4.12); колода Даром эту таблицу не читает.
2. **`user_store_taste`** (ключ `user, lane, store_id`): те же решения Shop суммой по магазину; таблица перестраивается целиком.
3. **`user_feature_taste`** — подложка живого профиля (`recompute_feature_taste`): водяной знак `as_of` = старт − 60 с (`profile_watermark_lag_sec`); инкрементально по людям с событиями после прошлого знака, полностью по понедельникам (`profile_full_recompute_weekday` = 0), при первом прогоне и потерянном знаке; батчи по `profile_batch_users` = 1000 людей. При `FEED_KIDS_PROFILE=false` детские признаки (`kid_*`) удаляются. В конце публикует нормы в Valkey `feed:profile:pop`: доля позитивных решений по (источник, линия) за 90 дней, лог-медиана и лог-p75 dwell по линии за 30 дней, id прогона.

**COEC** — `recompute_coec_baseline`, понедельник 03:40: доля лайков по бакетам `session_seq` ≤ 10 / 11–30 / 31+ за `coec_baseline_window_days` = 7 дней без ε-показов и UNFAVORITE → `feed:coec:baseline`. Профиль умножает ожидание на `rate_бакета / среднее`, зажатое в [0.5, 2].

**Живой профиль** (`services/feed_profile.py`, `live_profile`). Строится на запрос страницы, когда его требует политика (колода Даром — при v2 или при shadow с `FEED_RERANK_ON_PAGE`, не у холдаута; Shop — при `on` вне холдаута и при `shadow`); включён, если `feed_signals_enabled` И флаг ленты не `off` (`profile_enabled`: `FEED_PROFILE_V2` для Даром, `SHOP_PROFILE_V2` для Shop), иначе пустой (нули). Источники линии: `ADULT` — журнал Даром, шаги сделок получательницы, вещи Даром в шкафу, журнал Shop и эфемерные уходы; `KIDS_DAROM` — только Даром (уходы не читаются); `KIDS_SHOP` — только Shop.
- **Долгая шкала:** подложка × `2^(−(now − as_of)/30 дн)` (атомик ещё × вес сезона: свой 1, только что закончившийся гаснет до 0.3 за 30 дней, прочие 0.3 — `shop_taste_offseason_w`, `shop_taste_season_blend_days`) + дельта решений пар, тронутых после `as_of` (новое решение минус учтённое подложкой). Действия Shop во взрослой линии × 0.5 (`shop_action_scale`). Уход в магазин — w4 (`profile_w_out`), не больше 20 на поле счётчика.
- **Решение пары:** те же стадии, что у ночи (Даром: лайк 1, заявка 3, передача 6, шкаф 8, сторно получательницы w2 y0, спор сбрасывает стадию — решение даёт последний свайп журнала (у ночи спор решения не даёт), снятый лайк — ничего; Shop: сердце 1, шкаф 2, скип w1 y0).
- **Внимание** (при `FEED_ATTENTION` для Даром, `SHOP_ATTENTION` для Shop): `a = 0.4·перцентиль dwell (своё логнормальное распределение по последним 200 решениям линии, до 30 — смешивание с популяцией; клип 20 с) + 0.25·[фото ≥ 2] + 0.2·[зум] + 0.15·[второй экран]`, клип 1. Зум не засчитывается при dwell < 200 мс, второй экран Даром — при dwell < 400 мс (в Shop без порога). Быстрый скип (`a < 0.2` И dwell < 1200 мс И без засчитанного зума/экрана) — вес ×1.5; прочий скип — `y = 0.25·a`; позитив — вес ×(1 + 0.3·a). Нет ни одного поля телеметрии → без внимания.
- **Лифты:** `ρ = (p + 5)/(ê + 5)` (`taste_lift_m` 5), иерархически: группа относительно базы `r_u`, атомик относительно группы, цвет/принт/стиль/силуэт относительно атомика; магазин и ценовая полоса относительно `r_u`. Соседние семьи основного цвета получают 0.4 решения (`profile_color_neighbor_credit`), детский размер на ступень вверх — 0.4 от лайков (`profile_kids_size_up_credit`).
- **Сессия:** решения без разрыва ≥ 30 мин (`profile_session_gap_min`, окно поиска `profile_session_lookback_h` = 6 ч); сессионный остаток `(p_s + 3·rate_long)/(x_s + 3)` против долгой шкалы, клип ±1, вес λ = 0.75 (`profile_session_prior`, `profile_lambda_sess`).
- **Итог:** `x = T(n) · Σ w_f · (1.5·tanh(lift_long/1.5) + 0.75·lift_sess) + Thompson(атомик)`, `T(n) = n/(n + 5)` (`taste_trust_k`), Thompson — один сэмпл Beta на атомик с потолком `0.25·w_атомика` (`profile_thompson_cap`); персональная часть `40·tanh(x/40)` (`profile_cap`, `profile_long_sat` 1.5). Детский размер у кандидата — лучший из размеров, а не сумма.

| Вес признака | ADULT | KIDS_DAROM / KIDS_SHOP |
|---|---|---|
| группа / атомик | 8 / 20 | 6 / 15 |
| магазин / ценовая полоса | 6 / 4 | 6 / 4 |
| основной / второй цвет | 12 / 3 | 6 / 2 |
| принт / стиль / силуэт | 4 / 5 / 2 | 6 / — / — |
| пол / размер детской вещи | — | 12 / 12 (при `FEED_KIDS_PROFILE`) |

Атрибуты (цвета, принт, стиль, силуэт) входят в веса, только если включён флаг своей ленты: `FEED_ATTR_FEATURES` (дефолт `false`) для Даром, `SHOP_ATTR_FEATURES` (дефолт `true`) для Shop; учится профиль им, если включён любой из двух или `FEED_KIDS_PROFILE` (`attrs_learning`). Признаки кандидатов: Даром — `item_features` (атрибуты с уверенностью ≥ 0.5); Shop — ответ Sonnet из `shop_product_features`, цвет по `shop_features.score_color` (Sonnet вытесняет фид; цвет из слова фида при `SHOP_COLOR_FEED_FALLBACK` с доверием 0.55 и множителем веса 0.6). Метка холодного старта для лога: `cold`, если `n_lane < 10`. Кэши процесса: признаки вещей 10 мин, подложка 24 ч по id прогона (60 с без него), нормы 5 мин, справочник атомиков 10 мин, кандидаты колоды 60 с. Живой профиль и скоры в Valkey не кэшируются; из производных вкуса в Valkey лежат только кэш аффинности v1 (`feed:affinity:{uid}`, 120 с), профиль фазы C Shop (`shop:profile:{uid}:{position}`, 300 с), память шторки Shop (30 дней) и счётчик уходов (плюс служебные ключи выдачи: колода, `feed:served`, `feed:log:meta`, `shop:feed:served`).

### 4.12. Лента Shop (`shop_service.feed`)

`GET /shop/feed?position=main|kids&cursor&limit&categories[]&sizes[]&price_max&stores[]`. Весь `/shop/*` при `shop_feed_enabled=false` отвечает 404 `not_found` (`api/shop.require_shop_enabled`, живое чтение флага). `limit` 1..50, дефолт 20, режется до `shop_live_page_size` = 10; `categories` и `stores` — до 50 значений, `price_max` 0..10 000 000 (вне границ — 422 валидации, а не обрезка, как у Даром). Лимит чтения — §4.10. Колоды в Valkey и intrinsic-крона нет: скор считается в SQL по всему видимому каталогу на каждой странице.

**Видимость** (`_visible_where` + `_user_exclusions`): `status = ACTIVE`; `available = true` и `missing_streak < shop_feed_hide_after_misses` (1); магазин `ready_for_feed` И `enabled` И не в `SHOP_DISABLED_CONNECTORS`; размещение магазина `MAIN|BOTH` для `main`, `KIDS|BOTH` для `kids`; ветка товара (`attrs.branch`, иначе `kids` при размещении `KIDS`, иначе `women`) = `women` для `main`, `kids` для `kids`; минус скрытое (`shop_swipes_left.until > now`, скип прячет на `shop_skip_days` = 7) и уже сохранённое. Гео-фильтра нет. Фильтры: атомики, цена `≤ price_max`, магазины, размер.

**«Мой размер» (D-162, `_size_filter`):** `sizes_in_stock IS NULL` (данных о размерах нет) — проходит; `[]` (размеры есть, в наличии ни одного) — не проходит; по каждой шкале, где выбран размер, товар с размерами этой шкалы обязан иметь выбранный, товар без размеров этой шкалы шкалой не затрагивается.

**Скор — два режима:**

| | Живой профиль | Формула волны A |
|---|---|---|
| Когда | `SHOP_PROFILE_V2 = on` И `FEED_SIGNALS_ENABLED` И плечо не холдаут (`uses_live_profile`) И профиль построился | всё остальное: `off`, `shadow` (профиль только считается и логируется), холдаут, выключенный сбор, сбой профиля |
| Персональная часть | `40·tanh(x/40)` линии позиции (`main` → ADULT, `kids` → KIDS_SHOP) в SQL: словари «значение → вклад» параметрами jsonb по атомику (с группой и Thompson по всем атомикам справочника), магазину, ценовой полосе (CASE по `price`), цвету, прочим атрибутам Sonnet, полу и размеру детской вещи — те же числа, что `feed_profile.score_many` | `28 · T(n)·clip(log2((p+5)/(ê+5)), ±1)` по атомику из `user_category_taste` линии с весом сезона (`shop_w_taste`) + `4 ·` то же по магазину из `user_store_taste` (`shop_w_store`) |
| Свежесть | `shop_live_w_fresh` = 0 (мягкая квота) или `shop_w_fresh` = 0 (D-163) | `shop_w_fresh` = 0 (D-163); механика `2^(−age/72 ч)` от `first_seen_at` осталась |
| Thompson-сид | свой на каждую страницу режима множества; один на сессию в keyset-фолбэке | — |

К обоим прибавляются слагаемые **профиля фазы C** (`shop_profile.terms`, ранжируют, не прячут; профиль по позиции ленты, кэш `shop:profile:{uid}:{position}` на `shop_profile_ttl_sec` = 300 с):
- **размер** ±10 (`shop_w_size`): по каждой известной шкале +1, если в наличии есть «мой» размер, −1, если размеры этой шкалы есть, но не мои, иначе 0. «Мои» размеры — модальный размер собственных публикаций по взрослым шкалам (только лента `main`) плюс выбор в шторке, запомненный в `shop:sizes:{uid}:{position}` на 30 дней (`shop_profile_filter_memory_days`), который вытесняет догадку по своей шкале;
- **цена** ×6 (`shop_w_price`): коридор `[m/2, 2m]` от медианы `saved_price` сохранённого своей ветки при ≥ 3 сохранениях; `price_max` шторки режет потолок (без коридора задаёт его сам; первая страница без `price_max` стирает память); внутри коридора +1, выше потолка `−min((price − hi)/hi, 1)`, ниже пола 0;
- **цвет гардероба** ×3 (`shop_w_color`): +1, если слово цвета товара попадает в две самые частые семьи цвета вещей шкафа своей ветки (≥ 5 вещей с цветом); не добавляется, если в живом профиле уже есть цветовые предпочтения при `SHOP_ATTR_FEATURES`;
- **комплементарность** ×4 (`shop_w_complement`): при ≥ 6 вещах в шкафу группа, которой в шкафу нет, +1; группа, которой ≥ 2× среднего, −0.5;
- **город** ×5 (`shop_w_city`): у магазина заданы города, и `users.city` среди них нет → −1.

Скидки магазина в скоре и фильтрах нет (D-157): `old_price` пишется, но нигде не используется.

**Разнообразие по магазинам.**
- Мягкая квота (`SHOP_SOFT_QUOTA=true` И живой профиль И режим множества): SQL отдаёт топ по скору с запасом `ranked_limit · 4 + 1` (`shop_soft_candidates_mult`), страница собирается жадно по `скор − 2 · (сколько карточек этого магазина уже взято)` (`shop_store_repeat_penalty`), не больше `int(0.5 · страница)` = 5 карточек из 10 от магазина (`shop_store_page_share`, D-163; если все оставшиеся кандидаты из магазинов на потолке — добор по скору сверх него); не взятое не теряется.
- Иначе ярусы: `(row_number по магазину по скору − 1) // 3` (`shop_store_run_max`), порядок `(ярус, скор ↓, id ↓)`.
- В обоих режимах выданная страница переставляется так, чтобы подряд шло не больше 3 карточек одного магазина (`_spread_store_runs`).

**Разведка.** ε-слоты `range(step − 2, limit, step)`, `step = max(⌈1/0.15⌉, 2)` = 7 (`shop_explore_epsilon`) — при странице 10 одна карточка на позиции 5; слоты вытесняют хвост ранга (`ranked_limit = limit − слоты`). В режиме множества — на каждой странице, в keyset-фолбэке — только на первой. Выбор: случайный магазин пула, затем случайный его товар из категорий, которых на странице нет (нет таких — любой вне страницы); пропенсити каждого `(k/S)·(1/N_s)`. Карточка несёт `explore: true` в ответе. Умная разведка `SHOP_SMART_EXPLORE` (D-164) построена и выключена: доля слотов `0.1 + 0.4·40/(40 + n)`, карточка — самая непоказанная по атомику, магазину, цене, цвету, стилю, принту из выборки 300, пропенсити 0.

**Пагинация (H1).** Курсор — base64-JSON: якорь времени `a`, ярус `t`, скор `s`, id `i`, ε-id `x` (≤ 20), сессия `n` (hex), номер страницы `p`, режим `m=k`. Режим множества: отданные id страницы пишутся Lua-скриптом в ZSET `shop:feed:served:{uid}:{position}:{сессия}` с номером страницы (TTL `shop_feed_served_ttl_sec` = 1800 с, продлевается записью; потолок `shop_feed_served_max` = 3000); страница N собирается той же сборкой минус отданное на страницах < N, поэтому повтор того же курсора даёт ту же страницу. Valkey недоступен на первой странице, множество пусто/протухло/переросло потолок или не записалось → keyset-фолбэк до конца сессии: ярусы по каталогу без исключений человека (исключения снаружи окна), граница `(ярус, −скор, −id)`, живой профиль и профиль фазы C заморожены на якорь (события до него, дефолтные нормы, без памяти шторки). `next_cursor = null` — лента кончилась.

**Логи и события.** Каждая страница — `feed_log.record_page` в поток `shop_main` / `shop_kids`. Первая страница — строка `shop-feed build: … herfindahl20 store20 explore page` и событие `shop_feed_loaded {position, filtered, count}`; WARNING о пузыре — при Herfindahl по атомику > `shop_bubble_alert` = 0.60 и не меньше 20 карточек (при странице 10 недостижимо, см. §4.17). Сборка профиля: строка `shop-feed profile:` на первой странице и WARNING, если дольше `shop_profile_slow_ms` = 50 мс.

Чего у ленты Shop нет по сравнению с Даром: снапшота колоды, intrinsic-скора и его крона, автоскрытия, гео-фильтра, баллов и холдов, свежести (D-163), скидки (D-157).

### 4.13. Лента Kids

Kids в коде — это две разные вещи.

- **SWAP Kids = Shop, позиция `kids`.** Магазины с размещением `KIDS` или `BOTH`, товары ветки `kids`. Начальное размещение коннектора `both` — только у O'STIN, SELA и Спортмастера (`shop/connectors/admitad_ostin.py`, `admitad_sela.py`, `admitad_sportmaster.py`), у остальных `main`; после создания строки размещение правит CRM, поэтому фактический состав Kids по коду не установить. Линия профиля `KIDS_SHOP`, холдаута нет (всегда v2). Профиль фазы C для `kids`: размер только из шторки Kids (догадки по своим публикациям нет), коридор цены по сохранённому детскому, палитра и комплементарность по детским вещам шкафа.
- **Детское Даром** = `GET /items/feed?groups=KIDS`: при живом Shop — чип «Детское» в шторке ленты Даром, без Shop — позиция `kids` (детский режим Даром). Своя линия колоды `kids` (`feed:deck:{uid}:kids`), профиль `KIDS_DAROM`, холдаута нет. При `FEED_KIDS_PROFILE=true` (дефолт) и v2 колода сортирует по полу и размеру детской вещи (признаки вещи, не ребёнка; ось пола в модерации — за `MODERATION_KIDS_GENDER=false`). Выбранный в шторке детский рост запоминается (`store/kidsSizes`) и подставляется при входе в детский режим Даром (M7).
- В обычной ленте Даром детское исключено (D-58). Детская верхняя одежда уходит в хвост летом через сезон intrinsic (`KIDS_OUTERWEAR`, VI–VIII) независимо от флагов.

### 4.14. Холдаут и серверный лог выдачи

- **Плечо** (`feed_log.variant_for`): только для линии `ADULT` (Даром-колода без `groups=KIDS` и Shop `main`); детские линии всегда `v2`. Служебные аккаунты (`is_seed` или `is_moderator`) — `excl` (выдача как у `v2`, в анализ не идут). Остальные: `holdout_bucket = int(sha256("feed-holdout:{uid}")[:8], 16) % 100`, при `< feed_holdout_pct` → `v1`. `feed_holdout_pct` = 0 (0..50) — эксперимент выключен.
- `v1` у Даром = `deck_score_v1` без пересортировки; у Shop = формула волны A. Legacy-ветка Даром плеча не знает.
- **Метка формулы** `policy_version = "{darom|shop}-{v1|v2}-{feed_policy_rev}"` (обрезка до 24; `feed_policy_rev` = `2609`); «Похожие» — `…+sim`.
- **Мета отданных страниц** (`feed_log.record_page`, только при `FEED_SIGNALS_ENABLED`): Valkey-хэш `feed:log:meta:{uid}:{поток}` (потоки `darom`, `kids`, `shop_main`, `shop_kids`), поле на карточку «страница|позиция|ε|пропенсити|плечо|формула|холодный старт»; счёт сбрасывает свежая сборка колоды Даром (первая страница или пересборка ступени 3) и первая страница Shop; срок `feed_log_meta_ttl_sec` = 7200 с (допустимо 300..7200) ставится один раз от первой страницы (`EXPIRE NX`); полей карточек не больше `shop_feed_served_max`. Решение читает свою карточку и переносит поля в строку журнала (§4.10). В `analytics_events` эти поля не пишутся.
- Заголовок `X-Feed-Decision` у холдаута `0`, у остальных `1` при включённом курсоре решения: при `feed_holdout_pct > 0` он раскрывает плечо (принятый риск, D-159). Switchback-A/B из спеки и «switchback по сессиям» для Kids в коде нет; волна B плана (измерение) не построена.

### 4.15. Мобильные колоды и события

**Даром** (`FreeFeedScreen` + `SwipeDeck`):
- Свайп вправо = «в избранное» (`POST /swipes/right`), без холда баллов (D-18); влево = «мимо» (`POST /swipes/left`). Оба через очередь ретраев `swipeQueue` (429 → тост «Слишком быстро…», нет сети → «Отправим, как только она появится»). После ack правого свайпа может выехать корешок «Хочу забрать» (§6). Кнопки «мимо»/«беру» под карточкой есть при `FEED_CARD_POLAROID = false` (дефолт, `lib/feedCard.ts`). **Кнопки «Вернуть» (undo) нет с 2026-08-14**; откат лайка — удаление из избранного.
- Догрузка при 3 оставшихся карточках (`DECK_PREFETCH_AT`, `lib/deckTail.ts`), перед запросом ждёт летящие свайпы до 400 мс (`LOAD_MORE_SWIPE_WAIT_MS`); фото прогреваются у текущей и следующей карточки полностью и первым кадром у трёх следующих. Лента кончилась только на пустой странице; пустая дека в ожидании — скелетон, упавшая догрузка — «Лента не догрузилась» с «Повторить», подтверждённый конец — «Ты пересмотрела всё» и кнопка «Отдать вещь».
- Дубли по id отбрасываются; страница из одних повторов — до 3 повторных запросов (`MAX_DUPLICATE_HOPS`). Конец ленты переспрашивается раз в 90 с и при возвращении на экран (`EXHAUSTED_REPOLL_MS`, L26). Фон дольше 30 мин (`DECK_TTL_MS`) → лента перечитывается с начала (H6). Смена фильтра, режима, города и сигнал из Избранного — полный сброс (`setItems(null)` → `load`), устаревшие ответы отбрасываются счётчиком поколения `loadSeq`.
- Курсор решения (`lib/feedPaging.ts`): включается заголовком `X-Feed-Decision`; каждые 2 решения (`DECISION_EVERY`) — запрос с `keep` из 2 карточек (`DECISION_KEEP`) и `limit=6` (`DECISION_PAGE`); ответ с `X-Feed-Replace` заменяет буфер за оставленными, иначе дописывается как догрузка.
- После каждого 10-го свайпа — нудж «подключи бота» поверх колоды, если бот не подключён или в нём выключены уведомления (`SwipeDeck`, `tgNudgeNeeded` в `FeedScreen`).
- Пустые состояния: нет города → «Не вижу твой город»; фильтры без результата → «Пока пусто с такими фильтрами»; чип «Детское» без вещей → «Детских вещей пока нет» + «Показать всю ленту»; детский режим без Shop → «Детских вещей рядом пока нет» + «Выйти из SWAP Kids»; иначе «В твоём городе пока тихо». Отказ первой загрузки — «Не получилось загрузить ленту» с «Повторить».

**Shop** (`ShopFeedScreen` + `ShopSwipeDeck`): свайп вправо — сохранить (`POST …/favorite`, счётчик на сердце бара), влево — скрыть на 7 дней (`POST …/skip`, с `filtered` при активном фильтре), тап — экран товара. Мобилка просит 20 (`SHOP_FEED_PAGE_SIZE`, `lib/shopApi.ts`), получает 10; догрузка при 3 оставшихся; конец — по `next_cursor = null` (или пустой догрузке). Тап вперёд по фото у карточки, где кадров больше `SHOP_PREFETCH_FRAMES` = 3 (`lib/shopCard.ts`), шлёт `POST …/photos` (202, дедуп на сессию). Смена ленты сбрасывает фильтры. 404 `not_found` → режим «без Shop» (§4.1).

**События:** сервер — `feed_loaded {feed_mode}` (первая страница Даром), `shop_feed_loaded {position, filtered, count}` (первая страница Shop); клиент (D-60) — `client:feed_opened`, `client:deck_exhausted` (только подтверждённый конец), `client:kids_mode_toggled {on}`, `client:tap {target: kids_layer_open | filter_open | …}`, счётчики свайпов эпизода в `client:session_end`; Shop — `client:shop_view {position, source}`, `client:shop_swipe_left {}` (без dwell), `client:shop_card_tap {source}`, `client:shop_filter_applied`; AppMetrica — `shop_opened` на первом показе ленты Shop (D-165). Подробно — §19.

### 4.16. Флаги и дефолты

| Флаг | Дефолт в коде | Что за ним | Прод (только записанное) |
|---|---|---|---|
| `FEED_RANKING_ENABLED` | `true` | legacy: `feed_score` keyset вместо хронологии | — |
| `FEED_DECK_ENABLED` | `false` | персональная колода Даром; без неё флаги волн C–E Даром не действуют | `true`, владелец 23.09 |
| `FEED_DECK_SHADOW` | `false` | shadow-сборка при выключенной колоде; при включённой ничего не делает | `true`, владелец 23.09 |
| `FEED_SIGNALS_ENABLED` | `false` | сбор сырья, лимит свайпов, лог выдачи, ночной вкус (у воркера), живой профиль обеих лент | `true`, владелец 23.09 |
| `FEED_PROFILE_V2` | `off` | Даром: `off` / `shadow` / `on` | нет записи |
| `FEED_RERANK_ON_PAGE` | `false` | пересортировка хвоста колоды на курсоре | нет записи |
| `FEED_ATTENTION` | `false` | внимание в награде Даром | нет записи |
| `FEED_ATTR_FEATURES` | `false` | цвет, принт, стиль, силуэт в скоре Даром (и цвет в квоте окна) | нет записи |
| `FEED_KIDS_PROFILE` | `true` | пол и размер детской вещи в детских линиях | нет записи |
| `FEED_DECISION_CURSOR` | `false` | курсор решения (замена буфера по `keep`) | нет записи |
| `FEED_SIMILAR` / `FEED_SIMILAR_N` | `false` / `2` | «Похожие» после лайка или заявки | нет записи |
| `FEED_HOLDOUT_PCT` | `0` | доля плеча v1 (0..50) | нет записи |
| `FEED_LIVE_PAGE_SIZE` | `10` | потолок страницы Даром (0 — без обрезки) | — |
| `FEED_SESS_ENABLED` | `false` | мёртв: сессионный буст снят (D-156) | — |
| `SHOP_FEED_ENABLED` | `false` | весь `/shop/*` (иначе 404), онбординг v2, серверная позиция не-`free` | нет записи |
| `SHOP_PROFILE_V2` | `on` | живой профиль в SQL-странице Shop | нет записи |
| `SHOP_ATTENTION` | `true` | внимание в награде Shop | — |
| `SHOP_ATTR_FEATURES` | `true` | атрибуты в скоре Shop | — |
| `SHOP_SOFT_QUOTA` | `true` | мягкая квота вместо ярусов | — |
| `SHOP_SMART_EXPLORE` | `false` | умная разведка (D-164) | — |
| `SHOP_OUT_COUNTER_ENABLED` | `true` | эфемерный счётчик уходов в магазин | — |
| `SHOP_COLOR_FEED_FALLBACK` | `true` | цвет из слова фида, пока нет Sonnet | — |
| `SHOP_ATTRS_ENABLED` | `false` | разметка атрибутов товаров Sonnet (у воркера; производит данные для скора) | — |
| `MODERATION_KIDS_GENDER` | `false` | ось пола детской вещи в модерации Даром | — |

Прочие числовые ручки (все в `core/config.py`):

| Группа | Параметры и дефолты |
|---|---|
| intrinsic | §4.5; `feed_rej_baseline_prior` 0.80, `_strength` 200 |
| санитария | `feed_autohide_wlb` 0.60, `_min_unique` 8, `_excess` 0.5, `_min_reports` 1; `feed_heal_young_hours` 72, `feed_favorite_young_damp` 0.5; `report_remoderate_threshold` 3, `report_dedup_ttl_sec` 604 800, `report_max_per_user_per_day` 20 |
| разведка и legacy | `feed_explore_epsilon` 0.15, `feed_explore_impr_ceiling` 5, `feed_explore_shown_ttl_sec` 3600, `feed_fair_blend_min` 12, `feed_w_pers` 12, `feed_pers_cache_ttl` 120 |
| колода | `feed_deck_candidate_cap` 300, `feed_deck_ttl_sec` 1800, `feed_deck_explore_depth` 0, `_explore_skip_top` 20, `_min_rebuild_sec` 0, `_served_keep` 20, `_served_ttl_sec` 86 400, `_profile_slice` 100, `_lock_wait_ms` 100; `feed_rerank_window` 40, `feed_quota_block` 10, `feed_quota_atom` 3, `feed_quota_color` 4, `feed_cold_distinct_atoms` 8, `feed_cold_mmr_penalty` 20, `feed_rerank_tau_every` 5 |
| сигналы и ретеншн | `swipe_signal_rate_per_min/_per_day` 90/3000, `feed_read_rate_*` 120/5000, `shop_feed_rate_*` 120/5000, `shop_action_rate_*` 60/1500; `interaction_retention_days` 90, `interaction_position_ttl_days` 14, `shop_intent_retention_days` 120, `shop_out_counter_ttl_sec` 1800, `swipe_left_retention_days` 7, `coec_baseline_window_days` 7 |
| вкус и профиль | `taste_lift_m` 5, `taste_trust_k` 5, `taste_base_prior_n` 10, `taste_base_rate_default` 0.2, `taste_filtered_skip_w` 0.5, `taste_season_freeze_days` 7, `taste_prior_alpha/beta` 1/3 (legacy-доли); `profile_cap` 40, `profile_long_sat` 1.5, `profile_thompson_cap` 0.25, `profile_lambda_sess` 0.75, `profile_session_gap_min` 30, `_lookback_h` 6, `_session_prior` 3, `shop_action_scale` 0.5, `profile_w_out` 4, веса признаков — таблица §4.11, `profile_color_neighbor_credit` 0.4, `profile_kids_size_up_credit` 0.4; `attention_w_dwell/_photos/_zoom/_info` 0.4/0.25/0.2/0.15, `attention_dwell_clip_ms` 20 000, `_window` 200, `_min_own` 30, `_pop_median_ms`/`_pop_p75_ms` 2500/5000, `_zoom_min_dwell_ms` 200, `_info_min_dwell_ms` 400, `_fast_a` 0.2, `_fast_ms` 1200, `_fast_mult` 1.5, `_skip_y` 0.25, `_like_boost` 0.3; `profile_watermark_lag_sec` 60, `_full_recompute_weekday` 0, `_batch_users` 1000; `feed_log_meta_ttl_sec` 7200, `feed_policy_rev` 2609 |
| Shop | `shop_live_page_size` 10, `shop_w_taste` 28, `shop_w_store` 4, `shop_w_fresh` 0, `shop_live_w_fresh` 0, `shop_fresh_halflife_h` 72, `shop_taste_offseason_w` 0.3, `shop_taste_season_blend_days` 30, `shop_w_size/_price/_color/_complement/_city` 10/6/3/4/5, `shop_store_run_max` 3, `shop_store_repeat_penalty` 2, `shop_store_page_share` 0.5, `shop_soft_candidates_mult` 4, `shop_explore_epsilon` 0.15, `shop_smart_explore_eps_max/_min` 0.5/0.1, `_half_n` 40, `_sample` 300, `_relevance` 0.3, `shop_bubble_alert` 0.60, `shop_profile_slow_ms` 50, `shop_profile_ttl_sec` 300, `shop_profile_filter_memory_days` 30, `shop_feed_served_ttl_sec` 1800, `shop_feed_served_max` 3000, `shop_skip_days` 7, `shop_feed_hide_after_misses` 1 (1..2), `shop_color_feed_confidence` 0.55, `shop_color_feed_weight` 0.6 |

Мобильные константы (едут OTA): `SHOP_FEED_RELEASE = true`, `FEED_CARD_POLAROID = false`, `DECK_PREFETCH_AT = 3`, `DECISION_EVERY/KEEP/PAGE = 2/2/6`, `EXHAUSTED_REPOLL_MS = 90 000`, `DECK_TTL_MS = 30 мин`, `MAX_DUPLICATE_HOPS = 3`, `LOAD_MORE_SWIPE_WAIT_MS = 400`, `SHOP_FEED_PAGE_SIZE = 20`, `SHOP_PREFETCH_FRAMES = 3`, `INFO_OPENED_MIN_MS = 400`, `SHOP_INFO_OPENED_MIN_MS = 1000`.

### 4.17. Явное закрытие частых галлюцинаций

- **Лента Даром — по городу, не по району.** `district` хранит название города, соседних районов в выдаче нет; `_ADJACENCY` спит (§4.4).
- **Свайп вправо не морозит баллы и не создаёт заявку.** Это `Favorite`; баллов не касается и «Хочу забрать» (`Deal(REQUESTED)`, D-97), `HOLD` ставится только при принятии заявки отдающей (§5, §6).
- **Свайп вправо убирает вещь из своей ленты** (D-90), у других она остаётся. Прежнее «избранное остаётся в ленте» неверно.
- **Свайп влево не навсегда:** строка скипа живёт 7 дней, дальше вещь может вернуться; вручную — «Пропущенные» в течение 72 ч.
- **Колода, а не keyset**, при `FEED_DECK_ENABLED=true` (на проде `true` по записи 23.09). Keyset по `(feed_score, id)`, ε только на первой странице, FAIR-гейт и перестановка внутри страницы — это legacy-ветка (откат и фолбэк без Valkey).
- **Shop-лента без колоды:** снапшота в Valkey нет, скор считается SQL на каждой странице, пагинация — множество отданного или keyset-фолбэк.
- **Живой профиль Даром по умолчанию выключен** (`FEED_PROFILE_V2=off`); без `FEED_PROFILE_V2=on` колода Даром персонализирует только `+12·аффинность группы`. `user_category_taste` колода Даром не читает вообще.
- **Off-ramp благотворительности снят** (D-51): ни `needs_handoff`, ни `POST /items/{id}/handoff`, ни WS `item:handoff_offer` нет.
- **Undo-кнопки нет** с 2026-08-14.
- **Сессионного буста нет** (D-156): `feed:sess` никто не пишет и не читает, `FEED_W_SESS`/`SHOP_W_SESS` удалены.
- **Явного «не моё» нет** (отменено 2026-08-28): негатив только из поведения (скип, быстрый скип).
- **Страница 10, а не 20**, в обеих лентах: сервер режет `limit` клиента.
- **Скидки в скоре и фильтрах Shop нет** (D-157); **бонуса свежести в Shop нет** (D-163, вес 0 во всех режимах).
- **«Мой размер» в Shop не прячет товары без данных о размерах** (D-162).
- **`impressions` — не знаменатель спроса и отказов** (M6): знаменатель — решения; `impressions` только потолок ε-разведки.
- **Автоскрытие не срабатывает от одних «мимо»:** нужен дефект от нейромодуля или хотя бы одна жалоба.
- **Опт-ина на персонализацию нет** (D-127) и выключателя «лента без персонализации» нет; `users.taste_profile_opt_in` не читается.
- **Фора новизны `explore_rebate` не построена**, как и switchback-A/B и волна B.
- **`FEED_DECK_SHADOW=true` при включённой колоде ничего не делает.**
- **Kids не одна лента:** SWAP Kids — магазины (позиция `kids`), детское от людей — чип «Детское» в Даром (или детский режим Даром без Shop).
- **Монитор пузыря Shop при странице 10 не предупреждает никогда:** WARNING требует ≥ 20 карточек, а считается по первой странице (≤ 10); пишется только строка метрики. У колоды Даром Herfindahl считается по топ-20 колоды и работает.

---

## 5. Экономика баллов активности

> Ядро линии «Даром» (позиционирование Shop-first — §1; товары SWAP Shop баллов не имеют: у них нет хозяйки, состояния, баллов и сделки, `backend/app/models/enums.py`, комментарий перед enum'ами Shop). Всё ниже сверено с кодом на 2026-09-29, файлы-источники указаны в скобках. Все баллы и цены — **целые числа**: `amount` — `Integer` (`backend/app/models/points_transaction.py`), расчёт цены идёт целочисленной арифметикой без `float` (`backend/app/services/pricing.py`, докстринг). Параметры даны дефолтами `backend/app/core/config.py`; почти все переопределяются переменной окружения с тем же именем в верхнем регистре, прод-значения в репозитории не видны, если не оговорено иное.

### 5.1. Что такое баллы и чем они не являются

- Баллы — внутренняя метрика активности (отдал/взял) и тормоз заявок. **Не деньги и не платёжное средство**: юридическая модель — дарение между физлицами (ст. 572 ГК), эта формулировка — решение проекта (`CLAUDE.md`, «Экономика баллов», «Требования РФ» п. 5), а не логика отдельного модуля. В мобилке она обязательна на поверхности баланса: «Баллы — это твой показатель активности, а не деньги. Их нельзя вывести или купить.» (`mobile/src/lib/pointsText.ts::POINTS_NOT_MONEY`, выводится в `ProfileScreen`).
- В коде нет вывода баллов, конвертации в деньги, покупки баллов и прямого перевода между пользователями. Касса D-55 продаёт **кредиты примерки** — отдельный журнал `tryon_credits` с собственным типом `TryonCreditType` и двумя кошельками `TRYON`/`LOOK`; с баллами он не связан (`backend/app/models/enums.py::TryonCreditType`, `CreditWallet`; `backend/app/services/billing_service.py`). Подробно — §9.
- Ручной корректировки баллов из CRM нет. Единственная админская «корректировка» — `POST /admin/billing/adjust`, и она про кредиты примерки (`backend/app/api/admin.py`).

### 5.2. Баланс = Σ журнала (инвариант №1)

- Баланса-поля у `User` нет. `balance(user) = SUM(PointsTransaction.amount)`: `get_balance()` делает `SELECT coalesce(sum(amount), 0) WHERE user_id = …` (`backend/app/services/points_service.py`).
- Журнал `points_transactions` **append-only**: строки не меняются и не удаляются (`backend/app/models/points_transaction.py`, докстринг). Любая запись идёт через `points_service.apply_ledger_entry()` (или его обёртку `grant_signup_bonus`); вызывают его только `deal_service`, `auth_service` (через бонус), `referral_service`, `promo_service`, `promo_campaign_service` и дев-сид (`backend/app/dev_seed.py`). Скрипт `app/scripts/close_orphan_items.py` журнал только читает.

Поля строки журнала (`backend/app/models/points_transaction.py`):

| Поле | Назначение |
|---|---|
| `user_id` | владелец строки, FK `users.id`, `ondelete=CASCADE` |
| `type` | `PointsTxType` (§5.3) |
| `amount` | подписанное целое |
| `related_item_id` | id вещи, `BigInteger` без FK |
| `related_interest_id` | наследие удалённой модели `Interest` (D-18); новыми путями не заполняется |
| `related_deal_id` | id сделки, без FK |
| `related_referral_id` | id `Referral` для реферальной награды (D-132), без FK |
| `idempotency_key` | `String(120)`, **UNIQUE**; повтор той же мутации — `ON CONFLICT DO NOTHING` |
| `created_at` | из `IdCreatedMixin`; индекс `ix_points_tx_user_created (user_id, created_at)` |

### 5.3. Типы транзакций: знаки и где каждая пишется

Перечисление `PointsTxType` (`backend/app/models/enums.py`). Знаки по D-07: `SIGNUP_BONUS / RELEASE / CREDIT / REFERRAL_REWARD / PROMO > 0`, `HOLD < 0`, `DEBIT` и `REFERRAL_CLAWBACK < 0` и вне success-path.

| Тип | Знак | Где пишется (единственные точки в коде) | Ключ идемпотентности | Подпись в мобилке (`lib/pointsText.ts`) |
|---|---|---|---|---|
| `SIGNUP_BONUS` | + | первая верификация номера: `auth_service.get_or_create_user` → `points_service.grant_signup_bonus` (§5.5) | `signup:{user_id}` | «Стартовый бонус» |
| `HOLD` | − | отдающая **приняла** заявку: `deal_service.accept` (T1b), на получателя, `−price_points` | `hold:deal:{deal_id}` | «Зарезервировано» |
| `CREDIT` | + | сделка закрыта в пользу отдающей: `deal_service._settle_to_giver` — «Я забрала» (T3), авто-зачёт (T6), вердикт спора в пользу отдающей (T8) | `credit:deal:{deal_id}` | «Начислено за вещь» |
| `RELEASE` | + | возврат холда получателю, пять путей: отмена T4a/T4b (`cancel`) — `release:deal:{id}`; спор в пользу получателя (`admin_resolve`) — `release:deal:{id}:dispute`; снятие вещи хозяйкой (`cascade_delete_item`) — `release:deal:{id}:cascade`; снятие модератором (`moderator_takedown_item`) — `release:deal:{id}:takedown`; пост-спор `FRAUD_CONFIRMED` (`admin_resolve_post_dispute`) — `postdispute:release:deal:{id}` | см. слева | «Вернулись» |
| `DEBIT` | − | **только** вердикт `FRAUD_CONFIRMED` по пост-спору (D-59), отдающей, `−min(price, её баланс)`; строка не пишется, если сумма 0 | `postdispute:debit:deal:{id}` | «Списано» |
| `REFERRAL_REWARD` | + | подтверждение приглашения `referral_service.confirm` при исходе `CREDITED` и `referral_reward_points > 0` (§5.11) | `referral:{referral_id}` | «За приглашённую подругу» |
| `REFERRAL_CLAWBACK` | − | **нигде не пишется**: тип зарезервирован под админский разворот фрода, ручки нет; участвует только в сумме `referral_service.stats` | — | «Отмена награды за приглашение» |
| `PROMO` | + | погашение промокода: одноразового `promo_service.redeem` (§5.9) или кампании для листовок `promo_campaign_service.redeem_in` (§5.10) | `promo:{promo_code_id}` / `promo_campaign:{campaign_id}:{user_id}` | «По промокоду» |

Исторические ключи, которые больше не пишутся, но лежат в журнале: `release:deal:{id}:timeout` (снятый T5, D-141). В дев-сиде есть `seed-hold:{user_id}` (`backend/app/dev_seed.py`): это ручной скрипт с пометкой «NOT for production», в старт прод-контейнера он не входит (`backend/docker/start-api.sh` зовёт `app.seed`); перед пересевом он же удаляет строки журнала своих дев-пользователей — единственное место в коде, где строки журнала удаляются.

Журнал не обязан сходиться в ноль: списание получателя (HOLD, остающийся навсегда) и начисление отдающей (CREDIT) — независимые строки (mint/burn, D-07; `deal_service._settle_to_giver`, докстринг). Реферальная награда и промокоды — чистая эмиссия.

### 5.4. Атомарность и блокировки

Любая мутация баланса — внутри `points_service.atomic()` (одна транзакция), и `apply_ledger_entry()` выполняет строго по порядку (`backend/app/services/points_service.py`):

1. `pg_advisory_xact_lock(user_id)` — сериализует мутации одного пользователя до конца транзакции;
2. если строка с таким `idempotency_key` уже есть — возврат текущего баланса, `applied=False`, проверка овердрафта не повторяется;
3. пересчёт баланса **под локом**; если `balance + amount < 0` → `InsufficientPoints` (HTTP 422, `insufficient_points`). Обходного флага нет (`allow_negative` удалён, QS-L11). На этом уровне ошибка идёт **без** `details` (`with_details=False`): баланс в ней — баланс владельца строки, а вызывающим может быть другая сторона сделки;
4. `INSERT … ON CONFLICT (idempotency_key) DO NOTHING`.

**Уровень изоляции — READ COMMITTED, не SERIALIZABLE, сознательно.** Под READ COMMITTED каждый statement берёт новый снимок, поэтому `SUM` после ожидания лока видит все закоммиченные мутации; снимок SERIALIZABLE фиксировался бы до возврата из лока и пропустил бы овердрафт. Пару закрепляет тест `test_concurrent_hold_prevents_negative_balance` (докстринг `points_service.py`). Смена статуса связанной сущности (`Deal`, `Item`, промокод, реферал) обязана быть в том же `atomic()`-блоке.

Порядки блокировок, которые держат модули от дедлоков:

| Путь | Порядок | Источник |
|---|---|---|
| Сделки (переходы, трогающие вещь) | строка `Item` `FOR UPDATE` → строка `Deal` `FOR UPDATE` → `advisory(user)`; рейтинги двух сторон пересчитываются в порядке возрастания id. `giver_confirm`, `dispute`, `post_dispute` и вердикт пост-спора вещь не лочат: только строка `Deal` `FOR UPDATE` (+ advisory у вердикта) | `deal_service.py`, шапка модуля «ПОРЯДОК ЛОКОВ»; `_recompute_ratings` |
| Пост-спор `FRAUD_CONFIRMED` | оба advisory-лока сторон в порядке id до записей в журнал | `deal_service.admin_resolve_post_dispute` |
| Одноразовый промокод | строка кода `FOR UPDATE` → `advisory(user)` → глобальный лок эмиссии `pg_advisory_xact_lock(0x151, 0)` | `promo_service.redeem` |
| Промокод-кампания | `SET LOCAL lock_timeout = '3s'` → `advisory(user)` → «уже гасил?» → строка кампании `FOR UPDATE` → лок эмиссии кампаний `(0x151, 1)`; ожидание дольше 3 с → 503 `promo_busy` | `promo_campaign_service.redeem_in` |
| Реферальная награда | строка заявки `FOR UPDATE` → `advisory(пригласившая)` до подсчёта суточного капа | `referral_service.confirm` / `_decide` |

### 5.5. Стартовый бонус (`SIGNUP_BONUS`, D-01)

- Размер — **20 баллов**: `signup_bonus_points = 20` (`backend/app/core/config.py`; история D-01: 9 → 30 → 20, амендмент 2, owner). Переопределяется `SIGNUP_BONUS_POINTS` без сборки.
- Начисляется в `auth_service.get_or_create_user`: пользователь апсертится `ON CONFLICT (phone) DO NOTHING`, затем `grant_signup_bonus(session, user_id, signup_bonus_points)` с ключом `signup:{user_id}`; `applied=True` ровно один раз, это же значение возвращается как `is_new_user` (`backend/app/services/auth_service.py`, `backend/app/api/auth.py::verify`).
- Повторная верификация того же номера попадает в ту же строку `users` → бонуса нет. Если номер принадлежит мягко удалённому аккаунту, вход уходит в реактивацию (тот же `user_id`, бонуса нет). **После псевдонимизации удалённого аккаунта** (`phone_pseudonymize_days = 30`) номер в `users` заменён на `pseudo:{hmac}`, и новая регистрация создаёт новый `user_id` с новым ключом `signup:{new_id}` — по коду бонус начисляется снова; сверки с хэшем старого номера при выдаче бонуса нет (`backend/app/api/auth.py`, комментарий QS-L3; `auth_service.get_or_create_user`).
- Число 20 продублировано в клиентах и тексте ToS и обязано совпадать с конфигом: `mobile/src/screens/onboarding/OnboardingScreen.tsx`, `frontend-landing/src/components/PointsSection.vue` и `StepsSection.vue`, `backend/app/legal/tos.md` §6.1 (D-01, «Число захардкожено в четырёх местах»). На 2026-09-29 все четыре говорят 20.

### 5.6. Цена вещи: шкала D-02 и снижение отдающей (D-150)

**Шкала.** `system_price_points = round(Category.base_price_points × condition_factor)`, считается `pricing.compute_price_points` при одобрении модерацией (авто-путь и ручное одобрение из очереди, `backend/app/services/moderation_service.py`) и записывается через `pricing.apply_prices` — это единственное место, где после модерации рождается `price_points` (`backend/app/services/pricing.py`). До первого одобрения цены нет (`price_points = NULL`); при пересдаче вещь уходит в `PENDING` с прежней ценой — `item_service.resubmit_item` её сознательно не обнуляет до нового вердикта.

Множители состояния — точные дроби, округление half-up целыми: `price = (2 × base × num + den) // (2 × den)` (`pricing.py::_CONDITION_FACTOR`, `compute_price_points`):

| `ItemCondition` | Множитель | Дробь |
|---|---|---|
| `NEW` | 1.6 | 8/5 |
| `LIKE_NEW` | 1.35 | 27/20 |
| `GOOD` | 1.15 | 23/20 |
| `FAIR` | 0.8 | 4/5 |

Базы категорий (×3-шкала; 46 атомарных категорий в 10 группах, сид `_ATOMICS`, `backend/app/services/category_service.py`). При импорте модуля стоит guard: база не кратна 3 → `ValueError`.

| `base` | Атомарные категории |
|---|---|
| 3 | Домашняя обувь; Шапки, Шарфы и платки, Перчатки, Ремни, Очки, Украшения; Пижамы и халаты; Колготки; Детские аксессуары, Игрушки, Детские книги |
| 6 | Верх (Футболки и майки, Рубашки и блузки, Свитеры и кофты, Худи и свитшоты, Топы); Низ (Джинсы, Брюки, Юбки, Шорты, Легинсы); Клатчи и кошельки; Пляжная одежда; Детские футболки и кофты, штаны и шорты, платья и юбки, верхняя одежда, обувь, «Детская одежда (другое)»; Конструкторы и настольные игры |
| 9 | Платья, Комбинезоны, Сарафаны; Жакеты и пиджаки (D-0.17); Жилеты; Кроссовки и кеды, Ботинки и сапоги, Туфли, Босоножки; Сумки, Рюкзаки |
| 12 | Куртки, Пальто, Пуховики и парки, Плащи и ветровки |

Итоговые цены по шкале:

| `base` | NEW | LIKE_NEW | GOOD | FAIR |
|---|---|---|---|---|
| 3 | 5 | 4 | 3 | 2 |
| 6 | 10 | 8 | 7 | 5 |
| 9 | 14 | 12 | 10 | 7 |
| 12 | 19 | 16 | 14 | 10 |

Размер (`ItemSize`, D-52) на цену не влияет (`backend/app/models/enums.py::ItemSize`, докстринг). Бельё, носки и купальники как категории удалены (D-56, D-71).

**Снижение цены отдающей (D-150).** Три поля вещи (`backend/app/models/item.py`): `system_price_points` — снимок шкалы из модерации; `owner_price_points` — число, которое ввела отдающая (`NULL` = не снижала); `price_points` — итоговая цена, **только её** читают сделка (HOLD/CREDIT), гард D-97, лента и журнал.

- `PATCH /items/{id}/price {price_points}` (`backend/app/api/items.py::lower_item_price`): только владелица (чужая → 404); строка вещи `FOR UPDATE` (тот же Item-first лок, что у заявки); вещь не `ACTIVE` или без цены → 409 `price_locked` («Цену можно менять, только пока вещь в ленте и её никто не попросил.»); значение выше `system_price_points` → 422 `price_out_of_range` (ниже `MIN_PRICE_POINTS = 1` отсекает ещё схема `ItemPriceIn`, `ge=1` — обычный 422 валидации). Прислать саму шкалу = вернуть шкалу (`owner_price_points` обнуляется). Поднять выше шкалы нельзя, ноль нельзя (нулевые HOLD/CREDIT сломали бы инвариант знаков, `pricing.py::MIN_PRICE_POINTS`).
- Полная повторная модерация (правка вещи идёт через `POST /items/{id}/resubmit`, §7) пересчитывает шкалу через `apply_prices`: выбор отдающей сохраняется, пока он ниже новой шкалы; если новая шкала не выше выбора, действует шкала, а выбор забывается. Текстовый «умный пасс» D-114 (фото и категория не менялись) цену не пересчитывает вовсе (`moderation_service._apply_text_only_approval`).
- Баллы при снижении не создаются и не сгорают: сколько заморозит получатель, столько получит отдающая. Получателю пометок «цена снижена» нет (D-150).
- Мобилка: «Мои вещи» → меню → «Снизить баллы», пункт виден только у `ACTIVE`-вещи с ценой > 1 (`mobile/src/screens/items/MyItemsScreen.tsx`, `components/items/LowerPriceSheet.tsx`).
- Цена меняется только в `ACTIVE`, поэтому у вещи с живой заявкой или сделкой она заморожена; холда на `ACTIVE`-вещи быть не может (§6.2).

### 5.7. Резерв заявок: гард D-97

У заявки (`Deal.REQUESTED`) холда нет, но её цена резервируется проверкой на входе (`deal_service.request`):

- `committed = Σ Item.price_points` по живым `REQUESTED`-сделкам, где пользователь получатель — **строго** `REQUESTED`, без `AGREED/GIVER_CONFIRMED/DISPUTED` (у тех цена уже сидит в балансе настоящим HOLD) (`points_service.get_committed`).
- Условие заявки: `balance − committed ≥ price`. Иначе 422 `insufficient_points` с текстом «Нужно N баллов, у тебя M свободно (K в других заявках).» (или «Нужно N баллов, у тебя M.» при `committed = 0`) и структурными `details {need, free, committed}` (`points_service.InsufficientPoints`); `free` клампится в 0 вызывающим (`deal_service.request`).
- С 2026-09-03 проверка идёт под `pg_advisory_xact_lock(получатель)`, взятым после лока строки вещи: две параллельные заявки одного человека на разные вещи сериализуются (D-133).
- **Потолка числа живых заявок нет.** `DEAL_MAX_LIVE_REQUESTS` был реализован и удалён владельцем 2026-09-03: «замок — это баллы» (D-133, п. 8).
- На принятии жёсткая проверка повторяется уже без `committed`: `get_balance(получатель) < price` → сделка отменяется (§6.5).

### 5.8. Поток баллов по сделке (сводка)

Подробности переходов — §6. `P` — `price_points`, получатель Б, отдающая М.

| Путь | Журнал | Б | М |
|---|---|---|---|
| Свайп вправо (избранное) | — | без изменений | — |
| «Хочу забрать» → `REQUESTED` | — (только гард D-97) | без изменений, `committed += P` | — |
| Отклонение, таймаут окна, отзыв заявки, нехватка на принятии | — | без изменений | — |
| «Принять» → `AGREED` | `HOLD(−P)` Б | −P (в `held`) | — |
| «Я отдала» → `GIVER_CONFIRMED` | — | −P (в `held`) | — |
| «Я забрала» / авто-зачёт T6 / спор в пользу М → `COMPLETED` | `CREDIT(+P)` М; HOLD Б остаётся навсегда | −P | +P |
| Отмена после принятия, спор в пользу Б, снятие вещи хозяйкой или модератором | `RELEASE(+P)` Б | 0 | — |
| Авто-зачёт, затем пост-спор `FRAUD_CONFIRMED` | дополнительно `DEBIT(−min(P, баланс М))` М и `RELEASE(+P)` Б | 0 | +P − min(P, баланс М) |

### 5.9. Промокоды: одноразовые (D-151)

Код выпускает супер-админ в CRM, гасит пользователь в профиле («Есть промокод?» → шторка `PromoCodeSheet`, `mobile/src/screens/profile/ProfileScreen.tsx`). Один код — одно погашение (`backend/app/services/promo_service.py`, `backend/app/models/promo_code.py`, `backend/app/api/promo.py`, `backend/app/api/admin_promo.py`).

- **Выключатель** `promo_enabled = False`. Ручка погашения отвечает 503 `promo_disabled`, если флаг выключен или пуст `promo_code_hmac_key`; в проде `promo_enabled=true` с ключом короче 32 символов — ошибка конфига (`config.py`, `_forbid_insecure_prod`).
- **Код:** 12 символов из алфавита `23456789ABCDEFGHJKMNPQRSTVWXYZ` (Crockford без 0/O/1/I/L, ≈59 бит, `secrets.choice`), показ `XXXX-XXXX-XXXX`; ввод нормализуется (верхний регистр, без пробелов, дефисов и тире). В БД — только `code_hash = HMAC-SHA256(promo_code_hmac_key, код)` (UNIQUE) и `code_last4`; полный код отдаётся один раз в ответе на создание (с `Cache-Control: no-store`), в логи, аналитику и аудит не попадает. Уникальность хэша при выпуске проверяется по обеим таблицам промокодов.
- **Модель `promo_codes`:** `points` (CHECK > 0), `expires_at`, `created_by_id`, `revoked_at/revoked_by_id`, `redeemed_by_id/redeemed_at`. Статус вычисляется: redeemed → revoked → expired → active.
- **Параметры:** номинал 1…`promo_code_max_points = 20` (проверка в `admin_promo.create_code`, 422 сверх); срок `promo_code_ttl_days = 30`; гасить может аккаунт старше `promo_min_account_age_hours = 1`; пожизненно на человека `promo_user_lifetime_max_points = 100` (Σ всех `PROMO` пользователя, включая кампании); суточная эмиссия одноразовых `promo_daily_emission_max_points = 100` — Σ `PROMO` с ключом `promo:%` с начала **московских** суток (кампании сюда не входят, security 29.09 H-1).
- **Погашение** `POST /promo/redeem {code}` (≤ 32 символа, `ActiveUser` — забаненный получает 403 `account_banned`): лимиты попыток → `promo_service.redeem` в одной транзакции (порядок локов §5.4). Все содержательные отказы — **один** ответ 400 `promo_invalid` «Промокод недействителен.»: кода нет, истёк, отозван, погашен кем угодно, погашающий модератор / супер-админ / учётка CRM / посевной аккаунт (`_is_privileged`), удалён, аккаунт моложе часа, пожизненный лимит, суточная эмиссия. Часы проверки — `now()` транзакции (сутки считаются по тем же часам, что `created_at` строки журнала). Успех → 200 `{points, balance}`, строка `PROMO` с ключом `promo:{id}`, аналитика `promo_redeemed {points}` без user_id.
- **Лимиты попыток** (`backend/app/core/ratelimit.py::enforce_promo_attempt`, фиксированные окна, инкремент и TTL одной транзакцией Valkey): `promo_attempts_user_per_hour = 5`, `promo_attempts_user_per_day = 20`, `promo_attempts_subnet_per_hour = 20` (подсеть /24 или /64). Окна тратят **все** попытки, включая успешные. Каждый `promo_invalid` — +1 к суточному счётчику неудач; на `promo_fail_block_threshold = 10` — блок погашения на `promo_fail_block_hours = 24` (`record_promo_failure`). Превышение — 429 «Слишком много попыток. Попробуй позже.».
- **CRM** (только `SuperAdminUser`, второй фактор D-87): `POST /admin/promo-codes {points}` → 201 с полным кодом; `GET /admin/promo-codes?status=all|active|redeemed|revoked|expired&page&limit` (limit ≤ 200); `POST /admin/promo-codes/{id}/revoke` (погашенный → 409 `promo_already_redeemed`, повторный отзыв тихий). Аудит `PROMO_CODE_CREATED` / `PROMO_CODE_REVOKED` с last4 и номиналом.

### 5.10. Промокоды для листовок: кампании (D-166)

Один код на многих, каждому один раз. Отдельная сущность рядом с D-151; общие с одноразовыми только формат и генерация кода, ключ `PROMO_CODE_HMAC_KEY`, ручка `POST /promo/redeem`, единый отказ `promo_invalid`, лимиты попыток и тип строки `PROMO` (`backend/app/services/promo_campaign_service.py`, `backend/app/models/promo_campaign.py`, `backend/app/api/admin_promo_campaigns.py`).

- **Таблицы.** `promo_campaigns`: `label` (≤ 80), `code_hash` (UNIQUE), `code_last4`, `code_cipher` — сам код, зашифрованный AES-GCM ключом, выведенным HKDF из `promo_code_hmac_key` (владельцу он нужен для допечатки листовок), `points` (CHECK > 0), `expires_at`, `max_redemptions` (CHECK 1…1000), `daily_max_redemptions` (CHECK 1…`max_redemptions`), `redemptions_count`, `created_by_id`, `revoked_*`. `promo_campaign_redemptions`: `campaign_id` (FK `RESTRICT`), `user_id` (`SET NULL`), `points`, `created_at`, **UNIQUE (campaign_id, user_id)**. Статус вычисляется: revoked → expired → exhausted (`redemptions_count ≥ max_redemptions`) → active.
- **Выпуск:** номинал ≤ `promo_code_max_points = 20`; срок `expires_in_days` 1…365, по умолчанию 90 (`DEFAULT_TTL_DAYS`); `max_redemptions` 1…1000 (`MAX_REDEMPTIONS`); `daily_max_redemptions` по умолчанию `min(30, max_redemptions)` (`DEFAULT_DAILY_MAX_REDEMPTIONS = 30`), больше общего потолка — 422. Код вручную задать нельзя.
- **Погашение.** `promo_service.redeem` сначала ищет HMAC среди одноразовых; не нашёл — передаёт в `promo_campaign_service.redeem_in` в той же транзакции. Порядок: `SET LOCAL lock_timeout = '3s'` → `advisory(user)` → «уже гасил эту кампанию?» → строка кампании `FOR UPDATE` → лок эмиссии кампаний `(0x151, 1)`. Любое ожидание лока дольше 3 с (SQLSTATE `55P03`) → **503 `promo_busy`** «Сейчас много желающих. Попробуй ещё раз через минуту.»; это не неудача, счётчик неудач не растёт.
- **Проверки кампании** (все отказы — `promo_invalid`): не отозвана, не истекла, не исчерпана; погашений этой кампании за московские сутки < `daily_max_redemptions`; не привилегированный и не удалённый пользователь; возраст аккаунта ≥ `promo_campaign_min_account_age_hours = 0`; ещё не гасил; Σ `PROMO` пользователя + номинал ≤ `promo_user_lifetime_max_points = 100` (общий с одноразовыми); Σ погашений **всех** кампаний за московские сутки + номинал ≤ `promo_campaign_daily_emission_max_points = 500` (свой бюджет; ключи журнала `promo_campaign:%`).
- Одно погашение на человека держат три уровня: проверка под user-локом, UNIQUE в `promo_campaign_redemptions`, ключ журнала `promo_campaign:{id}:{user_id}`. Успех: строка `PROMO`, строка погашения, `redemptions_count += 1`, аналитика `promo_campaign_redeemed {points, campaign_id}`.
- **CRM** (только `SuperAdminUser`): `POST /admin/promo-campaigns` → 201 с полным кодом (`no-store`); `GET /admin/promo-campaigns?status=all|active|exhausted|expired|revoked`; `POST /admin/promo-campaigns/{id}/reveal-code` → полный код, каждый показ — аудит `PROMO_CAMPAIGN_CODE_REVEALED`; `POST /admin/promo-campaigns/{id}/revoke` (прошлые погашения остаются, повтор тихий); `GET /admin/promo-campaigns/{id}/redemptions` — кто и когда погасил.
- Известно и принято (D-166): общий Wi-Fi упирается в лимит попыток подсети (20/час); аккаунт, созданный заново после псевдонимизации, может погасить кампанию ещё раз.

### 5.11. Реферальная награда (D-132)

- Приглашённый проходит по ссылке `{referral_link_base}/i/{token}` (дефолт `https://swapswap.ru`), оставляет номер; хранится только `HMAC(referral_phone_hmac_key, номер)`, заявка живёт `referral_claim_ttl_days = 30` дней. Пустой `referral_phone_hmac_key` выключает ветку заявок целиком (`referral_service.hmac_enabled`). После первого входа по SMS приложение показывает «Тебя пригласила …»; «Да, всё верно» → `POST /referrals/confirm`, «Это не я» → заявка физически удаляется (`backend/app/services/referral_service.py`, `backend/app/api/referrals.py`). Анти-абьюз формы и полный контракт — `docs/architecture/referral-spec.md`, §18.
- **Награда пригласившей:** `referral_reward_points = 0` в коде. При нуле `Referral(CREDITED)` создаётся, строка журнала **не пишется** и суточный кап не считается. D-132 велит выкатывать с `7`; прод-значение в репозитории не записано (`referral-spec.md`, шапка).
- При награде > 0: `REFERRAL_REWARD(+referral_reward_points)` пригласившей в одной транзакции с `Referral`, ключ `referral:{referral_id}`; кап `referral_daily_cap = 5` начислений за **скользящие 24 часа** (`_CAP_WINDOW`), считается под advisory-локом пригласившей.
- Исходы (`ReferralStatus`, один на приглашённого, UNIQUE `invitee_user_id`): `CREDITED`; `VOID_SELF` (своя ссылка); `VOID_REFERRER_GONE` (пригласившая удалена или под активным баном); `VOID_CAP_EXCEEDED`. `VOID_FRAUD` и `VOID_DECLINED` объявлены, но не пишутся; разворота из CRM (`REFERRAL_CLAWBACK`) нет.
- Приглашённый ничего сверх стартового бонуса не получает.

### 5.12. Что к баллам не относится

- **Бонус за подключение Telegram-бота — это кредиты примерки, не баллы.** `billing_service.grant_bot_bonus` пишет `TryonCreditType.BOT_BONUS` на `tryon_bot_bonus_credits = 2` в кошелёк `TRYON`, ключ `botbonus:{user_id}`, один раз на пользователя и на tg-аккаунт (`backend/app/services/billing_service.py`, `config.py`). Там же приветственный грант `tryon_welcome_credits = 3` (`welcome:{user_id}`). Подробно — §9 и §12.
- Загрузка вещи, свайпы, гардероб, образы, Shop баллов не начисляют и не списывают.

### 5.13. Отображение баланса: available / held / committed

`points_service.get_balance_detail()` возвращает тройку (`backend/app/services/points_service.py`):

- `available` = `Σ amount` — тратимый баланс; холды отрицательны и уже вычтены;
- `held` = `Σ(−amount)` по строкам `HOLD`, чья сделка сейчас в `AGREED / GIVER_CONFIRMED / DISPUTED` (`_HELD_DEAL_STATUSES`; `DISPUTED` включён — холд заморожен до вердикта, QS-M13/B-65). Это справочная цифра «вернётся, если сделка сорвётся», в `available` она уже учтена;
- `committed` = цены живых `REQUESTED`-заявок пользователя (D-97); из `available` **не** вычтены, но гард заявок их резервирует.

API (`backend/app/api/points.py`, `backend/app/schemas/points.py`):
- `GET /points/balance` → `BalanceRead {balance, available, held, committed}`, `balance == available` (поле оставлено ради контракта Sprint 1);
- `GET /points/transactions?page=&limit=` — история, offset-пагинация, `limit` зажат в 1…100 (по умолчанию 20), сортировка `created_at DESC, id DESC`; строка `PointsTransactionRead {id, type, amount, related_item_id, related_interest_id, created_at}` (без `related_deal_id`).

Мобилка (`mobile/src/screens/profile/ProfileScreen.tsx`): крупно `available`, под ним «Растут, когда твои вещи кто-то забирает.», юридическая строка `POINTS_NOT_MONEY` и ссылка «Есть промокод?»; если `held > 0` — пилюля с замком и числом, если `committed > 0` — пилюля с ладонью и числом; фразы «… в резерве — вернётся после сделки» и «… занято твоими заявками» — только `accessibilityLabel` для скринридера, на экране их нет. Свободный остаток `max(available − committed, 0)` считает только корешок в ленте (`mobile/src/lib/claimStub.ts::freePoints`, вызывается из `FeedScreen.tsx`); остальные входы заявки полагаются на ответ сервера. CRM видит ту же тройку в карточке пользователя (`backend/app/services/admin_user_service.py`, §15).

## 6. Механика Даром: свайп → избранное → заявка → сделка → подтверждение → спор → рейтинг

> Главный источник галлюцинаций у сторонних моделей. Одной строкой: **свайп вправо = закладка в избранное без баллов; сделку начинает получатель кнопкой «Хочу забрать» (заявка, вещь уходит из ленты, холда нет); отдающая принимает или отклоняет; баллы замораживаются только на принятии; передача подтверждается двумя кнопками по очереди («Я отдала» → «Я забрала»), никакого кода из цифр нет.** Пивот — D-18; полная схема переходов T1a–T9 — `docs/architecture/deal-flow.md` (сверена с кодом 2026-09-29). Источник правды — `backend/app/services/deal_service.py`, роутер `backend/app/api/deals.py`, воркер `backend/app/workers/deal_timeout.py`. Экономика — §5, уведомления — §12, модерация и CRM — §7 и §15.

### 6.1. Свайп: вправо = избранное, влево = «мимо»

| Жест | Endpoint | Что происходит | Баллы |
|---|---|---|---|
| Вправо (сердце) | `POST /swipes/right {item_id, …сигналы}` | `favorite_service.add_favorite`: строка `Favorite(user_id, item_id)`, `favorite_count += 1` только на реальной вставке; вещь **остаётся в ленте у всех** | нет |
| Влево («мимо») | `POST /swipes/left {item_id, …}` | `swipe_service.skip`: строка `SwipeLeft` (UNIQUE user+item), `left_count += 1` на реальной вставке | нет |

- `Favorite` без статусной машины: `UNIQUE(user_id, item_id)`, повтор — `ON CONFLICT DO NOTHING` (`backend/app/models/favorite.py`, `backend/app/services/favorite_service.py`). Своё — 422 `self_favorite`. Добавить можно только видимую вещь: `ACTIVE`, либо вещь, по которой у пользователя живая сделка; иначе 404 (защита от перебора id).
- Тот же сервис доступен ручками `POST /favorites/{item_id}`, `DELETE /favorites/{item_id}`, `GET /favorites`, `GET /favorites/all` (вещи + товары Shop при `shop_feed_enabled`, §3) (`backend/app/api/favorites.py`).
- **Первый интерес к вещи** (реальная вставка, когда у вещи 0 избранных и 0 заявок) — только на пути `POST /favorites/{item_id}`, не на `/swipes/right`: WS `item:watched` владелице раз в 7 дней на вещь (Valkey NX `watched:{item_id}`, TTL 604 800 с); пуш — только если у неё ≤ 3 `ACTIVE`-вещей (`_WATCHED_PUSH_MAX_ACTIVE`, D-129).
- **Лимит свайпов.** С D-18 свайпы бесплатны. Анти-DoS-потолок `swipe_signal_rate_per_min = 90` и `swipe_signal_rate_per_day = 3000` на пользователя действует **только при `feed_signals_enabled = true`** (дефолт `False`; по записи владельца от 23.09 на проде `true` — `docs/operations/feed-v2-rollout.md`); при падении Valkey лимитер пропускается, свайп проходит (`backend/app/api/swipes.py::_enforce_signal_limit`, `core/ratelimit.py::enforce_swipe_signal`). На `POST/DELETE /favorites` превышение потолка не блокирует действие, а только перестаёт писать сигнальный след.
- **«Пропущенные» (D-31):** `GET /swipes/missed` — последние «мимо» по всё ещё `ACTIVE`-вещам живых владельцев в окне `swipe_missed_window_hours = 72`, не больше `swipe_missed_max = 10`; `POST /swipes/missed/{item_id}/reclaim` снимает скип, вещь возвращается в ленту, без баллов. Строки `SwipeLeft` физически удаляются через `swipe_left_retention_days = 7` дней со сворачиванием в `Item.left_count_archived` (`backend/app/workers/retention.py::cleanup_swipe_lefts`); что после этого делает лента — §4.
- Производный статус карточки в избранном (`favorite_service.list_favorites`, поле `state`): `mine` (у меня живая сделка по вещи), `gone` (хозяйка удалила аккаунт, или вещь `HANDED_OVER`/`REJECTED`/`WITHDRAWN`/прочее), `available` (`ACTIVE`), `pending` (`PENDING_ACCEPTANCE`), `reserved` (`RESERVED`), `paused` (`PENDING`/`NEEDS_REVIEW` — вещь на перепроверке). Хранится только строка `Favorite`, состояние вычисляется на чтении.
- Модели `Interest` и enum'а `InterestStatus` в коде **нет** (D-18).

### 6.2. Заявка «Хочу забрать» (T1a)

`POST /items/{item_id}/request?source=…` → `deal_service.request` (`backend/app/api/items.py::request_item`).

Роутер до сервиса: `ActiveUser` (временный бан → 403 `account_banned`); пустое имя профиля → 403 `profile_name_required`; rate-limit `enforce_request` (ниже). `?source=` — вход для аналитики, allowlist `CLAIM_SOURCES = {feed_prompt, favorites, profile, feed_detail}`, неизвестное значение молча становится `None`; значение уходит только в props события `deal_requested` (D-133 §7). Мобилка шлёт `feed_prompt` (корешок в ленте), `favorites` (избранное) и `profile` (шторка вещи из профиля) (`mobile/src/api/deals.ts::ClaimSource`).

Сервис, одна транзакция, проверки по порядку:
1. строка вещи `FOR UPDATE`; нет → 404 `not_found`;
2. пара заблокирована в любую сторону (D-63) → тот же 404;
3. живая сделка по вещи — моя → 409 `already_requested` c `details {mine: true}`;
4. чужая живая сделка, пока вещь в `PENDING_ACCEPTANCE` → 409 `already_requested`, `details {mine: false}`;
5. любой другой не-`ACTIVE` статус или нет цены → 409 `item_not_available` «Вещь уже недоступна — кто-то опередил.» без details (иначе оракул «по вещи идёт сделка»);
6. своя вещь → 422 `self_request`;
7. хозяйка удалила аккаунт → 409 `owner_unavailable` (B-85);
8. `pg_advisory_xact_lock(получатель)` → гард D-97: `balance − committed < price` → 422 `insufficient_points` с `details {need, free, committed}` (§5.7);
9. вставка `Deal(REQUESTED)` в SAVEPOINT; сработал `uq_deal_live_item` → 409 `already_requested` с честным `mine`.

Эффект: **холда нет, журнал пуст**; `Item: ACTIVE → PENDING_ACCEPTANCE` (вещь уходит из ленты у всех); `request_count += 1`; своя строка `Favorite` удаляется (с `favorite_count − 1`); при первой успешной заявке сервер ставит `users.request_hint_seen_at`. Город вещи против города получателя в `request` не проверяется. Отдающей — WS `deal:requested` с названием вещи, `created_at` и trust-профилем запросившей (имя, аватар, рейтинг, число завершённых сделок) и пуш; если отдающая — посевной аккаунт (D-86), оператору уходит ops-уведомление (D-88).

**Rate-limit заявок (D-04)** — ключи конфига исторически называются `swipe_*`, но с D-18 ограничивают именно заявку (`backend/app/core/ratelimit.py::_request_windows`): `swipe_rate_user_per_window = 20` за `swipe_rate_user_window_sec = 3600`; всплеск `swipe_burst_user_per_window = 10` за `swipe_burst_user_window_sec = 300`; с IP `swipe_rate_ip_per_window = 100` за `swipe_rate_ip_window_sec = 3600`. Превышение — 429.

Single-slot: частичный уникальный индекс `uq_deal_live_item (item_id) WHERE status <> 'CANCELLED'` — одна не-отменённая сделка на вещь (включая `COMPLETED`); после отмены вещь можно запросить снова, в том числе тому же человеку (`backend/app/models/deal.py`).

### 6.3. Корешок: заявка прямо из ленты (D-133)

- После подтверждения сервером свайпа вправо внутри рамки карточки появляется **корешок** — талон с фото сохранённой вещи, ценой против свободного остатка (`available − committed`) и кнопкой «Хочу забрать». Тап шлёт тот же `POST /items/{id}/request?source=feed_prompt`; экономика не меняется (`mobile/src/components/feed/ClaimStub.tsx`, редьюсер `mobile/src/lib/claimStub.ts`, `mobile/src/screens/feed/FeedScreen.tsx`).
- Таймеры `CLAIM_MS` (`lib/claimStub.ts`): предложение 6 с, первая заявка в жизни 8 с (строка «Хозяйка увидит твой профиль. На ответ у неё 12 часов.»; признак — серверный `request_hint_seen` из `/users/me`), «Заявка отправлена · Отменить» 3 с, «отменена» 2,5 с, «уже забрали / хозяйка ушла / хозяйка уже приняла» 3 с, ошибка 8 с, со скринридером 15 с; «сначала имя» и запрос в полёте — без таймера. Ack сервера позже 4 с после свайпа — корешок не показывается.
- Крестик во всех состояниях: в предложении = «Оставить в избранном», после отправки только прячет. После **трёх явных отказов** за сессию (крестик, «Оставить», полный таймаут) корешок не показывается до холодного старта (`CLAIM_SUPPRESS_AFTER = 3`); свайп дальше, подмена следующим правым свайпом, навигация и сброс колоды отказом не считаются; успешная заявка из корешка сбрасывает счётчик.
- «Отменить» после отправки = `POST /deals/{id}/withdraw` (§6.4), затем клиент повторно ставит избранное (`swipeRight` без сигналов): `request` удалил `Favorite`, `withdraw` его не восстанавливает.
- Ошибки рисуются из структурных `details`: `already_requested.mine`, `insufficient_points.{need, free, committed}`.

### 6.4. Отзыв заявки получателем (T1d, D-97)

`POST /deals/{deal_id}/withdraw` → `deal_service.withdraw` (`CurrentUser`, только получатель, иначе 404).
- Только из `REQUESTED` (иначе 409 `deal_not_requested` «Заявка уже принята — используй отмену сделки.»); повтор по уже `CANCELLED` — идемпотентный ответ, причина не переписывается.
- `Deal → CANCELLED`, `cancel_reason = RECEIVER_WITHDRAW`, `cancelled_by = получатель`; `Item: PENDING_ACCEPTANCE → ACTIVE`; **`request_count − 1`** (отзыв не считается спросом — защита от накрутки своей вещи циклом «заявка → отмена»). Журнал пуст, рейтинг не трогается (`accepted_at` NULL), квота честных отмен не тратится.
- Только на реальном переходе: WS `deal:cancelled {reason: RECEIVER_WITHDRAW}` и пуш отдающей, `item:available` тем, у кого вещь в избранном.
- Кнопка отзыва бессрочна (в «Свопах» и в корешке 3 с после отправки); окна отмены нет (D-133, отклонённое условие PM).

### 6.5. Решение отдающей: принять (T1b) / отклонить (T1c) / окно ответа

Отдающая видит заявку в шторке `AcceptCard` (`mobile/src/components/deals/AcceptCard.tsx`): название вещи текстом (фото в шторке нет), аватар и имя, строка доверия (`trustLine`, §6.16), отсчёт окна «Примите заявку, пока пользователь ожидает. Оставшееся время …», кнопки «Принять» / «Отклонить». Закрыть шторку = отложить. Заявки, пришедшие офлайн, подтягиваются `GET /deals/incoming` (`deal_service.list_incoming_requests`).

**T1b «Принять»** — `POST /deals/{id}/accept` (`ActiveUser`: забаненная не может принять):
- только отдающая и только из `REQUESTED` (иначе 409 `deal_not_requested`); повтор при `AGREED` идемпотентен;
- `advisory(получатель)` и проверка `get_balance(получатель) < price`. Не хватает (потратил, пока ждал) → `Deal → CANCELLED` (`INSUFFICIENT_BALANCE`), `Item → ACTIVE`, ответ 422 `receiver_insufficient` «У получателя не хватило баллов — вещь вернулась в ленту.» (получателю при этом ни WS, ни пуша роутер не шлёт);
- иначе **здесь ставится HOLD**: `HOLD(−price)` получателю, ключ `hold:deal:{id}`; `Deal → AGREED`, `accepted_at = now`; `Item → RESERVED`; системное сообщение в чат «Договоритесь, где и когда встретитесь. Вещь ждёт вас.» (`chat_service.SEED_AGREED_TEXT`); пересчёт рейтингов обеих; WS `deal:accepted` и пуш получателю.

**T1c «Отклонить»** — `POST /deals/{id}/decline`: только из `REQUESTED` (иначе 409); `Deal → CANCELLED` (`GIVER_DECLINE`), `Item: PENDING_ACCEPTANCE → ACTIVE`; холда не было → ни RELEASE, ни штрафа. WS `deal:declined` получателю с названием вещи, пуш ему же, `item:available` избранщикам.

**Окно ответа** — `deal_request_timeout_hours = 12` (D-174, было 6) от `Deal.created_at`: истёкшую заявку закрывает воркер (§6.8) с `REQUEST_TIMEOUT`, без журнала и штрафа. За час до сгорания отдающей уходит пуш `deal:request_expiring`. Мобилка дублирует 12 ч константой `DEAL_REQUEST_TIMEOUT_HOURS` для отсчёта (`mobile/src/lib/deal.ts`).

### 6.6. Двухфазное подтверждение передачи (T2 → T3) и состояние вещи (D-54)

**T2 «Я отдала»** — `POST /deals/{id}/giver-confirm`: только отдающая, только из `AGREED` (иначе 409 `deal_not_agreed`), повтор идемпотентен. `→ GIVER_CONFIRMED`, `giver_confirmed_at = now`. **Журнала нет**: шаг только взводит кнопку получателя и таймер авто-зачёта T6. WS `deal:giver_confirmed` обеим, пуш только получателю.

**T3 «Я забрала»** — `POST /deals/{id}/receiver-confirm {condition_ok?}`: только получатель; из `AGREED` → 422 `giver_not_confirmed` «Сначала отдающий подтверждает передачу.» (строгая очерёдность); иной статус → 409. `→ COMPLETED`: `CREDIT(+price)` отдающей (`credit:deal:{id}`), HOLD получателя остаётся его постоянным списанием (отдельного `DEBIT` нет, D-07), `Item → HANDED_OVER`, `settled_by = RECEIVER`, `settled_at`, `receiver_confirmed_at`, пересчёт рейтингов. WS `deal:completed` обеим с `role`, отдающей ещё `credit = price` для церемонии «Вещь дома» (D-47); пуш только отдающей.

**Состояние (D-54).** Перед вызовом клиент показывает шторку «Вещь как на фото?» — «Да, всё ок» / «Хуже, чем на фото» (`mobile/src/components/deals/ConditionConfirmSheet.tsx`). `condition_ok = false` → штраф рейтингу отдающей `condition_mismatch_penalty = 0.15` и событие `deal_condition_mismatch`; **расчёт баллов не меняется** (у получателя нет денежного рычага). `true` → событие `deal_condition_ok`. Пустое тело (старые клиенты) — без штрафа. Учитывается только на вызове, который закрывает сделку.

### 6.7. Отмена после принятия (T4a/T4b) и квота честных отмен

`POST /deals/{id}/cancel` → `deal_service.cancel`:
- `AGREED` — может любая сторона (T4a); `GIVER_CONFIRMED` — только получатель (T4b), отдающая → 422 `giver_cannot_cancel` «После «Я отдала» отменить нельзя.»; прочие статусы → 409 `deal_not_cancelable`; повтор по `CANCELLED` — идемпотентный ответ **до** начисления штрафа.
- Эффект: `RELEASE(+price)` получателю (`release:deal:{id}`), `Item → ACTIVE`, CREDIT нет; `cancel_reason = USER_CANCEL_PRE_MEET` (из `AGREED`) или `USER_CANCEL_POST_CONFIRM` (из `GIVER_CONFIRMED`); системное сообщение в чат без имён; пересчёт рейтингов обеих; WS `deal:cancelled` обеим, пуш только второй стороне; `item:available` избранщикам.
- **Штрафы:** отменившая отдающая — `giver_cancel_penalty = 0.0` (амендмент D-81 2026-08-03, было 0.1); отменивший получатель — `receiver_cancel_penalty = 0.05`. Штраф не начисляется, если отмена попала в квоту.
- **Квота честных отмен (D-81):** `free_cancels_quota = 2` амнистированных отмен за `free_cancels_window_days = 30` (скользящее окно по `cancelled_at`). Действует **только до «Я отдала»** (T4a): такая отмена помечается `Deal.rating_exempt = true` — без штрафа и вне знаменателя рейтинга отменившего; флаг замораживается в строке. Сверхквотные отмены квоту не расходуют. Контрагенту чужая отмена до «Я отдала» не засчитывается никогда (§6.16).

### 6.8. Воркер таймаутов: окно ответа, авто-зачёт, напоминания

`run_deal_timeouts` — ARQ-крон каждые 5 минут (`backend/app/workers/worker.py`, `cron(run_deal_timeouts, minute=0,5,…,55)`; `backend/app/workers/deal_timeout.py`). Файла `workers/expiry.py` нет. Переходы в БД срабатывают серверно при любом состоянии клиента. WS-события воркер публикует в Valkey-канал `ws:fanout`, веб-процессы доставляют их в свои сокеты (`backend/app/ws/manager.py`, `set_publisher` в `workers/worker.py` и `main.py`); докстринг `deal_timeout.py` про «best-effort, у воркера нет сокетов» устарел. Мобилка дополнительно перечитывает сделки при фокусе экрана. Пуши из воркера уходят через `push_service` (D-129).

| Шаг | Условие | Параметр | Действие |
|---|---|---|---|
| T1c авто-отклонение | `REQUESTED`, `created_at` старше окна | `deal_request_timeout_hours = 12` | `→ CANCELLED` (`REQUEST_TIMEOUT`), `Item → ACTIVE`; без журнала и штрафа; WS и пуш `deal:cancelled` обеим, `item:available` избранщикам |
| Предупреждение о сгорании | `REQUESTED`, до окна < 1 ч, вещь в обороте | тот же + `lead_hours = 1` | пуш `deal:request_expiring` **только отдающей**, один раз на заявку (Valkey NX `reminder:request_expiry:{deal}`, 7 сут.); в тихие часы теряется |
| ~~T5 авто-отмена `AGREED`~~ | **снято, D-141 (2026-09-08)** | `deal_agreed_timeout_hours` и `agreed_timeout_penalty` удалены | `AGREED` живёт, пока одна из сторон не нажмёт «Отменить» или отдающая не нажмёт «Я отдала»; воркер `AGREED` не трогает |
| T6 авто-зачёт | `GIVER_CONFIRMED`, не в споре, `giver_confirmed_at` старше окна, вещь не выведена из оборота (`WITHDRAWN`/`REJECTED`) | `deal_giver_confirmed_timeout_hours = 72` | `→ COMPLETED` в пользу отдающей: `CREDIT`, `Item → HANDED_OVER`, `settled_by = AUTO`, системное сообщение «Вещь засчитана как полученная…»; получатель без штрафа; WS `deal:completed` (с `role`/`credit`) и пуш обеим |

**Напоминания** (WS `deal:reminder` с текстом; дедуп Valkey NX на пару «сделка, ступень»; за прогон уходит только высшая пройденная ступень, пропущенные гасятся без досылки):

| Лестница | Отсчёт | Ступени (параметр) | Кому | Пуш |
|---|---|---|---|---|
| Подтверди получение | `giver_confirmed_at`, `GIVER_CONFIRMED`, без спора | `deal_reminder_hours = [4, 24, 48, 71]` | получатель | только на 4 и 71 ч (`_PUSH_REMINDER_TIMEPOINTS`) |
| Договоритесь или отмените | `accepted_at`, `AGREED`, без спора | `deal_agreed_reminder_hours = [24, 60]` | обе стороны, тексты по ролям | только на 60 ч (`_PUSH_AGREED_TIMEPOINTS`) |
| Суточная фаза `AGREED` | с первых полных суток после верхней ступени, то есть с 72 ч | раз в сутки, бессрочно; ключ `reminder:agreed:daily:{deal}:{day}`, TTL 2 суток | обе стороны: «Сделка … всё ещё открыта…» | каждый день, обеим |

Пуш, заглушённый тихими часами (`push_quiet_start_hour = 22` … `push_quiet_end_hour = 9` по местному времени, `push_quiet_enabled = True`), для напоминаний откладывается до утра укорочением TTL гарда (`deal_timeout._defer_guard`); к предупреждению о сгорании заявки это не применяется. Суточная фаза — амендмент D-141 от 2026-09-09 (в комментариях кода подписан как «D-142»). Мобилка держит 72 ч авто-зачёта своей константой `AUTO_SETTLE_HOURS` (`mobile/src/lib/deal.ts`).

### 6.9. Спор (T7 → T8)

**T7 «Есть проблема»** — `POST /deals/{id}/dispute`: любой участник (чужой → 404), только из `AGREED` или `GIVER_CONFIRMED` (иначе 409 `deal_not_disputable`), повтор идемпотентен. `→ DISPUTED`, `disputed_at = now`; таймер T6 и HOLD заморожены, журнала нет; уходит в ручную очередь CRM. WS `deal:disputed` обеим, **пуша нет сознательно** (D-129). Если одна из сторон посевная — ops-уведомление. В мобилке — низковесная ссылка «Есть проблема» под основной кнопкой (`mobile/src/components/deals/DealActionBar.tsx`); ярлык статуса «Открыт спор».

**T8 вердикт** — `POST /admin/deals/{id}/resolve?outcome=giver|receiver` (`ModeratorUser`, `backend/app/api/admin.py`) → `deal_service.admin_resolve`, только из `DISPUTED`, идемпотентен по исходу:
- `giver` → расчёт как завершённая передача: `CREDIT`, `COMPLETED`, `Item → HANDED_OVER`, `settled_by = ADMIN`; WS `deal:completed` (с `role`/`credit`);
- `receiver` → `RELEASE(+price)` получателю (`release:deal:{id}:dispute`), `Deal → CANCELLED` (`DISPUTE_RECEIVER`), `Item → ACTIVE`; отдающей штраф `fraud_rating_penalty = 1.0` и бан `banned_until = now + fraud_ban_days (30 дней)`; WS `deal:resolved`.
- Пуш с вердиктом — обеим.

### 6.10. Пост-спор после авто-зачёта (D-59)

- «Вещь не получена?» — `POST /deals/{id}/post-dispute {reason}`; причина 10…1000 символов после обрезки пробелов (`backend/app/schemas/deal.py::POST_DISPUTE_REASON_MIN/MAX`; шторка `mobile/src/components/deals/PostDisputeSheet.tsx`).
- Доступен **только** получателю и только для сделок, закрытых авто-зачётом T6 (`settled_by = AUTO`), в окне `post_dispute_window_hours = 72` от `settled_at`. Не для `RECEIVER` (осознанное «Я забрала» финально) и не для `ADMIN` (уже отсужено). Ошибки: 409 `post_dispute_unavailable`, `post_dispute_window_closed`, `post_dispute_resolved`. Доступность считает сервер и отдаёт полем `post_dispute_available` в `DealRead` (`backend/app/api/deals.py::_post_dispute_available`).
- Открытие статус, вещь и баллы **не трогает**: ставит `post_dispute_opened_at` и причину, до вердикта повтор идемпотентен. WS `deal:post_disputed` отдающей (без пуша).
- Вердикт — `POST /admin/deals/{id}/post-dispute/resolve?outcome=REJECTED|FRAUD_CONFIRMED` → `deal_service.admin_resolve_post_dispute`, одноразовый: `REJECTED` — ничего не движется; `FRAUD_CONFIRMED` — `DEBIT` отдающей на `min(price, её баланс)` (с полом на нуле: журнал в минус не уходит, полное взыскание потраченного невозможно — осознанное решение), `RELEASE(+price)` получателю полностью, штраф 1.0 и бан 30 дней отдающей. Сделка выпадает из числителя рейтинга и из «N сделок» **обеих** сторон — фильтр `post_dispute_outcome` в `rating_service` роль не различает, — оставаясь в их знаменателе (то есть рейтинг получательницы тоже проседает). Сделка остаётся `COMPLETED`, вещь — `HANDED_OVER`. WS и пуш `deal:post_dispute_resolved` обеим.

### 6.11. Снятие вещи хозяйкой (D-23) и модератором (D-103); удаление аккаунта

**Хозяйка** — `DELETE /items/{id}` → `deal_service.cascade_delete_item` (`CurrentUser`, чужая → 404):
- `HANDED_OVER` → 409 `item_handed_over`; уже `WITHDRAWN` → идемпотентный no-op; живая сделка в `DISPUTED` → **423** `item_locked`;
- живые сделки закрываются: `REQUESTED` — без журнала, `AGREED`/`GIVER_CONFIRMED` — `RELEASE(+price)` получателю (`release:deal:{id}:cascade`), без CREDIT и без дискретного штрафа; `cancel_reason = OWNER_WITHDREW`, `cancelled_by = хозяйка`, `rating_exempt` по её квоте честных отмен (снятие расходует квоту наравне с «Отменить»); системное сообщение «Вещь больше не отдают — сделка отменена. Баллы вернулись.»;
- строки `Favorite` по вещи удаляются; `Item → WITHDRAWN` — строка остаётся (иначе снятая вещь выпадала бы из знаменателя 72-часовой метрики);
- WS `deal:cancelled` получателям (и пуш им), `item:withdrawn` избранщикам (без пуша).

**Модератор** — `POST /admin/moderation/items/{id}/takedown {reason, reason_text, moderator_label?}` → `deal_service.moderator_takedown_item`:
- можно снять только вещь из `LIVE_ITEM_STATUSES = ACTIVE / PENDING_ACCEPTANCE / RESERVED` (иначе 422 `item_not_live`); `HANDED_OVER` → 409; живой спор → 423;
- `reason` — закрытый список `TakedownReason`: `prohibited_item`, `not_apparel`, `misleading`, `photo_third_party`, `points_fraud`, `spam_or_offplatform`, `other`; `reason_text` 10…200 символов — его дословно видит хозяйка (`backend/app/schemas/item.py`);
- каскад как у хозяйки, но: `RELEASE` с ключом `:takedown`; `cancel_reason = MODERATOR_TAKEDOWN`, `cancelled_by = NULL`, `rating_exempt = true` — квоту не тратит никому, рейтинг обеих амнистирован безусловно; свой текст в чат «…вещь сняли с публикации по решению модерации. Баллы вернулись, рейтинг не пострадал.» (причина в чат не пишется); `Item → REJECTED` с `rejected_reason`, в `moderation_meta` — `reason_code = "moderator_takedown"`, `manual_takedown = true`; аудит `ITEM_TAKEDOWN`;
- WS `item:moderated` хозяйке + пуш, `deal:cancelled` получателям + пуш, `item:withdrawn` избранщикам.
- **Возврат** — `POST /admin/moderation/items/{id}/restore` → `moderator_restore_item`: только вещь со следом `manual_takedown` в статусе `REJECTED`, с ценой, живой хозяйкой и не удалёнными фото (иначе 422/409); `→ ACTIVE`, сделки не воскрешаются.

**Удаление аккаунта** с живой сделкой (любая сторона, статусы `REQUESTED/AGREED/GIVER_CONFIRMED/DISPUTED`) → 409 `active_deal_exists` «Сначала заверши активные сделки…» (`backend/app/services/account_service.py::delete_account`). Заявка на вещь удалившейся хозяйки → 409 `owner_unavailable` (§6.2).

### 6.12. Чат сделки и фото в чате (D-80)

- Чат открывается принятием (`AGREED`); писать можно в `AGREED / GIVER_CONFIRMED / DISPUTED`, читать — в любом статусе, только участникам (`backend/app/services/chat_service.py::_WRITABLE`). Текст ≤ `CHAT_TEXT_MAX = 2000` (`backend/app/schemas/deal.py`). История — `GET /deals/{id}/chat?cursor&limit` (курсор, новые сверху, `limit` по умолчанию 30). Сообщение сохраняется в БД до рассылки, WS `deal:message` обоим; пуш — только не-отправителю, не чаще раза в `push_chat_min_interval_sec = 60` на пару (сделка, адресат), дедуп по id сообщения и пропуск, если адресат уже прочитал.
- Непрочитанное (D-110): `POST /deals/{id}/chat/read[?up_to=<id>]` двигает водяной знак `giver_read_up_to` / `receiver_read_up_to` через `GREATEST`, не дальше `up_to` — последнего отрисованного клиентом сообщения (D-174); `GET /deals` отдаёт `unread_count` и `last_message_at`. Знак не влияет на таймеры и рейтинг (`backend/app/models/deal.py`).
- Галки прочтения (D-174): `GET /deals/{id}/chat` ставит `read_by_partner = true` у моих сообщений с id ≤ знака второй стороны; при сдвиге знака второй стороне уходит WS `deal:read {deal_id, read_up_to}`, без пуша. Только булево «прочитано», без времени и «в сети»; в `CANCELLED` (и `REQUESTED`) галок нет — те же статусы, что у профиля партнёра (`_PARTNER_VISIBLE_STATUSES`). Клиент: одна галка `checkmark` (`muted`), две `checkmark-done` (`accentDeep`), на фото без подписи — белым (`components/deals/ChatBubble.tsx`, `lib/deal.ts::chatReceipt`).
- **Фото** — `POST /deals/{id}/chat/photo` (multipart: `photo`, `client_message_id` 8…64 символа `[A-Za-z0-9_-]`, `caption?`). Выключатель `chat_photos_enabled = False` (выключает только отправку; 422 `feature_disabled`). Обработка на бэке: декодер, EXIF/GPS-strip, ресайз до `chat_photo_max_dimension = 1600`, blurhash; ≤ `chat_photo_max_bytes = 8 МБ`. Лимиты: `chat_photo_user_per_hour = 20`, `chat_photo_deal_per_day = 40`, `chat_photo_burst_per_min = 5`; идемпотентность по `client_message_id` на `chat_photo_dedup_ttl_sec = 86 400` (повтор → 200 с той же строкой, в процессе → 409 `upload_in_progress`). Автопроверки содержимого нет (owner, D-80); защита постфактум — жалоба, скрытие кадра до вердикта (`image_status = hidden`, ссылка не отдаётся), блокировка, бан.
- Ретеншн: чат удаляется через `chat_purge_days = 90` после терминала сделки, фото чата — через `chat_photo_purge_days = 30`, абсолютный потолок `chat_hard_max_days = 365` (`config.py`). Системные сообщения (`sender_id = NULL`) пишутся без имён людей.

### 6.13. Точка передачи и обфускация (D-43, D-111)

- При публикации (и позже `PATCH /items/{id}/geo`) хозяйка по желанию ставит точку передачи. Правила (`backend/app/api/items.py::_validate_pin`): обе координаты или ни одной, нужно согласие на геоданные, точка обязана резолвиться в **её собственный** город (`services/geo.py::resolve_city`, радиус 120 км от центра одного из 31 поддерживаемого города). Без точки вещь привязана к грубым координатам владелицы (`geo_pinned = false`). Двигать точку нельзя в `PENDING_ACCEPTANCE / RESERVED / HANDED_OVER / WITHDRAWN` → 409 `geo_locked` («место встречи меняйте в чате»).
- Истинные `lat/lon` **никогда не сериализуются** (в `ItemRead` таких полей нет). Наружу — только круг «примерно здесь» и только для настоящей точки: `approx_lat/approx_lon/approx_radius_m`, `has_precise_location` (`items.py::_to_read`, `api/favorites.py::_item_read`).
- Круг (`backend/app/services/geo.py::obfuscate_point`): радиус `_DISPLAY_RADIUS_M = 400`, центр смещён на 140…260 м (`_OFFSET_MIN_M`/`_OFFSET_MAX_M`), направление и длина — из `HMAC-SHA256(item_geo_secret, owner_id)`. Ключ — **владелица, а не вещь** (D-111, 2026-08-20; D-43 в исходной редакции был per-item): у всех точек одной хозяйки один и тот же вектор сдвига, пересекать круги бессмысленно. Считается на лету, ничего не хранится. `item_geo_secret` — только env; в проде дефолт или длина < 32 — ошибка конфига.
- Истинная точка обнуляется через `photo_purge_days = 7` дней после терминального статуса вещи (`HANDED_OVER / REJECTED / WITHDRAWN`, `workers/retention.py::purge_precise_geo`), сразу — при удалении аккаунта и отзыве геосогласия (`account_service.unpin_geo_stmt`, `auth_service`). Карта в мобилке — Яндекс MapKit (§14). Точного адреса получателю после принятия сервер не выдаёт: место договаривается в чате.

### 6.14. Экран «Избранное»: лоток «Свопы» (D-147)

Раскладка за клиентской JS-константой `FAVORITES_TRAY = true` (`mobile/src/lib/favoritesLayout.ts`, переключается OTA без сборки); прежний экран — `FavoritesScreenClassic.tsx` за `false` (`mobile/src/screens/favorites/FavoritesScreen.tsx`).
- Один скролл (`FavoritesTray.tsx`). Сверху лоток **«Свопы»**: подпись «N в работе · K ответить · M подтвердить · X новых сообщений · спор», пилюля = ходы за пользователем (входящие `REQUESTED`, где он отдаёт, + `GIVER_CONFIRMED`, где он забирает); при ходе лоток раскрыт на самой срочной строке (заявка с наименьшим остатком окна, иначе самое давнее «подтверди получение»). Данные — `GET /deals?status_filter=all` (`mobile/src/lib/swapsTray.ts`). Тап → стек-экран «Свопы» (`SwapsScreen.tsx`, роут `Swaps`) с группами «Отдаю / Забираю / SWAP Kids / Завершённые» (Kids — сделки по вещам группы `KIDS`, `lib/dealGroups.ts`).
- Сохранённая вещь — карточка ленты 4:3 с пилюлей баллов и кнопкой «Хочу забрать» (`FavoriteFeedCard.tsx`, `source=favorites`); после заявки карточка сжимается в корешок «Заявка отправлена · Ждём ответа хозяйки» с «Отменить» на 3 с (отзыв + повторное избранное), затем уходит. Недоступные — затемнены со штампом: **ЗАНЯТО** (`pending`/`reserved`), **ОБНОВЛЯЕТСЯ** (`paused`), **ОТДАНО** (`gone`), **ТЫ ПРОСИШЬ** (`mine`). Мусорка на каждой карточке — убрать из избранного без подтверждения.
- В конце — полка **«Мимо»**: данные `GET /swipes/missed`, тап возвращает вещь в ленту; ссылка «Мимо K» подсвечивается, если у вещи осталось < 12 ч окна (`MISSED_URGENT_HOURS`).
- Слой Shop в избранном за `SHOP_PREVIEW = false` (выключен).
- Ярлыки статусов (`mobile/src/lib/deal.ts`, без флага): `REQUESTED` «Ждём ответа хозяйки»; `AGREED` «Договариваетесь», у отдающей через `GIVER_AGREED_NUDGE_HOURS = 24` после принятия строка списка показывает чип «Отметь передачу» с давностью (`components/deals/DealRow.tsx`); `GIVER_CONFIRMED` — получателю «Подтверди получение», отдающей «Ждём подтверждения»; `DISPUTED` «Открыт спор»; `COMPLETED` «Отдала» / «Забрала» / без роли «Передано»; `CANCELLED` «Отменена».

### 6.15. Статусные машины

**`DealStatus`** (`backend/app/models/enums.py`), терминалы — `COMPLETED` и `CANCELLED`:

```
REQUESTED ──accept (T1b)──► AGREED ──«Я отдала» (T2)──► GIVER_CONFIRMED ──«Я забрала» (T3) / авто 72 ч (T6)──► COMPLETED
   │                           │                               │                                          │
   │ decline / 12 ч / отзыв /  │ «Отменить» любая (T4a)        │ «Отменить» получатель (T4b)               └─ пост-спор D-59 (статус не меняется)
   │ нехватка на accept        ▼                               ▼
   └───────────────────────► CANCELLED ◄──────────────────────┘
                                ▲
   «Есть проблема» (T7) из AGREED / GIVER_CONFIRMED → DISPUTED → модератор (T8): giver → COMPLETED / receiver → CANCELLED
   Снятие вещи хозяйкой или модератором: любая живая, кроме DISPUTED → CANCELLED
```

`LIVE_DEAL_STATUSES = REQUESTED, AGREED, GIVER_CONFIRMED, DISPUTED`.

**`DealCancelReason`**: `GIVER_DECLINE`, `INSUFFICIENT_BALANCE`, `REQUEST_TIMEOUT`, `RECEIVER_WITHDRAW` (все до принятия, вне рейтинга); `USER_CANCEL_PRE_MEET`, `USER_CANCEL_POST_CONFIRM`, `DISPUTE_RECEIVER`, `OWNER_WITHDREW`, `MODERATOR_TAKEDOWN`; `AGREED_TIMEOUT` — только в старых строках (T5 снят). Прочие поля сделки: `accepted_at`, `giver_confirmed_at`, `receiver_confirmed_at`, `disputed_at`, `cancelled_at` (ставится автоматически при переходе в `CANCELLED`), `cancelled_by` (NULL = никто из сторон не нажимал: таймаут, нехватка на принятии, вердикт спора, снятие модератором), `rating_exempt`, `settled_by`/`settled_at`, `post_dispute_*`, `giver_read_up_to`/`receiver_read_up_to` (`backend/app/models/deal.py`).

**`DealSettledBy`**: `RECEIVER` / `AUTO` / `ADMIN`. **`PostDisputeOutcome`**: `REJECTED` / `FRAUD_CONFIRMED`.

**`ItemStatus`** — 9 значений: `PENDING` (на нейромодерации) → `ACTIVE` (в ленте) или `NEEDS_REVIEW` (ручная очередь) или `REJECTED`; `ACTIVE → PENDING_ACCEPTANCE` (заявка) → `RESERVED` (принятие) → `HANDED_OVER` (передано, терминал, числитель 72-часовой метрики); обратные рёбра `PENDING_ACCEPTANCE → ACTIVE` (отклонение, таймаут, отзыв, нехватка баллов) и `RESERVED → ACTIVE` (отмена, спор в пользу получателя); `WITHDRAWN` — снята хозяйкой (терминал); `REJECTED` — отказ модерации или снятие модератором (из снятия есть возврат в `ACTIVE`); `CHARITY_PENDING` — «передать в благотворительность» (D-51), вне ленты; off-ramp снят 2026-08-03 (D-51, «РЕТАЙРНУТО»), код это значение больше не выставляет, оно живёт только у старых строк. `ITEM_OUT_OF_CIRCULATION = WITHDRAWN, REJECTED` — по таким вещам воркер не пишет ни баллов, ни статусов, ни напоминаний. **`HANDED_OVER` — статус вещи, а не сделки.**

**`ItemCondition`** (лучше → хуже): `NEW > LIKE_NEW > GOOD > FAIR`.

### 6.16. Рейтинг надёжности

Логика — `backend/app/services/rating_service.py`, поля — `User.rating` (по умолчанию 5.0) и `User.rating_penalty` (по умолчанию 0.0) (`backend/app/models/user.py`).

```
rating = clamp(base − rating_penalty, 1.0, 5.0)
base   = 4.0,                            если denominator < 3   (_FLOOR_DEALS)
         5.0 × completed / denominator,  иначе
```

- `denominator` — сделки пользователя (как отдающей или получателя), достигшие `AGREED` (`accepted_at IS NOT NULL`), **минус амнистированные**. Амнистирована отменённая сделка без спора, если: (а) вещь снял модератор (`MODERATOR_TAKEDOWN`) — обеим, безусловно, даже после «Я отдала»; (б) отменил контрагент до «Я отдала»; (в) отменил сам пользователь до «Я отдала» в пределах квоты (`rating_exempt`); (г) хозяйка сняла вещь (`OWNER_WITHDREW`) — для второй стороны всегда, в том числе после «Я отдала». Молчание (`cancelled_by IS NULL`: таймауты, старые T5-строки, спор в пользу получателя) не амнистируется никому. После «Я отдала» и после спора сделка считается обеим.
- `completed` — из них `COMPLETED`, кроме `post_dispute_outcome = FRAUD_CONFIRMED`.
- `rating_penalty` — накопленная сумма дискретных штрафов; пересчёт при завершении сделок её не стирает. Пересчёт — один `UPDATE users SET rating = (подзапросы)` в транзакции перехода; две стороны — в порядке id. Первый пересчёт наступает на первом принятии, отмене или штрафе; до него хранится 5.0.

Штрафы (все из `config.py`):

| Событие | Кому | Параметр | Величина |
|---|---|---|---|
| Спор решён в пользу получателя (T8) | отдающей | `fraud_rating_penalty` + бан `fraud_ban_days` | 1.0 + 30 дней |
| Пост-спор `FRAUD_CONFIRMED` (D-59) | отдающей | те же | 1.0 + 30 дней; сделка вне `completed` у обеих сторон (§6.10) |
| «Хуже, чем на фото» при «Я забрала» (D-54) | отдающей | `condition_mismatch_penalty` | 0.15 |
| Отмена после принятия отдающей, сверх квоты | отдающей | `giver_cancel_penalty` | 0.0 (сделка идёт в её знаменатель) |
| Отмена получателем: до «Я отдала» сверх квоты, или после «Я отдала» (T4b) | получателю | `receiver_cancel_penalty` | 0.05 |
| Отклонение, таймаут окна, отзыв заявки, нехватка на принятии | никому | — | 0, вне знаменателя |
| Молчание после «Я отдала» (T6) | никому | — | 0, сделка засчитана как завершённая обеим |
| Снятие вещи хозяйкой | хозяйке — вне квоты сделка в знаменателе, дискретного штрафа нет; получателю — ничего | — | — |
| Снятие модератором | никому | — | амнистия обеим |

Бан (`banned_until > now`) в линии Даром запрещает заявку и принятие, а также, среди прочего, погашение промокодов и получение реферальной ссылки (зависимость `ActiveUser`, `backend/app/api/deps.py::get_active_user`, 403 `account_banned`; полный список ручек — §10). Отклонить, отозвать заявку, отменить, подтвердить, открыть спор, писать в чат и публиковать вещи (`POST /items`) забаненный может (`CurrentUser`). В ленте вещи хозяйки под любым активным баном (`banned_until > now`, не только за фрод) получают штраф ранжирования `feed_fraud_penalty = 15.0` (`backend/app/services/feed_ranking.py`, §4).

**Показ.** «N сделок» — отдельная метрика `count_completed_deals`: `COMPLETED`-сделки как любая сторона, без `FRAUD_CONFIRMED`; это не знаменатель рейтинга. Строка доверия `trustLine` (`mobile/src/lib/format.ts`): при `dealCount < 3` — «Новый участник», иначе «★ 4.x · N сделок». Через `trustLine` идут карточка заявки (`AcceptCard`), шапка сделки (`DealChatScreen`) и публичный профиль; шторка партнёра (`PartnerSheet.tsx`) повторяет правило своим текстом («Новый участник — пока мало сделок»). Профиль контрагента — `GET /deals/{id}/partner`, строгий список полей (D-40): имя и падежи, аватар, рейтинг, число сделок, `is_seed`, `is_deleted`; только в `AGREED / GIVER_CONFIRMED / DISPUTED / COMPLETED`, иначе 404 `partner_unavailable`.

### 6.17. Уведомления по шагам сделки (сводка, подробно — §12)

| Шаг | WS | Пуш |
|---|---|---|
| Заявка | `deal:requested` отдающей | отдающей |
| Принятие | `deal:accepted` получателю | получателю |
| Отклонение | `deal:declined` получателю, `item:available` избранщикам | получателю |
| Отзыв заявки | `deal:cancelled {reason}` отдающей, `item:available` избранщикам | отдающей |
| Таймаут заявки (воркер) | `deal:cancelled` обеим, `item:available` | обеим; за час до — `deal:request_expiring` отдающей |
| «Я отдала» | `deal:giver_confirmed` обеим | получателю |
| «Я забрала» | `deal:completed` обеим (`role`, у отдающей `credit`) | отдающей |
| Авто-зачёт T6 | `deal:completed` обеим | обеим |
| Отмена | `deal:cancelled` обеим, `item:available` | второй стороне |
| Спор | `deal:disputed` обеим | нет |
| Вердикт спора | `deal:completed` или `deal:resolved` обеим | обеим |
| Пост-спор / вердикт | `deal:post_disputed` отдающей / `deal:post_dispute_resolved` обеим | нет / обеим |
| Снятие вещи хозяйкой | `deal:cancelled` получателям, `item:withdrawn` избранщикам | получателям |
| Снятие модератором | `item:moderated` хозяйке, `deal:cancelled` получателям, `item:withdrawn` избранщикам | хозяйке и получателям |
| Первый интерес | `item:watched` владелице | если у неё ≤ 3 вещей в ленте |
| Напоминания | `deal:reminder` | по таблице §6.8 |

Событий `interest:*` не существует.

### 6.18. Явное закрытие частых галлюцинаций

- **Модели `Interest`, enum'а `InterestStatus`, `interest_service`, экрана `ChooseReceiver` и эндпоинта `/interests/{id}/choose` нет** (пивот D-18). Заявка — это `Deal(REQUESTED)`, инициатор — получатель. От `Interest` осталась только колонка `related_interest_id` в журнале.
- **Свайп вправо баллы не морозит и заявку не создаёт.** Это `Favorite`, вещь остаётся в ленте у всех (`swipes.py`, `favorite_service.py`).
- **Заявка («Хочу забрать») холд тоже не ставит.** Цена лишь резервируется гардом `balance − Σ REQUESTED ≥ price` (D-97). **Холд ставится только на принятии отдающей** (`deal_service.accept`, ключ `hold:deal:{id}`).
- **SERIALIZABLE не используется.** Все мутации баланса — READ COMMITTED + `pg_advisory_xact_lock(user_id)` + пересчёт под локом + `idempotency_key ON CONFLICT DO NOTHING` (`points_service.py`, докстринг объясняет, почему SERIALIZABLE здесь хуже).
- **`workers/expiry.py` не существует.** Таймауты и напоминания сделок — `workers/deal_timeout.py::run_deal_timeouts`, крон каждые 5 минут; `workers/events_expiry.py` — это офлайн-события (§11), не сделки.
- **Терминал сделки — `COMPLETED` (и `CANCELLED`).** `HANDED_OVER` — статус **вещи**; у `DealStatus` такого значения нет.
- **Авто-отмены `AGREED` через 72 ч (T5) больше нет** (D-141, 2026-09-08). Принятая сделка живёт, пока кто-то не нажмёт «Отменить» или «Я отдала»; есть только напоминания, после 72 ч — раз в сутки.
- **Кода из цифр при передаче нет.** Подтверждение — две кнопки по очереди: «Я отдала» (T2) → «Я забрала» (T3), плюс шторка состояния D-54. Баллы движутся в момент «Я забрала» или авто-зачёта T6, а не при вводе кода.
- **`DEBIT` не пишется в обычной сделке.** Списание получателя — это его HOLD, который после завершения остаётся навсегда; `DEBIT` возникает только при пост-споре `FRAUD_CONFIRMED`.
- **Стартовый бонус — 20 баллов**, не 9 и не 30 (`signup_bonus_points`). Тексты D-132/D-133 с «9 стартовыми» — история.
- **Потолка числа живых заявок нет** (`DEAL_MAX_LIVE_REQUESTS` удалён, D-133). Единственный замок — баллы.
- **Отдающая за отмену после принятия дискретного штрафа не получает** (`giver_cancel_penalty = 0.0`, D-81); штраф получателя — 0.05, только сверх квоты 2 за 30 дней или после «Я отдала».
- **Рейтинг — не «доля сорванных встреч» и не «скорость ответа».** Это 5-балльное отношение завершённых сделок к принятым минус накопленные штрафы; пока в знаменателе меньше трёх сделок, база — 4.0, но штрафы вычитаются и из неё (это не пол: с фрод-штрафом выйдет 3.0); показывается как «★ 4.x · N сделок» или «Новый участник».
- **Бонус за Telegram-бота — кредиты примерки (2 шт., `TryonCreditType.BOT_BONUS`), а не баллы.** Деньги (касса D-55) покупают только кредиты примерки; баллы не покупаются и не продаются.
- **Реферальная награда в коде по умолчанию 0** (`referral_reward_points`); строка `REFERRAL_CLAWBACK` нигде не пишется.
- **Точный адрес передачи не отдаётся никому, включая получателя после принятия;** наружу только круг 400 м со сдвигом, ключованным на владелицу (D-111).
- **Статуса `FOR_REPAIR` нет.** `FAIR` — худшее состояние (`ItemCondition`), а не статус: множитель 0.8 и отрицательный офсет ранжирования (§4), вещь остаётся обычной `ACTIVE`.

---

## 7. Нейромодерация вещей по фото

> Как SWAP решает, попадёт ли загруженная вещь линии «Даром» в ленту. Модерируются только строки `items` (публикация, правка, пересдача, мост «шкаф → лента» из §8); товары SWAP Shop (§3) эту лестницу не проходят, `shop_frames` берёт у модерации только блок визуальных осей (`backend/app/services/shop_frames.py`). Источник правды — код: `backend/app/services/moderation.py` (провайдеры, промпты, схемы, парсер, санитайзеры, текстовые вызовы), `backend/app/services/moderation_service.py` (лестница, запись вердикта, ручная очередь, CRM-выборки), `backend/app/workers/moderation.py` (ARQ-задачи, recheck по жалобам, свипер), `backend/app/core/config.py` (пороги и рубильники). Описание текущего поведения — `docs/architecture/moderation.md` (сверено 2026-09-29). Решения: D-05, D-27, D-29, D-44, D-53, D-56, D-70, D-71, D-83, D-85, D-103, D-104, D-105, D-114, D-129, D-136 (`docs/DECISIONS.md`; D-83 — `docs/architecture/kids-layer-spec.md`). Правки **поведения** модерации проходят gate HARD RULE #1.

### 7.1. Провайдеры, дефолт и рубильники

Провайдер выбирает одна функция `make_moderation_provider(settings, storage)` по `neuro_provider` (`moderation.py`). Провайдер не ходит в БД и не видит пользователя.

| `neuro_provider` | Класс | Что делает |
|---|---|---|
| `stub` | `StubModerationProvider` | **Дефолт в коде** (`config.py`: `neuro_provider = "stub"`). Аппрувит всё, возвращает заявленное состояние (или `GOOD`) с уверенностью 1.0, без дефектов, никаких проверок и эвристик, в ручную очередь не отправляет; `meta = {provider: "stub", auto_approved: true, trans_border: false}`. `presentation_quality` не ставит, поэтому хард-бар качества кадра на нём не срабатывает. |
| `gemini` | `GeminiModerationProvider` | Google Gemini (`responseSchema`, `temperature=0.0`). Дефолтная модель — `neuro_model_id = "gemini-flash-lite-latest"`, эндпоинт — `neuro_endpoint = "https://generativelanguage.googleapis.com"`. Шлёт заголовок `x-goog-user-project-no-train` при `neuro_no_train`. |
| `anthropic` | `AnthropicModerationProvider` | Claude vision, ответ через форсированный tool-call (`report_moderation`, `tool_choice`), `max_tokens=1024`, `temperature` не передаётся (на sonnet-5+ даёт 400). Если `neuro_model_id` пуст или оставлен гемини-дефолтом → `claude-sonnet-5`; если `neuro_endpoint` пуст или содержит `googleapis.com` → `https://api.anthropic.com` (`anthropic_base`). |

- Любое другое значение `neuro_provider` (в т.ч. `yandex_vision`, которое фигурирует только в allowlist `Settings.neuro_is_trans_border`) даёт `StubModerationProvider`; реализации Yandex Vision в коде нет.
- Мисконфиг реального провайдера (нет `neuro_api_key` или storage; у `gemini` ещё и пустой `neuro_endpoint`) → **тихий откат на stub** с warning в логе, worker не падает. Фактический провайдер вещи виден только в `moderation_meta.provider`.
- Провайдер создаётся один раз на старте worker'а (`workers/worker.py::_startup`), модерацию (включая текст-скрин) выполняет worker → смена провайдера модерации = env worker'а + рестарт; env backend по `neuro_provider` решает только прод-гард и пробу здоровья (`ops_service._neuro_ok`). Модерация разовая: вещи, одобренные на stub, при смене провайдера не перепроверяются.
- Прод-гарды (`config.py::_forbid_insecure_prod`): при `neuro_provider != "stub"` обязательны `NEURO_API_KEY` и `NEURO_ENDPOINT`; для трансграничного провайдера (`neuro_is_trans_border`: всё, кроме `stub`/`yandex_vision`) обязателен `NEURO_NO_TRAIN=true`; при `stub` в prod — warning «ALL uploads auto-approve».
- Все зарубежные вызовы идут через `core/egress.py::foreign_client`: при заданном `egress_proxy_url` (дефолт `""`) — через CONNECT-прокси (KZ-VDS, `docs/operations/egress-proxy.md`), иначе напрямую. Адрес прокси на проде в коде не виден.
- Здоровье канала: `ops_service._neuro_ok` шлёт 1-токенный запрос к `CANARY_MODEL` (= Haiku `_TEXT_MODEL`) и различает `ok` (включая HTTP 429) / `no_credits` / `auth` / `unreachable` / `fail`; при `neuro_provider != "anthropic"` или пустом ключе — `skip`.
- **Что стоит на проде.** В коде не видно. Датированные записи: D-85 (2026-08-06) — золотой набор D-83 (63 кадра) прогнан «на боевом Sonnet 5»; D-136 (2026-09-07) и комментарий к ставкам в `config.py` — «модерация на `claude-sonnet-5`, текстовый прескрин и детект на `claude-haiku-4-5`». Ранние D-29/D-37 (2026-06-27/28) называли альфа-провайдером Gemini; более поздние записи их в этой части заменили.

### 7.2. Пайплайн одной вещи

1. **Вход.** `POST /items` (создание) или `POST /items/{id}/resubmit` (правка/пересдача, §7.10), `backend/app/api/items.py`. Гарды: согласие на трансграничную передачу (`_require_trans_border_consent`, без `user.trans_border_consent` → 422 `trans_border_consent_required`; проверяется при любом провайдере, в т.ч. stub), имя в профиле для создания (403 `profile_name_required`), дневная квота `items_max_uploads_per_day = 30` на создание+пересдачу (Valkey, UTC-сутки, 429 `upload_quota_exceeded`, `core/ratelimit.py::enforce_upload_quota`). Фото: 1…`max_photos = 5`, каждое ≤ `max_photo_bytes` = 8 МБ; название 1–60 символов, описание ≤ 2000, заметка о состоянии ≤ 80.
2. **Обработка фото до S3** (`services/images.py::process_image`): декод Pillow + `verify()`, формат по декоду (для вещей — только JPEG/PNG; WEBP принимают лишь пути магазинных фидов и гардероба, `FEED_EXTRA_FORMATS`), потолок 50 Мп (`_MAX_PIXELS`), `ImageOps.exif_transpose` и удаление EXIF целиком (включая GPS), ресайз до `image_max_dimension = 1200` по длинной стороне, перекодирование (JPEG q85, PNG остаётся PNG), blurhash.
3. **`Item(status=PENDING)`**, `condition` = NULL. `item_service._stamp_pending` на каждом входе в PENDING: `moderation_epoch += 1`, в `moderation_meta` — `pending_since` и `pass_kind` (`full` | `text`, D-114). Задача ARQ `moderate_item(item_id)` в общую очередь (`workers/enqueue.py`).
4. **Worker** (`workers/moderation.py::moderate_item` → `process_item_moderation`): вещь должна быть `PENDING`, иначе выход. Подсказка модели — **группа** категории (`Category.group_key`, напр. `BOTTOMS`); атомик (`Category.key`) идёт отдельно и выбирает ветку промпта (§7.7). Порядок: текст-скрин (§7.3) → при `pass_kind=text` сразу одобрение без vision → vision-лестница (§7.5–7.6) → `_apply_verdict` (§7.9).
5. **Бюджет задачи ARQ** (`workers/worker.py`): `job_timeout = 2 × (1 + MAX_VISION_CALLS_PER_PASS) × neuro_timeout_sec` = 2 × 7 × 30 = 420 с при дефолтах; `max_tries = 2` (один повтор после краха, идемпотентность — по статусу PENDING и эпохе).
6. **Свипер** `sweep_stuck_pending` (cron в минуты 0 и 30): PENDING дольше `_STUCK_PENDING_HOURS = 2` ч от `pending_since` (фолбэк — `created_at`) → `NEEDS_REVIEW`, `fallback=stuck_pending_swept`, событие `item_moderated:needs_review`; `FOR UPDATE SKIP LOCKED`. WS/пуш владелице здесь не шлются.

Все LLM-вызовы идут вне транзакций БД. Между тирами дешёвый `_still_pending` прерывает гонку/дубль задачи; окончательная проверка — под `FOR UPDATE` в записи вердикта, где вердикт с устаревшей `moderation_epoch` отбрасывается (владелица успела переотправить вещь с другими фото).

### 7.3. Текст-скрин (Haiku) и проход только по тексту (D-114)

- **Кто.** `moderate_item_text` (`moderation.py`), модель `_TEXT_MODEL = "claude-haiku-4-5-20251001"`, форсированный tool `report_text_moderation` (`prohibited`, `reason`), `max_tokens=256`, без `temperature`. Работает **только** при `neuro_provider="anthropic"` и заданном ключе; на stub/gemini текст не проверяется вообще (`text_checked: false`).
- **Когда.** Первым шагом, до vision; при нарушении → `REJECTED(PROHIBITED)` с `vision_calls = 0`.
- **Что уходит.** Название (обрезается до 80 символов), описание (до **600**), заметка о состоянии (до 80) — внутри nonce-ограждения `<<<UNTRUSTED_{hex}>>> … <<<END_{hex}>>>` как ДАННЫЕ (NFKC, вырезаны zero-width/bidi); имя атомарной категории из справочника (до 80) — **вне** ограждения, как подсказка (обращение #150).
- **Что режет** (`_TEXT_PROMPT`): незаконное/запрещённое; товары 18+ (маркировка 18+, эротика, взрослые настольные игры, интимные товары, алкоголь, табак, вейпы); бельё, носки и купальники **только по однозначным словам** (трусы/стринги/боксеры/кальсоны/бюстгальтер/комплект белья/термобельё/корректирующее и эротическое бельё/купальник/танкини/бикини/плавки/носки/гольфы); явно разрешены по тексту: колготки, чулки, пижамы, халаты, сорочки, пляжная одежда поверх, топы и майки (включая кружевные, на бретелях, спортивные), боди, бралетты, корсеты, комбинации, платья — при сомнении `prohibited=false`, решают фото; оскорбления и токсичность, спам, увод сделки из приложения или продажа за деньги (телефон, мессенджер, ссылка, цена, «продам», «пишите в тг»).
- **Fail-open.** Любой сбой транспорта или формы ответа → одобрение (`text_checked: false`), загрузка не блокируется: главный гейт — фото.
- **Регресс-набор:** `backend/scripts/text_screen_eval.py` (по D-53/#150: 0 ложных отказов из 24 разрешённых после правки 2026-09-15).
- **Проход только по тексту (D-114).** `pass_kind="text"` ставит `item_service.resubmit_item`, если одновременно: вещь пришла из ленты (статус `ACTIVE`, не восстановление после отказа), набор фото не изменился, категория не изменилась, у вещи уже есть `condition` и `price_points`. Тогда после чистого текст-скрина `_apply_text_only_approval` возвращает вещь в `ACTIVE` без единого vision-вызова: `condition`, цена, `defect_flags`, `presentation_quality` не пересчитываются; вычищаются подсказки прошлого отказа и `fallback`; в `attempts` пишется `pass: "text_only"`; пересчитывается строка `item_features` (размер мог смениться); событие `item_moderated:active` с `pass_kind: "text"`; WS + пуш. Любое из условий не выполнено → полная лестница.

### 7.4. Что модель читает по фото

За один vision-вызов уходят все фото вещи (≤ `_MAX_PHOTOS_TO_MODEL = 5`, из storage с одним повтором на кадр; нечитаемые пропускаются, ноль читаемых → `UnreadablePhotosError`) и подсказка-группа. Промпт взрослой ветки (`_GEMINI_PROMPT`) идёт шагами: 1) `visible_summary` — describe-first до сравнения с подсказкой (B-56); 2) подсчёт вещей; 3) группа и направленное сопоставление с заявленной группой; 4) состояние, дефекты, `tear_kind`; 5) запрещёнка и `needs_review`; 6) пригодность кадров к примерке; 7) `presentation_quality` и `photo_issues`; 8) `target_gender`; затем калибровка уверенностей и блок визуальных атрибутов последним. Схема ответа — `_GEMINI_SCHEMA` (для Claude — выведенный из неё `input_schema` тула):

| Поле ответа | Значения | Куда идёт |
|---|---|---|
| `visible_summary` | свободный текст | только `moderation_meta` (обрезка 300) и CRM «Вердикты нейронки» (§7.11); не пользовательский UI, не цена, обратно в промпт не подаётся |
| `is_clothing` (детская ветка: `is_valid_item`) | bool | `false` → `REJECTED(WRONG_CATEGORY)` |
| `detected_group`, `category_confidence`, `category_consistent` | одна из 10 групп: `TOPS, BOTTOMS, DRESSES, OUTERWEAR, FOOTWEAR, BAGS, ACCESSORIES, UNDERWEAR_HOME, SWIMWEAR, KIDS` | мисматч группы, подсказка группы |
| `declared_group_match`, `declared_match_confidence` | `main_match / other_match / no_match / unclear` | ось M0, глушение мисматча |
| `visible_item_count`, `distinct_item_labels`, `items_matching_declared_category`, `same_type_lot`, `is_standard_multi_piece_set`, `item_count_confidence` | число / ≤4 санитизированных лейбла / bool | мульти-айтем-ось, чипы, атомарная сверка |
| `condition`, `condition_confidence` | `NEW / LIKE_NEW / GOOD / FAIR / UNUSABLE` | цена; `UNUSABLE` не маппится в `ItemCondition` → `unpriceable` |
| `defect_flags` | `stain, pilling, tear, zipper_button, stretched, pet_smell, discoloration` (+ в детской ветке `missing_parts, broken, marked_up`) | `Item.defect_flags`, карточка; в цену не входят |
| `tear_kind`, `tear_confidence` | `none / by_design / damage` | ось D-105 |
| `target_gender`, `gender_confidence` | `WOMEN / MEN / UNISEX / KIDS / UNCLEAR` | ось D-104 |
| `prohibited` | bool | `REJECTED(PROHIBITED)` |
| `needs_review` | bool, только пограничная запрещёнка | человек, монотонно |
| `photo_issues` | `too_dark, blurry, item_cropped, item_too_small, cluttered, glare, obstructed, item_not_visible` | PHOTO_UNCLEAR, подсказки на карточке |
| `presentation_quality` | 0..1 (клампится) | `Item.presentation_quality`: хард-бар PHOTO_UNCLEAR (§7.6 п. 9) **и** ранжирование ленты (§4) |
| `best_tryon_photo_index`, `best_tryon_photo_type` (`flat_lay/model/other`), `tryon_available` | — | `moderation_meta`; `tryon_available` → `tryon_photo_ok` в `FeedItemRead` (`item_service.tryon_photo_ok`, §9); на вердикт не влияют |
| визуальные атрибуты (§12.2 feed-signals): `color_primary`, `color_secondary`, `print`, `fit`, `length`, `silhouette`, `material_look`, `style_tags` (≤2), `attrs_confidence` | enum'ы `_COLORS…_STYLE_TAGS`, каждое nullable | `moderation_meta.visual_attrs` → `item_features` (§4); на вердикт, цену и допустимость не влияют; пишутся и на реджектах |
| `kids_gender` (только под флагом, §7.7) | `GIRL / BOY / UNISEX / UNCLEAR` / null | `moderation_meta.kids_gender` → `item_features` |

- Значения вне whitelist парсятся в `None`/отбрасываются (`_parse_gemini_payload`); `None` у `declared_group_match`, `target_gender`, `tear_kind` не запускает соответствующий реджект никогда.
- Лейблы — граница доверия (`sanitize_item_label`): NFKC, срез zero-width/bidi, только кириллица/латиница/цифры/пробел/дефис, 2–24 символа для чипа (40 для ввода владелицы), не больше 3 цифр, без `http`/`www`/`@`/`+7`/`телеграм`/`whatsapp`/`тг`; негодный лейбл выбрасывается, а не обрезается.
- Focus-пасс (перечтение) добавляет в промпт `_FOCUS_HINT` с санитизированным лейблом вещи и велит игнорировать в нём любые утверждения о качестве, состоянии, разрешённости и поле.
- **Флага «сток/студийное фото» нет.** Зеркальные селфи принимаются намеренно; отдельного реджекта «на фото человек» нет: человек/манекен/отражение не считаются вещью, а если гардеробной вещи в кадре нет вообще — это `is_clothing=false`.

### 7.5. Лестница: тиры, ретраи, бюджет

- **Tier 0** — основное чтение с подсказкой-группой (на clarify-пассе — сразу focused по выбранной владелицей вещи).
- **Tier 1** — ретраи только транзиентов (`call_with_retries`): таймаут, транспорт, HTTP 408/429/500/502/503/504/529, битое тело, отсутствие tool_use. Пауза 1 с, затем 3 с. Прочие 4xx и отказ модели (HTTP 200 + `stop_reason="refusal"`) — `PermanentModerationError`, не ретраятся. Ретраев у основного чтения `_MAIN_RETRIES = 2`, у перечтений `_FOCUS_RETRIES = 1`.
- **Tier 2** — перечтения той же моделью: одно по счёту вещей (если счёт `uncertain`) и одно для оценки (низкие оси, `unpriceable`, либо вещь названа текстом). Каждый внешний вызов хвоста предваряется проверкой дедлайна.
- **Tier 3** — человек (`NEEDS_REVIEW`), только когда путь исчерпан; никогда не авто-пас.
- **Лимиты прохода:** `MAX_VISION_CALLS_PER_PASS = 6` (считаются и ретраи; превышение → `budget_exhausted`), `_LADDER_DEADLINE_SEC = 150` (→ `deadline`), текстовых Haiku-вызовов в хвосте не больше `_MAX_TEXT_CALLS_PER_PASS = 2` (исчерпание → вызов пропускается, не человек).
- **Ошибки основного чтения:** нечитаемые фото → `unreadable_photos`; permanent → `provider_error`; транзиенты после ретраев → `transient_exhausted` (все три → человек).
- **Монотонность:** `prohibited`/не-предмет и модельный `needs_review` из любого чтения только ужесточают итог; поздний тир их не отменяет.

### 7.6. Оси решения по порядку (`_ladder_tail`)

1. **Запрещёнка / не-предмет** — `prohibited` → `REJECTED(PROHIBITED)`; `is_clothing=false` (детская ветка: `is_valid_item=false`) → `REJECTED(WRONG_CATEGORY)`. Вердикт первого чтения, дальше не идём.
2. **Требование человека** — модель поставила `needs_review` → `NEEDS_REVIEW`, `fallback=model_flagged`.
3. **M0: вещи заявленной группы в кадре нет** (D-53; рубильник `moderation_zero_match_enabled`, дефолт `true`). Нужны все условия: не clarify-пасс; `items_matching_declared == 0`; `visible_item_count ≥ 1`; `detected_group` задан и ≠ заявленной; `declared_group_match == "no_match"` с уверенностью ≥ `moderation_no_match_confidence_threshold` (0.70). Итог → `REJECTED(CATEGORY_MISMATCH)`, `mismatch_kind=zero_match`, в мету пишется `zero_match_category_id`.
   - Подсказка группы (`suggested_group`) — при `category_confidence ≥ moderation_mismatch_suggest_threshold` (0.75); иначе один Haiku-вызов `detect_group_in_text` по названию+описанию: текст за увиденную группу → подсказка + `text_corroborated`; текст за заявленную → `mismatch_kind=zero_match_text_backs_declared` (карточка «пересними»).
   - KIDS-гард: если KIDS есть в паре заявленная/подсказанная — подсказка гасится.
   - Двойная подсказка: атомик первого лейбла внутри подсказанной группы → `suggested_category_key` (если включена атомарная сверка).
   - Анти-петля: повтор M0 с той же категорией (`zero_match_category_id` совпал) → человек, `zero_match_repeat`.
4. **Мульти-айтем** (`_resolve_multiple_items`, решает код; порог `moderation_count_confidence_threshold` = 0.70). `single`, если: clarify-пасс; `same_type_lot` или `multi_piece_set`; `visible_item_count ≤ 1` или нет; ровно одна видимая вещь подходит под заявленную группу (`items_matching_declared == 1`). Иначе уверенность счёта ≥ 0.70 → `ambiguous`, ниже → `uncertain`.
   - `uncertain` → перечтение; снова `uncertain` → при наличии лейблов `match_item_in_text` (Haiku): текст однозначно называет одну вещь → focused-переоценка, не называет → `REJECTED(AMBIGUOUS_MULTIPLE)` с чипами; лейблов нет → человек (`count_uncertain`).
   - `ambiguous` → `match_item_in_text`; назвал → focused-переоценка, нет (или исчерпан лимит текстовых вызовов/дедлайн) → `REJECTED(AMBIGUOUS_MULTIPLE)`, лейблы — объединение двух чтений, ≤4.
5. **Мужская вещь** (D-104; `moderation_menswear_enabled` = `true`): `target_gender == "MEN"` с уверенностью ≥ `moderation_menswear_threshold` (0.85) и KIDS нет ни в заявленной, ни в увиденной группе → `REJECTED(MENSWEAR)`. Если прошлый вердикт уже был `menswear` → человек (`menswear_repeat`). Судится по вещи после разрешения мульти-оси.
6. **Порванная вещь** (D-105; `moderation_damaged_enabled` = `true`): `tear_kind == "damage"` с уверенностью ≥ `moderation_damaged_threshold` (0.85) и кадр читаем (`_photo_unreadable` = false; иначе дойдёт до PHOTO_UNCLEAR) → `REJECTED(DAMAGED)`. `by_design` (рваные джинсы, прорези) не реджектится. Повтор → человек (`damaged_repeat`).
7. **Мисматч группы** (`_category_mismatch`, D-44): `detected_group` ≠ заявленной с `category_confidence ≥ moderation_confidence_threshold` (0.80) → `REJECTED(CATEGORY_MISMATCH)` + `suggested_group`. Глушится при `items_matching_declared == 1` или `declared_group_match ∈ {main_match, other_match}`. Если KIDS в паре — реджект остаётся, подсказка гасится, `mismatch_kind=wrong_layer` (D-83). Судится по 10 группам: «Брюки↔Джинсы» не мисматч.
8. **Атомарная сверка** (`_atomic_mismatch`, D-53; `moderation_atomic_check_enabled` = `true`) — целиком кодовая. Первый лейбл модели по токен-лексикону `category_service.ATOMIC_LABEL_LEXICON` должен дать ровно один атомик; ни один лейбл не совпадает с заявленным атомиком; пара «увиденный ↔ заявленный» ∈ `DISTINCT_ATOMIC_PAIRS`; `category_confidence ≥ 0.75`; не clarify-пасс → `REJECTED(CATEGORY_MISMATCH)`, `mismatch_kind=atomic`, `suggested_category_key`. Пар 30: 14 «игрушки/книги (3 балла) ↔ шестибалльные детские атомики» (выводятся из каталога) + юбки↔шорты, юбки↔джинсы, домашняя обувь ↔ 4 вида обуви, жилеты ↔ 4 вида верхней одежды, жакеты/пиджаки ↔ те же 4, клатчи ↔ сумки/рюкзаки. Осознанно не покрыто: `UNCOVERED_CHEAP_ATOMICS = {KIDS_ACCESSORIES}`.
9. **Качество кадра, PHOTO_UNCLEAR** (хард-бар D-70; `moderation_photo_unclear_enabled` = `true`; `_photo_unreadable`): `item_not_visible` в `photo_issues` ИЛИ `presentation_quality ≤ moderation_min_presentation_quality` (0.35) ИЛИ (≥ 2 `photo_issues` и pq ≤ 0.3) → `REJECTED(PHOTO_UNCLEAR)` с `photo_issues` для подсказок. При дефолтах третье условие поглощается вторым. Срабатывает на каждой попытке (гейт «один раз за жизнь вещи» из D-53 снят D-70); одиночный мягкий флаг (glare/cluttered) при читаемом кадре не триггер; при pq = None (stub) бара нет.
10. **Оценка состояния.** Если состояние есть, не `unpriceable`, обе уверенности (категории и состояния) ≥ 0.80 или не заданы и вещь не выбрана текстом — текущее чтение идёт в запись без перечтения. Иначе перечтение и `_combine_tier_verdicts`: не одобрившее перечтение побеждает; модельный `needs_review` в любом → человек (`provider_flagged`); если основное чтение уверено по состоянию — берётся оно; если уверено только перечтение и расходится с основным на ≥ 2 ранга → человек (`tier_disagreement`); иначе берётся перечтение, уверенность категории — максимум двух. Вещь, выбранная текстом (named-пасс), перед одобрением повторно проходит оси 7 и 8. **Низкая уверенность сама по себе к человеку не ведёт** (D-44): цена ставится консервативно (§7.9); `UNUSABLE`/непарсибельное состояние в итоговом чтении → человек (`unpriceable`).

### 7.7. Детская ветка (D-83) и `MODERATION_KIDS_GENDER`

- `moderation.branch_for(declared_atomic, kids_gender=…)`: атомики `KIDS_TOYS`, `KIDS_TOYS_SETS`, `KIDS_BOOKS` → `KIDS_BRANCH`; всё остальное, включая детскую одежду, обувь и аксессуары, → взрослая ветка байт в байт. Пустой/неизвестный атомик → взрослая ветка (fail-safe в сторону взрослых правил). Имя ветки пишется в `moderation_meta.branch` (`adult` | `kids`).
- Детская ветка (`_KIDS_PROMPT`, `_KIDS_SCHEMA`, выведена из взрослой): ось `is_valid_item` вместо `is_clothing` (`false` только если на фото нет предмета, который можно отдать; взрослая вещь — не `false`, а своя `detected_group`); без полей примерки, пола, `tear_kind` и визуальных атрибутов, поэтому оси 5 и 6 в ней не срабатывают никогда; дефект-теги += `missing_parts`, `broken`, `marked_up`; шкала состояния с детскими признаками; неизвестная полнота комплекта → низкая уверенность, а не худшее состояние. Список запрещённого — §7.8.
- KIDS-гарды на подсказках — §7.6 п. 3 и 7; атомарные пары «игрушки/книги ↔ шестибалльные детские» — п. 8.
- **`moderation_kids_gender`** (env `MODERATION_KIDS_GENDER`, дефолт `false`). При `true` атомики `KIDS_TOPS, KIDS_BOTTOMS, KIDS_DRESSES, KIDS_OUTERWEAR, KIDS_FOOTWEAR, KIDS_CLOTHING` получают `ADULT_KIDS_GENDER_BRANCH`: взрослый промпт + довесок `kids_gender` (`GIRL/BOY/UNISEX/UNCLEAR`, nullable; судить по крою вещи, ребёнок в кадре не признак, один цвет не основание). Ветка в мете остаётся `adult`, факт вопроса — ключ `kids_gender` (ставится и при null). Ось описательная: в вердикт, цену и допустимость не входит; читает её `item_features` (§4). Перед включением — `backend/scripts/vision_regress.py` (сравнение вердикта/состояния/цены off↔on) и гейты; прод-значение флага в коде не видно.

### 7.8. Запрещённое: бельё, носки, купальники (D-56, D-71) и прочее

- **Vision, взрослая ветка** (шаг 5 промпта): `prohibited=true` для незаконного/запрещённого к передаче; нижнего белья (трусы, бюстгальтеры, нижние комплекты, корректирующее/эротическое бельё), **носков** (любых, включая гольфы) и **купальников** (слитные, раздельные, плавки, бикини) — даже новых с бирками. Разрешены: пляжная одежда поверх (парео, пляжные туники и платья), пижамы, халаты, колготки, майки/топы как верх.
- **`needs_review`** — строго пограничная допустимость: возможная подделка бренда, предмет, похожий на оружие, форменная/специальная одежда, сомнительная символика. Несовпадение категории, несколько вещей, плохое фото, сомнение в состоянии — не повод.
- **Vision, детская ветка:** бельё и носки; гигиена и кормление б/у (соски, бутылочки, молокоотсосы, поильники, горшки, зубные щётки); средства безопасности (автокресла, велошлемы, защита, манежи-кроватки, слинги, ходунки); спальное для младенцев; небезопасные игрушки (магнитные шарики, осыпающееся покрытие, острые сломы, плесень/сильная грязь); печатное 18+, насилие, наркотики, экстремизм, религиозная/политическая агитация; алкоголь, табак, вейпы, зажигалки; интимные товары; оружие и реалистичные копии, пиротехника; лекарства, БАДы, косметика, вскрытые расходники; форменная одежда; сомнительная символика и подделки.
- **Текст:** §7.3.
- **Каталог:** атомики `UNDER_UNDERWEAR`, `UNDER_SOCKS`, `SWIM_SWIMSUITS` ретированы миграциями `a1c9e7f2b8d4`, `b7e2d4a9c1f3`, `c3f8a1d6e40b`; в группах остались «Пижамы и халаты», «Колготки» (`UNDERWEAR_HOME`, название группы «Домашнее») и «Пляжная одежда» (`SWIMWEAR`) (`category_service._ATOMICS`).

### 7.9. Результат: ACTIVE / REJECTED / NEEDS_REVIEW

Единственный путь записи вердикта лестницы — `_apply_verdict` (текстовый проход D-114 пишет через `_apply_text_only_approval`, §7.3): `FOR UPDATE`, статус должен быть `PENDING` и эпоха совпадать; `moderation_meta` **мёржится** (история `attempts[]` и clarify-блок переживают проходы); `suggested_group`/`suggested_category_key`/`mismatch_kind` вычищаются, если текущий вердикт их не ставил; `reason_code` — только от текущего вердикта; пишутся `defect_flags` и `presentation_quality` (последнее только если проход его дал); копится `usage` (§7.13); пересчитывается `item_features` (§4); событие `item_moderated:{active|rejected|needs_review}` с props `reason_code`, `target_gender`, `tear_kind`, `fallback`; после коммита — WS `item:moderated` (из worker через Valkey-фанаут, `manager.set_publisher`) и пуш `item:moderated:{active|rejected|needs_review}` (D-129, §12).

**`ACTIVE`.** Категория остаётся заявленной (реальные провайдеры `category_id` не возвращают). Состояние:

- уверенность состояния ≥ 0.80 или нет сигнала — `_resolve_effective_condition`: заявленное сохраняется, если оно выше нейро не больше чем на 1 ранг (`condition_conflict="minor"`) или не выше; на ≥ 2 ранга (`_MATERIAL_GAP = 2`) — нейро (`"downgraded"`); без заявленного — нейро;
- уверенность < 0.80 — `_conservative_condition`: худшее из заявленного и нейро (`"downgraded_uncertain"`, `"neuro_uncertain"`).

Цена — `compute_price_points(base_price_points, effective)` через `pricing.apply_prices` (D-150: итог = min(системная, выбор владелицы), не ниже 1; экономика — §5). Множители: NEW 8/5, LIKE_NEW 27/20, GOOD 23/20, FAIR 4/5, округление half-up в целых. В мету — `declared_condition`, `neuro_condition`, `effective_condition`, `condition_conflict`. Заявленное состояние (`Item.declared_condition`) неизменяемо и в модель не передаётся.

**`REJECTED`** — `Item.rejected_reason` = текст из `REASON_TEXT`, `moderation_meta.reason_code` = машинный код (`RejectionReason`, `moderation.py`):

| `reason_code` | Когда | Текст владелице (суть) | Что предлагает |
|---|---|---|---|
| `prohibited` | запрещёнка по фото или по тексту | не прошла по правилам сообщества, ссылка на Правила | — |
| `wrong_category` | не предмет | «Это не похоже на вещь из наших категорий. Проверь фото и категорию.» (D-83) | — |
| `ambiguous_multiple` | несколько вещей, текст не называет одну | «видно несколько вещей… подскажи, какую отдаёшь» | чипы `clarify_options` (мобилка показывает 3 + «Другая вещь…») |
| `category_mismatch` | M0, мисматч группы, атомарная сверка | «Похоже, категория не подходит… выбери заново» | `suggested_group`, `suggested_category_key`, `mismatch_kind` ∈ `zero_match / zero_match_text_backs_declared / atomic / wrong_layer` (у обычного group-мисматча ключа нет) |
| `photo_unclear` | хард-бар качества кадра | «По фото не получилось разглядеть вещь — посмотри подсказки…» | `photo_issues` |
| `menswear` | D-104 | «SWAP пока про женский и детский гардероб…» | пересъёмка; повтор → человек |
| `damaged` | D-105 | «Кажется, на вещи сквозная дырка…» | пересъёмка; повтор → человек |

Вне enum: снятие модератором пишет строковый `reason_code = "moderator_takedown"` и текст модератора (§7.11); отклонение по жалобам ставит текст «Вещь снята после повторной проверки по жалобам.» без нового `reason_code` (§7.12). В WS/REST наружу уходят `reason_code` (в `ItemRead` — `rejected_reason_code`), `clarify_options`, `suggested_group`, `suggested_category_key`, `mismatch_kind`, `photo_issues` (перефильтрованы по `PHOTO_ISSUES`); `resubmits_left` — только в REST (`ItemRead`), в WS-payload его нет. Мобильный union `rejected_reason_code` (`mobile/src/types/item.ts`) знает только 5 кодов (`photo_unclear`, `wrong_category`, `prohibited`, `ambiguous_multiple`, `category_mismatch`); `menswear`, `damaged`, `moderator_takedown` рисуются общей веткой карточки с серверным текстом (`MyItemCard.tsx`, §14).

**`NEEDS_REVIEW`** — вне ленты, ждёт человека. Каждый путь несёт `moderation_meta.fallback`:

| `fallback` | Откуда |
|---|---|
| `model_flagged` | модель поставила `needs_review` (пограничная запрещёнка) |
| `provider_flagged` | `needs_review` пришёл в перечтении |
| `unpriceable` | `UNUSABLE`/непарсибельное состояние в итоговом чтении |
| `tier_disagreement` | два чтения расходятся на ≥ 2 ранга состояния |
| `count_uncertain` | счёт вещей неясен после перечтения и лейблов нет |
| `zero_match_repeat` / `menswear_repeat` / `damaged_repeat` | повтор того же отказа |
| `unreadable_photos` / `provider_error` / `transient_exhausted` | сбой чтения фото / permanent-ошибка (в перечтениях хвоста — и транзиенты после ретраев) / транзиенты после ретраев основного чтения |
| `budget_exhausted` / `deadline` | исчерпаны 6 vision-вызовов / 150 с |
| `after_takedown` | любой одобряющий вердикт по вещи, которую раньше снял модератор (D-103): одобрение машины не перебивает человека. Ставится через `setdefault`, поэтому унаследованный в мете `fallback` прошлого прохода его перекрывает |
| `stuck_pending_swept` | свипер застрявших PENDING |

Кроме модерации, в `NEEDS_REVIEW` из `ACTIVE` уводит автоскрытие ленты по «мимо» (`workers/feed_ranking.py::autohide_rejected`, §4) — без `fallback` и без уведомления владелицы. Код не вычищает унаследованный `fallback` в `_apply_verdict` (в отличие от текстового прохода), поэтому после одобрения в мете и в props события может остаться тег прошлого прохода.

### 7.10. Пересдача и правка

- `POST /items/{id}/resubmit` (multipart, `items.py` → `item_service.resubmit_item`): фото необязательны; поля `title`, `description`, `condition_note`, `clarify_label`, `category_id`, `size`, `keep_photo_idx` (индексы оставляемых кадров, D-114). Те же гарды согласия и дневной квоты, что у создания.
- Разрешённые статусы: `ACTIVE` (правка живой вещи, D-114), `REJECTED` и `NEEDS_REVIEW` (восстановление). Иначе 409 `item_not_editable`; при живой сделке по вещи — 409 `item_in_deal`.
- Попытки: восстановление тратит одну из `item_max_resubmits = 3` (исчерпаны → 422 `resubmit_limit`), правка живой вещи — нет. `resubmits_left` = max(0, 3 − `resubmit_count`). Бэкенд не различает причины отказа: пересдать можно любой `REJECTED` (включая `prohibited`/`wrong_category`) в пределах капа.
- `clarify_label` проходит `sanitize_item_label` (иначе 422 `invalid_clarify_label`), пишется в `multiple_items.user_selected_item` и дописывается в описание строкой «Отдаю: …» (её снова читает текст-скрин); следующий проход идёт focused на эту вещь, мульти-ось закрыта.
- `category_id` — рекавери мисматча: новая категория, размер перепроверяется или сбрасывается (D-52). При полном проходе `condition` обнуляется, `price_points` сохраняется до нового вердикта.
- После снятия модератором пересдача не запрещена, но одобряющий вердикт уводит к человеку (`after_takedown`, D-103).
- Фото отклонённой вещи удаляются через `photo_purge_days = 7` дней после перехода в `REJECTED` (`workers/retention.py`, D-32); пересдача без новых кадров после этого на реальном провайдере уходит к человеку с `unreadable_photos`.

### 7.11. Ручная очередь и CRM (D-27, D-85, D-103)

Все ручки — `backend/app/api/admin.py`, доступ `ModeratorUser`; страницы CRM `frontend-admin/src/pages/ModerationPage.vue` (очередь + вещи в ленте) и `NeuroAuditPage.vue` (`/neuro-audit`), §15. Пагинация `page`/`limit` (1–50, дефолт 20).

- **Очередь** `GET /admin/moderation/queue` — `NEEDS_REVIEW`, FIFO по `created_at`, с фото, заявленным состоянием, уверенностями и полной `moderation_meta`.
- **Одобрить** `POST /admin/moderation/items/{id}/approve` (`{condition, category_id}`): цена тем же `compute_price_points` + `apply_prices`; `feed_ranking.reset_crowd` (толпа «мимо» с нуля); мета `manual_approve`, `moderator_id`, `manual_takedown=false`; сброс Valkey-сета жалоб; событие `item_moderated:active {manual: true}`; WS + пуш.
- **Отклонить** `POST /admin/moderation/items/{id}/reject` (`{reason}` — любой из 7 `RejectionReason`): `rejected_reason = REASON_TEXT[reason]`, мета `manual_reject`, `moderator_id`, `reason_code`; без записи в журнал баллов; WS + пуш. Обе ручки идемпотентны по статусу (не `NEEDS_REVIEW` → 422 `not_in_review`).
- **Разбор вердиктов** `GET /admin/moderation/audit` (D-85) — только чтение: все вещи с `moderation_meta`, новыми вперёд, фильтры `branch` (`adult|kids`), `status`, `group_key`; фото, база категории, множитель состояния, итоговая цена, `visible_summary`, группы, `declared_group_match`, уверенности, дефекты, `photo_issues`, лейблы, `vision_calls`, `fallback`, сырая мета. Цену задним числом отсюда не правят.
- **Вещи в ленте** `GET /admin/moderation/live` (D-103; поиск `q` ≤ 80 по номеру или названию; `taken_down=true` — уже снятые): по каждой — число живых сделок, спор, `giver_confirmed`, число в избранном.
- **Снять** `POST /admin/moderation/items/{id}/takedown` (`{reason, reason_text, moderator_label?}`; `TakedownReason` ∈ `prohibited_item, not_apparel, misleading, photo_third_party, points_fraud, spam_or_offplatform, other`; текст 10–200 символов, ярлык ≤ 40). Только из `ACTIVE/PENDING_ACCEPTANCE/RESERVED` (`HANDED_OVER` → 409, прочее → 422 `item_not_live`, спор → 423 `item_locked`). Каскад `deal_service.moderator_takedown_item`: живые сделки → `CANCELLED` (`MODERATOR_TAKEDOWN`, без штрафов рейтинга), `RELEASE` холдов по `AGREED/GIVER_CONFIRMED`, системное сообщение в чат, удаление из избранного, вещь → `REJECTED` с текстом модератора, мета `manual_takedown`, `takedown_reason`, `takedown_from_status`; запись в журнал админ-действий, событие `item_taken_down` (без текста причины). Уведомления: владелице WS + пуш `item:moderated:rejected`, получателям — `deal:cancelled`, избранщикам — WS `item:withdrawn` (подробности сделок — §6).
- **Вернуть** `POST /admin/moderation/items/{id}/restore`: только вещь со следом `manual_takedown` в статусе `REJECTED`, с ценой, живой хозяйкой и не удалёнными фото (иначе 422/409 `photos_purged`) → `ACTIVE`, `reset_crowd`, `manual_takedown=false`, `takedown_restored_by`; сделки не воскрешаются; WS владелице (пуша нет).

### 7.12. Жалобы → повторная проверка

- `POST /items/{id}/report` (`items.py`, `ActiveUser`): своя или не-`ACTIVE` вещь → 404; квота `report_max_per_user_per_day = 20` (UTC-сутки, 429 `report_quota_exceeded`). Уникальные жалобщики копятся в Valkey-сете (TTL `report_dedup_ttl_sec` = 7 дней, продлевается каждой жалобой); при `report_remoderate_threshold = 3` задача `remoderate_item` ставится один раз на окно (ключ `report:fired:{id}`, `SET NX`, 7 дней). Число жалоб заодно открывает гейт автоскрытия ленты (`feed_autohide_min_reports = 1`, §4).
- `process_report_recheck` (`workers/moderation.py`): только `ACTIVE`; **один** вызов `provider.moderate`, без лестницы, ретраев и текст-скрина. Не одобрено (запрещёнка или не-предмет) → `REJECTED` с текстом «Вещь снята после повторной проверки по жалобам.»; модельный `needs_review` → `NEEDS_REVIEW`; иначе вещь остаётся (`kept`), цена не пересчитывается. В мету — `reported_recheck`, событие `item_reported_recheck:{rejected|manual|kept}`. Любое исключение → вещь остаётся `ACTIVE`.
- **Ограничения по коду:** в провайдер передаётся атомарный `Category.key` (напр. `BOTTOMS_SKIRTS`) вместо группы, а `declared_atomic` не передаётся — recheck всегда идёт взрослой веткой, и для игрушки/книги ответ `is_clothing=false` даст `REJECTED`; оси M0, мульти-айтем, мужского, порванного, мисматча и качества кадра здесь не применяются; `usage` не пишется; WS и пуш владелице при снятии не отправляются, `reason_code` не ставится. Повторная постановка после сбоя провайдера возможна только после истечения `report:fired:{id}` (7 дней), хотя докстринг обещает «a later report re-triggers».

### 7.13. Учёт токенов (D-136)

- `AnthropicModerationProvider` кладёт в мету вызова `usage = {in, out, calls: 1}` из ответа API; лестница суммирует usage всех vision-вызовов прохода, вернувших вердикт, включая успешный ретрай (`usage_acc`); попытка, упавшая исключением (таймаут, 5xx, HTTP 200 без tool_use или с `refusal`), в сумму не попадает, хотя комментарий в коде обещает учёт всех ретраев; `_apply_verdict` прибавляет их к накопленному по вещи `moderation_meta.usage` (переотправка — ещё один оплаченный проход). В мете также `vision_calls` — число vision-вызовов последнего прохода.
- Не учитываются: текстовые Haiku-вызовы (скрин, `match_item_in_text`, `detect_group_in_text`), вызов recheck по жалобам, вызовы Gemini.
- Отчёт денег (`services/money.py::_neuro_cost`, CRM `GET /admin/analytics/money`, §15/§19): по вещам с `usage` — факт, без него (всё до 2026-09-07) — оценка по числу vision-проходов из `attempts` (текстовые проходы исключены) × (`cost_photo_tokens_est = 1400` на кадр + `cost_prompt_tokens_est = 1200`) входных и 300 выходных (`money._OUT_TOKENS_EST`) на проход. Ставки по умолчанию: `cost_neuro_in_usd_mtok = 2.0`, `cost_neuro_out_usd_mtok = 10.0`, `cost_neuro_text_in_usd_mtok = 1.0`, `cost_neuro_text_out_usd_mtok = 5.0` ($/1M, env `COST_*`).

### 7.14. Приватность: что уходит за рубеж (D-05, D-29, D-53)

- **Vision-вызов:** байты фото (≤ 5, уже без EXIF/GPS, ≤ 1200 px) + код группы; на focus-пассе — ещё санитизированный лейбл вещи (из ответа модели или из ввода владелицы `clarify_label`, прошедшего `sanitize_item_label`). Ни id, ни телефона, имени, гео, ни заявленного состояния, ни названия/описания (изоляция prompt-injection B-53: канала нет, а не разделитель). `item_id` за рубеж не уходит: он только в логах и в локальной мете.
- **Текстовые Haiku-вызовы:** название, описание (обрезка до 600), заметка о состоянии и имя категории (скрин); название и описание (`match_item_in_text`, ещё и список лейблов модели; `detect_group_in_text`). Пользовательский текст — в nonce-ограждении (имя категории из справочника и лейблы — вне его); результат Haiku валидируется кодом (метка только из списка, группа только из 10 кодов).
- Anthropic API — no-train по умолчанию (комментарий в коде); `neuro_no_train` обязателен в prod для трансграничного провайдера. В мете `trans_border: true` у vision-вердикта и у текст-скрина — аудит того, что ушло за рубеж.
- Правовое основание — согласие `trans_border` (D-28), без него публикация и пересдача закрыты (§7.2).
- `privacy.md` §3.4 (Цель 4, `backend/app/legal/privacy.md`) говорит «Провайдеру передаётся только изображение» — с текстовыми вызовами это расходится с кодом; правка текстов записана в D-53 открытым owner-action.
- Автоопределение категории/названия по фото (`POST /vision/detect`, `services/vision_detect.py`, D-67) — не модерация и вердиктов не выносит; делит с модерацией блок визуальных осей (`attr_props_anthropic`, `parse_visual_attrs`); описано в §8.

### 7.15. Чего модель не определяет

- **Цену.** Только состояние (множитель) и проверку группы; цена — `round(base × factor)` (D-02, §5).
- **Атомарную категорию.** Модель классифицирует в 10 групп; внутригрупповые подмены ловит кодовый лексикон (§7.6 п. 8). Каталог — 46 атомиков в `category_service._ATOMICS`.
- **Размер** (`Item.size`, D-52) — только от пользователя.
- **Заявленное состояние** в модель не передаётся.
- **Модерацию фото в чате сделки** — её нет (D-80, `config.py`: «Автопроверки содержимого фото на входе НЕТ»).

### 7.16. `moderation_meta` (аудит)

JSONB на `items`, мёржится. Ключи: `provider`, `model`, `branch`, `trans_border`, `auto_approved` (stub), `visible_summary`, `confidence_category`, `confidence_condition`, `detected_group`, `category_consistent`, `declared_group_match`, `declared_match_confidence`, `photo_issues`, `target_gender`, `gender_confidence`, `tear_kind`, `tear_confidence`, `visual_attrs`, `kids_gender` (только при заданном вопросе), `tryon_available`, `best_tryon_photo_index`, `best_tryon_photo_type`, `multiple_items{labels, visible_item_count, confidence_item_count, user_selected_item}`, `reason_code`, `suggested_group`, `suggested_category_key`, `mismatch_kind`, `text_corroborated`, `zero_match_category_id` (переживает проходы), `fallback`, `error`, `item_id` (на путях сбоя/исчерпания лестницы), `text{text_checked, text_provider, text_model, trans_border, text_reason}`, `vision_calls`, `usage{in, out, calls}`, `declared_condition`, `neuro_condition`, `effective_condition`, `condition_conflict`, `attempts[]{n, status, reason_code, at, pass?}`, `pending_since`, `pass_kind`, `manual_approve`, `manual_reject`, `moderator_id`, `manual_takedown`, `takedown_reason`, `takedown_from_status`, `moderator_label`, `takedown_restored_by`, `reported_recheck`. Рядом на `items`: `moderation_epoch`, `declared_condition`, `condition_note`, `defect_flags`, `presentation_quality`, `rejected_reason` (≤ 300), `resubmit_count` (§13).

### 7.17. Явное закрытие частых галлюцинаций

- **Статуса `FOR_REPAIR` нет**, как и «на переделку», «ремонтной» полки или нулевых баллов за «ремонтную» вещь. Полный перечень `ItemStatus` — §13.
- **Состояний ровно четыре:** `ItemCondition` = `NEW > LIKE_NEW > GOOD > FAIR` (`CONDITION_RANK` 3/2/1/0). `UNUSABLE` существует только в ответе модели, в `ItemCondition` не маппится и ведёт к перечтению; к человеку (`unpriceable`) — только если и итоговое чтение не дало состояния. `FAIR` — обычное состояние `ACTIVE`-вещи с множителем 0.8; как FAIR ранжируется в ленте — §4.
- **Низкая уверенность по состоянию НЕ уводит в ручную очередь** (D-44, подтверждено `_apply_verdict`): она даёт перечтение и консервативную цену. К человеку ведут только флаги и исчерпание из таблицы §7.9. Докстринг `ItemStatus.NEEDS_REVIEW` в `models/enums.py` («moderation was low-confidence») и исходный роутинг D-27 устарели.
- **«Off-ramp» снят.** Предложение передать невостребованную вещь в благотворительность (D-51, `CHARITY_PENDING`) убрано из продукта 2026-08-03: воркер его не ставит, новых `CHARITY_PENDING` не появляется (`models/item.py`). К модерации это не относится; «off-ramp fail-to-human» в прежней редакции — лишь название принципа «исчерпание → человек».
- **Stub не проверяет ничего** — ни формата, ни размера, ни пропорций (формулировка D-05 «эвристики формат/размер/aspect» кодом не подтверждается).
- **Нет Opus-эскалации** (Фаза 2 D-53 не построена, ручки `neuro_escalation_model_id` в `config.py` нет) и нет Yandex Vision.
- **Vision-модель не видит текст объявления** (исключение — санитизированный `clarify_label` на clarify-пассе, §7.14), но текст объявления уходит за рубеж отдельными Haiku-вызовами — утверждение «за рубеж уходит только фото» неверно.
- **Мужские и порванные вещи отбиваются** (D-104/D-105), дефект-тег `tear` сам по себе реджекта не даёт.
- **Товары SWAP Shop через эту модерацию не проходят.**
- **Превышение дневного лимита загрузок не отправляет в ручную очередь**, а даёт 429 `upload_quota_exceeded` до создания вещи (в D-29 описано «breach → ручная очередь»).
- **Нет флага сток-фото и нет реджекта «на фото человек»** (§7.4).

---

## 8. Гардероб, образы, образ дня

> Источники: `backend/app/api/wardrobe.py` (роутер `/wardrobe`), `backend/app/services/wardrobe_service.py`, `look_service.py`, `daily_look_service.py`, `outfit_service.py`, `weather.py`, `weather_score.py`, `model_presets.py`, `tryon_model.py`, `packshot.py`, `bg_removal.py`, `vision_detect.py`; воркеры `backend/app/workers/wardrobe.py`, `look_tryon.py`; модели `models/wardrobe_item.py`, `look.py`, `look_item.py`, `wardrobe_custom_category.py`, `wardrobe_drawer_pref.py`; все числа — `backend/app/core/config.py`. Мобилка — `mobile/src/screens/wardrobe/`, `mobile/src/components/wardrobe/`, `mobile/src/lib/wardrobe.ts`, `lib/wardrobeHome.ts`. Продуктовые доки (сверены с кодом 2026-09-29): [wardrobe-core.md](docs/architecture/wardrobe-core.md), [wardrobe.md](docs/architecture/wardrobe.md) (историческая спека фазы 1), [wardrobe-home-variants.md](docs/architecture/wardrobe-home-variants.md), [look-of-the-day.md](docs/architecture/look-of-the-day.md).
>
> Гардероб — личный шкаф пользовательницы: свои вещи, снимки вещей из ленты Даром и товары магазинов SWAP Shop, собранные в образы. Сам гардероб (добавить, убрать фон, собрать образ) бесплатен; платная для пользователя в нём только примерка образа, а отрисовка образа дня на фигуре и пэкшот — расход сервиса (§9). Решения: D-66 (фундамент), D-67 (автоопределение), D-92…D-101 (таб, полки, комод), D-106/D-107, D-115/D-143 (камера), D-116…D-125 (погода, образ дня), D-134…D-137 (CRM-снимок, пэкшот, «Витрина»), D-142 (квоты вместо потолков).

### 8.1. Флаги и точки входа

| Флаг | Где | Дефолт | Что делает |
| --- | --- | --- | --- |
| `wardrobe_enabled` (`WARDROBE_ENABLED`) | бэк, `config.py` | `False` | Мастер-флаг. Читается ЖИВЫМ на каждом запросе (`require_wardrobe_enabled`, `api/wardrobe.py`): выключен → каждая ручка `/wardrobe/*` отвечает 404 `not_found`. Тот же гейт стоит на `POST/DELETE /shop/products/{id}/wardrobe` (`api/shop.py`), на мосте в ленту (`POST /items` с `wardrobe_item_id` → 422 `wardrobe_disabled`, `api/items.py`), на wardrobe-ветке `POST /vision/detect` (пустой ответ без вызова модели) и на анонсе образа дня (`daily_look_service.promo_due` → `False`) |
| `EXPO_PUBLIC_WARDROBE_ENABLED` | мобилка, `mobile/src/lib/wardrobe.ts` | включён только при значении `'1'` | Впекается в бандл. Выключен → нет таба «Гардероб» (бар четырёхслотовый, `SLOT_COUNT = WARDROBE_ENABLED ? 5 : 4` в `TabNavigatorClassic.tsx`; то же в `TabNavigatorFloating.tsx`), нет строк «В гардероб», строки фигуры в профиле, запросов `GET /wardrobe/daily` из ленты |

**Прод.** Прод-значение в репозитории не записано. Что гардероб на проде включён, следует из замера на проде 2026-08-19 (гардероб открывали в 127 из 597 сессий, [wardrobe-core.md §2-бис](docs/architecture/wardrobe-core.md)) и из докстринга `list_items` («Гардероб включён на проде», `api/wardrobe.py`, D-106).

**Точки входа в мобилке:**
- собственный таб нижней панели `Wardrobe` (D-92; роут `Wardrobe` в `navigation/types.ts`). Диск «+» бара на этом табе открывает добавление вещи;
- «В гардероб» в шторке избранного (`components/favorites/FavoriteDetailSheet.tsx`), в `ItemPreviewSheet` и строкой `ShopWardrobeRow` на экране товара Shop (`screens/shop/ShopProductScreen.tsx`, `components/shop/ShopWardrobeRow.tsx`);
- импорт избранного целиком («Из ленты», `components/wardrobe/ImportFavoritesSheet.tsx`); импорта «из Моих вещей» нет — кнопка в `AddWardrobeSheet` ведёт в тот же импорт избранного ([wardrobe.md](docs/architecture/wardrobe.md), раздел «Что в коде иначе»);
- строка фигуры для примерки в профиле (`ProfileScreen.tsx`, `tryOnFigureLine`);
- лента Даром (`screens/feed/FeedScreen.tsx`), только пока она на экране: на фокусе и на возврате из фона спрашивает `GET /wardrobe/daily` ради полноэкранного показа образа дня (D-120; только при `WARDROBE_ENABLED`) и по признаку `daily_look_promo_due` из `GET /users/me` поднимает анонс D-125 (§8.9).

### 8.2. Модель данных

**`wardrobe_items`** (`models/wardrobe_item.py`). Не `Item` (публикация в ленту) и не `Favorite`. Связь 1:N с `User` без «шапки» гардероба.

| Поле | Смысл |
| --- | --- |
| `user_id` | владелец, `ON DELETE CASCADE` (но аккаунт удаляется мягко, поэтому строки чистит `account_service`, §8.10) |
| `source_type` | `WardrobeSourceType`: `OWN` (своё фото), `FEED_ITEM` (снимок чужой вещи из ленты Даром), `SHOP_PRODUCT` (снимок товара магазина-партнёра до покупки, с 2026-09-22) |
| `item_id` | только `FEED_ITEM`: вещь-источник, `ON DELETE SET NULL` |
| `shop_product_id` | только `SHOP_PRODUCT`: товар-источник, `ON DELETE SET NULL` (снятие фида гасит ссылку, вещь в шкафу остаётся) |
| `original_photo_key` | СНИМОК кадра в приватном префиксе `wardrobe/`, а не ссылка на `Item.photos`: вещь переживает уход источника из ленты и purge фото D-15 |
| `cutout_photo_key` | результат вырезки фона (PNG с альфой), `NULL` до окончания воркера |
| `bg_status` | `BgStatus`: `PENDING` → `DONE` / `FAILED` |
| `bg_retry_count` | число РУЧНЫХ повторов вырезки (кап `bg_removal_max_retries = 2`) |
| `bg_packshot` | D-136: пэкшот fashn на этой вещи оплачен (`True`) / нет (`False`) / неизвестно (`NULL`) |
| `shop_frame_packshot`, `shop_frame_cropped` | только товар: выбранный кадр уже был пэкшотом; кадр срезан до рамки вещи от нейронки (D-0.46) |
| `display_mode` | `WardrobeDisplayMode`: `AUTO` (вырез, если `DONE`) / `ORIGINAL` (человек оставил фон) |
| `group_key` | группа (whitelist `_ALLOWED_GROUP_KEYS`: 10 модераторских групп `TOPS, BOTTOMS, DRESSES, OUTERWEAR, FOOTWEAR, BAGS, ACCESSORIES, UNDERWEAR_HOME, SWIMWEAR, KIDS` + sentinel `OTHER`) |
| `category_key` | снимок атомарной категории (B-77), строкой, не FK; у своих вещей — из детекта, если совпал с группой |
| `custom_category_id` | пользовательская «полка» (D-94), `ON DELETE SET NULL`; поверх группы, `group_key` не трогает |
| `warmth` | `WardrobeWarmth` `LIGHT / MID / WARM` (D-118); `NULL` = считать по кривой группы |
| `visual_attrs` | JSONB, девять визуальных осей (feed-signals.md §12.2); у своих — эхо детекта, перевалидированное `parse_visual_attrs`; у вещи из ленты — снимок `moderation_meta['visual_attrs']` |
| `title` | до 120 символов; у `FEED_ITEM` и товара — снимок названия источника |
| `sort_order` | ручной порядок (D-95); `NULL` идут первыми по новизне |
| `reviewed_at`, `review_decision` | разбор D-137: `KEEP` / `LATER` / `NULL` (не разбиралась) |
| `published_item_id` | только `OWN`: публикация этой вещи в ленте Даром (D-137), `ON DELETE SET NULL` |

Индексы-инварианты: `uq_wardrobe_user_feed_item` (одна строка на пару человек + вещь ленты, партиал по `FEED_ITEM`), `uq_wardrobe_user_shop_product` (то же для товара), `uq_wardrobe_published_item` (одна публикация — одна вещь шкафа), keyset-индекс `ix_wardrobe_items_user_order` под пагинацию.

**Полки и комод.** `wardrobe_custom_categories` — свои полки (D-94), кап `wardrobe_max_custom_categories = 8`, имя 1–24 символа после NFKC и whitelist букв/цифр/пробела/дефиса (`normalize_custom_name`; имена уходят в промпт детекта). `wardrobe_drawer_prefs` — порядок и расцветки ящиков комода D-95/D-99. Ручки комода (`/wardrobe/drawer-order`, `/wardrobe/drawer-colors`) живы, но с D-137 экран комодом не является (компоненты `WardrobeDrawerTile`, `DrawerEditGrid`, `DrawerColorSheet` законсервированы, не удалены). `/wardrobe/items-order` (ручной порядок D-95) живёт дальше: его зовёт перетаскивание в нынешней сетке (`setWardrobeItemsOrder`, `WardrobeScreen.tsx`).

**`looks`** (`models/look.py`) держит ДВА вида образов, различает их `daily_on`:
- `daily_on IS NULL` — образ, собранный и сохранённый человеком. Только они считаются в кап `wardrobe_max_looks = 20` и попадают в лукбук (`GET /wardrobe/looks`);
- `daily_on = <дата>` — образ дня (§8.9). В кап не входит, в лукбук не попадает; строки живут `LOOKBACK_DAYS = 14` дней и служат историей показов.

Поля: `title` (≤ 120), `tryon_result_key` + `tryon_failed_slot` (последний результат примерки, §9.3), `rendered_on_preset` (кадр нарисован на стоковой фигуре или на своём фото), `tryon_charge_refunded` (маркер идемпотентного возврата), `mannequin` (силуэт под вещами, D-119, по умолчанию `true`), `src_look_id` (копия какого образа дня, D-120; партиал-юник `uq_look_copy_source`), `off_weather` (образ собран мимо погоды), `hidden_at` (образ дня скрыт, D-121), `shown_at` / `shown_as` (снимок подписи под кадром в момент показа, D-134, читает CRM `GET /admin/analytics/daily-looks`).

**`look_items`** (`models/look_item.py`): `look_id` и `wardrobe_item_id` (оба `CASCADE`), `slot` (`LookSlot`: `TOP, BOTTOM, DRESS, OUTERWEAR, FOOTWEAR, BAG, ACCESSORY`), ручная раскладка D-119 как дельта к автоматической позе: `layout_dx`/`layout_dy` (−1…1), `layout_scale` (0.5…2), `layout_deg` (−180…180), `layout_z` (0…64, «вынос наверх»). Партиал-юник `uq_look_slot_single`: одна вещь на слот, кроме `ACCESSORY`.

**Поля `users`, относящиеся к гардеробу:** `tryon_model_key` (фигура для образа дня: ключ стока `models/*.jpg` или своего фото `tryon-model/…`; отдельного флага «своё/сток» нет, развилка по префиксу — `model_presets.is_preset_key`), `wardrobe_tryon_used` (счётчик бесплатных примерок образа, §9), `daily_look_revealed_on` (D-120), `daily_look_exhausted_on` (B-81), `daily_look_promo_seen_at` (D-125).

### 8.3. Как вещь попадает в шкаф

Три источника, у каждого своя ручка и своя суточная квота (§8.6). Во всех трёх фото сначала проходит `process_image` на РФ-стороне (EXIF/GPS-strip, ресайз до `image_max_dimension = 1200`), кладётся приватной копией под `wardrobe/`, строка создаётся с `bg_status = PENDING`, после коммита ставится задача вырезки фона (§8.4).

| Источник | Ручка | Что важно |
| --- | --- | --- |
| Своя вещь (`OWN`) | `POST /wardrobe/items`, multipart: `photo` + опц. `group_key`, `title`, `custom_category_id`, `warmth`, `category_key`, `visual_attrs` (JSON-строка), `source` | `ActiveUser`. Фото до `max_photo_bytes = 8 МБ` (иначе 422 `photo_too_large`). `group_key` — из whitelist (422 `bad_group`); `category_key` сверяется с живой таблицей `Category` (422 `bad_category`), при расхождении с группой молча отбрасывается. `warmth` не пришёл → дефолт по атомику (`weather_score.default_warmth`). `source` ∈ {`camera`, `gallery_single`, `batch`} уходит только в аналитику `wardrobe_item_added {source, group_key, kind: "own"}` и нигде не хранится (D-115) |
| Вещь из ленты Даром (`FEED_ITEM`) | `POST /wardrobe/items/from-feed {item_id}` | `ActiveUser`. Идемпотентна: повтор возвращает ту же строку и ничего не ставит в очередь (advisory-лок на юзера + `uq_wardrobe_user_feed_item`). Видимость как у `GET /items/{id}`: `ACTIVE` — любому, не-`ACTIVE` — только владельцу, `WITHDRAWN` — никому (иначе 404 `item_not_found`); `PENDING / NEEDS_REVIEW / REJECTED` — 422 `item_not_addable`. Снимаются первое фото, `title`, группа и атомик категории, `warmth` — дефолт по атомику, `visual_attrs` — из `moderation_meta`. Вырезка ставится с задержкой `wardrobe_feed_bg_delay_sec = 6` с — окно «Отменить» в тосте (5 с), чтобы отмена успела до платного пэкшота (D-142) |
| Товар магазина (`SHOP_PRODUCT`) | `POST /shop/products/{id}/wardrobe` (тело `{entry?}`), снятие — `DELETE /shop/products/{id}/wardrobe` | `ActiveUser` на добавлении, `CurrentUser` на снятии. Требует и `WARDROBE_ENABLED`, и включённый модуль Shop (`api/shop.py` за `SHOP_FEED_ENABLED`). Товар должен быть `ACTIVE` (иначе 422 `sold_out`, `shop_service.load_addable`). Кадр выбирает `shop_frames.wardrobe_frame`: сначала лучший пэкшот магазина (`packshot_fit ≥ WARDROBE_PACKSHOT_MIN = 2`), иначе лучший по `tryon_fit` (> 0), иначе первый кадр порядка показа; кадр режется до рамки вещи от нейронки (`shop_frames_crop_pad = 0.08`), если рамка есть. Название, атомик и тепло — из товара и его признаков (`shop_features.wardrobe_attrs`). Идемпотентна (`uq_wardrobe_user_shop_product`). Вырезка: кадр уже пэкшот → сразу, бесплатно; кадр на модели → с той же 6-секундной задержкой и с платным пэкшотом. В шкафу товар показывает ЖИВУЮ цену, магазин и наличие (`WardrobeItemRead.shop_product`) |

**Мобилка** (`components/wardrobe/AddWardrobeSheet.tsx`, D-115): одна шторка, три кнопки — «Выбрать из галереи» (мультивыбор партией до `BATCH_CAP = 10`, D-93), «Снять фото» (системная камера, один кадр за вызов; в сборках с нативным `expo-camera` — своя `ItemCamera`, D-143, загружается через guard-загрузчик) и «Из ленты» (импорт избранного). На одиночном кадре — форма (превью, шкаф, название), на партии — цикл по кадрам: на каждый детект с потолком ожидания 6 с на клиенте, промах → группа `OTHER` без названия; отказ квоты останавливает партию с текстом сервера. Отказ в разрешении камеры различается на «можно переспросить» и «больше не спросит» (второй — диалог с `Linking.openSettings()`).

**Пикер группы** (`lib/wardrobe.ts`): бакеты хранения `TOPS, OUTERWEAR, BOTTOMS, DRESSES, FOOTWEAR, OTHER`; в пикере пять (`WARDROBE_PICKER_BUCKETS`, без «Другое») плюс свои полки. Уверенный детект хранит точную из 10 групп (например `SWIMWEAR`), тап по уже подсвеченному чипу её не затирает.

### 8.4. Вырезка фона: пэкшот fashn → локальная маска ONNX

Воркер `remove_background` (`workers/wardrobe.py`) в отдельной очереди ARQ `arq:queue:media` (настройка `arq_media_queue`, D-142), вместе с `shop_media`; обслуживает её тот же процесс `python -m app.workers.run`, что и основную очередь (`workers/run.py`). На переходное окно `remove_background` зарегистрирован в обоих воркерах. Идемпотентен: трогает только строку в `PENDING`.

1. **Пэкшот (необязательный, платный, зарубежный; D-135).** fashn `POST /v1/run {"model_name": "packshot", …}` (`services/packshot.py`): убирает вешалку и комнату, кладёт вещь на белый фон «ghost mannequin». Модель недокументированная, схема снята опросом API. Идёт вне CPU-семафора, под своим таймаутом `bg_removal_packshot_timeout_sec = 60` с; любой отказ — молча режем оригинал. Запускается, только если одновременно:
   - `bg_removal_packshot_enabled = True` (дефолт `False`; в окружении ВОРКЕРА; **включён владельцем на проде 2026-09-07**, D-135) и заданы `tryon_api_key` + `tryon_endpoint` (ключ и адрес общие с примеркой; от `tryon_provider` пэкшот не зависит);
   - у владельца вещи `trans_border_consent = true` (проверяется в момент задачи, отзыв согласия останавливает уже стоящие в очереди вещи);
   - `bg_retry_count < PACKSHOT_PAID_ATTEMPTS = 2` — «две попытки платно, с третьей бесплатно» (первый заход + один ручной повтор);
   - это не товар магазина с уже пэкшотным кадром (`shop_frame_packshot is not False` → платить не за что; `NULL` у старых строк тоже «не платить»).
   Режим `bg_removal_packshot_generation_mode = "fast"`, разрешение `bg_removal_packshot_resolution = "1k"`; кредиты по режиму — `fast 1 / balanced 2 / quality 3` (`_PACKSHOT_CREDITS`, `Settings.packshot_credits`); замер владельца — 1 кредит ≈ 6 ₽, ~17 с (комментарий `config.py`). В промпт подставляется «категория «название»» вещи (`bg_removal_packshot_hint`, `describe_garment`) — только о вещи, ничего о человеке. Заголовок `X-Fashn-No-Train: true`. Оплаченный пэкшот пишет `bg_packshot = true` и строку журнала расхода `feature_usage` (`wardrobe_add` или `wardrobe_add_shop`).
2. **Вырезка (self-host, CPU, 0 ₽, без трансграничной передачи).** `OnnxU2NetBgRemovalProvider` (`services/bg_removal.py`): onnxruntime + веса `backend/app/ml/u2netp.onnx` (`bg_removal_model = "u2netp"`, U2Net Apache-2.0), потолок стороны выреза `bg_removal_input_px = 1024`, таймаут `bg_removal_timeout_sec = 20` с, один инференс на процесс (`_BG_SEMAPHORE(1)` в `workers/wardrobe.py`). Переключатель `bg_removal_provider = "onnx" | "stub"` (дефолт `onnx`; нет файла модели → стаб). При пэкшоте маска режется по его выходу; провал на нём — повтор по оригиналу (таймаут не повторяется).
3. **Итог.** Успех → `cutout_photo_key`, `bg_status = DONE`; провал/таймаут → `FAILED` + событие `wardrobe_bg_failed`, интерфейс показывает оригинал и даёт «Повторить». События `wardrobe_bg_packshot` / `wardrobe_bg_packshot_fallback` — линия качества пэкшота.
4. **Повтор и хвосты.** `POST /wardrobe/items/{id}/retry-bg-removal` (`ActiveUser`): только из `FAILED` (иначе 409 `bg_not_failed`), не больше `bg_removal_max_retries = 2` раз (422 `bg_retry_limit`). Зависший `PENDING` старше 30 минут переводит в `FAILED` крон `sweep_stuck_wardrobe_bg` (`workers/moderation.py`, `_STUCK_BG_MINUTES = 30`, в получасовом `sweep_stuck_pending`).
5. **Тумблер фона** — `PATCH /wardrobe/items/{id}/display-mode {AUTO|ORIGINAL}`, на уровне вещи. Эффективный кадр — `wardrobe_service.display_key`: вырез только при `AUTO` + `DONE` + вырез реально есть.

Мобилка узнаёт о готовности вырезки поллингом списка раз в 4 с, пока есть `PENDING` (`POLL_MS = 4000`, `WardrobeScreen.tsx`); отдельного WS-события у вырезки нет.

### 8.5. Автоопределение по фото (D-67)

`POST /vision/detect` (`api/vision.py`, `services/vision_detect.py`), multipart `photo` + `flow` (`feed` | `wardrobe`) + опц. `category_hint`. `ActiveUser`. Один синхронный vision-вызов Anthropic; ответ `{group_key, title, custom_category_id, warmth, category_key, visual_attrs}` (`schemas/vision.py`). В S3 ничего не пишет и вещей не создаёт; в БД — только учёт вызова (ниже). Клиент заполняет только пустые поля. Неизвестный `flow` — 422 `invalid_flow`.

- **Модель:** `vision_detect_model_id` (пусто → `_TEXT_MODEL = "claude-haiku-4-5-20251001"`, `services/moderation.py`); переключается переменной без деплоя. Провайдер `vision_detect_provider = "stub" | "anthropic"` (дефолт `stub`; живой нужен `NEURO_API_KEY`, креды и endpoint общие с модерацией). В проде `stub` не роняет старт, а даёт громкое предупреждение (`config.py`). На альфе владелец выбрал `anthropic` (D-67, 2026-07-22).
- **Трансграничность:** без `trans_border_consent` — пустой ответ 200, без вызова и без траты квоты. Фото уходит после EXIF-strip и ресайза, через `foreign_client` (KZ-прокси при заданном `egress_proxy_url`). Для wardrobe-флоу в промпт уходят имена своих полок человека.
- **Лимиты:** `vision_detect_max_per_day = 60` на человека (UTC-сутки, Valkey, `enforce_vision_detect_quota`; 429 `vision_detect_quota_exceeded`), таймаут `vision_detect_timeout_sec = 6` с. Любой сбой, оверсайз, битое фото, выключенный гардероб на wardrobe-флоу → пустые поля с кодом 200.
- **Учёт:** событие `vision_detect` + строка `feature_usage` (`vision_detect`) до вызова провайдера.
- Мобилка зовёт детект на каждый кадр партии и на одиночный кадр (`AddWardrobeSheet.tsx`), а также при загрузке вещи в ленту Даром (флоу `feed`).

### 8.6. Лимиты, квоты и пагинация (D-142)

**Потолков размера шкафа НЕТ** (D-142, 2026-09-08): прежние `wardrobe_max_own_items = 50` (D-66) и `wardrobe_max_items = 200` (D-106) сняты. Темп держат суточные квоты (Valkey, UTC-сутки, считаются только допущенные попытки; `core/ratelimit.py`, `_enforce_day_bucket`; у автоопределения своя `enforce_vision_detect_quota` по тому же образцу). Квоты шкафа, фигуры и цепочек — `Field(ge=1)`: нулём «выключить» нельзя; `vision_detect_max_per_day` — голый `int` без нижней границы.

| Квота | Параметр | Значение | Отказ |
| --- | --- | --- | --- |
| Свои кадры | `wardrobe_own_uploads_max_per_day` | 30 / сутки | 429 `wardrobe_upload_quota_exceeded` |
| Импорт из ленты | `wardrobe_feed_adds_max_per_day` | 20 / сутки, заряжается только на СОЗДАНИИ строки | 429 `wardrobe_feed_quota_exceeded` |
| Товары магазина, бесплатный путь (кадр уже пэкшот) | `wardrobe_shop_adds_max_per_day` | 20 / сутки | 429 `wardrobe_shop_quota_exceeded` |
| Товары магазина, платный путь (кадр на модели) | списывает бакет импорта из ленты (`wardrobe_feed_adds_max_per_day`) | — | 429 `wardrobe_shop_quota_exceeded` |
| Смена своего фото фигуры | `tryon_model_photo_max_per_day` | 10 / сутки | 429 `tryon_model_photo_quota_exceeded` |
| Автоопределение | `vision_detect_max_per_day` | 60 / сутки | 429 `vision_detect_quota_exceeded` |
| Цепочки примерки образа / отрисовки образа дня | `look_tryon_daily_cap` / `daily_look_renders_max_per_day` | 20 / 3 в сутки | см. §9 и §8.9 |

Итого платных пополнений в сутки: 30 своих + 20 из ленты (включая платные товары) = 50 — число owner-locked (комментарий `config.py`).

**Прочие лимиты:** полок — 8 (`wardrobe_max_custom_categories`, 422 `too_many_categories`); сохранённых образов — 20 (`wardrobe_max_looks`, 422 `wardrobe_looks_full`; образы дня не считаются); аксессуаров в образе — 6 (`wardrobe_max_accessories_per_look`, 422 `look_accessories_full`); ручной порядок — до 300 id за запрос (`ItemsOrderIn`); разбор — 300 отметок в час (`rl:wardrobe-review:{uid}`).

**Список шкафа** — `GET /wardrobe/items`:
- `?limit=N[&cursor=]` → страница по keyset-курсору (размер `min(limit, wardrobe_list_max_page_size = 200)`; `wardrobe_list_page_size = 60` в коде стоит фолбэком, но недостижим: без `limit` пагинации нет, а `limit ≥ 1`); мобилка просит по 60 (`WARDROBE_PAGE_SIZE`);
- без `limit` — весь шкаф, но не больше `wardrobe_list_hard_max = 200` строк (режим старых сборок);
- `?envelope=1` (D-106) → энвелоп `{items, total, own_total, own_live_total, shop_total, counts{by_group, by_category}, limits{max_custom_categories}, next_cursor}` с агрегатами по ВСЕМУ шкафу; без флага — голый массив (совместимость со старыми бандлами). `own_live_total` — свои без уже отданных;
- `GET /wardrobe/items/{id}` — одна вещь (D-142).

Порядок: непереставленные (`sort_order IS NULL`) первыми по новизне, затем ручной порядок. Сетка на мобилке — `ScrollView` с анимированным гридом, виртуализации нет ([wardrobe-core.md](docs/architecture/wardrobe-core.md), решение за владельцем).

### 8.7. Главный экран «Витрина», разбор и мост «не ношу → отдаю» (D-137, D-142)

**Экран** — `mobile/src/screens/wardrobe/WardrobeScreen.tsx`, пороги — `mobile/src/lib/wardrobeHome.ts`. Комод D-95 снят с экрана (код законсервирован). Сейчас это одна сетка всех вещей:

| Что | Порог / правило (`lib/wardrobeHome.ts`) |
| --- | --- |
| Материал вместо инвентаря (полоса избранного, приглашение добавить) | своих вещей ≤ `SEED_OWN_MAX = 2` |
| Чипы-фильтры (`WardrobeFilterChips`: Все · бакеты · полки `c<id>` · «Избранное» = импорт из ленты) | от `WARDROBE_CHIPS_FROM = 12` вещей |
| Поиск (раскрывается только тапом по лупе) | от `WARDROBE_SEARCH_FROM = 10` вещей |
| Тихая ссылка «Разобрать» | от `SORT_ENTRY_OWN_MIN = 10` своих вещей |
| Строка про нехватку категории для образа | от `DEFICIT_LINE_OWN_MIN = 3` своих вещей |
| Полоса образов (`TodayStrip.tsx`, на главном без шапки «Твои образы», `title={null}`) — образ дня + вход «Собрать образ»; ссылка «Все образы · N» — в заголовке экрана (`headerRight`) | полоса всегда, ссылка при N > 0; наполнение см. §8.9 |

Плитка (`WardrobeTile.tsx`, `tileMarker`): недоступная вещь гасится затемнением, слово состояния («Отдана», «Недоступна») — в шторке и озвучке; плашек поперёк плитки с 2026-09-23 нет. «Отдана» считается по `given_away_item_ids`: связанная вещь ленты `HANDED_OVER` и сделка `COMPLETED`, где этот человек — **отдающий**; полученная вещь не маркируется. Для чужих вещей наружу уходит огрублённый статус публикации (`PENDING / ACTIVE / RESERVED / HANDED_OVER / UNAVAILABLE`), для своих — полный (`_public_status`, `api/wardrobe.py`). Перетаскивание вещей работает только в виде «Все», без поиска и когда шкаф дочитан. Шторка вещи — `WardrobeItemSheet.tsx`: тумблер фона, группа/полка, название, удаление, «Собрать образ с этой вещью» (D-107), «Отдать даром» (для своих).

**Разбор** — роут `WardrobeSort` → `components/wardrobe/SortSession.tsx`. Колоду собирает сервер: `GET /wardrobe/review-deck?limit=` (1…50, дефолт 8 = `SORT_DECK_CAP`), только `OWN`, от самой давней по `id`, без вещей с живой публикацией и без уже отданных (`wardrobe_service.review_deck`). Вещь ждёт разбора, если решения нет или его срок истёк: «Оставляю себе» (`KEEP`) прячет на `wardrobe_review_keep_days = 7` дней, «Потом» (`LATER`) — на `wardrobe_review_later_hours = 12` ч; созревания нет (`wardrobe_review_min_age_days = 0`, D-142). Отметка — `POST /wardrobe/items/{id}/review {decision: keep|later|reset}` (`reset` = Undo), событие `wardrobe_reviewed {decision}`. Жесты как в ленте: вправо — «Оставляю себе», влево — «Отдаю даром» (порог 25 % ширины), плюс две кнопки под карточкой с теми же решениями; UI `later` не шлёт; третьего жеста и средней кнопки «вернуть» нет — отмена живёт в тосте (`reset`). «Отдаю» ничего не публикует: вещь ложится в локальную стопку сессии, в итоге — «Заполнить и отдать».

**Мост в ленту Даром** — черновик `WardrobeGive` → `UploadItemScreen` → `POST /items` (multipart) с `wardrobe_item_id` и `wardrobe_give_source` (`sort` | `sheet`) (`api/items.py`):
- без `photos` сервер сам копирует ОРИГИНАЛ вещи шкафа (не вырез) в `items/`; с досъёмкой кадр шкафа идёт первым, лишнее режется по `max_photos = 5`;
- дальше обычная публикация Даром (модерация, цена — §5–§7); те же гейты: имя в профиле, `trans_border_consent`, суточная квота загрузок;
- отказы: гардероб выключен → 422 `wardrobe_disabled`; чужая/несуществующая вещь → 404; вещь из ленты → 422 `wardrobe_item_not_own`; товар магазина → 422 `wardrobe_item_from_shop` (товара у человека физически нет); живая публикация уже есть → 409 `wardrobe_item_already_published`; оригинала нет в хранилище → 422 `wardrobe_photo_unavailable` (503 `storage_unavailable` при сбое хранилища);
- провенанс `published_item_id` пишется в той же транзакции; прошлая публикация в `REJECTED` закрывается как `WITHDRAWN` (`close_superseded_publication`, D-142), чтобы на один предмет не было двух живых карточек.

Триггера «не носила N дней» и журнала носки нет (§8.12).

### 8.8. Образы и композер

**Ручки** (`api/wardrobe.py`, `services/look_service.py`):
- `POST /wardrobe/looks {title?}` → новый пустой сохранённый образ (кап 20); `GET /wardrobe/looks` — лукбук (только сохранённые, новые сверху); `GET · PATCH {title} · DELETE /wardrobe/looks/{id}`;
- `PUT /wardrobe/looks/{id}/items {wardrobe_item_id, slot}` — положить вещь в слот (вещь уже в образе → переезжает; одиночный слот занят → вытесняется); `DELETE /wardrobe/looks/{id}/items/{wardrobe_item_id}`;
- `PUT /wardrobe/looks/{id}/layout {items:[{wardrobe_item_id, layout:{dx,dy,scale,deg,z?}}]}` (до 32 вещей) и `PUT /wardrobe/looks/{id}/mannequin {on}` — раскладка сцены и силуэт (D-119);
- `POST /wardrobe/looks/{id}/tryon` — примерка образа (§9.3).

**Правила состава** (D-98): единственное структурное правило — одна вещь на одиночный слот; платье уживается с верхом и низом. Слот проверяется по группе вещи (`wardrobe_service.GROUP_TO_SLOT`: `TOPS→TOP`, `OUTERWEAR→OUTERWEAR`, `BOTTOMS→BOTTOM`, `DRESSES→DRESS`, `FOOTWEAR→FOOTWEAR`; расхождение → 422 `look_slot_mismatch`). Все прочие группы (`BAGS`, `ACCESSORIES`, `SWIMWEAR`, `UNDERWEAR_HOME`, `KIDS`, `OTHER`, без группы) и клиент (`mobile/src/lib/wardrobe.ts::derivedSlot`), и автоподбор (`slot_for_group`) кладут в `ACCESSORY`; сервер слот для групп вне карты не проверяет. В цепочку примерки такие вещи не попадают. Слот `BAG` в перечислении есть, но ни клиент, ни автоподбор его не используют. Образ дня переделывать нельзя: переименование, смена состава и удаление → 400 `look_is_daily` (`_editable_look`); раскладка и манекен разрешены.

**Мобилка:** `LooksScreen.tsx` — лукбук; `LookComposerScreen.tsx` — сцена `LookStage` (детерминированный flat-lay, порядок слоёв как у примерки) + рулетки-слоты `SlotReel` + переключатель `Segmented`; не drag-canvas (решение D-66), ручная раскладка — поверх позы (D-119). Образ создаётся лениво при первом размещении; вход с префиллом вещи — `LookComposer {prefillItemId}` из шторки вещи (D-107). Пилюля «Примерить» открывает `LookTryOnSheet` (§9.3).

### 8.9. Образ дня (wardrobe-core §3.3, D-116…D-125)

**Что это.** Раз в сутки (дата UTC) сервер подбирает из шкафа ОДИН образ (`daily_look_service.SLATE_SIZE = 1`, owner 2026-08-26), пишет его строкой `looks` с `daily_on` и отрисовывает на фигуре платной цепочкой fashn. Весь день отдаётся тот же образ. Ручка — `GET /wardrobe/daily` (`ActiveUser`), ответ `DailySlateRead {date, reveal, hidden, tryon_quota_reached, rotation_exhausted, variety_short, looks[], missing_groups, weather}`; у каждой карточки `weather_badge`, `weather_note` (для старых сборок), `tryon_pending`, `comfort_band`.

**Подбор** (`outfit_service.generate`, чистый модуль):
- кандидаты — только носибельные вещи (`wardrobe_service.wearable_items`, D-142): без отданных и без зарезервированных под чужую сделку. Товары магазина (`SHOP_PRODUCT`) под этот фильтр не попадают, то есть по коду образ дня может включить некупленный товар из шкафа;
- автоподбор предлагает только группы `AUTO_SUGGEST_GROUPS = {TOPS, OUTERWEAR, BOTTOMS, DRESSES, FOOTWEAR, ACCESSORIES, BAGS}` — детское, бельё, купальники и «не распознано» система не предлагает;
- скелеты по предпочтению: `TOP+BOTTOM`, `DRESS`, `DRESS+TOP+BOTTOM` (D-98); обувь не обязательна; верхняя одежда добавляется, только если лучшая её вещь набирает ≥ `OUTERWEAR_INCLUDE = 50`; аксессуар — не больше `MAX_AUTO_ACCESSORIES = 1`;
- погода ОТСЕИВАЕТ: вещь с баллом < `WEATHER_GATE = 30` не попадает в кандидаты. Балл считается на вещь, с учётом утепления `warmth` (D-118) и атомика (B-77); вещь без `warmth` — по кривой группы. Если по погоде не собралось ничего — ослабленный проход без погоды, образ помечается `off_weather = true` и получает честную подпись и полосу уместности `comfort_band`;
- ротация: вещи, показанные за `LOOKBACK_DAYS = 14`, идут в конец мешка; СОСТАВ, уже показанный за 14 дней, не повторяется. Зерно тасовки — от юзера и даты.

**Пустой ответ — четыре причины, у каждой свой признак:** шкаф не набирает скелет (`missing_groups`, например `["BOTTOMS"]`); из шкафа выходит меньше `MIN_VARIETY = 2` разных образов (`variety_short`; считается без погоды и ротации); свежие составы кончились (`rotation_exhausted`, решение замораживается на сутки в `users.daily_look_exhausted_on`, B-81); погода срезала всё (ни одного признака). Слейт считается под advisory-локом (`_LOCK_CLASS = 0x33`), чтобы два одновременных открытия не собрали два образа. Строки старше 14 дней удаляются вместе с кадрами (`_prune`).

**Погода** (`services/weather.py`, `weather_score.py`, D-116):
- провайдер `weather_provider = "stub" | "openweather"` (дефолт `stub`, без ключа — стаб; стаб отдаёт `weather_stub_temp_c = 14.0`). OpenWeather One Call по координатам ЦЕНТРА города пользователя (`geo.CITY_CENTERS`), не по его точке; версия `weather_onecall_version = "3.0"` (4.0 — через `/4.0/onecall/current` + `/timeline/1h`); `units=metric`, `lang=ru`; таймаут `weather_timeout_sec = 6` с; кэш на город `weather_cache_ttl_sec = 3600` с (`weather:city:{city}` в Valkey); через KZ-прокси только при `weather_via_proxy = True` (дефолт `False`, по разбору аварии 2026-08-27). Провайдер лёг → протухший снимок `stale:weather:city:{city}` (живёт 24 × TTL), без него — как и без города — подбор без погоды, а не ошибка. Прод-значение провайдера в репозитории не записано (комментарий `config.py` утверждает `openweather`);
- окно — 8 часов вперёд по ощущаемой температуре (`_WINDOW_HOURS = 8`); опорная `t_ref = 0.5·сейчас + 0.3·минимум окна + 0.2·максимум окна` (`conditions_from`); таблица — 8 опорных температур `(−15, −5, 5, 10, 16, 21, 27, 35)` и кривая на каждую из 11 групп (`_CURVES`), плюс поправки на дождь (≥ 0,2 мм/ч), ливень (≥ 2 мм/ч), ветер (≥ 8 м/с), снег, гололёд и премия за слои;
- бадж под кадром пересчитывается на КАЖДОМ открытии по свежей погоде (`outfit_service.weather_badge`, порог комфорта `COMFORT_GATE = 62`): «в этом норм» / «будет прохладно» / «будет жарко» / «промокнешь» (осадки без верхнего слоя); сумки и аксессуары в вердикте не участвуют. То, что увидел человек, один раз пишется снимком в `looks.shown_as` (D-134) и читается CRM «Образы дня» (`GET /admin/analytics/daily-looks`).

**Отрисовка на фигуре** (`api/wardrobe._enqueue_renders` → ARQ `run_daily_look_render`, основная очередь):
- фигура — `users.tryon_model_key`: одна из пяти готовых `xs, s, m, l, xl` (`model_presets.PRESETS`, публичный бакет `models/*.jpg`) или своё фото (приватный `tryon-model/…`). Не выбрано — рисуем на `m` (`tryon_model.DEFAULT_PRESET_ID`). Выбор: `GET /wardrobe/model` (каталог фигур + гид «как сфотографироваться», `guide/model-photo-{good,bad}.jpg`), `PUT /wardrobe/model {preset_id}`, `POST /wardrobe/model/photo` (своё фото, EXIF-strip, квота 10/сутки); при уходе со своего фото прежнее удаляется. Смена фигуры сегодняшний кадр НЕ перерисовывает (D-123);
- режим fashn: на стоковой фигуре `tryon_generation_mode_preset = "fast"` (1 кредит на шаг), на своём фото `tryon_generation_mode = "balanced"` (2 кредита);
- согласие (D-122): на стоке рендер идёт без `trans_border_consent`, на своём фото — только с ним (`tryon_model.foreign_render_allowed`; воркер перечитывает согласие перед каждым шагом). Фото самих вещей уходят провайдеру в обоих случаях — это решение владельца от 2026-08-26, зафиксированное в коде;
- план — тот же `look_tryon.build_plan`, что у ручной примерки; хвост режется до `wardrobe_tryon_chain_max_garments = 4` шагов; маркер «уже поставлено» `look:daily_render:{look_id}` на 1800 с; дневной кап `daily_look_renders_max_per_day = 3` цепочки на человека (при упоре — `tryon_quota_reached = true`, кадра нет до смены суток UTC); цепочки одного человека идут по очереди (лок `look_tryon:slate:{uid}` на 900 с, повтор через 20 с, до 24 попыток);
- без списания кредитов пользователя (`charge = ""`), фигура после прогона не удаляется; расход пишется в `feature_usage` как `daily_look`;
- выключатель `daily_look_render_enabled` (`DAILY_LOOK_RENDER_ENABLED`, дефолт `True`, заведён по слову владельца 2026-09-12): выключен → слейт отдаётся, карточка показывает раскладку вещей вместо кадра. Прод-значение в репозитории не записано.

**Действия с образом дня:** `POST /wardrobe/looks/{id}/save` — копия в «Мои образы» (D-119/D-120; идемпотентно по `src_look_id`, кадр копируется под новым ключом, кап 20); `POST /wardrobe/looks/{id}/hide` и `/unhide` — убрать из ленты (D-121; строка остаётся памятью ротации, взамен ничего не рисуется); ручная примерка своим фото — `POST /wardrobe/looks/{id}/tryon` (§9.3).

**Поверхности в мобилке:**
- лента «Твои образы» (`TodayStrip.tsx`) на «Витрине» и просмотр `LookViewer.tsx`; активного шаффла и закрепления слота нет;
- полноэкранный экран «Собрали образ на сегодня» (`DailyLookHost.tsx`, D-120): не чаще раза в сутки, только когда кадр уже готов (`reveal`); показ отмечает клиент `POST /wardrobe/daily/revealed` (пишет `users.daily_look_revealed_on` и строки `feature_usage` `daily_look_revealed`);
- анонс фичи пустому шкафу (`DailyLookPromoHost.tsx`, D-125): признак `daily_look_promo_due` в `GET /users/me`; условия (`daily_look_service.promo_due`) — гардероб включён, анонс ещё не показывали, образа дня ещё не видели, аккаунт старше `PROMO_MIN_ACCOUNT_AGE = 1` сутки, в шкафу ни одной вещи. Один раз за жизнь: `POST /users/me/daily-look-promo-seen` в момент показа;
- выбор фигуры — `ModelPickerScreen.tsx` / `ModelPicker.tsx`, гид по своему фото — `ModelPhotoSheet.tsx`, `ModelPhotoGuide.tsx`.

### 8.10. Хранение и удаление (ПД)

- Префиксы хранилища: `wardrobe/` (снимки и вырезы вещей, приватный: в кадре своей вещи бывает квартира), `tryon-model/` (своё фото фигуры, приватный), `models/` и `guide/` (сток, публичный), `tryon/` (кадры примерки, приватный), `tryon-src/` (одноразовое фото тела, приватный). Выдача приватных — presigned URL на каждом чтении; `models/` и `guide/` — прямой публичной ссылкой (`storage._PUBLIC_PREFIXES`).
- `DELETE /wardrobe/items/{id}` удаляет строку и оба ключа (оригинал и вырез); слоты образов освобождает `CASCADE`. `DELETE /wardrobe/looks/{id}` удаляет кадр примерки образа после коммита.
- Удаление аккаунта (`account_service.delete_account`, мягкое): сразу удаляются все строки шкафа и их файлы, кадры примерок образов (`looks.tryon_result_key`) и одиночных примерок (`tryon_results`), своё фото фигуры (сток не трогается); КОПИИ его вещей в чужих шкафах (`FEED_ITEM`) тоже удаляются, кроме вещей, которые он отдал по сделке `COMPLETED` (фильтр по вещи, а не по шкафу: копии такой вещи остаются во всех чужих шкафах, не только у получателя).
- Ретеншн (`workers/retention.py`, ежедневно в 03:00 UTC): `purge_deleted_user_wardrobes`; сироты `tryon-src/` старше `tryon_src_orphan_hours = 24` ч; сироты `tryon-model/` и `tryon/` (без ссылающейся строки) — с защитной отсрочкой `tryon_orphan_grace_hours = 24` ч.

### 8.11. Справочник ручек гардероба

Все под префиксом `/wardrobe`, все за `WARDROBE_ENABLED` (выключен → 404). `ActiveUser` (временно забаненному закрыто) — там, где запускается платная или тяжёлая работа; остальное `CurrentUser`.

| Метод | Путь | Auth | Назначение |
| --- | --- | --- | --- |
| POST | `/items` | Active | своя вещь (§8.3) |
| POST | `/items/from-feed` | Active | вещь из ленты Даром, идемпотентно |
| GET | `/items` | Current | список: пагинация `limit`/`cursor`, энвелоп `envelope=1` (§8.6) |
| GET | `/items/{id}` | Current | одна вещь |
| PATCH | `/items/{id}/display-mode` · `/group` · `/custom-category` · `/title` | Current | фон, группа (снимает полку), полка, название |
| POST | `/items/{id}/review` | Current | отметка разбора `keep` / `later` / `reset` |
| GET | `/review-deck` | Current | колода разбора (1…50, дефолт 8) |
| POST | `/items/{id}/retry-bg-removal` | Active | повтор вырезки |
| DELETE | `/items/{id}` | Current | удалить вещь |
| GET · POST · PATCH · DELETE | `/categories[/{id}]` | Current | полки (кап 8, 422 `too_many_categories`; POST с тем же именем идемпотентен, PATCH в занятое имя — 409 `duplicate_category`; DELETE удаляет и вещи полки) |
| PUT | `/items-order` | Current | ручной порядок (до 300 id) |
| GET · PUT | `/drawer-order`, `/drawer-colors` | Current | настройки законсервированного комода |
| GET | `/model` | Current | фигуры + выбранная + гид |
| PUT | `/model` | Active | выбрать стоковую фигуру (422 `model_preset_unknown`) |
| POST | `/model/photo` | Active | своё фото фигуры |
| GET | `/daily` | Active | образ дня (+ постановка отрисовки) |
| POST | `/daily/revealed` | Current | отметка полноэкранного показа |
| POST · GET | `/looks` | Current | создать / лукбук |
| GET · PATCH · DELETE | `/looks/{id}` | Current | образ |
| POST | `/looks/{id}/hide` · `/unhide` | Current | только образ дня (иначе 400 `not_daily`) |
| POST | `/looks/{id}/save` | Current | копия образа дня в «Мои образы» (иначе 422 `look_not_daily`) |
| PUT | `/looks/{id}/items` | Current | вещь в слот |
| DELETE | `/looks/{id}/items/{wardrobe_item_id}` | Current | убрать вещь из образа |
| PUT | `/looks/{id}/layout` · `/mannequin` | Current | раскладка, силуэт |
| POST | `/looks/{id}/tryon` | Active | примерка образа, 202 (§9.3) |

Вне `/wardrobe`: `POST/DELETE /shop/products/{id}/wardrobe` (товар), `POST /items` с `wardrobe_item_id` (мост), `POST /vision/detect` (детект), `POST /users/me/daily-look-promo-seen` (анонс D-125).

### 8.12. Явное закрытие частых галлюцинаций (гардероб)

- **Потолка «50 своих вещей» или «200 вещей» в шкафу нет** (D-142). Есть суточные квоты по источникам: 30 своих / 20 из ленты / 20 товаров (платные товары делят бакет ленты). Число «200» живо только в пагинации ответа: предел списка БЕЗ `limit` (`wardrobe_list_hard_max`) и потолок страницы (`wardrobe_list_max_page_size`).
- **`rembg` не используется** (его зависимости не ставятся на Python 3.12), `isnet-general-use` в образе нет. Вырезка — onnxruntime + `u2netp.onnx`; переключатель `stub | onnx`, а не `disabled | rembg`.
- **«0 ₽ и ноль трансграничной передачи» у вырезки верно только без пэкшота.** С пэкшотом (на проде включён с 2026-09-07) оригинал кадра уходит в fashn, ≈ 1 кредит за вещь, первые две попытки на вещь.
- **Вырезка и примерка — разные очереди.** Вырезка в `arq:queue:media`, цепочки примерки и образа дня — в основной очереди.
- **Погода не сортирует список шкафа.** В коде погода работает только в образе дня (отсев кандидатов, бадж); сортировки `GET /wardrobe/items` по погоде нет, ни на бэке, ни на мобилке (grep по `weather` в `api/wardrobe.py`, `wardrobe_service.py`, `lib/wardrobeHome.ts`). D-116 и wardrobe-core описывают сортировку шкафа как решение.
- **Образ дня не три карточки, а одна** (`SLATE_SIZE = 1`); фигур пять (XS–XL), не шесть; активного шаффла, закрепления слота, журнала носки, «не носила N дней», календаря образов, каталога базовых вещей, приёма скриншотов через share-sheet — нет.
- **Мост «не ношу → отдаю» не имеет триггера носки**: это разбор свайпом и ручная публикация через `POST /items`. Отдать можно только `OWN`: вещь из ленты и товар магазина — 422.
- **Образы дня не входят в кап 20 образов** и не видны в лукбуке; удалить или переделать образ дня нельзя (400 `look_is_daily`), только скрыть или сохранить копией.
- **Сумка в клиенте и в автоподборе идёт не в слот `BAG`, а в `ACCESSORY`**, как и аксессуары и купальники; купальник в образе в примерку не попадает (хотя одиночная примерка купальника из ленты разрешена, §9.2).
- **Смена фигуры не перерисовывает сегодняшний образ** (D-123) и не обязательна до первого образа — по умолчанию фигура `m`.

## 9. Примерка и платные функции

> Источники: `backend/app/api/tryon.py`, `backend/app/services/tryon.py`, `api/wardrobe.py` (`start_look_tryon`), `services/look_tryon.py`, `workers/look_tryon.py`, `api/billing.py`, `services/billing_service.py`, `workers/billing_reconcile.py`, `services/tg_bot_service.py`, модели `models/tryon_credit.py`, `payment.py`, `tryon_result.py`, `telegram_link.py`; квоты — `core/ratelimit.py`; все числа — `core/config.py`. Мобилка — `mobile/src/components/feed/TryOnSheet.tsx`, `components/wardrobe/LookTryOnSheet.tsx`, `mobile/src/lib/payments/`. Лендинг — `frontend-landing/src/lib/billing.ts`, `pages/PayPage.vue`. Спека: [payments.md](docs/architecture/payments.md), [telegram-bot.md](docs/architecture/telegram-bot.md) (сверены с кодом 2026-09-29).
>
> Платных для пользователя функций две, обе — вызовы fashn.ai: **примерка одной вещи из ленты Даром** (кошелёк `TRYON`) и **примерка образа из гардероба** (кошелёк `LOOK`). Касса ЮKassa продаёт только пакеты этих примерок. Ещё два расхода fashn несёт сервис, у пользователя ничего не списывается: **отрисовка образа дня на фигуре** (§8.9) и **пэкшот** при вырезке фона (§8.4). Баллы Даром в этом контуре не участвуют никак. Решения: B-13/D-37 (примерка), D-46 (одно согласие), D-55 (касса, кошельки, бот), D-57 (запрет для детского; пожизненный бесплатный лимит 10 заменён грантом D-55), D-66 (wardrobe.md §4.1, примерка образа цепочкой), D-75 (оферта v1.1), D-76 (аудит кассы), D-122 (согласие по фигуре), D-129 (пуши), D-160 (CRM «Платные функции»).

### 9.1. Провайдер fashn.ai

`TryOnProvider` с двумя реализациями (`services/tryon.py`): `StubTryOnProvider` (возвращает кадр вещи, без внешнего вызова и трат) и `FashnTryOnProvider` (`POST {endpoint}/v1/run` → поллинг `GET /v1/status/{id}` до `completed` → скачивание `output[0]`). Выбор — `make_tryon_provider`: `tryon_provider = "fashn"` и заданы ключ и endpoint → fashn; иначе стаб (без 500 на кривом конфиге).

| Настройка | Дефолт | Что значит |
| --- | --- | --- |
| `tryon_provider` | `"disabled"` | kill-switch: `disabled` (стаб) или `fashn`. На альфе включён `fashn` (D-37, 2026-06-28) |
| `tryon_endpoint` | `"https://api.fashn.ai"` | базовый URL (или KZ pass-through) |
| `tryon_api_key` | `""` | секрет, только env |
| `tryon_model_id` | `"tryon-max"` | откат — `tryon-v1.6` (вторая схема тела запроса поддерживается) |
| `tryon_generation_mode` | `"balanced"` | режим для примерки на своём фото (одиночной и образа); `fast` / `balanced` / `quality` |
| `tryon_generation_mode_preset` | `"fast"` | режим для отрисовки образа дня на стоковой фигуре |
| `tryon_resolution` | `"1k"` | `1k` / `2k` / `4k` |
| `tryon_timeout_sec` | `60` | бюджет поллинга по настенным часам (каждый poll ≤ 10 с); сабмит `POST /v1/run` ограничен отдельно тем же числом как таймаутом httpx-клиента |
| `tryon_poll_interval_sec` | `1.5` | шаг поллинга |
| `tryon_no_train` | `True` | заголовок `X-Fashn-No-Train: true` |

- **Тело запроса.** `tryon-max*`: `model_image`, `product_image`, `generation_mode`, `resolution`, `num_images: 1` (категорию модель определяет сама). Иначе (v1.x): `model_image`, `garment_image`, `category`. Картинки уходят data-URL байтами, включая стоковую фигуру.
- **Стоимость** (комментарии `config.py` и `_run_body`): `tryon-max` fast/1k = 1 кредит, balanced = 2, quality = 3. При дефолтах: одиночная примерка ≈ 2 кредита (≈ 12 ₽), шаг цепочки образа ≈ 2 кредита, самый длинный образ (4 шага) ≈ 8 кредитов (≈ 48 ₽), шаг образа дня на стоке ≈ 1 кредит. Курс для CRM — `cost_fashn_credit_usd = 0.075` (D-136). Алерт `/health/deep` по остатку — `health_fashn_min_credits = 100` (`services/ops_service.py`).
- **Отказы провайдера** → `TryOnError` = 502 `tryon_failed` («Не получилось примерить. Попробуй ещё раз.»; при исчерпании бюджета — «Примерка заняла слишком долго…»): HTTP-ошибка сабмита, нет `id`, статус `failed`/`canceled`, пустой `output`, таймаут, сбой скачивания.
- **SSRF-гард** `_assert_safe_output_url`: результат только по HTTPS; IP-литералы и (на прямом пути) DNS-имена в private/loopback/link-local/reserved/multicast отклоняются; `follow_redirects=False`. С KZ-прокси DNS резолвит прокси, локальная проверка имён не делается.
- **Прод-гарды** (`config.py`): при `tryon_provider != "disabled"` старт падает без ключа/endpoint или с `tryon_no_train = false`.

### 9.2. Примерка вещи из ленты Даром — `POST /tryon`

Multipart: `item_id` (форма) + `file` (фото в полный рост). `ActiveUser`. Синхронно: запрос ждёт провайдера. Порядок гейтов (`api/tryon.py`):

1. `trans_border_consent` нет → 403 `trans_border_consent_required` («Чтобы примерить вещь, включи согласие на обработку фото за рубежом.»). Отдельного согласия на примерку нет (D-46); поле `users.tryon_consent` и ручка `POST /users/me/tryon-consent` живы, но гейтом не являются.
2. Баланс `TRYON` ≤ 0 → нудж бота (§9.7), событие `tryon_no_credits {tg_linked}`, 402 `tryon_no_credits` («Примерки закончились.»).
3. Вещь не `ACTIVE` или без фото → 404 `item_unavailable`.
4. Группа категории вещи не в `TRYON_FIT_GROUPS = {TOPS, BOTTOMS, DRESSES, OUTERWEAR, SWIMWEAR}` → 422 `tryon_not_available`. Не примеряются `KIDS` (запрет владельца, D-57), `FOOTWEAR`, `BAGS`, `ACCESSORIES`, `UNDERWEAR_HOME`. Мобильное зеркало — `FIT_GROUPS` в `mobile/src/lib/tryon.ts`. Категория fashn (только для v1.x): `TOPS→tops`, `BOTTOMS→bottoms`, `DRESSES→one-pieces`, `OUTERWEAR→tops`, остальное `auto`.
5. Фото > 8 МБ → 422 `photo_too_large`.
6. Фото тела: EXIF/GPS-strip и ресайз до 1200 на РФ-стороне → сначала в РФ-хранилище под `tryon-src/` (ст. 18 ч. 5) → событие `tryon_started` (коммит до платного вызова).
7. Дневной анти-абьюз потолок `tryon_daily_cap = 30` вызовов в сутки UTC (Valkey `tryon:day:{uid}:{YYYYMMDD}`) → 429 `tryon_quota_exceeded` («Слишком много примерок за день.»), фото тела сразу удаляется.
8. `SPEND −1` из `TRYON` в быстрой транзакции ДО вызова провайдера (гонка при балансе 1 → вторая получает 402).
9. Вызов fashn с кадром вещи `moderation_meta.best_tryon_photo_index` (иначе первое фото); фото тела удаляется в `finally` сразу после ответа (delete-after-fetch).
10. Результат → приватный `tryon/`, строка `tryon_results` (`user_id`, `item_id` SET NULL, `result_key`) и строка журнала расхода `feature_usage` (`tryon_feed`); события `tryon_succeeded {duration_sec}`, `tryon_spend {balance_after}`.
11. Любое исключение после списания (включая `CancelledError`) → `SPEND_REVERT +1`, возврат слота дневного потолка, событие `tryon_failed {error_code}`.

Ответ `TryOnOut {result_id, result_url, remaining_today}`. `remaining_today` — это баланс кошелька `TRYON` ПОСЛЕ списания (wire-имя историческое, не суточный счётчик). `GET /tryon/results?limit=` (1…50, дефолт 20) — свои сохранённые результаты свежими presigned-ссылками (аудит D-76 п. 2.4); мобилка этот список по коду не запрашивает.

### 9.3. Примерка образа — `POST /wardrobe/looks/{id}/tryon`

Multipart `file` (фото тела). `ActiveUser`, за `WARDROBE_ENABLED`. Асинхронно: ответ 202, результат по WebSocket. Работает и для сохранённого образа, и для образа дня. Порядок гейтов (`api/wardrobe.start_look_tryon`):

1. нет `trans_border_consent` → 403 `trans_border_consent_required`;
2. промо не активно, бесплатный лук израсходован (`users.wardrobe_tryon_used ≥ wardrobe_tryon_free_looks`) И баланс `LOOK` ≤ 0 → нудж бота по кошельку `LOOK`, событие `look_tryon_no_credits {tg_linked}`, 402 `look_no_credits` («Примерки образов закончились.»);
3. дневной потолок цепочек `look_tryon_daily_cap = 20` (держится и при промо) → 429 `look_tryon_quota_exceeded`;
4. in-flight-лок «одна цепочка на человека» (Valkey `look_tryon:inflight:{uid}`, TTL 15 мин, снимает воркер) → 429 `look_tryon_in_progress`;
5. план (`look_tryon.build_plan`): пусто или только обувь → 422 `look_tryon_nothing_wearable`; больше `wardrobe_tryon_chain_max_garments = 4` шагов → 422 `look_tryon_too_many`;
6. фото > 8 МБ → 422; фото тела → EXIF-strip, ресайз, `tryon-src/`;
7. **списание** (единица — ОБРАЗ, а не вызов): промо → ничего; иначе атомарный условный `UPDATE users SET wardrobe_tryon_used = +1 WHERE < wardrobe_tryon_free_looks` (бесплатный лук); не прошёл → `SPEND −1` из кошелька `LOOK` (пусто → 402 `look_no_credits`); флаг `looks.tryon_charge_refunded` сбрасывается; событие `look_tryon_started {steps_total, promo, paid}`;
8. постановка в ARQ (`run_look_tryon`, основная очередь); сбой постановки → возврат списания, удаление фото тела, снятие лока, 503 `look_tryon_enqueue_failed`.

Ответ `LookTryOnAccepted {steps, total, promo, free_looks_left}` (`free_looks_left` — бесплатных до этого запуска).

**Цепочка** (`workers/look_tryon.py`):
- порядок шагов «от тела наружу»: `BOTTOM → TOP → DRESS → OUTERWEAR → FOOTWEAR` (`look_tryon._CHAIN_ORDER`); сумки и аксессуары в цепочку не идут, обувь идёт последним шагом; кадр вещи — вырез, если есть (`display_key`); категория fashn по слоту: `BOTTOM→bottoms`, `TOP→tops`, `DRESS→one-pieces`, `OUTERWEAR→tops`, `FOOTWEAR→auto`;
- `model_image` шага N+1 = результат шага N, только в памяти, промежуточные кадры в хранилище не пишутся; режим — `tryon_generation_mode` (balanced);
- перед КАЖДЫМ шагом согласие перечитывается из БД; снято на своём фото → цепочка бросается молча (без события), списание возвращается;
- WS перед каждым шагом `look:tryon_step {look_id, step, total, slot}`; в финале `look:tryon_done` / `look:tryon_partial {look_id, result_url, steps_done, total, failed_slot, remaining}` или `look:tryon_failed {look_id, slot}`; те же три события уходят пушем (`push_copy.py`: «Образ собрался», «Собралось не всё», «Примерка не вышла»). Развилки по источнику перед пушем в коде нет, то есть на пути отрисовки образа дня они тоже отправляются;
- **списание остаётся только за полный успех**: частичный результат (последний удачный кадр сохраняется), провал первого шага, отзыв согласия и падение задачи — бесплатно; возврат идемпотентен (квота — через флаг `tryon_charge_refunded`, кредит — через ключ журнала);
- результат персистится в `looks.tryon_result_key` + `tryon_failed_slot` + `rendered_on_preset` (обновление с условием `user_id`) и отдаётся presigned-ссылкой на каждом чтении образа; переживает рестарт приложения и обрыв WS;
- фото тела удаляется в `finally`; расход пишется в `feature_usage` (`tryon_look`, число реальных вызовов провайдера).

**Промо** (`look_tryon.promo_active`): `wardrobe_tryon_promo_enabled = False`, `wardrobe_tryon_promo_days = 7`, `wardrobe_tryon_promo_new_after = ""` (ISO-дата): бесплатно N дней только тем, кто зарегистрировался после порога; счётчик и кошелёк не трогаются, дневной потолок и in-flight-лок остаются. По DECISIONS (D-107, 2026-08-19) промо остаётся выключенным.

**Мобилка** — `components/wardrobe/LookTryOnSheet.tsx` в `LookComposerScreen` (пилюля «Примерить»; перед примеркой композер тихо сохраняет образ, план строит сервер по серверному образу). Шторка сама себе подтверждение стоимости: «Спишется 1 примерка образа — только если образ соберётся целиком. Первая — бесплатная.» Прогресс по WS поверх фото, потолок ожидания результата 5 мин (`RESULT_TIMEOUT_MS`), пинч-зум, повтор тем же фото. Строка «Осталось примерок образа: N» показывает `remaining` из WS-события — это остаток БЕСПЛАТНЫХ примерок образа (`wardrobe_tryon_free_looks − wardrobe_tryon_used`), а не баланс кошелька `LOOK`.

### 9.4. Кредиты: журнал `tryon_credits` и два кошелька

**Инвариант — зеркало баллов (§5), но в отдельном контуре.** Баланс не хранится полем: `balance(user, wallet) = Σ TryonCredit.amount` по кошельку. Журнал append-only (`models/tryon_credit.py`): `user_id`, `wallet` (`CreditWallet`: `TRYON` / `LOOK`), `type`, `amount` (целое со знаком), `related_payment_id` (у покупки и клавбека), `idempotency_key` (UNIQUE). Каждая мутация — одна транзакция: `pg_advisory_xact_lock(0x55D, user_id)` (своё двухаргументное пространство, с локом баллов не пересекается; один лок на оба кошелька) → пересчёт под локом → отказ при уходе в минус (402) → вставка `ON CONFLICT (idempotency_key) DO NOTHING` (`services/billing_service.py`).

| Тип (`TryonCreditType`) | Знак | Ключ идемпотентности | Когда |
| --- | --- | --- | --- |
| `WELCOME_GRANT` | + | `welcome:{uid}` | лениво, при первом обращении к балансу `TRYON`; `tryon_welcome_credits = 3` |
| `BOT_BONUS` | + | `botbonus:{uid}` | подключение Telegram-бота; `tryon_bot_bonus_credits = 2` |
| `PURCHASE` | + | `purchase:{payment_id}` | зачисление оплаченного пакета |
| `SPEND` | −1 | `spend:{uuid}` | до вызова провайдера |
| `SPEND_REVERT` | +1 | `spend:{uuid}:revert` | провал после списания |
| `REFUND_CLAWBACK` | − (или 0 — отметка «возврат обработан») | `refund:{refund_id}` | возврат денег в ЮKassa |
| `ADMIN_ADJUST` | ± | `adjust:{ticket}:{uid}:{wallet}` | ручная коррекция из CRM |

**Кошельки независимы**, конвертации нет (владелец 2026-07-29): `TRYON` — одиночные примерки из ленты (1 кредит = 1 вызов); `LOOK` — примерки образа (1 кредит = 1 образ, внутри до 4 вызовов; докстринг `CreditWallet` ещё говорит «до 3» — устарел). Кошелёк продукта — по префиксу ключа (`tryon_*` / `look_*`, `billing_service.wallet_of`).

**Бесплатное:**
- `TRYON`: приветственный грант 3 (было 10 до 2026-07-30; идемпотентен навсегда, у кого уже было 10 — остаётся; литерал 10 в бэкфилл-миграции `b3d5f7a9c1e2` исторический) + бонус за бот 2, один раз на человека И один раз на Telegram-чат (таблица `tg_bonus_chats`). Бонус выдаётся при первой осознанной привязке (`/start link_<token>`) или позже при включении согласия, если чат привязался сам входом через бота (`grant_bonus_on_consent`);
- `LOOK`: гранта в журнале нет. Бесплатная примерка образа — счётчик `users.wardrobe_tryon_used` против `wardrobe_tryon_free_looks = 1` (вне журнала);
- заработать примерки механиками (выкладка, сделки, рефералы, промокоды) нельзя: других начислений кроме перечисленных типов в коде нет.

**Суточные анти-абьюз потолки поверх кредитов** (Valkey, UTC-сутки): `tryon_daily_cap = 30` одиночных примерок; `look_tryon_daily_cap = 20` цепочек образа; `daily_look_renders_max_per_day = 3` отрисовок образа дня. Бесплатного режима «N в день» нет (снят D-55).

**Ручная коррекция:** `POST /admin/billing/adjust {user_id, amount (−1000…1000), ticket (3…64 символа), wallet}` — только супер-админ (`SuperAdminUser`, D-139), идемпотентна по номеру обращения, пишет аудит `BILLING_ADJUST` с балансом до/после (`api/admin.py`, D-113).

**Возвратная очередь лотов** (`allocate_lots`): бесплатные лоты тратятся первыми, покупки — FIFO, журнал проигрывается по `id`; нужна для расчёта возврата (§9.5).

### 9.5. Касса ЮKassa (D-55, D-76)

**Флаг.** `billing_enabled` (`BILLING_ENABLED`) — дефолт `False`. Касса считается включённой только при `billing_enabled` И заданных `yookassa_shop_id` + `yookassa_secret_key` (`/billing/config.enabled`, `/billing/products.enabled`); иначе создание платежа — 503 `billing_disabled`. Баланс и списание работают всегда. **На проде касса включена:** DECISIONS D-107 фиксирует, что `GET /billing/products` отдаёт `enabled: true` и живые пакеты (проверено 2026-08-19). Прод-гарды при включённой кассе: ключи ЮKassa, `BILLING_WEBHOOK_PATH_SECRET` ≥ 16 символов, `BILLING_RETURN_URL` на https, положительные цены и размеры.

**Каталог** — `billing_products` в `config.py` (не таблица; цена и размер снимаются в `Payment`; совпадение с офертой и отсутствие хардкода на лендинге проверяет `scripts/check_prices.py`):

| `product_key` | Кошелёк | Единиц | Цена, ₽ |
| --- | --- | --- | --- |
| `tryon_1` | TRYON | 1 | 49 |
| `tryon_10` | TRYON | 10 | 249 |
| `tryon_30` | TRYON | 30 | 599 |
| `tryon_50` | TRYON | 50 | 890 |
| `look_1` | LOOK | 1 | 99 |
| `look_5` | LOOK | 5 | 399 |
| `look_15` | LOOK | 15 | 990 |

**Ручки** (`api/billing.py`):

| Метод | Путь | Auth | Что |
| --- | --- | --- | --- |
| GET | `/billing/products` | нет | публичная витрина: `{enabled, products[{key, credits, price_rub, wallet}], free_tryon_credits, free_look_credits}` — для `/pricing` лендинга |
| GET | `/billing/config` | Current | `{enabled, products, balance, look_balance}` (`balance` = `TRYON`) |
| GET | `/billing/balance` | Current | `{balance, look_balance}` |
| POST | `/billing/payments {product_key, channel}` | Active | создать платёж; `channel` ∈ `app` / `landing` / `bot`; 10 в час на человека (`rl:billing:{uid}`) → `{payment_id, confirmation_url}` |
| POST | `/billing/nudge {wallet}` | Current | зеро-экран показан → разбудить бота (§9.7); 204 независимо от исхода нуджа; сверх 20 в час — 429 (`rl:nudge:{uid}`) |
| POST | `/billing/webhook/{path_secret}` | нет | вебхук ЮКассы; неверный секрет → 404 |

**Платёж** (`models/payment.py`): `id` = uuid4 = `Idempotence-Key` в ЮKassa; снимок `amount_rub` и `credits`; `status` `PENDING → SUCCEEDED | CANCELED`, `SUCCEEDED → REFUNDED` (только при полном возврате), `PENDING → REFUNDED` (возврат по ещё не зачисленному платежу или ЮKassa сообщает `refunded_amount`; докстринг `PaymentStatus` этой ветки не упоминает); `channel`; `yookassa_id` (UNIQUE); `confirmation_url`; накопительные `refunded_kop` (копейки) и `refunded_credits`.

**Создание** (`create_payment`): живой `PENDING` того же человека и продукта моложе `billing_pending_reuse_min = 15` мин с готовой ссылкой возвращается повторно (анти-дабл-сабмит); иначе `POST {yookassa_api_url}/payments` (`https://api.yookassa.ru/v3`) с `capture: true`, `confirmation.type = redirect`, `return_url = billing_return_url` (`https://swapswap.ru/pay/success`), `description` «Пакет виртуальных примерок SWAP: N шт.», `metadata.payment_id`. Объект `receipt` передаётся только при `yookassa_send_receipt = True` (дефолт `False`: режим владельца — НПД, ККТ не нужна, чек в «Мой налог»). HTTP к ЮKassa — вне транзакции БД.

**Вебхук** (`process_webhook`): id объекта из тела сверяется с `[A-Za-z0-9-]{1,64}` (защита от обхода пути); `refund.*` → обработка возврата, чужие события → 200 без похода в API; платёж ПЕРЕЧИТЫВАЕТСЯ из API ЮKassa (телу не верим), сверяются валюта `RUB` и целая сумма со снимком (расхождение → 503, ЮKassa повторит); ЮKassa сообщает о возврате по платежу → зачисления нет, `REFUNDED`. Успех → `SUCCEEDED` + `PURCHASE` в одной транзакции; повтор — no-op. После зачисления: WS `billing:credited {credits, balance, wallet}` + сообщение бота «Оплата прошла ✅» с кнопкой «Открыть SWAP», а без бота (не включён, не привязан, нет согласия) — пуш «Оплата прошла» (D-129). Незавершённые ветки отвечают 503 (`WebhookRetry`), чтобы ЮKassa ретраила.

**Сверка** — крон `reconcile_payments` каждые 5 минут (минуты 2, 7, 12…; `workers/worker.py`), только при включённой кассе: платежи в `PENDING` старше 120 с и моложе 3 суток (до 50 за проход) дозачисляются тем же путём, что вебхук; возвраты за последние 3 суток, по которым не было `refund:{id}` в журнале, обрабатываются. `/health/deep` показывает число `PENDING` старше 30 мин (`stale_pending_count`).

**Возвраты** (D-76; оператор возвращает деньги в кабинете ЮKassa на любую сумму, копейки допустимы): снимается доля возвращённой суммы НАРАСТАЮЩИМ итогом (`credits × возвращено_коп ÷ цена_коп`), но не больше неиспользованного остатка ЭТОГО платежа (`allocate_lots`) и не больше баланса — в минус баланс не уходит. Полностью возвращённый платёж → `REFUNDED`; возврат по ещё не зачисленному платежу → `REFUNDED` без зачисления (остаток — вручную через `ADMIN_ADJUST`). Клиенту — WS `billing:refunded`; бот молчит.

### 9.6. Каналы оплаты и платформы

| Канал | Где | Как |
| --- | --- | --- |
| `app` | Android (Google Play и APK с лендинга — один JS) | `mobile/src/lib/payments/index.ts`: каталог из `/billing/config`, `POST /billing/payments {channel: "app"}` (свой таймаут 30 с), `Linking.openURL(confirmation_url)` — внешний браузер, без webview |
| `landing` | `swapswap.ru/pay` (+ `/pricing`, `/pay/success`) | `frontend-landing/src/lib/billing.ts`: прайс виден до входа (`/billing/products`); вход по телефону и коду (`/auth/request-code` + `/auth/verify`), токен в `sessionStorage` на время оплаты; `POST /billing/payments {channel: "landing"}` → редирект; `/pay/success` ждёт прироста баланса |
| `bot` | Telegram-бот | `/balance` и `/buy` — балансы двух кошельков + кнопки пакетов (при включённой кассе); callback `buy:<key>` → `create_payment(channel="bot")` → url-кнопка «Оплатить N ₽» (`tg_bot_service._handle_callback`). Telegram Payments API не используется |

**На iOS кассы нет** (Apple 3.1.1). Разделение build-time: Metro подставляет в iOS-бандл `mobile/src/lib/payments/index.ios.ts` вместо `index.ts` — `paymentsAvailable = false`, `fetchBillingConfig()` → `null`, `startPurchase` — пустышка; разрешено только чтение остатков `GET /billing/balance` и `POST /billing/nudge`. Ни цен, ни каталога, ни URL оплаты в iOS-бандле нет. Сторожат два места: шаг `iOS bundle purity (billing confined to lib/payments)` джоба `mobile` в `.github/workflows/ci.yml` (обращения к `'/billing` и `confirmation_url` — только внутри `src/lib/payments/`; в `index.ios.ts` запрещены `confirmation_url`, `/billing/payments`, `/billing/config`) и `./scripts/preflight.sh --ota` (в собранном iOS-бандле не должно быть `confirmation_url`, в Android — должно быть). Флага `EXPO_PUBLIC_DISTRIBUTION` в мобилке нет; RuStore вне скоупа.

### 9.7. Нуджи и бот вокруг кассы

**Событие №1 — «Примерки закончились 🙃»** (`tg_bot_service.notify_no_credits`), с кнопками пакетов этого кошелька. Повод — только действие человека: 402 в `POST /tryon`, 402 в `POST /wardrobe/looks/{id}/tryon`, или `POST /billing/nudge` с зеро-экрана (зовётся только там, где кассы нет: `nudgeBot` на iOS; на Android — пустышка). Условия отправки: бот настроен (`TG_BOT_TOKEN`, `TG_BOT_USERNAME`, оба секрета вебхука), привязка `ACTIVE`, `telegram_consent`, касса включена, не чаще 1 раза в сутки НА КОШЕЛЁК (`tg:nudge:{wallet}:{uid}`, 86 400 с). Исход каждой попытки — анонимное событие `bot_nudge:{sent|not_linked|consent_off|cassa_off|daily_cap|bot_disabled|send_error}`; 403 от Telegram переводит привязку в `BLOCKED`. Рассылок по расписанию нет.

**Событие №2** — «Оплата прошла ✅» (или пуш без бота), **№3** — «Готово, бот подключён 🎉 Дарим 2 примерки» при привязке с бонусом. О сделках бот не пишет (пуши D-129).

**Подталкивание подключить бота в приложении** (про уведомления и бонус «+2 примерки», не про оплату): шторка `TgConnectSheet` на 1-м, 11-м, 21-м… входе в профиль, пока бот не подключён (`mobile/src/lib/tgNudge.ts`, `TG_SHEET_EVERY = 10`); карточка `TgNudgeCard` в ленте после каждого 10-го свайпа (`SwipeDeck.tsx`); строка в профиле. Нуджей «после первой примерки» и «день 3» нет.

**Зеро-экран** в `TryOnSheet` / `LookTryOnSheet`: Android при включённой кассе — пакеты своего кошелька и «Оплатить N ₽»; иначе и на iOS — «Примерки закончились» + «Новые примерки появятся позже.» (в `LookTryOnSheet` — «Примерки образов закончились» / «Новые примерки образов появятся позже.») Экран о боте и оплате на iOS молчит. Баланс `TRYON` шторка знает заранее (стор `useCredits`) и показывает кассу ещё до выбора фото; после возврата из браузера оплаты баланс перечитывается.

### 9.8. Трансграничная передача, KZ-egress и хранение фото тела

- **Согласие одно** — `users.trans_border_consent` (Цель 4; D-46 для примерки, D-131 свёл в него и пуши). Им гейтятся: одиночная примерка и примерка образа (403), автоопределение (пустой ответ), пэкшот (шаг пропускается), отрисовка образа дня на СВОЁМ фото (не ставится; на стоковой фигуре согласие не нужно, D-122). Фото самих вещей в цепочке образа дня уходят провайдеру и без согласия — решение владельца 2026-08-26 (`tryon_model.foreign_render_allowed`).
- **Маршрут.** fashn — зарубежный сервис; все вызовы идут через `foreign_client` (`core/egress.py`): при заданном `egress_proxy_url` — через CONNECT-прокси на VDS в Казахстане, TLS сквозной (прокси не видит ни ключа, ни фото); тот же клиент качает результат. Это вопрос доступности, а не 152-ФЗ: трансграничная передача остаётся.
- **Фото тела (ручная примерка):** EXIF/GPS-strip и ресайз на РФ-стороне → сначала в РФ-хранилище `tryon-src/` → вызов → удаление сразу после получения результата (`finally`). Наружу — только байты двух картинок и подсказка категории, без id, имени и гео. Заголовок no-train; связывающий контроль — DPA (R-08). Осиротевшие `tryon-src/` старше `tryon_src_orphan_hours = 24` ч сносит ретеншн — это ПД-политика, а не техническая отсрочка (комментарий `config.py`).
- **Своё фото фигуры** (`tryon-model/…`) хранится постоянно, приватно, до смены фигуры или удаления аккаунта; квота смены 10/сутки.
- **Результаты** — приватный `tryon/`: одиночные в `tryon_results`, образа — в `looks.tryon_result_key`; ссылка presigned на каждое чтение; удаляются с удалением образа / аккаунта (§8.10); сироты `tryon/` — ретеншн с отсрочкой 24 ч. Удаления «через 30 дней» нет.
- **CRM** не показывает композит на своём фото человека: признак `looks.rendered_on_preset` пишется воркером.

### 9.9. Где в интерфейсе

- **Лента Даром** (`SwipeCard` → `feed/CardChrome.tsx`): у вещей fit-групп в правом верхнем углу бейдж `TryOnBadge` — белая пилюля с искрами и словом «Try on» (по-английски по решению владельца; в узком окне — только искры), только визуальный. Тап ловит дека (`SwipeDeck.tsx`): зона высотой `TRYON_HIT_H = 62` pt и шириной `tryOnHitWidth` = 50 % ширины карточки в пределах 56…148 pt; действие скринридера «Примерить». Открывается `TryOnSheet` (смонтирован в `screens/feed/FeedScreen.tsx`): «Примерить эту вещь» → «Примерить на себе» → галерея (HEIC перекодируется в JPEG) → «Накладываем вещь…» → «Вот как это на тебе» с пинч-зумом и чипом «Примерка»; подсказка «Чтобы вещь села точно: фото в полный рост, анфас, при хорошем свете.»; «Осталось примерок: N»; при `tryon_photo_ok === false` — «Фото вещи не студийное — примерка может быть неточной.»; ошибки инлайн. Шага согласия нет — 403 приходит текстом сервера.
- **Шторка избранного** (`components/favorites/FavoriteDetailSheet.tsx`): бейдж на фото доступной вещи fit-группы + прозрачный хит-слой; результат встаёт первым слайдом; кассы здесь нет — 402 показывается тостом с текстом сервера.
- **SWAP Shop**: карточка товара рисуется тем же `CardChrome` и показывает бейдж «Try on» у товаров fit-групп (`productSubject.hasTryOn`), но дека Shop (`components/shop/ShopSwipeDeck.tsx`) примерки не обрабатывает, на экране товара (`ShopProductScreen.tsx`) её нет. Примерить товар можно только так: «В гардероб» → образ → «Примерить» (§9.3).
- **Гардероб**: пилюля «Примерить» в композере образа → `LookTryOnSheet`; вход «Собрать образ с этой вещью» из шторки вещи (D-107). Фигура для образа дня — строка «Фигура для примерки» в профиле и `ModelPickerScreen`.
- **Касса** — только внутри этих двух шторок на Android; на лендинге `/pricing`, `/pay`; в боте `/balance`, `/buy`. Баланса примерок в профиле нет (там только строка бота с «+2 примерки»).

### 9.10. Аналитика и CRM платных функций

Серверные события: `tryon_started`, `tryon_succeeded {duration_sec}`, `tryon_failed {error_code}`, `tryon_spend {balance_after}`, `tryon_no_credits {tg_linked}`; `look_tryon_started {steps_total, promo, paid}`, `look_tryon_succeeded` / `look_tryon_partial {steps_done, steps_total, duration_sec, source}`, `look_tryon_failed {steps_done: 0, duration_sec, source}` (`source`: `paid` — списан кредит `LOOK`, `free` — бесплатный образ, `daily` — образ дня или промо), `look_tryon_no_credits {tg_linked}`; `tryon_purchase_initiated {channel, product_key}`, `tryon_purchase_completed {channel, product_key}`, `tryon_purchase_refunded {product_key, credits}`; `bot_linked {bonus_granted}`, `bot_bonus_granted {source}`, `bot_nudge:*`. Клиентские: `client:tap {target: "tryon_open"}`, `client:tryon_viewed`, `client:paywall` (D-160: `event` = `shown {wallet, trigger}` · `pack_selected {wallet, pack}` · `closed {wallet}`). Ключей и URL фото в props нет. Журнал расхода `feature_usage` (append-only, с человеком): `tryon_feed`, `tryon_look`, `daily_look`, `daily_look_revealed`, `wardrobe_add`, `wardrobe_add_shop`, `vision_detect`. CRM: раздел «Платные функции» — `GET /admin/analytics/paid` (`services/paid_analytics.py`, D-160), «Деньги» (D-138), «Образы дня» — `GET /admin/analytics/daily-looks`; подробно — §15, §19.

### 9.11. Явное закрытие частых галлюцинаций (примерка и касса)

- **Лимита «10 бесплатных примерок на всю жизнь» (D-57) больше нет.** Счётчик `users.tryon_used` поглощён журналом `tryon_credits`; бесплатное — приветственный грант 3 + 2 за бот в кошелёк `TRYON` и 1 бесплатная примерка образа. Кто успел получить 10 до 2026-07-30, свои 10 сохранил.
- **Бесплатного режима «5 примерок в день» нет.** Суточные числа 30 / 20 / 3 — анти-абьюз потолки поверх кредитов, а не бесплатная квота. `remaining_today` в ответе `/tryon` — баланс кошелька, а не суточный остаток.
- **Баллы за деньги не продаются, примерки за баллы не покупаются и в баллы не конвертируются** (D-14, D-55): журналы `points_transactions` и `tryon_credits` раздельны, локи в разных пространствах, ни одного перехода между ними в коде нет.
- **На iOS кассы нет** — ни цен, ни кнопки, ни ссылки на оплату; это build-time, а не runtime-скрытие. Остаток примерок iOS видит.
- **Товар SWAP Shop в ленте Shop напрямую не примеряется.** Бейдж «Try on» на карточке товара есть, но нажать его нельзя; путь — только через шкаф и образ. Детские вещи (`KIDS`), обувь, сумки, аксессуары, бельё одиночной примеркой не примеряются вовсе.
- **Кошельки `TRYON` и `LOOK` не связаны**: купленные примерки вещи не тратятся на образ и наоборот.
- **Кап цепочки — 4 надеваемые вещи**, не 2 и не 3; порядок `BOTTOM → TOP → DRESS → OUTERWEAR → FOOTWEAR`. Обувь идёт в цепочку (не «только коллаж», как всё ещё пишет докстринг `LookSlot`), но образ из одной обуви → 422.
- **Списание за образ — только за полностью собранную цепочку**; частичный кадр бесплатен.
- **Отдельного согласия на примерку нет** (D-46): гейт — `trans_border_consent`, `tryon_consent` мёртв как гейт.
- **Результаты примерок хранятся**, пока жив образ / аккаунт; «удаление через 30 дней» не построено и не планируется.
- **Фискальный чек не отправляется** (`yookassa_send_receipt = False`, НПД); Telegram Payments не используются; бот — роут бэкенда (`POST /tg/webhook/{secret}`), а не отдельный сервис.
- **Промо примерки образа выключено** (`wardrobe_tryon_promo_enabled = False`).

---

## 10. Безопасность и доверие: блокировки, жалобы, согласия, удаление аккаунта

Раздел описывает механики доверия и защиты данных в том виде, в каком они есть в коде на 2026-09-30: блокировка пользователя пользователем, жалобы на человека и на вещь, временный бан, согласия по 152-ФЗ, удаление аккаунта и ретеншн, публичные формы с SmartCaptcha, анти-абьюз лимиты. Рейтинг надёжности и споры по сделке — §6, нейромодерация — §7, вход и JWT — §18.

### 10.1. Блокировка пользователя (D-63, Play UGC)

**Модель `UserBlock`** (`backend/app/models/user_block.py`, таблица `user_blocks`): `blocker_id`, `blocked_id` (оба FK `users.id`, `ondelete="CASCADE"`, индекс) + `id`/`created_at` из `IdCreatedMixin`. Уникальное ограничение `uq_user_block_pair (blocker_id, blocked_id)`; повторная блокировка идемпотентна (`ON CONFLICT DO NOTHING`, `user_block_service.block`).

**Строка направленная, применение симметричное и молчаливое** (`backend/app/services/user_block_service.py`): `pair_blocked_clause(user_id, other)` — `EXISTS` по `user_blocks` в любом из двух направлений; `pair_blocked(session, a, b)` — булев вариант. Клиенту никогда не сообщается, кто кого заблокировал: во всех точках отказ — тот же 404, что у несуществующего объекта.

Где блокировка применяется (все места по коду):

| Поверхность | Поведение при блоке в любую сторону | Файл |
| --- | --- | --- |
| Лента Даром (legacy и колода) | вещи пары исключены: `~blocked` входит в `base_where`, из которого строится и `deck_scope` | `api/items.py` (`feed`, `pair_blocked_clause(user.id, Item.owner_id)`) |
| «Хочу забрать» | 404 `not_found` «Вещь не найдена.» до проверки статуса вещи | `services/deal_service.py` (`request`) |
| `GET /users/{id}/public` | 404 «Профиль не найден.» (та же ветка, что `public_hidden` и админ-строка `admin:*`) | `api/users.py` (`public_profile`) |
| `GET /users/{id}/items` | тот же 404 | `api/users.py` (`public_user_items`) |

В остальных местах (карточка вещи по id, избранное, Shop) проверки блокировки в коде нет. Живые сделки и их чат блокировка намеренно не трогает: нет авто-отмены и нет `RELEASE` холда (докстринги `user_block.py`, `user_block_service.py`, ссылка на BA FR-1.3/1.5).

**Эндпоинты** (`backend/app/api/users.py`, все за `CurrentUser`):

- `POST /users/{user_id}/block` → 204. Себя → 422 `self_block`; 404 только для реально несуществующего id: скрытый (`public_hidden`) или удалённый пользователь блокируем («спрятался ≠ неприкосновенен», `_require_target`). Повтор → снова 204.
- `DELETE /users/{user_id}/block` → 204, идемпотентно (снимается только МОЯ строка).
- `GET /users/me/blocked` → `list[BlockedUserRead]` (`id`, `name`, `avatar_url` — presigned), только исходящее направление, новые сверху (`ORDER BY UserBlock.id DESC`).

**Мобильный клиент.** Кнопки «Пожаловаться» и «Заблокировать» — на экране чужого профиля `mobile/src/screens/profile/PublicProfileScreen.tsx`; подтверждение: «Заблокировать?» / «Вы перестанете видеть вещи и профили друг друга. Текущие сделки и их чаты продолжат работать. Разблокировать можно в своём профиле.» Список — `mobile/src/screens/profile/BlockedUsersScreen.tsx` (имя, аватар, «Разблокировать»), вход из профиля строкой «Заблокированные» (`ProfileScreen.tsx`). API-обёртки — `blockUser` / `unblockUser` / `getBlockedUsers` в `mobile/src/api/users.ts`.

### 10.2. Жалобы

В проекте три разных механизма жалоб; путать их нельзя.

#### 10.2.1. Жалоба на пользователя (D-63) и на сообщение чата (D-80)

**Модель `UserReport`** (`backend/app/models/user_report.py`, таблица `user_reports`):

| Поле | Назначение |
| --- | --- |
| `reporter_id`, `reported_user_id` | FK `users.id`, CASCADE, индекс |
| `reason` | enum `UserReportReason` |
| `note` | Text; на входе ≤ 280 символов (`UserReportIn.note`, `Field(max_length=280)`, `schemas/user.py`); обязателен для `OTHER` |
| `source_deal_id` | FK `deals.id`, `SET NULL`; проставляется сервером из сообщения, если жалоба пришла из чата |
| `source_message_id` | FK `chat_messages.id`, `SET NULL`, индекс (D-80): якорь на конкретное сообщение |
| `resolved_at`, `resolved_by` (FK `users.id`, SET NULL), `resolution` | вердикт; `resolved_at IS NULL` = открыта |

**Причины** (`UserReportReason`, `models/enums.py`) и подписи в `mobile/src/components/profile/ReportUserSheet.tsx`:

| Значение | Подпись | Где предлагается |
| --- | --- | --- |
| `INAPPROPRIATE_CONTENT` | Неприемлемое фото или сообщение | только из чата сделки (первой строкой, не предвыбрана) |
| `HARASSMENT` | Оскорбления или домогательства | профиль и чат |
| `SCAM_NO_SHOW` | Обман или срыв встречи | профиль и чат |
| `INAPPROPRIATE_PROFILE` | Неприемлемый профиль | профиль и чат |
| `SPAM` | Спам или реклама | профиль и чат |
| `FAKE_ACCOUNT` | Фейковый аккаунт | профиль и чат |
| `OTHER` | Другое | профиль и чат; поле заметки только здесь |

**`POST /users/{user_id}/report` → 204** (`api/users.py`, `report_user`), тело `UserReportIn { reason, note?, source_message_id? }`. Требует `ActiveUser` (под временным баном — 403 `account_banned`). Порядок:

1. **Валидация** (`validate_report`): себя → 422 `self_report`; несуществующий id → 404 (скрытый и удалённый — жалуемы); `OTHER` без непустой заметки → 422 `note_required`. Если передан `source_message_id` — `validate_report_message`: сообщение существует, его автор — тот, на кого жалуются, жалующийся — участник этой сделки; иначе единый 404 «Сообщение не найдено.» (анти-энумерация). Отклонённый запрос не тратит ни окно дедупа, ни квоту.
2. **Дедуп 24 часа** через Valkey `SET NX EX 86400`: ключ `user-report:cooldown:{reporter}:{target}` для жалобы на человека и `user-report:msg:{message_id}:{reporter}` для жалобы на сообщение (D-80 развёл ключи: вчерашняя жалоба на человека не глушит сегодняшнюю на кадр). Повтор в окне — тихий 204 без новой строки.
3. **Дневная квота** `enforce_user_report_quota` (`core/ratelimit.py`): `report_user_max_per_day = 10` на репортёра, UTC-сутки, ключ `user-report:quota:{user_id}:{day}`; превышение → 429 `report_quota_exceeded`, при этом только что поставленный ключ дедупа удаляется.
4. `create_report` — строка в очередь CRM.

**Что делает жалоба.** Только добавляет строку в очередь живого модератора. Платного фанаута нет, автобана по числу жалоб нет. Побочный эффект жалобы на сообщение (D-80): пока по сообщению есть хотя бы одна неразобранная жалоба, его фото не отдаётся участникам сделки (`chat_service.blocked_message_ids`) — объект не удаляется и остаётся виден модератору. Открытая жалоба с `source_deal_id` также ставит legal hold на ретеншн переписки сделки (§10.6).

**Очередь CRM** (`list_reports` / `resolve_report` в `user_block_service.py`; `GET /admin/user-reports`, `POST /admin/user-reports/{report_id}/resolve` в `api/admin.py`, `ModeratorUser`):

- Сортировка: `reporter_count DESC, UserReport.id DESC`, где `reporter_count` = `count(distinct reporter_id)` по цели в той же вкладке (открытые/разобранные). Приоритета по причине в запросе нет: комментарий к `INAPPROPRIATE_CONTENT` в `enums.py` («жалоба с живой картинкой должна прыгать в начало очереди… значение влияет только на сортировку») кодом `list_reports` не реализован.
- Строка очереди несёт `source_deal_id` и `source_message_id`, чтобы модератор открыл транскрипт на нужном кадре.
- Вердикт — enum `UserReportResolution`: `DISMISSED`, `WARNED`, `BANNED`. Одноразовый: повтор по разобранной → 409 `already_resolved`.
- `BANNED` = временный бан D-22: `User.banned_until = now + fraud_ban_days` (`fraud_ban_days = 30`, `config.py`) и запись `USER_BANNED` в журнал модератора (`audit_service.record`, `reason="report:{id}"`, D-113) в той же транзакции. `WARNED` ничего кроме штампа вердикта не делает; сообщения пользователю в коде нет.

#### 10.2.2. Жалоба на вещь (§6 ленты, авто-перемодерация)

`POST /items/{item_id}/report` → 204 (`api/items.py`, `report_item`, `ActiveUser`). Своя вещь, чужая не-`ACTIVE` или несуществующая → 404. Квота `report_max_per_user_per_day = 20` (UTC-сутки, `enforce_report_quota`, 429 `report_quota_exceeded`). Репортёры копятся в Valkey-множестве (TTL `report_dedup_ttl_sec = 604800`, 7 суток); при `report_remoderate_threshold = 3` разных репортёрах один раз за окно (`report:fired:{item_id}`, `SET NX`) ставится платная перепроверка `remoderate_item` (§7). Чистая перепроверка оставляет вещь `ACTIVE`. Жалобы на вещь в CRM-очередь пользователей не попадают.

#### 10.2.3. «Написать нам» (D-72)

Обращение в поддержку, не жалоба на конкретного человека; ответы команды доставляются уведомлениями — §12.5.

### 10.3. Временный бан (D-22)

Единственный механизм — поле `User.banned_until` (NULL = нет бана); отдельного флага нет. Ставится тремя путями: вердикт `BANNED` по жалобе (§10.2.1), подтверждённое мошенничество отдающей в споре сделки (`deal_service`: `admin_resolve` в пользу получателя и вердикт `FRAUD_CONFIRMED` по пост-спору D-59, §6), ручной бан из CRM «Люди» — `POST /admin/users/{user_id}/ban` (срок `days` 1..365, `_MAX_BAN_DAYS = 365`, по умолчанию `fraud_ban_days`) и `POST /admin/users/{user_id}/unban` (`api/admin.py`, `services/admin_user_service.py`). Ручной бан модератора запрещён (409 `cannot_ban_moderator`), удалённого аккаунта — тоже (409 `user_deleted`); вердикт `BANNED` по жалобе и оба пути спора таких проверок не делают. И бан, и снятие пишутся в журнал (`USER_BANNED` / `USER_UNBANNED`).

**Что бан отнимает.** Проверка стоит в зависимости `ActiveUser` (`api/deps.py`, `get_active_user` → 403 `account_banned` «Аккаунт временно ограничен из-за нарушения.»). По коду за `ActiveUser` стоят ровно эти ручки:

| Ручка | Файл |
| --- | --- |
| `POST /items/{id}/request`, `POST /items/{id}/report` | `api/items.py` |
| `POST /deals/{id}/accept` | `api/deals.py` |
| `POST /users/{id}/report` | `api/users.py` |
| `POST /tryon` | `api/tryon.py` |
| `POST /vision/detect` | `api/vision.py` |
| `POST /billing/payments` | `api/billing.py` |
| `POST /promo/redeem` | `api/promo.py` |
| `GET /referrals/me` | `api/referrals.py` |
| `POST /shop/products/{id}/wardrobe` | `api/shop.py` |
| `/wardrobe`: `POST /items`, `POST /items/from-feed`, `POST /items/{id}/retry-bg-removal`, `PUT /model`, `POST /model/photo`, `GET /daily`, `POST /looks/{id}/tryon` | `api/wardrobe.py` |

Кроме того, вещи владельца под баном получают штраф `feed_fraud_penalty = 15.0` к `feed_score` (`services/feed_ranking.py`, `compute_feed_score`, ветка `owner_banned_until > now`): они опускаются в выдаче, но не исключаются фильтром. WebSocket-рукопожатие под баном закрывается кодом 4001 (`api/ws.py`, §12.1).

**Чего бан не отнимает.** Вход, чтение ленты, чат существующих сделок, правку профиля (докстринг `admin_user_service.py`: «бан отнимает ДЕЙСТВИЯ, а не вход»). `POST /items` (публикация вещи) и `POST /items/{id}/resubmit` стоят за `CurrentUser`, а не `ActiveUser` (`api/items.py`), то есть забаненный по коду может публиковать и пере-подавать вещи; докстринг `admin_user_service.py` утверждает обратное («Забаненный НЕ МОЖЕТ: … выкладывать и пере-подавать вещи»).

### 10.4. Согласия по 152-ФЗ (D-28, B-08, D-37/D-46, D-65, D-129/D-131)

#### 10.4.1. Где хранится

**Журнал `UserConsent`** (`backend/app/models/user_consent.py`, таблица `user_consents`) — append-only: одна строка на каждое событие согласия, не обновляется и не удаляется. `user_id` — FK с `ondelete="SET NULL"`: журнал переживает мягкое удаление и пережил бы физическое удаление строки `users` (комментарий в модели его предполагает, но в коде его нет: строка остаётся, телефон через 365 дней становится `purged:{id}`, §10.6).

| Колонка | Смысл |
| --- | --- |
| `consent_version` | String(20), версия согласия |
| `phone_pd`, `geo_pd`, `trans_border`, `age18`, `tos` | флаги целей, NOT NULL |
| `tryon` | Цель 5 (примерка), `server_default false` |
| `telegram` | Telegram-канал (D-65 FR-6), `server_default false` |
| `push_transborder` | доставка пушей (D-129); с 2026-08-31 в новых строках повторяет `trans_border` (D-131); старые строки не переписываются |
| `doc_hash_pp`, `doc_hash_tos` | SHA-256 тела `privacy.md` / `tos.md` на момент согласия (`legal_service.document_hash`) |
| `platform` | `android` / `ios` / `web`, аудит |
| `created_at` | серверное время фиксации |

**Снимок на `User`** (`backend/app/models/user.py`) — быстрые гейты:

| Поле | Дефолт | Что гейтит (по коду) |
| --- | --- | --- |
| `consent_given_at`, `consent_version` | NULL | `consent_required` в `UserRead` = `consent_given_at is None or consent_version != settings.consent_version` (`api/users.py`, `_user_read`) — мобильный ConsentGate |
| `trans_border_consent` | false | публикация и пере-подача вещи (`POST /items`, `/items/{id}/resubmit` → 422 `trans_border_consent_required`, `api/items.py`); `POST /tryon` и `POST /wardrobe/looks/{id}/tryon` → 403 `trans_border_consent_required`; `POST /vision/detect` без согласия отдаёт пустой ответ без вызова модели (`api/vision.py`); рендер образа на своём фото (`tryon_model.foreign_render_allowed`: готовая фигура согласия не требует, хотя фото самих вещей провайдеру уходят и в этом случае — решение владельца 2026-08-26, записанное в докстринге); пэкшот вещи гардероба (`workers/wardrobe.py`: без согласия — только локальная вырезка фона, флаг читается в момент задачи); доставка пушей (`push_service.notify`, §12.3) |
| `geo_consent` | false | запись точных `lat/lon` в профиль (`PATCH /users/me` → 422 `geo_consent_required`); точка самовывоза вещи (`_validate_pin` в `api/items.py`, 422 `geo_consent_required`). Ручной выбор города разрешён без него |
| `tryon_consent` | false | ничего: с D-46 примерка идёт по `trans_border_consent` (комментарий в `api/tryon.py`: «`tryon_consent`/grant_tryon_consent are retained but no longer the gate»); флаг отдаётся в `UserRead` |
| `telegram_consent` | false | выдача deep-link в бота (`POST /users/me/telegram-link-token` → 403 `telegram_consent_required`) и любое проактивное сообщение бота (`tg_bot_service._chat_or_absence`, §12.4) |
| `push_transborder_consent` | false | ничего; мёртвая колонка (D-131), читать запрещено комментарием в модели. В `UserRead.push_transborder_consent` ради бандлов 0.1.1 отдаётся значение `trans_border_consent` |
| `taste_profile_opt_in` | false | ничего; мёртвая колонка (D-127) |

#### 10.4.2. Версия

`consent_version: str = "1.0"` (`core/config.py`). Сравнение строгое. Мобилка берёт версию не из сборки, а из `GET /legal/documents`: первый документ списка (`pickVersion` в `mobile/src/store/consent.ts`, фолбэк `'1.0'`); бэкенд сортирует документы по имени файла, первый — `community-rules.md` с `version: "1.0"`. Комментарий в `config.py` запрещает бамп без разбора: при расхождении `POST /users/me/consent` отвечает 422 `consent_version_mismatch` всем, включая новых. Решение владельца 2026-08-27, записанное там же: галки повторно не показываются, обновление документов — плашкой (техдолг). Версии в шапках самих документов (`pd-consent`, `oferta`) код не сравнивает.

Юр-документы: `backend/app/legal/` — `privacy`, `tos`, `community-rules`, `pd-consent`, `oferta`, `recsys` (`legal_service.KNOWN_SLUGS`).

#### 10.4.3. Как собирается

| Ручка | Что пишет | Особенности |
| --- | --- | --- |
| `POST /users/me/consent` (`ConsentIn {version, phone_pd, geo_pd, trans_border, age18, tos, platform?}`) | строка журнала (`tryon`/`telegram` в ней не передаются, остаются false; `push_transborder = trans_border`) + снимок `consent_given_at`, `consent_version`, `trans_border_consent`, `geo_consent`; событие `consent_granted` | 422 `consent_version_mismatch` / `age_required` / `tos_required`. `phone_pd` только аудит (договорное основание). Перезаписывает `trans_border_consent` и `geo_consent` целиком; при `geo_pd=false` сразу обнуляет `lat/lon` и `geo_pinned` у всех вещей пользователя с приватной точкой (`auth_service.submit_consent`) |
| `POST /users/me/trans-border-consent` | строка журнала (`geo_pd`/`tryon`/`telegram` переносятся из БД, `phone_pd`/`age18`/`tos` пишутся `true` константой, `trans_border=true`, `push_transborder=true`) + `trans_border_consent = true`; событие `trans_border_consent_granted` | точечная выдача после отказа (карточка на 403/422 `trans_border_consent_required`); другие цели не трогает |
| `POST /users/me/tryon-consent` | строка журнала `tryon=true` + `tryon_consent = true`; событие `tryon_consent_granted` | обёртка `grantTryOnConsent` в `mobile/src/api/tryon.ts` есть, но ни один экран её не вызывает; гейтом не служит |
| `POST /users/me/telegram-consent` | строка журнала `telegram=true` + `telegram_consent = true`; событие `telegram_consent_granted`; затем `tg_bot_service.grant_bonus_on_consent` | мобилка вызывает до выдачи link-токена |

Отдельного согласия на пуши нет: `POST/DELETE /users/me/push-consent` удалены 2026-08-31 (D-131, комментарий в `api/users.py`). Ручки отзыва отдельной цели в API нет ни одной. Отзыв — письмом на support@swapswap.ru или удалением аккаунта (текст на экране согласий); повторный `POST /users/me/consent` с `false` технически снимает `trans_border_consent` и `geo_consent`.

#### 10.4.4. Экран согласий (mobile)

`mobile/src/screens/consent/ConsentScreen.tsx` (`ConsentGate`), показывается `RootNavigator`, пока `consentRequired`. Все галки стартуют снятыми (`initialConsent` в `store/consent.ts`); стор сбрасывается при выходе из сессии.

| Галка | Подпись | Обязательность |
| --- | --- | --- |
| `phone_pd` | «Телефон и аккаунт» | видна, CTA не гейтит |
| `geo_pd` | «Геолокация», «по желанию» | нет |
| `trans_border` | «Передача за пределы РФ», «по желанию»: «Фото вещей и примерки обрабатывают автоматические сервисы за пределами РФ (США). Для доставки уведомлений в Google (США) и Apple (США) уходят идентификатор устройства, код события и типовая строка текста — без имени, телефона и названия вещи. Нужно, чтобы публиковать вещи, пользоваться примеркой и получать уведомления.» | нет |
| `age18` | «Мне исполнилось 18 лет» | единственная, от которой зависит кнопка «Продолжить» |

Галки `tos` на экране нет: условия принимаются на экране входа («Продолжая, ты принимаешь…», `mobile/src/screens/auth/PhoneScreen.tsx`), а гейт шлёт `tos: true` константой (комментарий в `submit`). Футер: «Согласие можно отозвать: напиши на support@swapswap.ru или удали аккаунт в профиле.»

Операторы CRM дают своё согласие на странице инвайта; версия текста — `admin_consent_version = "v2"` (`config.py`), пишется в `admin_accounts.consent_version` (§15).

### 10.5. Удаление аккаунта (ст. 21 152-ФЗ, D-33)

`DELETE /users/me` → 204 (`api/users.py`, `delete_me`, `CurrentUser`) → `account_service.delete_account` (`backend/app/services/account_service.py`). Это мягкое удаление: строка `users` остаётся навсегда, поэтому `ondelete="CASCADE"` на зависимых таблицах при удалении аккаунта не срабатывает, и всё, что должно исчезнуть, удаляется явно.

**В одной транзакции** (строка пользователя под `with_for_update`):

1. Уже удалён → тихий возврат (идемпотентно).
2. Есть сделка в `LIVE_DEAL_STATUSES` (`REQUESTED`, `AGREED`, `GIVER_CONFIRMED`, `DISPUTED`) в любой роли → 409 `active_deal_exists` «Сначала заверши активные сделки, потом удаляй аккаунт.» Мобилка показывает тост «Сначала заверши активные сделки.» (`ProfileScreen.tsx`).
3. `deleted_at = now()`.
4. Обнуляются: `name`, `name_cases`, `avatar_url`, `bio`, `city`, `district`, `lat`, `lon`, `tryon_model_key`.
5. Снимок согласия: `consent_given_at = NULL`, `consent_version = NULL` (строки `UserConsent` остаются).
6. Вещи не в `HANDED_OVER` / `REJECTED` / `WITHDRAWN` → `REJECTED`, `rejected_reason = "Владелец удалил аккаунт."`, `terminal_at = now()` явно (`retire_items_stmt`; массовый UPDATE не видит ORM-слушатель `lifecycle.py`).
7. У вещей с `geo_pinned = true` — `lat/lon = NULL`, `geo_pinned = false` (`unpin_geo_stmt`, D-43).
8. `DELETE` всех `DeviceToken` пользователя.
9. `DELETE` `ShopOutIntent`, `ShopInteraction`, `UserCategoryTaste`, `UserStoreTaste`, `UserFeatureTaste` пользователя.
10. `Look.tryon_result_key` и `tryon_failed_slot` → NULL; строки `TryOnResult` удаляются (ключи кадров собираются для удаления из S3).
11. `DELETE` всех `WardrobeItem` пользователя (ключи оригиналов и вырезок собираются).
12. Копии его вещей в чужих гардеробах (`source_type = FEED_ITEM`, владелец вещи — он) удаляются, кроме копий вещей, которые он отдал по `COMPLETED`-сделке (исключение по `item_id`, у любого держателя копии, не только у получателя).

**После коммита, best-effort:** удаление из S3 аватара (если это ключ, а не `http`-URL), своего фото модели (готовые фигуры `models/…` не трогаются), кадров примерки и фото гардероба. В роутере затем: `shop_profile.forget`, `feed_log.forget(… ALL_STREAMS)`, `feed_deck.forget` — память Shop-профиля, лог выдачи и колода в Valkey.

**Telegram-привязку** `delete_account` гасит сразу (правка 2026-09-30, защитная мера D-55): `telegram_links.chat_id → NULL`, `state = DISABLED`, `User.telegram_consent = false`; строка остаётся для аудита, а освобождённый chat_id можно привязать к новому аккаунту. Бэклог удалённых раньше гасит data-миграция `c7d4a9e1f2b3`, а бот (`tg_bot_service._user_by_chat`, `_chat_or_absence`) удалённым аккаунтам не отвечает и не пишет в любом случае.

**Чего `delete_account` не трогает** (перечень по коду функции): флаги `trans_border_consent`, `geo_consent`, `tryon_consent`; `Favorite`, `ShopFavorite`, `ShopSwipeLeft`, `ItemInteraction` (их убирает ретеншн через 30 дней, §10.6); строки `Look` / `LookItem`; журнал баллов `PointsTransaction`, журнал кредитов примерки и платежи; `UserBlock`, `UserReport`, `Feedback`, `ChatMessage` (у переписки свой ретеншн).

**После удаления:**

- любой REST-запрос с токеном → 403 `account_deleted` (`api/deps.py`, `get_current_user`); WebSocket → close 4001 (`api/ws.py`);
- `GET /users/{id}/public` отдаёт «надгробие»: `is_deleted = true`, `name` и `avatar_url` = null, `items_count = 0`; `rating`, `deal_count` остаются (B-85, `api/users.py`); `GET /users/{id}/items` → `[]`;
- вещи удалённого владельца исключаются из ленты фильтром `owner_deleted_clause` (`account_service.py`, B-85), а карточка `ACTIVE`-вещи по id — проверкой `owner.deleted_at` в `_may_read_foreign_item` (`api/items.py`), независимо от разовой подчистки в п. 6;
- пуши удалённому не уходят: `push_service` пропускает `deleted_at is not None` молча.

**Восстановление (QS-L3).** Пока телефон не псевдонимизирован (до 30 дней), `POST /auth/verify` по номеру удалённого аккаунта не логинит, а возвращает `reactivation_required = true` и одноразовый `reactivation_ticket` (Valkey `reactivate:ticket:{t}`, TTL `_REACTIVATE_TICKET_TTL = 600` с, `api/auth.py`). Мобилка спрашивает «Восстановить аккаунт?» (`CodeScreen.tsx`), затем `POST /auth/reactivate` снимает `deleted_at` (`auth_service.reactivate`, событие `account_reactivated`) и отдаёт токены с `consent_required = true` → экран согласий заново. Удалённое в п. 4–12 не восстанавливается: в частности, гардероб удаляется сразу при удалении (п. 11), и восстановленный аккаунт получает пустой шкаф; 30-дневная отсрочка «пока возможна реактивация» в `retention.py` относится только к страхующему проходу `purge_deleted_user_wardrobes`. `ItemInteraction`, `Favorite`, `ShopFavorite`, `ShopSwipeLeft` в окне 30 дней сохраняются и после восстановления остаются (`ShopOutIntent`, `ShopInteraction` и три агрегата вкуса из того же прохода удаляются сразу, п. 9). После псевдонимизации номер уже не совпадает, и вход создаёт новый аккаунт.

Страница лендинга `/delete-account` (`frontend-landing/src/pages/DeleteAccountPage.vue`) описывает удаление из приложения и по письму на support@swapswap.ru (обработка «в течение 10 рабочих дней» — обещание текста страницы; в коде процедуры нет).

### 10.6. Ретеншн (D-15/D-32/D-33/D-60/D-80)

Основной крон — `run_retention` (`backend/app/workers/retention.py`), ежедневно в **03:00 UTC** (`workers/worker.py`: `cron(run_retention, hour=3, minute=0)`). Каждый проход обёрнут в `_pass`: падение одного пишется в лог и не отменяет остальные; итог — строка `retention pass: {…}` (с `FAILED: […]`, если были сбои). Окна ретеншна в `config.py` объявлены с `ge=1`: значения «0 = выключено» нет (комментарий в `config.py`, security review 2026-08-19, H-3); исключение — `referral_claim_ttl_days` без ограничения.

| Проход | Параметр (дефолт) | Что делает |
| --- | --- | --- |
| `purge_item_photos` | `photo_purge_days = 7`, `photo_purge_batch_size = 200` | S3-фото вещей в `HANDED_OVER` / `REJECTED` / `WITHDRAWN` через 7 дней после `terminal_at`, затем `Item.photos = []`. Не трогает вещь, по сделке которой открыт нерешённый пост-спор (D-59) |
| `purge_precise_geo` | тот же `photo_purge_days` | `lat/lon = NULL`, `geo_pinned = false` у терминальных вещей с `geo_pinned = true` через 7 дней |
| `purge_chat_photos` | `chat_photo_purge_days = 30`, `chat_hard_max_days = 365` | снимает фото чата (`image_key = NULL`, `image_removed_at`, `image_removed_by = NULL`), потом объект в S3 |
| `purge_chats` | `chat_purge_days = 90`, `chat_hard_max_days = 365`, `retention_batch_size = 500` | удаляет `ChatMessage` сделок, попавших под предикат (ниже), и оставшиеся фото |
| `purge_orphan_chat_photos` | `chat_photo_orphan_days = 40` | объекты `chat/` старше 40 дней без строки |
| `pseudonymize_phones` | `phone_pseudonymize_days = 30`, `phone_hash_ttl_days = 365`, `phone_hash_salt` | через 30 дней после `deleted_at`: `phone = "pseudo:" + HMAC-SHA256(salt, phone)`, повторно обнуляет `name/avatar/city/district/lat/lon`; через 365 дней после `deleted_at`: `phone = "purged:{id}"`; строки `admin:*` не трогает; удаляет `DeviceToken` всех удалённых |
| `cleanup_swipe_lefts` | `swipe_left_retention_days = 7` | физически удаляет «мимо» старше 7 дней, сворачивая их число в `Item.left_count_archived` одним SQL-стейтментом |
| `purge_shop_out_intents` | `shop_intent_retention_days = 120` | сырые намерения «ушла в магазин» |
| `null_stale_shop_positions` | `interaction_position_ttl_days = 14` | обнуляет позиционные колонки `ShopInteraction` |
| `purge_shop_interactions` | `interaction_retention_days = 90` | строки журнала решений Shop |
| `acquisition_service.rollup_daily` → `cleanup_clicks` | `acquisition_clicks_retention_days = 7` | сначала агрегат «кампания × день», потом удаление кликов атрибуции |
| `purge_session_analytics` | `analytics_session_retention_days = 365` | удаляет `analytics_events` с `session_id` старше 365 дней; у `shop_out_clicks` старше окна обнуляет `subid`. Строки без `session_id` вечные (D-34) |
| `purge_orphan_tryon_src` | `tryon_src_orphan_hours = 24` | объекты `tryon-src/` (сырое фото тела) старше 24 ч |
| `purge_orphan_tryon_models` | `tryon_orphan_grace_hours = 24` | объекты `tryon-model/`, на которые не ссылается ни один `User.tryon_model_key` |
| `purge_feedback` | `feedback_retention_days = 180` | обращения «Написать нам» в статусе `DONE` через 180 дней после `resolved_at` |
| `purge_admin_audit` | `admin_audit_retention_days = 1095` | журнал действий модераторов старше 3 лет |
| `purge_deleted_user_wardrobes` | grace = `phone_pseudonymize_days` (30) | гардероб аккаунтов, удалённых более 30 дней назад: сначала объекты S3, потом строки (бэклог и страховка к п. 11 §10.5) |
| `purge_pickup_requests` | `pickup_request_retention_days = 90`, `pickup_request_max_age_days = 180` | заявки на вывоз: терминальные через 90 дней после `resolved_at`, любые — через 180 дней от создания |
| `purge_referral_claims` | `referral_claim_ttl_days = 30` (окно проставлено в `expires_at` при создании) | физически удаляет заявки приглашений с истёкшим окном |
| `purge_deleted_user_signals` | grace 30 дней | для удалённых более 30 дней назад: `ItemInteraction`, `Favorite`, `ShopFavorite`, `ShopSwipeLeft`, `ShopOutIntent`, `ShopInteraction`, `UserCategoryTaste`, `UserStoreTaste`, `UserFeatureTaste` |
| `purge_orphan_tryon_composites` | `tryon_orphan_grace_hours = 24` | объекты `tryon/` без ссылки из `Look.tryon_result_key` и `TryOnResult.result_key`; стоит последним из-за общего `job_timeout` |

**Предикат переписки** (`_chat_purge_predicate`, общий для текста и фото): (а) сделка `COMPLETED`/`CANCELLED`, якорь `COALESCE(receiver_confirmed_at, cancelled_at, disputed_at)` старше окна, нет открытого пост-спора и нет неразобранной жалобы с `source_deal_id` этой сделки (legal hold); или (б) сделка `AGREED` без спора, последняя активность (`max(ChatMessage.created_at)`, иначе `accepted_at`) старше окна, без неразобранной жалобы (D-142, «брошенная сделка»); или (в) сделка создана раньше `chat_hard_max_days` — без оглядки на hold.

**Вне `run_retention`:** сырьё ленты Даром (`ItemInteraction`) — `interaction_retention_days = 90`, позиции — `interaction_position_ttl_days = 14`; чистит `recompute_taste_profiles` (крон 03:20 UTC) в блоке `finally`, независимо от `feed_signals_enabled` (`workers/feed_signals.py`).

**Ретеншном не покрыты** (`retention.py` строки этих таблиц не удаляет; `user_reports` и `looks` он только читает — legal hold и ссылки на кадры): `points_transactions`, журнал кредитов примерки и платежи, `user_blocks`, `user_reports`, `user_consents` (намеренно), `telegram_links`, `events`/`event_seen`, строки `looks`.

### 10.7. Публичные формы: SmartCaptcha (D-77) и защита без неё

Сервис — `backend/app/services/captcha_service.py` (Яндекс SmartCaptcha, `GET https://smartcaptcha.yandexcloud.net/validate`; в Яндекс уходят только токен виджета и IP). Флаги: `captcha_enabled = False`, `smartcaptcha_server_key = ""` (секрет), `smartcaptcha_timeout_sec = 5.0`. Проверка активна только при включённом флаге И непустом ключе (`CaptchaService.active`). Поведение `verify`: флаг выключен или ключа нет → пропуск; нет токена → отказ; Яндекс недоступен / 5xx / битый JSON → fail-open с warning `pickup_captcha_failopen`; 4xx от Яндекса (неверный ключ) → fail-closed с error `pickup_captcha_misconfigured`. Отказ — 422 `captcha_failed`. Прод-проверка `config.py`: `CAPTCHA_ENABLED=true` при пустом ключе даёт предупреждение при загрузке (не фатально — «every token is accepted without validation»).

Где используется: форма вывоза `POST /pickup-requests` (D-78, `api/pickup.py`) и публичная реферальная заявка `POST /referrals/claim-phone` (D-132, `api/referrals.py`: honeypot `hp`, квота по IP, капча; послабления «виджет не загрузился» там нет — без токена при активной капче 422). Порядок в форме вывоза: Pydantic → honeypot (`hp_website`) или время заполнения `< _MIN_FORM_MS = 3000` мс → тихий 201 со случайным номером, без записи → дедуп по телефону за `pickup_dedup_hours = 24` (тот же номер тикета) → квоты по IP и глобальный cap → капча → запись. Путь «капча не загрузилась» (`captcha_unavailable`) разрешён только при активной капче и имеет свои окна: `pickup_ip_per_hour_no_captcha = 1` и глобальный `pickup_global_per_day_no_captcha = 20`.

### 10.8. Анти-абьюз лимиты (сводка)

Скользящие окна — `enforce` (ZSET в Valkey, отклонённая попытка бюджет не тратит); фиксированные — `enforce_fixed` (счётчик на окно без меток времени, там, где времена под `user_id` раскрыли бы псевдоним сессии); суточные корзины — счётчик `…:{UTC-день}`. Все в `backend/app/core/ratelimit.py`, если не указано иное; дефолты из `config.py`.

| Действие | Лимит | Ответ |
| --- | --- | --- |
| «Хочу забрать» (D-04) | `swipe_rate_user_per_window = 20` / 3600 с; `swipe_burst_user_per_window = 10` / 300 с; `swipe_rate_ip_per_window = 100` / 3600 с | 429 `rate_limit_exceeded` |
| Жалоба на вещь | `report_max_per_user_per_day = 20` | 429 `report_quota_exceeded` |
| Жалоба на пользователя | `report_user_max_per_day = 10` + дедуп пары 24 ч | 429 / тихий 204 |
| «Написать нам» | `feedback_max_per_day = 10` | 429 `feedback_quota_exceeded` |
| Публикация + пере-подача вещи | `items_max_uploads_per_day = 30` | 429 `upload_quota_exceeded` |
| Автоопределение вещи по фото | `vision_detect_max_per_day = 60` | 429 `vision_detect_quota_exceeded` |
| Фото в чате (D-80, `api/deals.py`) | `chat_photo_user_per_hour = 20`, `chat_photo_deal_per_day = 40`, `chat_photo_burst_per_min = 5` | 429 |
| Текст в чате | лимита в коде нет (`chat_service.post_message`) | — |
| Сигналы свайпа `/swipes/*` и лайк (`api/swipes.py`, `api/favorites.py`) | `swipe_signal_rate_per_min = 90`, `swipe_signal_rate_per_day = 3000`; действует только при `feed_signals_enabled` | 429 у `/swipes/*`; у `POST/DELETE /favorites/{id}` 429 нет — действие проходит, не пишется только след в `item_interactions` |
| Чтение ленты Даром | `feed_read_rate_per_min = 120`, `feed_read_rate_per_day = 5000` (fixed) | 429 |
| Shop: лента / действия | `shop_feed_rate_per_min = 120`, `shop_feed_rate_per_day = 5000`; `shop_action_rate_per_min = 60`, `shop_action_rate_per_day = 1500` (fixed) | 429 |
| Запрос кода входа | `auth_reqcode_ip_per_window = 15` / 3600 с на IP (`api/auth.py`) + пер-номер `sms_resend_cooldown_sec = 60`, `sms_max_requests_per_day = 3`, `sms_max_verify_attempts = 5` (`sms_service`, §18) | 429 |
| Вход в CRM | `admin_login_ip_per_window = 10` / 300 с; `admin_login_login_per_window = 10` / 900 с | 429 |
| Промокод | `promo_attempts_user_per_hour = 5`, `promo_attempts_user_per_day = 20`, `promo_attempts_subnet_per_hour = 20` (подсеть /24 или /64, `ip_bucket`); fixed-окна под MULTI + блок после серии неудач (`record_promo_failure`) | 429 |
| Регистрация пуш-токена | `push_register_per_hour = 30` (`api/push.py`) | 429 |
| Клиентские логи | 30 / 3600 с (`api/client_logs.py`, константа) | 429 |
| Батч аналитики | 200 / 3600 с fixed (`api/analytics.py`, константа) | 429 |
| Форма вывоза (D-78) | `pickup_ip_burst_per_window = 1` / `pickup_ip_burst_window_sec = 300`; `pickup_ip_per_day = 3`; `pickup_global_per_day = 200` | 429 |

IP для оконных ключей берётся через `client_ip` (`ratelimit.py`): при `trust_proxy_headers = True` — последний хоп `X-Forwarded-For`, иначе `request.client.host`. Дефолт `trust_proxy_headers = False`; при выключенном флаге в проде `config.py` пишет предупреждение, но старт не блокирует (докстринг `client_ip`).

### 10.9. Явное закрытие частых галлюцинаций

- **Автобана по числу жалоб нет** — ни на человека, ни на вещь. Три разных репортёра вещи запускают только перепроверку нейромодулем; жалобы на человека разбирает модератор.
- **Блокировка не отменяет сделку и не размораживает баллы**: чат и живая сделка продолжаются.
- **Бан не выкидывает из приложения**: вход, лента и чат остаются; отнимаются действия за `ActiveUser` (§10.3).
- **Удаление аккаунта мягкое**: строка `users` не удаляется никогда, телефон через 30 дней становится `pseudo:…`, через 365 — `purged:{id}`.
- **Отдельного согласия на пуши нет** с 2026-08-31 (D-131): доставку гейтит `trans_border_consent`. `tryon_consent` тоже не гейт (D-46).
- **Экрана «Настройки согласий» в приложении нет**; отзыв — письмом или удалением аккаунта.
- **Капча по умолчанию выключена** (`captcha_enabled = False`); включена ли на проде, по коду не установить.

## 11. Офлайн-события (анонсы свопов)

> Решение-источник: D-49. Событие (`Event`) — анонс офлайн-свопа, который создаёт только модератор из CRM; пользователь его не создаёт и не записывается на него (RSVP нет). Это единственная сущность, где адрес показывается точно, без обфускации D-43: площадка публичная и курируется командой (`backend/app/models/event.py`, докстринг; `EventStatus` в `models/enums.py`).

### 11.1. Модель `Event` (таблица `events`)

`backend/app/models/event.py`; `id` (BigInteger PK) и `created_at` — из `IdCreatedMixin`.

| Поле | Тип / ограничение | Назначение |
| --- | --- | --- |
| `title` | String(120), NOT NULL | название; на входе 1..`EVENT_TITLE_MAX = 120` после trim (`schemas/event.py`, `_required` в `api/events.py`) |
| `description` | String(2000), nullable | до `EVENT_DESCRIPTION_MAX = 2000`; пустая строка → NULL |
| `city` | String(80), индекс, NOT NULL | таргет; на входе 1..80 (`_CITY_MAX`). Бэкенд не сверяет город со списком `SUPPORTED_CITIES`; CRM выбирает его из `GET /geo/cities` (`frontend-admin/src/api/events.ts`). Несовпадение с `User.city` = анонс никому не виден |
| `address` | String(300), NOT NULL | точный публичный адрес, 1..`EVENT_ADDRESS_MAX = 300` |
| `lat`, `lon` | Float, NOT NULL | координаты площадки (маршрут) |
| `starts_at` | timestamptz, NOT NULL | начало; сортировка активных |
| `ends_at` | timestamptz, индекс, NOT NULL | конец; фильтр `ends_at > now()` в выдаче |
| `cover_image` | String(500), nullable | S3-ключ обложки; NULL → клиент рисует шаблон |
| `status` | enum `event_status`, default и server_default `DRAFT`, индекс | §11.2 |
| `published_at`, `cancelled_at` | timestamptz, nullable | штампы переходов |
| `created_by` | FK `users.id`, `SET NULL`, nullable | модератор-автор |
| `updated_at` | timestamptz, `server_default now()`, `onupdate now()` | роутеры делают `session.refresh(event)` перед ответом |

Составной индекс `ix_events_active (status, city, ends_at)` под запрос активных.

**`EventSeen`** (таблица `event_seen`): составной PK `(user_id, event_id)`, оба FK `ON DELETE CASCADE`, `seen_at` (`server_default now()`). Серверный источник правды «полноэкранный первый показ или плашка»: переживает переустановку и второй телефон. PK служит и ключом идемпотентности вставки, и индексом «что видел пользователь».

### 11.2. Статусы `EventStatus`

`DRAFT`, `PUBLISHED`, `ENDED`, `CANCELLED` (`models/enums.py`).

```text
DRAFT ──publish──▶ PUBLISHED ──(крон: ends_at ≤ now)──▶ ENDED      (terminal)
  │                    └──────────cancel───────────▶ CANCELLED   (terminal)
  └──────────────────────cancel────────────────────▶ CANCELLED   (terminal)
DRAFT ──delete──▶ (строка удалена)
```

Обратных переходов нет; повторный своп — новый черновик. Переходы берут `SELECT … FOR UPDATE` (`_locked` в `backend/app/services/event_service.py`), так что две вкладки CRM сериализуются и проигравшая получает 422.

| Операция | Откуда | Ошибки |
| --- | --- | --- |
| `create_event` | → `DRAFT` | 422 `invalid_event_dates` (`starts_at >= ends_at`); 422 `invalid_title` / `invalid_city` / `invalid_address` (длина), `description_too_long` |
| `publish_event` | `DRAFT` → `PUBLISHED`, `published_at = now` | 422 `already_published`; 422 `event_locked` (не черновик); 422 `event_already_ended` (`ends_at <= now`) |
| `update_event` | `DRAFT` или `PUBLISHED` | 422 `event_locked` (терминальное); 422 `event_city_locked` (смена города у опубликованного — «отмени и создай заново», QS-L15); 422 `invalid_event_dates` |
| `cancel_event` | `DRAFT` / `PUBLISHED` → `CANCELLED`, `cancelled_at = now` | 422 `event_locked`; возвращает id видевших |
| `delete_event` | только `DRAFT`, физическое удаление | 422 `use_cancel_instead`; 404 `not_found` |

`update_event` меняет только переданные (не-None) поля и никогда не сбрасывает seen-состояние. Правка полей `_MATERIAL_FIELDS = {starts_at, ends_at, address, lat, lon}` у опубликованного события возвращает `material = True` → роутер уведомляет видевших (§11.5). Смена названия, описания, обложки — молча.

### 11.3. Видимость и выдача

- Публично достижимы только `_VISIBLE = (PUBLISHED, ENDED)`. `DRAFT`/`CANCELLED`/несуществующий id → одинаковый 404 «Событие не найдено.» (`get_event_detail`, `mark_seen`).
- `list_active_for_user`: `status = PUBLISHED AND city = user.city AND ends_at > now()`, сортировка `starts_at ASC`, у каждого — флаг `seen` (`EXISTS` по `EventSeen`). Нет `User.city` → `[]`. Фильтр по `ends_at` не зависит от крона: прошедшее событие не попадёт в выдачу, даже если крон отстал.
- `User.city` для пользователя без геолокации ставится ручным выбором города (`PATCH /users/me` с `district` синхронно пишет `city`, D-49, `api/users.py`).
- `mark_seen`: `INSERT … ON CONFLICT DO NOTHING RETURNING`; при первой вставке — аналитическое событие `event_seen` с `event_id` (D-60), повторы не считаются.

### 11.4. Крон авто-завершения

`run_event_sweep` (`backend/app/workers/events_expiry.py`), ARQ-крон каждые 5 минут (`workers/worker.py`: `minute=set(range(0, 60, 5))`). `event_service.sweep_ended`: `UPDATE events SET status = ENDED WHERE status = PUBLISHED AND ends_at <= now() RETURNING id` (идемпотентно по предикату), затем для каждого — `seen_user_ids` и WS `event:ended` каждому видевшему. Пуша нет. Флип статуса — надёжная часть, WS — best-effort через Valkey (воркер своих сокетов не держит, §12.1).

### 11.5. HTTP и уведомления

Два роутера в `backend/app/api/events.py`.

**Пользовательские** (`/events`, `CurrentUser`):

| Метод и путь | Ответ | Примечание |
| --- | --- | --- |
| `GET /events/active` | `list[EventCard]` | §11.3 |
| `GET /events/{event_id}` | `EventDetail` | только `PUBLISHED`/`ENDED`; seen не ставит |
| `POST /events/{event_id}/seen` | 204 | идемпотентно |

**Админские** (`/admin`, `ModeratorUser`; создание и правка — multipart `Form`, обложка — `File` `cover`):

| Метод и путь | Ответ | WS | Пуш |
| --- | --- | --- | --- |
| `POST /admin/events` | `EventAdminRead`, 201 | — | — |
| `PATCH /admin/events/{id}` | `EventAdminRead` | `event:updated` видевшим, только при материальной правке опубликованного | `event:updated` видевшим, `dedup = updated_at.isoformat()` |
| `POST /admin/events/{id}/publish` | `EventAdminRead` | `event:published` всем неудалённым пользователям с `User.city = event.city` (`city_user_ids`) | нет |
| `POST /admin/events/{id}/cancel` | `EventAdminRead` | `event:cancelled` видевшим | `event:cancelled` видевшим |
| `DELETE /admin/events/{id}` | 204 | — | — |
| `GET /admin/events` | `list[EventAdminRead]` | фильтр `status`, `page`/`limit` (limit зажат 1..50), `ORDER BY id DESC` | — |
| `GET /admin/events/{id}` | `EventAdminRead` | любой статус | — |

Кадр WS — `{"type": "event:…", "event_id": N}`. Пуш `event:published` не отправляется: анонс относится к категории «Подборки», которой в релизе 1 пушей нет (комментарий в `patch_event`). Получателей пуша ограничивает `push_max_recipients = 1000` (§12.3).

**Обложка** (`_store_cover`): `cover.read()`, при размере больше `max_photo_bytes = 8 МБ` → 422 `photo_too_large`; затем `process_image_async` (EXIF-strip + resize до `image_max_dimension = 1200`) и загрузка в S3 с префиксом `events`. Даты из `Form` приводятся к tz-aware UTC (`_as_utc`: наивные считаются UTC).

### 11.6. Контракт

`backend/app/schemas/event.py` (зеркало — `mobile/src/types/event.ts`). Моделей тела запроса нет — поля приходят формой.

- `EventCard`: `id`, `title`, `cover_image_url`, `city`, `starts_at`, `ends_at`, `seen`.
- `EventDetail`: `id`, `title`, `description`, `city`, `address`, `lat`, `lon`, `starts_at`, `ends_at`, `cover_image_url`, `status`.
- `EventAdminRead`: всё из `EventDetail` + `published_at`, `cancelled_at`, `created_by`, `created_at`, `updated_at`.

`cover_image_url` — presigned-URL, собранный в роутере; сырой ключ наружу не уходит.

### 11.7. Показ в приложении

**Стор** `mobile/src/store/events.ts` (zustand): `active[]` (ближайшее первым), `current` (оверлей на экране), очередь непоказанных оверлеев `MAX_QUEUE = 3`; `presentedThisSession` (Set) закрывает окно между показом и `seen = true` в следующем ответе `/active`. Seen — серверный.

**Плашка** `mobile/src/components/events/EventBanner.tsx`: однострочная строка в собственном слоте ленты, фон `color.accentTint`, текст `title · formatEventShort(starts_at)`, тап → `EventDetail`. Смонтирована в двух лентах: Даром (`screens/feed/FeedScreen.tsx`) и Shop (`screens/shop/ShopFeedScreen.tsx`). На маунте и при возврате приложения на передний план вызывает `refresh(true)` — это единственный путь, который ставит непросмотренные события в очередь полноэкранного показа.

**Полноэкранный показ** `mobile/src/components/events/EventAnnouncementHost.tsx`, смонтирован один раз рядом с `RootNavigator` (`App.tsx`), навигация через `navigationRef`. Показывается один раз на событие и только на переднем плане; уступает открытому анонсу образа дня (D-125, `useDailyLookPromo`), ждёт его закрытия. В момент показа — `haptics.arrive()` и `POST /events/{id}/seen` (fire-and-forget). Содержимое: плашка «Офлайн-своп поблизости», Lottie-велосипед (`assets/lottie/event-bike.json`, при reduce-motion — статичный кадр), название, город, время (`formatEventWhen`), кнопка «Подробнее» → `EventDetail`. Закрытие — тап по фону или крестик.

**Экран деталей** `mobile/src/screens/events/EventDetailScreen.tsx`: `getEvent(id)`; 404 → пустое состояние «Событие недоступно». Показывает героя, заголовок, «Организатор — команда SWAP» (или «Событие завершилось» при `ENDED`), время, город, точный адрес, описание. Кнопки: «Проложить маршрут» — `https://yandex.ru/maps/?rtext=~{lat},{lon}&rtt=auto` (открывает приложение Яндекс Карт, если установлено, иначе веб), «Добавить в календарь» — шаблон Google Calendar (единственное напоминание, нативного календаря нет). У завершённого кнопок нет.

**WS** (`mobile/src/ws/useRealtime.ts`): `event:published` / `event:updated` → `useEvents.refresh(false)` (обновляет только плашку; оверлей из WS не поднимается); `event:cancelled` / `event:ended` → `removeEvent(event_id)`.

**Пуш** `event:updated` / `event:cancelled`: канал Android `items` («Моя одежда»), тап → карточка события по `entity_id` (`lib/pushRouting.ts`, `routeForPush`).

**CRM:** страницы `frontend-admin/src/pages/EventsPage.vue` (`/events`) и `EventFormPage.vue` (`/events/new`, `/events/:id`), город — выпадающий список из `GET /geo/cities`.

### 11.8. Явное закрытие частых галлюцинаций

- Пользовательских событий нет; записи/RSVP и счётчика участников нет.
- Анонс адресуется только по совпадению `User.city`, без радиуса и без районов.
- При публикации пуша нет — только WS тем, кто онлайн; остальные увидят анонс при следующем открытии ленты.
- Правка города у опубликованного события запрещена (422 `event_city_locked`).

## 12. Уведомления: WebSocket, пуши, Telegram-бот

Три независимых канала. **WebSocket** — realtime внутри открытого приложения, «нудж»: источник правды всегда REST. **Пуши** FCM/APNs (D-129) — дублёр для закрытого приложения, обезличенный конверт. **Telegram-бот** — касса примерок, код входа и служебные сигналы оператору; о сделках и модерации бот не пишет. Сквозное правило: доставка best-effort, её сбой не откатывает БД-переход (уведомления шлются после коммита). Пуш (`push_service.notify`), бот, `ops_notify` и WS-публикация `manager.send_to_user` исключений наружу не выпускают: сбой публикации в Valkey пишется в лог `swap.ws` (тип события и тип ошибки, без содержимого), а запрос отвечает успехом (правка 2026-09-30; до неё недоступный Valkey возвращал ошибку уже после коммита).

### 12.1. WebSocket: эндпоинт, аутентификация, доставка

**Эндпоинт** `GET /ws` (`backend/app/api/ws.py`, подключён в `main.py` через `ws_api.router`).

- **Токен.** Предпочтительно в `Sec-WebSocket-Protocol`: клиент предлагает `['bearer', <jwt>]`, сервер вынимает jwt и эхом отвечает сабпротоколом `bearer` (QS-M9: токен не попадает в access-логи). Запасной путь — query `?token=…`. Проверяется как access-токен (`decode_token(token, "access")`).
- **Ревалидация аккаунта** на рукопожатии (QS-L5): нет пользователя, `deleted_at` стоит, `banned_until > now`, или это строка оператора CRM (`admin:*`) → `close(4001)`. Невалидный/отсутствующий токен → тоже 4001.
- **Входящие фреймы игнорируются** (`receive_text()` только держит сокет открытым). Серверного heartbeat в коде нет.

**Комнаты** — только персональные `user:{id}` в памяти процесса (`backend/app/ws/manager.py`, `ConnectionManager._rooms: dict[user_id, set[WebSocket]]`); у одного пользователя может быть несколько сокетов. Примитива подписки на сделку (`deal:{id}`) нет: события сделки и чата отправляются каждому участнику в его личную комнату.

**Межпроцессная доставка.** `send_to_user(user_id, message)` при настроенном издателе публикует `{"u": user_id, "m": message}` в Valkey-канал `ws:fanout`; каждый web-процесс в lifespan запускает `manager.run_fanout(redis)` (подписка) и доставляет своим живым сокетам (`_deliver_local`, мёртвые сокеты удаляются). Издатель ставится в lifespan API (`main.py`) и в `on_startup` воркера (`workers/worker.py`: воркер только публикует, своих сокетов не держит). Без издателя (тесты, однопроцессный дев) — прямая локальная доставка. Гарантий доставки нет: офлайн-получатель событие теряет, клиент досинхронизируется REST-запросами.

**Клиент** (`mobile/src/ws/socket.ts`): один сокет на `{EXPO_PUBLIC_API_URL → ws}/ws`, токен сабпротоколом. Переподключение с экспоненциальной задержкой `min(30 с, 3 с · 2^attempts)`, сброс счётчика на `onopen`. Перед каждой повторной попыткой `ensureFresh()` обновляет access-токен тем же одиночным рефрешем, что REST (B-79); токен читается из стора в момент подключения. Битые фреймы игнорируются. Хук `useRealtime` (`mobile/src/ws/useRealtime.ts`) смонтирован в обоих вариантах таб-навигатора (`TabNavigatorClassic.tsx`, `TabNavigatorFloating.tsx`); при запуске эффекта (вход или смена access-токена в сторе) вызывает `GET /deals/incoming` и `reconcile`, чтобы подтянуть заявки, пришедшие офлайн; переподключение по бэкоффу этот запрос не повторяет. Дополнительные слушатели `onWsMessage` — в `components/wardrobe/LookTryOnSheet.tsx` и `components/wardrobe/TodayStrip.tsx` (события примерки).

### 12.2. Каталог WS-событий

Все имена — из кода отправителей. «Пуш» — есть ли для того же факта пуш (§12.3) и кому. «Клиент» — обработчик в мобилке.

**Сделки**

| Событие | Кому | Откуда | Поля кадра | Пуш | Клиент |
| --- | --- | --- | --- | --- | --- |
| `deal:requested` | отдающей | `POST /items/{id}/request` (`api/items.py`) | `deal_id`, `item_id`, `item_title`, `created_at`, `requester {id, name, avatar_url, rating, deal_count}` | отдающей | очередь accept-карточек, тост «Хотят забрать «…»» (или «Есть новые заявки…»), `haptics.arrive`, `bumpList` |
| `deal:accepted` | получателю | `POST /deals/{id}/accept` | `deal_id`, `item_id` | получателю | церемония `chosen` (#37), `bumpList` |
| `deal:declined` | получателю | `POST /deals/{id}/decline` | `deal_id`, `item_id`, `item_title` | получателю | тост с названием вещи |
| `deal:cancelled` | отдающей | `POST /deals/{id}/withdraw` (только реальный переход) | `deal_id`, `item_id`, `reason: "RECEIVER_WITHDRAW"` | отдающей | `dismiss` карточки, статус, `refreshPoints` |
| `deal:cancelled` | обоим, с `role` | `POST /deals/{id}/cancel` | `deal_id`, `item_id`, `role` | второй стороне | то же |
| `deal:cancelled` | обоим | крон T1c (`workers/deal_timeout.py`) | `deal_id`, `item_id` | обоим | то же |
| `deal:cancelled` | получателям живых сделок вещи | снятие вещи хозяйкой `DELETE /items/{id}` и модератором `POST /admin/moderation/items/{id}/takedown` | `item_id` (без `deal_id`) | получателям, `entity_id = 0`, `dedup = item:{id}` | то же |
| `deal:giver_confirmed` | обоим, с `role` | `POST /deals/{id}/giver-confirm` | `deal_id`, `item_id`, `role` | получателю | статус `GIVER_CONFIRMED` |
| `deal:completed` | обоим, с `role`; отдающей ещё `credit` | `POST /deals/{id}/receiver-confirm`; крон T6; `POST /admin/deals/{id}/resolve` с исходом в пользу отдающей | `deal_id`, `item_id`, `role`, `credit` (отдающей) | receiver-confirm — только отдающей; T6 и админ — обоим | статус, `refreshPoints`; отдающей — церемония `itemHome` с `credit` (#13), получателю тост «Сделка завершена.» |
| `deal:disputed` | обоим, с `role` | `POST /deals/{id}/dispute` | `deal_id`, `item_id`, `role` | нет (`push_to=[]`) | статус, тост «Открыт спор…» |
| `deal:resolved` | обоим | `POST /admin/deals/{id}/resolve`, исход не `COMPLETED` | `deal_id`, `item_id` | обоим | обработчика нет |
| `deal:post_disputed` | отдающей | `POST /deals/{id}/post-dispute` (D-59) | `deal_id`, `item_id` | нет | обработчика нет |
| `deal:post_dispute_resolved` | обоим | `POST /admin/deals/{id}/post-dispute/resolve` | `deal_id`, `item_id`, `outcome` (`REJECTED`/`FRAUD_CONFIRMED`) | обоим | `refreshPoints`, `bumpList`, тост по `msg.role`; поля `role` в кадре нет, поэтому клиент всегда уходит в ветку «Модератор рассмотрел спор по сделке.» |
| `deal:reminder` | получателю (лестница после «Я отдала») / обоим (AGREED) | крон `run_deal_timeouts` | `deal_id`, `timepoint`, `text` (название вещи — на ступенях 24/71 ч после «Я отдала», на AGREED-24 и в суточной фазе; ступени 4/48 и AGREED-60 без него) | частично, §12.3 | `pushReminder` в чат-мост |
| `deal:message` | обоим участникам | `POST /deals/{id}/chat`, `POST /deals/{id}/chat/photo` | `deal_id`, `message` (`ChatMessageRead`) | не-отправителю, §12.3 | `pushMessage`; если открыт не этот чат — счётчик непрочитанного, тост «Новое сообщение в сделке» без текста, `haptics.arrive` |
| `deal:read` | второй стороне сделки | `POST /deals/{id}/chat/read`, только при сдвиге знака и только в статусах с видимым партнёром | `deal_id`, `read_up_to` | нет | `pushRead`; открытый чат делает галки двойными, без тоста и вибрации (D-174) |

`deal:request_expiring` существует только как пуш, WS-кадра нет.

**Вещи**

| Событие | Кому | Откуда | Поля | Пуш | Клиент |
| --- | --- | --- | --- | --- | --- |
| `item:moderated` | владелице | воркер модерации (`moderation_service`), ручные approve/reject, takedown, restore (`api/admin.py`) | `item_id`, `status`; для `ACTIVE` — `price_points`, `condition`; для `REJECTED` — `rejected_reason`, `reason_code`, `clarify_options`, `suggested_group`, `mismatch_kind`, `suggested_category_key` и др. | `item:moderated:active` / `:rejected` / `:needs_review` (restore — без пуша) | обработчика в `useRealtime` нет; экраны обновляются рефетчем по фокусу |
| `item:available` | всем, у кого вещь в избранном | decline, withdraw, cancel, крон T1c | `item_id` | нет | `bumpFavorites`, тост «Вещь снова доступна — успей забрать.» |
| `item:watched` | владелице | первый лайк вещи (`POST /favorites/{item_id}`), разово на 7 суток (`watched:{item_id}`, `_WATCHED_GUARD_TTL = 604800`) | `item_id` | только если у владелицы ≤ `_WATCHED_PUSH_MAX_ACTIVE = 3` вещей `ACTIVE` | тост «Кто-то присматривается к твоей вещи 👀», `haptics.arrive` |
| `item:withdrawn` | всем, у кого вещь в избранном | `DELETE /items/{id}`, takedown | `item_id` | нет | обработчика нет |

`item:handoff_offer` (off-ramp D-51) в коде больше не существует — снято вместе с off-ramp.

**Офлайн-события** — `event:published`, `event:updated`, `event:cancelled`, `event:ended`, кадр `{type, event_id}`; кому и когда — §11.5, §11.4.

**Касса и примерка**

| Событие | Кому | Откуда | Поля | Пуш | Клиент |
| --- | --- | --- | --- | --- | --- |
| `billing:credited` | плательщику | вебхук ЮKassa `/billing/webhook/{secret}` (`api/billing.py`), крон сверки `reconcile_payments` (`workers/billing_reconcile.py`) | `credits`, `balance`, `wallet` (`tryon`/`look`) | только если бот не может написать (§12.4) | тост «Зачислено N примерок/образов ✅», обновление баланса |
| `billing:refunded` | плательщику | те же | `credits`, `balance`, `wallet` | нет, бот тоже молчит | только обновление баланса |
| `look:tryon_step` | владельцу образа | воркер `run_look_tryon` (`workers/look_tryon.py`) | `look_id`, `step`, `total`, `slot` | нет | прогресс в `LookTryOnSheet` |
| `look:tryon_done` / `look:tryon_partial` | он же | тот же | `look_id`, `result_url`, `steps_done`, `total`, `failed_slot`, `remaining` | да | `LookTryOnSheet`, `TodayStrip` |
| `look:tryon_failed` | он же | тот же | `look_id`, `slot` | да | то же |

**Обращения** — `feedback:replied` автору: `feedback_id`, `reply_id` (`api/admin.py`, `reply_feedback`); пуш да; клиент — `useFeedbackUnread.onReplied()` (§12.5).

### 12.3. Пуши (D-129, D-131)

#### 12.3.1. Где и когда отправляются

Отдельной очереди или ARQ-задачи для пушей нет. `push_service.notify(...)` (`backend/app/services/push_service.py`) вызывается и ожидается (`await`) прямо в том процессе, где случилось событие: в HTTP-обработчике API для действий пользователей и модераторов (заявка, чат, приём, анонс…) и в воркере ARQ для событий воркера (крон `run_deal_timeouts`, задача `run_look_tryon`, модерация `moderate_item`). У фанаута есть общий бюджет на событие `push_fanout_budget_sec = 12.0` с и параллельность `push_concurrency = 8`, после бюджета незавершённые отправки отменяются (`push_send:budget_exceeded`). `notify` никогда не бросает исключение.

#### 12.3.2. Конвейер гардов (`_notify`)

1. `push_provider != "live"` → ничего не шлётся; метрика `push_send:disabled` пишется не чаще раза в час на `event_type`.
2. Получателей больше `push_max_recipients = 1000` → обрезка списка, метрика `push_send:recipients_capped`.
3. Для каждого получателя в момент отправки читаются `User.city`, `User.trans_border_consent`, `User.deleted_at`: удалённый — молча пропуск; без `trans_border_consent` — пропуск, `push_send:no_consent`. Отдельного согласия на пуши нет (D-131).
4. Нет ни одного `DeviceToken` → `push_send:no_token`.
5. **Тихие часы** (`push_quiet_enabled = True`, окно `[push_quiet_start_hour = 22, push_quiet_end_hour = 9)` по местному времени): пуш **отбрасывается**, не откладывается (D-129 п. 3); метрика `push_send:quiet_hours` на каждый токен. Часовой пояс — `_CITY_TZ` в `push_service.py`: там только «Москва», «Санкт-Петербург», «Казань» → `Europe/Moscow`; любой другой город и `NULL` тоже считаются по `Europe/Moscow` (`_DEFAULT_TZ`). Для напоминаний воркер вместо сгорания гарда переставляет его до утра (`quiet_seconds_left` + 60 с, `_defer_guard` в `deal_timeout.py`); для `deal:request_expiring` переноса нет — заявка к утру уже сгорит.
6. **Идемпотентность**: Valkey-ключ `push:sent:{event_type}:{entity_id}:{dedup or '-'}:{uid}`, сначала `SET NX EX 120` («в полёте»), после успешной доставки продлевается до `push_dedup_ttl_sec = 86400`, при неудаче снимается. Недоступный Valkey → считаем «не отправлялось» (дубль лучше молчания). Метрика `push_send:duplicate`.
7. **Частотный потолок** (только чат, `rate_limit=True`): 1 пуш на (`event_type`, сделку, получателя) за `push_chat_min_interval_sec = 60` с → `push_send:rate_limited`.
8. **Отправка** по всем токенам получателя; успех хотя бы по одному = доставлено. Исходы: `push_send:sent`, `push_send:provider_error`, `push_send:no_transport` (нет кред под платформу), `push_token:pruned` (токен мёртв → строка удаляется по значению токена).

Метрики пишутся одной короткой транзакцией в `analytics_events` в конце фанаута (`_Metrics.flush`).

#### 12.3.3. Транспорт (`backend/app/services/push.py`)

Провайдер выбирается по платформе токена: `fcm`/`android` → `FcmPushProvider` (FCM HTTP v1, OAuth2 по сервис-аккаунту, JWT RS256 подписывается вручную), `ios` → `ApnsPushProvider` (HTTP/2 прямо в `api.push.apple.com` или sandbox при `push_apns_use_sandbox`, провайдерский JWT ES256 по `.p8`, переподписывается каждые 50 мин). `push_provider != "live"` → `NoopPushProvider`; `live`, но транспорта под платформу нет (креды не заданы) → `NoTransportProvider` (исход «ошибка», не «доставлено»). Зависимости — `pyjwt[crypto]` + `httpx[http2]`, без `google-auth`/`firebase-admin`/`aioapns`/Expo Push. HTTP-клиент долгоживущий на процесс (`egress.push_client`), через KZ-прокси только при `push_via_proxy = True` (дефолт `False`); закрывается на shutdown API и воркера (`aclose_providers`).

Параметры (`config.py`): `push_provider = "noop"` (`noop` | `live`), `push_fcm_project_id`, `push_fcm_service_account_json` (секрет, JSON одной строкой), `push_apns_key_p8` (секрет, PEM), `push_apns_key_id`, `push_apns_team_id`, `push_apns_topic`, `push_timeout_sec = 5.0`, `push_retry_max = 1` (ретраев сверх первой попытки, задержка `push_retry_backoff_sec = 0.5` × номер попытки; ретраятся 408/429/5xx и протухший токен доступа), `push_ttl_sec = 3600`. Прод-проверка: значение не из `noop`/`live` — старт падает; `live` требует хотя бы один полностью настроенный транспорт и ни одного наполовину (проверяется содержимое кред: PEM, поля сервис-аккаунта).

**Конверт** — `PushPayload` с `extra="forbid"`: `event_type`, `entity_id` (id сделки/вещи/образа/события/обращения; `0` = сущности нет), `title`, `body`. Мёртвые токены: FCM 404 / `UNREGISTERED` / `SENDER_ID_MISMATCH`; APNs 410 / `BadDeviceToken` / `Unregistered` / `DeviceTokenNotForTopic`.

- **FCM** — data-сообщение: `data {event_type, entity_id, channelId, tag, title?, message?}`, `android {priority: high, collapse_key, ttl}`.
- **APNs** — при наличии текста `aps {alert {title, body}, sound: default, thread-id, interruption-level: active}`, заголовки `apns-push-type: alert`, `apns-priority: 10`; без текста — `content-available: 1`, `background`, приоритет 5. `apns-expiration = now + push_ttl_sec`, `apns-collapse-id`. Рядом с `aps` — `event_type`, `entity_id`.
- Ключ схлопывания — `"{event_type}:{entity_id}"` (≤ 64 байт, `collapse_id`): разные события одной сделки друг друга в шторке не заменяют.

**Текст.** `push_copy_mode = "alert"` (дефолт, D-129 п. 4): `title`/`body` — константа из `backend/app/services/push_copy.py` по `event_type`, без подстановок (юридический инвариант: ни имени, ни названия вещи, ни текста сообщения); незнакомый тип → «SWAP» / «Есть что-то новое. Открой приложение.». Режим `"data"` шлёт конверт без текста (уведомление на устройствах не показывается). Серверные тексты — ручное зеркало `mobile/src/lib/pushCopy.ts`.

#### 12.3.4. Каталог пушей (22 типа из `push_copy.py`) и каналы Android

Канал задаёт сервер (`_CHANNEL_BY_PREFIX`): `deal:message` и `feedback:*` → `chat`; прочие `deal:*` → `deal`; `item:*` и `event:*` → `items`; `look:*` и `billing:*` → `billing`; иначе `deal`. Каналы создаёт клиент (`mobile/src/lib/pushChannels.ts`) до получения токена: `deal` «Сделки» (HIGH), `chat` «Сообщения» (HIGH), `items` «Моя одежда» (DEFAULT), `billing` «Примерка» (DEFAULT). Канала «Подборки» (`discovery`) нет намеренно.

| `event_type` | Заголовок | Кому и когда |
| --- | --- | --- |
| `deal:requested` | Хотят забрать | отдающей, на заявку |
| `deal:accepted` | Тебе отдают вещь | получателю, на приём |
| `deal:declined` | Заявку отклонили | получателю, на отказ |
| `deal:giver_confirmed` | Дело за тобой | получателю, на «Я отдала» |
| `deal:completed` | Вещь дошла | отдающей на «Я забрала»; обоим — T6 и решение спора в пользу отдающей |
| `deal:cancelled` | Сделка отменилась | см. `deal:cancelled` в §12.2 |
| `deal:reminder` | Так вы встретились? | получателю на ступенях `4` и `71` ч после «Я отдала» (`_PUSH_REMINDER_TIMEPOINTS`; ступени 24/48 — только WS); обоим на ступени `60` ч после принятия и далее раз в сутки бессрочно (`_PUSH_AGREED_TIMEPOINTS`, суточная фаза D-142 с `day ≥ 3`, `dedup = agreed:day{N}`) |
| `deal:request_expiring` | Человек ждёт ответа | отдающей, когда до сгорания заявки (`deal_request_timeout_hours = 12`) меньше 1 ч; только пуш |
| `deal:resolved` | Спор рассмотрели | обоим, решение спора не в пользу отдающей |
| `deal:post_dispute_resolved` | Спор закрыт | обоим, вердикт по пост-спору |
| `deal:message` | Тебе написали | не-отправителю, `dedup = id сообщения`, `rate_limit`; не шлётся, если у получателя в этой сделке нет непрочитанных (водяной знак D-110) |
| `feedback:replied` | Мы ответили | автору обращения, `dedup = reply_id` |
| `item:moderated:active` | Вещь уже в ленте | владелице, автоматический или ручной аппрув |
| `item:moderated:rejected` | В ленту не пустили | владелице, отказ автомодерации, ручной реджект, снятие модератором |
| `item:moderated:needs_review` | Смотрим твою вещь | владелице, вещь ушла в ручную очередь |
| `item:watched` | Вещь кому-то приглянулась | см. §12.2 |
| `event:updated` | Своп переиграли | видевшим анонс, материальная правка |
| `event:cancelled` | Офлайн-свопа не будет | видевшим анонс |
| `look:tryon_done` | Образ собрался | владельцу образа |
| `look:tryon_partial` | Собралось не всё | он же |
| `look:tryon_failed` | Примерка не вышла | он же |
| `billing:credited` | Оплата прошла | плательщику, если бот выключен/не привязан/нет согласия; `entity_id = 0`, `dedup = "{wallet}:{credits}:{balance}"` |

Не пушатся: `deal:disputed` (сознательно, D-129), `deal:post_disputed`, `item:available`, `item:withdrawn`, `event:published` (категория «Подборки» не построена), `event:ended`, `billing:refunded`, `look:tryon_step`.

#### 12.3.5. Токены устройств

Модель `DeviceToken` (`backend/app/models/device_token.py`, таблица `device_tokens`): `user_id` (FK CASCADE, индекс), `token` String(500) с `UNIQUE uq_device_token_token`, `platform` String(30), `app_version` String(20) (для разбора мёртвых токенов), `updated_at`.

- `POST /push/register` → 204 (`api/push.py`, `CurrentUser`), тело `{device_token, platform, app_version?}`: `platform` ∈ `fcm` | `ios` | `rustore` (`rustore` принимается временно ради старых клиентов, транспорта под него нет); токен — `^[A-Za-z0-9_:.\-]{1,500}$` (значение попадает в путь запроса к APNs). Лимит `push_register_per_hour = 30`. Upsert **по токену**: строка переезжает к последнему вошедшему на этом телефоне. После вставки у пользователя остаются `push_max_tokens_per_user = 10` самых свежих по `updated_at`.
- `DELETE /push/register` → 204, `{device_token}`, удаляет только свой токен, идемпотентно.
- Согласие при регистрации не проверяется — только в момент отправки.
- Удаление: при удалении аккаунта сразу (`account_service`), в ретеншне для всех удалённых (`pseudonymize_phones`), по ответу провайдера о мёртвом токене (`_prune`).

#### 12.3.6. Клиент

- **Токен** — только `getDevicePushTokenAsync` (FCM registration token / APNs hex), не `getExpoPushTokenAsync` (`mobile/src/lib/registerForPush.ts`). Android шлёт платформу `fcm`. Регистрация — на холодном старте, если сессия жива, и принудительно (`force`) на каждом входе (`lib/pushRuntime.ts`); подписка на ротацию токена. Разрешение ОС не выдано → токен снимается с сервера. На выходе из аккаунта `DELETE /push/register` вызывается до `signOut` (не дольше 1,5 с, `ProfileScreen.tsx`). Выключение уведомлений в настройках телефона снимает только токен, согласие не отзывается (`lib/pushTokenSync.ts`).
- **Нативный модуль** `expo-notifications` грузится только через `lib/pushNative.ts` (`require` в try/catch): сборка без нативной части не падает, пуши в ней просто не работают.
- **Праймер** (`mobile/src/store/push.ts`, ключ SecureStore `push_primer_v2`): триггеры `first_item` (опубликовала первую вещь, роль «отдаю»), `first_request` (первая заявка, роль «беру»), `second_chance` (только после «Не сейчас», при живой сделке и не раньше чем через 30 дней), `banner` (тап по плашке, в лимит не считается). Не больше `MAX_SHOWS = 2` авто-показов; не показывается, если разрешение ОС уже `granted` или `denied`. Галки согласия в праймере нет (согласие берётся на регистрации).
- **Плашка над лентой** «уведомления не работают» (`lib/pushBanner.ts`, `components/push/PushBanner.tsx`): состояние вычисляется из разрешения ОС, ничего не запоминает, крестика нет.
- **Приём** (`lib/pushRuntime.ts`, монтируется из `App.tsx`): на переднем плане пуш не показывается (в приложении уже есть тост/бейдж по WS). Конверт разбирается `lib/pushPayload.ts` (только `event_type` и `entity_id`). Тап ведёт по `lib/pushRouting.ts`: `feedback:replied` → история обращений; `deal:*` → «Избранное», сегмент «Сделки» (не в чат: маршрут `DealChat` требует объект сделки); `item:*` → «Моя одежда»; `event:*` → карточка события по `entity_id`, без него — лента; `look:*`/`billing:*` → гардероб (при выключенном гардеробе — лента); остальное → лента. Счётчик на иконке не ведётся: сервер не кладёт `badge` в `aps`, клиент `setBadgeCountAsync` не вызывает; Android-каналы при этом созданы с `showBadge: true` (точка на иконке — на усмотрение лаунчера).

#### 12.3.7. Состояние на проде (из документов, не из кода)

По `docs/architecture/push-release-1-handoff.md` и `push-notifications-research.md` (сверены 2026-09-29): `push_send:sent` пишется только под `live`, а такие события идут с 2026-08-31; за 03–17.09 — 95 `push_send:sent` и 0 `provider_error`, есть отправки с `platform=ios` и из воркера; потери были на клиенте (37 % `no_token`, D-148). В выгрузке за 31.08–16.09 17 `push_send:sent` пришлись на 22:00–09:00 МСК при нуле `push_send:quiet_hours`, то есть в тот период тихие часы не работали ни в API, ни в воркере; текущее значение `PUSH_QUIET_ENABLED` в Coolify из кода не видно. Открыт вопрос D-129 п. 3: заморозки 6-часового окна ответа на заявку на ночь нет.

### 12.4. Telegram-бот

Бот — роут бэкенда, не отдельный сервис; один вебхук на все функции.

**Вебхук** `POST /tg/webhook/{path_secret}` (`backend/app/api/tg.py`): пускает только при совпадении `path_secret` с `tg_webhook_path_secret` и заголовка `X-Telegram-Bot-Api-Secret-Token` с `tg_webhook_header_secret` (`hmac.compare_digest`), иначе 404. Всегда отвечает 200 (иначе Telegram ретраит). Апдейт сначала получает `tg_bot_service.handle_update` (привязка, команды, кнопки), не своё — `tg_code_service.handle_update` (код входа), последнее только при `telegram_code_fallback_enabled`. Дедуп `update_id` — Valkey `tg:update:{id}`, сутки. Содержимое апдейтов не логируется.

**Конфигурация** (`config.py`): `tg_bot_token` (секрет), `tg_bot_username`, `tg_webhook_path_secret`, `tg_webhook_header_secret` — бот считается включённым только при всех четырёх (`bot_enabled`); `telegram_code_fallback_enabled = False`; `tg_ops_chat_id = ""`; `seed_notify_enabled = False`, `seed_notify_per_min = 6`; `telegram_via_proxy = True` (Bot API через KZ-прокси `egress_proxy_url`, если он задан; `egress.telegram_client`); `tryon_bot_bonus_credits = 2`.

**Привязка** (`TelegramLink`, таблица `telegram_links`: PK `user_id` FK CASCADE, `chat_id` BigInteger UNIQUE nullable, `state` `ACTIVE`/`DISABLED`/`BLOCKED`, `linked_at`, `disabled_at`, `created_at`; анти-фарм бонуса `tg_bonus_chats (chat_id PK)`):

1. `POST /users/me/telegram-consent` — согласие (§10.4.3); затем `POST /users/me/telegram-link-token` (без согласия → 403 `telegram_consent_required`; бот выключен → 503 `tg_bot_disabled`) выдаёт `https://t.me/{bot}?start=link_{token}`: токен `token_urlsafe(24)` в Valkey `tg:link:{token}` на 600 с, пауза между выдачами 30 с, не больше 10 в сутки (`_LINK_TTL_SEC`, `_LINK_COOLDOWN_SEC`, `_LINK_DAILY_CAP`).
2. `/start link_{token}` в боте → `GETDEL` токена (одноразовость); upsert `TelegramLink(ACTIVE)`; если этот `chat_id` был привязан к другому аккаунту — у того `chat_id = NULL`, `DISABLED`. Бонус `tryon_bot_bonus_credits` начисляется, только если `chat_id` новый для `tg_bonus_chats` и у пользователя бонуса ещё не было (`billing_service.grant_bot_bonus`). Просроченный токен → «Ссылка устарела…».
3. Вход по коду из Telegram (D-73) создаёт привязку сам (`link_after_login` по ключу `tg:otplink:{phone}`), но без согласия бот молчит, а бонус достаётся позже в `grant_bonus_on_consent`.
4. Отвязка: `DELETE /users/me/telegram-link` (→ `DISABLED`, `chat_id` остаётся как аудит) или `/stop` в боте. `GET /users/me/telegram-link` → `{linked, notifications_enabled}` (`notifications_enabled = User.telegram_consent`).

Каждое проактивное сообщение проверяет в момент отправки: привязка `ACTIVE` с `chat_id` И `User.telegram_consent` (`_chat_or_absence`); иначе молчание с причиной `not_linked` / `consent_off`. Ответ Telegram 403 переводит привязку в `BLOCKED` (в путях кассы).

**Что бот пишет пользователю** (все тексты без ПД):

| Сообщение | Когда | Ограничения |
| --- | --- | --- |
| «Примерки закончились 🙃 … Выбери пакет…» + кнопки пакетов | человек упёрся в нулевой баланс (например, `POST /tryon`) — `notify_no_credits` | только при включённой кассе (`billing_enabled` и `yookassa_shop_id`), не чаще 1 раза в сутки на кошелёк (`tg:nudge:{wallet}:{uid}`, `_NUDGE_TTL_SEC = 86400`); исход в аналитику `bot_nudge:{outcome}` |
| «Оплата прошла ✅ Зачислено: … Всего … на балансе: N.» + «Открыть SWAP» | зачисление платежа (вебхук ЮKassa или сверка) — `notify_credited` | если писать некуда — вместо бота пуш `billing:credited` |
| Ответы на `/balance`, `/buy` (баланс примерок вещи и образа, пакеты при включённой кассе), `/stop` | команда в боте | — |
| Кнопка `buy:{key}` → PENDING-платёж (`channel="bot"`) и url-кнопка «Оплатить N ₽» на страницу ЮKassa | нажатие | деньги двигаются только на стороне ЮKassa; удалённому аккаунту — «Аккаунт недоступен.» |

Кнопка «Открыть SWAP» ведёт на `app_open_url = "https://swapswap.ru/open"` (Telegram не пускает кастомную схему). Рассылок по расписанию нет.

**Код входа (D-73)** — `POST /auth/telegram-ticket` (лимит `auth_tgticket_ip_per_window = 60` / 3600 с на IP) выдаёт deep-link `?start=otp_{ticket}` (тикет 600 с, пауза 30 с, не больше 20 в сутки — `tg_code_service`); бот просит поделиться контактом, сверяет номер и `contact.user_id == from.id`, отправляет текущий код. До входа связка телефон ↔ chat_id живёт только в Valkey (`tg:otplink:{phone}`, TTL кода); на `POST /auth/verify` она превращается в `TelegramLink` (`link_after_login`, п. 3 привязки выше). Подробно — §18.

**Служебные уведомления оператору (D-78, D-88)** — `backend/app/services/ops_notify.py`, тот же бот. Закрытый список `OpsEvent`: `SEED_DEAL_REQUESTED` (заявка на вещь посевного аккаунта, с дедлайном ответа в МСК), `SEED_DEAL_MESSAGE` (сообщение в сделке посевного, дедуп по сделке и часу), `SEED_DEAL_DISPUTED`, `PICKUP_REQUESTED` (заявка на вывоз: номер обращения и объём; через `BackgroundTasks` после ответа), `SHOP_CATALOG_DROP` (каталог магазина просел больше чем вдвое за одно снятие, `workers/shop.py`), `TEST`. Текст собирается только из наших строк и id (имени, телефона, района контрагента и текста чата в нём нет). Адресаты — таблица `ops_notify_targets` (`OpsNotifyTarget`: `kind` `MODERATOR` — чат берётся из живой привязки модератора с `telegram_consent`, или `CHAT` — служебная группа; `enabled`, `last_sent_at`, `last_error`, `last_error_at`), управляются из CRM: `GET/POST /admin/notify-targets`, `PATCH /admin/notify-targets/{id}`, `GET /admin/notify-targets/candidates`, `POST /admin/notify-targets/test` (`ModeratorUser`); `DELETE /admin/notify-targets/{id}` — только `SuperAdminUser`. Таблица адресатов читается только при `seed_notify_enabled = True`; при выключенном флаге сигналы по посевным не шлются вовсе, а `PICKUP_REQUESTED`, `SHOP_CATALOG_DROP` идут в `tg_ops_chat_id`; при включённом флаге без включённых целей — тоже фолбэк в `tg_ops_chat_id`. Без `bot_enabled` не шлётся ничего. Дедуп события 24 ч (`opsnotify:{event}:{entity}`), потолок `seed_notify_per_min = 6` на цель в минуту.

### 12.5. «Написать нам» и ответы команды (D-72, D-128)

- **Обращение**: `POST /feedback` → 201 (`api/feedback.py`, `CurrentUser`), тело `{kind, text, app_version?, platform?}`: `kind` ∈ `BUG` / `WISH` / `OTHER`, `text` 1..2000 после trim, `app_version` ≤ 40. Квота `feedback_max_per_day = 10` (429 `feedback_quota_exceeded`) — только на создание. Модель `Feedback` (таблица `feedback`): `status` `NEW → SEEN → DONE` (только вперёд), `seen_at`, `resolved_at`, `user_read_up_to` (id последнего прочитанного ответа). Текст не логируется.
- **Ответ** модератора: `POST /admin/feedback/{id}/reply` (`FeedbackReplyIn.text` 1..2000) → строка `FeedbackReply` (`feedback_id` FK CASCADE, `author_id` FK SET NULL), статус `NEW` → `SEEN` в той же транзакции, запись в журнал модератора (D-113). Ответов на одно обращение может быть несколько; пользователь на них не отвечает (канал односторонний). После коммита — WS `feedback:replied {feedback_id, reply_id}` и пуш `feedback:replied` (канал `chat`). Автор ответа в мобилку не отдаётся.
- **Чтение**: `GET /feedback` — мои обращения с ветками ответов и `has_unread_reply` (`page` 1..20000, `limit` 1..50); `POST /feedback/{id}/read` — курсор прочтения только вперёд, чужое → 404. Экраны `mobile/src/screens/feedback/FeedbackScreen.tsx`, `FeedbackComposeScreen.tsx`; точка непрочитанного — `store/feedback.ts`.
- CRM: `GET /admin/feedback` (фильтры `status`, `kind`), `POST /admin/feedback/{id}/status`.
- Ретеншн: `DONE` удаляются через `feedback_retention_days = 180` после `resolved_at` вместе с ответами (§10.6).

### 12.6. Явное закрытие частых галлюцинаций

- **Комнаты `deal:{id}` нет.** Чат сделки и все `deal:*` уходят в личные комнаты `user:{id}` обоих участников; между процессами — через Valkey pub/sub `ws:fanout`.
- **Индикатора набора и входящих команд по сокету нет.** Прочтение чата — REST `POST /deals/{id}/chat/read` (D-110); сервер → клиент о прочтении сообщает `deal:read` (D-174).
- **Пуши не ставятся в очередь ARQ.** Они отправляются синхронно в том процессе, где произошло событие: в HTTP-запросе API или внутри задачи/крона воркера.
- **RuStore Push нет** (D-129 п. 1): транспорты только FCM HTTP v1 и APNs; значение `rustore` в регистрации принимается, но никуда не доставляется. Expo Push Service не используется.
- **Тихие часы выбрасывают пуш, а не откладывают** (кроме переноса гарда напоминаний до утра).
- **В пуше нет имён, названий вещей и текста сообщений** — только `event_type`, `entity_id` и константная строка.
- **Бот не пишет пользователям о сделках, чате и модерации** — только касса (нуль баланса, зачисление), команды и код входа. События по сделкам посевных аккаунтов уходят не участникам, а оператору (D-88). Каталог уведомлений D-65 фазы 1 не построен (`docs/architecture/telegram-bot.md`).
- **Категории «Подборки» и экрана настроек уведомлений нет**; управлять можно системными каналами Android или разрешением ОС.
- **Отдельного согласия на пуши нет** — гейт `trans_border_consent` (D-131); выключение уведомлений в ОС согласие не отзывает.

---

## 13. Полная модель данных

> Источник правды — SQLAlchemy-модели в `backend/app/models/` и миграции `backend/alembic/versions/` (118 файлов). Сверено с кодом 2026-09-30. Здесь описаны только таблицы, поля, перечисления и индексы, которые реально есть в коде. Чего здесь нет, того нет в схеме.

**Размер схемы:** **64 таблицы** (все модели импортируются в `backend/app/models/__init__.py`, `Base.metadata` содержит ровно 64 таблицы) и **40 перечислений** (`StrEnum`-классы в `backend/app/models/enums.py`). Прошлая сборка раздела (2026-07-20) описывала 15 таблиц.

| Домен | Таблицы | Подраздел |
|---|---|---|
| Пользователи и согласия | `users`, `user_consents`, `user_blocks`, `user_reports` | 13.2 |
| Вещи и категории (Даром) | `categories`, `items` | 13.3 |
| Сделки, избранное, свайпы, чат (Даром) | `deals`, `favorites`, `swipe_lefts`, `chat_messages` | 13.4 |
| Баллы, промо, рефералка | `points_transactions`, `promo_codes`, `promo_campaigns`, `promo_campaign_redemptions`, `referral_links`, `referral_phone_claims`, `referrals` | 13.5 |
| Лента и сигналы | `item_features`, `item_interactions`, `user_category_taste`, `user_feature_taste`, `user_store_taste` | 13.6 |
| SWAP Shop | `shop_stores`, `shop_products`, `shop_skus`, `shop_category_map`, `shop_favorites`, `shop_swipes_left`, `shop_out_clicks`, `shop_out_intents`, `shop_interactions`, `shop_product_features`, `shop_attr_cache`, `shop_frame_batches` | 13.7 |
| Гардероб и образы | `wardrobe_items`, `wardrobe_custom_categories`, `wardrobe_drawer_prefs`, `looks`, `look_items` | 13.8 |
| Примерка и платежи | `payments`, `tryon_credits`, `tryon_results` | 13.9 |
| Уведомления и бот | `device_tokens`, `telegram_links`, `tg_bonus_chats`, `ops_notify_targets` | 13.10 |
| Офлайн-события | `events`, `event_seen` | 13.11 |
| CRM, аудит и «Деньги» | `admin_accounts`, `admin_invites`, `admin_passkeys`, `admin_audit_log`, `acquisition_spend`, `fixed_costs`, `founder_hours_log`, `money_settings`, `feature_usage`, `feature_quota_hits` | 13.12 |
| Аналитика и атрибуция | `analytics_events`, `acquisition_clicks`, `acquisition_daily` | 13.13 |
| Прочее | `feedback`, `feedback_replies`, `pickup_requests` | 13.14 |

Итого 4 + 2 + 4 + 7 + 5 + 12 + 5 + 3 + 4 + 2 + 10 + 3 + 3 = 64.

### 13.1. Общие соглашения

- **Базовый класс и mixin** (`backend/app/models/base.py`). Все модели наследуют `Base` (declarative). 51 модель из 64 наследует ещё `IdCreatedMixin`, он добавляет два поля:
  - `id` — `BigInteger`, первичный ключ;
  - `created_at` — `DateTime(timezone=True)`, `server_default = now()`, `NOT NULL`, заполняется БД.

  В таблицах ниже эти два поля не повторяются, у таких таблиц стоит пометка «mixin: `id`, `created_at`».
- **13 таблиц без mixin** (свой первичный ключ): `event_seen` (составной PK), `feature_quota_hits` (составной PK), `item_features` (PK `item_id`), `money_settings` (PK `key`), `payments` (PK `id` = `String(36)`, UUID), `shop_product_features` (PK `product_id`), `shop_attr_cache` (PK `key`), `telegram_links` (PK `user_id`), `tg_bonus_chats` (PK `chat_id`), `user_category_taste`, `user_feature_taste`, `user_store_taste` (составные PK), `wardrobe_drawer_prefs` (PK `user_id`). Классы — `backend/app/models/*.py`, строки `class …(Base)` без mixin.
- **Время — tz-aware UTC** везде (`base.py`, docstring). Исключение по типу, не по зоне: колонки `Date` (`users.last_app_seen_on`, `users.daily_look_revealed_on`, `users.daily_look_exhausted_on`, `looks.daily_on`, `acquisition_daily.day`, `acquisition_spend.spent_on`, `founder_hours_log.worked_on`, `feature_quota_hits.hit_on`) хранят календарный день; где это оговорено в коде, день московский (`user.py`, `feature_quota_hit.py`).
- **Баланс баллов не хранится колонкой нигде.** `balance(user) = Σ points_transactions.amount` (`backend/app/models/user.py`, docstring; `backend/app/models/points_transaction.py`). Так же устроен баланс примерок: `Σ tryon_credits.amount` по кошельку (`backend/app/models/tryon_credit.py`, `enums.py` → `TryonCreditType`).
- **Append-only** по docstring модели (строки не обновляются и не удаляются бизнес-логикой): `points_transactions`, `tryon_credits`, `user_consents`, `admin_audit_log`, `referrals`, `feature_usage`, `shop_out_clicks`, `item_interactions`, `shop_interactions`. Ретеншн-воркеры при этом могут физически чистить или обнулять часть строк по сроку — это оговорено у конкретных таблиц.
- **Перечисления** — `enum.StrEnum`, значение совпадает с именем, все в `backend/app/models/enums.py`. У Enum-колонки в скобках указано имя типа в PostgreSQL (`Enum(ItemStatus, name="item_status")`). Имя типа и имя класса иногда расходятся: `BgStatus` → `wardrobe_bg_status`. Значение из PG-enum удалить нельзя, поэтому мёртвые значения остаются в типах (`CHARITY_PENDING`, `AGREED_TIMEOUT`, `GDESLON`, см. 13.15). Часть «перечислимых» полей хранится строкой без PG-enum (список значений — в комментарии модели или Literal в API): `lane` в трёх таблицах вкуса (`TasteLane`, `native_enum=False`), `item_interactions.lane`, `shop_interactions.lane` (с CHECK), `shop_product_features.source` (с CHECK), `item_features.source`, `users.feed_position`, `device_tokens.platform`, `payments.channel`, `shop_frame_batches.status`, `acquisition_spend.channel`, `fixed_costs.period`, `founder_hours_log.activity`, `feature_usage.feature`, `feature_quota_hits.feature`.
- **Ссылки без FK.** Часть «связанных» полей — обычные `BigInteger` без внешнего ключа, намеренно: `points_transactions.related_*`, `analytics_events.item_id`/`deal_id`, `feature_usage.ref_id`, `looks.src_look_id`, `admin_accounts.invite_id`, `admin_audit_log.target_id`. Причины указаны у таблиц.
- **Все баллы и деньги — целые.** Баллы — `Integer`; деньги в рублях — `Integer` (`payments.amount_rub`, `fixed_costs.amount_rub`, `acquisition_spend.money_rub`), возвраты — в копейках (`payments.refunded_kop`). `Float` встречается в координатах (`lat`/`lon`), раскладке образа (`look_items.layout_*`), рейтинге и эвристиках (`users.rating`, `items.feed_score`, уверенности моделей, вкусовые агрегаты), но не в журналах.
- **ORM-связей нет.** Ни одна модель не объявляет `relationship()`: связи — только внешние ключи на уровне колонок, джойны пишутся явно в сервисах (поиск `relationship(` по `backend/app/models/` пуст).
- **`backend/app/models/lifecycle.py`** — не таблица, а `before_flush`-слушатель SQLAlchemy, который проставляет временные якоря при смене статусов вещи и сделки (13.17). Регистрируется импортом в `models/__init__.py`.

### 13.2. Пользователи и согласия

#### `users` — пользователь (`backend/app/models/user.py`)

Идентификация по телефону. Баланс баллов — не поле, а сумма журнала (docstring модели). В той же таблице живут служебные строки: посевные аккаунты (`phone = seed:{slug}`, D-86) и учётки операторов CRM (`phone = admin:{login}`, D-139, константа `ADMIN_PHONE_PREFIX`); оба формата не проходят нормализацию номера, поэтому `/auth/*` для них недостижим (`user.py`, комментарии к `ADMIN_PHONE_PREFIX` и `is_seed`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `phone` | String(80) | NOT NULL, unique, index | Телефон. 80 знаков — чтобы вместить псевдоним `pseudo:{hmac_sha256_hex}` после удаления аккаунта (D-32). Также `seed:{slug}` (D-86) и `admin:{login}` (D-139) |
| `name` | String(120) | NULL | Имя |
| `name_cases` | JSONB | NULL | Падежи имени (pytrovich, D-48): `{dative, genitive, instrumental}`. NULL, если имени нет или склонение неуверенное. Производные ПД, очищаются при удалении |
| `avatar_url` | String(500) | NULL | Аватар |
| `bio` | String(160) | NULL | «О себе» (B-04), видно участникам сделки. На API — до 120 знаков, у колонки запас 160. Очищается сразу при удалении аккаунта |
| `rating` | Float | NOT NULL, default 5.0 | Рейтинг надёжности на экране принятия заявки (D-13): `clamp(base_ratio − rating_penalty, 1.0, 5.0)`; `base_ratio = completed/denominator × 5`, знаменатель — сделки, дошедшие до AGREED; меньше 3 таких сделок — пол 4.0 |
| `rating_penalty` | Float | NOT NULL, default 0.0 | Накопленная сумма дискретных штрафов D-22 (обман −1.0, отмена −0.1/−0.05), чтобы пересчёт не стирал штраф |
| `banned_until` | DateTime(tz) | NULL | Временный бан на заявку и принятие (D-22; также бан по жалобе D-63 и ручной бан на N дней из раздела «Люди» CRM, `admin_user_service`). NULL — не забанен |
| `is_moderator` | Boolean | NOT NULL, default false | Доступ к `/admin/*` (D-24). Ставится вне приложения (сид, CLI, учётка CRM) |
| `is_seed` | Boolean | NOT NULL, default false | Посевной («сервисный») аккаунт (D-86): от его имени владелец публикует вещи с выездного расхламления. Заводится только из CRM. Флаг виден пользователю (пометка «сервисный профиль») |
| `seed_disabled_at` | DateTime(tz) | NULL | Пауза посевного аккаунта (D-86): новые токены не выдаются, публиковать нельзя, живые вещи и сделки донашиваются. Это не `deleted_at` |
| `tryon_model_key` | String(500) | NULL | S3-ключ модели для карточек образа дня: своё фото в полный рост или готовая фигура (готовые лежат под `models/`, признак выводится из ключа, отдельного флага нет) |
| `city` | String(80) | NULL | Город; поддерживаемый набор — 31 город (`services/geo.py`, `SUPPORTED_CITIES`) |
| `district` | String(120) | NULL | Район |
| `lat`, `lon` | Float | NULL | Точка профиля. Пишется только при `geo_consent` (B-08) |
| `consent_given_at` | DateTime(tz) | NULL | Денормализованный снимок последнего согласия 152-ФЗ (D-28); полный аудит — `user_consents` |
| `consent_version` | String(20) | NULL | Версия последнего согласия (денормализация) |
| `trans_border_consent` | Boolean | NOT NULL, default false | Трансграничная передача (ст. 12). Гейтит загрузку вещи (фото уходят нейромодулю, D-29), а с D-129 и доставку пушей через FCM/APNs. По умолчанию загрузка закрыта |
| `geo_consent` | Boolean | NOT NULL, default false | Геолокация (ст. 9), гейтит запись точных `lat`/`lon` (B-08). Ручной выбор района доступен без него |
| `tryon_consent` | Boolean | NOT NULL, default false | Отдельная трансграничная цель для фото тела в примерке (Цель 5, B-13/D-37). Захватывается при первом «Примерить», гейтит `POST /tryon` |
| `telegram_consent` | Boolean | NOT NULL, default false | Согласие на Telegram-канал (D-65 FR-6, D-55 PR-B2): `chat_id` и факты событий уходят в Telegram. Гейтит выдачу link-токена бота |
| `push_transborder_consent` | Boolean | NOT NULL, default false | **Мёртвое поле** (D-129, 2026-08-31): все трансграничные цели сведены в одну галку, доставку пушей гейтит `trans_border_consent`. Читать запрещено; миграция `b8e4f1a37c29` выравнивает его по `trans_border_consent`. Колонку снесут отдельной уборкой |
| `taste_profile_opt_in` | Boolean | NOT NULL, default false | **Мёртвое поле** (D-127): профиль вкуса строится всем по договорному основанию, поле никто не читает |
| `wardrobe_tryon_used` | Integer | NOT NULL, default 0 | Сколько бесплатных примерок **образа** потрачено (D-66 §4.1; лимит — env `WARDROBE_TRYON_FREE_LOOKS`). Промо-примерки его не трогают |
| `sms_sent` | Integer | NOT NULL, default 0 | Сколько кодов входа оплачено за человека (D-136, с 2026-09-07; у старых строк 0, отчёт берёт минимум 1) |
| `acq_source`, `acq_medium`, `acq_campaign`, `acq_content` | String(64) | NULL | Атрибуция регистрации: UTM последнего клика «скачать» с того же IP на лендинге в окне 72 ч (`acquisition_clicks`). Штампуется один раз при создании. NULL — источник не опознан |
| `acq_term` | String(128) | NULL | Ключевая фраза кампании (`{keyword}` Директа), P2.1. Рекламного `click_id` в `users` сознательно нет |
| `last_platform` | String(10) | NULL | Платформа последней активности (`android`/`ios`), пишет `/analytics/batch` |
| `last_app_version` | String(20) | NULL | runtimeVersion нативной сборки (D-161) |
| `last_update_id` | String(36) | NULL | UUID OTA-бандла поверх сборки; NULL при заполненной версии — встроенный бандл (D-161) |
| `last_update_created_at` | DateTime(tz) | NULL | Когда опубликован этот OTA (D-161) |
| `last_app_seen_on` | Date | NULL | День (МСК) последнего батча аналитики. Дата, а не время — чтобы не сджойнить с `analytics_events.created_at` (D-60). Пишется не чаще раза в сутки |
| `favorite_hint_seen_at` | DateTime(tz) | NULL | Показан ли баннер «сердечко ≠ заявка» после первого свайпа вправо. Серверный, переживает переустановку |
| `request_hint_seen_at` | DateTime(tz) | NULL | Подавал ли человек хоть одну заявку «Хочу забрать» (корешок, 2026-09-03). Ставит сервер в `deal_service.request()` |
| `daily_look_promo_seen_at` | DateTime(tz) | NULL | Один раз за жизнь показан анонс «в гардеробе собирается образ дня» (D-125) |
| `onboarding_version` | Integer | NOT NULL, default 0 | Какую версию онбординга человек прошёл: 0 — старый или никакой, 2 — единый проход с магазинами (D-0.29/D-0.30). `onboarding_required = version < 2 AND shop_feed_enabled` |
| `shop_switcher_hint_seen_at` | DateTime(tz) | NULL | Разовый тултип переключателя лент при первом открытии Shop |
| `free_disc_tip_seen_at` | DateTime(tz) | NULL | Разовый тултип диска «Отдать» при первом входе в Даром |
| `feed_position` | String(8) | NOT NULL, default `free` | Серверная позиция ленты `main` / `kids` / `free` (D-0.3, D-0.26). Пока Shop выключен, сервер разрешает только `free` |
| `public_hidden` | Boolean | NOT NULL, default false | Скрыть публичный профиль (#41): `GET /users/{id}/public` → 404 |
| `daily_look_revealed_on` | Date | NULL | Когда в последний раз был полноэкранный показ образа дня (D-120), не чаще раза в сутки |
| `daily_look_exhausted_on` | Date | NULL | День, на который подбор уже ответил «свежих составов нет» (`rotation_exhausted`, B-81). Отпускает сам на следующий день. `variety_short` сюда не пишется |
| `deleted_at` | DateTime(tz) | NULL, index | Мягкое удаление (ст. 21, D-33). Ставит `DELETE /users/me`; от этой метки воркер псевдонимизации отсчитывает 30 дней. Пока стоит, вход закрыт |
| `token_version` | Integer | NOT NULL, default 0 | Версия семейства refresh-токенов (B-07). Инкремент при повторном использовании refresh → все выданные refresh недействительны |

**Ограничения и индексы:**
- `ck_users_seed_not_moderator`: `NOT (is_seed AND is_moderator)` — посевной аккаунт не может быть модератором (D-86) (`user.py`).
- `ck_users_admin_phone_is_moderator`: `phone NOT LIKE 'admin:%' OR is_moderator` — админ-строка всегда модератор (D-139, R-22) (`user.py`).
- `ix_users_phone` (unique), `ix_users_deleted_at`.
- `ix_users_seed` — частичный по `(id) WHERE is_seed`. **Есть только в миграции** `c4a7e51d09b3` (D-86), в модели не объявлен.

**Снято:** колонка `tryon_used` (счётчик бесплатных примерок D-57) дропнута миграцией `b3d5f7a9c1e2` (D-55): счётчик поглощён журналом `tryon_credits` (`user.py`, комментарий перед `wardrobe_tryon_used`).

#### `user_consents` — аудит согласий 152-ФЗ (`backend/app/models/user_consent.py`)

Append-only (D-28). Одна строка на событие согласия (регистрация, повторное согласие при смене версии). Булевы по целям доказывают, какие цели субъект принял. `created_at` — авторитетный момент захвата. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NULL, index, FK → `users.id` **ON DELETE SET NULL** | Субъект. SET NULL, а не CASCADE: аудит переживает удаление аккаунта как доказательство законной обработки (ст. 9, D-33) |
| `consent_version` | String(20) | NOT NULL | Версия согласия |
| `phone_pd` | Boolean | NOT NULL | Обработка телефона (гейтит регистрацию) |
| `geo_pd` | Boolean | NOT NULL | Геолокация (ст. 9, отделяемая цель) |
| `trans_border` | Boolean | NOT NULL | Трансграничная передача (ст. 12) |
| `age18` | Boolean | NOT NULL | Подтверждение 18+ (гейтит регистрацию) |
| `tos` | Boolean | NOT NULL | Принятие пользовательского соглашения (гейтит регистрацию) |
| `tryon` | Boolean | NOT NULL, default false | Трансграничная цель для фото примерки (fashn.ai, Цель 5, B-13/D-37) |
| `telegram` | Boolean | NOT NULL, default false | Трансграничная цель Telegram-канала (D-65 FR-6, D-55 PR-B2) |
| `push_transborder` | Boolean | NOT NULL, default false | Доставка пушей через FCM/APNs (D-129). С 2026-08-31 не самостоятельная цель: в новых строках повторяет `trans_border`, старые строки не переписываются. Гейт доставки читает `users.trans_border_consent` |
| `doc_hash_pp` | String(64) | NULL | SHA-256 текста политики конфиденциальности принятой версии |
| `doc_hash_tos` | String(64) | NULL | SHA-256 текста соглашения принятой версии |
| `platform` | String(20) | NULL | `android` / `ios` / `web` |

**Индексы:** `ix_user_consents_user_id`.

#### `user_blocks` — «не хочу видеть этого человека» (`backend/app/models/user_block.py`)

D-63 (Play UGC). Строка направленная (`blocker → blocked`), применение симметричное: блок в любую сторону прячет вещи пары друг от друга, отдаёт 404 на публичные профили и запрещает новые заявки, не раскрывая, кто кого заблокировал. Живые сделки и их чат намеренно не трогаются (BA FR-1.3/1.5). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `blocker_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Кто заблокировал |
| `blocked_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Кого заблокировали |

**Уникальность:** `uq_user_block_pair (blocker_id, blocked_id)` — повторный блок идемпотентен (`ON CONFLICT DO NOTHING`).

#### `user_reports` — жалоба на пользователя (`backend/app/models/user_report.py`)

D-63. Очередь CRM `/admin/user-reports`; модератор решает каждую строку один раз. Скрытый (`public_hidden`) или мягко удалённый пользователь остаётся доступен для жалобы. Тормоза (суточная квота на жалобщика, 24-часовой дедуп по паре) — в Valkey, не здесь. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `reporter_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Кто пожаловался |
| `reported_user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | На кого |
| `reason` | Enum `UserReportReason` (`user_report_reason`) | NOT NULL | Причина (13.15) |
| `note` | Text | NULL | Свободный текст (до 280 знаков на API); обязателен для `OTHER` (422) |
| `source_deal_id` | BigInteger | NULL, FK → `deals.id` ON DELETE SET NULL | Сделка, к которой относится сообщение из `source_message_id`: сервер выводит её сам (`api/users.py`), в теле запроса поля нет. Вход «жалоба с экрана сделки» в модели только зарезервирован. Удаление сделки не уносит жалобу на человека |
| `source_message_id` | BigInteger | NULL, index, FK → `chat_messages.id` ON DELETE SET NULL | Якорь на конкретное сообщение чата (D-80). Пока жалоба не разобрана, фото этого сообщения отдаётся только модератору |
| `resolved_at` | DateTime(tz) | NULL | Момент вердикта (одноразово; повтор → 409 `already_resolved`). NULL — жалоба в очереди |
| `resolved_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Модератор |
| `resolution` | Enum `UserReportResolution` (`user_report_resolution`) | NULL | Вердикт (13.15) |

**Индексы:** `ix_user_reports_reporter_id`, `ix_user_reports_reported_user_id`, `ix_user_reports_source_message_id` (миграция `c1a7d3f80b56`).

### 13.3. Вещи и категории (линия Даром)

#### `categories` — категория вещи (`backend/app/models/category.py`)

Категории **атомарные** (D-44: Джинсы, Юбки…), пользователь выбирает одну. `group_key` объединяет их в тип-группы для пикера и для модерации: нейромодуль классифицирует фото до группы, поэтому несовпадение категории судится на уровне группы. `categories.key` — цель внешних ключей из Shop (`shop_products.category_key`, `shop_category_map.category_key`, 13.7). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `key` | String(40) | NOT NULL, unique, index | Стабильный slug атомарной категории (напр. `BOTTOMS_JEANS`) |
| `name` | String(80) | NOT NULL | Отображаемое имя (RU) |
| `base_price_points` | Integer | NOT NULL | Базовая цена по ×3-шкале (D-02). Цена вещи = `round(base × condition_factor)`, снимок при модерации |
| `group_key` | String(40) | NOT NULL, index, server_default `''` | Slug тип-группы (напр. `BOTTOMS`, `KIDS`). Множество различных `group_key` — таксономия модерации (D-44). Группа `KIDS` определяет детскую линию вкуса (`TasteLane.for_darom`, 13.15) |
| `sort_order` | Integer | NOT NULL, server_default 0 | Порядок в пикере |
| `size_scale` | Enum `SizeScale` (`size_scale`) | NULL | Ось размеров атомика (D-52); NULL — без размера. По ней рисуются чипы и валидируется `items.size` |

**Индексы:** `ix_categories_key` (unique), `ix_categories_group_key`.

#### `items` — вещь Даром (`backend/app/models/item.py`)

Только `GIVEAWAY`. `condition` и цены — NULL, пока не отработала модерация, затем фиксируются снимком (D-02). Статусная машина — 13.16. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `owner_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец (отдающая) |
| `type` | Enum `ItemType` (`item_type`) | NOT NULL, default `GIVEAWAY` | Тип; `BARTER`/`SALE` зарезервированы |
| `category_id` | BigInteger | NOT NULL, index, FK → `categories.id` (без ON DELETE) | Атомарная категория |
| `condition` | Enum `ItemCondition` (`item_condition`) | NULL | **Действующее** (ценообразующее) состояние, ставит модерация. NULL до первого вердикта; полная пересдача обнуляет его, быстрый текстовый проход D-114 сохраняет (`item_service.resubmit_item`) |
| `declared_condition` | Enum `ItemCondition` (`item_condition`) | NULL | Что заявил пользователь при загрузке, неизменяемо (B-05). При завышении на 2+ ранга `condition` понижается до оценки нейромодуля (`CONDITION_RANK`, 13.15) |
| `condition_note` | String(80) | NULL | «Что стоит знать» о состоянии, видно получателю (B-05); проходит текстовый скрин |
| `defect_flags` | ARRAY(String) | NULL | Теги дефектов от нейромодуля (пятна, катышки…). Описательная ось, не вход цены (B-05) |
| `price_points` | Integer | NULL | **Итоговая** цена в баллах; только её читают сделки, лента и журнал (HOLD/CREDIT). `= min(system_price_points, owner_price_points)` (`pricing.apply_prices`, D-150). NULL до первого вердикта модерации; при пересдаче не обнуляется (`item_service.resubmit_item`) |
| `system_price_points` | Integer | NULL | Цена по шкале D-02 (категория × состояние), снимок модерации (D-150) |
| `owner_price_points` | Integer | NULL | Число, которое ввела отдающая, снижая цену (D-150). NULL — не снижала. Модерация сохраняет выбор, если он не выше новой шкалы |
| `size` | Enum `ItemSize` (`item_size`) | NULL | Заявленный размер (D-52), namespaced (`APPAREL_44`). NULL — one-size или пропущен. Не выводится нейромодулем, на цену не влияет |
| `photos` | ARRAY(String) | NOT NULL | S3-ключи фото |
| `photo_blurhashes` | ARRAY(String) | NULL | Blurhash-плейсхолдеры, выровнены по индексу с `photos` (D-64). Элемент может быть NULL; NULL колонки — вещь до фичи |
| `title` | String(120) | NOT NULL | Название |
| `description` | Text | NULL | Описание |
| `status` | Enum `ItemStatus` (`item_status`) | NOT NULL, index, default `PENDING` | Статус (13.15, 13.16) |
| `rejected_reason` | String(300) | NULL | Причина отказа |
| `resubmit_count` | Integer | NOT NULL, default 0 | Сколько раз вещь пересдавали после отказа (лимит пересдач, B-53). Правка живой вещи его не тратит (`item_service.resubmit_item`) |
| `activated_at` | DateTime(tz) | NULL | Первый вход в ACTIVE — часы 72-часовой ликвидности; не сбрасывается. Ставит слушатель (13.17) |
| `terminal_at` | DateTime(tz) | NULL | Вход в HANDED_OVER / REJECTED / WITHDRAWN — часы очистки фото; очищается при уходе из терминала. Ставит слушатель (13.17) |
| `reactivated_at` | DateTime(tz) | NULL | **Каждый** вход в ACTIVE, включая повторный (L26, аудит ленты 2026-09-25): окно вливания в живую колоду. Ставит слушатель |
| `feed_reset_at` | DateTime(tz) | NULL | Точка отсчёта толпы (M5, 2026-09-25): ручное одобрение модератором обнуляет «мимо» и показы и ставит сюда время; пересчёт считает только события после |
| `district` | String(120) | NULL, index | Район (гео-фильтр ленты, D-03, B-46 — по комментарию модели) |
| `lat`, `lon` | Float | NULL | **Приватно** — истинная точка передачи. Никогда не сериализуются в Read-схемы и публичные ответы (B-55); другим показывается обфусцированный круг (`geo.obfuscate_point`, D-43). Точный пин очищается через N дней после терминала (D-32) |
| `geo_pinned` | Boolean | NOT NULL, default false | true — `lat`/`lon` поставлены пользователем точным пином (показывается круг); false — грубые координаты, унаследованные от профиля (legacy) (B-55) |
| `moderation_meta` | JSONB | NULL | Ответ и служебные метки нейромодерации (флаги ручного снятия, fallback, конфликт состояния и т. п.) |
| `moderation_epoch` | Integer | NOT NULL, server_default 0 | Номер прохода модерации: растёт при каждом входе в PENDING; вердикт сверяет его под локом и выбрасывается при расхождении |
| `charity_intent_at` | DateTime(tz) | NULL | Записанное «намерение передать в благотворительность» (D-51). Off-ramp снят с продукта 2026-08-03, новых значений не появляется; колонка хранит уже проставленные |
| `presentation_quality` | Float | NULL | Ранжирование, Layer 2: 0..1 — качество подачи лучшего фото (кадр, фокус, свет, фон), не состояние. NULL до прохода |
| `favorite_count` | Integer | NOT NULL, default 0 | Денормализованный счётчик избранного (источник — `favorites`, лечится ночью) |
| `left_count` | Integer | NOT NULL, default 0 | Денормализованный счётчик «мимо» (источник — `swipe_lefts`) |
| `left_count_archived` | Integer | NOT NULL, default 0 | Обезличенный накопленный «мимо», унесённый ретеншном `swipe_lefts` (7 дней, D-32). Пишет только `retention.cleanup_swipe_lefts` одним стейтментом с DELETE |
| `request_count` | Integer | NOT NULL, default 0 | Денормализованный счётчик заявок (источник — `deals`) |
| `impressions` | Integer | NOT NULL, default 0 | Показы в ленте |
| `dwell_ms_sum` | BigInteger | NOT NULL, default 0 | Анонимный агрегат внимания (feed-signals §3): сумма времени на карточке. Valkey → flush раз в 5 минут |
| `dwell_samples` | Integer | NOT NULL, default 0 | Число замеров для `dwell_ms_sum` |
| `zoom_count` | Integer | NOT NULL, default 0 | Сколько раз фото приближали |
| `feed_score` | Float | NOT NULL, default 0.0 | Материализованный скор ранжирования (пересчёт воркером, крон 5 мин). Эвристика, не деньги |

**Индексы:**
- `ix_items_feed_active` — частичный по `(district, id DESC) WHERE status = 'ACTIVE'` (хронологическая лента).
- `ix_items_feed_score_active` — частичный по `(district, feed_score DESC, id DESC) WHERE status = 'ACTIVE'` (ранжированная лента). По комментарию модели живёт рядом с хронологическим до «пост-бейка».
- Одиночные: `ix_items_owner_id`, `ix_items_category_id`, `ix_items_status`, `ix_items_district`.

**Снято:** колонки off-ramp D-51 `needs_handoff`, `handoff_offered_at`, `handoff_offer_count`, `handoff_offer_version` дропнуты миграцией `f3c81b06de24` (2026-08-03, «убирать, если не юзаем»); `charity_intent_at` и значение `CHARITY_PENDING` оставлены намеренно.

### 13.4. Сделки, избранное, свайпы, чат (линия Даром)

#### `deals` — сделка отдающая ↔ получатель (`backend/app/models/deal.py`)

Сделка и есть «заявка»: создаётся на «Хочу забрать» в `REQUESTED` (`deal_service.request`). `receiver_id` — кто нажал «Хочу забрать», `giver_id` — владелец вещи. HOLD баллов ставится **только** при принятии (REQUESTED → AGREED), ключ идемпотентности `hold:deal:{id}` (`deal_service.accept`). Полная машина с переходами T1a–T8 — `docs/architecture/deal-flow.md`; по коду — 13.16. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `item_id` | BigInteger | NOT NULL, index, FK → `items.id` ON DELETE CASCADE | Вещь |
| `giver_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Отдающая (владелец) |
| `receiver_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Получатель |
| `status` | Enum `DealStatus` (`deal_status`) | NOT NULL, index, default `REQUESTED` | Статус (13.15, 13.16) |
| `accepted_at` | DateTime(tz) | NULL | Принятие (REQUESTED → AGREED). NULL у отмен до принятия — такие сделки вне рейтинга |
| `giver_confirmed_at` | DateTime(tz) | NULL | «Я отдала» |
| `receiver_confirmed_at` | DateTime(tz) | NULL | «Я забрала». На пути автозачёта T6 тоже штампуется, хотя кнопку никто не нажимал (комментарий к `settled_at`) |
| `disputed_at` | DateTime(tz) | NULL | Открытие спора |
| `cancelled_at` | DateTime(tz) | NULL | Якорь часов очистки чата (D-32); ставит слушатель при → CANCELLED (13.17) |
| `cancelled_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто закрыл сделку. NULL — никто из участников не нажимал (таймаут, система, снятие модератором). По комментарию модели такую отмену не амнистируют никому; исключение — `MODERATOR_TAKEDOWN`: амнистия обеим сторонам (`rating_exempt = true`, docstring `DealCancelReason`) |
| `cancel_reason` | Enum `DealCancelReason` (`deal_cancel_reason`) | NULL | Почему CANCELLED (13.15). Пишется во всех ветках отмены; на строках до появления поля — NULL |
| `rating_exempt` | Boolean | NOT NULL, server_default false | Замороженное на момент отмены решение «эта отмена не идёт в знаменатель рейтинга отменившего» (квота честных отмен). Считается один раз, не пересчитывается |
| `giver_read_up_to` | BigInteger | NOT NULL, server_default 0 | До какого `chat_messages.id` чат прочитан отдающей (D-110). Не FK: `purge_chats` удаляет сообщения физически |
| `receiver_read_up_to` | BigInteger | NOT NULL, server_default 0 | То же для получателя. Оба поля **только наблюдательные**: их нельзя читать в `deal_timeout.py` и `rating_service.py`; контрагенту отдаются только как булево «прочитано» (D-174) |
| `settled_by` | Enum `DealSettledBy` (`deal_settled_by`) | NULL | Кем доведена до COMPLETED (D-59): `RECEIVER` / `AUTO` / `ADMIN`. NULL — закрыта до фичи |
| `settled_at` | DateTime(tz) | NULL | Честный момент сеттлмента (D-59) |
| `post_dispute_opened_at` | DateTime(tz) | NULL | Пост-спор (D-59): только при `settled_by = AUTO`, окно `settings.post_dispute_window_hours`. Открытие не трогает статус, вещь и баллы — только флаг и очередь модератору |
| `post_dispute_reason` | Text | NULL | Причина пост-спора |
| `post_dispute_resolved_at` | DateTime(tz) | NULL | Разрешение пост-спора (одноразово; повтор → 409) |
| `post_dispute_outcome` | Enum `PostDisputeOutcome` (`post_dispute_outcome`) | NULL | `REJECTED` / `FRAUD_CONFIRMED` (D-59) |

**Индексы:**
- `uq_deal_live_item` — **частичный уникальный** по `(item_id) WHERE status <> 'CANCELLED'`. Одна живая или завершённая сделка на вещь; после CANCELLED можно подать заявку снова (`deal.py`; миграция `d7a3f4b1c2e8`).
- `ix_deals_cancelled_by` — частичный по `(cancelled_by, cancelled_at) WHERE cancelled_by IS NOT NULL` для предиката знаменателя рейтинга и счётчика квоты отмен. **Есть только в миграции** `e2f4b90ad713`, в модели не объявлен.
- Одиночные: `ix_deals_item_id`, `ix_deals_giver_id`, `ix_deals_receiver_id`, `ix_deals_status`.

#### `favorites` — свайп вправо «в избранное» (`backend/app/models/favorite.py`)

D-18. Бесплатно, **без холда баллов**; заменил снятую `Interest` как цель свайпа. Одну вещь могут отметить многие, она остаётся в ленте у всех. Состояние «занято (не тобой)» вычисляется на запросе из `items.status` и собственной сделки, колонки нет. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Кто отметил |
| `item_id` | BigInteger | NOT NULL, index, FK → `items.id` ON DELETE CASCADE | Что отметили |

**Уникальность:** `uq_favorite_user_item (user_id, item_id)` — повтор идемпотентен (`ON CONFLICT DO NOTHING`).

#### `swipe_lefts` — свайп влево «мимо» (`backend/app/models/swipe_left.py`)

Скип вещи: пока строка жива, вещь не возвращается в ленту пользователя. Без баллов и без статусов. Docstring называет скип «постоянным», но строки физически чистятся ретеншном через `swipe_left_retention_days` = 7 дней (`core/config.py`, `workers/retention.cleanup_swipe_lefts`); обезличенное число при этом переезжает в `items.left_count_archived`. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Кто пролистнул |
| `item_id` | BigInteger | NOT NULL, index, FK → `items.id` ON DELETE CASCADE | Что пролистнули |

**Уникальность:** `uq_swipe_left_user_item (user_id, item_id)`.

#### `chat_messages` — чат сделки (`backend/app/models/chat_message.py`)

D-25. Открывается на AGREED; сообщения неизменяемы (API правки и удаления нет) и годятся как улика в споре (D-21). Доступ — только двум участникам (на уровне сервиса). Сначала строка коммитится, потом идёт WS-рассылка. С D-80 к сообщению можно приложить **одно** фото: ключ в приватном бакете (`chat/<uuid>.<ext>`), отдаётся короткой presigned-ссылкой; отдельной таблицы вложений нет. Модератор может удалить объект фото, строка остаётся. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `deal_id` | BigInteger | NOT NULL, FK → `deals.id` ON DELETE CASCADE | Сделка |
| `sender_id` | BigInteger | NULL, FK → `users.id` ON DELETE CASCADE | Отправитель. NULL — системное сообщение платформы (напр. «договоритесь о встрече» на AGREED). Каскад по `users` при обычном удалении аккаунта не срабатывает: D-33 — мягкое удаление, сообщения доживают до `purge_chats` |
| `text` | String(2000) | NULL | Текст. NULL допустим только при фото (CHECK ниже) |
| `image_key` | String(255) | NULL | Ключ фото в приватном бакете (D-80). NULL — текстовое сообщение или фото удалено модератором |
| `image_w`, `image_h` | SmallInteger | NULL | Размеры кадра после ресайза (место под пузырь до загрузки) |
| `image_blurhash` | String(64) | NULL | Плейсхолдер фото |
| `image_removed_at` | DateTime(tz) | NULL | Модератор удалил объект фото: `image_key` обнуляется, клиент рисует «изображение удалено» |
| `image_removed_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто удалил (журнал доступа) |

**Ограничения и индексы:**
- `chk_chat_message_payload`: `(text IS NOT NULL AND length(btrim(text)) > 0) OR image_key IS NOT NULL OR image_removed_at IS NOT NULL` — пустое сообщение невозможно на уровне БД.
- `ix_chat_deal_id (deal_id, id)` — курсорная пагинация внутри сделки.
- `ix_chat_image_key` — частичный по `(image_key) WHERE image_key IS NOT NULL` для свипа сирот в S3 (миграция `c1a7d3f80b56`).

### 13.5. Баллы, промокоды, рефералка

#### `points_transactions` — журнал баллов (`backend/app/models/points_transaction.py`)

Append-only. **Единственный источник баланса**: `balance(user) = SUM(amount)`; строки не изменяются и не удаляются. `idempotency_key` делает любую мутацию безопасной для повтора (`ON CONFLICT DO NOTHING`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Чей баланс |
| `type` | Enum `PointsTxType` (`points_tx_type`) | NOT NULL | Тип строки (13.15) |
| `amount` | Integer | NOT NULL | Знаковое целое, знаки по D-07 (13.15). Никогда не float |
| `related_item_id` | BigInteger | NULL, **без FK** | Связанная вещь |
| `related_interest_id` | BigInteger | NULL, **без FK** | **Мёртвая колонка** от снятой `Interest` (D-18); преемник — `related_deal_id`. Параметр остался в `points_service.apply_ledger_entry`, поле — в `schemas/points.py`, но ни один вызов значение не передаёт |
| `related_deal_id` | BigInteger | NULL, **без FK** | Связанная сделка |
| `related_referral_id` | BigInteger | NULL, **без FK** | Исход приглашения для `REFERRAL_REWARD` (D-132). Без FK намеренно: журнал переживает любую чистку связанных сущностей |
| `idempotency_key` | String(120) | NOT NULL, unique | Стабильный ключ логической мутации |

**Индексы:** `ix_points_tx_user_created (user_id, created_at)`, `ix_points_transactions_user_id`, уникальность `idempotency_key`.

**Ключи идемпотентности в коде** (`services/*.py`, поиск `idempotency_key=f"`): `signup:{user_id}` (`points_service`), `hold:deal:{id}` (принятие), `release:deal:{id}` (отмена после AGREED), `release:deal:{id}:dispute` (спор в пользу получателя), `release:deal:{id}:cascade` (владелец снял вещь), `release:deal:{id}:takedown` (снятие модератором), `credit:deal:{id}` (передача подтверждена), `postdispute:debit:deal:{id}` и `postdispute:release:deal:{id}` (пост-спор `FRAUD_CONFIRMED`) — всё `deal_service`; `referral:{id}` (`referral_service`); `promo:{promo_code_id}` (`promo_service`); `promo_campaign:{campaign_id}:{user_id}` (`promo_campaign_service`).

#### `promo_codes` — одноразовый промокод на баллы (`backend/app/models/promo_code.py`)

D-151. Один код — одно погашение. В БД только `HMAC-SHA256(PROMO_CODE_HMAC_KEY, нормализованный код)` и последние 4 символа; полный код показывается супер-админу один раз при создании. Состояния **вычисляемые**, колонки статуса нет: redeemed (`redeemed_at IS NOT NULL`, терминал, отзыв → 409), revoked (`revoked_at IS NOT NULL`), expired (`expires_at <= now()`), active. Одноразовость держат `SELECT … FOR UPDATE` строки кода и `UNIQUE(idempotency_key = 'promo:{id}')` в журнале. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `code_hash` | String(64) | NOT NULL, unique | HMAC кода |
| `code_last4` | String(4) | NOT NULL | Последние 4 символа для CRM |
| `points` | Integer | NOT NULL, CHECK > 0 | Номинал в баллах |
| `expires_at` | DateTime(tz) | NOT NULL | Срок действия |
| `created_by_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто выпустил. SET NULL: факт эмиссии переживает удаление учётки |
| `revoked_at` | DateTime(tz) | NULL | Отзыв |
| `revoked_by_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто отозвал |
| `redeemed_by_id` | BigInteger | NULL, index, FK → `users.id` ON DELETE SET NULL | Кто погасил |
| `redeemed_at` | DateTime(tz) | NULL | Когда погашен |

**Ограничения и индексы:** `ck_promo_codes_points_positive` (`points > 0`), unique `code_hash` (`promo_codes_code_hash_key`), `ix_promo_codes_redeemed_by_id`.

#### `promo_campaigns` — промокод для листовок (`backend/app/models/promo_campaign.py`)

D-166. Один код на многих, каждому один раз. С одноразовым кодом общие только формат, ключ `PROMO_CODE_HMAC_KEY`, ручка погашения и тип строки журнала `PROMO`. Код ищется по HMAC; сам код хранится зашифрованным (`code_cipher`, AES-GCM), чтобы владелец мог допечатать листовку. Состояния вычисляемые: revoked → expired → exhausted (`redemptions_count >= max_redemptions`) → active. Одно погашение на человека держат проверка под локом пользователя, `UNIQUE(campaign_id, user_id)` в `promo_campaign_redemptions` и ключ журнала `promo_campaign:{id}:{user_id}`. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `label` | String(80) | NOT NULL | Подпись кампании в CRM |
| `code_hash` | String(64) | NOT NULL, unique | HMAC кода (уникальность только на хеше) |
| `code_last4` | String(4) | NOT NULL | Последние 4 символа |
| `code_cipher` | String(128) | NOT NULL | Код, зашифрованный AES-GCM |
| `points` | Integer | NOT NULL, CHECK > 0 | Номинал |
| `expires_at` | DateTime(tz) | NOT NULL | Срок |
| `max_redemptions` | Integer | NOT NULL, CHECK 1..1000 | Потолок погашений на весь код |
| `daily_max_redemptions` | Integer | NOT NULL, CHECK 1..`max_redemptions` | Потолок погашений кода в сутки |
| `redemptions_count` | Integer | NOT NULL, server_default 0, CHECK 0..`max_redemptions` | Сколько раз погашен |
| `created_by_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто создал |
| `revoked_at` | DateTime(tz) | NULL | Отзыв |
| `revoked_by_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто отозвал |

**Ограничения:** `ck_promo_campaigns_points_positive`, `ck_promo_campaigns_max_redemptions` (`BETWEEN 1 AND 1000`), `ck_promo_campaigns_daily_max` (`BETWEEN 1 AND max_redemptions`), `ck_promo_campaigns_redemptions_count` (`BETWEEN 0 AND max_redemptions`); unique `code_hash` (`promo_campaigns_code_hash_key`).

#### `promo_campaign_redemptions` — погашение кампании (`backend/app/models/promo_campaign.py`)

D-166. Одно погашение кампании одним человеком. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `campaign_id` | BigInteger | NOT NULL, FK → `promo_campaigns.id` ON DELETE **RESTRICT** | Кампания |
| `user_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто погасил. SET NULL: факт эмиссии переживает удаление учётки |
| `points` | Integer | NOT NULL, CHECK > 0 | Начислено баллов |

**Ограничения и индексы:** `uq_promo_campaign_redemption_user (campaign_id, user_id)`, `ck_promo_campaign_redemptions_points_positive`, `ix_promo_campaign_redemptions_campaign_created (campaign_id, created_at)` (суточный потолок на код), `ix_promo_campaign_redemptions_user`.

#### `referral_links` — постоянная реферальная ссылка (`backend/app/models/referral.py`)

D-132. Одна ссылка на человека, создаётся лениво при первом открытии карточки. Сырой номер не хранится нигде; привязка — к HMAC номера (docstring модуля). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `owner_user_id` | BigInteger | NOT NULL, unique, FK → `users.id` ON DELETE CASCADE | Владелец ссылки (одна на человека) |
| `token` | String(16) | NOT NULL, unique, index | `secrets.token_urlsafe(8)` — 11 символов, непрозрачный |

**Индексы:** `ix_referral_links_token` (unique), unique `owner_user_id`.

#### `referral_phone_claims` — заявка по номеру до регистрации (`backend/app/models/referral.py`)

D-132. Единственная сущность, живущая до регистрации приглашённого: лендинг запоминает `hmac_sha256(ключ, номер)` и ничего на номер не отправляет. Основание хранения — законный интерес (ст. 6 ч. 1 п. 7). «Это не я» удаляет строку физически; истёкшие строки физически сносит ретеншн (`referral_claim_ttl_days`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `phone_hmac` | String(64) | NOT NULL, index | HMAC номера (hex) |
| `referral_link_id` | BigInteger | NOT NULL, index, FK → `referral_links.id` ON DELETE CASCADE | Чья ссылка. При повторном переходе по другой ссылке до потребления перезаписывается (last-click-wins, `ON CONFLICT DO UPDATE`) |
| `status` | Enum `ReferralClaimStatus` (`referral_claim_status`) | NOT NULL, default `PENDING` | 13.15; success-path ставит только `PENDING` и `CONSUMED` |
| `expires_at` | DateTime(tz) | NOT NULL, index | Окно на установку |
| `consumed_at` | DateTime(tz) | NULL | Когда заявка потреблена входом приглашённого |
| `consumed_user_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто её потребил |

**Индексы:** `uq_referral_claim_pending_phone` — **частичный уникальный** по `(phone_hmac) WHERE status = 'PENDING'` (на номер одна активная заявка); `ix_referral_phone_claims_phone_hmac`, `ix_referral_phone_claims_referral_link_id`, `ix_referral_phone_claims_expires_at`.

#### `referrals` — исход приглашения (`backend/app/models/referral.py`)

D-132. Append-only, ровно одна строка на приглашённого за всю жизнь. Создаётся сразу терминальной и только после того, как человек сам ответил на шторку; при отказе строки не появляется вовсе (инвариант 1). Защиту от двойного начисления держат `FOR UPDATE` на заявке в `referral_service.confirm` и `UNIQUE(invitee_user_id)`. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `referral_link_id` | BigInteger | NOT NULL, index, FK → `referral_links.id` ON DELETE CASCADE | Ссылка |
| `referrer_user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Пригласившая |
| `invitee_user_id` | BigInteger | NOT NULL, unique, FK → `users.id` ON DELETE CASCADE | Приглашённый |
| `claim_id` | BigInteger | NULL, FK → `referral_phone_claims.id` ON DELETE SET NULL | Исходная заявка. SET NULL: ретеншн сносит заявку, исход остаётся |
| `status` | Enum `ReferralStatus` (`referral_status`) | NOT NULL | Исход (13.15) |

**Индексы:** `ix_referral_referrer_created (referrer_user_id, created_at)` — суточный потолок начислений на пригласившую; `ix_referrals_referral_link_id`, `ix_referrals_referrer_user_id`; unique `invitee_user_id`.

### 13.6. Лента и сигналы

Сырьё решений и ночные агрегаты вкуса для обеих лент (Даром и Shop). Правило для всех таблиц этого раздела с `user_id`: `ON DELETE CASCADE` при удалении аккаунта **не срабатывает**, потому что удаление мягкое (`users.deleted_at`). Кто сносит строки ушедших, зависит от таблицы: три агрегата вкуса и `shop_interactions` удаляет сразу `account_service.delete_account`; сырьё `item_interactions` он **не** трогает — его уносит только `retention.purge_deleted_user_signals` после 30-дневного grace (он же страховка для остальных); агрегаты вкуса вдобавок сносит первый шаг ночного пересчёта (docstrings моделей, `account_service.py`, `workers/retention.py`). Линия профиля `lane` (`TasteLane`) в трёх таблицах вкуса хранится строкой `VARCHAR(16)`: в моделях `Enum(TasteLane, name="taste_lane", native_enum=False, length=16)`, в миграциях `sa.String(16)` (`a2cff75a5b55`, `c70f5045ac00`) — PG-типа `taste_lane` нет.

#### `item_features` — типизированные признаки вещи Даром (`backend/app/models/item_features.py`)

План ленты 25.09, Ф3. Узкий столбцовый вид визуальных осей, которые нейромодерация кладёт в `items.moderation_meta['visual_attrs']`. PK = FK на `items` с CASCADE: признаки живут и умирают с вещью, перемодерация перезаписывает строку целиком. Категории здесь нет (D-107 разрешает менять категорию ACTIVE-вещи) — берётся джойном. Пишет **только** `services/item_features.write_item_features` (из `moderation_service` и `backend/app/scripts/backfill_neuro.py`) и миграция бэкфилла. Значения — из закрытых словарей `services/moderation.py`; мусор становится NULL по своей оси. ПД нет. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `item_id` | BigInteger | **PK**, FK → `items.id` ON DELETE CASCADE | Вещь |
| `color_primary`, `color_secondary` | String(20) | NULL | Цвет (семьи из `moderation._COLORS_PRIMARY`) |
| `print` | String(20) | NULL | Принт |
| `silhouette` | String(20) | NULL | Силуэт |
| `fit` | String(20) | NULL | Посадка |
| `length` | String(20) | NULL | Длина |
| `material_look` | String(20) | NULL | Фактура материала |
| `style_tags` | ARRAY(String(20)) | NOT NULL, server_default `'{}'` | Теги стиля |
| `warmth` | String(20) | NULL | Утепление (значения `WardrobeWarmth`). Модерация Даром его пока не размечает — колонка для паритета со шкафом и Shop |
| `kids_gender` | String(10) | NULL | Пол детской вещи — про крой, не про ребёнка (ось за флагом `moderation_kids_gender`) |
| `size_code` | String(40) | NULL | Размер вещи (`items.size`, D-52) |
| `attrs_confidence` | Float | NULL | Уверенность модели в блоке признаков |
| `color_confidence` | Float | NULL | Уверенность в цвете (у Даром наследует `attrs_confidence`) |
| `low_confidence` | Boolean | NOT NULL, server_default false | `attrs_confidence < 0,5` или не указана. Строки хранятся, но в ранжирование не идут (читатели фильтруют `low_confidence = false`) |
| `source` | String(20) | NOT NULL | Кто записал: `moderation` / `backfill` / `migration` |
| `version` | SmallInteger | NOT NULL | Версия словаря осей |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now() | Время записи (без `onupdate`) |

#### `item_interactions` — лог решений по карточкам Даром (`backend/app/models/item_interaction.py`)

feed-signals §3.1/§12.1, «труба C». Append-only сырьё вкусового профиля. «Показ = решение»: активная карточка покидает колоду только свайпом, поэтому отдельного лога показов нет. Пишется всем (D-127: основание договорное) при включённом `feed_signals_enabled`. Без unique `(user_id, item_id)`: вещь может вернуться через «Пропущенные» (D-31) и получить второе решение; идемпотентность ретраев — на HTTP-уровне (`interaction_id` + Valkey `SET NX EX 48h`). **Ретеншн:** строка живёт 90 дней; колонки из `POSITION_COLUMNS` (`position`, `session_seq`, `explore`, `deck_position`, `page_seq`, `explore_propensity`, `lane`, `variant`, `policy_version`, `client_version`, `cold_start_variant`) обнуляются через 14 дней (`workers/feed_signals.null_stale_positions`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Кто решал |
| `item_id` | BigInteger | NULL, index, FK → `items.id` ON DELETE SET NULL | Вещь; снятие вещи не стирает вкусовой факт |
| `category_key` | String(40) | NOT NULL | **Снимок** атомика строкой, не FK |
| `group_key` | String(40) | NOT NULL | Снимок группы |
| `outcome` | Enum `InteractionOutcome` (`interaction_outcome`) | NOT NULL | `FAVORITE` / `SKIP` / `UNFAVORITE` (13.15) |
| `dwell_ms` | Integer | NULL | Время на карточке |
| `photo_views` | SmallInteger | NULL | Сколько фото пролистано |
| `zoomed` | Boolean | NULL | Приближала ли фото |
| `position` | SmallInteger | NULL | Позиция внутри своей страницы `GET /feed` |
| `session_seq` | SmallInteger | NULL | Сквозной номер карточки в сессии |
| `explore` | Boolean | NULL | Показ из принудительного ε-пина (колода) |
| `deck_position` | SmallInteger | NULL | Позиция в колоде на момент свайпа (ставит сервер) |
| `info_opened` | Boolean | NULL | Открывала ли второй экран карточки до решения (Ф2). NULL — клиент не прислал |
| `page_seq` | SmallInteger | NULL | Номер страницы колоды (серверный лог выдачи, Ф1) |
| `explore_propensity` | Float | NULL | Вероятность ε-пина (IPS) |
| `lane` | String(16) | NULL | Линия профиля по вещи |
| `variant` | String(8) | NULL | Плечо холдаута |
| `policy_version` | String(24) | NULL | Какая формула отдала страницу |
| `client_version` | String(20) | NULL | Версия приложения |
| `cold_start_variant` | String(16) | NULL | Сборка первой страницы новичка |
| `color_family` | String(20) | NULL | Семья цвета вещи **снимком** на момент решения (одна из 16). NULL — нет цвета с уверенностью ≥ 0,5 |

**Индексы:** `ix_item_interactions_user_created (user_id, created_at)`, `ix_item_interactions_created_brin` (BRIN по `created_at` — будущая крупнейшая таблица), `ix_item_interactions_item_id`.

#### `user_category_taste` — ночной агрегат вкуса по атомику (`backend/app/models/user_category_taste.py`)

feed-signals §3.2/§12.3. Полный пересчёт из сырья за 90 дней (не инкремент), срезами по сезону. С H5 (план ленты 25.09) ранжирование читает не `taste_score`, а lift по `p`/`e_hat` с доверием `T(n) = n/(n+5)`; `taste_score` и лесенка пишутся, но не читаются. Срез прошедшего сезона замораживается после `taste_season_freeze_days`. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `lane` | `TasteLane` как VARCHAR(16) | **PK**, default `ADULT` | Линия профиля (ADULT / KIDS_DAROM / KIDS_SHOP) |
| `category_key` | String(40) | **PK** | Атомик |
| `season` | Enum `TasteSeason` (`taste_season`) | **PK** | Сезон |
| `season_year` | Integer | **PK** | Год **захода** сезона (`TasteSeason.year_of`) |
| `group_key` | String(40) | NOT NULL | Снимок группы атомика |
| `favorite_rate`, `skip_rate` | Float | NOT NULL | Beta-сжатые доли решений |
| `dwell_avg_ms` | Float | NULL | Средний dwell; NULL — замеров не было |
| `zoom_rate` | Float | NOT NULL, server_default 0 | Доля приближений |
| `sample_count` | Integer | NOT NULL, server_default 0 | Решений в срезе |
| `ladder_favorited`, `ladder_requested`, `ladder_completed`, `ladder_wardrobe` | Integer | NOT NULL, server_default 0 | Лесенка §12.3: пары (user, item) по глубочайшей стадии |
| `ladder_cancelled`, `ladder_disputed` | Integer | NOT NULL, server_default 0 | Негативные терминалы (отказ после AGREED только при `cancelled_by = receiver`; спор) |
| `taste_score` | Float | NOT NULL, server_default 0 | Σ weight × 2^(−age_days/30) по парам лесенки |
| `p` | Float | NOT NULL, default 0 | «Наблюдалось»: Σ w·y·затухание |
| `e` | Float | NOT NULL, default 0 | «Показано и решено»: Σ w·затухание |
| `e_hat` | Float | NOT NULL, default 0 | «Ожидалось»: Σ w·r_u·затухание |
| `n` | Float | NOT NULL, default 0 | Число решений с затуханием |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Время пересчёта |

PK `(user_id, lane, category_key, season, season_year)` (миграция `a2cff75a5b55`).

#### `user_feature_taste` — подложка живого профиля ленты (`backend/app/models/user_feature_taste.py`)

План ленты 25.09, Ф2. Основная учёба — живая свёртка на каждом курсоре (`services/feed_profile.py`): подложка плюс события после водяного знака `as_of`. Числа — незатухшие на `as_of` суммы; затухание применяется при чтении. Решения Shop лежат отдельными строками (`atom@shop`); атрибуты вещи хранятся в паре с атомиком (`value = "RED|DRESSES_DRESSES"`). Служебные строки — `feature`, начинающийся с `_`: `_base` (value `darom`/`shop` — личная база источника), `_lane` (value `""` — число решений линии), `_dwell` (value `own` — личное распределение внимания). Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `lane` | `TasteLane` как VARCHAR(16) | **PK** | Линия |
| `feature` | String(24) | **PK** | Ось признака или служебная строка `_…` |
| `value` | String(96) | **PK** | Значение оси |
| `season` | Enum `TasteSeason` (`taste_season`) | **PK** | Сезон решения (у служебных — сезон `as_of`) |
| `p`, `e`, `n` | Float | NOT NULL, default 0 | Наблюдалось / сырое ожидание (Σ w·coec(seq)·затухание) / число решений |
| `as_of` | DateTime(tz) | NOT NULL | Водяной знак: ночь читала события `created_at ≤ as_of` |

#### `user_store_taste` — ночной агрегат вкуса по магазину (`backend/app/models/user_store_taste.py`)

D-0.49, фаза B. Тот же крон (`feed_signals.recompute_taste`), пары лесенки магазинов (сердце +1, скип −0.5, товар в гардеробе +2, уход в магазин +4) суммой по `store_id`. Без сезона намеренно. Ранжирование читает lift по `p`/`e_hat` с доверием `T(n)`, вес малый (`shop_w_store`). Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `lane` | `TasteLane` как VARCHAR(16) | **PK**, default `ADULT` | Линия по товару (ADULT / KIDS_SHOP) |
| `store_id` | BigInteger | **PK**, FK → `shop_stores.id` ON DELETE CASCADE | Магазин |
| `taste_score` | Float | NOT NULL, default 0 | Σ weight × 2^(−age_days/30) |
| `p`, `e`, `e_hat`, `n` | Float | NOT NULL, default 0 | Как у `user_category_taste` |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Время пересчёта |

### 13.7. SWAP Shop

Товары магазинов **не** лежат в `items`: у них нет хозяйки, состояния, баллов и сделки; есть цена в целых рублях и внешняя партнёрская ссылка. Общее с вещами — атомик `categories.key`, через него товар попадает в ту же таксономию, вкус и фильтры (`backend/app/models/shop.py`, docstring модуля; D-0.36). Все таблицы с префиксом `shop_`. Контекст продукта — §3.

#### `shop_stores` — магазин в партнёрской сети (`backend/app/models/shop.py`, `ShopStore`)

Одна строка на коннектор (D-0.32). Код коннектора — `app/shop/connectors/<connector_key>.py`. Строка хранит то, что правится из CRM (города, включён), и то, что приходит из сети (юрлицо, ИНН, пометка рекламы). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `connector_key` | String(60) | NOT NULL, unique | Ключ коннектора в реестре (напр. `admitad_finn_flare`). Совпадает с элементом env `SHOP_DISABLED_CONNECTORS` (D-0.34) |
| `network` | Enum `ShopNetwork` (`shop_network`) | NOT NULL | Партнёрская сеть (13.15) |
| `external_id` | String(60) | NOT NULL | id программы/магазина в сети — для запроса фида |
| `name` | String(120) | NOT NULL | Название |
| `legal_name` | String(300) | NULL | Юрлицо (экран магазина) |
| `inn` | String(12) | NULL | ИНН |
| `site_url` | String(500) | NULL | Сайт |
| `logo_url` | String(500) | NULL | Исходный логотип из сети; наружу не уходит |
| `ad_mark_text` | String(300) | NULL | Готовая строка пометки «Реклама · <рекламодатель>» (D-0.31) |
| `erid_default` | String(60) | NULL | erid по умолчанию для товаров без своего |
| `logo_wide_key` | String(500) | NULL | Широкий логотип в нашем S3 (D-0.45, `services/shop_logo.py`), только экран магазина |
| `logo_wide_src` | String(500) | NULL | Из какого адреса сделан `logo_wide_key` |
| `cities` | ARRAY(String) | NOT NULL, server_default `'{}'` | Города с офлайн-магазинами (D-0.28), правятся в CRM; тот же канонический набор, что `users.city` / `events.city` |
| `placement` | Enum `ShopPlacement` (`shop_placement`) | NOT NULL, default `MAIN` | В какую магазинную ленту идут товары (D-0.19, D-0.26) |
| `enabled` | Boolean | NOT NULL, default true | Рубильник из CRM: «показывать ли прямо сейчас» (обратимо). Env `SHOP_DISABLED_CONNECTORS` сильнее |
| `ready_for_feed` | Boolean | NOT NULL, default false | «Можно ли показывать когда-либо» (D-0.48). **Одноразово и необратимо**: переход `true → false` запрещён триггером |
| `ready_for_feed_at` | DateTime(tz) | NULL | Когда открыт |
| `ready_for_feed_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Модератор, открывший магазин |
| `media_backfill` | JSONB | NULL | Прогон «обработать все фото» (D-0.48, `services/shop_media_backfill.py`): статус, курсор, время. Прогресс считает SQL по `shop_products.pictures` |
| `ai_processing_disabled` | Boolean | NOT NULL, default false | Снос производных данных нейронки по магазину (license 25.09 п. 4): порядок кадров, рамки и атрибуты больше не запрашиваются, пока флаг не снимут |
| `last_sync_at` | DateTime(tz) | NULL | Последнее снятие фида |
| `last_sync_stats` | JSONB | NULL | Счётчики последнего снятия (пришло / записано / пропало / несмаплено); предупреждение при падении каталога на > 50 % |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения:** `uq_shop_stores_connector_key (connector_key)`. **Триггер** `shop_store_ready_one_way` (`BEFORE UPDATE`, функция `shop_store_ready_is_one_way()`, `RAISE … check_violation`) запрещает снять `ready_for_feed`. Объявлен и в модели (`event.listen(… "after_create")`, чтобы он был в тестовой схеме), и в миграции `d1f4a7c92b60`.

#### `shop_products` — карточка товара (`backend/app/models/shop.py`, `ShopProduct`)

Карточка = модель × цвет (D-0.34). Размеры — в `shop_skus`, если магазин их отдаёт. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `store_id` | BigInteger | NOT NULL, FK → `shop_stores.id` ON DELETE CASCADE | Магазин |
| `external_key` | String(120) | NOT NULL | Стабильный ключ карточки в магазине; по нему upsert при снятии |
| `title` | String(300) | NOT NULL | Название |
| `vendor` | String(120) | NULL | Бренд |
| `description` | String(2000) | NULL | Описание; у большинства магазинов NULL (решает коннектор, `description_of`) |
| `category_key` | String(40) | NULL, FK → `categories.key` ON DELETE SET NULL | Наш атомик (D-44). NULL, пока узел фида не смаплен (→ `UNMAPPED`) |
| `external_category_id` | String(60) | NULL | Узел фида — ключ в `shop_category_map` |
| `external_category_path` | String(500) | NULL | Путь узла в дереве фида |
| `category_from_title` | Boolean | NOT NULL, default false | Атомик определён словом названия, а не узлом фида; решение модератора по узлу такие карточки не переклеивает |
| `exclusion_reason` | String(120) | NULL | Почему карточка погашена (`excluded_word:носки`, `excluded_node:…`, `ignored_node`, `bad_out_url_scheme`); NULL у живой |
| `price` | Integer | NOT NULL | Цена, целые рубли |
| `old_price` | Integer | NULL | Старая цена из фида. Не показывается (D-0.25) и не идёт в скор и фильтры |
| `pictures` | JSONB | NOT NULL, server_default `'[]'` | Картинки в порядке фида: `str` (оригинал CDN) или `{src, preview_key, band_key, blurhash, w, h}` после воркера `shop_media` (ключи `shop/…` в нашем S3) |
| `picture_blur` | String(500) | NULL | Ключ полосы первой обработанной картинки |
| `frame_analysis` | JSONB | NULL | Порядок кадров от нейронки (D-0.46, `services/shop_frames.py`): `{v, model, at, batch_id, order, confidence, frames, usage}` или неудача `{v, srcs, error, attempts}`. `pictures` всегда в порядке магазина, перестановка применяется при чтении |
| `attrs` | JSONB | NOT NULL, server_default `'{}'` | `color`, `color_rgb`, `materials[]`, `season`, `branch` (`women` / `kids`) |
| `has_sizes` | Boolean | NOT NULL, default false | false — в фиде нет размеров («Размеры на сайте магазина») |
| `sizes_in_stock` | ARRAY(String(24)) | NULL | Коды `ItemSize` SKU в наличии (`stock > 0` или неизвестен), материализовано из `shop_skus` при каждом снятии (D-0.49). NULL — ни одного распознанного размера в наличии |
| `out_url` | String(2000) | NOT NULL | Партнёрская ссылка с плейсхолдером subid; подстановка — в `POST /shop/products/{id}/out` |
| `destination_url` | String(2000) | NULL | Прямой URL товара без партнёрской обёртки, для сверки |
| `erid` | String(60) | NULL | Токен ОРД для строки маркировки (D-0.31); NULL → `shop_stores.erid_default` |
| `available` | Boolean | NOT NULL, default true | Наличие по данным фида |
| `status` | Enum `ShopProductStatus` (`shop_product_status`) | NOT NULL, default `UNMAPPED` | Жизненный цикл карточки (13.15) |
| `first_seen_at` | DateTime(tz) | NOT NULL, server_default now() | Первое появление |
| `last_seen_at` | DateTime(tz) | NOT NULL, server_default now() | Последнее снятие, где карточка была |
| `missing_streak` | Integer | NOT NULL, default 0 | Сколько снятий подряд карточки нет; два подряд → `SOLD_OUT` |
| `content_hash` | String(64) | NULL | sha256 нормализованной карточки: снятие пропускает UPDATE, если хэш тот же |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения и индексы:** `uq_shop_product_store_external (store_id, external_key)`; `ix_shop_products_store_status (store_id, status)`; `ix_shop_products_category_key`; `ix_shop_products_last_seen_at`; `ix_shop_products_sizes_in_stock` — **GIN** по `sizes_in_stock` (фильтр «Мой размер» через `&&`).

#### `shop_skus` — размер внутри карточки (`backend/app/models/shop.py`, `ShopSku`)

Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `product_id` | BigInteger | NOT NULL, FK → `shop_products.id` ON DELETE CASCADE | Карточка |
| `external_id` | String(120) | NOT NULL | offer id в фиде |
| `size_label` | String(40) | NOT NULL | Метка как в фиде («XS», «44», «One Size») |
| `size` | Enum `ItemSize` (`item_size`) | NULL | Наша шкала (D-52) через таблицу соответствия коннектора; NULL — метка не распознана. Тип общий с `items.size` |
| `stock` | Integer | NULL | Остаток; NULL — сеть не отдаёт |
| `price` | Integer | NULL | Рубли; NULL — цена карточки |
| `out_url` | String(2000) | NULL | Ссылка на размер (с плейсхолдером subid); NULL — ссылка карточки |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Уникальность:** `uq_shop_sku_product_external (product_id, external_id)`.

#### `shop_category_map` — узел фида → наш атомик (`backend/app/models/shop.py`, `ShopCategoryMap`)

По магазину. Узел без записи получает `PENDING` и попадает в очередь CRM; решение принимается один раз. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `store_id` | BigInteger | NOT NULL, FK → `shop_stores.id` ON DELETE CASCADE | Магазин |
| `external_category_id` | String(60) | NOT NULL | Узел фида |
| `external_path` | String(500) | NULL | Путь узла («Женщинам / Одежда / Джинсы») |
| `category_key` | String(40) | NULL, FK → `categories.key` ON DELETE SET NULL | Наш атомик |
| `status` | Enum `ShopCategoryMapStatus` (`shop_category_map_status`) | NOT NULL, default `PENDING` | Как узел получил атомик (13.15) |
| `decided_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Модератор ручного решения; NULL у `AUTO` |
| `decided_at` | DateTime(tz) | NULL | Когда решено |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Уникальность:** `uq_shop_category_map_store_external (store_id, external_category_id)`.

#### `shop_favorites` — сохранённый товар (`backend/app/models/shop.py`, `ShopFavorite`)

Свайп вправо в Shop (D-0.21). Бесплатно, без холда. Экран «Избранное» склеивает эти строки с `favorites` по `created_at`. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Кто сохранил |
| `product_id` | BigInteger | NOT NULL, index, FK → `shop_products.id` ON DELETE CASCADE | Товар |
| `saved_price` | Integer | NOT NULL | Цена на момент сохранения; снятие фида её не трогает (чип «Дешевле на N ₽») |
| `seen_at` | DateTime(tz) | NULL | NULL — не просмотрено во вкладке (идёт в счётчик на сердце); `POST /favorites/seen` ставит всем |

**Ограничения и индексы:** `uq_shop_favorite_user_product (user_id, product_id)`, `ix_shop_favorites_user_created (user_id, created_at)`, `ix_shop_favorites_product_id`.

#### `shop_swipes_left` — скрытый товар (`backend/app/models/shop.py`, `ShopSwipeLeft`)

Свайп влево в Shop: не показывать до `until` (7 дней, D-0.9), потом карточка может вернуться. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Кто скрыл |
| `product_id` | BigInteger | NOT NULL, index, FK → `shop_products.id` ON DELETE CASCADE | Товар |
| `until` | DateTime(tz) | NOT NULL | До какого момента скрыт; повторный свайп сдвигает срок (upsert) |
| `filtered` | Boolean | NULL | Скип под активным фильтром ленты (M14): во вкус с весом `taste_filtered_skip_w`. NULL — клиент не сообщил |

**Ограничения и индексы:** `uq_shop_swipe_left_user_product (user_id, product_id)`, `ix_shop_swipes_left_user_until (user_id, until)`, `ix_shop_swipes_left_product_id`.

#### `shop_out_clicks` — уход к магазину (`backend/app/models/shop.py`, `ShopOutClick`)

Для метрики и сверки с кабинетом сети. Append-only и **без FK на `users`**: только `subid` — хэш сессии, тот же, что подставлен в партнёрскую ссылку (D-60). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `product_id` | BigInteger | NULL, index, FK → `shop_products.id` ON DELETE SET NULL | Товар |
| `sku_id` | BigInteger | NULL, FK → `shop_skus.id` ON DELETE SET NULL | Размер |
| `subid` | String(64) | NULL | sha256-хэш сессии. NULL после ретенции 12 мес. (security 21.09 M-4) |

**Индексы:** `ix_shop_out_clicks_created_at`, `ix_shop_out_clicks_product_id`.

#### `shop_out_intents` — намерение «ушла в магазин» (`backend/app/models/shop_out_intent.py`)

D-0.49, фаза B. Самый сильный сигнал вкуса в ленте магазинов (+4 в лесенке). Отдельная таблица, потому что `user_id` и `subid` не должны встречаться ни в одной строке (D-60). Защита от джойна с `shop_out_clicks` (security 24.09, M-1): товара в открытом виде нет — только `product_token = HMAC(секрет, user_id:product_id)`; `created_at` огрублён до суток UTC (`coarse_day`); `id` случайный 63-битный (`random_id`), не из последовательности; запись — отдельной транзакцией после коммита клика. Хранение 120 дней (`shop_intent_retention_days`, `purge_shop_out_intents`), при удалении аккаунта — сразу. Mixin: `id`, `created_at`, но оба значения задаёт код (`id=random_id()`, `created_at=coarse_day()` в `services/shop_service.py`), а не последовательность и `now()`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Кто ушёл |
| `product_token` | String(32) | NULL | HMAC пары (человек, товар). NULL у строк до миграции `a5df84339801` |
| `store_id` | BigInteger | NULL, FK → `shop_stores.id` ON DELETE SET NULL | Магазин (для вкуса по магазину) |
| `category_key` | String(40) | NULL | Снимок атомика на момент ухода, без FK |

**Индексы:** `ix_shop_out_intents_user_created (user_id, created_at)`. **Снято:** колонка `product_id` и индекс `ix_shop_out_intents_product_id` (миграция `a5df84339801`, security M-1).

#### `shop_interactions` — журнал решений по карточкам Shop (`backend/app/models/shop_interaction.py`)

План ленты 25.09, S-LOG. Близнец `item_interactions`. Исходы `HEART` / `UNHEART` / `SKIP` / `WARDROBE`; **исхода OUT нет и не будет** (уход живёт только в `shop_out_intents`). Пишется только при `feed_signals_enabled`, в той же транзакции, что действие. Без unique `(user_id, product_id)`. Ретеншн: строка 90 дней (`interaction_retention_days`), колонки `POSITION_COLUMNS` (`position`, `session_seq`, `explore`, `deck_position`, `page_seq`, `explore_propensity`, `variant`, `policy_version`, `client_version`, `cold_start_variant`) обнуляются через 14 дней; `lane` сюда не входит и живёт со строкой. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Кто решал |
| `product_id` | BigInteger | NULL, FK → `shop_products.id` ON DELETE SET NULL | Товар |
| `store_id` | BigInteger | NULL, FK → `shop_stores.id` ON DELETE SET NULL | Магазин |
| `outcome` | Enum `ShopInteractionOutcome` (`shop_interaction_outcome`) | NOT NULL | 13.15 |
| `lane` | String(16) | NOT NULL, CHECK | `ADULT` или `KIDS_SHOP` (по ветке `attrs.branch` товара) |
| `category_key`, `group_key` | String(40) | NULL | Снимки на момент решения |
| `color_family` | String(24) | NULL | Семья цвета (`shop_features.effective_color`) |
| `dwell_ms` | Integer | NULL | Время на карточке |
| `photo_views` | SmallInteger | NULL | Пролистано фото |
| `zoomed` | Boolean | NULL | Приближала |
| `position`, `session_seq` | SmallInteger | NULL | Позиция и номер в сессии |
| `explore` | Boolean | NULL | ε-показ (присылает клиент) |
| `info_opened` | Boolean | NULL | Второй экран карточки до решения |
| `price_band` | SmallInteger | NULL | Ценовая полоса товара на момент решения |
| `filtered` | Boolean | NULL | Скип под активным фильтром (M14) |
| `deck_position`, `page_seq` | SmallInteger | NULL | Серверный лог выдачи |
| `explore_propensity` | Float | NULL | Вероятность ε-пина |
| `variant` | String(8) | NULL | Плечо холдаута |
| `policy_version` | String(24) | NULL | Формула страницы |
| `client_version` | String(20) | NULL | Версия приложения |
| `cold_start_variant` | String(16) | NULL | Сборка первой страницы новичка |

**Ограничения и индексы:** `ck_shop_interactions_lane` (`lane IN ('ADULT', 'KIDS_SHOP')`), `ix_shop_interactions_user_created (user_id, created_at)`, `ix_shop_interactions_created_brin` (BRIN).

#### `shop_product_features` — признаки товара для ленты (`backend/app/models/shop_product_features.py`, `ShopProductFeatures`)

План ленты 25.09, Ф3. Одна строка на карточку, два источника: **фид** (`feed_*`, `price_band`, пишет ночное снятие `shop_features.refresh_store_feed`) и **Sonnet** (оси атрибутов, пишет сбор партии `shop_frames`). `source = sonnet` всегда вытесняет фид. Валидность ответа Sonnet привязана к подписи набора кадров (`sig`). `store_id` продублирован ради сноса по магазину одной командой. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `product_id` | BigInteger | **PK**, FK → `shop_products.id` ON DELETE CASCADE | Карточка |
| `store_id` | BigInteger | NOT NULL, index, FK → `shop_stores.id` ON DELETE CASCADE | Магазин |
| `source` | String(8) | NOT NULL, default `feed`, CHECK | Чья разметка действует: `feed` / `sonnet` |
| `feed_color` | String(16) | NULL | Семья цвета по слову фида |
| `feed_gender` | String(8) | NULL | Пол детской вещи по сегменту фида: `GIRL` / `BOY` / `UNISEX` |
| `price_band` | SmallInteger | NULL | Ценовая полоса: 0 — до 1 000 ₽ … 5 — от 10 000 ₽ |
| `color_primary`, `color_secondary` | String(16) | NULL | Цвет от Sonnet |
| `color_confidence` | Float | NULL | Уверенность в цвете |
| `print`, `fit`, `length`, `silhouette`, `material_look` | String(16) | NULL | Оси атрибутов (тот же словарь, что у Даром) |
| `style_tags` | ARRAY(String(16)) | NULL | Теги стиля |
| `warmth` | String(8) | NULL | Утепление |
| `kids_gender` | String(8) | NULL | На кого рассчитана вещь: `GIRL` / `BOY` / `UNISEX` / `UNCLEAR` |
| `attrs_confidence` | Float | NULL | Уверенность в блоке |
| `version` | SmallInteger | NOT NULL, default 0 | Версия запроса (`shop_frames.ATTRS_VERSION`) |
| `sig` | String(16) | NULL | Подпись набора кадров |
| `cache_key` | String(100) | NULL, index | Ключ в `shop_attr_cache` |
| `model` | String(80) | NULL | Модель |
| `batch_id` | String(80) | NULL | Партия |
| `attrs_at` | DateTime(tz) | NULL | Когда получен ответ |
| `attempts` | SmallInteger | NOT NULL, default 0 | Неудачи на один набор кадров |
| `attempt_sig` | String(16) | NULL | Набор кадров, к которому относятся попытки |
| `error` | String(120) | NULL | Последняя ошибка |
| `created_at` | DateTime(tz) | NOT NULL, server_default now() | Создание |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения и индексы:** `ck_shop_product_features_source` (`source IN ('feed', 'sonnet')`), `ix_shop_product_features_store`, `ix_shop_product_features_cache_key`.

#### `shop_attr_cache` — кэш ответов по картинке (`backend/app/models/shop_product_features.py`, `ShopAttrCache`)

Перевыпущенная карточка и дубли между магазинами получают разметку без повторной оплаты. Ключ — хэш байтов кадра + ключ категории. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `key` | String(100) | **PK** | Хэш кадра + категория |
| `version` | SmallInteger | NOT NULL | Версия запроса |
| `attrs` | JSONB | NOT NULL | Провалидированный ответ, без свободного текста |
| `store_ids` | ARRAY(BigInteger) | NOT NULL, server_default `'{}'` | Все магазины, откуда пришла картинка; снесли последний — запись удаляется |
| `model` | String(80) | NULL | Модель |
| `created_at` | DateTime(tz) | NOT NULL, server_default now() | Создание |
| `last_used_at` | DateTime(tz) | NOT NULL, server_default now() | Последнее использование |

#### `shop_frame_batches` — партия запросов на порядок кадров (`backend/app/models/shop.py`, `ShopFrameBatch`)

D-0.46. Одна строка на batch Anthropic. Результат применяется, только если `srcs` позиции те же, что при отправке. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `batch_id` | String(80) | NOT NULL, unique | id партии у провайдера |
| `model` | String(80) | NOT NULL | Модель |
| `status` | String(20) | NOT NULL, default `in_progress` | `in_progress` → `ended` (применено) / `abandoned` (не завершилась в срок) |
| `items` | JSONB | NOT NULL, server_default `'{}'` | Снимок отправленного: `{custom_id: {product_id, srcs}}` |
| `counts` | JSONB | NULL | Итог: `{applied, kept, discarded, errored, expired, invalid}` |
| `usage` | JSONB | NULL | Токены |
| `ended_at` | DateTime(tz) | NULL | Завершение |

**Уникальность:** `uq_shop_frame_batches_batch_id (batch_id)`.

### 13.8. Гардероб и образы

Контекст продукта — §8; контракт ручек — §17.

#### `wardrobe_items` — вещь в личном гардеробе (`backend/app/models/wardrobe_item.py`)

D-66. Это **не** `items` (публикация в ленту с модерацией, ценой и статусами) и **не** `favorites`. Родительской строки «Гардероб» нет: вещь привязана к пользователю напрямую. Фото — **снимок**, скопированный в приватный ключ `wardrobe/` при добавлении, а не живая ссылка на `items.photos`: гардероб переживает уход вещи из ленты, очистку фото и физическое удаление `Item`. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец шкафа |
| `source_type` | Enum `WardrobeSourceType` (`wardrobe_source_type`) | NOT NULL | `OWN` / `FEED_ITEM` / `SHOP_PRODUCT` (13.15) |
| `item_id` | BigInteger | NULL, index, FK → `items.id` ON DELETE SET NULL | Источник для `FEED_ITEM` (чужая вещь из ленты) |
| `shop_product_id` | BigInteger | NULL, index, FK → `shop_products.id` ON DELETE SET NULL | Источник для `SHOP_PRODUCT`. При уходе товара из каталога гаснет только кнопка «в магазин» |
| `original_photo_key` | String | NOT NULL | Снимок фото в приватном ключе |
| `cutout_photo_key` | String | NULL | Вырезка фона (PNG с альфой); NULL, пока воркер не закончил |
| `bg_status` | Enum `BgStatus` (`wardrobe_bg_status`) | NOT NULL, default `PENDING` | Состояние вырезки фона (13.15) |
| `bg_retry_count` | Integer | NOT NULL, default 0 | Повторы вырезки |
| `bg_packshot` | Boolean | NULL | Платный пэкшот fashn отработал (кредит списан) (D-136). NULL — «не знаем» (до 2026-09-07 или при выключенном пэкшоте) |
| `shop_frame_packshot` | Boolean | NULL | Кадр товара, уехавший в шкаф, уже был пэкшотом (22.09): воркер не платит за перерисовку. NULL — не из магазина или до 22.09; читается как «не платить» |
| `shop_frame_cropped` | Boolean | NULL | Кадр товара срезан до рамки вещи от нейронки (D-0.46, 23.09). NULL — не из магазина или до 23.09; false — рамки не было |
| `display_mode` | Enum `WardrobeDisplayMode` (`wardrobe_display_mode`) | NOT NULL, default `AUTO` | Какое фото показывать (13.15) |
| `group_key` | String(32) | NULL | Тип-группа (`Category.group_key`) для слотов образа и гейта примерки `TRYON_FIT_GROUPS`. У `FEED_ITEM` — от категории источника, у `OWN` — из мини-тега или автодетекта (D-67) |
| `category_key` | String(40) | NULL | Снимок атомика источника строкой, не FK (B-77). NULL у `OWN` и до B-77 |
| `custom_category_id` | BigInteger | NULL, index, FK → `wardrobe_custom_categories.id` ON DELETE SET NULL | Пользовательская «полка» поверх группы (D-94) |
| `warmth` | Enum `WardrobeWarmth` (`wardrobe_warmth`) | NULL | Утепление `LIGHT`/`MID`/`WARM` (D-118). NULL — рабочее значение: считается по кривой группы |
| `visual_attrs` | JSONB | NULL | Девять визуальных осей (feed-signals §12.2). `OWN` — перевалидированное эхо детекта, `FEED_ITEM` — снимок `moderation_meta['visual_attrs']`. Пустой dict не пишется |
| `title` | String(120) | NULL | `FEED_ITEM` — снимок названия; `OWN` — ввод или автодетект (D-67) |
| `sort_order` | Integer | NULL | Ручной порядок в шкафу (D-95). NULL — не переставлялась, такие идут первыми по новизне |
| `reviewed_at` | DateTime(tz) | NULL | Когда в последний раз приняли решение в «разборе» (D-137) |
| `review_decision` | Enum `WardrobeReviewDecision` (`wardrobe_review_decision`) | NULL | `KEEP` / `LATER`; NULL — не разбирали. Срок — предикат от настройки, не дата |
| `published_item_id` | BigInteger | NULL, FK → `items.id` ON DELETE SET NULL | Эта вещь шкафа опубликована в ленту этим `Item` (D-137 FR-3). Отдельно от `item_id`, у которого обратный смысл |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:**
- `uq_wardrobe_user_feed_item` — частичный уникальный `(user_id, item_id) WHERE source_type = 'FEED_ITEM'` (повторное добавление из ленты идемпотентно).
- `uq_wardrobe_user_shop_product` — частичный уникальный `(user_id, shop_product_id) WHERE source_type = 'SHOP_PRODUCT'`.
- `uq_wardrobe_published_item` — частичный уникальный `(published_item_id) WHERE source_type = 'OWN' AND published_item_id IS NOT NULL` (одна публикация — одна вещь шкафа).
- `ix_wardrobe_items_review_deck` — частичный `(user_id, created_at) WHERE source_type = 'OWN'` (колода разбора, D-142).
- `ix_wardrobe_items_user_order` — выражения `(user_id, (sort_order IS NOT NULL), COALESCE(sort_order, 0), (-id))` для keyset-курсора (D-142).
- Одиночные: `ix_wardrobe_items_user_id`, `ix_wardrobe_items_item_id`, `ix_wardrobe_items_shop_product_id`, `ix_wardrobe_items_custom_category_id`.

**Снято:** индекс `ix_wardrobe_items_user_reviewed (user_id, reviewed_at)` — мёртвый, заменён `ix_wardrobe_items_review_deck` (D-142, миграция `b3c8d1e57a24`).

#### `wardrobe_custom_categories` — пользовательская «полка» (`backend/app/models/wardrobe_custom_category.py`)

D-94. Живёт поверх 10-групповой таксономии: `wardrobe_items.group_key` сохраняет группу (от неё зависят примерка и слоты), полка — для фильтров и пикеров. Имя уходит в промпт детекта, поэтому нормализуется жёстко (`wardrobe_service.normalize_custom_name`; docstring модели называет её по старому имени `_normalize_custom_name`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец |
| `name` | String(24) | NOT NULL | Имя полки |

**Индексы:** `uq_wardrobe_custom_cat_user_name` — уникальный по `(user_id, lower(name))`; `ix_wardrobe_custom_categories_user_id`.

#### `wardrobe_drawer_prefs` — настройки «комода» (`backend/app/models/wardrobe_drawer_pref.py`)

D-95 (порядок) и D-99 (расцветки). Одна строка на пользователя; клиент мержит с фактическим набором ящиков. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `drawer_order` | JSON | NOT NULL | Массив ключей ящиков (бакеты + `c<id>` полок) |
| `drawer_colors` | JSON | NOT NULL, server_default `'{}'` | Ключ ящика → ключ расцветки (`{"TOPS": "mauve", "c3": "sage"}`) |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

#### `looks` — образ (`backend/app/models/look.py`)

D-66. Набор вещей гардероба по слотам, 1:N через `look_items`. Одна таблица держит два вида образов, их различает `daily_on`: `NULL` — образ, собранный и сохранённый человеком (считается в кап 20); дата — предложение автоподбора «образ дня» на эту дату (в кап не считается). Образы дня пишутся в эту же таблицу по решению владельца 2026-08-25. Строки образов дня сами служат историей показов (ротация, стабильность за день). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец |
| `title` | String(120) | NULL | Название |
| `daily_on` | Date | NULL | Дата образа дня; NULL — сохранённый образ |
| `tryon_result_key` | String(255) | NULL | S3-ключ последнего результата примерки цепочкой (§4.1), перезаписывается каждым прогоном |
| `tryon_failed_slot` | String(16) | NULL | Не NULL — кадр частичный (этот слот надеть не вышло) |
| `rendered_on_preset` | Boolean | NULL | На ком нарисован кадр: true — готовая фигура, false — своё фото (D-123, D-135). NULL — легаси |
| `tryon_charge_refunded` | Boolean | NOT NULL, default false | Durable-маркер «за эту примерку уже вернули списание» (аудит 2.9), против двойного возврата при ретрае |
| `src_look_id` | BigInteger | NULL, **без FK** | Из какого образа дня сделана копия (D-120) |
| `mannequin` | Boolean | NOT NULL, default true | Показывать ли силуэт формы под вещами (D-119) — свойство образа |
| `off_weather` | Boolean | NOT NULL, default false | Образ собран мимо погоды (аварийный ослабленный проход подбора, B-77 этап 2) |
| `hidden_at` | DateTime(tz) | NULL | Человек убрал это предложение (D-121, только образы дня). Строка остаётся как память ротации |
| `shown_at` | DateTime(tz) | NULL | Первая выдача слейта с погодой; пишется один раз |
| `shown_as` | JSONB | NULL | Что увидел человек: сырые величины погоды, готовая подпись и баллы вещей на тот момент (`look_caption`, `api/wardrobe._remember_shown`) |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `uq_look_copy_source` — частичный уникальный `(user_id, src_look_id) WHERE src_look_id IS NOT NULL` (сохранение образа дня идемпотентно, миграция `f1a6d2c8e470`); `ix_looks_user_daily` — частичный `(user_id, daily_on) WHERE daily_on IS NOT NULL`; `ix_looks_user_id`.

#### `look_items` — вещь в слоте образа (`backend/app/models/look_item.py`)

D-66. Одна вещь на слот, кроме `ACCESSORY` (несколько, потолок в сервисе). Оба FK с CASCADE. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `look_id` | BigInteger | NOT NULL, index, FK → `looks.id` ON DELETE CASCADE | Образ |
| `wardrobe_item_id` | BigInteger | NOT NULL, index, FK → `wardrobe_items.id` ON DELETE CASCADE | Вещь |
| `slot` | Enum `LookSlot` (`look_slot`) | NOT NULL | Слот (13.15) |
| `layout_dx`, `layout_dy` | Float | NULL | Ручная раскладка (D-119): **дельта** к детерминированной позе в долях кадра (−1…1) |
| `layout_scale` | Float | NULL | Множитель к автоматическому размеру (0.5…2) |
| `layout_deg` | Float | NULL | Градусы поверх наклона из позы |
| `layout_z` | Integer | NULL | Вынос на передний план — счётчик (выше тот, кого тронули позже). NULL — порядок слоёв семантический (D-98) |

Все четыре `layout_*` NULL — раскладка как до D-119.

**Индексы:** `uq_look_slot_single` — частичный уникальный `(look_id, slot) WHERE slot != 'ACCESSORY'`; `ix_look_items_look_id`, `ix_look_items_wardrobe_item_id`.

### 13.9. Примерка и платежи

Касса D-55 продаёт только кредиты примерки; баллы за деньги не продаются и не конвертируются (docstring `tryon_credit.py`: юр. инвариант D-14/D-55). Контекст — §9.

#### `payments` — платёж ЮKassa за пакет примерок (`backend/app/models/payment.py`)

D-55. Цена и размер пакета — **снимок** на момент создания. Вебхук не доверяет своему телу: платёж перечитывается из API ЮKassa, сумма сверяется со снимком. Статусная машина — `PaymentStatus` (13.15). Без mixin: свой строковый PK и свой `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `id` | String(36) | **PK** | uuid4, он же `Idempotence-Key` запроса создания в ЮKassa |
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Покупатель |
| `product_key` | String(32) | NOT NULL | Ключ пакета (`tryon_1`, `tryon_10`, …) |
| `amount_rub` | Integer | NOT NULL | Снимок цены, целые рубли |
| `credits` | Integer | NOT NULL | Снимок размера пакета |
| `status` | Enum `PaymentStatus` (`payment_status`) | NOT NULL, default `PENDING` | 13.15 |
| `channel` | String(16) | NOT NULL | `app` / `landing` / `bot` — аналитика воронки, не бизнес-логика |
| `yookassa_id` | String(64) | NULL, unique | id платежа в ЮKassa; NULL до успешного создания. Unique — один их платёж не зачислится в два наших |
| `confirmation_url` | String(500) | NULL | Страница оплаты; отдаётся повторно при анти-дабл-сабмите |
| `refunded_kop` | Integer | NOT NULL, default 0 | Накопительная сумма возвратов **в копейках** (аудит 2.1; колонка переименована из `refunded_rub` миграцией `c3e5a90f4721`) |
| `refunded_credits` | Integer | NOT NULL, default 0 | Сколько кредитов снято возвратами |
| `created_at` | DateTime(tz) | NOT NULL, server_default now() | Создание |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `ix_payments_user_id`; unique `yookassa_id`; `ix_payments_status_created` — частичный по `(status, created_at) WHERE yookassa_id IS NOT NULL` для крон-сверки. **Последний есть только в миграции** `a4c91e73b8d2`, в модели не объявлен.

#### `tryon_credits` — журнал кредитов примерки (`backend/app/models/tryon_credit.py`)

D-55. Append-only, **единственный источник баланса примерок**: `balance = SUM(amount)` отдельно по каждому кошельку (`TRYON` — одиночные примерки, `LOOK` — примерки образа; конвертации нет). Зеркало `points_transactions`, отдельное пространство advisory-локов (`billing_service`). Поглотил счётчик `users.tryon_used` (D-57 → D-55). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец баланса |
| `wallet` | Enum `CreditWallet` (`credit_wallet`) | NOT NULL, default `TRYON` | Кошелёк (амендмент 2026-07-29) |
| `type` | Enum `TryonCreditType` (`tryon_credit_type`) | NOT NULL | Тип строки (13.15) |
| `amount` | Integer | NOT NULL | Знаковое целое; `SPEND` всегда −1 |
| `related_payment_id` | String(36) | NULL, FK → `payments.id` ON DELETE SET NULL | Платёж для `PURCHASE` / `REFUND_CLAWBACK` |
| `idempotency_key` | String(120) | NOT NULL, unique | Ключ логической мутации |

**Индексы:** `ix_tryon_credits_user_created (user_id, created_at)`, `ix_tryon_credits_user_id`, unique `idempotency_key`; `ix_tryon_credits_user_wallet (user_id, wallet)` — **только в миграции** `d6f8b0c2e4a5`, в модели не объявлен.

**Ключи идемпотентности в коде** (`services/billing_service.py`): `welcome:{user_id}`, `purchase:{payment_id}`, `botbonus:{user_id}`, `spend:{request_key}`, `spend:{request_key}:revert`, `refund:{refund_id}`, `adjust:{ticket}:{user_id}:{wallet}`.

#### `tryon_results` — сохранённый результат одиночной примерки (`backend/app/models/tryon_result.py`)

Аудит 2.4. Результат примерки образа хранится в `looks.tryon_result_key`; одиночные раньше жили только в presigned-ссылке. Хранится ключ в приватном бакете (РФ), ссылка пересоздаётся при выдаче. Удаляется вместе с учётной записью (`account_service`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, FK → `users.id` ON DELETE CASCADE | Владелец |
| `item_id` | BigInteger | NULL, FK → `items.id` ON DELETE SET NULL | Примеренная вещь; удаление вещи результат не уносит |
| `result_key` | String(255) | NOT NULL | S3-ключ картинки |

**Индексы:** `ix_tryon_results_user_created (user_id, created_at)`, `ix_tryon_results_item (item_id)`.

### 13.10. Уведомления и бот

Контекст — §12.

#### `device_tokens` — цель доставки пуша (`backend/app/models/device_token.py`)

D-30 / D-129. **Уникален токен**, а не пара (user, platform) — разворот прежнего решения (миграция `a7d3c9f2b418`): без `UNIQUE(token)` пуш мог уйти чужому человеку на том же телефоне, а мёртвые токены (FCM `UNREGISTERED`, APNs `410` возвращают значение токена) нечем было бы чистить. При новом входе строка переезжает к последнему вошедшему. Пуш несёт только `event_type` + `entity_id` (+ константный текст при `push_copy_mode="alert"`). Удаляется каскадом и явно при удалении аккаунта. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Владелец устройства |
| `token` | String(500) | NOT NULL, unique | Push-токен |
| `platform` | String(30) | NOT NULL | `fcm` / `ios` по комментарию модели; API (`api/push.py`, `_PLATFORMS`) временно принимает и `rustore` — по комментарию там его шлют Android-клиенты, транспорта под него нет, такие строки ничего не доставляют |
| `app_version` | String(20) | NULL | Версия сборки — только для разбора мёртвых токенов, в аналитику не уходит |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения:** `uq_device_token_token (token)`, `ix_device_tokens_user_id`. **Снято:** `uq_device_token_user_platform (user_id, platform)` (миграция `a7d3c9f2b418`, D-129). В комментарии модели платформы `fcm | ios`, но валидатор регистрации пропускает ещё `rustore` (см. `platform` выше).

#### `telegram_links` — привязка Telegram-чата (`backend/app/models/telegram_link.py`, `TelegramLink`)

D-65 FR-2, использует D-55 PR-B2. Один `chat_id` = один активный аккаунт: при перепривязке у старого пользователя `chat_id → NULL` + `DISABLED`, строка остаётся аудитом. Привязка — только из аутентифицированной сессии по одноразовому токену (Valkey `tg:link:*`, TTL 10 мин); бот никогда не логинит (149-ФЗ ч. 10 ст. 8). Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `chat_id` | BigInteger | NULL, unique | Чат; NULL освобождает слот при перепривязке |
| `state` | Enum `TelegramLinkState` (`telegram_link_state`) | NOT NULL, default `ACTIVE` | 13.15 |
| `linked_at` | DateTime(tz) | NOT NULL, server_default now() | Привязка |
| `disabled_at` | DateTime(tz) | NULL | Отвязка |
| `created_at` | DateTime(tz) | NOT NULL, server_default now() | Создание |

#### `tg_bonus_chats` — анти-фарм бонуса бота (`backend/app/models/telegram_link.py`, `TgBonusChat`)

`BOT_BONUS` (кредит примерки) выдаётся один раз на пользователя (ключ журнала `botbonus:{uid}`) **и** один раз на Telegram-аккаунт (строка здесь). Перепривязка чата второй бонус не даёт. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `chat_id` | BigInteger | **PK** | Чат, уже получивший бонус |
| `created_at` | DateTime(tz) | NOT NULL, server_default now() | Когда |

#### `ops_notify_targets` — адресаты служебных уведомлений (`backend/app/models/ops_notify_target.py`)

D-88. Куда уходят служебные уведомления оператора в Telegram. Таблица, а не env: адресат меняется чаще деплоя. `MODERATOR` — цель следует за человеком (`user_id`, чат резолвится через `telegram_links` в момент отправки); `CHAT` — служебная группа с ботом (сырой `chat_id`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `kind` | Enum `OpsNotifyTargetKind` (`ops_notify_target_kind`) | NOT NULL | `MODERATOR` / `CHAT` |
| `user_id` | BigInteger | NULL, index, FK → `users.id` ON DELETE CASCADE | Для `MODERATOR` |
| `chat_id` | BigInteger | NULL | Для `CHAT` (у групп отрицательный) |
| `enabled` | Boolean | NOT NULL, default true | Включена ли цель |
| `created_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто добавил |
| `last_sent_at` | DateTime(tz) | NULL | Последняя доставка |
| `last_error` | String(200) | NULL | Последняя ошибка доставки — недоставка должна быть видна |
| `last_error_at` | DateTime(tz) | NULL | Когда |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `ix_ops_notify_targets_user_id`; **только в миграции** `e7c2a1946f30` (в модели не объявлены): `uq_ops_notify_targets_user` — частичный уникальный `(user_id) WHERE user_id IS NOT NULL` (один человек — одна цель) и `uq_ops_notify_targets_chat` — частичный уникальный `(chat_id) WHERE chat_id IS NOT NULL`. CHECK на согласованность `kind` с `user_id`/`chat_id` в схеме нет.

### 13.11. Офлайн-события

Контекст — §11.

#### `events` — анонс офлайн-свопа (`backend/app/models/event.py`, `Event`)

D-49. Публикует **только модератор**, пользовательских событий нет. Пользователь видит анонс (первый раз полноэкранно, потом плашкой на ленте). Адрес **точный** (публичная площадка) — без D-43-обфускации, в отличие от точки передачи вещи. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `title` | String(120) | NOT NULL | Заголовок |
| `description` | String(2000) | NULL | Описание |
| `city` | String(80) | NOT NULL, index | Город-таргет; обязан быть из того же канонического набора, что пикер онбординга (D-17), иначе не совпадёт с `users.city` |
| `address` | String(300) | NOT NULL | Точный публичный адрес |
| `lat`, `lon` | Float | NOT NULL | Точные координаты площадки |
| `starts_at` | DateTime(tz) | NOT NULL | Начало |
| `ends_at` | DateTime(tz) | NOT NULL, index | Конец. `GET /events/active` фильтрует `status = PUBLISHED AND ends_at > now`, поэтому отставший воркер не покажет прошедшее событие |
| `cover_image` | String(500) | NULL | S3-ключ обложки (D-06), presigned при чтении. NULL — шаблонная обложка на клиенте |
| `status` | Enum `EventStatus` (`event_status`) | NOT NULL, index, default `DRAFT` | 13.15 |
| `published_at` | DateTime(tz) | NULL | Публикация |
| `cancelled_at` | DateTime(tz) | NULL | Отмена |
| `created_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Модератор-автор (аудит CRM). В аннотации модели `Mapped[int]`, но колонка `nullable=True` |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `ix_events_active (status, city, ends_at)`, `ix_events_city`, `ix_events_ends_at`, `ix_events_status`.

#### `event_seen` — «видел событие» (`backend/app/models/event.py`, `EventSeen`)

D-49. Серверный источник правды «полноэкранно или плашкой»; переживает переустановку и второе устройство. Без mixin: составной PK и собственный `seen_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Пользователь |
| `event_id` | BigInteger | **PK**, FK → `events.id` ON DELETE CASCADE | Событие |
| `seen_at` | DateTime(tz) | NOT NULL, server_default now() | Когда увидел |

Составной PK `(user_id, event_id)` — одновременно ключ идемпотентности вставки (`ON CONFLICT DO NOTHING`) и индекс «что видел пользователь».

### 13.12. CRM, аудит и раздел «Деньги»

Контекст — §15. Все `/admin/*` проверяют `users.is_moderator`; операторская учётка — это строка `users` с `phone = admin:{login}` плюс строка `admin_accounts` (D-139).

#### `admin_accounts` — именная учётка оператора CRM (`backend/app/models/admin_account.py`)

D-139 (в коде помечено «draft»). Логин + пароль + обязательный passkey. Учётка висит на своей строке `users` (`phone = admin:{login}`, `is_moderator = true`), поэтому `admin_audit_log.moderator_id` и `events.created_by` указывают на конкретного человека. Супер-админ (`ADMIN_USER_ID`) строки здесь не имеет (R-24). Наличие строки и означает «ключ обязателен всегда» (R-28), отдельного флага MFA нет. Удаления нет — только `disabled_at` (R-21, R-23). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, unique, FK → `users.id` ON DELETE **RESTRICT** | Строка `users` оператора; история решений переживает попытку её снести |
| `login` | String(32) | NOT NULL, unique | Логин: `^[a-z0-9_.-]{3,32}$`, не из одних цифр (R-16, проверяется в схеме) |
| `password_hash` | String(255) | NULL | `scrypt$ln=15,r=8,p=3$<salt>$<dk>` (R-12). NULL после `reset` до повторного инвайта |
| `display_name` | String(60) | NOT NULL | Отображаемое имя |
| `invited_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто пригласил |
| `invite_id` | BigInteger | NULL, **без FK** | Инвайт (FK нет, чтобы не было цикла с `admin_invites.used_by_account_id`) |
| `disabled_at` | DateTime(tz) | NULL | Единственный способ закрыть доступ. `users.deleted_at` на админ-строку не ставится никогда |
| `consent_version` | String(20) | NOT NULL | Версия текста согласия оператора на обработку ПД (legal-гейт 03 п. 2) |
| `consent_at` | DateTime(tz) | NOT NULL | Момент согласия; перезаписывается при повторном инвайте |
| `last_login_at` | DateTime(tz) | NULL | Последний вход (в журнал D-113 вход не пишется, R-46) |
| `last_login_ip` | String(45) | NULL | IP последнего входа |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения:** уникальность `login` и `user_id` (в миграции `c4d5e6f7a8b9` названы `uq_admin_accounts_login`, `uq_admin_accounts_user_id`).

#### `admin_invites` — одноразовое приглашение в CRM (`backend/app/models/admin_invite.py`)

D-139. В БД только `sha256(token)` (R-2); сам токен (`secrets.token_urlsafe(32)`) показывается супер-админу один раз, на фронте живёт во фрагменте URL (`/invite#<token>`). Состояния: `pending` → `used` / `revoked`; `expired` вычисляемое (`used_at IS NULL AND revoked_at IS NULL AND now() > expires_at`), колонки статуса нет. Одноразовость — атомарный `UPDATE … WHERE used_at IS NULL … RETURNING` в транзакции создания учётки (R-6). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `token_hash` | String(64) | NOT NULL, unique | sha256 токена |
| `label` | String(60) | NOT NULL | Подпись «кому» (имя, не контакт, R-10); попадает в `reason` журнала |
| `created_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто создал |
| `expires_at` | DateTime(tz) | NOT NULL | Срок |
| `used_at` | DateTime(tz) | NULL | Когда использован |
| `used_by_account_id` | BigInteger | NULL, FK → `admin_accounts.id` ON DELETE SET NULL | Какая учётка создана по нему |
| `revoked_at` | DateTime(tz) | NULL | Отзыв (только супер-админ, с записью в журнал, R-7) |
| `account_id` | BigInteger | NULL, FK → `admin_accounts.id` ON DELETE SET NULL | NULL — приглашение в новую учётку; иначе повторная регистрация существующей после `reset` (R-30/R-31) |

**Ограничения:** уникальность `token_hash` (в миграции — `uq_admin_invites_token_hash`).

#### `admin_passkeys` — WebAuthn-ключи входа в CRM (`backend/app/models/admin_passkey.py`)

D-87. Второй фактор входа в CRM. Ключ висит на `users.id`. Docstring модели (D-87) описывает время, когда вход был один на всех и ключи висели на `ADMIN_USER_ID`; с D-139 ключи заводят и операторские учётки (для них ключ обязателен, `admin_account.py`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Чей ключ |
| `credential_id` | LargeBinary (bytea) | NOT NULL, unique | id от аутентификатора, уникален глобально |
| `public_key` | LargeBinary (bytea) | NOT NULL | Публичный ключ |
| `sign_count` | BigInteger | NOT NULL, default 0 | Счётчик подписей; правило «новый ≤ сохранённого = клон» применяется только когда оба > 0 (у синхронизированных ключей всегда 0) |
| `backed_up` | Boolean | NOT NULL, default false | Ключ синхронизируется в облако (показывается в интерфейсе) |
| `label` | String(60) | NOT NULL | Подпись |
| `last_used_at` | DateTime(tz) | NULL | Последнее использование |
| `disabled_at` | DateTime(tz) | NULL | Выключатель ключа (не удаление; обратимо, с записью `PASSKEY_DISABLED` в журнал) |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Ограничения:** уникальность `credential_id` (в миграции `d5b81f4c72ae` — `uq_admin_passkeys_credential_id`), `ix_admin_passkeys_user_id`.

#### `admin_audit_log` — журнал действий модераторов (`backend/app/models/admin_audit_log.py`)

D-113. Append-only. Строки не редактируются и не удаляются по обращению — только ретеншн по сроку (`admin_audit_retention_days`, 3 года — срок исковой давности ст. 196 ГК). **Не чистится при удалении аккаунта затронутого пользователя** (legal-гейт 2026-08-20: основание — законный интерес, ст. 6 ч. 1 п. 7). Пишется только необратимое или денежное (`AdminAuditAction`, 13.15). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `moderator_id` | BigInteger | NULL, index, FK → `users.id` ON DELETE SET NULL | Кто сделал |
| `moderator_ip` | String(45) | NULL | IP модератора |
| `action` | Enum `AdminAuditAction` (`admin_audit_action`) | NOT NULL | Что сделано |
| `target_type` | String(32) | NULL | Namespaced-ссылка вместо набора nullable-FK. Docstring называет `user` / `item` / `deal` / `notify_target`; литералы в коде (`backend/app`, поиск `target_type="…"`): `user`, `item`, `chat_message`, `notify_target`, `feedback`, `admin_account`, `admin_invite`, `admin_passkey`, `shop_store`, `shop_category_map`, `money_setting`, `promo_code`, `promo_campaign` |
| `target_id` | BigInteger | NULL, **без FK** | id цели; строка переживает удаление цели |
| `reason` | Text | NULL | Основание (лимит `REASON_MAX_LEN = 500` в коде). Без ПД: ссылаться на `deal_id`/`message_id` |
| `amount` | BigInteger | NULL | Число к действию, смысл зависит от `action`: `BILLING_ADJUST` — дельта кредитов (вместе с `balance_before/after`); `SHOP_FRAMES_BUDGET` — **новое** значение бюджета в центах (NULL — бюджет снят), не дельта; промокоды — номинал; `USER_BANNED` — срок бана в днях; `ITEM_TAKEDOWN` — число отменённых сделок; `SEED_TOKEN_ISSUED` — TTL токена в минутах |
| `balance_before`, `balance_after` | BigInteger | NULL | Баланс до/после — денормализованная копия для разбора (пишет только `BILLING_ADJUST`) |

**Индексы:** `ix_audit_target (target_type, target_id, created_at)`, `ix_audit_created (created_at)`, `ix_admin_audit_log_moderator_id`.

#### Раздел «Деньги» (D-138, в коде помечено «draft»)

Шесть таблиц для отчёта о себестоимости в CRM. Производные величины не хранятся, считаются на чтении. CRUD денег в `admin_audit_log` не пишется, вместо аудита — `created_by` (`acquisition_spend.py`). Исключение — бюджет разбора кадров Shop в `money_settings` (`SHOP_FRAMES_BUDGET`, `target_type = money_setting`, `admin_shop_service.py`). Регистрируются отдельным блоком в `models/__init__.py`.

##### `acquisition_spend` — трата на привлечение (`backend/app/models/acquisition_spend.py`)

Строка листа «Реклама и офлайн»: рекламная кампания или офлайн-событие. Счётчики NULLABLE намеренно: пустое поле ≠ ноль. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `spent_on` | Date | NOT NULL, index | Дата траты |
| `channel` | String(24) | NOT NULL | `vk_ads` / `telegram_seeding` / `other_ads` / `offline_event` (Literal в API, строка в БД) |
| `title` | String(120) | NULL | Название |
| `money_rub` | Integer | NOT NULL, default 0 | Целые рубли |
| `hours` | Numeric(6, 2) | NULL | Часы (шаг 0.25) |
| `users_came` | Integer | NULL | Пришло людей |
| `reached_feed` | Integer | NULL | Дошло до ленты |
| `items_brought` | Integer | NULL | Принесено вещей |
| `comment` | Text | NULL | Комментарий |
| `created_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто завёл |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `ix_acquisition_spend_spent_on`.

##### `fixed_costs` — постоянные расходы (`backend/app/models/fixed_cost.py`)

Источник правды для «Постоянных» в отчёте о себестоимости (D-136); `Settings.cost_infra_monthly_rub` — фолбэк на пустую таблицу. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `title` | String(120) | NOT NULL | Статья |
| `period` | String(8) | NOT NULL | `monthly` / `yearly` |
| `amount_rub` | Integer | NOT NULL | Сырая сумма за период (для `yearly` — годовая, делит на 12 бэк) |
| `comment` | Text | NULL | Комментарий |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

##### `founder_hours_log` — часы владельца (`backend/app/models/founder_hours_log.py`)

Строка листа «Часы»: труд владельца как себестоимость; главная цифра — часов на одну переданную вещь. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `worked_on` | Date | NOT NULL, index | День работы |
| `activity` | String(32) | NOT NULL | Вид работы (шесть значений, Literal в API) |
| `hours` | Numeric(6, 2) | NOT NULL | Часы (шаг 0.25) |
| `items_brought` | Integer | NULL | Принесено вещей |
| `items_listed` | Integer | NULL | Выложено вещей |
| `handed_14d` | Integer | NULL | Передано за 14 дней; заполняется через две недели, NULL — «ещё не заполнено» |
| `comment` | Text | NULL | Комментарий |
| `created_by` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Кто завёл |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

**Индексы:** `ix_founder_hours_log_worked_on`.

##### `money_settings` — единичные числа раздела (`backend/app/models/money_setting.py`)

Ключ-значение. Ключей в коде два (`services/money_tables.py`): `capital_rub` («Готовы вложить всего, ₽») и `frames_budget_cents` — суточный бюджет разбора кадров Shop нейронкой (D-0.46), правится из CRM с записью `SHOP_FRAMES_BUDGET` в журнал. Docstring модели («единственный ключ — `capital_rub`») отстал. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `key` | String(32) | **PK** | Ключ |
| `value_int` | BigInteger | NULL | Значение |
| `updated_at` | DateTime(tz) | NOT NULL, server_default now(), onupdate | Обновление |

##### `feature_usage` — журнал платных вызовов по фичам (`backend/app/models/feature_usage.py`)

Append-only, ничего не перезаписывает и не чистится (docstring). Значения `feature`: `vision_detect`, `tryon_look`, `daily_look`, `daily_look_revealed` (показ образа дня, `calls = 0`), `wardrobe_add` (пэкшот fashn), `wardrobe_add_shop` (пэкшот на кадре товара магазина, 22.09), `tryon_feed` (примерка из ленты). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `feature` | String(32) | NOT NULL | Фича |
| `user_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Чей вызов; удаление аккаунта историю расхода не стирает |
| `calls` | Integer | NOT NULL, default 1 | Сколько вызовов провайдера сделано |
| `ref_id` | BigInteger | NULL, **без FK** | id образа / вещи гардероба / `tryon_results` |

**Индексы:** `ix_feature_usage_feature_created (feature, created_at)`; `uq_feature_usage_daily_look_revealed_ref` — частичный уникальный `(feature, ref_id) WHERE feature = 'daily_look_revealed'` (один показ на образ).

##### `feature_quota_hits` — «упёрлись в лимит» (`backend/app/models/feature_quota_hit.py`)

Одна строка на (человек, фича, MSK-день), сколько бы отказов ни было. Пишется из обработчика ошибок `core/errors.py` для любого `QuotaHit`; исключение — `daily_look` (кап отрисовок наружу не выходит), его пишет руками `api/wardrobe._enqueue_renders`. Значения `feature`: `item_upload`, `wardrobe_add`, `wardrobe_add_feed`, `wardrobe_add_shop`, `detect`, `tryon_feed`, `tryon_look_day`, `tryon_look_credits`, `daily_look`. Без mixin.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | **PK**, FK → `users.id` ON DELETE CASCADE | Кто упёрся |
| `feature` | String(32) | **PK** | Фича |
| `hit_on` | Date | **PK** | День (МСК) |

**Индексы:** `ix_feature_quota_hits_feature_hit_on (feature, hit_on)`.

### 13.13. Аналитика и атрибуция

Контекст — §19.

#### `analytics_events` — продуктовая аналитика (`backend/app/models/analytics_event.py`)

D-34. **Анонимизировано:** сырого `user_id` нет, ПД в `props` нет (гарантирует guard `emit()`). Без FK — события переживают удаление пользователя. Только first-party в РФ. Когорта 72-часовой ликвидности считается SQL по боевым таблицам (`users.city` + `items.activated_at`/`terminal_at`), не отсюда. **Ретеншн:** строки с `session_id` удаляются через `analytics_session_retention_days` (365) — `workers/retention.purge_session_analytics`; строки без `session_id` живут бессрочно (D-34/D-60). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `event_type` | String(60) | NOT NULL, index | Тип события |
| `session_id` | String(64) | NULL | `sha256(token)[:16]`, не сам токен |
| `item_id` | BigInteger | NULL, **без FK** | Ссылка на вещь |
| `deal_id` | BigInteger | NULL, **без FK** | Ссылка на сделку |
| `props` | JSONB | NULL | Свойства без ПД-ключей |

**Индексы:** `ix_analytics_type_created (event_type, created_at)`, `ix_analytics_events_event_type`.

#### `acquisition_clicks` — клик «скачать» на лендинге (`backend/app/models/acquisition_click.py`, `AcquisitionClick`)

Мост «реклама → регистрация» (owner 2026-08-12). Лендинг шлёт каждый клик скачивания (и приземление QR на `/get`) с метками; при создании пользователя бэк ищет свежий клик с тем же IP (окно 72 ч) и штампует `users.acq_*`. Атрибуция примерная by design. IP хранится HMAC-SHA256 с секретом вне БД (`acquisition_ip_hmac_secret`, P2.7). Строки старше `acquisition_clicks_retention_days` (дефолт 7) чистит retention-воркер. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `ip_hash` | String(64) | NOT NULL | HMAC IP |
| `utm_source`, `utm_medium`, `utm_campaign`, `utm_content` | String(64) | NULL | UTM-метки |
| `utm_term` | String(128) | NULL | Ключевая фраза (P2.1). Разрешён только макрос `{keyword}` (legal-гейт §2.1) |
| `click_id` | String(128) | NULL | Идентификатор клика площадки |
| `click_id_kind` | String(16) | NULL | Имя параметра: `yclid` / `gclid` / `vk_clickid` (allowlist в коде лендинга) |
| `platform` | String(32) | NULL | Кнопка/приземление: `download_apk` / `download_app_store` / `get_ios` / `get_android` … |

**Индексы:** `ix_acquisition_clicks_ip_created (ip_hash, created_at)`.

#### `acquisition_daily` — дневной агрегат кликов и регистраций (`backend/app/models/acquisition_click.py`, `AcquisitionDaily`)

P5.1. «Кампания × день → кликов × атрибуцированных регистраций», живёт **бессрочно**: без `ip_hash`, `utm_term` и `click_id` строка не является ПД. Заполняется retention-джобой до удаления сырых кликов, идемпотентно (`GREATEST(старое, новое)`, `acquisition_service.rollup_daily`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `day` | Date | NOT NULL | UTC-сутки |
| `utm_source`, `utm_medium`, `utm_campaign`, `utm_content` | String(64) | NOT NULL, server_default `''` | Метки; пустая строка — «метки не было» (NULL сломал бы уникальность) |
| `clicks` | Integer | NOT NULL, default 0 | Кликов |
| `attributed_users` | Integer | NOT NULL, default 0 | Регистраций с этим ключом в этот день (по `users.acq_*`) |

**Индексы:** `uq_acquisition_daily_key` — уникальный `(day, utm_source, utm_medium, utm_campaign, utm_content)` (upsert пересчёта).

### 13.14. Прочее: обращения и вывоз

#### `feedback` — «Написать нам» (`backend/app/models/feedback.py`)

D-72. Канал ошибок и пожеланий альфы. Свободный текст, привязан к пользователю, разбирается в CRM (`NEW → SEEN → DONE`, только вперёд). Без нейромодерации (читатель — внутренний модератор). `text` только в БД и **никогда не логируется**. Ретеншн: удаляется через `feedback_retention_days` после DONE (`workers/retention.purge_feedback`). Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `user_id` | BigInteger | NOT NULL, index, FK → `users.id` ON DELETE CASCADE | Автор |
| `kind` | Enum `FeedbackKind` (`feedback_kind`) | NOT NULL | `BUG` / `WISH` / `OTHER` |
| `text` | Text | NOT NULL | Текст (до 2000 на API, непустой) |
| `app_version` | String(40) | NULL | Версия приложения (сообщает клиент) |
| `platform` | Enum `FeedbackPlatform` (`feedback_platform`) | NULL | `IOS` / `ANDROID` |
| `status` | Enum `FeedbackStatus` (`feedback_status`) | NOT NULL, index, default `NEW` | 13.15 |
| `seen_at` | DateTime(tz) | NULL | Когда просмотрено |
| `resolved_at` | DateTime(tz) | NULL | При → DONE; якорь ретеншна |
| `user_read_up_to` | BigInteger | NOT NULL, default 0 | До какого `feedback_replies.id` автор прочитал ответы (D-128). Не FK, двигается только вперёд |

**Индексы:** `ix_feedback_user_id`, `ix_feedback_status_id (status, id)`. Модель объявляет ещё `ix_feedback_status` (`index=True` на `status`), но **ни одна миграция его не создаёт** (`a2f4c6b8d1e3` создаёт только два индекса выше) — расхождение модели и схемы.

#### `feedback_replies` — ответ команды на обращение (`backend/app/models/feedback_reply.py`)

D-128. Односторонний канал: пишет только модератор из CRM, пользователь читает. Ответов может быть несколько. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `feedback_id` | BigInteger | NOT NULL, FK → `feedback.id` ON DELETE CASCADE | Обращение; ретеншн обращения уносит и ответы |
| `author_id` | BigInteger | NULL, FK → `users.id` ON DELETE SET NULL | Модератор. Наружу (в мобилку) не отдаётся никогда |
| `text` | Text | NOT NULL | Текст (до 2000 на API) |

**Индексы:** `ix_feedback_reply_feedback_id (feedback_id, id)`.

#### `pickup_requests` — заявка «Заберём и выложим сами» (`backend/app/models/pickup_request.py`)

D-78. Публичная форма лендинга: человек **без учётной записи** оставляет имя, телефон и город. Основание — п. 5 ч. 1 ст. 6 152-ФЗ (договор по инициативе субъекта), отдельного согласия нет. Ретеншн — через `pickup_request_retention_days` после терминального статуса. Сознательно нет: `user_id`/FK (связь с аккаунтом — LEFT JOIN по телефону только в admin-ответе), точного адреса, IP или его хэша (D-60), свободной заметки модератора. Mixin: `id`, `created_at`.

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `public_ref` | String(12) | NOT NULL, unique, index | «Номер обращения» для заявителя и CRM |
| `contact_name` | String(80) | NOT NULL | Имя |
| `phone` | String(20) | NOT NULL, index | Телефон, нормализован (`sms_service.normalize_phone`) |
| `city` | String(80) | NOT NULL | Город, свободный текст (не FK, не enum) |
| `district` | String(80) | NULL | Район/метро, не адрес |
| `items_estimate` | Enum `PickupItemsEstimate` (`pickup_items_estimate`) | NOT NULL | Сколько вещей (13.15) |
| `comment` | Text | NULL | До 500 на API |
| `status` | Enum `PickupRequestStatus` (`pickup_request_status`) | NOT NULL, index, default `NEW` | 13.15 |
| `captcha_unavailable` | Boolean | NOT NULL, default false | Клиент сообщил, что капча не загрузилась (недоверенный маркер для модератора) |
| `ym_client_id` | String(32) | NULL | ClientID Яндекс.Метрики для серверной выгрузки конверсии (D-84). В логи и admin-схему не попадает |
| `conversion_uploaded_at` | DateTime(tz) | NULL | Когда конверсия ушла в Метрику; воркер берёт только NULL |
| `utm_source`, `utm_medium`, `utm_campaign`, `utm_content` | String(64) | NULL | Атрибуция лида (P2.4) |
| `utm_term` | String(128) | NULL | Ключевая фраза |
| `click_id` | String(128) | NULL | Идентификатор клика |
| `click_id_kind` | String(16) | NULL | Вид идентификатора |
| `contacted_at` | DateTime(tz) | NULL | Созвонились |
| `scheduled_for` | DateTime(tz) | NULL | Назначенный визит |
| `resolved_at` | DateTime(tz) | NULL | При COMPLETED / DECLINED — якорь ретеншна |
| `decline_reason` | String(200) | NULL | Узкое поле причины отказа |

**Индексы:** `ix_pickup_requests_public_ref` (unique), `ix_pickup_requests_phone`, `ix_pickup_requests_status`, `ix_pickup_request_status_id (status, id)`; `ix_pickup_conversion_pending` — частичный по `(created_at) WHERE ym_client_id IS NOT NULL AND conversion_uploaded_at IS NULL` (очередь выгрузки), **только в миграции** `b8d4e1f60a27`.

### 13.15. Перечисления

Все 40 перечислений — `enum.StrEnum` в `backend/app/models/enums.py`, значение совпадает с именем. 39 из них — нативные PG-типы (имя типа в скобках); `TasteLane` хранится строкой `VARCHAR(16)` (`native_enum=False`, 13.6). Значения, добавленные после создания типа, приезжают миграциями `ALTER TYPE … ADD VALUE` (напр. `item_status`: `NEEDS_REVIEW`, `PENDING_ACCEPTANCE`, `CHARITY_PENDING`, `WITHDRAWN`); удалить значение из PG-enum нельзя, поэтому мёртвые значения живут в типах.

#### Баллы, промо, рефералка

**`PointsTxType`** (`points_tx_type`) → `points_transactions.type`. Знаки по D-07 (docstring):

| Значение | Знак | Смысл |
|---|---|---|
| `SIGNUP_BONUS` | > 0 | Стартовый бонус, ключ `signup:{user_id}` |
| `HOLD` | < 0 | Заморозка цены при принятии заявки (`hold:deal:{id}`); на успешной передаче остаётся постоянным дебетом получателя |
| `RELEASE` | > 0 | Возврат холда (отмена после AGREED, спор в пользу получателя, снятие вещи, пост-спор `FRAUD_CONFIRMED`) |
| `CREDIT` | > 0 | Начисление отдающей за подтверждённую передачу (`credit:deal:{id}`) |
| `DEBIT` | < 0 | Docstring: зарезервирован под админ/штраф, **не в success-path**. Единственная запись в коде — пост-спор `FRAUD_CONFIRMED`: `amount = −min(price, баланс отдающей)` (пол на нуле), ключ `postdispute:debit:deal:{id}` (`deal_service.py`) |
| `REFERRAL_REWARD` | > 0 | Награда пригласившей (D-132), ровно одна на `Referral`, ключ `referral:{id}` |
| `REFERRAL_CLAWBACK` | < 0 | Разворот фрода админом (D-132). **Зарезервирован**, success-path его не пишет |
| `PROMO` | > 0 | Погашение промокода: одноразового (D-151, `promo:{id}`) или кампании (D-166, `promo_campaign:{id}:{user_id}`) |

**`ReferralClaimStatus`** (`referral_claim_status`) → `referral_phone_claims.status`. `PENDING` → `CONSUMED` | `EXPIRED` | `VOID`, обратных переходов нет. `EXPIRED` и `VOID` **зарезервированы**: истёкшую заявку ретеншн удаляет физически, «Это не я» тоже удаляет строку.

**`ReferralStatus`** (`referral_status`) → `referrals.status`. Создаётся сразу терминальной: `CREDITED` (связь подтверждена), `VOID_SELF` (владелец ссылки и приглашённый — один человек), `VOID_REFERRER_GONE` (пригласившая удалена или под баном), `VOID_CAP_EXCEEDED` (суточный лимит), `VOID_FRAUD` (по docstring — админский разворот `CREDITED` из CRM, единственный переход после создания; в коде такого пути **нет**, значение не пишется нигде, как и парный `REFERRAL_CLAWBACK`). `VOID_DECLINED` в типе есть, но **не пишется**: при отказе строки не создаётся вовсе. Фактически `referral_service` ставит только `CREDITED`, `VOID_SELF`, `VOID_REFERRER_GONE`, `VOID_CAP_EXCEEDED`.

#### Вещи Даром

**`ItemType`** (`item_type`) → `items.type`: `GIVEAWAY` (единственный используемый), `BARTER`, `SALE` (зарезервированы).

**`ItemStatus`** (`item_status`) → `items.status`: `PENDING`, `ACTIVE`, `NEEDS_REVIEW`, `PENDING_ACCEPTANCE`, `RESERVED`, `HANDED_OVER`, `REJECTED`, `CHARITY_PENDING`, `WITHDRAWN`. Смысл и переходы — 13.16. `CHARITY_PENDING` — только у старых строк (off-ramp D-51 снят, миграция `f3c81b06de24`); `WITHDRAWN` — хозяйка сняла вещь, заведён вместо физического удаления строки, чтобы провал оставался в знаменателе 72-часовой метрики.

**`ItemCondition`** (`item_condition`) → `items.condition`, `items.declared_condition`. Лучше → хуже: `NEW` > `LIKE_NEW` > `GOOD` > `FAIR`. Двигает цену (D-02). Константа `CONDITION_RANK`: `NEW=3`, `LIKE_NEW=2`, `GOOD=1`, `FAIR=0`; завышение = ранг заявленного − ранг нейро, **≥ 2** → действующее состояние понижается до нейро-оценки (B-05).

**`SizeScale`** (`size_scale`) → `categories.size_scale` (D-52): `APPAREL`, `SHOE`, `KIDS_HEIGHT`, `KIDS_SHOE`. NULL — без размера. Заявляется пользователем, нейромодулем не выводится.

**`ItemSize`** (`item_size`) → `items.size`, `shop_skus.size`; коды как строки — в `shop_products.sizes_in_stock` и `item_features.size_code`. Префикс несёт шкалу; только целые размеры; на цену не влияет. 67 значений:
- `APPAREL_*`: 40, 42, 44, 46, 48, 50, 52, 54, 56;
- `SHOE_*`: 35…46 (каждый целый; 35 добавлен 23.09);
- `KIDS_H_*` (рост, шаг 6): 56, 62, 68, 74, 80, 86, 92, 98, 104, 110, 116, 122, 128, 134, 140, 146, 152, 158, 164, 170, 176 (164–176 добавлены 23.09);
- `KIDS_S_*`: 16…40 (каждый целый; 36–40 добавлены 23.09).

Значения 35 / 164–176 / 36–40 — миграция `e0f1a2b3c4d5`. Комментарии в `SizeScale` (36..46, 56..158, 16..35) отстали от набора значений. Связь размера со шкалой — константа `SIZE_SCALE_MEMBERS` (выводится из префикса имени).

**Константы-наборы статусов** (`enums.py`):
- `LIVE_DEAL_STATUSES = (REQUESTED, AGREED, GIVER_CONFIRMED, DISPUTED)` — сделки, занимающие единственный слот вещи. Комментарий в `enums.py` говорит, что они блокируют удаление вещи владельцем (D-26), но по коду снятие вещи (`cascade_delete_item`) такие сделки отменяет и блокируется только на `DISPUTED` (423); при любой живой сделке запрещены удаление аккаунта (409 `active_deal_exists`) и правка вещи (409 `item_in_deal`).
- `LIVE_ITEM_STATUSES = (ACTIVE, PENDING_ACCEPTANCE, RESERVED)` — вещь видна пользователям прямо сейчас; ровно этот набор модератор вправе снять (D-103).
- `ITEM_OUT_OF_CIRCULATION = (WITHDRAWN, REJECTED)` — вещь выведена из оборота: фоновые обработчики не имеют права дописывать по ней баллы, статусы и напоминания.

#### Сделки

**`DealStatus`** (`deal_status`) → `deals.status`: `REQUESTED`, `AGREED`, `GIVER_CONFIRMED`, `DISPUTED`, `COMPLETED`, `CANCELLED`. Машина — 13.16.

**`DealSettledBy`** (`deal_settled_by`) → `deals.settled_by` (D-59): `RECEIVER` (явное «Я забрала»), `AUTO` (72-часовой автозачёт T6 — единственный спорный путь, пост-спор доступен только для него), `ADMIN` (вердикт модератора по обычному спору).

**`DealCancelReason`** (`deal_cancel_reason`) → `deals.cancel_reason`:

| Значение | Когда пишется |
|---|---|
| `GIVER_DECLINE` | Отдающая отклонила заявку до принятия (вне рейтинга) |
| `INSUFFICIENT_BALANCE` | На принятии у получателя не хватило баллов |
| `REQUEST_TIMEOUT` | Заявка протухла за окно принятия, T1c |
| `USER_CANCEL_PRE_MEET` | «Отменить» из AGREED до «Я отдала», T4a |
| `USER_CANCEL_POST_CONFIRM` | Получатель отменил после «Я отдала», T4b |
| `AGREED_TIMEOUT` | Бывший T5 (72 ч обоюдного молчания). С D-141 (2026-09-08) **не пишется**, живёт ради старых строк |
| `DISPUTE_RECEIVER` | Спор решён в пользу получателя, T8 |
| `OWNER_WITHDREW` | Хозяйка сняла вещь с живой сделкой (D-23) |
| `RECEIVER_WITHDRAW` | Получатель отозвал свою заявку до принятия, T1d (D-97) |
| `MODERATOR_TAKEDOWN` | Модератор снял вещь (D-103); `cancelled_by` = NULL, амнистия обеим сторонам |

**`PostDisputeOutcome`** (`post_dispute_outcome`) → `deals.post_dispute_outcome` (D-59): `REJECTED` (обман не подтверждён, движения нет), `FRAUD_CONFIRMED` (`DEBIT` отдающей с полом на нуле, `RELEASE` получателю, штраф и бан D-22, сделка исключается из числителя рейтинга). В обоих случаях сделка остаётся `COMPLETED`.

#### Пользователи, жалобы, события

**`UserReportReason`** (`user_report_reason`) → `user_reports.reason` (D-63): `HARASSMENT`, `SCAM_NO_SHOW`, `INAPPROPRIATE_PROFILE`, `SPAM`, `FAKE_ACCOUNT`, `INAPPROPRIATE_CONTENT` (D-80: жалоба на конкретное сообщение чата, только из чата, поднимает в очереди), `OTHER` (нужна заметка, иначе 422).

**`UserReportResolution`** (`user_report_resolution`) → `user_reports.resolution` (D-63): `DISMISSED`, `WARNED`, `BANNED` (переиспользует бан D-22: `banned_until = now + fraud_ban_days`). Одноразово.

**`EventStatus`** (`event_status`) → `events.status` (D-49): `DRAFT` (в CRM, невидим) → `PUBLISHED` (виден городу до `ends_at`) → `ENDED` (авто, воркер, терминал); `CANCELLED` (админ, терминал) — и из `PUBLISHED`, и прямо из `DRAFT` (`event_service.cancel_event`). Обратных переходов нет. `DRAFT` можно ещё удалить физически (`delete_event`), опубликованное — только отменить.

#### Гардероб и образы

**`WardrobeSourceType`** (`wardrobe_source_type`) → `wardrobe_items.source_type` (D-66): `OWN` (своё фото), `FEED_ITEM` (снимок чужой вещи из ленты), `SHOP_PRODUCT` (снимок товара магазина до покупки; отдать даром нельзя, примерять и класть в образы можно).

**`BgStatus`** (`wardrobe_bg_status`) → `wardrobe_items.bg_status` (D-66): `PENDING` → `DONE` / `FAILED` (после ретраев; UI падает на оригинал).

**`WardrobeDisplayMode`** (`wardrobe_display_mode`) → `wardrobe_items.display_mode`: `AUTO` (вырезка при `DONE`, иначе оригинал), `ORIGINAL`.

**`WardrobeWarmth`** (`wardrobe_warmth`) → `wardrobe_items.warmth` (D-118): `LIGHT`, `MID`, `WARM`; NULL — полноправное значение (считается по кривой группы). Те же значения строкой — в `item_features.warmth`, `shop_product_features.warmth`.

**`WardrobeReviewDecision`** (`wardrobe_review_decision`) → `wardrobe_items.review_decision` (D-137): `KEEP` (не приходит в колоду `wardrobe_review_keep_days` дней), `LATER` (отсрочка `wardrobe_review_later_hours` часов). NULL — не разбирали. «Отдаю даром» значением не является — это `published_item_id`.

**`LookSlot`** (`look_slot`) → `look_items.slot` (D-66): `TOP`, `BOTTOM`, `DRESS`, `OUTERWEAR`, `FOOTWEAR`, `BAG`, `ACCESSORY`. По одной вещи на слот, кроме `ACCESSORY`. На тело примеряются только `TOP`/`BOTTOM`/`DRESS`/`OUTERWEAR`.

#### Примерка, платежи, бот

**`TryonCreditType`** (`tryon_credit_type`) → `tryon_credits.type` (D-55): `WELCOME_GRANT`, `PURCHASE`, `BOT_BONUS`, `SPEND_REVERT` (> 0); `SPEND` (= −1, одна примерка); `REFUND_CLAWBACK` (< 0, денежный возврат остатка); `ADMIN_ADJUST` (любой знак, ручная коррекция). Списание = `SPEND` без парного `SPEND_REVERT`.

**`CreditWallet`** (`credit_wallet`) → `tryon_credits.wallet` (D-55, амендмент 2026-07-29): `TRYON` (1 кредит = 1 вызов провайдера), `LOOK` (1 кредит = 1 образ, до 3 вызовов). Балансы раздельные, конвертации нет.

**`PaymentStatus`** (`payment_status`) → `payments.status` (D-55): `PENDING` → `SUCCEEDED` | `CANCELED`; `SUCCEEDED` → `REFUNDED` (только при возврате всей суммы; частичный оставляет `SUCCEEDED` и копится в `refunded_kop`). Повторный вебхук по `SUCCEEDED` — no-op.

**`TelegramLinkState`** (`telegram_link_state`) → `telegram_links.state` (D-65): `ACTIVE` (бот пишет), `DISABLED` (отвязал: `/stop`, DELETE, перепривязка чата), `BLOCKED` (заблокировал бота, 403, не ретраим).

**`OpsNotifyTargetKind`** (`ops_notify_target_kind`) → `ops_notify_targets.kind` (D-88): `MODERATOR`, `CHAT`.

#### Лента и сигналы

**`InteractionOutcome`** (`interaction_outcome`) → `item_interactions.outcome`: `FAVORITE`, `SKIP` (снимок решения колоды), `UNFAVORITE` (снятие лайка через `DELETE /favorites/{id}`).

**`ShopInteractionOutcome`** (`shop_interaction_outcome`) → `shop_interactions.outcome`: `HEART`, `UNHEART`, `SKIP`, `WARDROBE`. Исхода `OUT` нет и не будет.

**`TasteSeason`** (`taste_season`) → `user_category_taste.season`, `user_feature_taste.season`: `WINTER` (12, 1, 2), `SPRING` (3–5), `SUMMER` (6–8), `AUTUMN` (9–11), календарь северного полушария, UTC. Методы: `of(ts)`, `year_of(ts)` (январь и февраль относятся к зиме прошлого декабря), `start/end/following/previous(year)`.

**`TasteLane`** (не PG-тип, `VARCHAR(16)`) → `user_category_taste.lane`, `user_feature_taste.lane`, `user_store_taste.lane`; те же значения строкой — `item_interactions.lane`, `shop_interactions.lane` (CHECK `ADULT`/`KIDS_SHOP`). `ADULT` (взрослое в Даром и Shop, один профиль), `KIDS_DAROM` (детское от людей), `KIDS_SHOP` (детское из магазинов). Линия выбирается **по вещи**: `for_darom(group_key)` — `KIDS` → `KIDS_DAROM`; `for_shop(branch, group_key)` — ветка `kids` → `KIDS_SHOP`; `for_position(position)` — позиция `kids` → `KIDS_SHOP`.

#### SWAP Shop

**`ShopNetwork`** (`shop_network`) → `shop_stores.network`: `ADMITAD`, `GDESLON` (сеть выпилена 29.09; значение осталось в типе, потому что строка магазина от старой попытки без него не загрузится).

**`ShopPlacement`** (`shop_placement`) → `shop_stores.placement` (D-0.19, D-0.26): `MAIN` (лента «SWAP Shop», женское), `KIDS` («SWAP Kids»), `BOTH` (лента по `attrs.branch` товара).

**`ShopProductStatus`** (`shop_product_status`) → `shop_products.status`: `ACTIVE` (в ленте: узел смаплен, карточка была в последнем снятии), `UNMAPPED` (узел без записи в словаре, ждёт решения в CRM; дефолт, fail-closed), `HIDDEN` (коннектор выключен `SHOP_DISABLED_CONNECTORS` или узел `IGNORED`, D-0.34/D-0.35), `SOLD_OUT` (карточки нет в фиде два снятия подряд; в сохранённых — штамп «РАСПРОДАНО»).

**`ShopCategoryMapStatus`** (`shop_category_map_status`) → `shop_category_map.status`: `AUTO` (из словаря коннектора), `MANUAL` (модератор выбрал атомик), `IGNORED` (узел не импортируем, D-0.35), `PENDING` (очередь CRM; товары узла в `UNMAPPED`).

#### Прочее

**`FeedbackKind`** (`feedback_kind`) → `feedback.kind` (D-72): `BUG`, `WISH`, `OTHER`.

**`FeedbackPlatform`** (`feedback_platform`) → `feedback.platform`: `IOS`, `ANDROID`.

**`FeedbackStatus`** (`feedback_status`) → `feedback.status`: `NEW` → `SEEN` → `DONE`, только вперёд, `DONE` — терминал и якорь ретеншна.

**`PickupRequestStatus`** (`pickup_request_status`) → `pickup_requests.status` (D-78): `NEW` → `CONTACTED` → `SCHEDULED` → `COMPLETED`, только вперёд; `DECLINED` — терминал, достижим из любого нетерминального. `COMPLETED`/`DECLINED` ставят `resolved_at`.

**`PickupItemsEstimate`** (`pickup_items_estimate`) → `pickup_requests.items_estimate`: `UP_TO_5`, `FROM_6_TO_15`, `MORE_THAN_15`.

**`AdminAuditAction`** (`admin_audit_action`) → `admin_audit_log.action` (D-113). Закрытый список необратимых или денежных действий:

| Значение | Действие |
|---|---|
| `BILLING_ADJUST` | Ручная коррекция баланса примерок |
| `USER_BANNED` / `USER_UNBANNED` | Бан по жалобе (D-22/D-63) или вручную на N дней из раздела «Люди» / снятие бана вручную |
| `ITEM_TAKEDOWN` | Снятие вещи модератором |
| `SEED_ACCOUNT_DELETED` | Снос посевного аккаунта |
| `SEED_TOKEN_ISSUED` | Выдан доступ к посевному (D-86) |
| `NOTIFY_TARGET_DELETED` | Удалён адресат ops-алертов |
| `CHAT_PHOTO_REMOVED` | Снятие фото из чужой переписки |
| `PASSKEY_DISABLED` | Выключен ключ (снимает второй фактор); включение не пишется |
| `FEEDBACK_REPLIED` | Ответ автору обращения (D-128) |
| `ADMIN_INVITE_CREATED` / `ADMIN_INVITE_REVOKED` | Инвайт оператора (D-139) |
| `ADMIN_ACCOUNT_CREATED` / `_DISABLED` / `_ENABLED` / `_RESET` | Учётка оператора (D-139) |
| `SHOP_STORE_TOGGLED` / `SHOP_SYNC_REQUESTED` / `SHOP_CATEGORY_DECIDED` | Раздел «Магазины» (D-0.36) |
| `SHOP_FRAMES_BUDGET` | Бюджет разбора кадров нейронкой (D-0.46), `amount` в центах |
| `PROMO_CODE_CREATED` / `PROMO_CODE_REVOKED` | Одноразовые промокоды (D-151), в `reason` только `last4` |
| `PROMO_CAMPAIGN_CREATED` / `_REVOKED` / `_CODE_REVEALED` | Коды для листовок (D-166) |

### 13.16. Статусные машины вещи и сделки (по коду)

Ниже — все места в `backend/app`, где статус присваивается (поиск `status = ItemStatus.` / `status = DealStatus.` и `.values(status=…)`). Продуктовый смысл переходов — §6; нумерация T1a–T8 — `docs/architecture/deal-flow.md`.

#### Вещь (`items.status`)

| Из | В | Где (функция) | Условие / побочные эффекты |
|---|---|---|---|
| — | `PENDING` | `item_service.create_item` | Загрузка вещи |
| `PENDING` | `ACTIVE` | `moderation_service._apply_verdict` | Одобрено и оценено; снимок цены (`apply_prices`) |
| `PENDING` | `ACTIVE` | `moderation_service._apply_text_only_approval` | D-114 «умный пасс»: правка только текста у вещи из ленты; сверка `moderation_epoch` |
| `PENDING` | `REJECTED` | `moderation_service._apply_verdict` | Не одобрено, либо категория не найдена |
| `PENDING` | `NEEDS_REVIEW` | `moderation_service._apply_verdict` | Модель пометила, неоценимо, либо пересдача после снятия модератором (`fallback = after_takedown`) |
| `PENDING` | `NEEDS_REVIEW` | `workers/moderation.sweep_stuck_pending` | Вещь зависла в PENDING дольше порога |
| `NEEDS_REVIEW` | `ACTIVE` | `moderation_service.manual_approve` | Модератор; категория, состояние и цена ставятся вручную |
| `NEEDS_REVIEW` | `REJECTED` | `moderation_service.manual_reject` | Модератор |
| `ACTIVE`, `REJECTED`, `NEEDS_REVIEW` | `PENDING` | `item_service.resubmit_item` | Правка живой вещи (D-114) или восстановление после отказа (тратит `resubmit_count`). Запрещено при живой сделке (409 `item_in_deal`); `moderation_epoch` растёт |
| `ACTIVE` | `REJECTED` / `NEEDS_REVIEW` | `workers/moderation.process_report_recheck` | Повторная проверка по жалобам |
| `ACTIVE` | `NEEDS_REVIEW` | `workers/feed_ranking.autohide_rejected` | Автоскрытие по «мимо» (Core UPDATE) |
| `ACTIVE` | `PENDING_ACCEPTANCE` | `deal_service.request` | «Хочу забрать»: создаётся `Deal(REQUESTED)`; требует `price_points` |
| `PENDING_ACCEPTANCE` | `RESERVED` | `deal_service.accept` | HOLD получателю, сделка → AGREED |
| `PENDING_ACCEPTANCE` | `ACTIVE` | `deal_service.accept` / `decline` / `withdraw` / `_timeout_request` | Не хватило баллов / отказ отдающей / отзыв заявки / истекло окно ответа |
| `RESERVED` | `ACTIVE` | `deal_service.cancel` | Отмена после AGREED, `RELEASE` |
| `RESERVED` | `ACTIVE` | `deal_service.admin_resolve` | Спор решён в пользу получателя, `RELEASE` |
| `RESERVED` | `HANDED_OVER` | `deal_service._settle_to_giver` | Из `receiver_confirm`, `admin_resolve` (в пользу отдающей), `_timeout_giver_confirmed` (72 ч); `CREDIT` отдающей |
| `ACTIVE`, `PENDING_ACCEPTANCE`, `RESERVED` | `REJECTED` | `deal_service.moderator_takedown_item` | Снятие модератором (D-103), метка `moderation_meta.manual_takedown`; живые сделки → CANCELLED (`RELEASE` для AGREED/GIVER_CONFIRMED); при `DISPUTED` — отказ; избранное вещи удаляется |
| `REJECTED` (снятая модератором) | `ACTIVE` | `deal_service.moderator_restore_item` | Возврат в ленту; нельзя, если фото уже вычищены, нет цены или хозяйка удалила аккаунт |
| любой, кроме `WITHDRAWN` и `HANDED_OVER` | `WITHDRAWN` | `deal_service.cascade_delete_item` | Хозяйка «убрала» вещь; живые сделки → CANCELLED (`OWNER_WITHDREW`, `RELEASE` для AGREED/GIVER_CONFIRMED); при `DISPUTED` — 423; избранное вещи удаляется |
| `REJECTED` | `WITHDRAWN` | `wardrobe_service.close_superseded_publication` | Отклонённую публикацию вытеснила новая (D-142); `terminal_at` сохраняется прежним |
| всё, кроме `HANDED_OVER`, `REJECTED`, `WITHDRAWN` | `REJECTED` | `account_service.retire_items_stmt` | Удаление аккаунта (Core UPDATE, `terminal_at = now()` ставится явно). Удаление запрещено при живой сделке (409 `active_deal_exists`). Тот же стейтмент зовёт разовый добор бэклога `backend/app/scripts/close_orphan_items.py` (B-85) |

`CHARITY_PENDING` не присваивается нигде (off-ramp D-51 снят), значение есть только у старых строк. Терминалы для очистки фото: `HANDED_OVER`, `REJECTED`, `WITHDRAWN` (`lifecycle._ITEM_TERMINAL`).

#### Сделка (`deals.status`)

| Из | В | Где (функция) | Условие / побочные эффекты |
|---|---|---|---|
| — | `REQUESTED` | `deal_service.request` | Гард D-97 (`balance − Σ живых REQUESTED ≥ price`) под advisory-локом; вещь → `PENDING_ACCEPTANCE`; холда нет |
| `REQUESTED` | `AGREED` | `deal_service.accept` | `HOLD` (`hold:deal:{id}`), `accepted_at`, вещь → `RESERVED` |
| `REQUESTED` | `CANCELLED` | `deal_service.accept` | `INSUFFICIENT_BALANCE` |
| `REQUESTED` | `CANCELLED` | `deal_service.decline` | `GIVER_DECLINE`, `cancelled_by = giver` |
| `REQUESTED` | `CANCELLED` | `deal_service.withdraw` | `RECEIVER_WITHDRAW`, `cancelled_by = receiver` |
| `REQUESTED` | `CANCELLED` | `deal_service._timeout_request` | `REQUEST_TIMEOUT` |
| `AGREED` | `GIVER_CONFIRMED` | `deal_service.giver_confirm` | «Я отдала», `giver_confirmed_at` |
| `AGREED`, `GIVER_CONFIRMED` | `DISPUTED` | `deal_service.dispute` | `disputed_at` |
| `AGREED` | `CANCELLED` | `deal_service.cancel` | Любой участник; `USER_CANCEL_PRE_MEET`, `RELEASE`, `rating_exempt` по квоте |
| `GIVER_CONFIRMED` | `CANCELLED` | `deal_service.cancel` | Только получатель (отдающей после «Я отдала» отмена закрыта); `USER_CANCEL_POST_CONFIRM`, `RELEASE` |
| `GIVER_CONFIRMED` | `COMPLETED` | `deal_service.receiver_confirm` → `_settle_to_giver` | `settled_by = RECEIVER`, `CREDIT` |
| `GIVER_CONFIRMED` | `COMPLETED` | `deal_service._timeout_giver_confirmed` → `_settle_to_giver` | Автозачёт через 72 ч, `settled_by = AUTO` |
| `DISPUTED` | `COMPLETED` | `deal_service.admin_resolve` (исход `giver`) | `settled_by = ADMIN`, `CREDIT` |
| `DISPUTED` | `CANCELLED` | `deal_service.admin_resolve` (исход `receiver`) | `DISPUTE_RECEIVER`, `RELEASE` |
| `REQUESTED`, `AGREED`, `GIVER_CONFIRMED` | `CANCELLED` | `deal_service.cascade_delete_item` | Хозяйка сняла вещь: `OWNER_WITHDREW`, `cancelled_by = owner` |
| `REQUESTED`, `AGREED`, `GIVER_CONFIRMED` | `CANCELLED` | `deal_service.moderator_takedown_item` | `MODERATOR_TAKEDOWN`, `cancelled_by = NULL`, `rating_exempt = true` |

**Терминалы:** `COMPLETED` и `CANCELLED`. Из `COMPLETED` с `settled_by = AUTO` можно открыть пост-спор (`deal_service.post_dispute`): статус не меняется, пишутся только `post_dispute_*`; при `FRAUD_CONFIRMED` — `DEBIT` отдающей и `RELEASE` получателю, сделка остаётся `COMPLETED`. Таймаута для `AGREED` нет (D-141): бывший T5 (`AGREED_TIMEOUT`) не пишется. Подтверждение передачи — две кнопки («Я отдала» → «Я забрала»), не 4-значный код.

### 13.17. Авто-стамп жизненного цикла (`backend/app/models/lifecycle.py`)

Не таблица, а один `before_flush`-слушатель SQLAlchemy (`@event.listens_for(Session, "before_flush")`), регистрируется импортом в `models/__init__.py`. Срабатывает на объектах `Item` и `Deal` в `session.new` и `session.dirty`, у которых в этом flush **присвоен** `status`:

- `Item` → `ACTIVE`:
  - `activated_at = now`, только если он ещё NULL (первая активация — часы 72-часовой ликвидности). В тот же момент засевается `feed_score = freshness_seed(settings, condition, presentation_quality)`, чтобы новая вещь сразу ранжировалась высоко;
  - `reactivated_at = now` — на **каждом** входе в ACTIVE (L26, окно вливания в живую колоду);
  - `terminal_at = None`.
- `Item` → `HANDED_OVER` / `REJECTED` / `WITHDRAWN`: `terminal_at = now` (часы очистки фото).
- `Item` → любой другой статус (`PENDING`, `NEEDS_REVIEW`, `PENDING_ACCEPTANCE`, `RESERVED`, `CHARITY_PENDING`): `terminal_at = None` (вещь не подлежит очистке).
- `Deal` → `CANCELLED`: `cancelled_at = now`, если ещё NULL (часы очистки чата).

**Ограничение:** слушатель срабатывает только на ORM-flush. Core-`UPDATE` (`update(Item).values(status=…)`) его обходит — поэтому `account_service.retire_items_stmt` ставит `terminal_at` явно, а `cascade_delete_item` и `moderator_takedown_item` закрывают сделки через ORM-объекты (комментарии в `deal_service.py`). `workers/feed_ranking.autohide_rejected` тоже Core-UPDATE (ACTIVE → NEEDS_REVIEW), якоря там не трогаются.

### 13.18. Снятое и явное закрытие частых галлюцинаций

| Утверждение | Как на самом деле | Источник |
|---|---|---|
| «Есть модель/таблица `Interest`, свайп вправо создаёт `Interest(ACTIVE)` с холдом» | **Нет.** Таблица `interests` дропнута миграцией `e8b4c5d2f1a9` (D-18). Свайп вправо — `favorites`, без холда; заявка — `Deal(REQUESTED)`, тоже без холда; холд — только на принятии | `favorite.py`, `deal.py`, `alembic/versions/e8b4c5d2f1a9_drop_interests.py` |
| «`points_transactions.related_interest_id` — живая ссылка» | **Мёртвая колонка** без FK; ни один вызов `apply_ledger_entry` её не заполняет; преемник — `related_deal_id` | `points_transaction.py`, `services/points_service.py` |
| «У пользователя есть колонка баланса» | **Нет** ни у баллов, ни у примерок. Баланс баллов = `Σ points_transactions.amount`, баланс примерок = `Σ tryon_credits.amount` по кошельку | `user.py`, `points_transaction.py`, `tryon_credit.py` |
| «У сделки терминал `HANDED_OVER`» / «`DealStatus.HANDED_OVER`» | `HANDED_OVER` — статус **вещи**. Терминалы сделки — `COMPLETED` и `CANCELLED` | `enums.py` |
| «Одна живая сделка на вещь — обычный UNIQUE» | **Частичный** уникальный индекс `uq_deal_live_item (item_id) WHERE status <> 'CANCELLED'`; после CANCELLED можно подать заявку снова | `deal.py`, миграция `d7a3f4b1c2e8` |
| «Таблицы `TryonCredit` нет, счётчик примерок — `users.tryon_used`» (прошлая редакция) | `tryon_credits` есть (D-55); `users.tryon_used` дропнута миграцией `b3d5f7a9c1e2` | `tryon_credit.py` |
| «Уникальность push-токена — `(user_id, platform)`» | С D-129 уникален `token` (`uq_device_token_token`), старое ограничение снято миграцией `a7d3c9f2b418` | `device_token.py` |
| «Товары магазинов лежат в `items`» | Нет: отдельные таблицы `shop_*`, без хозяйки, баллов и сделки | `shop.py` |
| «Колонки off-ramp `needs_handoff` / `handoff_*` у вещи» | Дропнуты миграцией `f3c81b06de24` (D-51 снят); остались только `charity_intent_at` и значение `CHARITY_PENDING` | `item.py` |
| «`ItemStatus.CHARITY_PENDING` ставится сейчас» | Не присваивается нигде в коде; значение живёт ради старых строк | поиск по `backend/app` |
| «Сделка в AGREED закрывается по таймауту 72 ч (T5)» | Нет (D-141); `AGREED_TIMEOUT` не пишется | `enums.py`, `DealCancelReason` |
| «`push_transborder_consent` / `taste_profile_opt_in` гейтят что-то» | Мёртвые поля (D-129, D-127); пуши гейтит `trans_border_consent` | `user.py` |
| «`swipe_lefts` хранятся вечно» | Физически чистятся через 7 дней (`swipe_left_retention_days`), число переезжает в `items.left_count_archived` | `item.py`, `core/config.py` |
| «Уход в магазин пишется с `user_id` и `product_id`» | `shop_out_clicks` — только `subid` без `user_id`; `shop_out_intents` — `user_id` без товара (HMAC-токен), `shop_interactions` исхода `OUT` не имеет | `shop.py`, `shop_out_intent.py`, `shop_interaction.py` |
| «`TasteLane` — PG-enum `taste_lane`» | Строка `VARCHAR(16)` (`native_enum=False`) | `user_category_taste.py`, миграция `a2cff75a5b55` |

**Индексы, которые есть в БД, но не объявлены в моделях** (созданы только миграциями; `Base.metadata.create_all` в тестах их не создаёт): `ix_users_seed`, `ix_deals_cancelled_by`, `ix_payments_status_created`, `ix_tryon_credits_user_wallet`, `ix_pickup_conversion_pending`, `uq_ops_notify_targets_user`, `uq_ops_notify_targets_chat`. **Обратный случай:** `ix_feedback_status` объявлен в модели, но ни одна миграция его не создаёт.

---

## 14. Мобильное приложение: навигация, экраны, компоненты, состояние

Мобильный клиент — React Native 0.85.3 + Expo SDK 56 (`expo` 56.0.16), React 19.2.3, TypeScript; навигация — React Navigation 7 (`native-stack` + `bottom-tabs`), состояние — zustand 5, жесты и анимация — `react-native-gesture-handler` 2.31 + `react-native-reanimated` 4.3, шторки — `@gorhom/bottom-sheet` 5, картинки — `expo-image`, анимации-церемонии — `lottie-react-native` (mobile/package.json). Имя приложения «SWAP», bundle/package `ru.swap.app`, только портрет, светлая тема, `supportsTablet: false`, URL-схема `swap` (mobile/app.json). Версия — 0.1.4 (§14.13).

Всё, что ниже названо «флагом», — либо константа в исходнике (меняется правкой и едет по OTA), либо `EXPO_PUBLIC_*` (впекается в бандл на сборке/экспорте). Сводная таблица — §14.12.

### 14.1. Точка входа (App.tsx)

`mobile/App.tsx` на уровне модуля (до первого рендера) выполняет (mobile/App.tsx):

- `initYandexMaps()` — инициализация Yandex MapKit ключом `EXPO_PUBLIC_YANDEX_MAPKIT_KEY`; без ключа или без нативного модуля — no-op (mobile/src/lib/maps.ts);
- `startAppMetricaOnLaunch()` — AppMetrica (D-165), активируется только если согласие на этом устройстве уже дано (§14.10);
- `fetch(EXPO_PUBLIC_MEDIA_ORIGIN, { method: 'HEAD' })` — прогрев TLS к фото-хосту на холодном старте (D-64); пустая переменная — no-op;
- `installGlobalErrorReporter()` — фатальные JS-ошибки уходят на `POST /client-logs` (mobile/src/lib/clientLog.ts);
- `installTelemetry()` + `trackAppOpen()` — клиентская телеметрия D-60; `client:app_open` уезжает публичным каналом `/analytics/public-batch` до логина (mobile/src/lib/telemetry.ts);
- `installPushRuntime()` — приём пушей D-129: обработчик показа, маршрутизация тапа, холодный старт по тапу, ротация токена (mobile/src/lib/pushRuntime.ts);
- `installPushTokenSync()` — выключенные в ОС уведомления снимают токен с сервера, согласие не трогается (mobile/src/lib/pushTokenSync.ts);
- `installFeedPositionSync()` — серверная позиция ленты ⇄ стор `feedMode` (D-0.36), под `SHOP_FEED` (mobile/src/store/feedModeSync.ts);
- `installOnboardingSync()` — `POST /users/me/onboarding/complete` и его повтор после сетевой ошибки (D-0.29), под `SHOP_FEED` (mobile/src/store/onboardingSync.ts).

Рендер: пока не загружены шрифты (Unbounded 800, Golos Text 400/500/600/700 через `@expo-google-fonts` и иконочный шрифт `Phosphor` — сабсет 22 КБ, mobile/src/lib/phosphor.ts), показывается пустой `View` цвета `color.bg`; ошибка загрузки шрифта не держит заглушку — приложение идёт на системном фолбэке. Дальше дерево `GestureHandlerRootView` → `ErrorBoundary` → `SafeAreaProvider` → `BottomSheetModalProvider` → `NavigationContainer` (тема с фоном `color.bg`, `ref={navigationRef}`, `onStateChange` шлёт `client:screen_view` с дедупом подряд идущих имён) (mobile/App.tsx).

Внутри `NavigationContainer`, сиблингами `RootNavigator`, смонтированы полноэкранные хосты и глобальные поверхности — порядок монтирования задаёт порядок наложения (mobile/App.tsx):

| Хост | Назначение | Файл |
|------|-----------|------|
| `SignatureMomentHost` | церемонии двух пиков воронки Даром: «Тебя выбрали» и «Вещь дома, +N» | components/moment/SignatureMomentHost.tsx |
| `EventAnnouncementHost` | первый показ анонса офлайн-свопа (D-49) | components/events/EventAnnouncementHost.tsx |
| `ItemSentHost` | благодарность за отданную вещь (сосед церемонии, не её третий вид) | components/moment/ItemSentHost.tsx |
| `DailyLookHost` | «собрали образ на сегодня» (D-120) | components/wardrobe/DailyLookHost.tsx |
| `DailyLookPromoHost` | анонс образа дня тем, у кого гардероба нет (D-125), один раз за жизнь аккаунта | components/wardrobe/DailyLookPromoHost.tsx |
| `TransBorderConsentHost` | возврат трансграничного согласия по коду ответа `trans_border_consent_required` с любого экрана | components/consent/TransBorderConsentHost.tsx |
| `PushPrimerHost` | праймер уведомлений (D-129) | components/push/PushPrimerHost.tsx |
| `ReferralConfirmHost` | «N зовёт тебя в SWAP» (без имени — «Тебя пригласили в SWAP», lib/referral.ts) после первой верификации (D-132) | components/referral/ReferralConfirmHost.tsx |
| `AppToast` | однослотовый тост | components/ui/AppToast.tsx |
| `OfflineChip` | статус связи | components/ui/OfflineChip.tsx |
| `AppDialog` | единственный диалог-вопрос (замена `Alert.alert`) | components/ui/AppDialog.tsx |
| `OtaReloadHost` | автоприменение скачанного OTA | components/update/OtaReloadHost.tsx |
| `AutumnLeavesOverlay` | сезонный листопад, только 1 сентября, касаний не ловит | components/delight/AutumnLeaves.tsx |
| `AnchoredMenu` | меню у кнопки «•••» | components/ui/AnchoredMenu.tsx |

`StatusBar style="dark"`. Системная навбар-полоса Android скрыта плагином `expo-navigation-bar { hidden: true }` в app.json (только в настоящей сборке) (mobile/App.tsx, mobile/app.json).

Общий каркас экранов — `Screen` (заголовок, `onBack`/`onClose`/`headerRight`/`titleAccessory`/`onTitlePress`/`background`/`bottomInset`) (mobile/src/components/ui/Screen.tsx).

### 14.2. Корневая навигация и гейты (RootNavigator)

Один нативный стек `createNativeStackNavigator<RootStackParamList>` с `headerShown: false`. Набор экранов определяется реактивно по сторам `auth`, `onboarding`, `profile` (mobile/src/navigation/RootNavigator.tsx):

1. **Сплэш.** `Splash` (`SplashScreen`) показывается, пока `!authHydrated` (восстановление сессии из refresh-токена, B-07) ИЛИ пока действует `holdForProfile`: под `SHOP_FEED`, залогинен, согласие не требуется, `/users/me` ещё не ответил, на установке онбординг v2 ещё ни разу не подтверждён сервером (`!v2Confirmed && v2DoneUserId == null`) — сплэш ждёт профиль не дольше `ONBOARDING_PROFILE_WAIT_MS = 2500` мс (mobile/src/navigation/RootNavigator.tsx, mobile/src/lib/onboardingV2.ts). Сам сплэш — не спиннер, а анимированный вордмарк: два «SWAP» друг под другом меняются местами (пауза 1000 мс, ход 288 мс), при reduce-motion статичен (mobile/src/screens/SplashScreen.tsx). Оживление сессии держит сплэш не дольше `SPLASH_MAX_WAIT_MS = 1500` мс, дальше человек входит с тем токеном, что есть, а рефреш доводится в фоне (mobile/src/store/auth.ts).
2. **Не залогинен** → `Phone`, `Code`, `LegalDoc` (юрдок публичен, доступен до входа).
3. **Залогинен** → сначала гейт `ConsentGate`, если `consentRequired`; иначе гейт `Onboarding`, если `shouldShowOnboarding(...)` истинно. Оба с `gestureEnabled: false`. Затем всегда зарегистрированы: `Tabs`, `DealChat`, `Swaps`, `MyItems`, `EditItem`, `WardrobeGive`, `WardrobeSort` (`gestureEnabled: false`, D-142), `PublicProfile`, `BlockedUsers`, `Feedback`, `FeedbackCompose`, `Looks`, `LookComposer`, `EventDetail`, `LegalDoc`; под `SHOP_FEED` дополнительно `ShopProduct` и `ShopStore` (без флага этих роутов нет вовсе) (mobile/src/navigation/RootNavigator.tsx).

**Гейт онбординга** (`shouldShowOnboarding`, mobile/src/lib/onboardingV2.ts):
- без `SHOP_FEED` — прежнее правило: `hydrated && !seen` (флаг `swap.onboarding.seen` в AsyncStorage, один на установку);
- с `SHOP_FEED` (текущее состояние) — решает сервер: `onboarding_required` из `/users/me`; если он `true`, онбординг показывается, пока текущий `userId` не совпал с локальной отметкой `v2DoneUserId` (прошёл на этой установке, сервер ещё не подтвердил); если сервер не ответил — страховка по локальному `seen`. Если ответ сервера пришёл, когда табы уже стоят, навигатор сам делает `navigationRef.resetRoot` на `Onboarding` (mobile/src/navigation/RootNavigator.tsx).
- Экран: под `SHOP_FEED` — `OnboardingV2Screen`, без флага — прежний `OnboardingScreen` (mobile/src/navigation/RootNavigator.tsx). Содержимое обоих — §14.4.
- Флаг `seen` сбрасывается ровно в одном месте — `setSession` при `is_new_user` (регистрация нового номера); выход из сессии его не трогает (B-92) (mobile/src/store/auth.ts, mobile/src/store/onboarding.ts).

**Параметры роутов** (`RootStackParamList`, mobile/src/navigation/types.ts):

| Роут | Параметры | Откуда открывается |
|------|-----------|--------------------|
| `Code` | `{ phone, devCode, resendIn?, channel? }`, `channel`: `'voice' \| 'flashcall' \| 'dev' \| 'sms_failed'` | `PhoneScreen` |
| `LegalDoc` | `{ slug: LegalSlug }` | ссылки `LegalLink` на экране входа, на гейте согласия и в `TransBorderConsentHost` |
| `Tabs` | `NavigatorScreenParams<TabParamList>` | — |
| `DealChat` | `{ deal: Deal }` | строки `Swaps` и лотка «Свопы», CTA церемонии «Тебя выбрали» (пуш и WS-тост ведут в список, не в чат) |
| `Swaps` | — | лоток «Свопы» в «Избранном» (§14.6) |
| `MyItems` | — | профиль («Моя одежда»), после публикации вещи, пуш по вещи |
| `EditItem` | `{ itemId }` | «Мои вещи» → «Редактировать» (D-114), шторка вещи гардероба (опубликованная вещь) |
| `WardrobeGive` | `{ wardrobeItemId, queue?: number[], source?: 'sort' \| 'sheet' }` | шторка вещи гардероба, сессия разбора |
| `WardrobeSort` | — | гардероб |
| `PublicProfile` | `{ userId }` | карточка заявки, шторка контрагента, чип владелицы |
| `BlockedUsers`, `Feedback`, `FeedbackCompose`, `Looks` | — | профиль (`BlockedUsers`, `Feedback`; `Feedback` ещё из пуша), экран обращений (`FeedbackCompose`), гардероб (`Looks`) |
| `LookComposer` | `{ lookId?, prefillItemId? }` | образы, шторка вещи гардероба |
| `EventDetail` | `{ eventId }` | анонс, баннер события |
| `ShopProduct` | `{ id, saved?, from?: ShopWardrobeEntry }` | колода Shop, магазин, избранное, шторка вещи гардероба (только `SHOP_FEED`) |
| `ShopStore` | `{ id }` | строка бренда в колоде Shop, экран товара (только `SHOP_FEED`) |

`EditItem` и `WardrobeGive` — тот же `UploadItemScreen`, что и таб «Отдать», но отдельными роутами: параметр таба затёр бы недописанный черновик новой вещи (mobile/src/navigation/types.ts).

**Навигация вне навигатора.** Хосты-сиблинги в App.tsx и WS-обработчики ходят через `navigationRef` (mobile/src/navigation/ref.ts). Содержимое `BottomSheetModal` рендерится порталом над `NavigationContainer`, то есть вне навигационных контекстов: `useNavigation()` внутри шторки бросает и роняет всё дерево (прод-инцидент 02.09.2026). Для таких мест есть `useSafeNavigation()` — берёт локальный контекст, затем контекст контейнера, затем `navigationRef`, иначе `null` (mobile/src/navigation/useSafeNavigation.ts, mobile/src/lib/safeNavigate.ts).

**Телеметрия экранов.** `client:screen_view` шлётся из `onStateChange` контейнера по имени текущего роута; имена роутов зеркалятся серверным allowlist экранов (mobile/App.tsx, mobile/src/navigation/types.ts).

### 14.3. Нижний бар (TabNavigator)

`TabNavigator` выбирает одну из двух раскладок по константе `TAB_BAR_FLOATING` (mobile/src/lib/tabBar.ts) — **сейчас `false`, то есть работает классический бар** (mobile/src/navigation/TabNavigator.tsx). Плавающая пилюля (D-145) сохранена под флагом с 2026-09-15 (D-146).

**Табы** (`TabParamList`, mobile/src/navigation/types.ts; порядок — mobile/src/navigation/TabNavigatorClassic.tsx):

| # | Роут | Заголовок | Экран | Иконка (классика) | Иконка (пилюля, Phosphor) |
|---|------|-----------|-------|-------------------|---------------------------|
| 1 | `Feed` | «Лента» | `FeedScreen` | Ionicons `albums` / `albums-outline` | `cards` |
| 2 | `Favorites` | «Избранное» | `FavoritesScreen` | Ionicons `heart` / `heart-outline` + пульс/точки/бейдж | `heart` |
| 3 | `Give` | «Отдать» | `UploadItemScreen` | пустой слот под диском | круг справа от пилюли |
| 4 | `Wardrobe` | «Гардероб» | `WardrobeScreen` | MaterialCommunityIcons `hanger` | `coat-hanger` |
| 5 | `Profile` | «Профиль» | `ProfileScreen` | Ionicons `person-circle` / `-outline` | `user` |

- `Wardrobe` рендерится только при `WARDROBE_ENABLED` (`EXPO_PUBLIC_WARDROBE_ENABLED === '1'`, mobile/src/lib/wardrobe.ts); во всех четырёх профилях eas.json переменная `"1"` (mobile/eas.json). Без неё бар четырёхслотовый. Параметр `Wardrobe: { addSeq? }` — запрос «открой шторку добавления» от диска бара.
- Начальный таб — `Feed`; только в `__DEV__` его можно переопределить `EXPO_PUBLIC_DEV_TAB` из списка `['Feed','Favorites','Give','Wardrobe','Profile']` (mobile/src/navigation/TabNavigatorClassic.tsx, TabNavigatorFloating.tsx).
- Оба варианта: `detachInactiveScreens={false}` (обход пустой сцены на iOS, react-native-screens#3550), анимация смены таба `shift` + timing `dur.d2` на `easeOut`; в классике при reduce-motion — `fade`. Оба вызывают `useRealtime()` (WS живёт, пока смонтированы табы) и разово `useProfile.getState().refresh()` (mobile/src/navigation/TabNavigatorClassic.tsx, TabNavigatorFloating.tsx).

**Иконка «Избранное»** (оба варианта): сердце бьётся («тук-ТУК», цикл ≈1 с), пока `useFavoritesSignal.hintPulse` и таб не в фокусе (D-89), при reduce-motion — статичная точка; точка непрочитанного чата, если `useDeals.unread` непуст (D-110); `UnseenBadge` — число непросмотренных сохранённых товаров Shop (D-0.21, без `SHOP_FEED` и при нуле не рисуется) (mobile/src/navigation/TabNavigatorClassic.tsx, mobile/src/components/shop/UnseenBadge.tsx).

**Классический бар (действует).** Подписи под иконками (свой `TabLabel`: одна строка, `maxFontSizeMultiplier` 1.2); ниже порога узкого окна (леттербокс ~194 dp, порог строго ниже 320 dp) подписи скрываются (`tabLabelsVisible`, mobile/src/lib/narrowLayout.ts); высота `54 + tabBottomPad`, где `tabBottomPad = max(insets.bottom − 10, 8)`; `tabBarHideOnKeyboard`. Слот `Give` пустой (без иконки и подписи), а над ним — **диск «Отдать»**: зелёный круг 44 dp с кольцом 3 dp цвета полотна, сидит на кромке бара во «впадине» цвета фона. Диск — абсолютный сосед навигатора (касание за границами родителя в RN не доставляется). На табах `Feed` и `Wardrobe` диск парит над кромкой, на остальных заплывает в свой слот. На табе `Wardrobe` диск переворачивается (rotateY 180°, при reduce-motion — кроссфейд) в лицо «в шкаф» (графит `btnBg`, футболка с плюсом) и открывает шторку добавления в гардероб через `navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })`; на остальных — `navigate('Tabs', { screen: 'Give' })`. Хаптик `tick`; событие `client:tap { target: 'upload_start' }` — только в режиме «Отдать» (его же шлёт `tabPress` слота `Give`), в режиме «в шкаф» не шлётся. С клавиатурой диск и впадина скрываются (mobile/src/navigation/TabNavigatorClassic.tsx).

**Бар и позиция ленты (D-0.18 вариант Б, D-0.2).** При `SHOP_FEED` раскладку считает `barLayout(feedPosition, shopLive, { wardrobeTab })` (mobile/src/lib/shopFeed.ts):
- позиция `free` (SWAP Даром) → пять слотов, слот «Отдать» раскрыт, диск и впадина видны;
- позиции `main` (SWAP Shop) и `kids` (SWAP Kids) → слот «Отдать» схлопнут до ширины 0, четыре соседа делят строку, диска и впадины нет — **на магазинных лентах отдавать не предлагаем, на любом табе**;
- исключение — таб `Wardrobe`: диск (лицом «в шкаф») появляется и при магазинной позиции, но слот в строке не возвращается;
- переход анимирован: ширина слота — reanimated в UI-потоке, диск проявляется с усадкой 0,6→1 и прозрачностью (`dur.d2`), reduce-motion — мгновенно;
- `shopLive = SHOP_FEED && !serverOff` (`useShopLive`, mobile/src/store/shopAvailability.ts): если сервер ответил на `/shop/*` 404 `not_found`, бар ведёт себя как без Shop (диск на месте).
Без `SHOP_FEED` бар всегда пятислотный с диском (mobile/src/navigation/TabNavigatorClassic.tsx).

**Плавающая пилюля (за флагом, выключена).** Свой `tabBar` — `FloatingTabBar`: пилюля с иконками Phosphor без подписей высотой 58 dp (узкое окно — 50), полотно `rgba(255,255,255,0.9)` без настоящего блюра, отдельный круг «Отдать» справа; на гардеробе та же смена лица диска, но кроссфейдом с усадкой, не `rotateY`. `useTabBarInset()` отдаёт высоту бара экранам только при `TAB_BAR_FLOATING`, иначе 0 (mobile/src/navigation/FloatingTabBar.tsx, TabNavigatorFloating.tsx). В `FloatingTabBar` правила `barLayout` / `SHOP_FEED` не применяются — диск «Отдать» в пилюле виден на любой позиции ленты (mobile/src/navigation/FloatingTabBar.tsx — по grep нет ни `SHOP_FEED`, ни `barLayout`).

**Позиции ленты** (D-0.26, mobile/src/lib/shopFeed.ts, mobile/src/store/feedMode.ts):

| Позиция | Имя ленты | Что показывает таб «Лента» |
|---------|-----------|----------------------------|
| `main` | SWAP Shop | `ShopFeedScreen` — товары магазинов (§14.5) |
| `kids` | SWAP Kids | `ShopFeedScreen` в детском слое (товары магазинов) |
| `free` | SWAP Даром | `FreeFeedScreen` — вещи людей (§14.5) |

- Порядок в шторке выбора ленты и в коде: Shop, Kids, Даром. Дефолт новой установки и стора до гидрации: с `SHOP_FEED` — `main`, без — `free` (`defaultFeedPosition`). Без `SHOP_FEED` позиция `main` сворачивается в `free` (`normalizeFeedPosition`).
- Развилка — в `FeedScreen`: `ShopFeedScreen` подключён ленивым `require` только под `SHOP_FEED` (без флага модуль и вся ветка Shop в рантайме не грузятся), и рендерится при `shopLive && feedPosition !== 'free'`; иначе `FreeFeedScreen`. При выключенном на сервере Shop позиция не меняется: `kids` живёт прежним детским режимом Даром, `main` — всей лентой Даром (mobile/src/screens/feed/FeedScreen.tsx).
- Хранение: диск — `swap.feedMode.position` + зеркальный legacy-ключ `swap.feedMode.kids` для старых бандлов; сервер — `PUT /users/me/feed-position` через `installFeedPositionSync` (fire-and-forget только на реальную смену; GET клиент не зовёт — позиция приезжает полем `/users/me`, и этот ответ перекрывает диск, но не выбор человека в текущей сессии) (mobile/src/store/feedMode.ts, mobile/src/store/feedModeSync.ts).
- После онбординга v2 позиция ставится в `main` и человек приземляется в `Tabs → Feed` (mobile/src/screens/onboarding/OnboardingV2Screen.tsx).

### 14.4. Экраны (mobile/src/screens/)

Одна строка на экран; подробности ключевых — ниже таблицы. Бизнес-правила, которые экран только отображает, описаны в §3 (Shop), §4 (ленты), §5–6 (баллы и Даром), §8 (гардероб), §9 (примерка), §18 (вход).

| Папка / файл | Роут | Назначение |
|---|---|---|
| `SplashScreen.tsx` | `Splash` | Холодный старт: анимированный вордмарк, пока оживает сессия или ждётся профиль (§14.2) |
| `auth/PhoneScreen.tsx` | `Phone` | Вход по телефону: `+7` + 10 цифр (E.164), «Получить код» = принятие ToS / Правил сообщества / Политики (ссылки на `LegalDoc`) и включение AppMetrica (D-165); `sms_send_failed` → `Code` в состоянии `sms_failed` |
| `auth/CodeScreen.tsx` | `Code` | Ввод кода; копия по каналу (`voice` — робот продиктует, `flashcall` — последние 4 цифры номера, иначе SMS, `sms_failed` — сразу выход в Telegram), таймер повтора (из `resend_in`, по умолчанию 60 с), телеграм-выход D-73 с паузой 30 с, восстановление удалённого аккаунта через `reactivate` (D-33) |
| `consent/ConsentScreen.tsx` (`ConsentGate`) | `ConsentGate` | Пост-логин гейт 152-ФЗ: галки `phone_pd`, `geo_pd` (опц.), `trans_border` (опц., покрывает и фото/примерку, и доставку пушей, D-129), `age18` (единственная обязательная); `tos: true` отправляется без галки — принят на экране входа → `POST /users/me/consent` |
| `onboarding/OnboardingV2Screen.tsx` | `Onboarding` (под `SHOP_FEED`) | Единый обязательный проход D-0.29: слайды `announce` (только существующим) → `swipe` → `tryon` → `free` → `points` → `city` (только без гео); «Далее» на каждом, «Пропустить» нет; финал → позиция `main`, `Tabs → Feed` |
| `onboarding/OnboardingScreen.tsx` | `Onboarding` (без `SHOP_FEED`) | Прежний онбординг: слайды `points`, `take`, `kids` + `wardrobe` при `WARDROBE_ENABLED`; финал → `markSeen()` |
| `feed/FeedScreen.tsx` | таб `Feed` | Развилка лент: `ShopFeedScreen` на `main`/`kids` при живом Shop, иначе `FreeFeedScreen` (лента Даром) |
| `shop/ShopFeedScreen.tsx` | (внутри таба `Feed`) | Колода SWAP Shop / SWAP Kids: `GET /shop/feed?position`, вправо — сохранить, влево — скрыть на 7 дней, тап — `ShopProduct`, тап по бренду — `ShopStore`; фильтры `ShopFilterSheet`; гео не гейт |
| `shop/ShopProductScreen.tsx` | `ShopProduct` | Экран товара: галерея, цена (только финальная, D-0.25), размеры в наличии, строка магазина, «Цвета» (D-0.38), состав/описание, «В гардероб» (`ShopWardrobeRow`, D-0.47), кнопка «В магазин» + пометка рекламы (D-0.31) → `POST /shop/products/{id}/out` → системный браузер (D-0.22) |
| `shop/ShopStoreScreen.tsx` | `ShopStore` | Экран магазина в грамматике публичного профиля (D-0.23): «юрлицо · ИНН», `conditions_text` + обязательная фраза «Продавец и условия покупки на сайте магазина», сетка товаров с курсором |
| `favorites/FavoritesScreen.tsx` | таб `Favorites` | Переключатель раскладок по `FAVORITES_TRAY` (сейчас `true` → `FavoritesTray`) |
| `favorites/FavoritesTray.tsx` | (таб `Favorites`) | Один скролл: лоток «Свопы» → сохранённые вещи и товары карточками ленты → полка «Мимо» (§14.6) |
| `favorites/FavoritesScreenClassic.tsx` | (таб `Favorites`, за флагом) | Прежние сегменты «Сохранённые / Сделки / Мимо» со свайпом B-48; сейчас не рендерится |
| `favorites/SwapsScreen.tsx` | `Swaps` | Список сделок своим экраном: группы «Отдаю / Забираю / SWAP Kids / Завершённые» (`lib/dealGroups.ts`), `AcceptCard`, `DealItemSheet`, сверка непрочитанного |
| `deal/DealChatScreen.tsx` | `DealChat` | Сделка + чат: шапка контрагента (`PartnerSheet` → `PublicProfile`), полоса вещи, чат с фото (D-80), `DealActionBar`, подтверждения, отмена, спор, пост-спор, жалоба |
| `upload/UploadItemScreen.tsx` | таб `Give`, `EditItem`, `WardrobeGive` | Форма отдачи Даром; в режиме `EditItem` — правка (D-114), в режиме `WardrobeGive` — черновик из гардероба с очередью стопки разбора |
| `items/MyItemsScreen.tsx` | `MyItems` | «Моя одежда»: свои вещи Даром, сегменты «В работе» (с бейджем ходов владелицы) / «История», меню «•••» |
| `wardrobe/WardrobeScreen.tsx` | таб `Wardrobe` | Гардероб, вариант A «Витрина»: подпись-счётчик, seed-материал или полоса «Сегодня», бирки от 12 вещей, одна сетка всех вещей, «Разобрать» |
| `components/wardrobe/SortSession.tsx` | `WardrobeSort` | Сессия разбора: колода своих вещей, влево — в стопку «отдаю», итог «Заполнить и отдать» → `WardrobeGive` с очередью (§8) |
| `wardrobe/LooksScreen.tsx` | `Looks` | Лукбук: двухколоночная галерея образов одного сорта карточки (D-119); «Собрать образ» открывает композер в draft-режиме |
| `wardrobe/LookComposerScreen.tsx` | `LookComposer` | Конструктор образа: рулетки-слоты (`SlotReel`) + сцена (`LookStage`), примерка образа (`LookTryOnSheet`) |
| `profile/ProfileScreen.tsx` | таб `Profile` | Профиль: публичная зона, баллы, «Моя одежда», «Фигура для примерки», настройки, рефералка, выход, удаление аккаунта |
| `profile/PublicProfileScreen.tsx` | `PublicProfile` | Чужой профиль: шапка + сетка активных вещей (`FeedCard` → `ItemPreviewSheet`), «Пожаловаться» (`ReportUserSheet`) / «Заблокировать» (D-63); 404 (скрыт или не существует) → «Профиль недоступен» |
| `profile/BlockedUsersScreen.tsx` | `BlockedUsers` | Список блокировок с «Разблокировать» (D-63), после — `useFeedSignal.bump()` |
| `feedback/FeedbackScreen.tsx` | `Feedback` | «Написать нам» (D-72): история обращений «Твои обращения» и ответы; пока обращений нет — сама форма |
| `feedback/FeedbackComposeScreen.tsx` | `FeedbackCompose` | Форма обращения отдельным пушем; шлёт `app_version` |
| `events/EventDetailScreen.tsx` | `EventDetail` | Карточка офлайн-свопа (D-49): Lottie `event-bike.json`, время, точный адрес, «Проложить маршрут» (Yandex Maps по https) и «Добавить в календарь» (Google Calendar) |
| `legal/LegalDocScreen.tsx` | `LegalDoc` | Ридер юрдока по `slug` (`getLegalDocument`) с рендером Markdown (`components/legal/Markdown.tsx`); доступен до входа |

Слаги юрдоков в типе: `privacy`, `tos`, `community-rules`, `pd-consent`, `recsys` (mobile/src/types/legal.ts). Ссылки в интерфейсе есть только на экране входа (`tos`, `community-rules`, `privacy`), на гейте согласия (`pd-consent`, `privacy`) и в модалке `TransBorderConsentHost` (`privacy`); на `recsys` ссылки в клиенте нет (grep по `'recsys'` находит только тип) (mobile/src/screens/auth/PhoneScreen.tsx, mobile/src/screens/consent/ConsentScreen.tsx, mobile/src/components/consent/TransBorderConsentHost.tsx).

**Лента Даром (`FreeFeedScreen`, mobile/src/screens/feed/FeedScreen.tsx).**
- Заголовок: без живого Shop (`useShopLive()` = `SHOP_FEED` и сервер не выключил Shop) — «Лента» (в Kids — `KidsWordmark`), с живым Shop — вордмарк ленты `LayerWordmark` (D-0.27); тап по заголовку открывает `KidsLayerSheet` (выбор ленты: две строки без живого Shop, три с ним — SWAP Shop · SWAP Kids · SWAP Даром). Справа — триггер фильтров с точкой, если фильтр активен.
- Слот плашек сверху, порядок зафиксирован: `UpdateBanner` → `PushBanner` → `EventBanner` (§14.7).
- Колода — `SwipeDeck` (§14.5); страницы `GET /items/feed` по 20 (`limit` по умолчанию, mobile/src/api/items.ts) с курсором и поколением `loadSeq` против гонок. Курсор решения (волна E): при заголовке `X-Feed-Decision: 1` каждые 2 решения клиент оставляет на экране 2 карточки и просит 6 новых вместо хвоста (`DECISION_EVERY`, `DECISION_KEEP`, `DECISION_PAGE`); после фона дольше 30 мин (`DECK_TTL_MS`) лента перечитывается с начала; конец колоды переспрашивается каждые 90 с (`EXHAUSTED_REPOLL_MS`); если страница пришла целиком из уже показанного, следующая запрашивается не более 3 раз подряд (`MAX_DUPLICATE_HOPS`) (mobile/src/lib/feedPaging.ts).
- Свайп вправо = `swipeRight` (в избранное, без холда, D-18), влево = `swipeLeft`; оба через очередь ретраев с ключом `free:{itemId}` и сигналами внимания карточки (§14.9). После правого свайпа — корешок «Хочу забрать» (`ClaimStub`, §14.5), заявка `requestItem(itemId, 'feed_prompt')`, отмена — `withdrawDeal` + повторный `swipeRight`.
- Гео: мягкий `GeoPrePrompt` один раз за сессию → `expo-location` (`Accuracy.Balanced`) → `updateLocation`; любой сбой → ручной `GeoPicker` (D-17).
- Фильтры — `FeedFilterSheet` (D-42/D-52, «вариант H»): «Вся лента» / «Детское» (при живом Shop; без него — «SWAP Kids · детское»), категории строками групп с раскрытием атомиков и поиском, состояние single-select («Любое» + 4 варианта), тумблер «Показывать и вещи с историей» (`include_worn`, строка видна только при `feed_worn_filter_supported`, mobile/src/lib/wornFilter.ts), размеры; «Показать вещи» применяет. Запоминание детских размеров — `useKidsSizes`.
- Примерка вещи — `TryOnSheet` (§14.5); тап по чипу владелицы → `PublicProfile`; нудж Telegram-бота `TgNudgeCard` каждый 10-й свайп, пока бот не подключён или уведомления в нём не включены.
- Пустые состояния: ошибка загрузки; «Не вижу твой город»; «Пока пусто с такими фильтрами»; «Детских вещей пока нет» (чип «Детское»); «Детских вещей рядом пока нет» (Kids без Shop); «В твоём городе пока тихо».
- Разовая подсказка `HintTooltip` к диску «Отдать» (`SHOP_COPY.freeDiscHint`).

**Лента Shop / Kids (`ShopFeedScreen`, mobile/src/screens/shop/ShopFeedScreen.tsx).** Позиция `kids` → `position = 'kids'`, иначе `'main'`; колода `ShopSwipeDeck` из `GET /shop/feed?position`; вправо — `favoriteProduct` (бесплатно, без корешка, D-0.21), влево — `skipProduct` (скрыть на 7 дней, D-0.9), оба через ту же очередь ретраев; фон `KidsBackdrop` на Kids; шапка `LayerWordmark` + `KidsLayerSheet` + `ShopFilterSheet` («Что ищем» строками, «Размер», «Цена» пресетами, «Магазины», «Есть мой размер»; пола нет, D-0.19; «Со скидкой» убран 25.09); тот же слот плашек; `ShopEmptyState` для пустых и конца колоды; разовая подсказка к переключателю лент (8 с). На загрузке модуля ставится пробник доступности Shop `installShopProbe(() => getShopFilters('main'))` (§14.3).

**Форма отдачи (`UploadItemScreen`, mobile/src/screens/upload/UploadItemScreen.tsx).**
- Заголовок «Отдать вещь» / «Редактировать вещь». Поля: фото до 5 (`MAX_PHOTOS`), до 8 МБ каждое (`MAX_PHOTO_BYTES`, зеркало бэка) (mobile/src/lib/pickItemPhotos.ts); название до 60 символов; состояние из 4 вариантов — «Новое» / «Почти новое» / «Хорошее» / «С историей» (`NEW`/`LIKE_NEW`/`GOOD`/`FAIR`, mobile/src/lib/itemText.ts) + заметка до 80 символов; категория (`CategoryPicker`); размер (D-52, только у категорий с осью размера); точка передачи `PickupLocationPicker` (ленивый `require`, только при `MAPS_ENABLED`).
- Автоопределение по первому фото (D-67): `detectVision(photo, 'feed')` подставляет название, если поле не трогали, и преднастраивает группу в пикере.
- Публикация `createItem` → событие AppMetrica `item_uploaded` → полноэкранная благодарность `ItemSentHost` → праймер пушей (`askPushPrimer('first_item','giver')`) → `MyItems`. В режиме `WardrobeGive` — тост «на проверке», `replace` на следующую вещь стопки, праймер только после последней.
- Ошибки: `profile_name_required` → запрос имени; `wardrobe_item_from_shop` → диалог «Это товар магазина» (D-0.47); `trans_border_consent_required`; `geo_consent_required` (пин сбрасывается и показывается диалог; повторная публикация — уже без точки, сама форма не переотправляет).
- Режим `EditItem`: без рамки «что можно отдавать», без автоопределения, без точки передачи, без благодарности; состояние видно, но не редактируется; фото правятся позициями (`keep_photo_idx` + новые), `resubmitItem`; уход с несохранённым перехватывает `beforeRemove` → диалог из трёх исходов.

**«Моя одежда» (`MyItemsScreen`, mobile/src/screens/items/MyItemsScreen.tsx).** Список `MyItemCard` в сегментах «В работе» / «История» с группами. Меню «•••» (`AnchoredMenu`): «Редактировать» (не для `PENDING`) → `EditItem`; «Снизить баллы» (только `ACTIVE` и цена > 1, D-150) → `LowerPriceSheet` → `PATCH /items/{id}/price`; «Убрать вещь» (danger, через `confirmDialog`). На карточке — переотправка с новыми фото, уточнение текстом (B-53), смена категории при несовпадении группы через пикер, открытый на подсказанной группе (D-44), переход к сделкам.

**Сделка и чат (`DealChatScreen`, mobile/src/screens/deal/DealChatScreen.tsx).** API: `getChat`, `sendChat`, `sendChatPhoto` (оптимистичный пузырь с отрицательным id, D-80), `markChatRead`, `getDealPartner`, `giverConfirm`, `receiverConfirm`, `cancelDeal`, `disputeDeal`, `postDispute`, `reportUser`. Шторки: `ConditionConfirmSheet` («Вещь как на фото?», D-54), `PostDisputeSheet` (D-59), два `ConfirmSheet` (отмена, спор), `PartnerSheet`, `ChatPhotoSourceSheet` / `ChatPhotoActionsSheet` / `ChatPhotoViewer`, `ReportUserSheet`. Пока экран в фокусе, `useChatBridge.setActiveDeal(dealId)` глушит тост и счётчик непрочитанного по этой сделке (D-110).

**Профиль (`ProfileScreen`, mobile/src/screens/profile/ProfileScreen.tsx).** Зона «Видят участники сделки» (аватар через `AvatarPickerSheet` → `AvatarCropper`, имя через `EditFieldSheet`, рейтинг); зона «Только ты» — «Баллы активности» (доступно, резерв `held`, «занято заявками» `committed`, D-97), «Есть промокод?» → `PromoCodeSheet`; группа контента — «Моя одежда» → `MyItems`, «Фигура для примерки» (`ModelPickerScreen` / `ModelPhotoSheet`, только при `WARDROBE_ENABLED`); «Настройки» — «Город» (`GeoPicker`), «Показывать профиль» (инверсия `public_hidden`), «Уведомления в Telegram» (`TgConnectSheet`, бейдж «+2 примерки»), «Заблокированные», «Написать нам» (точка непрочитанного ответа); `ReferralCard` (D-132); «Выйти» (с подтверждением); «Удалить аккаунт» (`ConfirmSheet` → `deleteAccount`, 409 — есть активные сделки). Блок «Как это работает» снят 28.09.

### 14.5. Ключевые компоненты ленты и карточки

**`SwipeDeck` — колода Даром** (mobile/src/components/feed/SwipeDeck.tsx).
- Стопка из двух карточек (верхняя активна, следующая статично позади; ключ `item.id` → без ремаунта при продвижении). Драг на UI-потоке (reanimated + gesture-handler), тап по фото и пан разведены `Gesture.Race`; тап по левой/правой половине листает кадры.
- Порог коммита — `|translationX| > width × 0.25` или `|velocityX| > 800`; пружина `damping 18 / stiffness 170`, вылет `FLING_MS = 230`; при выбросе `dragProgress` доводится до `HANDOFF = 1.25`, чтобы задняя карточка доезжала до позы верхней без рывка.
- Штампы во время драга: «ХОЧУ» (вправо) и «МИМО» (влево). Детент-хаптик `tick` на пересечении порога; на релизе вправо — `haptics.commit`, влево — `haptics.tick`.
- Кнопки под карточкой: ✕ («Пропустить») и ♥ («Беру») — только при `FEED_CARD_POLAROID = false` (текущее значение). Кнопки «Вернуть» (undo) нет с 2026-08-14 (по центру теперь диск «Отдать»); механика возврата карточки (`returning`) в коде сохранена, но видимой поверхности у неё нет.
- Демонстрация жеста (карточка сама ездит до штампов) — только в полароиде (`FEED_CARD_POLAROID`), с `DEMO_DELAY_MS = 1700`, повтор каждые 7000 мс, гасится навсегда после первого лайка и дизлайка (`lib/swipeDemo.ts`).
- Префетч фото: все кадры текущей и следующей карточки + первый кадр ещё `PREFETCH_CARDS = 3` карточек; догрузка страницы при остатке 3 карточек (`deckNeedsMore`, mobile/src/lib/deckTail.ts).
- Хвост колоды (`tail`): скелетон, пока страница в пути; «Повторить» при упавшей догрузке; конец — «Ты пересмотрела всё» + «Отдать вещь» (`onGive` → таб `Give`, #23) и событие `client:deck_exhausted` (один раз на опустошение).
- Сигналы внимания верхней карточки (время видимости с паузами, листание фото, зум, открытие/закрытие второго экрана) уходят вместе с решением в `onSwipe` (§19).
- Слот корешка «Хочу забрать» (`claimStub`) и нудж Telegram-бота `TgNudgeCard` (карточка в слоте колоды каждый 10-й свайп, пока бот не подключён или уведомления в нём не включены; оба направления её просто убирают).

**`SwipeCard` — карточка** (mobile/src/components/feed/SwipeCard.tsx). Одна карточка на все ленты (D-0.20): вещь Даром (`kind` не указан или `'item'`) или товар (`kind="product"`). Фото с `PinchZoom`; одноразовые подсказки на холодный старт — шевроны листания (первая многокадровая карточка) и пульс пилюли «Подробнее» (через 900 мс). «Одежда» поверх фото — `CardChrome` (классика) или `CardChromePolaroid` (только вещь и только при `FEED_CARD_POLAROID`).

**`CardChrome`** (mobile/src/components/feed/CardChrome.tsx): чёрточки кадров (`PhotoDashes`); пилюля — баллы у вещи (`pointsLabel`) или цена у товара (`priceLabel`, графит); бейдж «Примерить» (`TryOnBadge`, по `group_key` через `canTryOnGroup` — и у вещи, и у товара; тап-зона примерки есть только в колоде Даром, в `ShopSwipeDeck` и на `ShopProduct` примерки нет); у вещи — чип владелицы с аватаром 28 (тап → профиль), чипы размера / состояния / «рядом» (`distance_bucket === 'neighbor'`), нейро-дефекты; у товара — строка бренда над названием (тап → `ShopStore`, D-0.45), размеров на карточке нет (владелец 22.09), единственный возможный чип — «уже в гардеробе» (D-0.47); ручка «Подробнее» высотой 32 (`HANDLE_H`). Подпись всегда белая по тёмной теме (с 21.09). Что лежит под подписью, решает `cardBand()`: без `SHOP_FEED` — виньетка `card-vignette.png` (нижние 290 pt); с `SHOP_FEED` (сейчас) — «стекло», которое дальше гейтят флаги `lib/glassBand.ts`: `CARD_TEXT_GLASS = false` (полосы `GlassBand` нет с 28.09, подпись стоит прямо на фото), `CARD_TEXT_BLUR = true` (под блоком «бренд + название» и под «Подробнее» — подложка `BlurBackdrop`: тот же кадр через `expo-image` с блюром 20 pt, без тонировки), `CARD_PRODUCT_CONTAIN = true` (квадратный кадр товара — аспект ≥ 0,9 — вписывается целиком `contain`, остальные кадры `cover`); под `SHOP_FEED` кроп фото — от верхнего края (mobile/src/lib/glassBand.ts, mobile/src/components/feed/CardChrome.tsx, mobile/src/components/feed/BlurBackdrop.tsx).

**`CardInfoPage` — второй экран карточки вещи** (функция внутри mobile/src/components/feed/SwipeCard.tsx; механика владельца 2026-09-11). Тап по инфо-полосе/«Подробнее» сдвигает содержимое карточки влево (320 мс), справа въезжает вся информация без фото: пилюля «‹ Фото» (назад) и пилюля баллов, полное название, ряд владелицы (аватар 40, «Профиль отдающего», тап → `PublicProfile`), чипы категории / размера / состояния, `ItemDefects`, мини-карта зоны самовывоза `PickupZoneMap` высотой 198 (только при `MAPS_ENABLED` и `has_precise_location`; радиус по умолчанию 400 м; сама глухая, тап открывает большую карту), описание. Полная вещь (`getItem`) догружается один раз при первом показе. Свайп колоды работает и на втором экране. **У товара второго экрана нет** — его информация на `ShopProduct`.

**`ShopSwipeDeck` / `ShopSwipeCard` — колода Shop** (mobile/src/components/shop/ShopSwipeDeck.tsx, ShopSwipeCard.tsx). Отдельная дека с той же механикой (пружина, порог `width × 0.25`, `FLING_MS = 230`, стопка из двух, общий `dragProgress`), но без корешка, нуджа бота, второго экрана, примерки и чипа хозяйки. Вправо — сохранить, влево — скрыть. Тапы: строка бренда → `ShopStore`; инфо-полоса → `ShopProduct`; фото — листание кадров (при одном кадре — тоже `ShopProduct`). Шаг вперёд по фото при числе кадров больше `SHOP_PREFETCH_FRAMES` зовёт `prepareProductPhotos(product.id)` (сервер готовит остальные кадры). Скринридер-действия: «Сохранить», «Мимо», «Подробнее», «Магазин». `ShopSwipeCard` — тонкая обёртка `SwipeCard kind="product"`.

**`ClaimStub` — корешок «Хочу забрать»** (mobile/src/components/feed/ClaimStub.tsx, логика mobile/src/lib/claimStub.ts; D-133, docs/architecture/claim-prompt-spec.md). После правого свайпа карточка оставляет «бумажный талон» с её фото; показ откладывается до `max(ack сервера, полёт 230 мс + 120 мс)`, ack позже 4 с — показа нет.
- Фазы: `offer` → `sending` → `sent` / `already_sent` → (`cancelling` → `cancelled` / `accepted`); ошибки `taken`, `owner_gone`, `insufficient`, `name_required`, `error`.
- Время жизни: предложение 6000 мс (первая заявка в жизни — 8000 мс), «Заявка отправлена» 3000 мс, «отменена» 2500 мс, «уже забрали» 3000 мс, ошибка 8000 мс, со скринридером любое — 15000 мс; `sending`/`cancelling`/`name_required` сами не гаснут.
- Свободные баллы = `available − committed` (D-97), клэмп в 0; при нехватке — строка нехватки.
- Компактного вида нет; после 3 явных отказов за сессию (`CLAIM_SUPPRESS_AFTER = 3`: крестик / «Оставить» / таймаут) корешок не появляется до холодного старта.
- Крестик после отправки только прячет корешок, заявку не отзывает. «Отменить» = `withdrawDeal` + повторный `swipeRight`. Телеметрия — событие `client:claim_stub`.

**Примерка вещи — `TryOnSheet`** (mobile/src/components/feed/TryOnSheet.tsx; D-46). Шторка поверх колоды без шага согласия (едет на трансграничном согласии; 403 — тост). Фото тела из галереи → `runTryOn(item.id, body)` → результат с `PinchZoom` и `remaining_today`; результат кэшируется в памяти модуля на 50 мин (`LAST_TRYON_TTL_MS`). 402 `tryon_no_credits` → «ноль-экран»: на Android — пакеты из серверного каталога и оплата во внешнем браузере, на iOS — без цен и покупки, только `nudgeBot` (§14.11). Кредиты — стор `useCredits`. Детали — §9.

**Пикеры.** `GeoPicker` — шторка ручного выбора города (D-17), императивно через ref (mobile/src/components/feed/GeoPicker.tsx). `CategoryPicker` — полноэкранный `Modal` (не шторка), двухшаговый: 10 тип-групп крупной типографикой → атомарные категории группы (~40), поиск даёт плоский кросс-групповой результат, выбор закрывает (D-44) (mobile/src/components/category/CategoryPicker.tsx). `KidsLayerSheet` — выбор ленты (§14.4). `FeedFilterSheet` / `ShopFilterSheet` — фильтры (§14.4).

**Имя ленты.** `LayerWordmark` — «SWAP» + второе слово в цвете ленты: «Shop» графитовым ярлыком, «Kids» — `KidsWordmark`, «Даром» в `accentDeep` (D-0.27) (mobile/src/components/feed/LayerWordmark.tsx); `KidsBackdrop` / `KidsWordmark` — идентичность Kids (mobile/src/components/kids/KidsIdentity.tsx).

### 14.6. Избранное, «Свопы», сделки

**Действующая раскладка — `FavoritesTray`** (`FAVORITES_TRAY = true`, mobile/src/lib/favoritesLayout.ts; экран mobile/src/screens/favorites/FavoritesTray.tsx, D-147). Один скролл без сегментов и без горизонтального свайпа:
1. **Лоток «Свопы»** (`SwapsTray`, mobile/src/components/favorites/SwapsTray.tsx) — утопленная панель, не белая карточка. Подпись перечисляет состояние сделок (в работе, ответить, подтвердить, новые сообщения, спор); пилюля у заголовка считает только ходы за тобой (`9+` при > 9). Если такой ход есть — лоток раскрыт: строка самого срочного хода и «и ещё N ›». Рисуется и при нуле сделок («Пока пусто»). Тап по шапке и по «и ещё N ›» → стек-экран `Swaps`.
2. **Сохранённые** — вещи Даром и (под `SHOP_FEED`) товары одним списком по времени сохранения (`getFavoriteEntries`). Каждая строка — `FavoriteFeedCard` (карточка ленты 4:3, виньетка 150 pt, без стекла): у вещи ручка «Хочу забрать» прямо в полосе (только для `state === 'available'`), у товара — «Смотреть» → `ShopProduct { saved: true, from: 'favorites' }`, чип «Дешевле на N ₽» при снижении цены (D-0.25). Мусорка — на каждой карточке (вещь — `DELETE /favorites/{itemId}`, товар — `DELETE /shop/products/{id}/favorite`). Тап по вещи → `FavoriteDetailSheet` (галерея, факты, примерка по `canTryOnGroup` через `runTryOn` — результат встаёт первым слайдом, строка «В гардероб», «Хочу забрать» / «Убрать», зона самовывоза `PickupZoneMap`) (mobile/src/components/favorites/FavoriteDetailSheet.tsx). После «Хочу забрать» на месте карточки встаёт корешок (`SavedRow`); уходящая строка рисуется «призраком» (`GhostRow`) поверх списка (mobile/src/components/favorites/SavedRow.tsx).
3. **Штампы недоступных вещей** — карточка затемняется, по диагонали штамп в грамматике «ХОЧУ»/«МИМО» колоды (Unbounded 26, наклон −11°): `pending`/`reserved` → «ЗАНЯТО», `paused` → «ОБНОВЛЯЕТСЯ», `gone` → «ОТДАНО», `mine` → «ТЫ ПРОСИШЬ»; распроданный товар → «РАСПРОДАНО» (ручка гаснет, мусорка остаётся) (mobile/src/components/favorites/FavoriteFeedCard.tsx).
4. **Полка «Мимо»** (`MissedShelf`) — горизонтальный ряд снимков пропущенных вещей в 72-часовом окне (D-08, `getMissed`); плитка 88 pt, фото гаснет к концу окна до 60 %; тап → `reclaimMissed` (вещь возвращается в ленту) (mobile/src/components/favorites/MissedShelf.tsx).
- Шторки экрана: `FavoriteDetailSheet`, `DealItemSheet`, `AcceptCard`. На фокусе — перечитывание трёх источников и `useShop.markSeen()` (гасит бейдж непросмотренных товаров, `POST /favorites/seen`; без `SHOP_FEED` no-op). Переход «в Сделки» извне (тост, пуш, «Моя одежда», церемония) ставит `useDeals.favTab = 'deals'`; экран сбрасывает флажок и ведёт на `Swaps` (сегмента нет) (mobile/src/screens/favorites/FavoritesTray.tsx).
- **`SHOP_PREVIEW = false`** — вымышленное превью слоя Shop в избранном («Корзина» вместо лотка, `SwapsQuietLine`, `ShopCard`, `ShopLayerSheet`, фикстуры) выключено (mobile/src/lib/favoritesLayout.ts, mobile/src/components/favorites/ShopPreview.tsx).

**Прежняя раскладка** `FavoritesScreenClassic` (сегменты «Сохранённые / Сделки / Мимо», свайп B-48, `FavoriteCard`, `MissedRow`) в коде сохранена целиком, но при текущем флаге не рендерится (mobile/src/screens/favorites/FavoritesScreenClassic.tsx).

**Экран `Swaps`** (mobile/src/screens/favorites/SwapsScreen.tsx): `getMyDeals('all')`, группы «Отдаю / Забираю / SWAP Kids / Завершённые» (`lib/dealGroups.ts`), строки `DealRow` (громкий чип «ход за тобой», B-44; счётчик непрочитанного), тап по фото строки → `DealItemSheet` (вещь + переход в профиль другого участника), тап по строке `REQUESTED` у отдающей → `AcceptCard`, иначе → `DealChat`. Сверка непрочитанного с сервером — `useDeals.reconcileUnread`.

**Сделочные компоненты** (mobile/src/components/deals/):
- `AcceptCard` — accept-гейт отдающей (D-18/D-39), открывается императивно из жеста: trust-профиль заявителя, «Принять» (`acceptDeal` — ставит HOLD и резерв) / «Отклонить» (`declineDeal`); закрытие = отложить (заявка остаётся строкой).
- `DealActionBar` — липкая полоса по (status, role): «Я отдала» у отдающей в AGREED; у получателя в AGREED ведущей строки и кнопки нет вовсе — только ссылки (единственное состояние без действия, owner 2026-08-21); «Я забрала» у получателя в GIVER_CONFIRMED (открывает `ConditionConfirmSheet`), у отдающей в GIVER_CONFIRMED — текст про автозачёт баллов через 72 часа и только «Есть проблема»; «Отменить сделку» (destructive) и «Есть проблема» — низковесные ссылки под разделителем.
- `ChatBubble` — системные сообщения чипом по центру (D-25), свои справа (роза), чужие слева; фото (D-80) плиткой, первое входящее фото в сделке свёрнуто в blurhash и не качается до тапа. `ChatPhotoViewer`, `ChatPhotoSourceSheet`, `ChatPhotoActionsSheet` — просмотр и отправка фото.
- `PartnerSheet` — публичный профиль контрагента (D-40): аватар, имя, надёжность; новичок (< 3 сделок) подаётся тепло, без низкой цифры.
- `ConditionConfirmSheet` («Вещь как на фото?», D-54), `PostDisputeSheet` (D-59), `DealItemSheet`, `DealRow`.

**Окна: три языка, не взаимозаменяемые** (mobile/src/components/ui/, mobile/src/store/dialog.ts, menu.ts, toast.ts):
- `AppDialog` — единственный вопрос приложения (замена `Alert.alert`), шторка gorhom; порядок кнопок внутри (опасное → утвердительное → выход); закрытие мимо кнопок = отмена. Вызов — `confirmDialog` / `showDialog` / `notifyDialog`.
- `AnchoredMenu` (D-114) — выбор действия у нажатой кнопки «•••»: RN `<Modal>` у кнопки по `measureInWindow`, у нижнего края разворачивается вверх; деструктив — токен `danger`, не роза. Вызов — `anchoredMenu({ anchor, actions })`.
- `AppToast` — однослотовое сообщение без вопроса (`variant`: `default` / `action` с `onPress` / `undo`, для которого `UNDO_TOAST_MS = 5000`; опциональный `durationMs`) (mobile/src/store/toast.ts).
- `ConfirmSheet` — шторка подтверждения внутри экранов (отмена/спор в чате, удаление аккаунта).

### 14.7. Полноэкранные хосты, плашки, OTA-перезагрузка

**Хосты-сиблинги навигатора** (список и порядок — §14.1). Все, кроме `PushPrimerHost` (шторка gorhom `PushPrePrompt`), рисуют нативный `<Modal>` поверх табов и шторок; навигация из них — через `navigationRef`:
- `SignatureMomentHost` — церемонии двух пиков воронки Даром: `chosen` («Тебя выбрали», получателю по WS `deal:accepted`, прогон ≈3600 мс) и `itemHome` («Вещь дома, +N», отдающей по WS `deal:completed`, ≈6400 мс). Lottie + одометр `+N`, кредит берётся из WS-кадра, а не из дельты баланса. Единственное место `haptics.moment()`. Повторный `itemHome` в окне 3 мин (`ITEMHOME_FULLSCREEN_WINDOW_MS`) понижается до тоста; очередь до 3 (`MAX_QUEUE`). CTA → `DealChat` / «Избранное» / таб `Give` (mobile/src/components/moment/SignatureMomentHost.tsx, mobile/src/store/signatureMoment.ts).
- `EventAnnouncementHost` — первый показ анонса офлайн-свопа (D-49), `haptics.arrive()`, при показе `POST /events/{id}/seen`; ставится в очередь только из `EventBanner` на монтировании ленты / возврате в форграунд, не из WS (mobile/src/components/events/EventAnnouncementHost.tsx, EventBanner.tsx).
- `ItemSentHost` — «Спасибо, что отдаёшь» после публикации вещи: зелёный `giveDeep`, хаптика `commit` (не `moment`) (mobile/src/components/moment/ItemSentHost.tsx).
- `DailyLookHost` — образ дня на фигуре (D-120), раз в сутки по серверному полю `reveal`; после 3 молчаливых закрытий подряд замолкает на 7 дней (`swap.dailyLook.fatigue`) (mobile/src/components/wardrobe/DailyLookHost.tsx, mobile/src/store/dailyReveal.ts).
- `DailyLookPromoHost` — анонс образа дня тем, у кого гардероба нет (D-125), один раз за жизнь аккаунта (mobile/src/store/dailyLookPromo.ts).
- `TransBorderConsentHost` — по ответу с кодом `trans_border_consent_required` поднимает одну эту галку модалкой поверх живого экрана (форма отдачи не теряется) (mobile/src/components/consent/TransBorderConsentHost.tsx).
- `PushPrimerHost` — праймер уведомлений (D-129): триггеры — первая опубликованная вещь (роль «отдаю»), первая заявка (роль «беру»; из корешка ленты или из «Избранного») и «второй шанс» — тост-действие «Включить уведомления по сделкам?» на экране `Swaps` при живой сделке, шторка только по тапу; плюс показ по просьбе — тап по `PushBanner` (мимо лимитов); не больше 2 показов за жизнь аккаунта на устройстве с интервалом 30 дней, терминальны только `granted` и `denied_os`; ключ `push_primer_v2` (прежний `push_primer_shown` стирается). Внутри — шторка `PushPrePrompt` (mobile/src/components/push/PushPrimerHost.tsx, mobile/src/store/push.ts).
- `ReferralConfirmHost` — «N зовёт тебя в SWAP» (без имени — «Тебя пригласили в SWAP») после первой верификации (D-132): отправка только по двум явным нажатиям, молчание — не согласие, про баллы ни слова (mobile/src/components/referral/ReferralConfirmHost.tsx).
- **Реестр занятости** `fullScreenBusy()` (mobile/src/store/fullScreen.ts): место занято, если на экране или в очереди церемония, благодарность, анонс события (включая запрос в полёте `overlayPending`), шторка приглашения, OTA-оверлей, образ дня (включая `checking`). Спрашивают его перед показом трое: `PushPrimerHost`, `dailyLookPromo`, `ReferralConfirmHost`. Второй ярус — «можно ли убить рантайм» (`holdReload`): метки `tryon`, `chat-draft`, `item-form`, `ota:overlay` плюс счётчик летящих аплоадов `uploadsInFlight` (mobile/src/api/inflight.ts).

**Плашки над лентой** (Даром и Shop, порядок фиксирован): `UpdateBanner` → `PushBanner` → `EventBanner`.
- `UpdateBanner` — «Вышла новая версия»: обе платформы, `GET /app/version?platform=…`, сравнение с `Updates.runtimeVersion` (`isNewer`); кнопка ведёт в магазин по ссылке из ответа, пустая ссылка — зашитые карточки (Android — сперва `market://details?id=ru.swap.app`, затем веб; iOS — `apps.apple.com/app/id6793574252`). Закрыть нельзя; серверный выключатель — пустой `APP_UPDATE_<PLATFORM>_VERSION` (mobile/src/components/ui/UpdateBanner.tsx, mobile/src/lib/appUpdate.ts).
- `PushBanner` — «Включи уведомления» / «Уведомления выключены»: условие одно — нет разрешения ОС (согласие с 31.08 не учитывается, D-129); тап — шторка праймера, а если ОС больше не спросит — системные настройки; разрешение перечитывается на монтировании, каждом форграунде и закрытии праймера; пассивна, без крестика (mobile/src/components/push/PushBanner.tsx, mobile/src/lib/pushBanner.ts).
- `EventBanner` — слим-строка анонса `active[0]`, тап → `EventDetail`; сама синхронизирует `/events/active` (mobile/src/components/events/EventBanner.tsx).

**`OfflineChip`** — фоновый статус «Нет связи»: чип по контенту, не тапается, приглушённый цвет, без хаптики; состояние выводится из исходов наших же запросов (`store/connectivity.ts`: `reportTransport`, пробник на возврате в форграунд, «связь вернулась» держится 1600 мс) (mobile/src/components/ui/OfflineChip.tsx).

**`OtaReloadHost` — автоприменение скачанного OTA** (mobile/src/components/update/OtaReloadHost.tsx, правила mobile/src/lib/otaReload.ts). `checkAutomatically: ON_LOAD` качает бандл на холодном старте, а применяет только на следующем; хост переигрывает старт сам при возврате из фона:
- применяет, если обновление скачано (`Updates.useUpdates().isUpdatePending`), приложение на переднем плане, человек отсутствовал ≥ 60 с (`OTA_MIN_AWAY_MS`), с прошлой перезагрузки прошло ≥ 6 ч (`OTA_MIN_INTERVAL_MS`, отметка `ota:last_reload_at` в AsyncStorage), нет занятости второго яруса и не сфокусировано текстовое поле; одна попытка за запуск;
- на возврате из фона (≥ 60 с) не чаще раза в 30 мин (`OTA_CHECK_INTERVAL_MS`) сам спрашивает сервер про обновление, если ничего не ждёт применения;
- оверлей — копия нативного сплэша (та же марка `splash-icon.png`, ширина 160) + одна строка «Секунду, обновляем»; держится 520 мс (700 мс при reduce-motion), затем `reloadAsync`; сторож 3000 мс гасит оверлей молча, если перезагрузка не случилась; фон — `color.splashBg`, для линий ≤ 0.1.1 — `splashBgLegacy`. Ни спиннера, ни хаптики.

**Прочее.** `ErrorBoundary` — корневой фолбэк с «Перезапустить»; после 3 крашей за 60 с (`CRASH_LOOP_LIMIT`, `CRASH_LOOP_WINDOW_MS`) простой повтор больше не предлагается (mobile/src/components/ui/ErrorBoundary.tsx, mobile/src/lib/crashLoop.ts). `AutumnLeavesOverlay` — сезонный листопад только 1 сентября, касаний не ловит (mobile/src/components/delight/AutumnLeaves.tsx).

### 14.8. Состояние (zustand, mobile/src/store/)

27 экспортируемых сторов `create(...)`; часть держит данные, часть — bump-сигналы для перезагрузки локального state экранов. Плюс три модуля без экспортируемого стора: реестр занятости `fullScreen.ts` (§14.7; внутри — приватный стор меток перезагрузки `useReloadHolds`) и мостики `feedModeSync.ts` / `onboardingSync.ts`, которые ставятся из App.tsx только под `SHOP_FEED` (стор не может импортировать `api/*`: их читают jest-тесты без RN).

| Стор | Файл | Что держит | Хранение |
|------|------|-----------|----------|
| `useAuth` | auth.ts | `accessToken`, `refreshToken` (зеркало), `isNewUser`, `signedIn`, `hydrated`, `consentRequired`; `setSession`/`signOut`; единственный путь к `/auth/refresh` — одиночный полёт `refreshOnce`; `ensureFreshAccess` (опережающий рефреш на форграунде, перед WS и перед запросом); смерть сессии — только 401/403 на рефреше; dev-автологин `EXPO_PUBLIC_DEV_TOKEN` и `EXPO_PUBLIC_DEV_SPLASH_MS` (только `__DEV__`) | refresh-токен в `expo-secure-store` `swap.refresh_token`, `WHEN_UNLOCKED_THIS_DEVICE_ONLY` |
| `useProfile` | profile.ts | `userId`, `name`, `avatarUrl`, `bio`, `rating`, `dealsDone`, `city`, `district`, `tryonConsent`, `telegramConsent`, `publicHidden`, разовые подсказки (`favoriteHintSeen`, `requestHintSeen`, `hintShopSwitcherSeen`, `hintFreeDiscSeen`, `dailyLookPromoDue`), `wornFilterSupported`, `serverFeedPosition`, онбординг v2 (`onboardingRequired`, `onboardingExisting`, `onboardingNeedsCity`, `onboardingFacts`), `loaded`; `applyUser` синхронит `consentRequired`; защёлки подсказок по `userId` | память |
| `usePoints` | points.ts | `available` (`null` = не загружено), `held` (холд живых сделок), `committed` (занято живыми заявками, D-97), `failed` | память |
| `useCredits` | credits.ts | балансы примерок `tryon` и `look` (`null` ≠ 0), `refresh` через `/billing/balance`, `spend`, `set` | память |
| `useDeals` | deals.ts | очередь входящих заявок `pending` (бейдж/лоток), `onRequested`/`reconcile`/`dismiss`; `favTab` (`'saved' \| 'deals' \| 'missed'`); `listRefreshAt`/`bumpList`; непрочитанное `unread` по сделкам (`reconcileUnread`/`bumpUnread`/`clearUnread`, D-110) | память |
| `useChatBridge` | chat.ts | мост WS → чат: `message`/`status`/`reminder` с `seq`; `activeDealId` (чат в фокусе) | память |
| `useFeedMode` | feedMode.ts | `feedPosition` (`main`/`kids`/`free`) и производное `kids`; `setFeedPosition`, `setKids`; `applyServerFeedPosition` | AsyncStorage `swap.feedMode.position` + legacy `swap.feedMode.kids`; сервер через мостик |
| `useShopAvailability` | shopAvailability.ts | `serverOff` — сервер ответил на `/shop/*` 404 `not_found`; `useShopLive()`; пробник на форграунде, пока `serverOff` | память |
| `useShop` | shop.ts | `unseenCount` (бейдж на сердце, D-0.21), `pendingReturn` + `outSeq` (ушла на сайт магазина → плашка «осталось в сохранённых»), `lastWardrobe` + `wardrobeSeq` (D-0.47); всё no-op без `SHOP_FEED` | память |
| `useFeedSignal` | feed.ts | bump `refreshAt` — внешняя мутация просит ленту Даром сброситься | память |
| `useFavoritesSignal` | favorites.ts | bump `refreshAt`; `hintPulse` — пульс сердца на табе (D-89) | память (сессия) |
| `useKidsSizes` | kidsSizes.ts | последний выбор роста/размера обуви в детской ленте Даром (M7) | AsyncStorage |
| `useOnboarding` | onboarding.ts | `seen`, `hydrated`, `v2DoneUserId`, `v2Confirmed`; `markSeen`/`reset`/`completeV2`/`retryPendingV2`/`confirmV2` | AsyncStorage `swap.onboarding.seen`, `swap.onboarding.v2.doneFor`, `swap.onboarding.v2.confirmed` |
| `useConsent` | consent.ts | `flags` (`phone_pd`, `geo_pd`, `trans_border`, `age18`, `tos`), живая `version` юрдоков; `reset` на выходе | память |
| `useEvents` | events.ts | `active` (баннер), `current`/`queue` оверлея, `overlayPending`; `refresh`/`dismissOverlay`/`removeEvent`; seen — серверный | память |
| `useSignatureMoment` | signatureMoment.ts | `current`/`queue` церемоний, дедуп, кап `itemHome` 3 мин, очередь до 3 | память |
| `useItemSent` | itemSent.ts | карточка благодарности за отданную вещь | память |
| `useDailyReveal` | dailyReveal.ts | карточка образа дня `card`, `checking`; усталость показа | AsyncStorage `swap.dailyLook.fatigue` |
| `useDailyLookPromo` | dailyLookPromo.ts | `visible`, `presented`; `check`/`shown`/`dismiss` | сервер (`markDailyLookPromoSeen`) |
| `usePushPrimer` | push.ts | `record` (история показов), `pending`; `consider`/`demand`/`markShown`/`markOutcome` | `expo-secure-store`, ключ `push_primer_v2` |
| `useReferralPrompt` | referralPrompt.ts | `invite: { name } \| null` для `ReferralConfirmHost` | память |
| `useTelegram` | telegram.ts | `linked` (`null` = неизвестно), `notify` | память |
| `useFeedbackUnread` | feedback.ts | `unread` ответа команды (D-72), `signal`; `onReplied` по WS | память |
| `useConnectivity` | connectivity.ts | `offline`, `recovered` | память |
| `useToast` | toast.ts | однослотовый тост `message`/`variant`/`onPress`/`durationMs` | память |
| `useDialog` | dialog.ts | запрос `AppDialog` (`showDialog`/`confirmDialog`/`notifyDialog`) | память |
| `useMenu` | menu.ts | запрос `AnchoredMenu` (`anchoredMenu`) | память |

`signOut` очищает согласия (`useConsent.reset()`) и очередь ретраев свайпов (`swipeQueue.clear()`), флаг онбординга не трогает (mobile/src/store/auth.ts).

### 14.9. Сеть: API-клиент, WebSocket, очередь ретраев свайпов

**API-клиент** (mobile/src/api/client.ts; ручки по доменам — mobile/src/api/*.ts, справочник — §17).
- База — `EXPO_PUBLIC_API_URL` (дефолт `http://localhost:8000`); в прод-профилях eas.json — `https://api.swapswap.ru`.
- `api<T>()` — JSON, таймаут 15 000 мс (`DEFAULT_TIMEOUT_MS`), `Authorization: Bearer <access>`; перед отправкой опережающий рефреш протухающего access (B-79). 401 на запросе, улетевшем со старым «поколением» токена (`tokenGeneration`), просто повторяется новым токеном; иначе 401 → общий одиночный рефреш из `useAuth`; дефинитивный отказ → `signOut`. 403 `account_deleted` → `signOut`. Любой ответ с кодом `trans_border_consent_required` → `TransBorderConsentHost`. Любой разобранный ответ (включая 5xx) считается «связь есть»; неразбираемое тело (captive portal) — транспортным сбоем.
- `apiWithHeaders` — то же с заголовками ответа (лента читает `X-Feed-Decision`, `X-Feed-Replace`); `apiForm` — multipart через XHR, таймаут 120 000 мс, счётчик летящих аплоадов `uploadsInFlight` (блокирует OTA-перезагрузку); `postNoAuth` — для `/auth/refresh` и `/analytics/public-batch`, без JWT и рефреш-ретрая.
- Транспортные сбои — `ApiClientError` со `status 0` и кодом `timeout` / `network_error`; каждый исход кормит `store/connectivity` (`reportTransport`).
- Формат ошибки бэка `{ error, message, status_code, details? }` зеркалит `ApiClientError` (`code`, `message`, `status`, `details`).

**WebSocket** (mobile/src/ws/socket.ts). Один сокет на `${API_URL → ws}/ws`; JWT — в сабпротоколе `['bearer', token]`, не в URL (QS-M9). Токен читается в момент подключения (`current()`), перед каждой повторной попыткой — `ensureFresh()` через тот же одиночный рефреш, что у REST (своего `/auth/refresh` у сокета нет). Нет токена — сокет не открывается, ждёт бэкофф. Бэкофф `min(30 s, 3 s · 2^attempts)`, сброс на успешном `onopen`. Битые кадры игнорируются. Принцип: **REST — источник правды, сокет — подсказка**.

**Маршрутизация событий** (mobile/src/ws/useRealtime.ts, смонтирован в табах). При наличии токена `connectWs`, сразу `getIncomingRequests().then(reconcile)` (заявки, пришедшие офлайн). При размонтировании/смене токена — отписка и `disconnectWs`.

| Событие | Действие клиента |
|---------|------------------|
| `deal:requested` | `useDeals.onRequested` (очередь, лоток) + action-тост («Хотят забрать «…»» / «Есть новые заявки…») → `favTab='deals'` → «Избранное» (там → `Swaps`) + `haptics.arrive` + `bumpList` |
| `deal:accepted` | `useSignatureMoment.enqueue('chosen')` + `bumpList` |
| `deal:declined` | тост с названием вещи (или безличный) + `bumpList` |
| `deal:giver_confirmed` | `pushStatus(GIVER_CONFIRMED)` |
| `deal:completed` | `pushStatus(COMPLETED)` + `refreshPoints`; `role === 'giver'` → `enqueue('itemHome', credit)` (при капе — тост «Вещь дома! +N»), иначе тост «Сделка завершена.» |
| `deal:disputed` | `pushStatus(DISPUTED)` + тост |
| `deal:post_dispute_resolved` | `refreshPoints` + `bumpList` + тост по `role`/`outcome` (D-59) |
| `deal:cancelled` | `useDeals.dismiss` + `pushStatus(CANCELLED)` + `refreshPoints` |
| `deal:reminder` | `pushReminder(text)` (D-26) |
| `deal:message` | `pushMessage`; если чат этой сделки не в фокусе — `bumpUnread` + action-тост «Новое сообщение в сделке» без текста + `haptics.arrive` |
| `item:available` | `useFavoritesSignal.bump` + тост «Вещь снова доступна — успей забрать.» |
| `item:watched` | тост «Кто-то присматривается к твоей вещи 👀» + `haptics.arrive` |
| `billing:credited` | `useCredits.set(wallet, balance)` + тост «Зачислено N примерок/образов ✅» + `haptics.arrive` |
| `billing:refunded` | `useCredits.set(wallet, balance)`, без тоста |
| `feedback:replied` | `useFeedbackUnread.onReplied()` |
| `event:published` / `event:updated` | `useEvents.refresh(false)` (только баннер, без оверлея) |
| `event:cancelled` / `event:ended` | `useEvents.removeEvent(event_id)` |

Отдельные подписчики `onWsMessage`: `LookTryOnSheet` слушает `look:tryon_step` / `look:tryon_done` / `look:tryon_partial` / `look:tryon_failed` по своему `look_id`, пока примерка в полёте, со сторожем 5 мин (`RESULT_TIMEOUT_MS`); `TodayStrip` перечитывает образы дня на `look:tryon_done|partial|failed` (mobile/src/components/wardrobe/LookTryOnSheet.tsx, TodayStrip.tsx). **`item:moderated` в приложении по WS не обрабатывается** — вердикт модерации доезжает пушем и перечитыванием «Моей одежды» на фокусе.

**Фолбэк без сокета** — REST на фокусе и форграунде: `MyItems`, `FavoritesTray`, `Swaps` перечитывают данные в `useFocusEffect`; чат грузит первую страницу на открытии, а на фокусе только гасит непрочитанное (`markChatRead`); гардероб опрашивает сервер каждые 4000 мс, пока у вещи идёт вырезка фона (`POLL_MS`, WS-события для гардероба нет); конец колоды Даром переспрашивается каждые 90 с; баланс примерок — на входе в ленту и на возврате в приложение (mobile/src/screens/items/MyItemsScreen.tsx, mobile/src/screens/wardrobe/WardrobeScreen.tsx, mobile/src/lib/feedPaging.ts, mobile/src/store/credits.ts). Полноэкранные оверлеи из WS только встают в очередь; показ инициируют хосты в форграунде.

**Очередь ретраев решений по карточкам** (L9; `RetryQueue` в mobile/src/lib/retryQueue.ts, экземпляр `swipeQueue` в mobile/src/api/swipeQueue.ts). Через неё идут свайпы Даром (ключ `free:{itemId}`) и Shop:
- первая попытка сразу, её исход возвращается вызывающему (тосты, корешок); повторы тихие;
- повторяются только `status 0` (нет сети/таймаут), 408, 429 и 5xx; 404/409/422 — нет;
- повторы строго по одному и по порядку, бэкофф `[2 000, 5 000, 15 000, 30 000, 60 000]` мс; до 8 попыток (транспортные отказы попыток не тратят); решение живёт в очереди не дольше 24 ч (внутри 48-часового окна серверного дедупа `interaction_id`); потолок очереди 200, старые вытесняются;
- новое решение по той же карточке заменяет ждущее старое (`drop(key)`), ручные решения вне колоды снимают его так же;
- немедленный `flush` при возврате связи (`useConnectivity`: `offline → online`) и при выходе приложения на передний план; перед догрузкой страницы лента ждёт отправленные свайпы до 400 мс (`LOAD_MORE_SWIPE_WAIT_MS`);
- очередь в памяти: убитое приложение её теряет; `signOut` её очищает.

### 14.10. Нативные модули и guard-загрузчики

**Почему гарды.** Один OTA-бандл публикуется сразу на несколько нативных линий (0.1.4, 0.1.3, 0.1.1, 0.1.0 — §14.13), а нативные модули появлялись в разных сборках. Пакет, который дёргает нативную часть при импорте, в сборке без неё роняет приложение на старте. Правило: такой пакет импортируется **только в одном модуле-гарде, только через `require` в try/catch или после явной проверки реестра**; остальной код берёт экспорт гарда и проверяет его на `null`. Имя пакета в `require` — строковый литерал (по нему матчится `jest.mock`).

| Пакет | Гард | Как проверяется | С какой сборки нативка | Потребители |
|-------|------|-----------------|------------------------|-------------|
| `expo-notifications` | mobile/src/lib/pushNative.ts → `pushNative`, `pushNativeAvailable` | `require` в try/catch; без модуля — один `console.warn` на запуск | со сборки пушей 0.1.1 (D-129) | pushRuntime, pushTokenSync, registerForPush, pushChannels, pushPrimer, PushBanner, PushPrimerHost |
| `expo-camera` | mobile/src/lib/nativeCamera.ts → `nativeCamera`, `nativeCameraAvailable` | `require` в try/catch; без модуля — системная камера | 0.1.1 (в 0.1.0 нет) | `ItemCamera`, `AddWardrobeSheet` |
| `expo-blur` | mobile/src/lib/nativeBlur.ts → `nativeBlur`, `nativeBlurAvailable` | `requireOptionalNativeModule('ExpoBlur')`, затем `require` (импорт не бросает, падает только рендер `<BlurView>`) | 0.1.2 (T-17) | **потребителей в продуктовом коде нет** (grep: только тесты; тесты карточки и избранного прямо запрещают `expo-blur`) |
| `@appmetrica/react-native-analytics` 4.2.0 | mobile/src/lib/appMetrica.ts → `APPMETRICA_ENABLED` | `TurboModuleRegistry.get('AppMetrica')` + непустой `EXPO_PUBLIC_APPMETRICA_API_KEY`; `require` внутри `activate()` | 0.1.4 (D-165) | PhoneScreen, auth-стор, UploadItemScreen, экраны Shop |
| `react-native-yamap-plus` 6.9.1 | mobile/src/lib/maps.ts → `MAPS_ENABLED`, `initYandexMaps()` | непустой `EXPO_PUBLIC_YANDEX_MAPKIT_KEY` + `TurboModuleRegistry.get('RTNSearchModule')` | dev-client/EAS-сборки | `PickupLocationPicker` (форма отдачи), `PickupZoneMap` (второй экран карточки, `FavoriteDetailSheet`, `DealItemSheet`) — все подключаются ленивым `require` под `MAPS_ENABLED` |

**AppMetrica (D-165)** (mobile/src/lib/appMetrica.ts): активация только после согласия — нажатие «Получить код» на `PhoneScreen` (`grantAppMetricaConsent`) или холодный старт с сохранённой сессией (`onAppMetricaStoredSession`, первая активация у такого человека помечается как обновление, `firstActivationAsUpdate: true`); отметка `swap.appmetrica.consent` в AsyncStorage. Конфиг: `advIdentifiersTracking: true`, `locationTracking`, `crashReporting`, `nativeCrashReporting`, `revenueAutoTrackingEnabled`, `appOpenTrackingEnabled` — `false`; `setUserProfileID`, профили, revenue и ecommerce не вызываются. События — закрытый список без параметров: `registration_completed` (новый номер), `shop_opened`, `shop_out`, `item_uploaded`. В дев-`.env` ключа нет: дев-запуски не пишут в боевую статистику; выключатель без сборки — OTA без ключа.

**Yandex MapKit (B-55, D-43)** (mobile/src/lib/maps.ts): Lite-вариант SDK на обеих платформах (`android_useYandexMapKitLite`, `ios_useYandexMapKitLite` в app.json); barrel пакета при импорте зовёт `getEnforcing` и роняет приложение на старте, если нативной части нет (Expo Go), поэтому статический `import` пакета есть только в самих компонентах карт, которые грузятся лениво.

**Прочая нативная конфигурация** (mobile/app.json, mobile/plugins/, mobile/patches/, mobile/package.json):
- плагины: `expo-font`, `expo-secure-store`, `expo-image`, `expo-navigation-bar { hidden: true }`, `expo-location` (текст разрешения «когда используется»), `expo-image-picker` (фото, камера; микрофон выключен), `expo-camera` (без микрофона и сканера штрихкодов), `expo-build-properties` (Android `minSdkVersion 26`), `react-native-yamap-plus`, `expo-splash-screen` (иконка 160, фон `#f4ebef`), `expo-notifications` (иконка, цвет `#d7406b`, канал по умолчанию `deal`, `mode: production`);
- свои плагины: `withPushNativeGuards.js` (гасит Firebase auto-init до согласия, роняет Android-сборку без `google-services.json`), `withAppMetricaAndroidModules.js` (вырезает из AppMetrica модули id-sync, скриншотов, геолокации, покупок и рекламной выручки), `withDisableMainThreadChecker.js` (только локальные debug-сборки iOS по env `SWAP_DISABLE_MAIN_THREAD_CHECKER`); `withRustorePush.js` лежит в папке, но **не подключён** (подключать нельзя);
- патчи `patch-package` (postinstall): podspec AppMetrica (только AppMetricaCore + AppMetricaCrashes, без AdSupport), `react-native-yamap-plus` (`@ts-nocheck` во внутреннем хуке), `expo-modules-core` и `expo-modules-jsi` (Swift-правки iOS-сборки);
- Android: разрешения `ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION`, `POST_NOTIFICATIONS`; заблокированы `RECORD_AUDIO`, `SYSTEM_ALERT_WINDOW`; `predictiveBackGestureEnabled: false`; `googleServicesFile`. iOS: `ITSAppUsesNonExemptEncryption: false`. `expo.autolinking.buildFromSource: ["expo-camera"]` (в package.json).
- Каналы Android-уведомлений (необратимы после создания): `deal` «Сделки» (HIGH), `chat` «Сообщения» (HIGH), `items` «Моя одежда» (DEFAULT), `billing` «Примерка» (DEFAULT); канала `discovery` нет намеренно (mobile/src/lib/pushChannels.ts, mobile/src/lib/pushCopy.ts).

**Expo Go не подходит.** Нужен dev-client или EAS-сборка: без нативных MapKit, AppMetrica, камеры, пушей часть функций в Expo Go просто выключится гардами, а системная навбар-полоса Android и сплэш — настройки сборки (mobile/src/lib/maps.ts, mobile/App.tsx).

### 14.11. Платформенные развилки Android / iOS

| Что | Android | iOS | Источник |
|-----|---------|-----|----------|
| **Касса примерок (D-55)** | `lib/payments/index.ts`: `paymentsAvailable = true`, каталог `/billing/config`, `startPurchase` → `POST /billing/payments` (`channel: 'app'`, таймаут 30 000 мс) → `confirmation_url` во **внешнем браузере** (без webview) | `lib/payments/index.ios.ts` (Metro platform resolution): `paymentsAvailable = false`, каталога нет, `startPurchase` — пустышка; разрешено только читать остатки `/billing/balance` и `POST /billing/nudge` (бот пишет вне приложения). **Цен, URL оплаты и CTA к оплате в iOS-бандле нет** (Apple 3.1.1) | mobile/src/lib/payments/ |
| CI-замок кассы | всё про `/billing` и `confirmation_url` — только в `src/lib/payments/`; в `index.ios.ts` запрещены `confirmation_url`, `/billing/payments`, `/billing/config` | ← | .github/workflows/ci.yml (джоба mobile, шаг «iOS bundle purity») |
| AppMetrica | рекламный идентификатор Google (`analytics-identifiers`, AD_ID в манифесте) + install referrer | без AdSupport/IDFA, атрибуция через SKAdNetwork | mobile/src/lib/appMetrica.ts, mobile/plugins/withAppMetricaAndroidModules.js |
| Пуши | FCM (`pushPlatform` → `'fcm'`), каналы уведомлений создаются до получения токена | APNs напрямую с бэка (`'ios'`), Firebase на iOS нет | mobile/src/lib/registerForPush.ts, mobile/src/lib/pushChannels.ts, mobile/app.json `_otaNotes.pushPlugin` |
| Плашка обновления | сперва `market://details?id=ru.swap.app`, затем веб-карточка Play | `https://apps.apple.com/app/id6793574252` | mobile/src/lib/appUpdate.ts |
| Системная навигация | навбар ОС скрыт (`expo-navigation-bar`), edge-to-edge; клавиатура — `useAndroidKeyboardHeight` (чат сделки, форма обращения) | `KeyboardAvoidingView behavior="padding"` в чате и в диалоге «Свой шкаф» гардероба (`CreateCategoryDialog`) | mobile/app.json, mobile/src/lib/useAndroidKeyboardHeight.ts, DealChatScreen.tsx, FeedbackComposeScreen.tsx, components/wardrobe/CreateCategoryDialog.tsx |
| Прочее | `elevation: 0` на карточке колоды; `platform` в согласиях, телеметрии, client-logs, обращениях | ← | ConsentScreen.tsx, telemetry.ts, clientLog.ts, FeedbackComposeScreen.tsx |

Все остальные экраны и логика общие для обеих платформ.

### 14.12. Флаги мобильного клиента (текущие значения)

**Константы в исходнике** — меняются правкой и едут по OTA; «проигравшая» раскладка остаётся в коде целиком. Других булевых констант-флагов в `mobile/src` нет (grep по `const [A-Z_]+ = true|false`).

| Флаг | Значение | Файл | Что переключает |
|------|----------|------|-----------------|
| `SHOP_FEED_RELEASE` | **`true`** (поднят 2026-09-28, выкат Shop) | mobile/src/lib/shopFeed.ts | `SHOP_FEED = SHOP_FEED_RELEASE \|\| SHOP_FEED_DEV`: три позиции ленты с дефолтом `main`, `ShopFeedScreen`, роуты `ShopProduct`/`ShopStore`, онбординг v2, серверная позиция ленты, бар без диска на магазинных лентах, стекло/кроп карточки, бейдж непросмотренных. Откат — `false` в этой строке |
| `TAB_BAR_FLOATING` | **`false`** | mobile/src/lib/tabBar.ts | `true` — плавающая пилюля (`TabNavigatorFloating`), `false` — классический бар с диском (`TabNavigatorClassic`) |
| `FEED_CARD_POLAROID` | **`false`** | mobile/src/lib/feedCard.ts | `true` — карточка-«полароид» (`CardChromePolaroid`, без кругов ✕/♥, демо жеста); `false` — фото во всю карточку + круги ✕/♥ |
| `FAVORITES_TRAY` | **`true`** | mobile/src/lib/favoritesLayout.ts | `true` — `FavoritesTray` (лоток «Свопы» + карточки + полка «Мимо»), `false` — `FavoritesScreenClassic` (сегменты) |
| `SHOP_PREVIEW` | **`false`** | mobile/src/lib/favoritesLayout.ts | вымышленное превью слоя Shop в избранном (`ShopPreview`) |
| `CARD_TEXT_GLASS` | **`false`** | mobile/src/lib/glassBand.ts | полоса-стекло `GlassBand` под подписью карточки (при `SHOP_FEED`) |
| `CARD_TEXT_BLUR` | **`true`** | mobile/src/lib/glassBand.ts | блюр-подложка `BlurBackdrop` под названием и «Подробнее» |
| `CARD_PRODUCT_CONTAIN` | **`true`** | mobile/src/lib/glassBand.ts | квадратный кадр товара (аспект ≥ `SQUARE_PHOTO_MIN_ASPECT = 0.9`) — `contain` вместо `cover` |

**Переменные `EXPO_PUBLIC_*`** — впекаются в JS на сборке и на каждом `eas update` из окружения публикации (поэтому перед OTA `.env` подменяется прод-набором, releasing.md).

| Переменная | Где читается | Значение в профилях eas.json (`local`, `preview`, `production`, `production-ios`) | Примечание |
|------------|--------------|-----------------------------------------------------------------------------------|-----------|
| `EXPO_PUBLIC_API_URL` | api/client.ts, ws/socket.ts | `https://api.swapswap.ru` | дефолт в коде `http://localhost:8000` |
| `EXPO_PUBLIC_MEDIA_ORIGIN` | App.tsx | `https://uploads.swapswap.ru` | только HEAD-прогрев TLS |
| `EXPO_PUBLIC_YANDEX_MAPKIT_KEY` | lib/maps.ts | задан (клиентский ключ; «ограничен подписью в кабинете Яндекса» — только по комментарию в lib/maps.ts, по коду не установить) | пусто → `MAPS_ENABLED = false` |
| `EXPO_PUBLIC_APPMETRICA_API_KEY` | lib/appMetrica.ts | задан (клиентский ключ) | пусто → AppMetrica выключена; OTA без ключа = выключатель |
| `EXPO_PUBLIC_WARDROBE_ENABLED` | lib/wardrobe.ts | `"1"` | `WARDROBE_ENABLED`: таб «Гардероб», слайд старого онбординга, «Фигура для примерки» в профиле, «В гардероб» |
| `EXPO_PUBLIC_SHOP_FEED` | lib/shopFeed.ts | нет | только `__DEV__`: `=1` включает Shop на эмуляторе при `SHOP_FEED_RELEASE = false` |
| `EXPO_PUBLIC_DEV_TOKEN` | store/auth.ts | нет | только `__DEV__`: автологин симулятора |
| `EXPO_PUBLIC_DEV_SPLASH_MS` | store/auth.ts | нет | только `__DEV__` и вместе с dev-токеном: держать сплэш N мс |
| `EXPO_PUBLIC_DEV_TAB` | navigation/TabNavigatorClassic.tsx, TabNavigatorFloating.tsx | нет | только `__DEV__`: стартовый таб из `Feed`/`Favorites`/`Give`/`Wardrobe`/`Profile` |

**Производные рантайм-гейты** (не настраиваются напрямую): `MAPS_ENABLED` (ключ + нативный `RTNSearchModule`), `APPMETRICA_ENABLED` (ключ + нативный `AppMetrica`), `useShopLive()` (`SHOP_FEED` и сервер не ответил 404 на `/shop/*`), `paymentsAvailable` (`true` в `index.ts`, `false` в `index.ios.ts`), `pushNativeAvailable`, `nativeCameraAvailable`, `nativeBlurAvailable` (§14.10).

Серверные флаги (`SHOP_FEED_ENABLED`, `WARDROBE_ENABLED`, `BILLING_ENABLED`, `PROMO_ENABLED`, `FEED_*` и др.) живут в `backend/app/core/config.py` (§2, §20); клиент узнаёт о них по ответам ручек (404 `not_found` на `/shop/*`, `enabled: false` в `/billing/config`, заголовок `X-Feed-Decision`).

### 14.13. Версия, сборки, OTA

- **Версия приложения — `0.1.4`** (`expo.version`, mobile/app.json); `runtimeVersion.policy = "appVersion"` → OTA применяется только к сборкам той же версии. `package.json` держит `"version": "0.1.0"` — это версия npm-пакета, к приложению не относится. Номера сборок ведёт EAS (`cli.appVersionSource: "remote"`, `autoIncrement` в `production` и `production-ios`) (mobile/eas.json).
- **OTA**: EAS Update (`updates.url` на u.expo.dev), `checkAutomatically: "ON_LOAD"`, `fallbackToCacheTimeout: 3000` (D-148); блока подписи обновлений (`codeSigningCertificate`) в `updates` сейчас **нет** (mobile/app.json). Живые линии и процедура публикации под каждую (0.1.4, 0.1.3, 0.1.1, 0.1.0; линия 0.1.2 OTA не получает) — **только по [docs/operations/releasing.md](docs/operations/releasing.md)**, не по памяти.
- **Профили сборки** (mobile/eas.json): `local` (наследует `preview`, локальные креды, канал `production`, только `arm64-v8a`), `preview` (internal, APK, канал `preview`), `production` (AAB для Google Play, канал `play`, локальные креды), `production-ios` (store, канал `production`, удалённые креды). Сабмит iOS — ASC API-ключ (`submit.production.ios`).
- **Dev**: dev-client (`expo run:android` / `expo run:ios`), **не Expo Go**; `postinstall: patch-package`; проверки — `lint` (eslint), `typecheck` (`tsc --noEmit`), `test` (jest, только чистый TS — компоненты не рендерятся) (mobile/package.json, mobile/jest.config.js).

### 14.14. Общие примитивы

- **Тема** (mobile/src/theme.ts): бумага `bg #f4ebef`, `surface #fdf7f9`, `ink #272128`; **роза = «беру»** (`accent`, `primary*`), **зелёный = только «отдаю»** (`give #4a6b54`, `giveDeep`); графит `btnBg #232323` — primary-кнопки; `danger #b23a48` — деструктив; `radius`, `space` (`gutter 20`), `z`, длительности `dur` 180/320/520 мс, кривая `easeOut [0.16, 1, 0.3, 1]`. Шрифты — Golos Text (текст) и Unbounded 800 (дисплей), иконки — `@expo/vector-icons` (Ionicons, MaterialCommunityIcons) и сабсет Phosphor.
- **Хаптика** — пять глаголов (mobile/src/lib/haptics.ts): `tick` (выбор, порог свайпа), `commit` (решение: свайп вправо, публикация), `arrive` (что-то пришло: заявка, сообщение, зачисление), `moment` (только два пика — «Тебя выбрали», «Вещь дома»), `oops` (мягкий откат/ошибка).
- **UI-кит** (mobile/src/components/ui/): `Screen`, `Button`, `Chip`, `Segmented`, `EmptyState`, `Skeleton`, `Img` (+ `prefetchImages`), `PinchZoom`, `RangeSlider`, `ServiceBadge`, `WaitingLine`, `SwapLogo`, `ConfirmSheet`, `AppDialog`, `AnchoredMenu`, `AppToast`, `OfflineChip`, `UpdateBanner`, `ErrorBoundary`.
- **Телеметрия** — `track('client:…')`, `trackScreen`, `trackAppOpen` (D-60, mobile/src/lib/telemetry.ts), сигналы ленты (mobile/src/lib/feedSignals.ts, mobile/src/lib/shopSignals.ts); фатальные ошибки — `POST /client-logs` (mobile/src/lib/clientLog.ts). Состав событий — §19.

### 14.15. Явное закрытие частых галлюцинаций

Чего в мобильном приложении **нет** (на 2026-09-30, по коду mobile/):

- **Табов «Загрузить», «Мои вещи», «Заявки», «Сделки», «Магазин» нет.** Табов пять: Лента · Избранное · Отдать · Гардероб · Профиль (`Wardrobe` — при `WARDROBE_ENABLED`). SWAP Shop, Kids и Даром — не табы, а **позиции одной ленты** (`main`/`kids`/`free`), переключаются шторкой по тапу на заголовок. «Мои вещи» — стек-экран `MyItems` с заголовком «Моя одежда»; сделки — стек-экран `Swaps` («Свопы»).
- **`ChooseReceiverScreen` и любого экрана «выбери получателя из нескольких» нет.** Заявка одна на вещь (кто первый нажал «Хочу забрать»); отдающая принимает или отклоняет её в шторке `AcceptCard`.
- **«Двери» карточки снесены** — ни компонента, ни экрана с дверями в коде нет. Второй экран карточки Даром — `CardInfoPage` внутри `SwipeCard.tsx` (тап по инфо-полосе/«Подробнее»). У товара Shop второго экрана нет — он открывает `ShopProduct`.
- **Свайп вправо — не заявка и не холд.** В Даром это «в избранное» (`/swipes/right`), в Shop — «сохранить». Заявка — только «Хочу забрать» (корешок `ClaimStub`, карточка в «Избранном», `FavoriteDetailSheet`).
- **Кнопки «Вернуть» (undo) в ленте нет** с 2026-08-14; под карточкой только ✕ и ♥ (и тех нет при `FEED_CARD_POLAROID`).
- **Сегментов «Сохранённые / Сделки / Мимо» и горизонтального свайпа между ними сейчас нет** — это `FavoritesScreenClassic` за `FAVORITES_TRAY = false`; действует `FavoritesTray`.
- **Expo Go не подходит** — нужен dev-client или EAS-сборка (MapKit, AppMetrica, камера, пуши — нативные; гарды в Expo Go их просто выключат).
- **Кассы в iOS-бандле нет**: на iOS нет каталога цен, URL оплаты и кнопок покупки (`lib/payments/index.ios.ts`, CI-замок). На Android оплата — только во внешнем браузере ЮKassa, webview с карточными полями нет.
- **Корзины, заказа и оплаты товаров магазинов в приложении нет.** «В магазин» → `POST /shop/products/{id}/out` → системный браузер; «Корзина» существует только в вымышленном превью `SHOP_PREVIEW = false`.
- **`expo-blur` в интерфейсе не используется** (гард есть, потребителей нет); полоса-стекло `GlassBand` выключена (`CARD_TEXT_GLASS = false`); блюр под подписью карточки — картинка `expo-image`, не `BlurView`.
- **Комода-ящиков, расцветок и перетаскивания в гардеробе нет** — файлы `WardrobeDrawerTile`, `DrawerEditGrid`, `DrawerColorSheet` законсервированы и не импортируются ни одним экраном (`DrawerEditGrid` и `DrawerColorSheet` тянут только `WardrobeDrawerTile`); экран — одна сетка всех вещей («Витрина»).
- **Галки ToS на гейте согласия нет** — условия принимаются на экране входа («Продолжая, ты принимаешь…»), `tos: true` уходит без галки. Галок четыре, обязательна одна (`age18`).
- **Отдельного согласия на пуши нет** — оно слито с трансграничным (D-129). **RuStore Push нет**, Firebase на iOS нет (APNs напрямую с бэка).
- **Off-ramp D-51 («отдать на благотворительность») и событие `item:handoff_offer` удалены**; событий `interest:*` нет; `item:moderated` по WS приложением не обрабатывается.
- **Блока «Как это работает» в профиле нет** (снят 28.09); ссылки на юрдок `recsys` в интерфейсе нет.
- **Число стартового бонуса в онбординге — 20** (`SIGNUP_BONUS_POINTS`, захардкожено в mobile/src/lib/onboardingV2.ts и обязано совпадать с `signup_bonus_points` бэка); «+9» на слайде — иллюстрация начисления за вещь, не бонус.
- **Шторка праймера уведомлений сама на входе в «Сделки» не выходит** — сама она всплывает только после первой опубликованной вещи или первой заявки (`PushPrimerHost`); на экране `Swaps` при живой сделке может появиться лишь тост-действие «Включить уведомления по сделкам?» («второй шанс», шторка — по тапу).
- **Плавающий бар не скрывает диск «Отдать» на магазинных лентах** — правило D-0.18 реализовано только в классическом баре (действующем).
- **Обработки диплинков нет**: схема `swap` объявлена в app.json, но у `NavigationContainer` нет `linking`, а `Linking.getInitialURL` / `Linking.addEventListener` в коде не вызываются; вход в экраны извне — только тапом по пушу (`lib/pushRouting.ts`: сделки → «Избранное» → `Swaps`, вещи → `MyItems`, гардероб, обращения, событие, иначе лента).
- **zod в клиенте нет**; формы валидируются вручную, источник правды — Pydantic бэка.

---

## 15. Админ-CRM

Внутренняя панель операторов — отдельный Vue 3 SPA `frontend-admin/` (Vite, npm, dev-порт `5174` в `frontend-admin/vite.config.ts`). С мобилкой и лендингом не связана, с бэком говорит только по HTTP: вебсокета в админке нет (`frontend-admin/nginx.conf`, комментарий к `connect-src`). Все данные идут через `/admin/*` (плюс публичные `GET /categories` и `GET /geo/cities` для выпадашек и обычные ручки приложения в сессии посевного аккаунта, §15.15). Полный перечень ручек CRM с параметрами и ошибками — §17.24–§17.30; здесь описаны экраны, роли и поведение.

Шапка `backend/app/api/admin.py` до сих пор говорит «No custom moderator UI for the alpha — these endpoints are the surface (curl/Postman/simple form)». Это устаревший комментарий: CRM из 29 страниц (`frontend-admin/src/pages/`) давно построена поверх этих ручек.

### 15.1. Сборка, раздача, клиент

- **Зависимости рантайма** — `vue`, `vue-router`, `@simplewebauthn/browser` (passkey). Шрифты — `@fontsource/golos-text` и `@fontsource/unbounded`, упакованы в сборку (Google Fonts не используются, 152-ФЗ; `frontend-admin/package.json`, `frontend-admin/nginx.conf`).
- **Адрес API** — единственная переменная `VITE_API_BASE` (`frontend-admin/src/api/client.ts`, фолбэк `http://localhost:8000`). Vite вшивает её в бандл при сборке, поэтому в Coolify это Build Variable; в `Dockerfile` стоит `ARG VITE_API_BASE=http://localhost:8000` (`frontend-admin/Dockerfile`, `frontend-admin/.env.example`).
- **Раздача** — multi-stage `node:22-alpine` → `nginx:1.27-alpine`, статика, SPA-фолбэк `try_files $uri $uri/ /index.html`, `/assets/` кэшируется на год, `index.html` — `no-cache`, healthcheck `wget` на `127.0.0.1:80` (`frontend-admin/Dockerfile`, `frontend-admin/nginx.conf`).
- **Заголовки безопасности** (D-139, R-53) на уровне сервера и повторно в каждом `location` с собственным `add_header`: CSP `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob: https:; connect-src 'self' https:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` (`frontend-admin/nginx.conf`).
- **Basic-auth в `nginx.conf` нет.** Вход в CRM защищает бэк (§15.2); в таблице деплоя CLAUDE.md это сказано так же.
- **HTTP-клиент** (`frontend-admin/src/api/client.ts`): bearer из стора, единый конверт ошибки `{error, message, status_code}` → `ApiError`; любой `401` на сессионном запросе снимает сессию; `403 passkey_enrollment_required` поднимает флаг «заведи ключ» и уводит на `/enroll-passkey`. Режимы `bearer` (явный промежуточный токен второго фактора) и `noAuth` (страница инвайта) глушат глобальный обработчик 401, чтобы не выбить сессию в соседней вкладке. CSV «Денег» качается через `fetch` + blob (`apiBlob`), потому что токен живёт в заголовке, а не в куке. Обложки эвентов уходят multipart'ом (`apiForm`).
- **Дизайн-слой** (D-140): токены `--s-*`, `--t-*`, `--ok/--warn/--bad`, `--viz-*` и общие компоненты `frontend-admin/src/components/ui/` (`PageHeader`, `SubNav`, `StatCard`, `Section`, `DataTable`, `FilterBar`, `Pager`, `AsyncBlock`, `EmptyState`, `MonthGrid`, `useBlock`), графики — `components/charts/LineChart.vue`, `FunnelBars.vue`. Модальных окон почти нет: подтверждения идут нативным `confirm()`, одноразовый показ ссылки инвайта — нативный `<dialog>` (`frontend-admin/src/components/LiveItemsTab.vue`, `frontend-admin/src/pages/AdminsPage.vue`).

### 15.2. Вход, роли, второй фактор

**Две категории операторов** (D-87, D-139; `backend/app/api/deps.py`, `backend/app/services/admin_account_service.py`):

| | Супер-админ (владелец) | Приглашённый оператор |
|---|---|---|
| Кто это | `User` с id = `ADMIN_USER_ID` и `is_moderator = true`; строки в `admin_accounts` нет | `User(phone='admin:{login}', is_moderator=true)` + строка `admin_accounts` (логин, scrypt-хеш, согласие, `disabled_at`) |
| Первый фактор | общий пароль `ADMIN_PASSWORD` из env бэка, без логина | логин + личный пароль |
| Passkey | D-87: гейт спит, пока у учётки ноль ключей; при ключах вход без ключа не выдаёт сессию; флаг `WEBAUTHN_REQUIRED` (дефолт `false`) дополнительно требует `amr=webauthn` на каждом запросе при наличии ключей | обязателен всегда, флаг не участвует; без ключа сессия годна только для allowlist enrollment |
| Как появляется | конфиг | по инвайту супер-админа |
| Признак на фронте | `GET /admin/me → is_superadmin = true` | `is_superadmin = false`, в сайдбаре показывается `display_name` |

Супер-админ определяется строго как `user.is_moderator and ADMIN_USER_ID > 0 and user.id == ADMIN_USER_ID` (`admin_account_service.is_superadmin`). Роль в JWT не кладётся: `is_moderator`, наличие учётки и её `disabled_at` читаются из БД на каждом запросе (`get_moderator`, `backend/app/api/deps.py`).

**Экран входа `/login`** (`frontend-admin/src/pages/LoginPage.vue`) — два явных режима кнопками-состояниями «Общий пароль» (по умолчанию) и «Логин и пароль»; выбранный режим запоминается в `localStorage` под ключом `swap_admin_login_mode`. После `?enrolled=1` (только что заведён первый ключ) режим принудительно «Логин и пароль» с пояснением.

**Поток входа** (`backend/app/api/admin.py`, `frontend-admin/src/stores/auth.ts`):

1. `POST /admin/login {password}` или `{login, password}`.
   - Общий пароль: окно на IP `ADMIN_LOGIN_IP_PER_WINDOW = 10` за `ADMIN_LOGIN_IP_WINDOW_SEC = 300`; пустой `ADMIN_PASSWORD` → `403 admin_login_disabled`; сравнение байтов `hmac.compare_digest`; неверный → `401 invalid_password`; `ADMIN_USER_ID` не найден или не модератор → `403 admin_misconfigured`.
   - Логин: то же окно на IP плюс окно на логин `ADMIN_LOGIN_LOGIN_PER_WINDOW = 10` за `ADMIN_LOGIN_LOGIN_WINDOW_SEC = 900` (считается и для несуществующих логинов, ключ — sha256 логина). Неизвестный логин, отключённая учётка и неверный пароль дают один и тот же `401 invalid_credentials`; scrypt считается во всех ветках (dummy-хеш). Постоянной блокировки учётки нет намеренно (`backend/app/core/config.py`).
2. Если у учётки есть хотя бы один ключ, ответ — `mfa_required: true` + `pending_token` (TTL `WEBAUTHN_PENDING_TTL_MIN = 5` мин). Промежуточный токен живёт только в памяти вкладки, не в `localStorage`: перезагрузка на втором шаге возвращает к паролю (`stores/auth.ts`). Кнопка «Подтвердить ключом» запускает `navigator.credentials.get()` из жеста пользователя (Safari иначе молча отказывает): `POST /admin/passkeys/verify/begin` → `verify/finish` → сессия с `amr=webauthn`; pending-токен гасится в денайлисте (`LoginPage.vue`, `admin.py`).
3. Если ключей нет: супер-админ получает полную сессию; приглашённый — сессию с `must_enroll_passkey: true`, которая пускает только в `ENROLL_ALLOWLIST` = `GET /admin/me`, `POST /admin/logout`, `GET /admin/passkeys`, `POST /admin/passkeys/register/begin`, `POST /admin/passkeys/register/finish` (точные пары метод+путь, не префикс; `deps.py`). Остальное → `403 passkey_enrollment_required`.

**Сессия.** Access-токен с `jti` и `tv` (версия токенов пользователя), TTL `ADMIN_SESSION_TTL_MIN = 720` мин (12 ч), хранится в `localStorage` под `swap_admin_token` (`backend/app/core/config.py`, `frontend-admin/src/stores/auth.ts`). «Выйти» шлёт fire-and-forget `POST /admin/logout` (`postBeacon` в `api/client.ts`, обычный `fetch`, не `sendBeacon`) с текущим bearer до очистки: бэк кладёт `jti` в Valkey-денайлист до истечения токена, и каждый запрос `get_moderator` его проверяет. Отключение учётки бампает `tv` и гасит живую сессию; вдобавок `get_moderator` отвечает 401 любой учётке с `disabled_at` (R-35). Токен именной учётки вне `/admin*` получает `403 forbidden` («Учётка оператора работает только в админке», `get_current_user` в `deps.py`); техдолг — клейм `aud:"crm"` (TECHDEBT T-13).

**Гард роутера** (`frontend-admin/src/router.ts`): маршруты `/seed-session/:id` и `/invite` гард пропускают без проверки (у них своя логика токена). Без сессии → `/login`; залогиненного с `/login` уводит на `/events` (или `/enroll-passkey`). Перед любым разделом гард ждёт `GET /admin/me` один раз на вкладку; при `must_enroll_passkey` пускает только на `/enroll-passkey`; `/admins` не-суперу перенаправляет на `/events` (удобство, бэк отвечает 403 сам). `App.vue` рисует оболочку с меню только при полноценной сессии и не на «голых» страницах (`/login`, `/invite`, `/enroll-passkey`), следит за снятием сессии посреди работы и уводит на `/login` (`frontend-admin/src/App.vue`).

**Инвайт и заведение учётки** (D-139; `backend/app/api/admin_accounts.py`, `backend/app/schemas/admin_accounts.py`):

- Супер-админ на `/admins` вписывает «Кого приглашаешь» (имя, 1–60 символов; поле отвергает `@` и 7+ цифр — подпись попадает в журнал аудита) и получает ссылку `{origin}/invite#<token>` ровно один раз в нативном `<dialog>` с кнопкой «Скопировать» (`frontend-admin/src/pages/AdminsPage.vue`). Токен — только во фрагменте и в теле POST, никогда в пути; в БД — sha256. TTL `ADMIN_INVITE_TTL_HOURS = 72`.
- Страница `/invite` (`frontend-admin/src/pages/InviteAcceptPage.vue`) сразу стирает фрагмент из адреса, делает `POST /admin/invites/preview` (окно 10 за 300 с на IP) и показывает форму: «Как тебя называть», «Логин», «Пароль» дважды, обязательный не-преддефолтный чекбокс согласия на обработку ПД оператора и обязательства о неразглашении (версия текста `ADMIN_CONSENT_VERSION = "v2"` пишется в `admin_accounts.consent_version`). Любая невалидная ссылка (нет / истекла / отозвана / использована) — один ответ `404 invite_invalid`. Если в браузере уже открыта сессия CRM (токен в `localStorage`, общий для вкладок), страница предлагает «Выйти и продолжить».
- Правила: логин `^[a-z0-9_.-]{3,32}$`, не из одних цифр, не из `admin, root, swap, seed, pseudo, purged`; имя до 60 символов; пароль 12–128 символов после NFKC, не содержит логин и не равен имени, композиционных правил нет (`backend/app/core/security.py`, `backend/app/schemas/admin_accounts.py`).
- `POST /admin/invites/accept` (окна 10 за 300 с на IP и 30 за 300 с глобально) атомарно гасит инвайт и создаёт учётку, отдаёт сессию только для заведения ключа → `router.replace('/enroll-passkey')`.
- `/enroll-passkey` (`frontend-admin/src/pages/PasskeyEnrollPage.vue`): «Заведи ключ входа», поле «Название ключа» (до 60 символов). Первый ключ приглашённого бампает `tv` в той же транзакции (сессия одного пароля умирает), фронт делает logout и ведёт на `/login?enrolled=1`; дальше вход всегда логин + пароль + ключ.

**Раздел «Админы» `/admins`** (только супер-админ; `AdminsPage.vue`): форма приглашения, таблица учёток (кто, ключи, статус, последний вход; без ключа — метка «ключа нет N дней», сколько человек застрял без ключа), действия «Отключить/Включить» и «Сбросить вход». Сброс (`POST /admin/accounts/{id}/reset`) выключает ключи, обнуляет пароль, бампает `tv` и выпускает новый инвайт на ту же учётку (логин закреплён); повторный сброс кнопкой недоступен, пока учётка ждёт ссылку (`password_set = false`). Таблица приглашений: кому, статус (`pending/used/expired/revoked`), создано, действует до, «Отозвать». Учётки не удаляются, только отключаются. Смены пароля самим оператором нет — путь только через сброс супер-админом (D-139).

**Раздел «Ключи входа» `/passkeys`** (любой оператор; `frontend-admin/src/pages/PasskeysPage.vue`): таблица своих ключей (ключ, хранение, статус, последний вход), «Выключить/Включить», «Удалить», форма «Завести ключ» с названием. Экран подталкивает завести второй ключ (один ключ — одна точка отказа). У приглашённого последний рабочий ключ нельзя ни выключить, ни удалить (`409 passkey_last_one`); супер-админу выключить последний ключ можно (так он переносит вход на новое устройство, owner 2026-08-22), а удалить последний нельзя никому (`409 passkey_last_one`, `passkey_service.delete_key`). Любое выключение ключа пишется в журнал как `PASSKEY_DISABLED` (`admin.py`). WebAuthn-настройки бэка: `WEBAUTHN_RP_ID` (дефолт `localhost`), `WEBAUTHN_RP_NAME = "SWAP CRM"`, `WEBAUTHN_ORIGINS` (дефолт `["http://localhost:5174"]`), `WEBAUTHN_CHALLENGE_TTL_SEC = 300`; при `WEBAUTHN_REQUIRED=true` прод-гард требует не-localhost RP и https-origin'ы под ним (`backend/app/core/config.py`).

**Что доступно только супер-админу** (бэк `SuperAdminUser` → 403 `forbidden` «Только для владельца»; фронт прячет пункты и кнопки через `auth.isSuperadmin`, это удобство, а не защита):

- инвайты и учётки операторов (`/admin/invites*` кроме публичных preview/accept, `/admin/accounts*`);
- промокоды D-151 и коды листовок D-166 целиком, включая просмотр списков (`backend/app/api/admin_promo.py`, `backend/app/api/admin_promo_campaigns.py`; пункт меню «Промокоды» виден только суперу, `App.vue`);
- изменение бюджета кадров Shop `PUT /admin/shop/frames` (читать могут все; `backend/app/api/admin_shop.py`);
- удаление посевного аккаунта и удаление адресата уведомлений (кнопки скрыты не-суперу);
- ручная коррекция кошелька примерок `POST /admin/billing/adjust` и логи Loki `GET /admin/logs/services`, `GET /admin/logs/dump` (обе без экрана, §15.19) — амендмент R-42 к D-139 (`docs/DECISIONS.md`).

Всё остальное в CRM доступно любому модератору с действующей сессией (и, для приглашённого, с ключом).

### 15.3. Журнал привилегированных действий (D-113)

Таблица `admin_audit_log` (`backend/app/models/admin_audit_log.py`): `moderator_id`, `moderator_ip`, `action`, `target_type`, `target_id`, `reason`, `amount`, `balance_before`, `balance_after`, время. Пишется только необратимое, денежное или снимающее защиту; просмотры, выгрузки и одобрения модерации не пишутся. Закрытый список `AdminAuditAction` (`backend/app/models/enums.py`):

`BILLING_ADJUST`, `USER_BANNED`, `USER_UNBANNED`, `ITEM_TAKEDOWN`, `SEED_ACCOUNT_DELETED`, `SEED_TOKEN_ISSUED`, `NOTIFY_TARGET_DELETED`, `CHAT_PHOTO_REMOVED`, `PASSKEY_DISABLED`, `FEEDBACK_REPLIED`, `ADMIN_INVITE_CREATED`, `ADMIN_INVITE_REVOKED`, `ADMIN_ACCOUNT_CREATED`, `ADMIN_ACCOUNT_DISABLED`, `ADMIN_ACCOUNT_ENABLED`, `ADMIN_ACCOUNT_RESET`, `SHOP_STORE_TOGGLED`, `SHOP_SYNC_REQUESTED`, `SHOP_CATEGORY_DECIDED`, `SHOP_FRAMES_BUDGET`, `PROMO_CODE_CREATED`, `PROMO_CODE_REVOKED`, `PROMO_CAMPAIGN_CREATED`, `PROMO_CAMPAIGN_REVOKED`, `PROMO_CAMPAIGN_CODE_REVEALED`.

- В `reason` не кладутся ПД, токены, пароли и полные промокоды (только `last4`, `label`, ключ коннектора).
- Хранение `ADMIN_AUDIT_RETENTION_DAYS = 1095` (3 года, ст. 196 ГК), чистит воркер ретеншна `purge_admin_audit` (`backend/app/core/config.py`, `backend/app/workers/retention.py`).
- CRUD таблиц «Денег» в журнал не пишется (заметки владельца, в строке есть `created_by`; `backend/app/api/admin_money.py`).
- Вход и выход в журнал не пишутся: у входа по логину — строка app-лога `admin login login=<sha256[:8]> ip=… outcome=…` и `last_login_at/ip` в учётке; вход общим паролем app-лога не пишет (`admin.py`, D-139).
- Чтение переписки сделки, в которой есть фото (при любом поводе и без него), пишется не в журнал, а в app-лог (`admin: deal … transcript read by moderator …`, `admin.py`, `get_deal`), который Loki хранит 30 дней.
- **Экрана для журнала в CRM нет и ручки чтения тоже** — только SQL.

### 15.4. Навигация и маршруты

Боковое меню «SWAP · CRM» в порядке показа (`frontend-admin/src/App.vue`): **Эвенты · Деньги · Модерация вещей · Вердикты нейронки · Споры · Люди · Жалобы · Обратная связь · Заявки на вывоз · Промокоды** (только супер-админ) **· Магазины · Посевные аккаунты · Аналитика · Уведомления · Ключи входа · Админы** (только супер-админ), внизу имя оператора (у приглашённых) и «Выйти». На пункте «Деньги» — бейдж с числом строк «Часов», ждущих заполнения поля «передано за 14 дней» (`frontend-admin/src/stores/money.ts`). Корень `/` редиректит на `/events`.

| Путь | Страница | Назначение |
|---|---|---|
| `/login` | `LoginPage.vue` | Вход: общий пароль или логин + пароль, второй шаг — ключ (§15.2) |
| `/invite` | `InviteAcceptPage.vue` | Принятие инвайта, вне гарда (§15.2) |
| `/enroll-passkey` | `PasskeyEnrollPage.vue` | Обязательное заведение ключа приглашённым |
| `/events`, `/events/new`, `/events/:id` | `EventsPage.vue`, `EventFormPage.vue` | Офлайн-эвенты (§15.12) |
| `/money/:tab?` | `MoneyPage.vue` | «Деньги» D-138, вкладки `summary · acquisition · fixed · features · hours` (§15.17) |
| `/moderation` | `ModerationPage.vue` | Очередь `NEEDS_REVIEW` и «Опубликованные» (§15.5) |
| `/neuro-audit` | `NeuroAuditPage.vue` | Вердикты нейромодерации D-85 (§15.6) |
| `/deals`, `/deals/:id` | `DealsPage.vue`, `DealDetailPage.vue` | Споры и пост-споры (§15.7) |
| `/users`, `/users/:id` | `UsersPage.vue`, `UserDetailPage.vue` | Люди, карточка, бан (§15.8) |
| `/user-reports` | `UserReportsPage.vue` | Жалобы на людей (§15.9) |
| `/feedback` | `FeedbackPage.vue` | «Написать нам» (§15.10) |
| `/pickup-requests` | `PickupRequestsPage.vue` | Заявки на вывоз D-78 (§15.11) |
| `/promo-codes`, `/promo-campaigns` | `PromoCodesPage.vue`, `PromoCampaignsPage.vue` | Промокоды D-151 и коды листовок D-166 (§15.13) |
| `/shop` → `/shop/stores`, `/shop/category-map` | `ShopStoresPage.vue`, `ShopCategoryMapPage.vue` | Магазины Shop и очередь узлов категорий (§15.14) |
| `/seed-accounts` | `SeedAccountsPage.vue` | Посевные аккаунты D-86 (§15.15) |
| `/seed-session/:id` | `SeedSessionPage.vue` | Работа от имени посевного, отдельная вкладка вне гарда |
| `/analytics`, `/analytics/paid`, `/analytics/money`, `/analytics/looks`, `/analytics/events` | `AnalyticsPage.vue`, `AnalyticsPaidPage.vue`, `AnalyticsMoneyPage.vue`, `AnalyticsLooksPage.vue`, `AnalyticsEventsPage.vue` | Аналитика: Обзор, Платные функции, Себестоимость, Образы дня, Сырые события (§15.16) |
| `/notify-targets` | `NotifyTargetsPage.vue` | Адресаты служебных уведомлений в Telegram D-88 (§15.18) |
| `/passkeys` | `PasskeysPage.vue` | Свои ключи входа (§15.2) |
| `/admins` | `AdminsPage.vue` | Учётки и инвайты, только супер-админ (§15.2) |

(Источник — `frontend-admin/src/router.ts`.) Подстраницы связаны вкладками `SubNav`: «Аналитика» — `components/ui/analyticsNav.ts`, «Магазины» — `components/ui/shopNav.ts` (бейдж с числом узлов категорий, ждущих решения), «Промокоды» — `components/ui/promoNav.ts` («Одноразовые» / «Для листовок»). Catch-all-маршрута для неизвестных путей в роутере CRM нет.

### 15.5. Модерация вещей (`/moderation`)

Одна страница, две вкладки (D-103: первичный вердикт и снятие уже опубликованного разбирает один человек за один заход; `frontend-admin/src/pages/ModerationPage.vue`).

**«Очередь»** — вещи `NEEDS_REVIEW`, по которым нейромодерация не приняла решения (D-27, §7). `GET /admin/moderation/queue?page=1&limit=30` (бэк режет `limit` в 1..50, FIFO; `frontend-admin/src/api/moderation.ts`, `backend/app/api/admin.py`).

- Карточка: все фото, заголовок, заявленное состояние, уверенность модели по категории и по состоянию в процентах, число пересдач.
- **Одобрить** с выбором состояния (Новое / Почти новое / Хорошее / Поношенное = `NEW/LIKE_NEW/GOOD/FAIR`, по умолчанию — заявленное) и категории (селект по группам из `GET /categories`, по умолчанию — заявленная; можно исправить без цикла «отклонить → перезалить», QS-L22) → `ACTIVE` с ценой по D-02. Владелице — WS `item:moderated` и пуш `item:moderated:active`; счётчик жалоб на вещь в Valkey сбрасывается (`_forget_reports`).
- **Отклонить** с причиной «Запрещёнка» / «Плохое фото» / «Не та категория» (`prohibited / photo_unclear / wrong_category`) → `REJECTED`, WS и пуш `item:moderated:rejected`.
- Повтор по уже разобранной вещи → `422 not_in_review`. Когда страница разобрана, клиент сам перезапрашивает следующую пачку (QS-M19).

**«Опубликованные»** (`frontend-admin/src/components/LiveItemsTab.vue`) — вещи в обороте, очередь снятия (D-103). Переключатель «В ленте» / «Снятые», поиск «Номер вещи или слово из названия» с дебаунсом 300 мс, страница по 30. Ряд: номер, категория, баллы, «в ленте с», метки последствий («Идёт спор — снять нельзя», «Хозяйка отметила передачу», «Живых сделок: N», «В избранном: N»).

- **Снять** — форма раскрывается внутри ряда (одна на странице): обязательная причина из закрытого списка со ссылкой на пункт Правил сообщества — «Запрещённая категория» (§2), «Не одежда и не аксессуар» (§3), «Описание не про эту вещь» (§4.1), «Посторонний человек на фото» (§4.2), «Накрутка баллов» (§4.4), «Реклама или продажа вне SWAP» (§4.5, §4.8), «Другое» (`prohibited_item, not_apparel, misleading, photo_third_party, points_fraud, spam_or_offplatform, other`), текст 10–200 символов, который хозяйка прочитает дословно, и необязательная подпись модератора (запоминается в `localStorage` `swap.moderatorLabel`). Итог → `REJECTED`, живые сделки отменяются с `RELEASE`, тост показывает «Отменено сделок: N, вернулось баллов: M». Рассылка: хозяйке WS `item:moderated` + пуш, получателям сорванных сделок WS `deal:cancelled` + пуш, добавившим в избранное WS `item:withdrawn`. Пишется `ITEM_TAKEDOWN` (`backend/app/api/admin.py`). Ошибки: спор → `423 item_locked`, отмеченная передача → `409 item_handed_over`.
- **Вернуть в ленту** (вкладка «Снятые», `POST …/restore`) — вещь снова `ACTIVE`, сделки не воскресают; пересдача после снятия пользователю запрещена, поэтому ошибку модератора исправляют только так.

### 15.6. Вердикты нейронки (`/neuro-audit`, D-85)

Только чтение (`frontend-admin/src/pages/NeuroAuditPage.vue`, `GET /admin/moderation/audit`). Фильтры: ветка (взрослая / детская), статус (`ACTIVE` / `REJECTED` / `NEEDS_REVIEW`), группа каталога; страница 20 записей. По каждой вещи: фото (открываются по клику), статус, ветка, категория и группа, цена арифметикой «база × множитель (состояние) = баллы» с подсветкой, если модель и человек разошлись в состоянии, собственное описание кадра моделью (`visible_summary`), уверенности, увиденная группа, сверка с заявленной, число предметов, коды отказа и дефекты, сырой `moderation_meta` под раскрывашкой. Цену задним числом отсюда не чинят (снимок D-07); страница копит основания для правки промпта (`backend/app/api/admin.py`, docstring `neuro_audit`).

### 15.7. Споры и пост-споры (`/deals`, `/deals/:id`)

`DealsPage.vue` (заголовок «Споры») — вкладки «Открытые» (`GET /admin/deals?status=DISPUTED&limit=50`) и «Пост-споры» (`GET /admin/deals?post_disputed=true&limit=50`, открытые жалобы по авто-закрытым сделкам D-59). Ряд: фото вещи, название, стороны, дата (`frontend-admin/src/api/deals.ts`).

`DealDetailPage.vue` — карточка сделки и полная переписка («Система» для `sender_id = null`):

- **Фото в чате (D-80)** выдаются только при поводе: открыт спор, открыт пост-спор или есть жалоба по этой сделке. Страница пишет «Фото открыты: … Просмотр записан в журнал» или «Фото скрыты: по этой сделке нет ни спора, ни жалобы». Без повода кадр приходит `hidden` без ссылки; чтение переписки с фото логируется строкой app-лога (§15.3). Ссылки — presigned на приватный бакет (`storage.url`; при `S3_PRESIGNED_HOST_OVERRIDE` хост подменён на `uploads.swapswap.ru`, §16.13) с `rel="noreferrer noopener"`.
- **«Удалить фото»** у сообщения (`DELETE /admin/chat-messages/{id}/photo`) — необратимо, текст сообщения остаётся, на месте кадра «Изображение удалено»; пишется `CHAT_PHOTO_REMOVED`. У пользователя такой кнопки нет.
- Якорь `?msg=<id>` (из жалобы на сообщение) подсвечивает и помечает «жалоба на это».
- Спор `DISPUTED`: «В пользу отдающего» (`outcome=giver`: `CREDIT`, `COMPLETED`) / «В пользу забирающего» (`outcome=receiver`: возврат баллов, штраф рейтингу и временный бан отдающей D-22). `outcome` передаётся query-параметром.
- Открытый пост-спор: причина получателя и «Отклонить» (`REJECTED`: ничего не меняется, повторно открыть нельзя) / «Подтверждён обман» (`FRAUD_CONFIRMED`: `DEBIT` обманщице до нуля, штраф рейтинга, бан, `RELEASE` получателю; сделка остаётся `COMPLETED`). Экономика — §5, механика — §6.
- В остальных статусах — «действий не требуется».

### 15.8. Люди (`/users`, `/users/:id`)

Раздел появился 2026-08-23: до него забанить можно было только через жалобу (`frontend-admin/src/pages/UsersPage.vue`, `backend/app/services/admin_user_service.py`).

- **Список** — поиск «Номер, имя или id», фильтры-кнопки «Забаненные», «С ботом», «Посевные» (последняя не сужает, а добавляет в список посевных и учётки операторов `admin:*`, которые по умолчанию скрыты; `admin_user_service.list_users`), страница 50. Колонки: кто, телефон, где, вещи (в ленте / всего), сделки, рейтинг, бот (Бот / Заблокировал / Отвязал), пришёл. Над таблицей охват Telegram-бота: «Бот подключён у N из M», заблокировали, отвязались (`GET /admin/users/stats/telegram`).
- **Карточка** (`UserDetailPage.vue`): аватар, имя, id, метки «Удалён / Забанен / Модератор / Посевной», статус бота, телефон, город и район, дата регистрации, био; плитки «Баллы» (баланс, заморожено, занято заявками), «Сделки» (завершено, живых, споров), «Рейтинг» (со штрафом), «Согласия» (Оферта, Гео, Цель 4 — трансграничное, Уведомления — согласие на Telegram) и источник привлечения `acq_source / acq_campaign`; ниже все вещи человека всех статусов.
- **Бан** — поле «Дней» 1–365 (по умолчанию штатные `FRAUD_BAN_DAYS = 30`), подтверждение честно говорит, что бан отнимает действия, а не вход: забаненный не просит и не отдаёт вещи, не выкладывает, не пользуется примеркой, распознаванием, пополнением и гардеробом (всё за `ActiveUser`), его вещи уходят из выдачи ленты, WS отключается; войти, листать и писать в чатах старых сделок он может. Модератора банить нельзя (`409 cannot_ban_moderator`). **«Снять бан»** досрочно. Пишутся `USER_BANNED` и `USER_UNBANNED`.

### 15.9. Жалобы на людей (`/user-reports`)

`UserReportsPage.vue`, D-63 (требование Google Play к UGC). Вкладки «Открытые» / «Решённые», сортировка бэка: цели с большим числом уникальных жалобщиков выше, затем новизна. Колонки: кто, на кого (со счётчиком жалобщиков), причина, комментарий, когда; у жалобы из чата — ссылка прямо на сообщение (`/deals/{id}?msg={id}`, D-80).

- Причины (`UserReportReason`): Оскорбления, Обман / не пришёл, Неприемлемый профиль, Неприемлемое фото или сообщение (`INAPPROPRIATE_CONTENT` — только из чата; комментарий в `enums.py` обещает подъём в очереди, но `user_block_service.list_reports` сортирует только по числу уникальных жалобщиков и новизне, причину не учитывает), Спам, Фейковый аккаунт, Другое (требует комментария).
- Вердикты: «Отклонить» (`DISMISSED`), «Предупреждение» (`WARNED` — только закрывает жалобу, человеку ничего не отправляется), «Бан» (`BANNED` — `banned_until = now + 30 дней`, D-22, пишется `USER_BANNED`). Повторный разбор → `409 already_resolved`. Автоэскалации по числу жалоб нет (D-63).

### 15.10. Обратная связь «Написать нам» (`/feedback`)

`FeedbackPage.vue`, D-72 + ответы D-128. Вкладки «Открытые» (`NEW` + `SEEN`) / «Закрытые», фильтр типа «Баги / Пожелания / Другое» (`BUG / WISH / OTHER`). Карточка: тип, статус, число ответов, метка «Аккаунт удалён», автор, версия приложения и платформа, дата, текст. Действия: «В работу» (`NEW → SEEN`), «Закрыть» (`→ DONE`), статус только вперёд. **Ответ** автору (до 2000 символов) приходит человеку в приложение WS и пушем `feedback:replied`, переводит `NEW → SEEN`, пишется `FEEDBACK_REPLIED`; ветка ответов видна до раскрытия, чтобы второй модератор не ответил повторно; отвечать можно и в закрытое обращение (статус не меняется). Черновики ответов держатся по id обращения и переживают перечитывание списка.

### 15.11. Заявки на вывоз (`/pickup-requests`, D-78)

`PickupRequestsPage.vue` — заявки «Заберём и выложим сами» с публичной формы лендинга (§16.9). Вкладки «Открытые» / «Закрытые», фильтр города (Москва, Санкт-Петербург, Казань, «Другие» — город в БД свободным текстом). Колонки: №, кто, город / район, объём (До 5 вещей / 6-15 / Больше 15), комментарий, когда, аккаунт (пользователь, чей телефон совпал с номером заявки, `backend/app/services/pickup_service.py`). Заявка, прошедшая без капчи (`captcha_unavailable`; флаг ставится только при включённой капче, `api/pickup.py`), помечена красной меткой «капча не грузилась» (подсказка «Заявка прошла ослабленную проверку»). Телефон заявителя виден только здесь. Статусы только вперёд `NEW (Новая) → CONTACTED (Созвонились) → SCHEDULED (Визит назначен) → COMPLETED (Забрали)`; `DECLINED (Отклонена)` из любой живой стадии с обязательной причиной; назначение визита требует дату в будущем. Один открытый редактор на таблицу. Уведомление оператору о новой заявке уходит в Telegram без ПД (§15.18).

### 15.12. Эвенты (`/events`, `/events/new`, `/events/:id`)

Офлайн-свопы создаёт только модератор (D-49; продукт — §11). `EventsPage.vue`: чипы статуса «Все / Опубликованные / Черновики / Завершённые / Отменённые», таблица (обложка, название, город, время, статус); контекстные кнопки — у `DRAFT` «Опубликовать» / «Изменить» / «Удалить», у `PUBLISHED` «Отменить» / «Изменить». `EventFormPage.vue`: название, описание, город (выпадашка из `GET /geo/cities`), адрес, широта и долгота (пустые и вне диапазона не отправляются, защита от `0,0`), начало и конец (начало раньше конца, окончание не в прошлом — QS-L24), обложка JPEG/PNG. Создаётся `DRAFT`; публикация шлёт WS `event:published` онлайн-пользователям города; материальная правка опубликованного и отмена — WS и пуш видевшим; удалить можно только черновик. Адрес и координаты эвента точные, без обфускации D-43 (`backend/app/api/events.py`).

### 15.13. Промокоды (`/promo-codes`, `/promo-campaigns`; D-151, D-166)

Раздел целиком супер-админский: все ручки `/admin/promo-codes*` и `/admin/promo-campaigns*` за `SuperAdminUser`, пункт меню виден только суперу (`backend/app/api/admin_promo.py`, `backend/app/api/admin_promo_campaigns.py`, `frontend-admin/src/App.vue`). Комментарий в `frontend-admin/src/router.ts` «Видят все модераторы» устарел: приглашённый, открыв `/promo-codes` прямым адресом, получит 403 на список. Экономику погашения и лимиты на стороне пользователя описывает §5, ручку `POST /promo/redeem` — §17.10.

**«Одноразовые»** (`PromoCodesPage.vue`, D-151): строка состояния «Сегодня выдано N из M баллов» (суточная эмиссия `PROMO_DAILY_EMISSION_MAX_POINTS = 100` по московским суткам) и красная метка «Выключено (PROMO_ENABLED)», если флаг выключен (выпуск от флага не зависит, но без `PROMO_CODE_HMAC_KEY` отвечает `503 promo_disabled`, `services/promo_service.py`). Форма: номинал 1–20 (`PROMO_CODE_MAX_POINTS = 20`), предупреждение при выходе за суточный потолок. Полный код формата `XXXX-XXXX-XXXX` показывается один раз в ответе на создание и живёт только в памяти страницы (ни `localStorage`, ни стор), кнопки «Скопировать» и «Скрыть»; срок жизни `PROMO_CODE_TTL_DAYS = 30`. Список: код (`…last4`), баллы, статус (активен / погашен / отозван / истёк), создан, срок до, погашен, «Отозвать» (погашенный отозвать нельзя, 409). Фильтр статуса живёт в `?status=`, страница 50. Журнал: `PROMO_CODE_CREATED`, `PROMO_CODE_REVOKED` (`backend/app/core/config.py`).

**«Для листовок»** (`PromoCampaignsPage.vue`, D-166): один код на многих, каждый человек гасит его один раз. Форма: название (1–80), баллы 1–20, срок 1–365 дней (по умолчанию 90), погашений всего 1–1000 (по умолчанию 500), в сутки (по умолчанию 30, не больше «всего»); под формой бюджет «всего / в сутки» в баллах. Общий суточный бюджет всех кампаний `PROMO_CAMPAIGN_DAILY_EMISSION_MAX_POINTS = 500`, отдельный от бюджета одноразовых. Список: кампания, баллы, погашено, сегодня, выдано, статус (активен / исчерпан / истёк / отозван), срок до; действия «Показать код» (каждый показ пишет `PROMO_CAMPAIGN_CODE_REVEALED`, поэтому код не подгружается заранее), список погасивших (имя, баллы, время; страница 20), «Отозвать». Журнал: `PROMO_CAMPAIGN_CREATED`, `PROMO_CAMPAIGN_REVOKED`.

### 15.14. Магазины SWAP Shop (`/shop/stores`, `/shop/category-map`; D-0.36, D-0.46, D-0.48)

Раздел не закрыт флагом `SHOP_FEED_ENABLED`: магазины готовят до включения ленты (`backend/app/api/admin_shop.py`). Устройство Shop, коннекторы и снятие фидов — §3.

**Бюджет кадров** (блок над таблицей, `ShopStoresPage.vue`, D-0.46): «Порядок кадров от нейронки», доллары на московские сутки, один на все магазины, хранится в `money_settings` (не в env). Подпись показывает потрачено сегодня из бюджета, «≈ N позиций в сутки», «в полёте», «без порядка N позиций». Пустое поле = бюджет снят (работает env-флаг и потолок позиций), `0` = остановить. Менять может только супер-админ (`PUT /admin/shop/frames`, 0..1000, журнал `SHOP_FRAMES_BUDGET`); остальным — строка только для чтения.

**Таблица магазинов** — строки по реестру коннекторов, а не по базе (магазин, ни разу не снимавшийся, тоже виден). Сейчас в реестре 9 коннекторов Admitad: befree, Эконика, Finn Flare, Gate31, Love Republic, O'STIN, Sela, Спортмастер, The Cultt (`backend/app/shop/connectors/`). Колонки и действия:

- **Сеть** (Admitad; значение `GDESLON` осталось в enum после отказа от сети 29.09 и в CRM подписано «GdeSlon»; `backend/app/models/enums.py`).
- **Магазин** — широкий логотип из сети или буква имени, `connector_key`, внешний id.
- **Размещение** — Shop / Kids / Shop и Kids (`MAIN / KIDS / BOTH`, D-0.19).
- **Статус** — «выключен env» (сильнее CRM) / «не снимался» / «выключен в CRM» / «включён»; ссылка «N узлов ждут категории» на очередь.
- **Последнее снятие** — время, «ошибка снятия», раскрывашка «Статистика» (офферов в фиде, карточек после склейки, новых, обновлено, без изменений, не было в фиде, дублей, мс, исключённые по причинам, несмапленные узлы с примерами, текст ошибки).
- **Товары** — в ленте / без категории / скрыто / распродано, плюс «кадры N / M» (сколько карточек с галереей получили порядок кадров).
- **Фото и выпуск** (D-0.48) — прогресс обработанных кадров «done / total · %», подпись (снятие готовит первые 3 кадра карточки, остальные — прогоном; сколько кадров не скачались после 3 попыток), кнопки «Обработать все фото» / «Остановить» / «Продолжить» (`media-backfill start|stop|resume`; во время прогона страница опрашивает бэк раз в 10 с). Галка **«Выпустить в ленту»** (`ready_for_feed`) — односторонняя: снять нельзя (`409 shop_store_ready_is_one_way`), перед выпуском `confirm` предупреждает, что товары попадут людям в сохранённое и в гардероб, и сколько карточек ещё с необработанными кадрами (поедут с прямыми ссылками на сайт магазина); жёсткого порога готовности нет.
- **Города присутствия** — чипы с «×», «Добавить город» из `GET /geo/cities`; пусто = «везде» (D-0.28).
- **Выключатель** магазина (выключение скрывает все его карточки у всех, журнал `SHOP_STORE_TOGGLED`; тем же действием журналируются правки городов и размещения, выпуск в ленту и start/stop/resume прогона фото, `services/admin_shop_service.py`) и **«Снять фид сейчас»** (ставит снятие в очередь ARQ, `202`, журнал `SHOP_SYNC_REQUESTED`). Строка без снятия (`store_id = null`) править нельзя, только снять.

**«Категории магазинов»** (`ShopCategoryMapPage.vue`) — очередь узлов фида без нашей категории. Фильтры магазина и статуса в query (`?connector_key=&status=`): «Ждут решения» (`PENDING`, по умолчанию), «Из словаря коннектора» (`AUTO`), «Решены вручную» (`MANUAL`), «Не показываем» (`IGNORED`), «Все». Ряд: магазин, путь узла, число товаров, примеры названий, селект атомика по группам (те же, что в пикере Даром, D-44); «Сохранить» → `MANUAL`, «Не показывать» → `IGNORED` (D-0.35). Решение сразу применяется к карточкам узла и подхватывается следующими снятиями; журнал `SHOP_CATEGORY_DECIDED`.

При падении каталога больше чем вдвое за одно снятие оператору уходит Telegram-сигнал `shop_catalog_drop` (раз в сутки на коннектор, §15.18).

### 15.15. Посевные аккаунты (`/seed-accounts`, `/seed-session/:id`; D-86, D-88)

Сервисные профили, от имени которых владелец выкладывает вещи с выездного расхламления. В приложении они помечены как сервисные — скрытая подмена личности отклонена гейтами (`frontend-admin/src/pages/SeedAccountsPage.vue`). Флаг `User.is_seed`; из аналитики посевные исключаются по умолчанию (§15.16).

**Список** — таблица, отсортированная по городу: город, аккаунт (slug, вещей всего, в сделке, завершено), сколько в ленте, статус «Активен / На паузе»; инлайн-форма «Завести аккаунт» (slug 3–40, имя, город из жёсткого списка Москва / Санкт-Петербург / Казань, по умолчанию Казань, био). Действия: **«Войти как»** (недоступно на паузе), «Пауза» / «Снять паузу» (на паузе токен не выдаётся и публиковать нельзя), «Удалить аккаунт» (кнопка только у супер-админа и только без живых сделок; через общий `delete_account`, иначе `409 active_deal_exists`; журнал `SEED_ACCOUNT_DELETED`).

**«Войти как»** выдаёт seed-токен (`POST /admin/seed-accounts/{id}/token`, TTL `SEED_TOKEN_TTL_MIN = 60` мин, журнал `SEED_TOKEN_ISSUED`) и открывает `/seed-session/{id}` в **новой вкладке**; токен и TTL передаются во фрагменте адреса и сразу стираются из него. Живой доступ к аккаунту всегда один: новая выдача вытесняет прежний токен (Valkey-ключ `seed:tok:{user_id}`). Seed-токену закрыты `/admin*`, `/auth*`, `/billing*`, согласия и привязка Telegram, самоудаление `DELETE /users/me`; каждый не-GET запрос пишется в лог `swap.seed` с id модератора (`backend/app/api/deps.py`).

**Сессия посевного** (`SeedSessionPage.vue`) нарочно не похожа на CRM: другой фон, нет бокового меню, имя аккаунта в заголовке вкладки, тикающий таймер до конца часа, по истечении — «Час вышел». Вкладки:

- **«Вещи»** (`components/SeedItemsTab.vue`) — публикация тем же `POST /items`, что с телефона: та же суточная квота, ресайз с EXIF-strip и нейромодерация, никаких привилегий по `is_seed`. Форма зеркалит мобильную: четыре состояния, режим «детский слой» (D-83), автоподсказка по первому фото (D-67, название подставляется только в пустое поле), размер по шкале категории (D-52), поле «Адрес (координаты)» в формате Яндекс.Карт (десятичная точка; правка точки у опубликованной вещи перезаписывает её целиком, B-55). Таблица вещей со статусами как в приложении.
- **«Сделки и чаты»** (`components/SeedDealsTab.vue`) — те же ручки, что в приложении: «Отдать этому» / «Отказать» по заявке, «Я отдала», «Отменить», «Есть проблема» (спор), чат (открытый чат опрашивается раз в 10 с); отмена и спор переспрашиваются `confirm()`, отмена — с предупреждением про штраф рейтинга отдающей.
- **«Профиль»** — имя, «О себе», город (тот же список из трёх), аватар.

У вкладки свой обработчик 401: протухший или вытесненный seed-токен показывает «Сессия закрыта», не трогая сессию CRM в соседней вкладке.

### 15.16. Аналитика (`/analytics/*`, D-60, D-136, D-160)

Раздел только для чтения поверх `analytics_events` и операционных таблиц (`backend/app/api/admin_analytics.py`). Пять вкладок (`frontend-admin/src/components/ui/analyticsNav.ts`). Определения метрик — §19. Обратного поиска «чей это `session_id`» нет и не будет (legal-gate D-60). Учётки CRM (`admin:*`) исключаются из когорт ликвидности, «Себестоимости», «Платных функций» и «Денег» по префиксу телефона, а не по `is_moderator` (D-138; `services/analytics.py`, `money.py`, `paid_analytics.py`, `money_monthly.py`); блок «Люди» на «Обзоре» (`_real_user_conds` в `admin_analytics.py`) исключает модераторов по флагу `is_moderator`.

- **«Обзор»** `/analytics` (`AnalyticsPage.vue`, подзаголовок «Посевные аккаунты везде исключены»): плитки «Ликвидность 72ч · 14 дней» (подсветка по порогу), «DAU сегодня», «Свайпы · 7 дней», «Сделки · 7 дней»; «Всего пользователей», «Регистрации по дням · 14 дней» (МСК), «Платформы» (по последней активности), «Версии приложения» (сборка, бандл OTA или «встроенный», «заходили за 7 дн»; D-161), «Гардероб и примерка» за всё время (примерка вещи, примерка образа, гардероб, собрали образ, платили за примерки), «Откуда пришли» (атрибуция по клику с лендинга, §16.12), «Топ фраз» (utm_term, топ-30), «Бот · подключения и коды входа», графики «Ликвидность по дням активации» и «DAU», таблица «Когорты 72ч: город × день активации», воронки «Вещь: загрузка → вердикт», «Сделка: заявка → передача», «Вход в приложение», «Конверсии-ratio» (SMS → вход, лента → свайп «беру»). Источники: `/summary`, `/audience`, `/funnels`, `/liquidity`, `/bot`.
- **«Платные функции»** `/analytics/paid` (`AnalyticsPaidPage.vue`, D-160) — по кошелькам «Примерка вещи» и «Примерка образа»: люди (упёрлись → купили, сейчас на нуле, до первой покупки), люди по платформам, путь до оплаты за 7 / 30 дней / всё (бесплатное → упёрлись → касса → оплата), пакеты, «Бот · просьбы оплатить» (только iOS).
- **«Себестоимость»** `/analytics/money` (`AnalyticsMoneyPage.vue`, D-136; путь не менялся, «Деньги» — отдельный раздел): чистый расход (потрачено минус получено), в среднем на человека, обязательное на человека (один код входа), сделок за период, постоянные в месяц отдельной плиткой (не делятся на людей), разбивка расхода, таблица по людям, «Что нам стоит каждая фича»; ставки и курс всегда на экране. Фильтры: «Сделки за, дней» (1–365), «Убрать наши номера» (префиксы телефонов), «с посевными».
- **«Образы дня»** `/analytics/looks` (`AnalyticsLooksPage.vue`): лента образов дня за N дней (1–180 в поле) с кадром, подписью-плашкой **в том виде, как её видел человек** (снимок в момент показа, не пересчёт по сегодняшней погоде; «подписи не было», если снимка нет), флагами «собран мимо погоды», «скрыт», «сохранён в лукбук», «кадр без слота …», составом с баллом каждой вещи (порог отбора 30, комфорта 62) и погодой на момент показа. Кадр на своём фото человека не показывается («кадр на своём фото · скрыт», Цель 7 согласия). Опция «с посевными».
- **«Сырые события»** `/analytics/events` (`AnalyticsEventsPage.vue`): поток `analytics_events`, новые сверху, страница 50, фильтр по `event_type` с подсказками (`sms_sent`, `sms_verified`, `feed_loaded`, `swipe_right`, `item_uploaded`, `item_resubmitted`, `item_moderated:*`, `deal_*`, `post_dispute_*`, `tryon_*`, `event_seen`, `client:session_end`, `client:screen_view`, `client:feed_opened`, `client:deck_exhausted`, `client:kids_mode_toggled`, `client:tap`, `client:tryon_viewed`, `client:undo`), колонки время, событие, `item`, `deal`, укороченный `session_id`, разворачиваемые `props`.

`GET /admin/analytics/timeseries` существует, но ни одна страница его не вызывает (`frontend-admin/src/api/analytics.ts` объявляет `getTimeseries`, использований нет).

### 15.17. Деньги (`/money/:tab?`, D-138)

Отдельный раздел (второй пункт меню, чтобы вписывать строку с телефона сразу после ивента) вместо Excel-таблицы «Деньги SWAP»: пять вкладок = пять листов, вкладка — сегмент пути (`frontend-admin/src/pages/MoneyPage.vue`). Вводится только то, что в Excel было ячейками ввода; всё остальное считает бэк (`services/money_tables.py`, `services/money_monthly.py`) и подписывает формулу словами (`explain`). Доступ — любой модератор; CRUD в журнал аудита не пишется.

- **«Сводка»** `/money` (`components/money/SummaryTab.vue`) — главная цифра «часов на одну переданную вещь», блоки привлечения (реклама всего, офлайн-события всего, привлечение всего, пользователь из рекламы и из офлайна в ₽, вещь из офлайна в ₽, дошли до ленты), текущий месяц (постоянные, всего в месяц, активных за месяц, фичи и всё на одного активного), единственное поле ввода «Готовы вложить всего, ₽» и срок жизни. Месяц по умолчанию — последний завершённый по Москве.
- **«Реклама и офлайн»** `/money/acquisition` — строки: дата, канал (VK таргет / Telegram посев / Другая реклама / Офлайн-событие), название, деньгами ₽, часов, пришло пользователей, дошли до ленты, привезли вещей, комментарий; ₽ за пользователя и за вещь считает бэк; свод «По каналам».
- **«Постоянные»** `/money/fixed` — что, как часто (ежемесячно / ежегодно), сумма; «в месяц» — производная (годовые ÷ 12).
- **«Фичи»** `/money/features` — помесячная сетка без ввода: расход ₽ (под тумблером — вызовов, на одного активного, доля), активные за месяц, «Образ дня: рендеров для тех, кто не заходил», «Упёрлись в лимит (человек)»; месяцы до инструментовки — «≈ оценка» или «нет данных до …».
- **«Часы»** `/money/hours` — дата, что делали («Выезд за вещами», «Своп / событие», «Съёмка и выкладка», «Модерация», «Передачи и переписка», «Другое»; `frontend-admin/src/lib/money.ts`), часов, вещей привезли, выложили, «передано за 14 дней», часов на переданную; строки, у которых срок вышел, а поле пустое, закреплены сверху с «● Пора заполнить» и дают бейдж на пункте меню; свод «По месяцам».

У трёх таблиц ввода есть кнопка CSV (BOM, `;`, CRLF, экранирование формул) — `…/export.csv`.

### 15.18. Уведомления в Telegram (`/notify-targets`, D-88)

`NotifyTargetsPage.vue`: кому уходят служебные сигналы. Нужны потому, что у посевного аккаунта нет ни устройства, ни сокета, а заявку на его вещь надо успеть принять. Закрытый список событий (`backend/app/services/ops_notify.py`): «Хотят забрать» по вещи посевного (с дедлайном ответа по МСК), новое сообщение в сделке посевного, спор по сделке посевного, новая заявка на выезд D-78 (номер обращения и объём, без имени, телефона и города), просел каталог магазина Shop, тест. В текст не попадает ни байта ПД (Telegram — зарубежный сервис). Без включённого бота не уходит ничего. Посевные события гасит рубильник `SEED_NOTIFY_ENABLED` (дефолт `false`); он же включает рассылку по таблице адресатов: при `false` цели не резолвятся вовсе, и остальные сигналы (вывоз, Shop, тест) уходят только в env-чат `TG_OPS_CHAT_ID`; при `true` — по включённым целям с потолком `SEED_NOTIFY_PER_MIN = 6` в минуту на цель, а без целей — фолбэк в тот же env-чат (`services/ops_notify.py::send`, `backend/app/core/config.py`).

- Таблица адресатов: кто, канал, последняя доставка (недоставка пишется в цель и видна здесь), «Выключить/Включить», «Убрать» (только супер-админ, журнал `NOTIFY_TARGET_DELETED`, последнего включённого убрать нельзя — `409 notify_target_last_one`).
- «Добавить получателя» — поиск среди людей с живой привязкой бота; добавить можно только модератора. Адресат-модератор резолвится в чат на каждой отправке и отпадает, если потерял `is_moderator`, согласие на Telegram или привязку. Второй тип цели — служебный чат (`CHAT`) — в модели есть, но из CRM его не завести: ручка создания принимает только `user_id` (`backend/app/schemas/admin.py`, `OpsNotifyTargetCreate`).
- «Отправить тест» — сообщение по всем включённым целям (при `SEED_NOTIFY_ENABLED=false` — только в env-чат), тост с числом отправленных.

### 15.19. Ручки без экрана

Эти `/admin`-ручки есть, но интерфейса в CRM у них нет — только curl с bearer'ом сессии:

- `POST /admin/billing/adjust` — ручная коррекция кошелька кредитов примерки по обращению (супер-админ, `amount` −1000..1000, `ticket` 3–64 для идемпотентности, журнал `BILLING_ADJUST`; §9).
- `GET /admin/logs/services` и `GET /admin/logs/dump` — метки и скачиваемый дамп логов Loki за период (по умолчанию последний час), только супер-админ, потому что Loki отдаёт логи всех контейнеров хоста (`backend/app/api/ops.py`, D-74, R-42).
- `GET /admin/analytics/timeseries` (§15.16).
- `GET /health/deep` (не `/admin`) отдаёт модератору подробные проверки и балансы провайдеров, остальным — только `ok/degraded` (`backend/app/api/ops.py`).

### 15.20. Чего в CRM нет

- **Экрана журнала аудита** и ручки его чтения (§15.3).
- **Ручного начисления или списания баллов** и отдельной админ-`DEBIT`-операции. Баллы двигаются в CRM только как следствие вердиктов (спор, пост-спор `FRAUD_CONFIRMED`, снятие вещи с `RELEASE`) и через промокоды. `billing/adjust` работает с кредитами примерки, не с баллами, и экрана не имеет.
- **Правки цены вещи** задним числом: «Вердикты нейронки» только читают.
- **Деанонимизации `session_id`** и обратного поиска человека по событию аналитики.
- **Управления флагом `is_moderator` у обычных аккаунтов.** Из интерфейса новый модератор появляется только через инвайт (учётка `admin:{login}`); флаг у телефонного аккаунта и `ADMIN_USER_ID` задаются в БД и конфиге.
- **Смены пароля оператором самому себе** и удаления учётки оператора (только отключение и сброс).
- **«Выкинуть насовсем»** — бан отнимает действия, не вход; блокировки входа по `token_version` из CRM нет (`backend/app/services/admin_user_service.py`).
- **Заказов, корзины и выручки Shop** — магазины в CRM это фиды, выпуск и категории; покупка идёт на сайте магазина (§3).
- **Сообщений пользователю при предупреждении по жалобе** (`WARNED` только закрывает жалобу) и массовых рассылок.
- **Вебсокета** — списки обновляются по кнопке «Обновить» или перезагрузкой; исключения — опрос раз в 10 с прогресса обработки фото магазина (`ShopStoresPage.vue`) и открытого чата сделки в сессии посевного (`SeedDealsTab.vue`).

### 15.21. Явное закрытие частых галлюцинаций

- **Вход в CRM — не только общий пароль.** Супер-админ входит общим паролем `ADMIN_PASSWORD` (и ключом, если заведён), остальные операторы — по именным учёткам из инвайтов с обязательным passkey (D-87, D-139).
- **Basic-auth перед админкой нет** — ни в `frontend-admin/nginx.conf`, ни в Dockerfile.
- **Роль модератора не хранится в токене** и не выдаётся из интерфейса; супер-админ определяется равенством `ADMIN_USER_ID`, а не отдельным флагом в БД.
- **Промокоды видит и выпускает только супер-админ**, несмотря на комментарий в `router.ts`.
- **Токен инвайта и seed-токен никогда не идут в пути или query** — только во фрагменте адреса (и в теле POST для инвайта).
- **«Деньги» ≠ «Себестоимость».** «Деньги» (`/money`, D-138) — ввод расходов и часов; «Себестоимость» (`/analytics/money`, D-136) — расчёт стоимости пользователя. Путь `/analytics/money` подписан «Себестоимость».
- **Страницы «Логи» в CRM нет** — дамп Loki только ручкой.
- **Раздел «Магазины» не зависит от `SHOP_FEED_ENABLED`** и не показывает покупки: заказов в Shop нет.

## 16. Лендинг, раздача, foreign-edge

Лендинг — независимый проект `frontend-landing/`: Vue 3 SPA на Vite, pnpm, статика через nginx, домен `https://swapswap.ru` (константа `ORIGIN` в `frontend-landing/src/router.ts`). С 2026-09-28 главная подаёт продукт Shop-first (источник правды по текстам — `docs/positioning.md`), прежний лендинг линии Даром переехал на `/darom`. Задачи лендинга: объяснить продукт, увести в сторы (APK — запасной путь для Android без Google-сервисов), принять заявку на вывоз вещей, продать пакеты примерок через ЮKassa, принять реферальную ссылку, держать публичные юр-документы и страницу удаления аккаунта. Типов с бэком лендинг не делит (CLAUDE.md, «No shared package»).

### 16.1. Сборка, раздача, переменные

- **Зависимости рантайма** — только `vue` и `vue-router`; шрифты `@fontsource/unbounded` (700, 800), `@fontsource/golos-text` (400–700), `@fontsource/pangolin` (рукописные подписи главной) упакованы в сборку, без CDN (`frontend-landing/package.json`, `frontend-landing/src/main.ts`). QR реферальной страницы рисует собственный генератор `src/lib/qr.ts` (байтовый режим, уровень M, версии 1–10), чтобы не заводить OSS-зависимость. Автотестов в лендинге нет (`src/lib/acquisition.ts`, комментарий в конце).
- **Сборка** `pnpm build` = `vue-tsc --noEmit && vite build`, dev-порт `5173` (`frontend-landing/vite.config.ts`). Плагины Vite: `swap-main-seo` подставляет SEO главной в метки `__SEO_*__` в `index.html` из `MAIN_SEO` и падает на спецсимволах HTML/JSON или неизвестной метке; `swap-hero-preload` вставляет скрипт прелоада AVIF-картинки героя только на пути новой главной.
- **Раздача**: `frontend-landing/Dockerfile` (`node:22-alpine` + `pnpm@9` → `nginx:1.27-alpine`, healthcheck на `127.0.0.1:80`). `frontend-landing/nginx.conf`: SPA-фолбэк `try_files … /index.html`, `/assets/` на год, `index.html` — `no-cache`, `Referrer-Policy: strict-origin-when-cross-origin` везде, `X-Robots-Tag: noindex, nofollow` на `/i/*` (через `map $request_uri`). CSP у лендинга нет. `frontend-landing/vercel.json` повторяет то же для Vercel (rewrites на `index.html`, те же заголовки); путь деплоя прода — Coolify (CLAUDE.md).
- **Загрузочный кадр**: вордмарк SWAP SWAP нарисован прямо в `index.html` (`#boot`) инлайн-сабсетом Unbounded из четырёх глифов (868 байт); Vue монтируется после `router.isReady()` и тогда же шлёт событие `swap:mounted`, отпускающее отложенные счётчики (`frontend-landing/index.html`, `src/main.ts`).

**Переменные сборки.** Все `VITE_*` Vite вшивает в бандл при сборке, поэтому в Coolify это Build Variables, а смена значения требует пересборки. В Dockerfile каждая объявлена `ARG`/`ENV`. Реальные значения живут в Coolify и из репозитория не видны; ниже — поведение кода.

| Переменная | Фолбэк в коде | Что делает | Файл |
|---|---|---|---|
| `VITE_API_BASE` | `http://localhost:8000` (и `ARG` по умолчанию в Dockerfile) | База API для всех запросов лендинга | `src/lib/api.ts` |
| `VITE_GOOGLE_PLAY_URL` | пусто → «Скоро в Google Play» | Ссылка на Play; кнопки собирают её через `playUrl()` с `referrer=` | `src/lib/stores.ts` |
| `VITE_APP_STORE_URL` | пусто → «Скоро в App Store» | Ссылка на App Store, меток не несёт | `src/lib/stores.ts` |
| `VITE_RUSTORE_URL` | пусто → бейджа нет вовсе | Бейдж RuStore появляется только при заданной ссылке (карточки RuStore у проекта нет) | `src/lib/stores.ts` |
| `VITE_APK_URL` | `'#'` → `APK_READY = false`, кнопки APK неактивны | Прямая ссылка на подписанный APK | `src/lib/apk.ts` |
| `VITE_APK_VERSION` | `'1.0'` | Подпись версии APK | `src/lib/apk.ts` |
| `VITE_APK_BUILD_DATE` | `'—'` | Подпись даты сборки | `src/lib/apk.ts` |
| `VITE_APK_SHA256` | пусто → строка хэша скрыта | SHA-256 APK для проверки сайдлоада (QS-M11) | `src/lib/apk.ts` |
| `VITE_SMARTCAPTCHA_CLIENT_KEY` | пусто → виджета нет, форма вывоза уходит с `captcha_unavailable: true` | Клиентский ключ Яндекс SmartCaptcha; сам скрипт `https://smartcaptcha.yandexcloud.net/captcha.js` грузит `src/components/YandexCaptcha.vue` (ключ получает пропом) | `src/components/PickupRequestForm.vue`, `src/pages/ReferralInvitePage.vue` |

`VITE_PICKUP_REQUEST_URL` из прежней версии больше нигде не читается: заявка на вывоз — собственная форма (§16.9). Комментарии в `src/lib/api.ts` и `.env.example` («лендинг ходит только в публичные legal-ручки, без ПД и авторизации») устарели: лендинг отправляет заявки с телефоном, реферальные номера и входит по SMS-коду в кассе.

**APK в репозитории.** Подписанный APK лежит в `frontend-landing/public/swap.apk` (69,4 МБ, закоммичен намеренно, исключение `!public/swap.apk` в `frontend-landing/.gitignore`) и раздаётся nginx как `https://swapswap.ru/swap.apk`. Последний раз файл менялся коммитом `9d44e38` от 2026-07-29 «APK v0.1.0(3)» (`git log -- frontend-landing/public/swap.apk`).

Прочие файлы `public/`: `robots.txt` (`Allow: /` + sitemap), `sitemap.xml`, `app-ads.txt` (список рекламных селлеров, добавлен 2026-09-29), `og-cover-2026-09.jpg` (OG новой главной), `og-cover-2026-08.png` (OG `/darom`), иконки.

### 16.2. Маршруты и SEO (`frontend-landing/src/router.ts`)

История — `createWebHistory` (чистые пути нужны Google Play для политики и страницы удаления). Значения ниже — при текущем `NEW_HOME_RELEASE = true` (§16.3).

| Путь | Страница | Заголовок / мета |
|---|---|---|
| `/` | `pages/HomePage.vue` — новая главная Shop-first, в основном бандле | `meta.chrome = 'zine'` (своя шапка и подвал); title/description из `index.html` |
| `/darom` | `pages/DaromPage.vue` — прежний лендинг «Отдай, что не носишь», отдельный чанк | title «Отдать одежду даром: как работает SWAP Даром · SWAPSWAP», description из `SEO.darom` |
| `/legal/:slug` | `pages/LegalPage.vue` | `beforeEnter` пускает только известные slug (`isLegalSlug`), остальное → `/`; title = название документа |
| `/delete-account` | `pages/DeleteAccountPage.vue` | «Удаление аккаунта и данных» |
| `/open` | `pages/OpenAppPage.vue` | «Открыть приложение» (мост из Telegram-бота, §16.6) |
| `/get` | `pages/GetAppPage.vue` | «Скачать приложение» (приземление QR, §16.6) |
| `/pricing` | `pages/PricingPage.vue` | «Цены» (§16.7) |
| `/pay` | `pages/PayPage.vue` | «Пакеты примерок» (§16.7) |
| `/pay/success` | `pages/PaySuccessPage.vue` | «Оплата» — `return_url` ЮKassa (`BILLING_RETURN_URL = https://swapswap.ru/pay/success`, `backend/app/core/config.py`) |
| `/zaberem` | `pages/PickupLandingPage.vue` | «Заберём вещи» — посадочная под Директ на вывоз (§16.9) |
| `/i/:token` | `pages/ReferralInvitePage.vue` | «Приглашение», `robots: noindex, nofollow` (§16.8); стоит выше catch-all |
| `/oferta` | редирект → `/legal/oferta` | короткий адрес для чеков и писем |
| `/:pathMatch(.*)*` | редирект → `/` | всё прочее, в том числе `/faq`, `/privacy`, `/download` |

`router.afterEach` на каждом переходе: `document.title` = `«{title} · SWAPSWAP»` (разделитель «·», не тире) или заголовок из `index.html`; ставит и снимает `<meta name="robots">` по `meta.robots`; `link[rel=canonical]` = `https://swapswap.ru{путь}` (для noindex-страниц — главная); `meta[name=description]` по маршруту (`routeDescription`: отдельные тексты для `/legal/*`, второго лендинга, `/delete-account`, `/pricing`, `/pay*`, `/zaberem`); `og:url`; со второй навигации досылает просмотр в Метрику и VK (первую считают сниппеты `index.html`, повтор давал два PageView). `scrollBehavior`: при хэше — к элементу с отступом 92 px на zine-страницах и 84 px на остальных, с учётом `prefers-reduced-motion`.

**Статический SEO** (`frontend-landing/index.html`): `title`, `description`, OG-теги (`og:title`, `og:description`, `og:image` 1200×630, `og:locale ru_RU`, `twitter:card`) и два JSON-LD — `MobileApplication` (Android, iOS, цена 0 RUB) и `Organization` (контакт `support@swapswap.ru`) — одинаковы для всех адресов, потому что мессенджеры JS не выполняют. `FAQPage` JSON-LD вставляют сами секции FAQ из того же массива, что на экране (`HomeFaq.vue`, `FaqSection.vue`, `PickupLandingPage.vue`; на `/zaberem` разметка снимается при уходе). `yandex-verification` в `<head>`.

`public/sitemap.xml` содержит `/`, `/darom`, `/zaberem`, `/legal/privacy`, `/legal/tos`, `/legal/community-rules`, `/legal/pd-consent`, `/delete-account`; `/pricing`, `/legal/recsys` и `/legal/oferta` в нём нет.

### 16.3. Два лендинга и флаг `NEW_HOME_RELEASE`

`frontend-landing/src/lib/homeRelease.ts`:

- `NEW_HOME_RELEASE = true` — включено 2026-09-28 вместе с OTA Shop в мобилке (`SHOP_FEED_RELEASE = true` в `mobile/src/lib/shopFeed.ts`). Это константа в коде, не env: переключение = правка файла и пересборка.
- `NEW_HOME_PATH = '/'`, `DAROM_PATH = '/darom'` (при `false` было бы наоборот, а новый лендинг на `/darom` был бы закрыт `noindex`).
- `SEO.newHome`: title «Приложение для выбора одежды: магазины и даром | SWAPSWAP», description «Одежда из магазинов, детское и вещи даром в одной ленте. Свайпай, собирай образы и примеряй до покупки. Бесплатное приложение для Android и iPhone.», og:title «Шкаф полный, а надеть нечего? Свайпни это.», og:description «Тиндер для твоего гардероба: одежда из магазинов и даром, образы и примерка до покупки. Бесплатно.», og:image `https://swapswap.ru/og-cover-2026-09.jpg`.
- `SEO.darom`: title «Отдать одежду даром: бесплатное приложение SWAPSWAP», og:title «Отдай, что не носишь. Забери, что понравится», og:image `og-cover-2026-08.png`.
- Правила текстов в том же файле: «Тиндер» только в `og:description` (не в `<title>`), без «рядом», «сосед», «в твоём районе» и длинного тире, без кавычек, угловых скобок и амперсандов.
- `MAIN_SEO` — SEO страницы, стоящей на `/`; его берёт плагин `swap-main-seo`.

От флага зависят: какая страница на `/`, какой чанк в основном бандле, SEO `index.html`, прелоад героя, якоря и ссылка «Скачать» в общей шапке, ссылка «Как работает SWAP Даром» в подвале новой главной, где играет сплэш (`SplashScreen` показывается только при прямом заходе на путь своей страницы, при переходе изнутри сайта не повторяется).

`App.vue` рисует `HomeHeader` / `HomeFooter` для маршрутов с `meta.chrome = 'zine'` (только новая главная) и `SiteHeader` / `SiteFooter` для остальных, включая `/darom` (`frontend-landing/src/App.vue`).

### 16.4. Новая главная Shop-first (`/`, `components/home/`)

Концепт владельца 2026-09-26 (Claude Design), порядок секций в `frontend-landing/src/pages/HomePage.vue`:

1. **`SplashScreen`** — бренд-момент первого захода.
2. **`HomeHero`** (`#top`) — кикер «Тиндер для твоего гардероба ♥», H1 «Шкаф полный, а надеть нечего? Свайпни это.», лид «Шопинг в приложении, которое знает твой вкус. Свайпай, собирай образы до покупки, а то, что не носишь, отдавай другим.», кнопка **«Скачать»** (`useDownload('hero')`, §16.6), подпись «Бесплатно · Android и iPhone».
3. **`HomeTapes`** — декоративные бегущие ленты: слова «одежда, обувь, сумки, аксессуары, детское, даром» и штампы «ХОЧУ ♥ / МИМО ✕» (`aria-hidden`).
4. **`HomeFeeds`** (`#feeds`) — «Три ленты в одном приложении», «Переключаются тапом по заголовку»: карточки SWAP Shop («Женская одежда из магазинов. Выбираешь размер и покупаешь на сайте магазина по его цене.»), SWAP Kids («Детское из тех же магазинов, для девочек и мальчиков»), SWAP Даром («Вещи от людей, бесплатно. Здесь же кнопка «Отдать»…»). Цены и названия на карточках — иллюстрация.
5. **`HomeHow`** (`#how`) — «Как устроен SWAP»: 1 «Выбираешь сердцем, а не фильтрами» (с мини-лентой `PhoneFeed`), 2 «Примеряешь до покупки» (положить вещь из магазина в гардероб и собрать образ), 3 «Отпускаешь то, что не носишь» (вещь уходит бесплатно, «тебе за это баллы»).
6. **`HomeManifesto`** (`#why`) — «Вещь заслуживает, чтобы её носили».
7. **`HomeCities`** — фото набережной Казани с подписью «Москва · Санкт-Петербург · Казань». Приложение при этом принимает 31 город (`backend/app/services/geo.py`, `docs/positioning.md` §2).
8. **`HomeFaq`** (`#faq`) — «Что обычно спрашивают», 6 вопросов: что такое SWAP, это бесплатно (платная только примерка, в Shop цена магазина), как работают баллы (не деньги, не покупаются, за покупки в магазинах не начисляются), как забрать вещь даром, что можно отдать (бельё и носки не принимаем), как работает примерка; `FAQPage` JSON-LD из того же массива.
9. **`HomeCta`** (`#download`) — финальный экран «Оставь в шкафу только любимое» (§16.6).

`HomeHeader`: лого (наверх), якоря «Ленты / Как / Зачем / Вопросы», кнопка «Скачать» (`useDownload`). `HomeFooter`: «Как работает SWAP Даром» → `/darom`, юр-документы из `FOOTER_DOC_LIST`, «Цены», «Удалить аккаунт», соцсети с подписями, сноски, «© 2026 SWAPSWAP · 18+ · Данные хранятся в России, 152-ФЗ».

Картинки героини и сцен — локальные ассеты `src/assets/art/` (манифест `art.json`, AVIF + WebP, компонент `components/home/ArtImage.vue`); сторонних хостов для картинок у страницы нет (комментарий в `index.html`).

### 16.5. Прежний лендинг `/darom` («Отдай, что не носишь»)

Для кампаний линии Даром (`docs/positioning.md` §4). Порядок в `frontend-landing/src/pages/DaromPage.vue`: `SplashScreen` → `HeroSection` (H1 «Отдай, что не носишь Забери, что понравится» — в разметке без точки между частями; с точкой это `og:title` из `SEO.darom`; кнопка «Скачать приложение» → `#download`) → `StepsSection` (`#how`: «Выбери, что нравится», «Договорись о встрече», «Вещь за баллы», «Выложи хорошее») → `PointsSection` (`#points`) → `PickupSection` («Заберём и выложим сами», кнопка «Оставить заявку» открывает `PickupRequestModal`, §16.9) → `WardrobeSection` («Свой гардероб в телефоне», примерка слита с гардеробом) → `InstallSection` (`#install`) → `FaqSection` (`#faq`) → `CtaSection` (`#download`) → `MarqueeStrip` (reverse, слова из `src/data/marquee.ts`). Фикс-док «Скачать» внизу экрана убран 2026-08-27.

- **`PointsSection`** — четыре правила («Отдала вещь - получила баллы», «Взяла вещь - списались баллы», «Баллы кончились - время отдать самой», «Баллы нельзя купить, продать или перевести») и «кошелёк» с count-up: «Бонус за старт +20», «Отдала пальто +15», «Взяла кофту −7» = 28; `aria-label` и подпись «20 дарим на старте» с ними согласованы. Бонус захардкожен и обязан совпадать с `SIGNUP_BONUS_POINTS = 20` (§5, D-01 амендмент 2; комментарий в `src/components/PointsSection.vue`). Цифры «кофта даёт 7 баллов, почти новое пальто - 15» — иллюстрация, канон цены — §5.
- **`FaqSection`** — 5 вопросов: как проходит встреча, не негигиенично ли, если вещь хуже, чем на фото, правда бесплатно, если нечего отдать; `FAQPage` JSON-LD из того же массива.
- **`InstallSection`** (`#install`) — «Скачивай там, где удобнее». Режим `storeFirst = ANY_STORE_READY && !?from=update`: при живом сторе показываются только живые бейджи (остальные строкой «Скоро - и в …»), APK уходит в свёрнутый `<details id="apk">` «Android без Google Play? Поставить APK напрямую»; без живых сторов — прежняя APK-панель и строка «Сторы на модерации - рабочий способ прямо сейчас: APK напрямую →». В APK-блоке: баннер «Вышло обновление…» при `?from=update`, «Скачать APK», версия и дата сборки, SHA-256 (если задан), четыре шага `InstallSteps.vue`. Строки согласия (Политика и Соглашение открываются `LegalModal`) и разрешений («только камеру, фото и геолокацию… Данные хранятся в России, 152-ФЗ»). Десктопный QR → `/get` (`QrGetCode placement="install"`). Цель `install_view` (§16.12).
- **`CtaSection`** (`#download`) — «Твой шкаф скажет спасибо»: «Скачать в Google Play» (или «Скачать APK», если Play не задан, или «Скоро будет доступно»), «Скачать в App Store» / «Скоро…», строка «Android без Google Play» с APK, микрокопия платформ и 18+.

Общая шапка `SiteHeader` на `/darom` ведёт якорями «Как это работает / Баллы / Вопросы» на саму страницу, на остальных подстраницах — «Ленты / Как / Зачем / Вопросы» на главную; кнопка «Скачать» → `{база}#download`; соцсети иконками. На `/zaberem` шапка без навигации, соцсетей и «Скачать» (одно целевое действие). `SiteFooter`: юр-документы, «Цены», «Удаление аккаунта», строка «Казань · дальше едем», сноски соцсетей, «© 2026 SWAPSWAP · 18+» (`src/components/SiteHeader.vue`, `src/components/SiteFooter.vue`).

### 16.6. Сторы, APK, QR, `/get`, `/open`

**Источник ссылок** — `frontend-landing/src/lib/stores.ts`: `GOOGLE_PLAY_URL` / `GOOGLE_PLAY_READY`, `APP_STORE_URL` / `APP_STORE_READY`, массив `STORES` (Google Play и App Store всегда, RuStore только при заданном env) с целью Метрики у каждого бейджа, `ANY_STORE_READY`. Google Play в проде с 2026-08-31 (`ru.swap.app`, комментарий в `stores.ts`).

- **`playUrl(context)`** — единственная точка сборки Play-ссылки: к ссылке `play.google.com` дописывается `referrer=<urlencoded utm_*>` из моста визита (если владелец уже разметил ссылку руками или хост не Play — ссылка как есть). Пустой мост → `utm_source=swapswap.ru&utm_medium=referral&utm_campaign={context}`, где `context` ∈ `cta | install | get | invite | hero`. Символы `& = #` в значениях заменяются пробелом. Токен реферальной ссылки в `referrer` не попадает (мост наполняется только из query). App Store меток не несёт (`src/lib/acquisition.ts`, `buildReferrer`).
- **`useDownload(context)`** (`src/lib/useDownload.ts`) — кнопка «Скачать» в шапке и герое новой главной: Android и живой Play → сразу Play; iOS/iPadOS и живой App Store → App Store; иначе (десктоп, стор своей ОС не прописан) → плавный скролл к `#download` (отступ 71 px). Платформа — `detectPlatform()` по userAgent, iPadOS отличается от Mac по `maxTouchPoints > 1` (`src/lib/device.ts`).
- **`HomeCta`** (`#download` новой главной): «Скачать в Google Play» (или «Скачать для Android» с прямым APK, если Play не задан, или неактивное «Скоро в Google Play»), «Скачать в App Store» / «Скоро в App Store», строка «Android без Google Play - скачай APK напрямую» (когда заданы и Play, и APK), на десктопе QR «Наведи камеру телефона на код» (ассет `src/assets/qr-get-cta.svg`), микрокопия «Бесплатно · Android и iPhone · 18+» со ссылками на Политику и Соглашение в `LegalModal`. Цель `install_view`, когда секция поднялась выше 3/4 экрана и простояла секунду.
- **QR «с компа на телефон»** (`src/components/QrGetCode.vue`, `HomeCta.vue`): статичные SVG `src/assets/qr-get-install.svg` и `qr-get-cta.svg` ведут на `/get` с разными `utm_content`; на телефонах и планшетах QR не рендерятся.
- **`/get`** (`src/pages/GetAppPage.vue`): сразу шлёт клик в мост (`get_android`, `get_ios`, `get_desktop`); iOS с живым App Store → цель `download_app_store` и `location.replace` в стор через 400 мс (плюс видимая кнопка); Android с живым Play → то же в Play (`playUrl('get')`); телефон без живого стора → `/#download`; десктоп → объяснение и путь к установке.
- **`/open`** (`src/pages/OpenAppPage.vue`): мост «из Telegram-бота в приложение» — Telegram не пускает схему `swap://` в inline-кнопки. Страница сразу делает `location.href = 'swap://'`, через 1,2 с без перехода показывает «Ничего не произошло? … скачать приложение» → `/#download`. Бот ведёт сюда по `APP_OPEN_URL = https://swapswap.ru/open` (`backend/app/core/config.py`).
- **`?from=update`** (`isUpdateVisit()` в `src/lib/apk.ts`) — лендинг умеет показывать баннер обновления APK, но в текущем коде мобилки и бэка ссылок с этим параметром нет: плашка «Вышла новая версия» ведёт в стор (`APP_UPDATE_ANDROID_URL` / `APP_UPDATE_IOS_URL`, фолбэк `ANDROID_APK_URL`, затем дефолты `https://play.google.com/store/apps/details?id=ru.swap.app` и `https://apps.apple.com/app/id6793574252` в `backend/app/api/app_version.py`).

### 16.7. Цены и касса: `/pricing`, `/pay`, `/pay/success` (D-55)

Касса продаёт только кредиты примерки в двух независимых кошельках: «Примерка вещи» (`tryon`) и «Примерка образа» (`look`) (§9). Прайс на лендинге не хардкодится: единственный источник — публичный `GET /billing/products` (`enabled`, `products[{key, credits, price_rub, wallet}]`, `free_tryon_credits`, `free_look_credits`), за ним конфиг бэка, который `scripts/check_prices.py` сверяет с офертой (`src/lib/billing.ts`, CLAUDE.md).

- **`/pricing`** (`src/pages/PricingPage.vue`) — публичная витрина без входа (требование ЮKassa): «Цены», разделы «Примерка вещи», «Примерка образа», «Условия», «Возврат», «Продавец услуги» с реквизитами ИП и ссылкой на `/legal/oferta`.
- **`/pay`** (`src/pages/PayPage.vue`) — три шага в одной колонке: телефон (`+7` и 10 цифр) → код (`POST /auth/request-code`, `POST /auth/verify` — те же ручки, что в приложении) → пакеты. До входа показывается публичный прайс. Новый пользователь или ещё не давший согласия получает «Сначала заверши регистрацию в приложении SWAPSWAP», удалённый — «Восстанови его в приложении». Access-токен кладётся в `sessionStorage` `swap_pay_token` только на время оплаты, refresh лендингу не нужен. При `enabled` — баланс обоих кошельков, пакеты по кошелькам, цена за штуку, кнопка «Оплатить через ЮKassa» → `POST /billing/payments {product_key, channel: 'landing'}` → переход на `confirmation_url` (карта или СБП на странице ЮKassa); под кнопкой — принятие оферты и «Чек по НПД придёт на номер учётной записи». Реквизиты продавца видны до оплаты.
- **`/pay/success`** (`src/pages/PaySuccessPage.vue`) — `return_url`: раз в 2 с опрашивает `GET /billing/balance`, ждёт прироста суммы кошельков, не больше 30 опросов (~60 с); состояния «Примерки зачислены ✅» / «Ждём подтверждение оплаты…» / «Оплата обрабатывается» (без токена — честный текст, что зачисление идёт по вебхуку).
- Реквизиты ИП — одно место на весь лендинг, `src/lib/merchant.ts` (ручное зеркало §2 Политики и §1.1 оферты). Физический адрес для претензий не публикуется (`address: ''`, вместо него «претензии — на указанный e-mail; почтовый адрес по письменному запросу»); в комментарии зафиксирован риск по ЗоЗПП.
- Касса по умолчанию выключена (`BILLING_ENABLED` off, §9); на iOS в приложении кассы нет (Apple 3.1.1), лендинговая `/pay` от платформы не зависит.

### 16.8. Реферальная страница `/i/:token` (D-132)

`frontend-landing/src/pages/ReferralInvitePage.vue`, спека — `docs/architecture/referral-spec.md`, ручки — §17.16.

- При открытии — `GET /referrals/resolve/{token}`: невалидная → «Ссылка не работает» и «На главную»; сетевой сбой не считается невалидной ссылкой (токен всё равно проверит `claim-phone`).
- Валидная: «Тебя пригласили в SWAP» и лид про вещи даром. Имени пригласившей на странице нет (бэк его не отдаёт).
- **Телефон** — форма «Твой номер» (мягкая проверка 11–15 цифр), honeypot, SmartCaptcha (если задан ключ), подпись «Нажимая «Дальше», подтверждаю, что это мой номер, и соглашаюсь с политикой обработки персональных данных для участия в реферальной программе SWAP» — текст утверждён владельцем 2026-09-02, ссылка открывает Политику в `LegalModal`. `POST /referrals/claim-phone` → «Номер запомнили. Осталось поставить приложение и войти по этому же номеру», цель скачивания и автопереход в стор своей ОС через 500 мс плюс видимая кнопка «Открыть Google Play / App Store»; для Android без Play — «Нет Google Play? Скачать APK напрямую» → `/#download`. При сбое капчи или отправки появляется «Пропустить и просто установить приложение».
- **Десктоп** формы не получает: только QR с этой же ссылкой (генерирует `src/lib/qr.ts`), номер вводят на телефоне.
- SMS страница не отправляет. Ответ `claim-phone` одинаков на всех исходах (honeypot, чужой или исчерпанный токен, номер уже в SWAP, пустой `REFERRAL_PHONE_HMAC_KEY` — во всех случаях заявка просто не пишется). При включённой капче запрос без токена отклоняется `captcha_failed`: послабления «виджет не загрузился», как у заявки на вывоз, здесь нет (`backend/app/api/referrals.py`). Награда `REFERRAL_REWARD_POINTS = 0` по умолчанию (§5).
- Приватность: страница `noindex, nofollow` (роутер, nginx, vercel), canonical на главную; в Метрику и VK уходит обезличенный адрес `https://swapswap.ru/i/` без токена — и в первом хите (`window.__swapAnalyticsUrl` в `index.html`), и в SPA-переходах (`analyticsUrl()` в `src/lib/analytics.ts`); noscript-пиксели с `referrerpolicy="origin"`.

### 16.9. Заявка на вывоз вещей: модалка и `/zaberem` (D-78)

Одна форма на весь лендинг — `frontend-landing/src/components/PickupRequestForm.vue`; живёт в модалке `PickupRequestModal.vue` (из `PickupSection` на `/darom`, `source='modal'`) и на посадочной `/zaberem` (`source='landing'`). В CRM заявки разбираются в §15.11, ручка — §17.18.

- Поля: «Как тебя зовут», «Телефон», «Сколько примерно вещей» (До 5 / 6-15 / Больше 15), под раскрывашкой «Добавить место и комментарий» — «Место или метро» и «Ещё что-то важное». Город полем не спрашивается: форма всегда отправляет `city: 'Казань'`. Юр-сноска: 18+, право распоряжаться вещами, основание обработки и ссылка на Политику.
- Защита: honeypot `hp_website`, `form_open_ms` (заполненный honeypot или отправка быстрее `_MIN_FORM_MS = 3000` мс — тихий дроп: бот получает 201 с правдоподобным номером обращения, `backend/app/api/pickup.py`), SmartCaptcha; если виджет не загрузился или ключа нет — `captcha_unavailable: true`, и сервер режет квоту жёстче. Серверные лимиты: 1 отправка за 300 с с IP, 3 в сутки с IP, 1 в час с IP без капчи, 200 в сутки глобально и 20 без капчи; повтор с того же номера в течение `PICKUP_DEDUP_HOURS = 24` — тихий 201; капча проверяется при `CAPTCHA_ENABLED` (дефолт `false`) (`backend/app/core/config.py`).
- С формой уходят ClientID Метрики (`ym_client_id`, запрашивается заранее, таймаут 1,5 с) и метки моста `utm_*`, `click_id`, `click_id_kind` (`src/lib/api.ts`). По ClientID бэк может сам выгрузить офлайн-конверсию в Метрику (D-84): `METRIKA_OFFLINE_CONVERSIONS_ENABLED` (дефолт `false`), цель `METRIKA_CONVERSION_TARGET = "pickup_request_server"`, не старше `METRIKA_CONVERSION_MAX_AGE_DAYS = 18`.
- Цели: `pickup_form_start` / `pickup_form_start_zaberem` на первом вводе (один раз за жизнь формы), `pickup_request` / `pickup_request_zaberem` после принятия заявки — ровно одна цель своего входа, не пара.
- Оператору уходит Telegram-сигнал без ПД (номер обращения и объём, §15.18).
- **`/zaberem`** (`src/pages/PickupLandingPage.vue`) — посадочная под Директ: H1 «Заберём вещи, которые жалко выбросить», «Что подойдёт, а что нет» (дословные списки владельца, домашний текстиль — в «не подойдёт»), форма «Оставить заявку», «Как это устроено», «Вещи не поедут на свалку», FAQ из 5 вопросов (бесплатно ли, сколько нужно вещей, надо ли стирать, «Я не в Казани», если передумаю) с `FAQPage`-разметкой. Непринятые вещи отдаются «в фонд» без названия фонда. Реквизиты — тихо в подвале страницы.

### 16.10. Юр-документы и удаление аккаунта

- **Реестр** `frontend-landing/src/lib/legalDocs.ts` зеркалит `KNOWN_SLUGS` бэка (`backend/app/services/legal_service.py`): `privacy` (Политика конфиденциальности), `tos` (Пользовательское соглашение), `community-rules` (Правила сообщества), `pd-consent` (Согласие на обработку ПД), `recsys` (Правила рекомендаций, ст. 10.2-2 149-ФЗ, D-0.49) — все в подвале; `oferta` (Оферта «Виртуальная примерка», D-55) — не в подвале, ссылки на неё стоят у кассы (`/pricing`, `/pay`) и в редиректе `/oferta`.
- **Показ**: `LegalModal` (читалка поверх страницы, `useLegalModal`) и отдельная страница `/legal/:slug` (`LegalPage.vue`) — обе берут документ из `GET /legal/documents/{slug}`, парсят Markdown (`src/lib/markdown.ts`) и рендерят `LegalArticle.vue`; у страницы состояния загрузки, ошибки и кнопка «Попробовать снова», `document.title` = «{title} — SWAPSWAP» после загрузки.
- **`/delete-account`** (`src/pages/DeleteAccountPage.vue`, требование Google Play): в приложении Профиль → «Удалить аккаунт», вход блокируется сразу, 30 дней на восстановление входом по номеру, после — удаление или обезличивание; без приложения — письмо на `support@swapswap.ru` с номером, обработка в течение 10 рабочих дней. Блок «Что происходит с данными» с конкретными сроками (зеркало разделов 6.5–6.8 Политики): номер — в необратимый хэш в течение 30 дней, хэш хранится 12 месяцев; фото вещей и точка передачи — в течение 7 дней после передачи или снятия; переписка — через 90 дней после завершения или отмены сделки; обезличенная статистика — не дольше 12 месяцев; журнал баллов, рейтинг и история дарений — не дольше жизни аккаунта; удаление приостанавливается спором или требованием госоргана.

### 16.11. Соцсети

`frontend-landing/src/data/socials.ts`: Telegram `https://t.me/swapswap_app` (сноска «* Официальный канал SWAPSWAP в Telegram»), ВКонтакте `https://vk.ru/swapswap_app`, Instagram `https://www.instagram.com/swapswap_app` (сноска «** Instagram принадлежит Meta Platforms Inc. - организация признана экстремистской…»). Выводятся иконками в `SiteHeader` и подписями в подвалах (`SocialLinks.vue`); на `/zaberem` в шапке их нет.

### 16.12. Атрибуция и счётчики

**Мост «реклама → регистрация»** (owner 2026-08-12; `frontend-landing/src/lib/acquisition.ts`, `backend/app/services/acquisition_service.py`):

1. `captureUtm()` при загрузке страницы, до роутера (`src/main.ts`), кладёт в `sessionStorage` `swap.utm` метки `utm_source/medium/campaign/content` (до 64 символов) и `utm_term` (до 128), плюс первый найденный клик-идентификатор из `yclid`, `gclid`, `vk_clickid` (до 128) как `click_id` + `click_id_kind`. Новые метки перезаписывают старые (last-touch). Нет `utm_source`: при `yclid` → `yandex`, иначе догадка по рефереру; канал — свой `utm_medium`, иначе `cpc` при наличии `utm_campaign`, иначе `referral`. Без меток вообще — источник по рефереру (vk, instagram, telegram, ok, dzen, yandex, google или хост) с `referral`, если в сессии ещё ничего нет.
2. Каждый клик скачивания (`reachDownloadGoal`) и каждое приземление `/get` шлют `POST /analytics/acquisition` fire-and-forget с `keepalive` (переживает уход в стор): метки моста + `platform` (`download_google_play`, `download_app_store`, `download_apk`, `download_rustore`, `get_ios`, `get_android`, `get_desktop`). Ручка публичная, 30 запросов в минуту с IP, ответ 204 (сверх лимита — 429); незнакомый `click_id_kind` отбрасывается молча (`backend/app/api/analytics.py`).
3. Бэк пишет строку `acquisition_clicks` с `ip_hash = HMAC-SHA256(ACQUISITION_IP_HMAC_SECRET, ip)`; сырые клики живут `ACQUISITION_CLICKS_RETENTION_DAYS = 7` (1..90), перед чисткой сворачиваются в бессрочный агрегат `acquisition_daily`.
4. При первой регистрации нового пользователя `match_registration` ищет последний клик с того же хэша IP за 72 часа (`MATCH_WINDOW`) и штампует `users.acq_source/medium/campaign/content/term`; повторные входы штамп не переписывают. Атрибуция приблизительная (общий IP оператора) и видит только трафик, прошедший через лендинг; в CRM это блоки «Откуда пришли» и «Топ фраз» (§15.16).
5. Параллельно Play-ссылки несут те же метки в `referrer=` (Install Referrer), App Store — ничего (§16.6).

**Счётчики** (`frontend-landing/index.html`, `src/lib/analytics.ts`):

- **Яндекс.Метрика** `111239095`: `webvisor: false` (на странице форма с именем и телефоном), `clickmap`, `trackLinks`, `accurateTrackBounce`, `ecommerce: 'dataLayer'`, адрес — `window.__swapAnalyticsUrl()`.
- **VK Ads / Top.Mail.Ru** `3784172`: `pageView` с тем же адресом.
- Скрипты обоих счётчиков отложены до `swap:mounted` или 3,5 с (что раньше); очереди `ym` и `_tmr` пишутся сразу. Noscript-пиксели с `referrerpolicy="origin"`. SPA-переходы досылает `trackPageView()` из `router.afterEach`.
- **Цели** (одна функция `reachGoal` шлёт в оба счётчика; каждую надо завести руками в Метрике): `download_click` (любое намерение установить, идёт парой с конкретным путём), `download_apk`, `download_google_play`, `download_app_store`, `download_rustore`, `install_view` (секция установки выше 3/4 экрана ≥ 1 с, не чаще раза за визит), `pickup_request`, `pickup_request_zaberem`, `pickup_form_start`, `pickup_form_start_zaberem`.
- Пока сборка 0.1.4 с AppMetrica (D-165) не в сторах, целью рекламы остаётся `download_click` на лендинге (`docs/positioning.md` §4).
- В `src/lib/analytics.ts` прямо записано: оба счётчика не упомянуты в политике обработки ПД (она описывает приложение, про сайт и куки в ней ничего нет).

### 16.13. Foreign-edge (D-64) — доступ из-под VPN

Операционный слой вне кода лендинга, живой с 2026-07-17 (`docs/operations/foreign-edge.md`, сверено 2026-09-29; конфиги `config/geodns/`, `config/foreign-edge/`, `config/traefik/`):

- **Проблема**: пользователи в РФ сидят с VPN, и их зарубежный трафик до Timeweb-Москвы доходит нестабильно (душатся диапазоны VPN-провайдеров).
- **GeoDNS на ориджине**: CoreDNS (`:53`, гео по IP резолвера и ECS, база DB-IP) отдаёт РФ-резолверам ориджин, остальным — KZ-релей в Алматы (адреса — в `config/geodns/zones/`) (nginx L4 stream, TCP-passthrough, TLS терминирует Traefik на ориджине, WebSocket проходит с `proxy_timeout 1h`). PROXY protocol с первого дня (`proxy_protocol on` в `config/foreign-edge/nginx-stream.conf`; комментарий там и дока называют его v2, но nginx stream без параметра версии шлёт текстовый v1 — по репозиторию не подтвердить), Traefik доверяет ему только с IP релея — ориджин видит реальный IP, per-IP лимиты и атрибуция (§16.12) работают. Гео-ведутся `@`, `www`, `api`, `admin`, `uploads` и с 2026-09-11 `coolify`; `ns1`/`ns2` — ориджин. Мобилке изменений не нужно.
- Релей — тот же VDS, что egress-прокси к зарубежным AI (D-05/D-37) и туннель Telegram-бота с 27.08.
- **Фото через `uploads.swapswap.ru`** (фаза 2, 2026-07-17): Traefik на ориджине проксирует в `https://s3.twcstorage.ru` с `passHostHeader: false`; публичные фото — `S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<public-bucket>`, presigned — `S3_PRESIGNED_HOST_OVERRIDE=uploads.swapswap.ru` (бэк подменяет только хост, подпись SigV4 остаётся валидной; `backend/app/services/storage.py`). Мобилка прогревает соединение `HEAD` на `EXPO_PUBLIC_MEDIA_ORIGIN = https://uploads.swapswap.ru`.
- **152-ФЗ**: релей не терминирует TLS и не хранит ничего, кроме L4-метаданных; получатель ПД — тот же РФ-ориджин, Казахстан — транзит шифртекста.
- **Риски и откат**: DNS живёт на ориджине (negative TTL 600 с); упал VDS — теряют доступ пользователи под VPN, деградируют нейромодерация (подхватит ручная очередь) и Telegram-бот. Откат — NS домена обратно на reg.ru (зону там не удаляли).

### 16.14. Явное закрытие частых галлюцинаций

- **Лендинг ведёт в сторы, APK — запасной путь.** Google Play живой с 2026-08-31; при живом сторе APK свёрнут в «Android без Google Play». При заданном `VITE_GOOGLE_PLAY_URL` главной кнопкой Android на новой главной стоит Google Play; без него `HomeCta` показывает «Скачать для Android» с прямым APK (`src/components/home/HomeCta.vue`).
- **Страниц `DownloadPage`, `FaqPage`, `PrivacyPage` нет.** Страницы лендинга ровно такие: `HomePage`, `DaromPage`, `LegalPage`, `DeleteAccountPage`, `OpenAppPage`, `GetAppPage`, `PricingPage`, `PayPage`, `PaySuccessPage`, `PickupLandingPage`, `ReferralInvitePage` (`frontend-landing/src/pages/`). FAQ — секции на главной и `/darom`, политика — `/legal/privacy`; адреса `/faq`, `/privacy`, `/download` редиректят на `/`.
- **`/` — не «Отдай, что не носишь».** С 2026-09-28 на `/` новая Shop-first главная, прежний лендинг — `/darom` (`NEW_HOME_RELEASE = true`).
- **Отдельного домена или лендинга Kids нет** — Kids одна из трёх лент в карточках `HomeFeeds`.
- **Лендинг не продаёт одежду и не принимает заказы Shop.** Касса на `/pay` продаёт только пакеты примерок.
- **Баллы на лендинге не продаются** и не начисляются; стартовый бонус в `PointsSection` — 20, как `SIGNUP_BONUS_POINTS`.
- **Карточки RuStore нет**: бейдж RuStore появится, только если задать `VITE_RUSTORE_URL`.
- **Реферальный токен не уходит в счётчики и в Play `referrer`.**
- **Вебвизор Метрики выключен**; CSP у лендинга нет (в отличие от админки).
- **Выездной сбор принимает только Казань** — форма шлёт `city: 'Казань'` без выбора; «Москва · Санкт-Петербург · Казань» на главной — подпись, а приложение принимает 31 город.
- **Foreign-edge — не CDN и не трансграничная передача**: это GeoDNS + TCP-релей, TLS и данные остаются на РФ-ориджине.

---

## 17. Полный справочник API

> Сверено с кодом 2026-09-29. Источник правды: `backend/app/main.py` (что и в каком порядке подключено через `app.include_router`), декораторы `@router.<method>` в `backend/app/api/*.py`, Pydantic-схемы в `backend/app/schemas/*.py`, формат ошибок в `backend/app/core/errors.py`, лимиты и флаги в `backend/app/core/config.py` и `backend/app/core/ratelimit.py`. Каждая строка таблиц ниже соответствует реальному декоратору. **Если ручки здесь нет, её нет в проекте.** Продуктовый смысл ручек описан в соседних разделах (Shop — §3, ленты — §4, баллы — §5, Даром — §6, модерация — §7, гардероб — §8, примерка и касса — §9, безопасность — §10, события — §11, уведомления — §12, модель данных — §13, CRM — §15, auth — §18, аналитика — §19); здесь только контракт.

### 17.0. Общие правила

**Префиксы.** Глобального префикса `/api` нет. Каждый роутер монтируется в `backend/app/main.py` со своим `prefix`, путь ручки = префикс + путь декоратора. В `main.py` подключены **все** 36 объектов `APIRouter` из 35 модулей `backend/app/api/` (в `events.py` их два: `router` и `admin_router`). Условного подключения роутеров нет: всё, что выключается флагом, выключается внутри ручки или зависимостью и отвечает 404/422/503 (сводка флагов — §17.33). Роутеров вне `backend/app/api/` нет; сам `main.py` объявляет одну ручку, `/health`. Кроме того, FastAPI сам отдаёт служебные `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`: конструктор `FastAPI(title=..., version=..., lifespan=...)` их не выключает (§17.1).

**Уровни доступа** (зависимости в `backend/app/api/deps.py`, в таблицах — колонка «Доступ»):

| Метка | Зависимость | Что проверяется |
|---|---|---|
| публичный | нет | Токен не нужен. |
| юзер | `CurrentUser` = `get_current_user` | Bearer access-JWT валиден (иначе 401 `unauthorized`); пользователь существует; не удалён (403 `account_deleted`); `tv` в токене = `users.token_version` (иначе 401); токен оператора CRM (телефон `admin:{login}`) вне путей `/admin*` → 403 `forbidden`; seed-токен проходит доп. проверки (см. ниже). |
| юзер·active | `ActiveUser` = `get_active_user` | То же + нет временного бана `banned_until > now` (D-22), иначе 403 `account_banned`. Стоит на всём, что тратит чужие деньги или ставит платную работу: заявка, accept, жалобы, примерка, гардероб-загрузки, распознавание, касса, промокод; плюс `GET /referrals/me` (забаненному ссылку не выдаём). |
| модератор | `ModeratorUser` = `get_moderator` | `users.is_moderator` (читается из БД на каждый запрос, иначе 403 `forbidden`); `jti` не в денайлисте после `/admin/logout` (401); второй фактор: у приглашённой учётки (строка в `admin_accounts`, D-139) passkey обязателен всегда (без ключа пускает только в `ENROLL_ALLOWLIST`: `GET /admin/me`, `POST /admin/logout`, `GET /admin/passkeys`, `POST /admin/passkeys/register/begin|finish`, иначе 403 `passkey_enrollment_required`; без `amr=webauthn` в токене 401 `passkey_required`); у супер-админа гейт D-87 работает, только если `WEBAUTHN_REQUIRED=true` и заведён хотя бы один ключ. Отключённая учётка → 401. |
| супер-админ | `SuperAdminUser` = `get_superadmin` | Модератор + `user.id == ADMIN_USER_ID`. Приглашённым 403 `forbidden`. |
| секрет в пути | нет | Вебхуки: сегмент пути сверяется `hmac.compare_digest` с секретом из окружения; несовпадение → 404 (существование не раскрывается). |
| pending-токен | заголовок `Authorization` | Только `/admin/passkeys/verify/*`: промежуточный токен после пароля, одноразовый, TTL `WEBAUTHN_PENDING_TTL_MIN` = 5 мин. |
| JWT на handshake | не HTTP-зависимость | Только `/ws` (§17.23). |

**Токены** (`backend/app/core/security.py`): access пользователя — 30 мин (`ACCESS_TOKEN_TTL_MIN`), refresh — 30 дней (`REFRESH_TOKEN_TTL_DAYS`, ротация на каждом `/auth/refresh`); access CRM — 12 ч (`ADMIN_SESSION_TTL_MIN` = 720), refresh у него нет; seed-токен (доступ модератора к посевному аккаунту, D-86) — 60 мин (`SEED_TOKEN_TTL_MIN`), без refresh, ровно один живой на аккаунт. Seed-токену закрыты префиксы `/admin`, `/auth`, `/billing`, пути `/users/me/consent`, `/users/me/tryon-consent`, `/users/me/trans-border-consent`, `/users/me/telegram-consent`, `/users/me/telegram-link-token`, `/users/me/telegram-link` и `DELETE /users/me` (403 `forbidden`); посевной аккаунт на паузе → 403 `seed_paused`; перевыданный токен → 401.

**Формат ошибки** (`backend/app/core/errors.py`) — единый конверт:

```json
{ "error": "machine_code", "message": "Текст для человека", "status_code": 409, "details": { } }
```

- Ключ `details` **необязательный**: он появляется только у ошибок, по которым клиент рисует состояние, а не показывает текст. Сейчас это `insufficient_points` (`details: {need, free, committed}`) и `already_requested` (`details: {mine: bool}`) на `POST /items/{item_id}/request`. У остальных ошибок ключа нет вовсе.
- `AppError` → конверт как есть. `HTTPException` → код `unauthorized` (401), `forbidden` (403), `not_found` (404), иначе `http_error`. Ошибка валидации Pydantic → 422 `validation_error`, `message` = `"<поле>: <текст>"` первой ошибки.
- 429 от оконных лимитеров (`RateLimited`, код `rate_limit_exceeded`) несёт заголовок `Retry-After` в секундах; его же несут `sms_rate_limited` (`/auth/*`) и `tg_cooldown` (`/auth/telegram-ticket`). Дневные квоты отвечают 429 со своими кодами (`upload_quota_exceeded`, `report_quota_exceeded`, `wardrobe_*_quota_exceeded` и т. д.) без `Retry-After`.
- Отказ по квоте платной фичи (`QuotaHit`: загрузки вещей, распознавание, три источника пополнения гардероба, примерка образа, отрисовка образа дня, 402 «кредиты кончились»; дневной кап одиночной примерки `tryon_quota_exceeded` и `tryon_model_photo_quota_exceeded` — обычный `AppError` и в журнал не пишутся) после ответа пишет строку в `feature_quota_hits` (D-138), на ответ это не влияет.
- Анти-энумерация: чужое и несуществующее отвечают одинаковым 404 (вещи, сделки, профили, чат, события, обращения), 403 в таких местах не используется.

**Пагинация.** Offset (`?page=1&limit=N`, clamp на сервере) — каталоги, история и все списки CRM. Cursor — ленты и чат: `/items/feed` (`cursor` = id последней карточки, число), `/shop/feed` и `/shop/stores/{id}` (непрозрачная строка `next_cursor`), `/deals/{id}/chat` (id сообщения, newest-first), `/wardrobe/items` (пагинация включается клиентом через `limit`, ответ несёт `next_cursor` строкой). Без пагинации: `/items/mine`, `/favorites`, `/favorites/all`, `/deals`, `/deals/incoming`, `/swipes/missed` (до 10), `/wardrobe/looks`, `/wardrobe/categories`.

**Прочее.** Все баллы и цены — целые. Время — UTC ISO-8601. Загрузки фото — `multipart/form-data`, сервер принимает только JPEG/PNG (иначе 422 `invalid_image`), делает EXIF/GPS-strip и ресайз. Флаги читаются живым `get_settings()` там, где это оговорено (Shop, гардероб), поэтому их флип на проде не требует пересборки образа. Per-IP лимиты берут адрес из последнего хопа `X-Forwarded-For` только при `TRUST_PROXY_HEADERS=true` (дефолт `false`).

**Сколько ручек.** 266: 265 HTTP + 1 WebSocket. Из них 111 под `/admin*` (5 из них публичные или по pending-токену), 155 — приложение, лендинг, вебхуки и эксплуатация. Четыре автоматические ручки документации FastAPI (§17.1) в счёт не входят.

| Модуль (`backend/app/api/`) | Префикс | Ручек | § |
|---|---|---|---|
| `main.py` (не модуль API) | — | 1 | 17.1 |
| `ops.py` | — | 3 | 17.1 |
| `auth.py` | `/auth` | 4 | 17.2 |
| `tg.py` | — | 2 | 17.2 |
| `users.py` | — | 24 | 17.3 |
| `categories.py` | — | 1 | 17.4 |
| `geo.py` | `/geo` | 1 | 17.4 |
| `legal.py` | `/legal` | 2 | 17.4 |
| `app_version.py` | — | 2 | 17.4 |
| `items.py` | `/items` | 10 | 17.5 |
| `swipes.py` | `/swipes` | 4 | 17.6 |
| `favorites.py` | `/favorites` | 6 | 17.7 |
| `deals.py` | `/deals` | 15 | 17.8 |
| `points.py` | `/points` | 2 | 17.9 |
| `promo.py` | `/promo` | 1 | 17.10 |
| `shop.py` | `/shop` | 11 | 17.11 |
| `wardrobe.py` | `/wardrobe` | 39 | 17.12 |
| `vision.py` | `/vision` | 1 | 17.13 |
| `tryon.py` | — | 2 | 17.14 |
| `billing.py` | — | 6 | 17.15 |
| `referrals.py` | `/referrals` | 6 | 17.16 |
| `feedback.py` | `/feedback` | 3 | 17.17 |
| `pickup.py` | `/pickup-requests` | 1 | 17.18 |
| `events.py` (`router`) | `/events` | 3 | 17.19 |
| `push.py` | `/push` | 2 | 17.20 |
| `analytics.py` | — | 3 | 17.21 |
| `client_logs.py` | — | 1 | 17.21 |
| `ws.py` | — | 1 (WS) | 17.23 |
| `admin.py` | `/admin` | 47 | 17.24 |
| `admin_accounts.py` | `/admin` | 10 | 17.25 |
| `events.py` (`admin_router`) | `/admin` | 7 | 17.26 |
| `admin_analytics.py` | `/admin/analytics` | 10 | 17.27 |
| `admin_money.py` | `/admin/money` | 17 | 17.28 |
| `admin_money_report.py` | `/admin/money` | 2 | 17.28 |
| `admin_shop.py` | `/admin/shop` | 8 | 17.29 |
| `admin_promo.py` | `/admin/promo-codes` | 3 | 17.30 |
| `admin_promo_campaigns.py` | `/admin/promo-campaigns` | 5 | 17.30 |

Порядок `include_router` в `main.py`: auth, points, promo, users, categories, items, swipes, favorites, feedback, pickup, referrals, wardrobe, shop, vision, tryon, billing, deals, events.router, events.admin_router, admin, admin_analytics, admin_money, admin_money_report, admin_accounts, admin_shop, admin_promo, admin_promo_campaigns, analytics, geo, legal, app_version, push, client_logs, ops, tg, ws. Конфликтов путей между роутерами нет: статические сегменты (`/items/feed`, `/items/mine`, `/favorites/all`, `/wardrobe/review-deck`, `/admin/users/stats/telegram`) объявлены раньше параметрических.

---

### 17.1. Мета и эксплуатация — без префикса (`backend/app/main.py`, `backend/app/api/ops.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET, HEAD | `/health` | публичный | Живость процесса, `{"status":"ok"}`. Объявлена прямо в `main.py`. | — |
| GET, HEAD | `/health/deep` | публичный (детали — модератору) | Композитная проба для аптайм-монитора: БД, Valkey, лендинг, админка, AI-контур (KZ-туннель, канарейка Anthropic, остаток кредитов fashn). 200 = живо, 503 = что-то лежит. Анонимный вызов получает только `{"status":"ok"|"degraded"}`; с валидным токеном модератора в теле ещё `checks` и `balances` (проверка best-effort: любой сбой токена = анонимный ответ, не 401). Инфра-пробы кэшируются 20 с, AI — 300 с. | 429 при 6/мин на IP (при недоступном Valkey лимит пропускается). |
| GET | `/admin/logs/services` | супер-админ | Значения метки `service` в Loki за период (`frm`, `to` ISO, дефолт — последний час). | 400 `bad_time`, 502 `loki_unavailable`. |
| GET | `/admin/logs/dump` | супер-админ | Стрим `text/plain` с дампом логов (`service` = `all` или подстрока метки, `frm`, `to`), `Content-Disposition: attachment`. | 400 `bad_service` (имя вне `[латиница/цифры/-_.]`, до 64), 400 `bad_time`, 502 `loki_unavailable`. |
| GET | `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc` | публичный, **только не в проде** | Автоматические ручки FastAPI (схема OpenAPI, Swagger UI, ReDoc). В проде (`ENVIRONMENT=prod\|production`) выключены: `main.docs_routes` передаёт `docs_url`/`redoc_url`/`openapi_url = None` (правка 2026-09-30); `app.openapi()` для офлайн-сравнения схем работает и так. | — |

---

### 17.2. Аутентификация — `/auth` (`backend/app/api/auth.py`) и Telegram (`backend/app/api/tg.py`)

Флоу целиком — §18. SMS-провайдер: `SMS_PROVIDER=dev|sigma` (дефолт `dev`), `SMS_DEV_MODE=true` по умолчанию (прод-гард в `config.py` запрещает его в проде).

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/auth/request-code` | публичный | Тело `RequestCodeIn {phone}` (нормализуется). Запрос кода входа. Ответ `RequestCodeOut {resend_in, dev_code, channel}`: `dev_code` только при `SMS_DEV_MODE`, `channel` = `voice` / `flashcall` (Sigma) или `dev`. | 429 `rate_limit_exceeded` (15/ч на IP); 429 `sms_rate_limited` (кулдаун 60 с, 3 запроса в сутки на номер); 400 `phone_unroutable`; 502 `sms_send_failed`; 422 при кривом номере. |
| POST | `/auth/verify` | публичный | Тело `VerifyIn {phone, code}` (код из цифр). Проверка кода → `TokenOut {access_token, refresh_token, token_type, is_new_user, consent_required, reactivation_required, reactivation_ticket}`. Новый номер → создание пользователя и `SIGNUP_BONUS` (20 баллов, D-01). Номер soft-deleted аккаунта → токены пустые, `reactivation_required=true` + одноразовый `reactivation_ticket` (10 мин). Вход через бота заодно привязывает Telegram. | 400 `invalid_code`, 400 `code_expired`, 429 `sms_rate_limited` (5 попыток, затем блок 30 мин); 500 `user_create_failed`. |
| POST | `/auth/reactivate` | публичный | Тело `ReactivateIn {ticket}`. Восстановление удалённого аккаунта по тикету → `TokenOut` с `consent_required=true`. | 401 `reactivation_expired`. |
| POST | `/auth/refresh` | публичный | Тело `RefreshIn {refresh_token}` → `RefreshOut {access_token, refresh_token}` (ротация). Повторное предъявление уже ротированного refresh отзывает всю семью (bump `token_version`). | 429 (30 за 5 мин на IP); 401 `token_reuse`; 401 `unauthorized`; 403 `account_deleted`. |
| POST | `/auth/telegram-ticket` | публичный | Тело `TgTicketIn {phone}`: OTP-фолбэк D-73, только при живой code-сессии. Ответ `TgTicketOut {deep_link, expires_in}` (ссылка `t.me/<bot>?start=otp_…`, 600 с). | 503 `tg_disabled` (флаг `TELEGRAM_CODE_FALLBACK_ENABLED=false` по умолчанию или не заданы токен/имя бота/секреты вебхука); 400 `no_active_code_session`; 429 `tg_cooldown` (30 с), 429 `tg_daily_cap` (20/сутки на номер); 429 `rate_limit_exceeded` (60/ч на IP). |
| POST | `/tg/webhook/{path_secret}` | секрет в пути + заголовок | Вебхук Telegram-бота. Требует совпадения `path_secret` с `TG_WEBHOOK_PATH_SECRET` **и** заголовка `X-Telegram-Bot-Api-Secret-Token` с `TG_WEBHOOK_HEADER_SECRET`; любой пустой → 404. Апдейт сначала отдаётся боту (привязка, команды, платежи D-55), OTP-ветка — только при `TELEGRAM_CODE_FALLBACK_ENABLED`. Всегда `{"ok": true}` и 200, даже при сбое обработчика (иначе Telegram ретраит). | 404 при неверных секретах. |

Ручек `/auth/logout`, `/auth/me`, паролей и SMS-вебхуков нет.

---

### 17.3. Профиль пользователя — без префикса (`backend/app/api/users.py`)

Ответ большинства ручек — `UserRead` (`backend/app/schemas/user.py`): профиль + вычисляемые поля (`consent_required`, `consent_version`, `tryon_consent`, `telegram_consent`, `push_transborder_consent` = трансграничное согласие, `public_hidden`, `deals_done`, `favorite_hint_seen`, `request_hint_seen`, `daily_look_promo_due`, `feed_worn_filter_supported`, `onboarding_required/existing/needs_city/facts`, `hint_shop_switcher_seen`, `hint_free_disc_seen`, `feed_position`). Баланса в профиле нет — он в `/points/balance`.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/users/me` | юзер | Свой профиль `UserRead`. Источник правды для гейта согласий и онбординга. | — |
| PATCH | `/users/me` | юзер | Частичное обновление `UserUpdate {district, lat, lon, name (≤120), bio (≤120), public_hidden}`: меняются только присланные поля. `district` — только из поддерживаемых городов (D-17), синхронно пишет `city`. Точка `lat/lon` требует гео-согласия и сама определяет город. Имя склоняется (D-48). | 422 `invalid_city`, 422 `invalid_geo`, 422 `geo_consent_required`. |
| DELETE | `/users/me` | юзер | Удаление аккаунта (soft-delete + немедленная минимизация ПД, D-33), чистит память Shop и колоды. 204. | 409 `active_deal_exists`. Seed-токену запрещено. |
| GET | `/users/{user_id}/public` | юзер | Публичный профиль `PublicProfileRead {id, name, avatar_url, rating, deal_count, is_seed, is_deleted, items_count}`. | 404 `not_found` одинаково для несуществующего, скрытого (`public_hidden`), операторского аккаунта и заблокированной пары. |
| GET | `/users/{user_id}/items` | юзер | ACTIVE-вещи человека (`FeedItemRead`, с `in_wardrobe`), новые сверху. `page`, `limit` (clamp 1..50). Удалённый аккаунт → `[]`. | 404 как у `/public`. |
| GET | `/users/me/blocked` | юзер | Мои исходящие блокировки `BlockedUserRead[]`. | — |
| POST | `/users/{user_id}/block` | юзер | Заблокировать (идемпотентно). Живые сделки и чат сохраняются. 204. | 404 `not_found`, 422 `self_block`. |
| DELETE | `/users/{user_id}/block` | юзер | Снять свою блокировку (идемпотентно). 204. | — |
| POST | `/users/{user_id}/report` | юзер·active | Жалоба `UserReportIn {reason, note (≤280), source_message_id}` → очередь CRM. С `source_message_id` — жалоба на фото в чате, кадр скрывается до вердикта (D-80). Повтор в 24-часовом окне (по паре или по сообщению) — тихий 204 без строки. 204. | 422 `self_report`, 422 `note_required`, 404; 429 `report_quota_exceeded` (10/сутки). |
| POST | `/users/me/avatar` | юзер | Multipart `file` → аватар (≤5 МБ, ресайз 512 px). В зарубежную модерацию не уходит. `UserRead`. | 422 `photo_too_large`, 422 `invalid_image`. |
| DELETE | `/users/me/avatar` | юзер | Удалить аватар. `UserRead`. | — |
| POST | `/users/me/consent` | юзер | Согласия 152-ФЗ после входа `ConsentIn {version, phone_pd, geo_pd, trans_border, age18, tos, platform}` (B-08, D-28): append-only аудит, пересабмитабельно. `UserRead`. | 422 `consent_version_mismatch`, 422 `age_required`, 422 `tos_required`. Seed-токену запрещено. |
| POST | `/users/me/trans-border-consent` | юзер | Точечно включить трансграничное согласие (Цель 4) после отказа, не трогая остальные цели. Тело `{platform}`. `UserRead`. | Seed-токену запрещено. |
| POST | `/users/me/tryon-consent` | юзер | Согласие Цели 5 на примерку (B-13/D-37). Ручка жива, но гейтом примерки служит трансграничное согласие (D-46). `UserRead`. | Seed-токену запрещено. |
| POST | `/users/me/telegram-consent` | юзер | Согласие на Telegram-канал (D-55/D-65); заодно догоняет бонус примерок за бота. `UserRead`. | Seed-токену запрещено. |
| POST | `/users/me/telegram-link-token` | юзер | Одноразовый deep-link в бота `TgLinkTokenOut {deep_link}` (TTL 600 с). Привязка ≠ вход. | 403 `telegram_consent_required`; 429 `rate_limited` (кулдаун 30 с, 10/сутки); 503 `tg_bot_disabled`. |
| GET | `/users/me/telegram-link` | юзер | `TgLinkStatusOut {linked, notifications_enabled}`. | — |
| DELETE | `/users/me/telegram-link` | юзер | Отвязать бота (идемпотентно, `DISABLED`). 204. | — |
| POST | `/users/me/favorite-hint-seen` | юзер | Подсказка «сердечко ≠ заявка» показана (идемпотентно). 204. | — |
| POST | `/users/me/daily-look-promo-seen` | юзер | Полноэкранный анонс образа дня показан (D-125, один раз за жизнь). 204. | — |
| POST | `/users/me/onboarding/complete` | юзер | Онбординг v2 пройден (`onboarding_version=2`, идемпотентно). `UserRead`. | 404 при `SHOP_FEED_ENABLED=false` (зависимость `require_shop_enabled`). |
| POST | `/users/me/hints/{hint}/seen` | юзер | Разовая подсказка показана: `hint` ∈ `shop_switcher` \| `free_disc`. 204. | 422 на другое значение. |
| GET | `/users/me/feed-position` | юзер | `FeedPositionRead {position}`: `main` \| `kids` \| `free`; при выключенном Shop всегда `free`. | — |
| PUT | `/users/me/feed-position` | юзер | Сохранить позицию ленты (D-0.3/D-0.26). | 422 `shop_disabled`, если Shop выключен и позиция не `free`. |

Ручек `/users/me/push-consent` нет с 2026-08-31 (D-129): согласие на пуши слито с трансграничным. Запрос туда получает 404 `not_found`.

---

### 17.4. Справочники и версия приложения — публичные

| Метод | Путь | Файл | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/categories` | `categories.py` | Каталог `CategoryCatalog {groups, categories, size_scales}`: группы, атомарные категории (с `base_price_points`), шкалы размеров (D-44/D-52). | — |
| GET | `/geo/cities` | `geo.py` | Поддерживаемые города (ручной выбор при отказе от гео, D-17), `list[str]`. | — |
| GET | `/legal/documents` | `legal.py` | Юр-документы `[{slug, title, version}]`; версия первого документа — версия согласий для клиента (D-124). В наборе есть `recsys` (правила рекомендательных технологий, ст. 10.2-2 149-ФЗ). | — |
| GET | `/legal/documents/{slug}` | `legal.py` | Полный текст `{slug, title, version, body}`. | 404 `not_found`. |
| GET | `/app/version?platform=android\|ios` | `app_version.py` | Последняя нативная сборка и ссылка в магазин `AppVersionOut {latest, url}`; пустая `latest` = плашка выключена. Значения — `APP_UPDATE_{ANDROID,IOS}_{VERSION,URL}`, для Android с фолбэком на legacy `ANDROID_APK_*`, ссылка по умолчанию — карточка магазина. | 422 без `platform`. |
| GET | `/app/android-version` | `app_version.py` | Legacy-адрес той же андроидной пары для старых бандлов. Удалять нельзя. | — |

---

### 17.5. Вещи и лента Даром — `/items` (`backend/app/api/items.py`)

Механика — §6, ранжирование — §4, модерация — §7. Карточка владельца/участника — `ItemRead` (точные `lat/lon` не отдаются никогда, только обфусцированный круг `approx_*` при `has_precise_location`); карточка ленты — `FeedItemRead` (+ `owner_*`, если профиль не скрыт).

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/items` | юзер | Публикация (multipart): `category_id`, `title` (1..60), `declared_condition`, `photos` (1..5, ≤8 МБ каждое), опц. `description` (≤2000), `condition_note` (≤80), `size`, `pin_lat`+`pin_lon` (точка передачи, только в своём городе, нужно гео-согласие), `wardrobe_item_id` + `wardrobe_give_source` (`sort`\|`sheet`) — публикация из гардероба (D-137): без `photos` сервер копирует оригинал вещи шкафа, с `photos` кадр шкафа идёт первым. Вещь → `PENDING`, задача нейромодерации. 201 `ItemRead`. | 403 `profile_name_required`; 422 `trans_border_consent_required`; 422 `wardrobe_disabled`; 429 `upload_quota_exceeded` (30/сутки на create+resubmit); 422 `invalid_photos`, `photo_too_large`, `invalid_image`, `invalid_title`, `description_too_long`, `condition_note_too_long`, `category_not_found`, `size_not_applicable`, `size_invalid_for_category`, `geo_pin_incomplete`, `invalid_geo`, `geo_consent_required`, `geo_pin_out_of_city`; 404 (вещь шкафа чужая или её нет); 409 `wardrobe_item_already_published`; 422 `wardrobe_item_not_own`, `wardrobe_item_from_shop`, `wardrobe_photo_unavailable`; 503 `storage_unavailable`. |
| POST | `/items/{item_id}/resubmit` | юзер | Две роли (D-114): восстановление после отказа (`REJECTED`/`NEEDS_REVIEW`, тратит попытку) и правка живой `ACTIVE`-вещи (не тратит). Multipart, всё опционально: `photos`, `title`, `description`, `condition_note`, `clarify_label` (чип или ручной ввод), `category_id`, `size`, `keep_photo_idx` (позиции оставляемых кадров). Вещь снова уходит на модерацию. `ItemRead`. | 422 `trans_border_consent_required`; 429 `upload_quota_exceeded`; 422 `invalid_clarify_label`; 404; 409 `item_not_editable`; 409 `item_in_deal`; 422 `resubmit_limit` (3 попытки, `ITEM_MAX_RESUBMITS`); 422 `photos_required` (в наборе не осталось ни одного кадра); ошибки фото и полей — те же, что у `POST /items` (`invalid_photos`, `photo_too_large`, `invalid_image`, `invalid_title`, `description_too_long`, `condition_note_too_long`, `category_not_found`, `size_*`). Имени в профиле не требует. |
| POST | `/items/{item_id}/request` | юзер·active | «Хочу забрать» (D-18): `Deal(REQUESTED)`, вещь → `PENDING_ACCEPTANCE`, избранное снимается. Холда нет, цена резервируется гардом `balance − Σ живых REQUESTED ≥ price` (D-97). Опц. query `source` ∈ `feed_prompt`\|`favorites`\|`profile`\|`feed_detail` (только аналитика, неизвестное → игнор). Ответ `DealRead`. WS и пуш отдающей `deal:requested`. | 403 `profile_name_required`; 429 `rate_limit_exceeded` (20/ч и 10/5 мин на юзера, 100/ч на IP); 404 (в т. ч. заблокированная пара); 409 `already_requested` + `details.mine`; 409 `item_not_available`; 422 `self_request`; 409 `owner_unavailable`; 422 `insufficient_points` + `details {need, free, committed}`. |
| GET | `/items/feed` | юзер | Свайп-лента Даром. `cursor` (id последней карточки), `limit` (clamp 1..50, затем ≤ `FEED_LIVE_PAGE_SIZE` = 10), фильтры `category_ids`, `groups`, `conditions`, `sizes` (каждый ≤50 значений), `include_worn`, `keep` (≤4, работает только при `FEED_DECISION_CURSOR`). Скоуп: ACTIVE, свой район и соседний, не своё, не свайпнутое влево, не в своём избранном, не заблокированная пара, живой владелец; детское исключено, пока не прислан `groups` (Kids в Даром — `groups=KIDS`). Без района → `[]`. При `FEED_DECK_ENABLED` — серверная колода и заголовки `X-Feed-Decision`, `X-Feed-Replace`. | 429 `rate_limit_exceeded` (120/мин, 5000/сутки, фиксированные окна; при недоступном Valkey лимит пропускается); 422 на неизвестный enum. |
| GET | `/items/mine` | юзер | Мои вещи во всех статусах, кроме `WITHDRAWN`, с полями модерации (`rejected_reason_code`, `clarify_options`, `photo_issues`, `resubmits_left` и др.). | — |
| GET | `/items/{item_id}` | юзер | Карточка. `ACTIVE` видна всем, пока жив владелец; иные статусы — владельцу и сторонам сделки по вещи (B-87); модераторские поля видит только владелец. | 404 `not_found` (в т. ч. `WITHDRAWN` для всех). |
| DELETE | `/items/{item_id}` | юзер | Снять вещь (D-23): живые `REQUESTED/AGREED/GIVER_CONFIRMED` сделки отменяются с RELEASE без штрафа, вещь → `WITHDRAWN` (строка остаётся). WS `deal:cancelled` получателям и `item:withdrawn` избранщикам. 204. | 404; 409 `item_handed_over`; 423 `item_locked` (по вещи спор). |
| PATCH | `/items/{item_id}/geo` | юзер | Поставить, сдвинуть или снять (`lat=lon=null`) точку передачи у своей вещи. Правила те же, что при публикации. `ItemRead`. | 404; 409 `geo_locked` (вещь в сделке или ушла); 422 как у пина. |
| PATCH | `/items/{item_id}/price` | юзер | Снизить цену своей вещи `ItemPriceIn {price_points}` от 1 до цены по шкале (D-150); прислать шкалу = вернуть системную. Только `ACTIVE`. `ItemRead`. | 404; 409 `price_locked`; 422 `price_out_of_range`. |
| POST | `/items/{item_id}/report` | юзер·active | Жалоба на чужую ACTIVE-вещь: при 3 уникальных жалобщиках за 7 дней (`REPORT_REMODERATE_THRESHOLD`) — одна автоматическая перепроверка. 204. | 404 (своя, не-ACTIVE, нет); 429 `report_quota_exceeded` (20/сутки). |

Ручки `/items/{item_id}/handoff` больше нет.

---

### 17.6. Свайпы — `/swipes` (`backend/app/api/swipes.py`)

Тело свайпа `SwipeRightIn`/`SwipeLeftIn` = `{item_id}` + необязательные сигналы внимания `{interaction_id, dwell_ms, photo_views, zoomed, position, session_seq, info_opened}` (пишутся в `item_interactions` только при `FEED_SIGNALS_ENABLED`, дефолт `false`).

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/swipes/right` | юзер | «В избранное» (D-18): строка `Favorite`, без денег и без заявки. 204. | 404, 422 `self_favorite`; 429 `rate_limit_exceeded` (90/мин, 3000/сутки) — только при `FEED_SIGNALS_ENABLED`. |
| POST | `/swipes/left` | юзер | «Мимо»: вещь навсегда уходит из ленты этого человека. 204. | 404; 429 как выше. |
| GET | `/swipes/missed` | юзер | «Пропущенные» (D-31): до 10 левых свайпов за 72 ч по ещё ACTIVE-вещам, новые сверху. | — |
| POST | `/swipes/missed/{item_id}/reclaim` | юзер | Отменить левый свайп, вещь возвращается в ленту. 204. | 404 `missed_swipe_not_found`; 409 `item_not_available`. |

---

### 17.7. Избранное — `/favorites` (`backend/app/api/favorites.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/favorites` | юзер | Избранные вещи Даром `FavoriteItemRead[]` с производным `state` карточки. Старый контракт для клиентов до Shop. | — |
| GET | `/favorites/all` | юзер | Единый список `FavoriteEntryRead[]`: `kind=item` (вещи) и `kind=product` (товары Shop с `saved_price`, `current_price`, `price_drop`, `sold_out`, `seen`), по времени сохранения. Товары — только при `SHOP_FEED_ENABLED`. | — |
| GET | `/favorites/unseen` | юзер | Счётчик на сердце `{count}` (новые товары, D-0.21); при выключенном Shop всегда 0. | — |
| POST | `/favorites/seen` | юзер | Погасить счётчик. При выключенном Shop — no-op. 204. | — |
| POST | `/favorites/{item_id}` | юзер | Добавить вещь (то же, что свайп вправо). На первом интересе к вещи владелице WS `item:watched` (раз в 7 дней), пуш только «малому шкафу» (≤3 активных вещей). 204. | 404, 422 `self_favorite`. |
| DELETE | `/favorites/{item_id}` | юзер | Убрать из избранного; при `FEED_SIGNALS_ENABLED` пишется след `UNFAVORITE`. 204. | — |

---

### 17.8. Сделки и чат — `/deals` (`backend/app/api/deals.py`)

Статусы `DealStatus`: `REQUESTED → AGREED → GIVER_CONFIRMED → COMPLETED`, плюс `CANCELLED`, `DISPUTED`. Ответ действий — `DealRead` (включая `post_dispute_available`, посчитанный сервером). Создание заявки — `POST /items/{item_id}/request` (§17.5). Экономика — §5.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/deals` | юзер | Мои сделки (отдающая или получатель). `status_filter=active` (дефолт) или `all`. С названием и фото вещи, `item_group_key`, `unread_count`, `last_message_at`. | — |
| GET | `/deals/incoming` | юзер | Входящие `REQUESTED` на мои вещи с профилем заявителя (рейтинг, число сделок) — для accept-карточки после оффлайна. | — |
| GET | `/deals/{deal_id}/partner` | юзер | Профиль второй стороны `CounterpartyProfile` (имя в падежах, аватар, рейтинг, `is_seed`, `deal_count`, `is_deleted`). | 404 `not_found`, 404 `partner_unavailable`. |
| POST | `/deals/{deal_id}/accept` | юзер·active | Отдающая принимает: `HOLD` цены у получателя, сделка → `AGREED`, вещь → `RESERVED`, системное сообщение в чат. Идемпотентно. WS/пуш `deal:accepted` получателю. | 404; 409 `deal_not_requested`; 422 `receiver_insufficient` (у получателя не хватило баллов, сделка отменена, вещь вернулась в ленту). |
| POST | `/deals/{deal_id}/decline` | юзер | Отдающая отклоняет `REQUESTED`: сделка `CANCELLED`, вещь в ленту. WS/пуш `deal:declined`, избранщикам `item:available`. Идемпотентно. | 404; 409 `deal_not_requested`. |
| POST | `/deals/{deal_id}/withdraw` | юзер | Получатель отзывает свою `REQUESTED`-заявку (T1d, D-97): без холда, без штрафа. WS `deal:cancelled` (`reason: RECEIVER_WITHDRAW`) и пуш отдающей только на реальном переходе. | 404; 409 `deal_not_requested`. |
| POST | `/deals/{deal_id}/giver-confirm` | юзер | Отдающая «Я отдала» (T2): → `GIVER_CONFIRMED`, баллы не двигаются. WS обеим, пуш получателю. | 404; 409 `deal_not_agreed`. |
| POST | `/deals/{deal_id}/receiver-confirm` | юзер | Получатель «Я забрала» (T3): `CREDIT` отдающей, сделка `COMPLETED`, вещь `HANDED_OVER`, рейтинги. Опц. тело `ReceiverConfirmIn {condition_ok}` (D-54). WS `deal:completed` с `role` и `credit`, пуш отдающей. | 404; 422 `giver_not_confirmed`; 409 `deal_not_confirmable`. |
| POST | `/deals/{deal_id}/cancel` | юзер | Отмена после принятия (T4a — любая сторона в `AGREED`, T4b — получатель в `GIVER_CONFIRMED`): `RELEASE`, вещь в ленту, штраф D-22. Пуш второй стороне. | 404; 422 `giver_cannot_cancel`; 409 `deal_not_cancelable`. |
| POST | `/deals/{deal_id}/dispute` | юзер | «Есть проблема» (T7), любая сторона: → `DISPUTED`, таймеры заморожены, очередь CRM. WS обеим, пуша нет. | 404; 409 `deal_not_disputable`. |
| POST | `/deals/{deal_id}/post-dispute` | юзер | «Вещь не получена?» (D-59): только получатель, только сделка, закрытая автоматически (`settled_by=AUTO`), в окне 72 ч. Тело `PostDisputeIn {reason}` (10..1000). Деньги не двигаются. WS `deal:post_disputed` отдающей. | 404; 409 `post_dispute_resolved`, `post_dispute_unavailable`, `post_dispute_window_closed`. |
| GET | `/deals/{deal_id}/chat` | юзер | История чата newest-first: `cursor` (id сообщения), `limit` (дефолт 30, clamp 1..100). Читается в любом статусе. `ChatMessageRead` с `image_status` ∈ `none`\|`ready`\|`hidden`\|`removed`; ссылка на фото только в `ready`. | 404 (не участник). |
| POST | `/deals/{deal_id}/chat` | юзер | Текст `ChatMessageCreate {text}` (1..2000). Пишется в БД до рассылки; WS `deal:message` обоим, пуш адресату не чаще раза в минуту и только если он не прочитал. 201 `ChatMessageRead`. | 404; 422 `deal_closed`. Лимита частоты нет. |
| POST | `/deals/{deal_id}/chat/photo` | юзер | Фото в чат (D-80), multipart: `photo` (≤8 МБ, ресайз 1600 px), `client_message_id` (`[A-Za-z0-9_-]{8,64}`, идемпотентность 24 ч), опц. `caption` (≤2000). Повтор того же id → 200 с уже созданным сообщением. 201 `ChatMessageRead`. | 422 `feature_disabled` (флаг `CHAT_PHOTOS_ENABLED=false` по умолчанию); 422 `bad_client_message_id`; 404; 422 `deal_closed`; 409 `upload_in_progress`; 429 `rate_limit_exceeded` (20/ч на юзера, 40/сутки на сделку, 5/мин залп); 422 `photo_too_large`, `caption_too_long`, `invalid_image`. |
| POST | `/deals/{deal_id}/chat/read` | юзер | Сдвинуть свой водяной знак прочтения (D-110), идемпотентно (`GREATEST`). 204. | 404 `deal_not_found` (код отличается от остальных ручек сделки). |

Ручки `/deals/{id}/confirm` нет: подтверждение двухфазное (`giver-confirm` + `receiver-confirm`), автозакрытие по таймеру делает воркер `workers/deal_timeout.py`.

---

### 17.9. Баллы — `/points` (`backend/app/api/points.py`)

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/points/balance` | юзер | `BalanceRead {balance, available, held, committed}`: `available` = Σ журнала (поле `balance` — его копия для старых клиентов), `held` — заморожено живыми `AGREED`/`GIVER_CONFIRMED`/`DISPUTED`, `committed` — зарезервировано живыми `REQUESTED` (D-97). | — |
| GET | `/points/transactions` | юзер | История журнала `PointsTransactionRead[] {id, type, amount, related_item_id, related_interest_id, created_at}`, новые сверху; `page`, `limit` (дефолт 20, clamp 1..100). Типы: `SIGNUP_BONUS`, `HOLD`, `RELEASE`, `CREDIT`, `DEBIT`, `REFERRAL_REWARD`, `REFERRAL_CLAWBACK`, `PROMO`. Поле `related_interest_id` — наследие до D-18. | — |

Мутирующих ручек у `/points` нет: баланс меняется только побочно (заявка/сделка, бонус при первом входе, реферал, промокод, решения модератора).

---

### 17.10. Промокод пользователя — `/promo` (`backend/app/api/promo.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/promo/redeem` | юзер·active | Погасить код `PromoRedeemIn {code}` (≤32). Одна ручка и для одноразовых кодов (D-151), и для кодов листовок (D-166): сначала ищется одноразовый, затем кампания. Ответ `PromoRedeemOut {points, balance}`, в журнале строка `PROMO`. | 503 `promo_disabled` (флаг `PROMO_ENABLED=false` по умолчанию или пустой `PROMO_CODE_HMAC_KEY`); 400 `promo_invalid` — единый ответ на любой содержательный отказ (нет кода, погашен, истёк, отозван, модератор, оператор CRM или посевной аккаунт, возраст аккаунта меньше `PROMO_MIN_ACCOUNT_AGE_HOURS` = 1 ч, лимит человека 100 баллов пожизненно, суточная эмиссия одноразовых кодов 100 баллов; у кодов листовок — свой суточный бюджет 500 баллов и суточный потолок на код); 429 `rate_limit_exceeded` (5/ч и 20/сутки на юзера, 20/ч на подсеть; после 10 неудач за сутки — блок на 24 ч); 503 `promo_busy`. |

---

### 17.11. SWAP Shop — `/shop` (`backend/app/api/shop.py`)

Весь роутер за зависимостью `require_shop_enabled`: при `SHOP_FEED_ENABLED=false` (дефолт) **каждая** ручка отвечает 404 `not_found`. Продукт — §3, ранжирование — §4. Заказа внутри приложения нет: уход в магазин по партнёрской ссылке. `user_id` наружу не уходит, `subid` ссылки — хэш сессии. Тело-решение `ShopDecisionIn` = сигналы внимания (как у свайпа) + `explore`; журнал решений пишется только при `FEED_SIGNALS_ENABLED`. Лимит действий (`favorite`, `wardrobe`, `photos`, `skip`, `out`): 60/мин и 1500/сутки на действие; ленты: 120/мин и 5000/сутки; окна фиксированные, при недоступном Valkey пропускаются, 429 долетает.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/shop/feed` | юзер | Лента товаров `ShopFeedPage {items: ShopFeedCard[], next_cursor}`. `position` = `main` (дефолт) \| `kids`, `cursor` (строка), `limit` 1..50 (дефолт 20), фильтры `categories` (≤50), `sizes`, `price_max` (0..10 000 000 ₽), `stores` (≤50). Первая страница пишет `shop_feed_loaded`. | 422 `bad_cursor`; 429. |
| GET | `/shop/filters` | юзер | Шторка фильтров `ShopFilters {categories, sizes, price_presets, stores, only}` для `position`. | — |
| GET | `/shop/products/{product_id}` | юзер | Карточка `ShopProductDetail` (SKU с размерами и остатками, атрибуты, описание, маркировка рекламы `ad_mark_text`/`erid`, юрлицо и ИНН магазина, `destination_host`). | 404 `not_found`. |
| POST | `/shop/products/{product_id}/favorite` | юзер | Сердце. Опц. тело `ShopDecisionIn`. Ответ `{unseen_count}`. | 404; 422 `sold_out`; 429. |
| DELETE | `/shop/products/{product_id}/favorite` | юзер | Снять сердце. Опц. тело `ShopDecisionIn`. Ответ `{unseen_count}`. | — |
| POST | `/shop/products/{product_id}/skip` | юзер | «Мимо»; тело `ShopSkipIn` (+`filtered`). Идемпотентно. 204. | 404; 429. |
| POST | `/shop/products/{product_id}/photos` | юзер | Сигнал «человек листает фото — доготовь остальные кадры» (задача ARQ). 202 без тела. | 404; 429. |
| POST | `/shop/products/{product_id}/out` | юзер | Уход в магазин: тело `ShopOutIn {sku_id}` опц. → `ShopOutResponse {url}` (партнёрская ссылка с `subid`). Пишет `shop_out_clicks` и отдельной транзакцией намерение для вкуса. | 404 (`Товар не найден`, `Размер не найден`, `Ссылка магазина недоступна`); 429. |
| POST | `/shop/products/{product_id}/wardrobe` | юзер·active | Товар в гардероб до покупки (идемпотентно). Опц. тело `ShopWardrobeIn {entry}`. Ответ `ShopWardrobeResponse {in_wardrobe, wardrobe_item_id}`. | 404 при `WARDROBE_ENABLED=false`; 404; 422 `sold_out`, `product_not_addable`; 429 (лимит действий) и 429 `wardrobe_shop_quota_exceeded` (20/сутки бесплатных; платный кадр списывает общий с лентой бакет 20/сутки). |
| DELETE | `/shop/products/{product_id}/wardrobe` | юзер | Убрать товар из гардероба (идемпотентно). `{in_wardrobe: false}`. | 404 при `WARDROBE_ENABLED=false`. |
| GET | `/shop/stores/{store_id}` | юзер | Страница магазина `ShopStoreRead` (реквизиты, условия, города, `products_count`, товары, `next_cursor`); `cursor`, `limit` 1..60 (дефолт 30). | 404 `not_found`. |

Kids — не отдельный роутер: это `position=kids` в `/shop/feed` и `/shop/filters`.

---

### 17.12. Гардероб, образы, образ дня — `/wardrobe` (`backend/app/api/wardrobe.py`)

Весь роутер за `require_wardrobe_enabled`: при `WARDROBE_ENABLED=false` (дефолт) **каждая** ручка → 404. Продукт — §8, платная примерка образа — §9. Вещь шкафа — `WardrobeItemRead` (`source_type` ∈ `OWN`\|`FEED_ITEM`\|`SHOP_PRODUCT`, `bg_status`, `display_mode`, `photo`, `given_away`, `item_status` в огрублённой вокабуле для чужих вещей, живая карточка товара `shop_product`, поля разбора). Образ — `LookRead`. С D-142 потолков числа вещей в шкафу **нет**; ограничены темп пополнения и число образов/полок.

**Вещи шкафа**

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/wardrobe/items` | юзер·active | Своя вещь, multipart: `photo` (≤8 МБ) + опц. `group_key`, `title`, `custom_category_id`, `warmth` (`LIGHT`\|`MID`\|`WARM`), `category_key`, `visual_attrs` (JSON-строка ≤4096, мусор молча игнорируется), `source` (`camera`\|`gallery_single`\|`batch`, только аналитика). Ставит вырезку фона. 201. | 429 `wardrobe_upload_quota_exceeded` (30/сутки); 422 `photo_too_large`, `invalid_image`, `bad_group`, `bad_category`; 404 (чужая полка). |
| POST | `/wardrobe/items/from-feed` | юзер·active | Импорт вещи из ленты `AddFeedItemIn {item_id}` (идемпотентно). Вырезка ставится с задержкой 6 с (окно отмены). 201. | 404 `item_not_found`; 422 `item_not_addable`; 429 `wardrobe_feed_quota_exceeded` (20/сутки, списывается только при создании строки). |
| GET | `/wardrobe/items` | юзер | Список. Без `envelope` — голый массив (старые бандлы); `envelope=1\|true\|yes\|on` → `WardrobeItemsPage {items, total, own_total, own_live_total, shop_total, counts, limits, next_cursor}`. С `limit` — постраничная выдача (`cursor`), без него — весь шкаф до `WARDROBE_LIST_HARD_MAX` = 200. | — |
| GET | `/wardrobe/review-deck` | юзер | Колода разбора «Витрина» (D-142), `limit` 1..50 (дефолт 8). | — |
| GET | `/wardrobe/items/{wardrobe_item_id}` | юзер | Одна вещь. | 404. |
| PATCH | `/wardrobe/items/{wardrobe_item_id}/display-mode` | юзер | `SetDisplayModeIn {display_mode}`: `AUTO` \| `ORIGINAL` (с фоном/без, D-66). | 404. |
| PATCH | `/wardrobe/items/{wardrobe_item_id}/group` | юзер | `SetGroupIn {group_key}`. | 404; 422 `bad_group`. |
| PATCH | `/wardrobe/items/{wardrobe_item_id}/custom-category` | юзер | `SetCustomCategoryIn {custom_category_id}` — перенос на свою полку (D-94). | 404. |
| PATCH | `/wardrobe/items/{wardrobe_item_id}/title` | юзер | `SetTitleIn {title}` (≤120). | 404. |
| POST | `/wardrobe/items/{wardrobe_item_id}/review` | юзер | Решение разбора `ReviewItemIn {decision}`: `keep` \| `later` \| `reset` (D-137). Ответ — вещь целиком. | 404; 422 `wardrobe_item_not_own`; 429 (300/ч). |
| POST | `/wardrobe/items/{wardrobe_item_id}/retry-bg-removal` | юзер·active | Повторить вырезку фона. | 404; 409 `bg_not_failed`; 422 `bg_retry_limit` (2 попытки). |
| DELETE | `/wardrobe/items/{wardrobe_item_id}` | юзер | Удалить вещь из шкафа. 204. | 404. |
| PUT | `/wardrobe/items-order` | юзер | Ручной порядок `ItemsOrderIn {ids}` (≤300). 204. | — |

**Полки и комод**

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/wardrobe/categories` | юзер | Свои полки `[{id, name}]`. | — |
| POST | `/wardrobe/categories` | юзер | Создать полку `{name}` (1..24, буквы и цифры). Идемпотентно: полка с тем же именем (без учёта регистра) возвращается как есть, дубля и 409 нет. 200. | 422 `bad_category_name`, 422 `too_many_categories` (8). |
| PATCH | `/wardrobe/categories/{custom_category_id}` | юзер | Переименовать полку. | 404; 422 `bad_category_name`; 409 `duplicate_category`. |
| DELETE | `/wardrobe/categories/{custom_category_id}` | юзер | Удалить полку. 204. | 404. |
| GET | `/wardrobe/drawer-order` | юзер | Порядок ящиков комода `{order}`. | — |
| PUT | `/wardrobe/drawer-order` | юзер | Сохранить порядок `{order}` (≤64). | — |
| GET | `/wardrobe/drawer-colors` | юзер | Расцветки ящиков `{colors}` (D-99). | — |
| PUT | `/wardrobe/drawer-colors` | юзер | Сохранить словарь расцветок целиком (≤64 ключей). | — |

**Модель для примерки и образ дня**

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/wardrobe/model` | юзер | Каталог готовых фигур, выбранная фигура и примеры фото `TryOnModelRead`. | — |
| PUT | `/wardrobe/model` | юзер·active | Выбрать готовую фигуру `SetModelPresetIn {preset_id}`; своё фото удаляется из хранилища. Сегодняшние кадры не перерисовываются (D-123). | 422 `model_preset_unknown`. |
| POST | `/wardrobe/model/photo` | юзер·active | Своё фото в полный рост как модель (multipart `photo`, приватный префикс). | 429 `tryon_model_photo_quota_exceeded` (10/сутки); 422 `photo_too_large`, `invalid_image`. |
| GET | `/wardrobe/daily` | юзер·active | Образ дня (§3.3 спеки гардероба): `DailySlateRead {date, reveal, hidden, tryon_quota_reached, rotation_exhausted, variety_short, looks, missing_groups, weather}`. Подбирается раз в сутки (UTC). Ставит отрисовку на фигуре: на своём фото — только с трансграничным согласием (D-122), не больше 3 отрисовок в сутки, при `DAILY_LOOK_RENDER_ENABLED=false` (дефолт `true`) не ставит. Упор в кап — не ошибка, а `tryon_quota_reached=true`. Погода необязательна. | — |
| POST | `/wardrobe/daily/revealed` | юзер | Полноэкранный показ образа дня состоялся (D-120). 204. | — |

**Образы**

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/wardrobe/looks` | юзер | Создать образ `CreateLookIn {title}`. 201. | 422 `wardrobe_looks_full` (20; образы дня не в зачёте). |
| GET | `/wardrobe/looks` | юзер | Мои образы. | — |
| GET | `/wardrobe/looks/{look_id}` | юзер | Один образ. | 404. |
| PATCH | `/wardrobe/looks/{look_id}` | юзер | Переименовать `RenameLookIn {title}`. | 404; 400 `look_is_daily`. |
| DELETE | `/wardrobe/looks/{look_id}` | юзер | Удалить образ (и кадр примерки). 204. | 404; 400 `look_is_daily`. |
| PUT | `/wardrobe/looks/{look_id}/items` | юзер | Положить вещь в слот `SetLookItemIn {wardrobe_item_id, slot}`; слоты `TOP`, `BOTTOM`, `DRESS`, `OUTERWEAR`, `FOOTWEAR`, `BAG`, `ACCESSORY`. | 404; 400 `look_is_daily`; 422 `look_slot_mismatch`, `look_accessories_full` (6). |
| DELETE | `/wardrobe/looks/{look_id}/items/{wardrobe_item_id}` | юзер | Убрать вещь из образа. Ответ `LookRead`. | 404; 400 `look_is_daily`. |
| PUT | `/wardrobe/looks/{look_id}/mannequin` | юзер | Силуэт под вещами `{on}` (D-119). Разрешено и образу дня. | 404. |
| PUT | `/wardrobe/looks/{look_id}/layout` | юзер | Ручная раскладка сцены `SetLookLayoutIn {items: [{wardrobe_item_id, layout {dx, dy, scale, deg, z}}]}`. | 404. |
| POST | `/wardrobe/looks/{look_id}/save` | юзер | Сохранить образ дня к себе копией (кадр копируется под новым ключом). 201. | 404; 422 `look_not_daily`, `wardrobe_looks_full`. |
| POST | `/wardrobe/looks/{look_id}/hide` | юзер | Скрыть сегодняшнее предложение (D-121), новое взамен не собирается. 204. | 404; 400 `not_daily`, если образ не дневной. |
| POST | `/wardrobe/looks/{look_id}/unhide` | юзер | Отменить скрытие. 204. | 404; 400 `not_daily`. |
| POST | `/wardrobe/looks/{look_id}/tryon` | юзер·active | Платная примерка образа цепочкой fashn (multipart `file` — фото тела). 202 `LookTryOnAccepted {steps, total, promo, free_looks_left}`, результат по WS `look:tryon_step` / `look:tryon_done` / `look:tryon_partial` / `look:tryon_failed`. Списание: промо (`WARDROBE_TRYON_PROMO_ENABLED=false` по умолчанию) → 1 бесплатный образ (`WARDROBE_TRYON_FREE_LOOKS`) → кошелёк `LOOK`; при неполном успехе воркер возвращает. | Порядок: 403 `trans_border_consent_required` → 402 `look_no_credits` → 429 `look_tryon_quota_exceeded` (20/сутки) → 429 `look_tryon_in_progress` → 404 → 422 `look_tryon_nothing_wearable`, `look_tryon_too_many` (>4 вещей) → 422 `photo_too_large` → 503 `look_tryon_enqueue_failed`. |

Примерка одной вещи из ленты — не здесь, а `POST /tryon` (§17.14).

---

### 17.13. Распознавание фото — `/vision` (`backend/app/api/vision.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/vision/detect` | юзер·active | Stateless-распознавание вещи по фото (D-67), multipart: `photo`, `flow` = `feed` \| `wardrobe`, опц. `category_hint`. Ответ `VisionDetectRead {group_key, title, custom_category_id, warmth, category_key, visual_attrs}` для префилла пустых полей. Без трансграничного согласия, с битым/большим фото, при `flow=wardrobe` и выключенном гардеробе или при сбое провайдера — 200 с пустыми полями. | 422 `invalid_flow`; 429 `vision_detect_quota_exceeded` (60/сутки, считается только реальный платный вызов). |

---

### 17.14. Примерка одной вещи — без префикса (`backend/app/api/tryon.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/tryon` | юзер·active | Синхронная примерка вещи из ленты на фото тела (multipart `item_id`, `file`). Фото тела сначала пишется в РФ-хранилище, после ответа провайдера удаляется. Списывает 1 кредит `TRYON` до вызова, при любом сбое возвращает. Ответ `TryOnOut {result_id, result_url, remaining_today}` (`remaining_today` = баланс кошелька после списания, имя поля историческое). | 403 `trans_border_consent_required`; 402 `tryon_no_credits`; 404 `item_unavailable`; 422 `tryon_not_available` (группа не примеряется); 422 `photo_too_large`, `invalid_image`; 429 `tryon_quota_exceeded` (30/сутки поверх кредитов); 502 `tryon_failed` (сбой провайдера, кредит возвращается). |
| GET | `/tryon/results` | юзер | Мои сохранённые примерки со свежими ссылками `TryOnResultOut[]`; `limit` 1..50. | — |

---

### 17.15. Касса D-55 — без префикса (`backend/app/api/billing.py`)

Два независимых кошелька кредитов: `TRYON` (одиночные примерки) и `LOOK` (образы). Касса считается включённой при `BILLING_ENABLED=true` (дефолт `false`) **и** заданных `YOOKASSA_SHOP_ID`/`YOOKASSA_SECRET_KEY`. Продукт и цены — §9.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/billing/products` | публичный | Витрина цен для лендинга `BillingCatalogOut {enabled, products [{key, credits, price_rub, wallet}], free_tryon_credits, free_look_credits}`. | — |
| GET | `/billing/config` | юзер | `BillingConfigOut {enabled, products, balance, look_balance}`: `balance` — кошелёк TRYON. Полей `free_tryon_credits`/`free_look_credits` здесь нет. | — |
| GET | `/billing/balance` | юзер | `{balance, look_balance}`. | — |
| POST | `/billing/nudge` | юзер | Клиент показал экран «кредиты кончились» → бот может написать (если привязан, есть согласие, касса включена, не чаще раза в сутки на кошелёк). Тело `{wallet: tryon\|look}`. Всегда 204. | 429 (20/ч). |
| POST | `/billing/payments` | юзер·active | Создать платёж ЮKassa `PaymentCreateIn {product_key, channel: app\|landing\|bot}` → `PaymentCreateOut {payment_id, confirmation_url}`. Платформу сервер не проверяет. | 503 `billing_disabled`; 422 `unknown_product`; 502 `payment_provider_unavailable`; 429 (10/ч). |
| POST | `/billing/webhook/{path_secret}` | секрет в пути | Вебхук ЮKassa. `path_secret` сверяется с `BILLING_WEBHOOK_PATH_SECRET` (пустой → 404 всегда). Телу не верит: статус платежа перечитывается из API ЮKassa. Зачисление → WS `billing:credited`, возврат → `billing:refunded`. `{"ok": true}`. | 404 `not_found`; 503 `webhook_retry` (нерешённый случай — просим ЮKassa повторить). |

---

### 17.16. Рефералы D-132 — `/referrals` (`backend/app/api/referrals.py`)

Награда пригласившей — `REFERRAL_REWARD_POINTS` (дефолт `0` = начислений нет), кап 5 начислений в сутки. Без `REFERRAL_PHONE_HMAC_KEY` заявки с номером не сохраняются (ответ всё равно «ок»). SMS отсюда не отправляется никогда.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| GET | `/referrals/me` | юзер·active | Моя ссылка (создаётся лениво) и статистика `{token, link, credited_count, points_earned}`. | — |
| GET | `/referrals/resolve/{token}` | публичный | Жива ли ссылка `{valid}`; имени пригласившей не отдаёт, мусорный токен → `valid:false`, не 404. | 429 (60 за 5 мин на IP). |
| POST | `/referrals/claim-phone` | публичный | Форма «оставь номер» `ReferralClaimIn {token, phone, hp, captcha_token}`: сохраняет HMAC номера на 30 дней. Ответ одинаков на всех исходах `{ok: true}` (honeypot, мусорный токен, уже зарегистрированный номер, потолок токена). | 422 `captcha_failed` (при `CAPTCHA_ENABLED`, дефолт `false`); 429 (3 за 5 мин и 40/сутки на IP, 120/сутки на подсеть, 1000/сутки глобально, 10 разных номеров в сутки на пару токен+подсеть). |
| GET | `/referrals/pending` | юзер | Ждёт ли меня приглашение (по HMAC моего подтверждённого номера): `{referrer_name}` или `null`. | — |
| POST | `/referrals/confirm` | юзер | «Да, всё верно» → терминальная связь `Referral` + начисление, если награда включена. Всегда `{ok: true}`. | — |
| POST | `/referrals/decline` | юзер | «Это не я» → заявка удаляется физически, в т. ч. из Valkey. `{ok: true}`. | — |

---

### 17.17. Обратная связь — `/feedback` (`backend/app/api/feedback.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/feedback` | юзер | «Написать нам» (D-72) `FeedbackCreateIn {kind: BUG\|WISH\|OTHER, text (1..2000), app_version, platform: IOS\|ANDROID}`. 201 `{id}`. | 429 `feedback_quota_exceeded` (10/сутки; только эта ручка). |
| GET | `/feedback` | юзер | Мои обращения с ветками ответов команды (D-128), `has_unread_reply`; `page` (1..20 000), `limit` (clamp 1..50). | 422 на `page` вне диапазона. |
| POST | `/feedback/{feedback_id}/read` | юзер | Отметить ветку прочитанной (идемпотентно). 204. | 404 `feedback_not_found`. |

---

### 17.18. Заявка на вывоз вещей — `/pickup-requests` (`backend/app/api/pickup.py`)

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/pickup-requests` | публичный | Форма лендинга «Заберём и выложим сами» (D-78) `PickupRequestIn {contact_name, phone, city, district, items_estimate: UP_TO_5\|FROM_6_TO_15\|MORE_THAN_15, comment, captcha_token, captcha_unavailable, hp_website, ym_client_id, form_open_ms, utm_*, click_id, click_id_kind}`. Всегда 201 `{ticket}`: honeypot и форма быстрее 3 с — тихий дроп со случайным номером; повтор с того же телефона за 24 ч — номер существующей заявки. Сигнал оператору в Telegram после ответа. | 422 `captcha_failed` (при `CAPTCHA_ENABLED`); 429 (1 за 5 мин и 3/сутки на IP, 200/сутки глобально; путь «капча не загрузилась» — 1/ч на IP и 20/сутки глобально; ветка дедупа тоже списывает суточное окно IP); 500 `pickup_ref_exhausted`. |

---

### 17.19. Офлайн-события для пользователя — `/events` (`backend/app/api/events.py`, `router`)

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/events/active` | юзер | Опубликованные незавершённые события в городе пользователя, ближайшие первыми, с per-user `seen` (D-49). Без города → `[]`. | — |
| GET | `/events/{event_id}` | юзер | Карточка события (только `PUBLISHED`/`ENDED`); точный адрес и координаты площадки. | 404 для `DRAFT`, `CANCELLED`, несуществующего. |
| POST | `/events/{event_id}/seen` | юзер | Отметить показ (идемпотентно): overlay показан, дальше только плашка. 204. | 404. |

CRM-сторона событий — §17.26.

---

### 17.20. Пуш-токены — `/push` (`backend/app/api/push.py`)

Согласие на доставку здесь не проверяется: оно читается в момент отправки (D-129). Провайдер — `PUSH_PROVIDER` (`noop` по умолчанию, `live` на проде). Уведомления — §12.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/push/register` | юзер | Upsert по токену `{device_token, platform: fcm\|ios\|rustore, app_version}`: токен переезжает к последнему вошедшему; у человека хранится не больше 10 свежих токенов. `rustore` принимается временно, транспорта под него нет. 204. | 422 (формат токена `[A-Za-z0-9_:.-]{1,500}`, платформа, версия ≤20); 429 (30/ч). |
| DELETE | `/push/register` | юзер | Снять свой токен `{device_token}` (идемпотентно). 204. | 422 на формат. |

---

### 17.21. Клиентская аналитика и логи — без префикса (`backend/app/api/analytics.py`, `backend/app/api/client_logs.py`)

Смысл событий — §19.

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/analytics/batch` | юзер | Батч событий мобилки (D-60) `{events (1..50): [{type: "client:…", client_event_id, at, props}], launch_id, platform, app_version, update_id, update_created_at}`. Событие вне allowlist, с незнакомым экраном/целью/`schema_v` или ПД-ключом в props — тихий дроп этого события; дедуп по `client_event_id` 48 ч; `session_id` считает сервер. Обновляет `users.last_platform`, `last_app_version`, `last_update_id`, `last_app_seen_on`. 204. | 422 на структурно кривой батч; 429 (200/ч, фиксированное окно). |
| POST | `/analytics/acquisition` | публичный | Клик «скачать» на лендинге с UTM `{utm_source, utm_medium, utm_campaign, utm_content, utm_term, click_id, click_id_kind, platform}` — мост «реклама → регистрация». 204. | 429 (30/мин на IP). |
| POST | `/analytics/public-batch` | публичный | Pre-auth телеметрия экранов входа: батч ≤10 событий, закрытые словари типов/экранов/props, идентификатор — только `launch_id`. Всегда 204 на структурно валидное тело; перебор суточной квоты запуска (10) или глобальной (200 000/сутки) — тихий дроп. | 422 на форму; 429 (30/мин на подсеть). |
| POST | `/client-logs` | юзер | JS-краши и ошибки `{events (1..20): [{level: error\|warn\|info, msg (≤4000), at}], app_version, platform}` → логгер `swap.client` (бюджет 12 000 символов на батч). 204. | 422; 429 (30/ч). |

---

### 17.22. (резерв) Нет роутеров, подключённых условно

В проекте нет роутеров, которые существуют в коде, но не подключены в `main.py`, и нет роутеров, подключаемых по флагу. Раздел оставлен, чтобы номер не переиспользовали.

---

### 17.23. WebSocket — `/ws` (`backend/app/api/ws.py`)

| Тип | Путь | Доступ | Что делает |
|---|---|---|---|
| WS | `/ws` | JWT на handshake | Персональная комната пользователя. Токен — в `Sec-WebSocket-Protocol: bearer, <jwt>` (предпочтительно, сервер отвечает подпротоколом `bearer`) или `?token=` (совместимость). Нет токена, невалиден, аккаунт удалён, под баном или это операторская учётка → close `4001`. Входящие кадры игнорируются. |

Доставка из воркеров идёт через Valkey-фанаут (`backend/app/ws/manager.py`). События сервер → клиент (поле `type`, источники по коду):

- **Сделки:** `deal:requested` (`api/items.py`); `deal:accepted`, `deal:declined`, `deal:giver_confirmed`, `deal:completed` (с `role`, у отдающей `credit`), `deal:cancelled` (у отзыва `reason: RECEIVER_WITHDRAW`), `deal:disputed`, `deal:post_disputed`, `deal:message` (`api/deals.py`); `deal:resolved`, `deal:completed`, `deal:post_dispute_resolved`, `deal:cancelled` (`api/admin.py`); `deal:cancelled` при снятии вещи (`api/items.py`); `deal:cancelled`, `deal:completed`, `deal:reminder` (`workers/deal_timeout.py`).
- **Вещи:** `item:moderated` (`services/moderation_service.py`, `api/admin.py`), `item:watched` (`api/favorites.py`), `item:available` (`api/deals.py`, `workers/deal_timeout.py`), `item:withdrawn` (`api/items.py`, `api/admin.py`).
- **Офлайн-события:** `event:published`, `event:updated`, `event:cancelled` (`api/events.py`), `event:ended` (`workers/events_expiry.py`).
- **Касса:** `billing:credited`, `billing:refunded` (`api/billing.py`, `workers/billing_reconcile.py`).
- **Примерка образа:** `look:tryon_step`, `look:tryon_done`, `look:tryon_partial`, `look:tryon_failed` (`workers/look_tryon.py`).
- **Обращения:** `feedback:replied` (`api/admin.py`).

Событий `interest:*` и `item:handoff_offer` в коде нет.

---

### 17.24. CRM: модерация, споры, люди, очереди — `/admin` (`backend/app/api/admin.py`)

47 ручек. Все под «модератор», кроме отмеченных. CRM целиком — §15.

**Вход, выход, пасскеи (D-49, D-87, D-139)**

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/admin/login` | публичный | `AdminLoginIn {password, login?}`. Без `login` — общий пароль `ADMIN_PASSWORD` для `ADMIN_USER_ID`; с `login` — именная учётка (scrypt). Ответ `AdminTokenOut`: `access_token`, либо `mfa_required=true` + `pending_token` (если у учётки есть ключи), у приглашённой без ключей — `must_enroll_passkey=true`. | 403 `admin_login_disabled` (пустой `ADMIN_PASSWORD`), 401 `invalid_password`, 403 `admin_misconfigured`, 401 `invalid_credentials`; 429 (10 за 5 мин на IP, 10 за 15 мин на логин). |
| POST | `/admin/passkeys/verify/begin` | pending-токен | Опции WebAuthn-аутентификации. | 401 `unauthorized`; 400 `webauthn_no_keys` (нет рабочих ключей). |
| POST | `/admin/passkeys/verify/finish` | pending-токен | `{credential}` → `AdminTokenOut {access_token}` с `amr=webauthn`; pending-токен гасится. | 401; 400 `webauthn_verify_failed`, `webauthn_challenge_expired`. |
| GET | `/admin/passkeys` | модератор | Мои ключи. | — |
| POST | `/admin/passkeys/register/begin` | модератор | Опции регистрации ключа. | — |
| POST | `/admin/passkeys/register/finish` | модератор | `{label, credential}` → 201 `PasskeyOut`. Первый ключ приглашённой учётки отзывает её сессию одного пароля. | 400 `webauthn_register_failed`, `webauthn_challenge_expired`. |
| POST | `/admin/passkeys/{key_id}/disable` | модератор | Выключить ключ (пишется в аудит). | 404 `passkey_not_found`; 409 `passkey_last_one` у приглашённой. |
| POST | `/admin/passkeys/{key_id}/enable` | модератор | Включить ключ. | 404. |
| DELETE | `/admin/passkeys/{key_id}` | модератор | Удалить ключ. 204. | 404; 409 `passkey_last_one`. |
| POST | `/admin/logout` | модератор | Отозвать текущий токен (денайлист `jti`). 204. | — |

**Сделки и споры**

| Метод | Путь | Что делает | Ошибки |
|---|---|---|---|
| GET | `/admin/deals` | Очередь сделок: `status` (дефолт `DISPUTED`), `post_disputed=true` → открытые пост-споры (`status` игнорируется), `page`, `limit` (1..50). | — |
| GET | `/admin/deals/{deal_id}` | Сделка + полный транскрипт чата. Фото чата выдаются только при поводе (спор, пост-спор, жалоба), иначе `hidden` без ссылки; факт чтения логируется. | 404. |
| POST | `/admin/deals/{deal_id}/resolve?outcome=giver\|receiver` | Вердикт по спору (T8): `giver` → CREDIT, `COMPLETED`; `receiver` → возврат + штраф/бан отдающей (D-22). Параметр — query, не тело. WS и пуш обеим. | 404; 409 `deal_not_disputed`; 422 на `outcome`. |
| POST | `/admin/deals/{deal_id}/post-dispute/resolve?outcome=REJECTED\|FRAUD_CONFIRMED` | Вердикт по пост-спору (D-59): `FRAUD_CONFIRMED` → DEBIT обманщице (не ниже нуля), RELEASE получателю, штраф/бан; сделка остаётся `COMPLETED`. | 404; 409 `post_dispute_not_open`. |
| DELETE | `/admin/chat-messages/{message_id}/photo` | Удалить фото из сообщения чата, сообщение остаётся (D-80), запись в аудит. Идемпотентно, 204. | 404. |

**Модерация вещей**

| Метод | Путь | Что делает | Ошибки |
|---|---|---|---|
| GET | `/admin/moderation/queue` | FIFO очередь `NEEDS_REVIEW` (D-27), `page`, `limit` 1..50. | — |
| GET | `/admin/moderation/audit` | Свежие вердикты нейромодерации с рассуждением (D-85), только чтение; фильтры `branch` (`adult`\|`kids`), `status`, `group_key`. | — |
| POST | `/admin/moderation/items/{item_id}/approve` | Ручной аппрув `ManualApproveIn {condition, category_id}` → ACTIVE с ценой. WS и пуш владелице. | 404; 422 `not_in_review`, `category_not_found`. |
| POST | `/admin/moderation/items/{item_id}/reject` | Ручной отказ `ManualRejectIn {reason}` → REJECTED. | 404; 422 `not_in_review`. |
| GET | `/admin/moderation/live` | Вещи в обороте — очередь снятия (D-103): `q` (≤80), `taken_down`, `page`, `limit`. | — |
| POST | `/admin/moderation/items/{item_id}/takedown` | Снять опубликованную вещь `TakedownIn {reason, reason_text (10..200), moderator_label}`: живые сделки отменяются с RELEASE. Ответ `{id, status, rejected_reason, cancelled_deals, released_points}`. | 404; 409 `item_handed_over`; 422 `item_not_live`; 423 `item_locked`. |
| POST | `/admin/moderation/items/{item_id}/restore` | Вернуть снятую вещь в ленту (сделки не воскресают). | 404; 422 `not_taken_down`, `item_not_taken_down`, `item_unpriced`, `owner_deleted`; 409 `photos_purged`. |

**Жалобы на людей, люди, баны**

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/admin/user-reports` | модератор | Очередь жалоб (дефолт открытые, `resolved=true` — закрытые), сортировка по числу уникальных жалобщиков. | — |
| POST | `/admin/user-reports/{report_id}/resolve` | модератор | Вердикт `{resolution: DISMISSED\|WARNED\|BANNED}`; `BANNED` = временный бан D-22. 204. | 404; 409 `already_resolved`. |
| GET | `/admin/users` | модератор | Люди: `q` (номер, имя, id), `banned`, `seed`, `tg`, `page`, `limit` (1..100, дефолт 30). | — |
| GET | `/admin/users/stats/telegram` | модератор | Сколько людей достижимы ботом. | — |
| GET | `/admin/users/{user_id}` | модератор | Карточка: профиль, согласия, баллы (`points`, `points_held`, `points_committed`), сделки, атрибуция, все вещи. | 404. |
| POST | `/admin/users/{user_id}/ban` | модератор | Бан `{days (1..365, дефолт FRAUD_BAN_DAYS=30), reason (≤200)}`. Отнимает действия, не вход. | 404; 422 `validation_error` (`days` вне 1..365 отсекает схема; сервисный `bad_ban_days` снаружи недостижим); 409 `cannot_ban_moderator`, `user_deleted`. |
| POST | `/admin/users/{user_id}/unban` | модератор | Снять бан досрочно (в аудит). Тело то же `AdminUserBanIn` и обязательно (хотя бы `{}`), `reason` уходит в аудит, `days` игнорируется. | 404. |

**Обращения, вывоз, касса**

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/admin/feedback` | модератор | Очередь «Написать нам»: без `status` — открытые (`NEW`+`SEEN`), фильтр `kind`, ветки ответов с автором, `user_deleted`. | — |
| POST | `/admin/feedback/{feedback_id}/status` | модератор | `{status}` только вперёд `NEW → SEEN → DONE`. 204. | 404; 409 `invalid_transition`. |
| POST | `/admin/feedback/{feedback_id}/reply` | модератор | Ответ автору `{text (1..2000)}` (D-128), `NEW → SEEN`; WS и пуш `feedback:replied`. 201. | 404. |
| GET | `/admin/pickup-requests` | модератор | Очередь заявок на вывоз: без `status` — открытые, `city` (≤80). Телефон виден только здесь. | — |
| POST | `/admin/pickup-requests/{request_id}/status` | модератор | `PickupStatusIn {status, decline_reason, scheduled_for}`: `NEW → CONTACTED → SCHEDULED → COMPLETED` или `DECLINED`. 204. | 404; 409 `invalid_transition`; 422 `decline_reason_required`, `visit_date_required`, `visit_date_past`. |
| POST | `/admin/billing/adjust` | супер-админ | Коррекция баланса кредитов по обращению `{user_id, amount (−1000..1000), ticket (3..64), wallet: tryon\|look (дефолт tryon)}`; идемпотентно по `ticket`. | 402 `tryon_no_credits` / `look_no_credits`, если списание уводит кошелёк в минус. |

**Посевные аккаунты (D-86)**

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/admin/seed-accounts` | модератор | Список посевных аккаунтов со счётчиками. | — |
| POST | `/admin/seed-accounts` | модератор | Завести `{slug (3..40), name, city, bio}`. 201. | 409 `seed_slug_taken`. |
| POST | `/admin/seed-accounts/{seed_id}/pause` | модератор | Пауза: токены не выдаются, публиковать нельзя. | 404 `seed_not_found`. |
| POST | `/admin/seed-accounts/{seed_id}/resume` | модератор | Снять паузу. | 404. |
| POST | `/admin/seed-accounts/{seed_id}/token` | модератор | Выдать seed-токен `{access_token, expires_in}` (60 мин, один живой; аудит). Дальше CRM ходит обычными ручками приложения. | 404; 409 `seed_paused`. |
| DELETE | `/admin/seed-accounts/{seed_id}` | супер-админ | Удалить посевной аккаунт через общий `delete_account` (аудит). 204. | 404; 409 `active_deal_exists`. |

**Адресаты служебных уведомлений (D-88)**

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/admin/notify-targets` | модератор | Адресаты с вычисленной `deliverable`. | — |
| GET | `/admin/notify-targets/candidates` | модератор | Поиск людей с живой привязкой бота (`q`), `can_add` только модераторам. | — |
| POST | `/admin/notify-targets` | модератор | Добавить модератора `{user_id}`. 201. | 404 `user_not_found`; 403 `target_not_moderator`; 409 `target_no_consent`, `target_no_link`, `target_exists`. |
| PATCH | `/admin/notify-targets/{target_id}` | модератор | `{enabled}`. | 404 `target_not_found`. |
| DELETE | `/admin/notify-targets/{target_id}` | супер-админ | Удалить (аудит). 204. | 404 `target_not_found`; 409 `notify_target_last_one`. |
| POST | `/admin/notify-targets/test` | модератор | Тестовое сообщение по всем включённым целям → `{sent}`. | — |

---

### 17.25. CRM: учётки операторов и инвайты — `/admin` (`backend/app/api/admin_accounts.py`)

D-139. Токен инвайта показывается один раз (в ответе на создание или сброс).

| Метод | Путь | Доступ | Что делает | Ошибки, лимиты |
|---|---|---|---|---|
| POST | `/admin/invites` | супер-админ | Создать инвайт `{label}` → 201 `{id, label, token, expires_at}` (TTL 72 ч). | — |
| GET | `/admin/invites` | супер-админ | Список инвайтов со статусом. | — |
| POST | `/admin/invites/{invite_id}/revoke` | супер-админ | Отозвать инвайт. | 404 `invite_not_found`; 409 `invite_used`. |
| POST | `/admin/invites/preview` | публичный | `{token}` → `{label, expires_at, login, consent_version}`. | 404 `invite_invalid`; 429 (10 за 5 мин на IP). |
| POST | `/admin/invites/accept` | публичный | `{token, login, display_name, password, consent: true}` → 201 `{access_token, must_enroll_passkey: true}` (сессия только для заведения ключа). | 404 `invite_invalid`; 409 `login_taken`, `login_mismatch`; 429 (10 за 5 мин на IP, 30 за 5 мин глобально). |
| GET | `/admin/accounts` | супер-админ | Учётки операторов (ключи, последний вход). | — |
| POST | `/admin/accounts/{account_id}/disable` | супер-админ | Отключить учётку (живая сессия гаснет через bump `tv`). | 404 `account_not_found`; 403 `forbidden`. |
| POST | `/admin/accounts/{account_id}/enable` | супер-админ | Включить. | 404 `account_not_found`; 403 `forbidden`. |
| POST | `/admin/accounts/{account_id}/reset` | супер-админ | Сброс: новый инвайт на ту же учётку → `{account, invite {…, token}}`. | 404 `account_not_found`; 403 `forbidden`. |
| GET | `/admin/me` | модератор (в т. ч. без ключа) | `AdminMeOut {user_id, display_name, login, is_superadmin, mfa_required, passkeys_enabled_count, amr, must_enroll_passkey}`. | — |

---

### 17.26. CRM: офлайн-события — `/admin/events` (`backend/app/api/events.py`, `admin_router`)

Все под «модератор». Продукт — §11.

| Метод | Путь | Что делает | Ошибки |
|---|---|---|---|
| POST | `/admin/events` | Создать `DRAFT`, multipart: `title`, `city` (≤80), `address`, `lat`, `lon`, `starts_at`, `ends_at`, опц. `description`, `cover`. 201 `EventAdminRead`. | 422 `invalid_title/city/address`, `description_too_long`, `invalid_event_dates`, `photo_too_large`. |
| PATCH | `/admin/events/{event_id}` | Правка `DRAFT`/`PUBLISHED` (меняются только присланные поля). Материальная правка опубликованного → WS и пуш `event:updated` видевшим. | 404; 422 `event_locked`, `event_city_locked`, `invalid_event_dates`. |
| POST | `/admin/events/{event_id}/publish` | `DRAFT → PUBLISHED`, WS `event:published` онлайн-пользователям города. | 404; 422 `already_published`, `event_locked`, `event_already_ended`. |
| POST | `/admin/events/{event_id}/cancel` | `DRAFT/PUBLISHED → CANCELLED`, WS и пуш `event:cancelled` видевшим. | 404; 422 `event_locked`. |
| DELETE | `/admin/events/{event_id}` | Удалить только `DRAFT`. 204. | 404; 422 `use_cancel_instead`. |
| GET | `/admin/events` | Список: `status`, `page`, `limit` (1..50). | — |
| GET | `/admin/events/{event_id}` | Одно событие. | 404. |

---

### 17.27. CRM: аналитика — `/admin/analytics` (`backend/app/api/admin_analytics.py`)

Все под «модератор», только чтение (D-60). Дни — Europe/Moscow, кроме ликвидности (UTC-когорты). Метрики — §19.

| Метод | Путь | Что делает | Параметры |
|---|---|---|---|
| GET | `/admin/analytics/summary` | DAU/WAU по операционным таблицам, свайпы, сделки, загрузки, ликвидность 14 дн. | `include_seed` (дефолт `false`). |
| GET | `/admin/analytics/audience` | Люди, адопция гардероба и примерки, атрибуция. | — |
| GET | `/admin/analytics/timeseries` | Ряд событий по дням. | `days` 1..90 (дефолт 14), `event_type`, `include_seed`. |
| GET | `/admin/analytics/funnels` | Воронки вещей, сделок, SMS, ленты, свайпов. | `days` 1..90, `include_seed`. |
| GET | `/admin/analytics/bot` | Бот-воронка: нуджи оплаты и коды входа (7/14 дн, всё время), привязки. | — |
| GET | `/admin/analytics/paid` | Платные функции по кошелькам: бесплатное → упёрлись → касса → оплата; нуджи бота. | — |
| GET | `/admin/analytics/liquidity` | Метрика №1 по городам и когортам (UTC). | — |
| GET | `/admin/analytics/events` | Сырой лог `analytics_events`. | `page`, `limit` 1..100, `event_type`. |
| GET | `/admin/analytics/daily-looks` | Образы дня с подписью, которую видел человек (снимок `shown_as`); кадр на своём фото не выдаётся. | `days` 1..365, `page`, `limit` 1..100, `seed`. |
| GET | `/admin/analytics/money` | D-136: во что обходится пользователь. | `page`, `limit` 1..200, `seed`, `days` 1..365, `exclude_phones`. |

---

### 17.28. CRM: деньги — `/admin/money` (`backend/app/api/admin_money.py`, `backend/app/api/admin_money_report.py`)

D-138. Все под «модератор». Два роутера с одним префиксом.

| Метод | Путь | Файл | Что делает |
|---|---|---|---|
| GET | `/admin/money/acquisition` | `admin_money.py` | Таблица «Реклама и офлайн», фильтр `from`, `to` (даты). |
| GET | `/admin/money/acquisition/export.csv` | `admin_money.py` | CSV той же таблицы. |
| POST | `/admin/money/acquisition` | `admin_money.py` | Строка `{spent_on, channel, title, money_rub, hours, users_came, reached_feed, items_brought, comment}`. 201. |
| PATCH | `/admin/money/acquisition/{row_id}` | `admin_money.py` | Частичная правка. 404 `not_found`. |
| DELETE | `/admin/money/acquisition/{row_id}` | `admin_money.py` | Удалить. 204. |
| GET | `/admin/money/fixed-costs` | `admin_money.py` | Таблица «Постоянные». |
| GET | `/admin/money/fixed-costs/export.csv` | `admin_money.py` | CSV. |
| POST | `/admin/money/fixed-costs` | `admin_money.py` | Строка `{title, period, amount_rub, comment}`. 201. |
| PATCH | `/admin/money/fixed-costs/{row_id}` | `admin_money.py` | Правка. |
| DELETE | `/admin/money/fixed-costs/{row_id}` | `admin_money.py` | Удалить. 204. |
| GET | `/admin/money/hours` | `admin_money.py` | Таблица «Часы», `from`, `to`. |
| GET | `/admin/money/hours/export.csv` | `admin_money.py` | CSV. |
| POST | `/admin/money/hours` | `admin_money.py` | Строка `{worked_on, activity, hours, items_brought, items_listed, handed_14d, comment}`. 201. |
| PATCH | `/admin/money/hours/{row_id}` | `admin_money.py` | Правка. |
| DELETE | `/admin/money/hours/{row_id}` | `admin_money.py` | Удалить. 204. |
| GET | `/admin/money/settings` | `admin_money.py` | `{capital_rub}` («Готовы вложить всего»). |
| PUT | `/admin/money/settings` | `admin_money.py` | Сохранить `{capital_rub}`. |
| GET | `/admin/money/features` | `admin_money_report.py` | Помесячная сетка «Фичи» (MSK): вызовы, рубли, на активного, «впустую», «упёрлись»; `months` (дефолт 12), `seed`. |
| GET | `/admin/money/summary` | `admin_money_report.py` | Лист «Сводка» за месяц (`month`, дефолт — последний завершённый), `seed`. |

---

### 17.29. CRM: магазины — `/admin/shop` (`backend/app/api/admin_shop.py`)

D-0.36. Флагом `SHOP_FEED_ENABLED` **не** закрыт намеренно: магазины готовятся до включения ленты.

| Метод | Путь | Доступ | Что делает | Ошибки |
|---|---|---|---|---|
| GET | `/admin/shop/stores` | модератор | Все коннекторы реестра со статусом, последним снятием, счётчиками, городами, логотипами. | — |
| PATCH | `/admin/shop/stores/{connector_key}` | модератор | `AdminShopStorePatch {enabled, cities (≤50), placement, ready_for_feed}`. | 404 `shop_store_not_found`; 409 `shop_store_not_synced`, `shop_store_env_disabled`, `shop_store_ready_is_one_way`; 400 `unknown_city`. |
| POST | `/admin/shop/stores/{connector_key}/sync` | модератор | Ручное снятие фида. 202 `{queued}`. | 404; 409 `shop_sync_running`, `shop_store_env_disabled`; 503 `shop_sync_not_queued`. |
| POST | `/admin/shop/stores/{connector_key}/media-backfill` | модератор | Прогон обработки фото магазина `{action: start\|stop\|resume}` (D-0.48). | 404; 422 `validation_error` на другое `action` (схема `Literal`, сервисный 400 `bad_action` снаружи недостижим); 409 `shop_store_not_synced`, `shop_store_env_disabled` (на `start`/`resume`), `shop_media_backfill_running`, `shop_media_backfill_not_running`, `shop_media_backfill_not_paused`. |
| GET | `/admin/shop/category-map` | модератор | Очередь узлов категорий фида: `connector_key`, `status` (`pending`\|`auto`\|`manual`\|`ignored`, регистр не важен), `page`, `limit`. | 400 `invalid_status`. |
| PUT | `/admin/shop/category-map/{map_id}` | модератор | Решение по узлу `{category_key}`: атомик → `MANUAL`, `null` → `IGNORED`. | 404 `shop_category_map_not_found`; 400 `unknown_category`. |
| GET | `/admin/shop/frames` | модератор | Состояние и бюджет прогона порядка кадров (D-0.46). | — |
| PUT | `/admin/shop/frames` | супер-админ | Бюджет в долларах на московские сутки `{budget_usd}` (0..1000; `null` снимает, `0` останавливает), в аудит. | — |

---

### 17.30. CRM: промокоды — `/admin/promo-codes` и `/admin/promo-campaigns` (`backend/app/api/admin_promo.py`, `backend/app/api/admin_promo_campaigns.py`)

Все ручки — только супер-админ. Ответы с полным кодом идут с `Cache-Control: no-store`. Погашение пользователем — §17.10. Выпуск возможен и при `PROMO_ENABLED=false` (флаг выводится в `enabled` списка).

| Метод | Путь | Что делает | Ошибки |
|---|---|---|---|
| POST | `/admin/promo-codes` | Одноразовый код D-151 `{points}` → 201 `{id, code (XXXX-XXXX-XXXX, единственный раз), last4, points, expires_at, created_at}`; срок 30 дней. | 422 `validation_error` при номинале > `PROMO_CODE_MAX_POINTS` = 20; 503 `promo_disabled` при пустом `PROMO_CODE_HMAC_KEY`; 500 `promo_generate_failed`. |
| GET | `/admin/promo-codes` | Список с `last4`: `status` ∈ `all`\|`active`\|`redeemed`\|`revoked`\|`expired`, `page`, `limit` 1..200; `today_emitted`, `daily_cap`, `enabled`. | — |
| POST | `/admin/promo-codes/{code_id}/revoke` | Отозвать код. | 404; 409 `promo_already_redeemed`. |
| POST | `/admin/promo-campaigns` | Код листовки D-166 `{label, points, expires_in_days (1..365, дефолт 90), max_redemptions (1..1000), daily_max_redemptions}` → 201 с полным кодом. | 422 `validation_error` (номинал > 20, суточный лимит больше общего); 503 `promo_disabled` при пустом `PROMO_CODE_HMAC_KEY`; 500 `promo_generate_failed`. |
| GET | `/admin/promo-campaigns` | Список кампаний: `status` ∈ `all`\|`active`\|`exhausted`\|`expired`\|`revoked`, погашения всего и сегодня, эмиссия; `daily_cap` = 500 баллов/сутки. | — |
| POST | `/admin/promo-campaigns/{campaign_id}/reveal-code` | Показать полный код ещё раз (POST, потому что пишет аудит). | 404. |
| POST | `/admin/promo-campaigns/{campaign_id}/revoke` | Отозвать кампанию. | 404. |
| GET | `/admin/promo-campaigns/{campaign_id}/redemptions` | Кто погасил: `{user_id, user_name, points, created_at}`, `page`, `limit` 1..200. | 404. |

---

### 17.31. Явное закрытие частых галлюцинаций

- **`/api/...` нет.** Пути начинаются сразу с префикса роутера: `/items/feed`, а не `/api/items/feed`.
- **`/interests` нет вообще**, как и модели `Interest` и WS-событий `interest:*` (пивот D-18). Заявка = `Deal(REQUESTED)`, создаётся `POST /items/{item_id}/request`, а не в `/deals`.
- **`POST /deals/{id}/confirm` нет.** Передача подтверждается в две фазы: `POST /deals/{id}/giver-confirm`, затем `POST /deals/{id}/receiver-confirm`. Автозакрытие по таймеру — воркер, не ручка.
- **Статуса сделки `HANDED_OVER` нет.** У сделки `COMPLETED`; `HANDED_OVER` — статус вещи.
- **`POST /swipes/right` не создаёт заявку и не ставит HOLD** — это только избранное. HOLD ставится на `POST /deals/{id}/accept`.
- **Ручек записи баллов нет** (`/points/hold`, `/points/credit` и т. п.). Баланс меняется только побочно, единственная «начисляющая» пользовательская ручка — `POST /promo/redeem`.
- **SMS-вебхуков нет** (ни доставки, ни статусов). Вебхуков в проекте ровно два, оба с секретом в пути: ЮKassa `POST /billing/webhook/{path_secret}` и Telegram `POST /tg/webhook/{path_secret}` (второй дополнительно проверяет заголовок `X-Telegram-Bot-Api-Secret-Token`). Несовпадение секрета → 404.
- **Формат ошибки — `{error, message, status_code}` плюс необязательный `details`**, который есть только у `insufficient_points` и `already_requested`. Поля `detail` (как у голого FastAPI) нет.
- **`/auth/logout`, `/auth/me`, паролей для пользователей нет.** Выход — забыть токены на клиенте; `/admin/logout` существует только для CRM.
- **`/users/me/push-consent` удалён** (D-129): старые клиенты получают 404 `not_found` — пути с таким шаблоном в роутере нет вовсе, поэтому 405 (как написано в комментарии `api/users.py`) не возникает.
- **`/items/{id}/handoff` удалён**, WS `item:handoff_offer` тоже больше не шлётся.
- **Заказа, корзины, оплаты товаров Shop нет** (`/shop/orders`, `/shop/cart`, `/checkout`): уход в магазин — `POST /shop/products/{id}/out` возвращает партнёрскую ссылку. Касса `/billing/*` продаёт только кредиты примерок.
- **Отдельного роутера Kids нет:** Kids Shop — `/shop/feed?position=kids`, детское в Даром — `/items/feed?groups=KIDS`.
- **`/looks` верхнего уровня нет:** образы живут под `/wardrobe/looks`. Примерка одной вещи — `POST /tryon`, примерка образа — `POST /wardrobe/looks/{id}/tryon`.
- **Потолков числа вещей в гардеробе (50/200) и кода `wardrobe_full` больше нет** (D-142); ограничены дневной темп пополнения, 20 образов, 8 полок, 6 аксессуаров на образ.
- **Лимит бесплатных примерок — не счётчик, а кредиты:** пустой кошелёк → 402 `tryon_no_credits` / `look_no_credits`, а не 429.
- **`trans_border_consent_required` отвечает разными статусами:** 422 на `POST /items` и `/items/{id}/resubmit`, 403 на `POST /tryon` и `/wardrobe/looks/{id}/tryon`.
- **`POST /promo/redeem` один на оба вида кодов** (одноразовые D-151 и листовки D-166); отдельной ручки для листовок нет.
- **`/referrals/claim-phone` не отправляет SMS** и отвечает одинаково на любом исходе.
- **`/admin/deals/{id}/resolve` принимает `outcome` query-параметром**, не телом.
- **WebSocket один — `/ws`**, комнаты `deal:{id}` клиенту недоступны: всё приходит в персональную комнату пользователя.

---

### 17.32. Где лежит контракт

Pydantic-схемы ответа и запроса — `backend/app/schemas/` (часть мелких схем объявлена прямо в модуле роутера: `legal.py`, `push.py`, `analytics.py`, `client_logs.py`). TS-зеркала на клиентах: `mobile/src/types/`, `mobile/src/api/`, `frontend-admin/src/api/`, лендинг ходит в публичные ручки (`/billing/products`, `/legal/*`, `/pickup-requests`, `/referrals/resolve|claim-phone`, `/analytics/acquisition`, `/app/version`). При смене контракта правятся обе стороны в одном PR (Notes for Claude Code №1).

---

### 17.33. Флаги, закрывающие ручки (дефолты из `backend/app/core/config.py`)

| Флаг / переменная | Дефолт | Что закрывает |
|---|---|---|
| `SHOP_FEED_ENABLED` | `false` | Весь `/shop/*` → 404; `POST /users/me/onboarding/complete` → 404; `PUT /users/me/feed-position` с `main`/`kids` → 422 `shop_disabled`; `/favorites/all` без товаров, `/favorites/unseen` = 0, `/favorites/seen` — no-op. `/admin/shop/*` не закрывает. |
| `WARDROBE_ENABLED` | `false` | Весь `/wardrobe/*` → 404; `POST/DELETE /shop/products/{id}/wardrobe` → 404; `POST /items` с `wardrobe_item_id` → 422 `wardrobe_disabled`; `/vision/detect` с `flow=wardrobe` → пустой ответ; `in_wardrobe` в `/users/{id}/items` = `null`. |
| `BILLING_ENABLED` (+ `YOOKASSA_SHOP_ID`, `YOOKASSA_SECRET_KEY`) | `false` | `POST /billing/payments` → 503 `billing_disabled`; `enabled=false` в `/billing/products` и `/billing/config`. |
| `BILLING_WEBHOOK_PATH_SECRET` | пусто | `POST /billing/webhook/{…}` → 404 всегда. |
| `PROMO_ENABLED` (+ `PROMO_CODE_HMAC_KEY`) | `false` | `POST /promo/redeem` → 503 `promo_disabled`. |
| `CHAT_PHOTOS_ENABLED` | `false` | `POST /deals/{id}/chat/photo` → 422 `feature_disabled`. |
| `TELEGRAM_CODE_FALLBACK_ENABLED` | `false` | `POST /auth/telegram-ticket` → 503 `tg_disabled`; OTP-ветка вебхука бота. |
| `TG_WEBHOOK_PATH_SECRET`, `TG_WEBHOOK_HEADER_SECRET` | пусто | `POST /tg/webhook/{…}` → 404. |
| `ADMIN_PASSWORD` | пусто | Вход по общему паролю `POST /admin/login` без `login` → 403 `admin_login_disabled`. |
| `WEBAUTHN_REQUIRED` | `false` | Требование `amr=webauthn` в токене супер-админа (при заведённых ключах). Приглашённых учёток не касается. |
| `FEED_SIGNALS_ENABLED` | `false` | Лимит 90/мин и 3000/сутки на `/swipes/right|left`; запись сигналов свайпа, снятия лайка и решений Shop. |
| `FEED_DECK_ENABLED` | `false` | Серверная колода в `/items/feed` и заголовки `X-Feed-Decision`/`X-Feed-Replace`. |
| `FEED_DECISION_CURSOR` | `false` | Параметр `keep` в `/items/feed`. |
| `FEED_LIVE_PAGE_SIZE` | `10` | Потолок страницы `/items/feed` (0 = выкл.). |
| `DAILY_LOOK_RENDER_ENABLED` | `true` | Постановка отрисовки в `GET /wardrobe/daily`. |
| `WARDROBE_TRYON_PROMO_ENABLED` | `false` | Бесплатные примерки образов на промо-период. |
| `REFERRAL_PHONE_HMAC_KEY` / `REFERRAL_REWARD_POINTS` | пусто / `0` | Хранение заявок `claim-phone` / начисление пригласившей. |
| `CAPTCHA_ENABLED` | `false` | Капча на `POST /pickup-requests` и `POST /referrals/claim-phone`. |
| `SMS_DEV_MODE` | `true` (прод-гард запрещает) | Поле `dev_code` в ответе `/auth/request-code`. |
| `TRUST_PROXY_HEADERS` | `false` | Чтение клиентского IP из `X-Forwarded-For` для всех per-IP лимитов. |

---

## 18. Аутентификация и онбординг

> Сверено с кодом 2026-09-29. Каждое утверждение опирается на файл в скобках; числа и флаги — дефолты `backend/app/core/config.py` с именем параметра. Прод-значения переменных окружения из репозитория не видны: «на проде» пишется только там, где это записано с датой в `docs/DECISIONS.md` или в документе. Смежные темы: вход в CRM и passkeys — §15; форма «оставь номер» на лендинге — §16; согласия и ПД в целом — §10; экономика баллов — §5; события аналитики — §19; WebSocket — §12.

### 18.1. Обзор

Вход **без паролей и без внешних аккаунтов**: человек вводит номер, получает одноразовый код (звонок робота, запасным каналом SMS; в dev код показывается на экране), вводит его и получает пару JWT. Токены и есть учётные данные («Phone+SMS auth has no passwords — tokens are the credential», `backend/app/core/security.py`). После входа идут пост-логин гейты: согласие 152-ФЗ, затем онбординг, затем табы (`mobile/src/navigation/RootNavigator.tsx`).

Файлы:

| Слой | Файл | Роль |
| --- | --- | --- |
| Роутер | `backend/app/api/auth.py` | `/auth/request-code`, `/auth/verify`, `/auth/reactivate`, `/auth/refresh` |
| Роутер | `backend/app/api/tg.py` | `/auth/telegram-ticket` (D-73) и вебхук бота `/tg/webhook/{path_secret}` |
| Коды | `backend/app/services/sms_service.py` | нормализация номера, генерация и сверка кода в Valkey, провайдеры `DevSmsProvider` / `SigmaSmsProvider`, лимиты |
| Telegram-выход | `backend/app/services/tg_code_service.py` | тикет, сверка контакта, доставка текущего кода в бот |
| Привязка бота | `backend/app/services/tg_bot_service.py` | `link_after_login`: привязка чата после входа через бот |
| Домен | `backend/app/services/auth_service.py` | телефон → пользователь, стартовый бонус, ротация refresh, реактивация, запись согласия |
| JWT | `backend/app/core/security.py` | выпуск и разбор access / refresh |
| Текущий пользователь | `backend/app/api/deps.py` | `get_current_user`, `get_active_user` |
| Контракт | `backend/app/schemas/auth.py` | `RequestCodeIn/Out`, `VerifyIn`, `TokenOut`, `ReactivateIn`, `RefreshIn/Out`, `TgTicketIn/Out` |
| Лимиты по IP | `backend/app/core/ratelimit.py` | `client_ip`, скользящее окно `enforce` |
| Онбординг (сервер) | `backend/app/services/onboarding_service.py`, `backend/app/api/users.py` | `onboarding_required/existing/needs_city`, `POST /users/me/onboarding/complete`, позиция ленты |
| Рефералка | `backend/app/api/referrals.py`, `backend/app/services/referral_service.py` | заявка по HMAC номера, `/referrals/pending`, `/referrals/confirm`, `/referrals/decline` |
| Экраны | `mobile/src/screens/auth/PhoneScreen.tsx`, `CodeScreen.tsx` | ввод номера и кода |
| Telegram-выход (клиент) | `mobile/src/lib/tgCodeFallback.ts` | общий хук кнопки «Получить код в Telegram» |
| Сессия | `mobile/src/store/auth.ts`, `mobile/src/api/client.ts`, `mobile/src/lib/jwt.ts` | хранение токенов, холодный старт, single-flight refresh |
| Гейты | `mobile/src/screens/consent/ConsentScreen.tsx`, `mobile/src/store/consent.ts` | экран согласий |
| Онбординг | `mobile/src/screens/onboarding/OnboardingV2Screen.tsx`, `mobile/src/lib/onboardingV2.ts`, `mobile/src/store/onboarding.ts`, `mobile/src/store/onboardingSync.ts`; прежний `OnboardingScreen.tsx` | единый проход v2 и откатный вариант |
| Реферальная шторка | `mobile/src/components/referral/ReferralConfirmHost.tsx`, `mobile/src/lib/referral.ts` | «{Имя} зовёт тебя в SWAP» |

Эндпоинты входа (все без авторизации, кроме помеченных):

| Метод | Путь | Ответ | Назначение | Файл |
| --- | --- | --- | --- | --- |
| POST | `/auth/request-code` | `RequestCodeOut` | выпустить код на номер | `api/auth.py` |
| POST | `/auth/verify` | `TokenOut` | сверить код, выдать токены или тикет реактивации | `api/auth.py` |
| POST | `/auth/reactivate` | `TokenOut` | восстановить удалённый аккаунт по тикету | `api/auth.py` |
| POST | `/auth/refresh` | `RefreshOut` | обменять refresh на новую пару | `api/auth.py` |
| POST | `/auth/telegram-ticket` | `TgTicketOut` | deep-link на бот с текущим кодом (D-73) | `api/tg.py` |
| POST | `/tg/webhook/{path_secret}` | `{"ok": true}` | входящие апдейты бота (секреты в пути и заголовке) | `api/tg.py` |
| POST | `/users/me/consent` | `UserRead` | согласие 152-ФЗ после входа (auth) | `api/users.py` |
| POST | `/users/me/onboarding/complete` | `UserRead` | онбординг v2 пройден (auth, за `shop_feed_enabled`) | `api/users.py` |
| GET / PUT | `/users/me/feed-position` | `FeedPositionRead` | серверная позиция ленты (auth) | `api/users.py` |
| GET | `/referrals/pending` | `ReferralPendingOut` или `null` | ждёт ли приглашение (auth) | `api/referrals.py` |
| POST | `/referrals/confirm`, `/referrals/decline` | `ReferralAckOut` | исход реферальной шторки (auth) | `api/referrals.py` |

Серверного logout для пользователя нет (§18.9).

### 18.2. Нормализация телефона

`normalize_phone` (`backend/app/services/sms_service.py`): из строки удаляется всё, кроме цифр и `+`; RU-форма `8XXXXXXXXXX` (11 цифр) переводится в `+7XXXXXXXXXX`; отсутствующий `+` дописывается; результат проверяется регуляркой `^\+[1-9]\d{9,14}$`. Несоответствие поднимает `ValueError("Похоже, номер введён неверно.")`. Pydantic-валидаторы `RequestCodeIn._normalize`, `VerifyIn._normalize`, `TgTicketIn._normalize` (`backend/app/schemas/auth.py`) превращают это в 422 с кодом `validation_error`; текст сообщения собирает общий обработчик как `phone: <msg pydantic>` (`backend/app/core/errors.py`, `_validation_error`). `VerifyIn._digits` дополнительно требует, чтобы `code` после `strip()` состоял только из цифр («Код должен состоять из цифр.»).

Нормализация сознательно шире, чем маршрутизация: формат допускает любую страну, а доставку Sigma пропускает только на российский мобильный `^\+79\d{9}$` (`is_routable_ru_mobile`, §18.4).

На мобиле (`PhoneScreen.tsx`) префикс `+7` зафиксирован маской, пользователь редактирует только 10 цифр (`LOCAL_LEN = 10`), формат на экране `+7 (XXX) XXX-XX-XX`; вставка форм `+7…`, `8…` и 11-значных обрезается до 10 цифр (`localDigits`). На бэк уходит `+7XXXXXXXXXX`. Кнопка «Получить код» активна только при 10 цифрах.

### 18.3. Запрос кода — `POST /auth/request-code`

Порядок (`backend/app/api/auth.py` → `request_code`, далее `SmsService.request_code` в `sms_service.py`):

1. **Окно по IP** (QS-M2 / B-65, против SMS-пампинга): ключ `rl:reqcode:ip:{ip}`, `auth_reqcode_ip_per_window` = **15** запросов за `auth_reqcode_ip_window_sec` = **3600 с**. Скользящее окно на ZSET (`ratelimit.enforce`); превышение → 429 `rate_limit_exceeded` («Слишком часто. Попробуй чуть позже.») с заголовком `Retry-After`. IP берётся `client_ip`: при `trust_proxy_headers` = `True` последний хоп `X-Forwarded-For`, иначе адрес соединения; дефолт `trust_proxy_headers` = **False**, в проде при `False` загрузка пишет громкое предупреждение (H-6), но не падает (`config.py`, `_forbid_insecure_prod`).
2. **Кулдаун номера**: `SET NX EX` ключа `sms:cd:{phone}` на `sms_resend_cooldown_sec` = **60 с**. Не взялся → 429 `sms_rate_limited` «Слишком часто. Подожди немного.» (`Retry-After` = остаток TTL, минимум 1).
3. **Суточная квота номера**: бакет `sms:req:{phone}` создаётся `SET NX EX 86400` (QS-L16: TTL ставится атомарно до счёта), затем `INCR`; больше `sms_max_requests_per_day` = **3** → 429 `sms_rate_limited` «Слишком много запросов за сутки.». Кулдаун из п. 2 к этому моменту уже взведён.
4. **Код**: `secrets.randbelow(10**sms_code_length)` с нулевым паддингом, `sms_code_length` = **4**. Для номера демо-логина код фиксированный (§18.11). Прежний код и метка `sms:pending` гасятся сразу, а новый код пишется в `sms:code:{phone}` на `sms_code_ttl_sec` = **600 с** (со сбросом счётчика попыток `sms:att:{phone}`) только **после** ответа шлюза — пока запрос к Sigma в полёте, проверять нечего (security review 2026-09-30, остаток H-1). Для демо-номера код пишется сразу. Код живёт только в Valkey, не в БД и не в логах (докстринг `sms_service.py`).
5. **Отправка** `provider.send(phone, code)` (для демо-номера не вызывается). Ветки отказа — в таблице ниже.
6. **Учёт**: событие `sms_sent` без телефона и без коррелятора (D-60) и `User.sms_sent += 1` по номеру, если строка пользователя уже есть (D-136: себестоимость входа; коды до первой верификации сюда не попадают) (`api/auth.py`).
7. **Ответ** `RequestCodeOut`: `resend_in` = `sms_resend_cooldown_sec`; `dev_code` = код только при `sms_dev_mode`, иначе `null`; `channel` = `"voice"` при `sms_provider = "sigma"` и `sigma_primary_channel = "otpcall"`, `"flashcall"` при sigma с другим каналом, `"dev"` при любом другом провайдере.

Что происходит с состоянием при отказе провайдера (`SmsService.request_code`):

| Исход `provider.send` | Ответ | Код в Valkey | Кулдаун `sms:cd` | Суточный счётчик `sms:req` |
| --- | --- | --- | --- | --- |
| `SmsUnroutablePhone` (номер не `+79…`; сеть не вызывалась) | 400 `phone_unroutable` «На этот номер код не дойдёт. Проверь его — нужен мобильный российский номер.» | не записывается | **остаётся** | **остаётся** (намеренно, аудит прод-логов 2026-09-01: все срабатывания со сканерских IP) |
| `SmsSendFailed(maybe_delivered=False)`: шлюз ответил не-200 (явный отказ) | 502 `sms_send_failed` «Не получилось отправить код. Попробуй ещё раз.» | **не записывается** (H-1); попытки не сбрасываются; ставится метка `sms:pending` для Telegram-фолбэка (§18.12) | снимается | уменьшается на 1 (если ключ ещё жив) |
| `SmsSendFailed(maybe_delivered=True)`: сетевая ошибка или таймаут до шлюза | 502 `sms_send_failed` | **записывается** (звонок мог уйти) | снимается | **не откатывается** (иначе живой код + возвращённый кап дают бесконечный перебор) |
| 200 с неразбираемым телом | успех | записывается | остаётся | остаётся |

Следствие для §18.12: после явного отказа шлюза живого кода нет, и Telegram-выход для этого запроса недоступен.

### 18.4. Провайдеры доставки кода (D-11)

Выбор — фабрика `_build_sms_provider` (`backend/app/api/auth.py`): `sms_provider == "sigma"` → `SigmaSmsProvider`, любое другое значение → `DevSmsProvider`. Провайдер — синглтон модуля, `SmsService` строится на каждый запрос вокруг инжектированного клиента Valkey.

- **`DevSmsProvider`** (`sms_service.py`): ничего не отправляет. Вместе с `sms_dev_mode = True` код возвращается клиенту в `dev_code` и рисуется над полем («dev-код: NNNN», `CodeScreen.tsx`).
- **`SigmaSmsProvider`** (`sms_service.py`): SigmaSMS, РФ-резидент. Один `POST {sigma_api_url}/sendings` (httpx, таймаут 10 с, без повторов) с первичным голосовым каналом и SMS-фолбэком, который исполняет сама Sigma (`fallbacks[]`):
  - первичный канал по `sigma_primary_channel`: `otpcall` → `type: "voice"`, `payload = {sender: sigma_voice_sender, text: code}` (робот диктует код); `flashcall` → `type: "flashcall"`, `payload = {sender: sigma_sender, text: code}` (код в последних цифрах номера звонящего);
  - фолбэк: `type: "sms"`, отправитель `sigma_sender`, текст «Код для входа в SWAP: {code}», срабатывает по статусу `failed` или по таймауту `sigma_fallback_timeout_sec`, если статус не `delivered`/`seen`;
  - код задаём мы (`payload.text`), поэтому генерация и сверка остаются в `SmsService`;
  - до сетевого вызова номер проверяется `is_routable_ru_mobile` (`^\+79\d{9}$`), иначе `SmsUnroutablePhone` (с 2026-08-18);
  - провайдеру уходит только номер и код; тело ошибки в лог пишется через `_mask`: вычищаются обе формы номера и сам код, длина до 600 символов (`_ERR_BODY_MAX`);
  - токен кабинета ставится в заголовок `Authorization` как есть, без `Bearer`.

Настройки (`config.py`):

| Параметр | Дефолт | Смысл |
| --- | --- | --- |
| `sms_dev_mode` | `True` | отдавать код в `dev_code` |
| `sms_provider` | `"dev"` | `dev` \| `sigma` |
| `sigma_api_url` | `https://online.sigmasms.ru/api` | база API |
| `sigma_api_token` | `""` | секрет |
| `sigma_primary_channel` | `"otpcall"` | `otpcall` \| `flashcall` |
| `sigma_voice_sender` | `"74956665610"` | системный номер Sigma для OTPcall |
| `sigma_sender` | `"SWAP"` | имя отправителя SMS |
| `sigma_fallback_timeout_sec` | 50 | сколько ждать доставки звонка до SMS |
| `cost_sms_unit_rub` | 1.89 | себестоимость одного кода для CRM (D-136) |

Прод-гарды (`_forbid_insecure_prod`, срабатывают при `environment` ∈ {`prod`, `production`}): `SMS_DEV_MODE` обязан быть `false`; `SMS_PROVIDER` ∈ {`dev`, `sigma`}; при `sigma` обязателен непустой `SIGMA_API_TOKEN`; `SIGMA_PRIMARY_CHANNEL` ∈ {`otpcall`, `flashcall`}; `SMS_CODE_LENGTH` ≥ 4 (комментарий у гарда до сих пор говорит «<6-digit», проверка — `< 4`); `sms_provider == "dev"` в проде не фатален, но печатает предупреждение (`warnings.warn`, «auth codes are NOT delivered to users»).

Состояние на проде по записям: в D-73 (2026-07-27) причиной фолбэка названы отказы «Sigma voice» у части операторов, в амендменте D-73 (2026-08-18) разобран прод-инцидент недоступности Sigma, в D-136 (2026-09-07) себестоимость кода 1,89 ₽ «Sigma берёт одинаково за флэш-звонок и SMS» (`docs/DECISIONS.md`). Текущие значения env в репозитории не записаны.

Расхождение документа и кода: текст D-11 (2026-07-15) описывает flash call первичным каналом с кодом в последних 4 цифрах; в коде дефолт первичного канала `otpcall` (голос), длина кода 4 оставлена решением владельца 2026-07-16, потому что 6 цифр слишком длинно для диктовки (комментарий у `sms_code_length`, `config.py`). Амендмента D-11 про `otpcall` в `DECISIONS.md` нет.

### 18.5. Проверка кода — `POST /auth/verify`

`SmsService.verify_code` (`sms_service.py`):

1. Есть `sms:lock:{phone}` → 429 `sms_rate_limited` «Слишком много попыток. Попробуй позже.» с `Retry-After`.
2. Нет `sms:code:{phone}` → 400 `code_expired` «Код истёк. Запроси новый.».
3. Сравнение constant-time (`hmac.compare_digest`). Промах: `INCR sms:att:{phone}` с TTL = `sms_code_ttl_sec`; при достижении `sms_max_verify_attempts` = **5** ставится `sms:lock:{phone}` на `sms_lockout_sec` = **1800 с**, код и счётчик удаляются; ответ на сам промах всегда 400 `invalid_code` «Неверный код. Попробуй ещё раз.».
4. Успех удаляет код, счётчик попыток и кулдаун.

Сводка лимитов кода (`config.py`):

| Параметр | Значение | Имя |
| --- | --- | --- |
| Длина кода | 4 цифры | `sms_code_length` |
| TTL кода | 600 с | `sms_code_ttl_sec` |
| Кодов в сутки на номер | 3 | `sms_max_requests_per_day` |
| Пауза между запросами кода | 60 с | `sms_resend_cooldown_sec` |
| Промахов до блокировки | 5 | `sms_max_verify_attempts` |
| Блокировка сверки | 1800 с | `sms_lockout_sec` |
| Запросов кода с одного IP | 15 за 3600 с | `auth_reqcode_ip_per_window` / `_window_sec` |

У `/auth/verify` окна по IP нет: перебор держат только пономерные счётчики. Бюджет по комментарию `config.py`: 3 кода × 5 попыток = не больше 15 догадок в сутки на номер, около 0,15 % для четырёхзначного кода.

После успешной сверки (`api/auth.py` → `verify`):

1. Событие `sms_verified` без свойств (эмитится до ветки реактивации).
2. **Удалённый аккаунт** (§18.10): `auth_service.deleted_user_id` ищет `User` с этим телефоном и `deleted_at IS NOT NULL`. Найден → токены не выдаются, ответ `TokenOut` с пустыми `access_token`/`refresh_token`, `reactivation_required = true` и тикетом.
3. Иначе `auth_service.get_or_create_user` в одной транзакции: `INSERT … ON CONFLICT (phone) DO NOTHING`, стартовый бонус (§18.6), второе событие `sms_verified` со свойством `is_new_user`, расчёт `consent_required` = `consent_given_at IS NULL` или `consent_version != settings.consent_version`. Согласие здесь не пишется (B-08): телефон обрабатывается по договорному основанию, согласие собирается экраном после входа (§18.17). Итог: на обычном входе в журнал ложатся **две** строки `sms_verified` (одна без свойств из роутера, одна из сервиса).
4. Для нового пользователя — атрибуция по IP: `acquisition_service.match_registration` ищет клик «скачать» на лендинге с того же IP за 72 часа (`MATCH_WINDOW`) и штампует UTM в `User.acq_*`; ошибки глотаются.
5. `tg_bot_service.link_after_login`: если код был доставлен через бот, привязка чата создаётся сразу (§18.12).
6. Выпуск access и refresh с текущим `token_version`.

`TokenOut` (`schemas/auth.py`): `access_token`, `refresh_token`, `token_type = "bearer"`, `is_new_user`, `consent_required`, `reactivation_required` (по умолчанию `false`), `reactivation_ticket`. Бан (`banned_until`) вход не блокирует: он режет отдельные действия через `get_active_user` (403 `account_banned`, `api/deps.py`).

### 18.6. Стартовый бонус (D-01)

`get_or_create_user` вызывает `points_service.grant_signup_bonus`: строка журнала `SIGNUP_BONUS` на `signup_bonus_points` = **20** с ключом идемпотентности `signup:{user_id}` (`backend/app/services/points_service.py`, `config.py`). `is_new_user` в ответе равен факту записи этой строки (`bonus.applied`). Upsert пользователя, бонус и событие — одна транзакция (`points_service.atomic`). История значения: 9 → 30 (амендмент 1, 2026-07-25) → 20 (амендмент 2, действующее) (`docs/DECISIONS.md`, D-01). Значение переопределяется env `SIGNUP_BONUS_POINTS`; смена касается только новых пользователей.

Идемпотентность держится **на строке пользователя, а не на номере**. В 30-дневном окне после удаления тот же номер возвращается в ту же строку (реактивация, бонуса нет). После псевдонимизации номера (§18.10) старая строка хранит `pseudo:<hmac>`, `ON CONFLICT (phone)` не срабатывает, создаётся новая строка с новым `user_id` и новым бонусом. Проверки сохранённого анти-фрод-хэша на входе в коде нет (`auth_service.py`, `workers/retention.py`). Формулировка D-01 «один раз на номер за всю жизнь» кодом не обеспечивается.

Число 20 захардкожено ещё в клиенте: `SIGNUP_BONUS_POINTS = 20` в `mobile/src/lib/onboardingV2.ts` и строка «Бонус за старт» в `LEDGER` прежнего `OnboardingScreen.tsx`; плюс лендинг и `tos.md` (перечень поверхностей в D-01).

### 18.7. JWT: access и refresh

`backend/app/core/security.py`: алгоритм `jwt_algorithm` = `HS256`, ключ `jwt_secret`. Дефолт ключа — dev-строка; прод-гард требует не-дефолтный ключ длиной не меньше 32 символов.

| Токен | Время жизни | Клеймы |
| --- | --- | --- |
| access | `access_token_ttl_min` = **30 мин** | `sub` (id строкой), `type="access"`, `iat`, `exp`, `tv` |
| refresh | `refresh_token_ttl_days` = **30 дней** | `sub`, `type="refresh"`, `jti` (uuid4 hex, одноразовый), `tv`, `iat`, `exp` |

`tv` = `User.token_version` (QS-L1). Инкремент версии отзывает сразу все выданные refresh и access.

Проверка access на каждой авторизованной ручке — `get_current_user` (`api/deps.py`): заголовок `Authorization: Bearer …`, иначе 401 `unauthorized` «Нужна авторизация.»; невалидный или протухший токен → 401 `unauthorized` «Сессия истекла, войди заново.»; пользователь не найден → 401; `deleted_at` задан → 403 `account_deleted` «Аккаунт удалён.»; `tv` не совпал → 401 `unauthorized` «Сессия завершена. Войди снова.» (токены без `tv` проверку пропускают); строка оператора CRM (`admin:{login}`) вне `/admin/*` → 403 `forbidden`; токен с клеймом `seed` проходит свои проверки (`_enforce_seed_token`).

Другие виды access-токенов с той же подписью: посевной аккаунт из CRM, `seed_token_ttl_min` = 60 мин, без refresh, клеймы `seed` и `jti` (D-86, `create_seed_access_token`); сессия CRM `admin_session_ttl_min` = 720 мин и промежуточный `admin_pending` (D-87) — §15.

WebSocket-рукопожатие (`backend/app/api/ws.py`) принимает access из подпротокола `['bearer', <jwt>]` (запасной путь `?token=`), проверяет тип, существование пользователя, удаление, клейм `tv` против `users.token_version`, активный бан и строку оператора, а для посевного токена — те же правила, что REST (`deps.check_seed_token_state`: аккаунт посевной, не на паузе, это последняя выдача). Любой отказ — закрытие с кодом 4001 (правка 2026-09-30; до неё `tv` и посевные проверки в рукопожатии не делались). Проверка идёт только в рукопожатии: уже открытый сокет бамп `token_version`, удаление аккаунта и истечение токена не закрывают, он живёт до отключения клиента. Подробнее о сокете — §12.

### 18.8. Ротация refresh — `POST /auth/refresh` (B-07)

`api/auth.py` → `auth_service.rotate_refresh`:

1. Окно по IP `rl:refresh:ip:{ip}`: `auth_refresh_ip_per_window` = **30** за `auth_refresh_ip_window_sec` = **300 с** → 429 `rate_limit_exceeded`.
2. Разбор refresh (`decode_refresh_token`); ошибка → 401 `unauthorized` «Сессия истекла, войди заново.».
3. **Одноразовость**: `jti` заявляется `SET NX EX` ключом `rt:spent:{jti}` на остаток жизни токена, до выпуска новых (QS-M3 закрыл гонку exists→set). Не заявился → повтор уже потраченного токена трактуется как кража: `bump_token_version` (+1 к `User.token_version`) и 401 `token_reuse` «Сессия отозвана из соображений безопасности. Войди заново.».
4. Пользователь не найден или удалён → 403 `account_deleted` «Аккаунт недоступен.»; `tv` не совпал → 401 `unauthorized`.
5. Выпуск нового access и нового refresh с текущим `tv`.

`RefreshOut`: `access_token`, `refresh_token`, `token_type`. `is_new_user` и `consent_required` здесь нет, источник правды для них после входа — `GET /users/me`.

### 18.9. Выход и отзыв сессии

- **Выход** — только на клиенте. Кнопка выхода в профиле сначала снимает push-токен (`DELETE /push/register`, ждём не дольше 1,5 с), затем `signOut()` (`mobile/src/screens/profile/ProfileScreen.tsx`). `signOut` стирает access в памяти и refresh в SecureStore (`store/auth.ts`). Серверной ручки logout / logout-all для пользователя нет; выданный refresh на сервере остаётся валидным до истечения 30 дней, если его никто не предъявит повторно.
- **Отзыв всей семьи токенов** в пользовательском контуре происходит в одном месте: детектор повторного refresh (§18.8). Остальные инкременты `token_version + 1` — только в CRM: отключение и сброс учётки оператора (`admin_account_service.bump_tv`) и первый passkey приглашённой учётки (`api/admin.py`, `passkey_register_finish`), §15.
- **Удаление аккаунта** (`DELETE /users/me`) версию не меняет: после удаления любая ручка отвечает 403 `account_deleted` по `deleted_at`, клиент на этот код делает `signOut` (`api/client.ts`, `setAccountDeletedHandler`).

### 18.10. Удаление и восстановление аккаунта (QS-L3, D-33)

При удалении (`account_service.delete_account`, 409 `active_deal_exists` при живой сделке) сразу обнуляются имя, аватар, bio, город, район, координаты, фото модели и **снимок согласия** (`consent_given_at`, `consent_version`); строка остаётся с `deleted_at`. Через `phone_pseudonymize_days` = 30 дней воркер `pseudonymize_phones` заменяет телефон на `pseudo:{hmac_sha256}` под ключом `phone_hash_salt`; через `phone_hash_ttl_days` = 365 дней после удаления (считается от `deleted_at`, не от псевдонимизации) хэш заменяется на `purged:{id}` (`backend/app/workers/retention.py`, ежедневно в 03:00 UTC по `workers/worker.py`).

Вход номером удалённого аккаунта в 30-дневном окне (`api/auth.py`):

1. `/auth/verify` не логинит молча: создаёт тикет `secrets.token_urlsafe(32)` в `reactivate:ticket:{ticket}` на `_REACTIVATE_TICKET_TTL` = **600 с** и возвращает `reactivation_required = true` с тикетом.
2. `CodeScreen` показывает диалог «Восстановить аккаунт?» — «Этот номер был привязан к удалённому аккаунту. Восстановим историю сделок и баллы — нужно будет заново принять условия.», кнопка «Восстановить» (`confirmDialog`). Отмена ничего не делает.
3. `POST /auth/reactivate {ticket}`: тикет берётся `GETDEL` (одноразовый); нет → 401 `reactivation_expired` «Время на восстановление истекло.». `auth_service.reactivate` под `FOR UPDATE` снимает `deleted_at` и пишет событие `account_reactivated` без `user_id`; стёртые при удалении поля остаются стёртыми.
4. Ответ — токены с `is_new_user = false` и `consent_required = true`: гейт согласий обязателен.

После псевдонимизации тот же номер создаёт новый аккаунт (§18.6). Окна по IP и лимита на `/auth/reactivate` нет; защита — 32 случайных байта тикета и TTL.

### 18.11. Демо-логин для ревью сторов (Guideline 2.1)

`config.py`: `demo_login_phone` = `""`, `demo_login_code` = `""`; оба пустые = выключено. В `SmsService.request_code` для номера, равного `demo_login_phone`, при обоих заданных полях код равен `demo_login_code`, провайдер не вызывается (у ревьюера нет российского номера). Кулдаун, суточная квота, TTL, пять попыток и блокировка — общие; окно по IP тоже. Код наружу не отдаётся: `dev_code` заполняется только при `sms_dev_mode`, запрещённом в проде. Событие `sms_sent` и счётчик `sms_sent` срабатывают как у всех. Прод-гарда на эти переменные нет.

По `docs/operations/google-play-release.md` (состояние на 13.08.2026) обе переменные заданы в прод-окружении; `docs/appstore-listing.md` велит не хранить значение в репозитории и ротировать после прохождения ревью обоих сторов; `docs/security-review-2026-08-19.md` требует ротации, потому что прежнее значение осталось в истории git. Значения в этом документе не приводятся.

### 18.12. Код в Telegram (D-73)

Назначение: запасная доставка **текущего** кода, когда звонок и SMS не доходят. Это не способ входа: бот присылает тот же код, его вводят в приложении вручную (149-ФЗ, без авто-логина). Решение D-73 (2026-07-27) и амендмент (2026-08-18) — `docs/DECISIONS.md`; спека — `docs/architecture/tg-code-fallback-spec.md`.

**Включение.** `telegram_code_fallback_enabled` = **False**; нужны ещё `tg_bot_token`, `tg_bot_username`, `tg_webhook_path_secret`, `tg_webhook_header_secret`. Любое пустое → `POST /auth/telegram-ticket` отвечает 503 `tg_disabled` «Вход через Telegram сейчас недоступен.» (`tg_code_service._guard`). При заданном `tg_bot_token` в проде оба вебхук-секрета обязаны быть не короче 16 символов (`config.py`). Прод-значение флага в репозитории не записано.

**Выдача тикета** (`api/tg.py` → `tg_code_service.issue_ticket`):

1. Окно по IP `rl:tgticket:ip:{ip}`: `auth_tgticket_ip_per_window` = **60** за `auth_tgticket_ip_window_sec` = **3600 с** (своё, не общее с `/auth/request-code`, инцидент 2026-08-24).
2. `_guard` (503, см. выше).
3. **Нужен живой код**: `sms:code:{phone}` должен существовать, иначе 400 `no_active_code_session` «Сначала запроси код в приложении.».
4. Пауза `tg:otpcd:{phone}` = **30 с** (`_TICKET_COOLDOWN_SEC`) → 429 `tg_cooldown` «Ещё N сек. — и можно запросить снова.» (`Retry-After`).
5. Суточный кап `tg:otpreq:{phone}` = **20** (`_TICKET_DAILY_CAP`; D-73 писал 5, поднято после инцидента 2026-08-24) → 429 `tg_daily_cap` «На сегодня попытки получить код в Telegram закончились. Попробуй ещё раз завтра или напиши нам в поддержку — поможем войти.».
6. Тикет `secrets.token_urlsafe(24)` → `tg:otp:{ticket}` = телефон, TTL `_TICKET_TTL_SEC` = **600 с**. Ответ `TgTicketOut {deep_link: "https://t.me/<tg_bot_username>?start=otp_<ticket>", expires_in: 600}`, событие `tg_ticket_issued`.

**Сессия после отказа шлюза.** Тикет выдаётся при живом коде **или** при метке `sms:pending:{phone}`. Метку ставит `request_code` при **явном** отказе шлюза (не-200 от Sigma): сам код там удаляется (H-1, §18.3), а метка кодом не является и `verify_code` её не читает. Новый код по метке выпускает только бот — после сверки контакта (`sms_service.code_for_verified_telegram`): метка сжигается GETDEL (одна метка — один выпуск), под локаутом `sms:lock` код не выпускается, живой код отдаётся как есть. Так кнопка Telegram в состоянии `sms_failed` работает и при сетевом сбое (код жив), и при явном отказе (правка 2026-09-30; до неё здесь был 400 `no_active_code_session`).

**Бот** (`api/tg.py` → `tg_code_service.handle_update`). Вебхук пускает апдейт только при совпадении секрета в пути и заголовка `X-Telegram-Bot-Api-Secret-Token`, иначе 404; всегда отвечает 200. Апдейт сначала получает `tg_bot_service` (`/start link_…`, `/balance`, `/buy`, `/stop`, callback), остальное — `tg_code_service`, если флаг включён. Дедуп `tg:update:{update_id}` на 24 ч.

- `/start otp_<ticket>`: тикет читается без удаления (повторный тап по ссылке не ломает поток); не найден → «Ссылка устарела. Запроси код заново в приложении SWAP.» (`tg_ticket_expired`); найден → `tg:otpchat:{chat_id}` = тикет на 600 с и клавиатура «Поделиться номером» (`request_contact`), событие `tg_bot_opened`. `/start` без `otp_` → подсказка «Это бот SWAP…».
- Контакт: чужая пересланная карточка (`contact.user_id != from.id`) сжигает тикет и получает отказ (`tg_contact_spoofed`). Иначе тикет сжигается атомарным `GETDEL`, номер контакта нормализуется и сравнивается constant-time с номером тикета; несовпадение → «Номер не совпадает…» (`tg_phone_mismatch`). Совпадение → чтение текущего `sms:code:{phone}` без перевыпуска и без сброса попыток; кода нет → «Код истёк…» (`tg_code_expired`); есть → сообщение «Код для входа в SWAP: {code}» и через пустую строку «Введи его в приложении вручную.» (`tg_code_delivered`).
- Исходящие вызовы Bot API идут через `telegram_client`: KZ-туннель `egress_proxy_url`, если он задан и `telegram_via_proxy` = **True** (`backend/app/core/egress.py`). Код, телефон и тикет не логируются.

**Привязка чата после входа.** При доставке кода бот кладёт `tg:otplink:{phone}` = chat_id на `sms_code_ttl_sec`; `/auth/verify` забирает его `GETDEL` и создаёт или обновляет строку `telegram_links` в состоянии `ACTIVE` (прежний владелец того же chat_id отвязывается), событие `bot_linked {source: "otp", bonus_granted: false}` (`tg_bot_service.link_after_login`). Бонус за подключение бота и согласие на уведомления этим не выдаются; писать проактивно бот начнёт только после `telegram_consent` (`_chat_or_absence`). Это расходится с legal-условием D-73 «связка телефон↔chat_id только в Valkey, не в Postgres»; в DECISIONS изменение не записано (отмечено в `tg-code-fallback-spec.md`).

**Клиент** (`mobile/src/lib/tgCodeFallback.ts`, `CodeScreen.tsx`). Кнопка появляется двумя путями: на экране кода при каналах `voice`/`flashcall`, когда таймер повтора опустился до 30 с (строка «Не дошёл звонок? Получить код в Telegram»); в состоянии `sms_failed` сразу, большой кнопкой. Перед deep-link обязателен диалог согласия «Код в Telegram»: «Откроем чат с ботом @swap_app_bot — он попросит поделиться номером, сверит его и пришлёт код. Telegram — зарубежный сервис: продолжая, ты соглашаешься на передачу номера для сверки (подробнее — в Политике конфиденциальности).» (текст под legal-гейтом, имя бота захардкожено). После успешного тикета кнопка гаснет с отсчётом 30 с; на `tg_cooldown` остаток берётся из числа в тексте ошибки.

### 18.13. Рефералка на входе (D-132)

Приглашение привязывается к **номеру до установки**, а не к устройству. На лендинге `/i/<token>` человек оставляет номер; сервер хранит только `HMAC-SHA256(номер, referral_phone_hmac_key)` → ссылка, статус `PENDING`, срок `referral_claim_ttl_days` = 30 дней; SMS с лендинга не шлётся (форма и её лимиты — §16, `api/referrals.py`). Пустой `referral_phone_hmac_key` (дефолт `""`) выключает ветку заявок целиком.

В самом `/auth/verify` рефералка не участвует. После входа (`mobile/src/components/referral/ReferralConfirmHost.tsx`, `lib/referral.ts`):

1. Клиент спрашивает `GET /referrals/pending` один раз за запуск, только когда сессия жива, гейт согласий пройден и онбординг не на экране (`shouldFetchPendingReferral`; онбординг проверяется локальным флагом `seen`).
2. Сервер ищет заявку по HMAC подтверждённого номера: `PENDING`, не истекла и **создана раньше регистрации пользователя** (`_pending_claim_query`), так старые пользователи не могут «переоформиться». Ответ — `null` или `{referrer_name}` (имя может быть пустым).
3. Шторка «{Имя} зовёт тебя в SWAP» (без имени — «Тебя пригласили в SWAP») с кнопками «Да, всё верно» и «Это не я». Про баллы шторка не говорит.
4. «Да» → `POST /referrals/confirm`: под `FOR UPDATE` заявки и advisory-локом пригласившей создаётся `Referral` со статусом `CREDITED`, `VOID_SELF`, `VOID_REFERRER_GONE` (удалён или забанен) или `VOID_CAP_EXCEEDED` (больше `referral_daily_cap` = 5 начислений за 24 ч, считается только при ненулевой награде). Строка журнала `REFERRAL_REWARD` пишется пригласившей лишь при `CREDITED` и `referral_reward_points` > 0; дефолт кода **0**. D-132 велит выкатывать с 7, прод-значение в репозитории не записано. Ответ одинаков при любом исходе.
5. «Это не я» → `POST /referrals/decline`: заявка удаляется физически, HMAC вычёркивается из квоты токена в Valkey, записи `Referral` нет.
6. Закрытие крестиком, фоном, «назад» или выход из аккаунта не отправляет ничего (`referralCallFor`): молчание не превращается в начисление, заявка истекает по TTL и удаляется ретеншном.

Приглашённый получает обычный стартовый бонус и ничего сверх.

### 18.14. Клиентская сессия (mobile)

`mobile/src/store/auth.ts` (zustand) и `mobile/src/api/client.ts`:

- **refresh** хранится в `expo-secure-store` под ключом `swap.refresh_token` с `keychainAccessible: WHEN_UNLOCKED_THIS_DEVICE_ONLY` (без синхронизации в iCloud Keychain, B-07). В сторе есть зеркало `refreshToken` в памяти, и `refreshOnce` читает сначала его.
- **access** живёт только в памяти: модульная переменная `client.ts` (`setAccessToken`) плюс зеркало в сторе; `api()` ставит `Authorization: Bearer <access>`.
- **`setSession(token)`**: ставит access, сохраняет refresh, выставляет `signedIn`, `hydrated`, `consentRequired`, `isNewUser`. При `is_new_user` сбрасывает флаг онбординга установки (`useOnboarding.reset()`) и шлёт в AppMetrica `registration_completed` (D-165).
- **`signOut()`**: стирает access и refresh, сбрасывает галки согласий в памяти (`useConsent.reset()`, иначе следующий человек на устройстве увидел бы проставленные чужие галки), чистит очередь повторов свайпов, `consentRequired = false`. Флаг онбординга не трогает (B-92).
- **Single-flight refresh** `refreshOnce` — единственный путь к `/auth/refresh` в приложении: параллельные вызовы делят один запрос; успех сохраняет новую пару; ответ 401/403 на самом refresh (`isSessionDead`) стирает refresh в SecureStore и в памяти и возвращает `null`; сеть, таймаут и 5xx пробрасываются как транзиент и refresh не стирают (owner-баг 2026-07-19). `/auth/refresh` идёт через `postNoAuth` (без bearer, без повторов, таймаут 15 с).
- **Опережающий refresh** (B-79): перед каждым `api()` access с `exp` ближе 60 с (`TOKEN_EXPIRY_SKEW_MS`, разбор `exp` без проверки подписи в `lib/jwt.ts`) обновляется заранее; после транзиентной неудачи пауза `REFRESH_AHEAD_BACKOFF_MS` = 30 с; после дефинитивного отказа ставится `refreshRefused`, чтобы мёртвый токен не предъявлялся второй раз. `ensureFreshAccess()` вызывается при возврате приложения в `active` (`AppState`) и при переподключении сокета.
- **Поколение токена** (B-79): 401 на запрос, улетевший до смены токена, переигрывается свежим токеном один раз без нового refresh. Иначе 401 → `refreshOnce` → один повтор; дефинитивный отказ → `signOut` (`setAuthExpiredHandler`). 403 `account_deleted` с любой ручки → `signOut` (`setAccountDeletedHandler`).
- Таймауты: `api()` 15 с (`DEFAULT_TIMEOUT_MS`), аплоады `apiForm` 120 с с той же логикой refresh.
- **Dev-байпас**: при `__DEV__` и заданной `EXPO_PUBLIC_DEV_TOKEN` стор стартует залогиненным с `consentRequired = false`; `EXPO_PUBLIC_DEV_SPLASH_MS` держит сплэш для осмотра. В прод-сборке `__DEV__` = false.

### 18.15. Холодный старт

`hydrated` = `false`, пока идёт восстановление; `RootNavigator` держит `SplashScreen` (анимация двух слов `SWAP`, повторяющая открывашку лендинга, `mobile/src/screens/SplashScreen.tsx`). Алгоритм (`store/auth.ts`, вне dev-байпаса):

1. Нет refresh в SecureStore → `hydrated = true`, экран телефона.
2. Есть → AppMetrica включается как для уже принявшего условия (`onAppMetricaStoredSession`, D-165), запускается `refreshOnce` (тот же single-flight, не отдельный вызов: второй параллельный refresh сервер читает как кражу, owner-баг 2026-08-24).
3. Ждём не дольше `SPLASH_MAX_WAIT_MS` = **1500 мс**. Не дождались → впускаем в приложение с refresh на руках (`signedIn = true`); сам запрос не отменяется и доводится в фоне, потому что ротация уже могла случиться на сервере.
4. Успех → `signedIn = true`, затем `GET /users/me` досинхронизирует `consent_required` (B-08: иначе гейт согласий терялся после перезапуска). Дефинитивный отказ → на экран телефона. Транзиент → входим без access, первый 401 поднимет refresh, когда вернётся сеть.

Дальше каждое чтение профиля (`store/profile.ts`, `applyUser`) выставляет `consentRequired` из `/users/me`.

С флагом `SHOP_FEED` сплэш дополнительно держится до ответа `/users/me`, но не дольше `ONBOARDING_PROFILE_WAIT_MS` = **2500 мс**, когда: сессия есть, согласие не требуется, профиль не загружен, а на установке ещё нет подтверждённого сервером прохода v2 (`v2Confirmed`) и нет неподтверждённой отметки (`v2DoneUserId`). Поздний ответ, требующий онбординга, поднимает его поверх табов (`navigationRef.resetRoot`) (`RootNavigator.tsx`, `lib/onboardingV2.ts`).

### 18.16. Маршрутизация после входа

`RootNavigator.tsx`:

1. `!hydrated` или удержание под профиль → **Splash**.
2. `signedIn`: при `consentRequired` — **ConsentGate** (жест назад выключен); иначе, если онбординг нужен, — **Onboarding** (`OnboardingV2Screen` при `SHOP_FEED`, иначе прежний `OnboardingScreen`, жест назад выключен); затем **Tabs** и стековые экраны (DealChat, Swaps, MyItems, EditItem, WardrobeGive, WardrobeSort, PublicProfile, BlockedUsers, Feedback, FeedbackCompose, Looks, LookComposer, EventDetail, под `SHOP_FEED` ещё ShopProduct и ShopStore, LegalDoc).
3. Не залогинен → **Phone → Code** и публичный **LegalDoc**.

Реферальная шторка (§18.13) монтируется глобально в `mobile/App.tsx` и ждёт прохождения обоих гейтов.

### 18.17. Гейт согласий 152-ФЗ (B-08, D-28)

`mobile/src/screens/consent/ConsentScreen.tsx`, «Прежде чем начать»: четыре галки, все стартуют снятыми (`store/consent.ts`):

| Галка | Поле | Обязательна |
| --- | --- | --- |
| «Телефон и аккаунт» | `phone_pd` | нет (только аудит; телефон обрабатывается по договору) |
| «Геолокация» | `geo_pd` | нет, «по желанию» |
| «Передача за пределы РФ» (фото вещей и примерки; идентификатор устройства для пушей, D-129) | `trans_border` | нет, «по желанию» |
| «Мне исполнилось 18 лет» | `age18` | да, единственная, которая открывает «Продолжить» |

`tos` отдельной галки не имеет: Пользовательское соглашение, Правила сообщества и Политика конфиденциальности принимаются на экране телефона («Продолжая, ты принимаешь…»), и гейт шлёт `tos: true` константой. Каналы отзыва в подвале: письмо на `support@swapswap.ru` или удаление аккаунта.

`POST /users/me/consent` (`api/users.py`, `_validate_consent`): `version` обязана совпасть с `consent_version` = **"1.0"**, иначе 422 `consent_version_mismatch` «Обновите приложение, чтобы принять актуальные условия.»; `age18 = false` → 422 `age_required`; `tos = false` → 422 `tos_required`. Успех (`auth_service.submit_consent`): строка `UserConsent` в append-only журнал с хэшами текстов политики и соглашения, обновление снимка `consent_given_at`, `consent_version`, `trans_border_consent`, `geo_consent`; при `geo_pd = false` с вещей снимаются приватные точки самовывоза; событие `consent_granted`. Ответ — свежий `UserRead`, клиент ставит `consentRequired = false`.

Версию клиент берёт из **первого** документа `GET /legal/documents`, а сервер собирает их по алфавиту имён файлов (`legal_service._load`, `sorted(glob)`), то есть фактически из `community-rules.md` (1.0). `pd-consent.md` уже 1.1, `oferta.md` 1.2. Любой бамп `consent_version` на сервере запирает вход всем, пока клиент читает версию так (комментарий у `consent_version` в `config.py`, `pickVersion` в `store/consent.ts`); связка заперта бэкенд-тестом. Решение владельца 2026-08-27: галки заново не показывать.

Точечные согласия вне этого гейта — на примерку, на трансграничную передачу по месту отказа, на Telegram-уведомления — описаны в §10.

### 18.18. Онбординг v2 и стартовая лента (D-0.29, D-0.30)

Решения D-0.29 / D-0.30 — в реестре Shop (`docs/research/shop-transition-2026-09-18/00-roadmap.md`), спека экрана — `08-ui-final.md` §2.4 там же.

**Флаги.** Мобильный `SHOP_FEED` = `SHOP_FEED_RELEASE` (литерал `true`, поднят 2026-09-28 по команде владельца, уезжает с бандлом OTA; опубликован ли такой бандл, по коду не установить) или dev-переключатель `EXPO_PUBLIC_SHOP_FEED=1` только при `__DEV__` (`mobile/src/lib/shopFeed.ts`). Серверный `shop_feed_enabled` = **False** (`config.py`); прод-значение в репозитории не записано.

**Кто видит** (`shouldShowOnboarding`, `lib/onboardingV2.ts`):

- с `SHOP_FEED` решает сервер: `onboarding_required` из `GET /users/me` = `users.onboarding_version < 2` **и** `shop_feed_enabled` (`onboarding_service.required`). Проход обязателен для всех, включая существующих пользователей. Пока профиль не ответил, работает локальная страховка `seen`; неподтверждённая отметка `v2DoneUserId` не даёт запереть человека повторно, пока POST о завершении не дошёл;
- без `SHOP_FEED` — прежнее правило «один раз на установку»: `swap.onboarding.seen` в AsyncStorage (`store/onboarding.ts`).

Следствие кода: при `SHOP_FEED` в приложении и выключенном `shop_feed_enabled` на сервере `onboarding_required` всегда `false`, и новый пользователь с ответившим профилем не видит **никакого** онбординга, ни v2, ни прежнего.

**Слайды** (`onboardingSlides`): `announce` (только если аккаунт старше 24 ч, `onboarding_existing`, `EXISTING_AFTER`) → `swipe` → `tryon` → `free` → `points` → `city` (только если нет ни города, ни координат, `onboarding_needs_city`). Итого 4, 5 или 6 слайдов. Набор фиксируется при монтировании.

| Ключ | Заголовок (`ONBOARDING_COPY`) |
| --- | --- |
| `announce` | «Теперь в SWAP есть магазины» + три факта: вещей выложено (без отклонённых), баланс, завершённых сделок (`onboarding_facts`, считаются только при `onboarding_required`) |
| `swipe` | «Свайпай одежду из магазинов» |
| `tryon` | «Примеряй, не выходя из ленты» |
| `free` | «А ещё тут отдают бесплатно» |
| `points` | «Баллы активности» («Это не деньги…»; иллюстрация «+9 баллов за каждую отданную вещь», «На старте у тебя уже есть 20 баллов») |
| `city` | «Твой город» |

Кнопка «Далее» на каждом слайде, кроме «Твой город»; «Пропустить» нет; жест назад выключен в навигаторе, аппаратная «назад» Android листает на слайд назад. На «Твой город» кнопка «Определить по геолокации» (разрешение ОС → точка → `PATCH /users/me {lat, lon}`, город определяет бэк) или список городов (`GET /geo/cities`, выбор → `PATCH /users/me {district}`) (`mobile/src/api/users.ts`, `mobile/src/api/geo.ts`); крестик тоже завершает онбординг; отказ разрешения, город вне списка или ошибка оставляют на слайде.

**Завершение** (`finish`): локальная отметка `completeV2(userId)` (заодно `seen = true`) и `POST /users/me/onboarding/complete` через `store/onboardingSync.ts` с повтором на каждом чтении профиля, пока сервер не ответит `onboarding_required = false`. Сервер пишет `onboarding_version = 2` идемпотентно и событие `onboarding_completed {version, existing}`; ручка закрыта `require_shop_enabled` (при выключенном Shop — 404).

**Стартовая лента.** По завершении позиция ленты ставится в `main` (SWAP Shop), уходит `PUT /users/me/feed-position`, человек приземляется в `Tabs → Feed` (`OnboardingV2Screen.finish`, `store/feedMode.ts`). Отдельного экрана выбора ленты в онбординге нет. Дефолты: на клиенте `defaultFeedPosition` = `main` при `SHOP_FEED`, иначе `free`; на сервере колонка `users.feed_position` = `free`, записать не-`free` при выключенном Shop нельзя (422 `shop_disabled`), и в профиле при выключенном Shop всегда отдаётся `free` (`onboarding_service.visible_feed_position`, `set_feed_position`).

**Прежний онбординг** (`OnboardingScreen.tsx`, используется только при выключенном `SHOP_FEED`): слайды `points`, `take`, `kids` и `wardrobe` при `EXPO_PUBLIC_WARDROBE_ENABLED=1`, есть «Пропустить», последняя кнопка «Начать», завершение ставит `seen`.

### 18.19. Экраны входа

**`PhoneScreen.tsx`**: логотип, «Вход по телефону», «Пришлём короткий код. Паролей нет.», маскированный ввод, кнопка «Получить код», под ней «Продолжая, ты принимаешь Пользовательское соглашение и Правила сообщества и Политику конфиденциальности» (ссылки открывают публичный `LegalDoc`). Нажатие «Получить код» включает AppMetrica до запроса (D-165: нажатие считается принятием документов). Далее `requestCode`:

- успех → `Code` с `devCode`, `resendIn`, `channel`;
- `sms_send_failed` → `Code` в состоянии `channel = "sms_failed"`, `resendIn = 0`;
- любая другая ошибка сервера (включая `phone_unroutable`, `sms_rate_limited`, `rate_limit_exceeded`) — её текст под полем; сеть и таймаут `api()` оборачивает в `ApiClientError` со статусом 0, поэтому под полем встаёт клиентский текст «Нет связи. Попробуй ещё раз.» или «Слишком долго — попробуй ещё раз.» (`api/client.ts`, `transportError`); запасной «Не получилось связаться с сервером. Проверь интернет и попробуй ещё раз.» достаётся только ошибке, которая не `ApiClientError`.

**`CodeScreen.tsx`**, состояния по `channel`:

| Состояние | Заголовок | Подсказка |
| --- | --- | --- |
| `voice` | «Сейчас позвоним» | «Звоним на {phone} — возьми трубку, робот продиктует код. Если звонка нет, через минуту придёт СМС с кодом.» |
| `flashcall` | «Сейчас позвоним» | «…отвечать не нужно. Введи последние 4 цифры номера, с которого звонили. Если звонка нет, через минуту придёт СМС с кодом.» |
| `dev` | «Код из SMS» | «Отправили на {phone}.» + «dev-код: NNNN», если сервер его вернул |
| `sms_failed` | «Код придёт в Telegram» | «Звонок и СМС сейчас не проходят на {phone}. Получи код в Telegram…»; первой идёт кнопка Telegram, затем поле «Код из Telegram» |

«Войти» → `verify`; при `reactivation_required` — диалог восстановления (§18.10), иначе `setSession`. Ошибка — `message` из `ApiClientError` (серверный или транспортный текст клиента) или «Неверный код.». Повтор кода «Отправить код снова через m:ss» разблокируется по `resend_in` (по умолчанию 60 с); в `sms_failed` — «Попробовать звонок ещё раз». Повтор затирает поле, перезаполняет dev-код и снимает состояние `sms_failed`; любая его ошибка показывается общим текстом «Не удалось отправить код. Попробуй ещё раз.»; `channel` при повторе не обновляется (открытый хвост амендмента D-73). Экран скроллится при клавиатуре (G4, App Review).

### 18.20. Коды ошибок входа

Формат единый: `{error, message, status_code}` (`backend/app/core/errors.py`), на клиенте `ApiClientError` (`mobile/src/api/client.ts`). Для 429 время ожидания уходит в заголовок `Retry-After`; у `tg_cooldown` число секунд есть ещё и в тексте сообщения (клиент его оттуда и берёт), у `tg_daily_cap` заголовка нет.

| Код | HTTP | Где |
| --- | --- | --- |
| `validation_error` | 422 | неверный номер или нецифровой код |
| `rate_limit_exceeded` | 429 | окна по IP: request-code, refresh, telegram-ticket |
| `sms_rate_limited` | 429 | кулдаун, суточная квота, блокировка сверки |
| `phone_unroutable` | 400 | номер не `+79…` при Sigma |
| `sms_send_failed` | 502 | отказ или недоступность шлюза |
| `code_expired`, `invalid_code` | 400 | сверка кода |
| `reactivation_expired` | 401 | тикет реактивации истёк или использован |
| `unauthorized` | 401 | нет, протух или отозван токен |
| `token_reuse` | 401 | повтор потраченного refresh |
| `account_deleted` | 403 | удалённый аккаунт |
| `tg_disabled` | 503 | Telegram-выход выключен |
| `no_active_code_session` | 400 | нет живого кода для тикета |
| `tg_cooldown`, `tg_daily_cap` | 429 | лимиты тикета |
| `consent_version_mismatch`, `age_required`, `tos_required` | 422 | гейт согласий |

### 18.21. Явное закрытие частых галлюцинаций

- **«SMS на HOLD, в проде `DevSmsProvider`, код показывается в UI»** — неверно. D-11 решено (2026-07-15): прод-шлюз SigmaSMS; прод-гард запрещает `SMS_DEV_MODE=true` и предупреждает о `SMS_PROVIDER=dev`. По записям D-73 и D-136 прод работает через Sigma. «HOLD» остался только в устаревшем докстринге `sms_service.py`. `DevSmsProvider` — дефолт кода для разработки.
- **«Код приходит SMS»** — неточно. Первичный канал по дефолту `otpcall`: робот диктует код голосом; SMS — запасной канал Sigma по статусу `failed` или через 50 с без доставки. Flash call возможен переключением `SIGMA_PRIMARY_CHANNEL`.
- **«Код из 6 цифр»** — неверно: 4 цифры (`sms_code_length`). Упоминания «6 цифр» в комментариях `api/auth.py`, `_mask`, прод-гарда в `config.py`, `mobile/src/types/auth.ts`, `mobile/src/navigation/types.ts` и `CodeScreen.tsx` устарели.
- **«SMSProfi / флешкол Stream Telecom подключены»** — неверно. `sms_provider` принимает только `dev | sigma`, прод-гард отбивает остальное; `SmsProfiCallProvider` в коде нет (`docs/architecture/smsprofi-flashcall-spec.md`, «Не построено»). Stream Telecom — только пробный скрипт `scripts/stream_flash_probe.sh`, в `backend/app` кода нет.
- **«Вход через Telegram»** — неверно. Бот только доставляет текущий код после сверки контакта, код вводится вручную; полноценный вход через Telegram в D-73 отвергнут (он потянул бы Sign in with Apple, Guideline 4.8). Выход выключен по умолчанию (`telegram_code_fallback_enabled = False`).
- **«Telegram-выход работает при любом отказе звонка/SMS»** — неверно: при явном отказе шлюза код удаляется, тикет получает 400 `no_active_code_session` (§18.12).
- **«Вход через VK ID / Яндекс ID / Google / Apple»** — нет. В `mobile/src` и `mobile/package.json` нет ни одного SDK внешнего входа; единственный способ — номер и код.
- **«Passkeys для пользователей»** — нет. WebAuthn (D-87, D-139) есть только в CRM (`webauthn_*` в `config.py`, `api/admin*.py`, §15); в мобильном приложении passkeys нет.
- **«Пароль у пользователя»** — нет. Пароли есть только в CRM: у именных учёток операторов (scrypt, `security.py`) и общий `ADMIN_PASSWORD` супер-админа в env (`api/admin.py`).
- **«Стартовый бонус 9 (или 30)»** — неверно: 20 (`signup_bonus_points`).
- **«Бонус ровно один раз на номер за всю жизнь»** — кодом не обеспечено: ключ идемпотентности `signup:{user_id}`; после псевдонимизации удалённого аккаунта тот же номер получает новый аккаунт и новый бонус (§18.6).
- **«Свайп / первая заявка / онбординг начисляют баллы»**, **«приглашённый получает реферальный бонус»** — нет. На входе начисляется только `SIGNUP_BONUS`; реферальная награда идёт пригласившей и по дефолту равна 0 (§18.13).
- **«Согласие 152-ФЗ собирается в `/auth/verify`»** — нет: только после входа, `POST /users/me/consent` (B-08).
- **«Есть серверный logout»** — нет: выход только на клиенте, refresh не отзывается (§18.9).
- **«Онбординг показывается один раз на установку»** — так только без `SHOP_FEED`. С флагом показ решает сервер (`onboarding_version < 2` и `shop_feed_enabled`), проход обязателен и для существующих пользователей.
- **«`consent_version` можно бампнуть, чтобы переспросить согласие»** — бамп запрёт вход всем (§18.17).
- **«Демо-код отправляется ревьюеру / виден в ответе»** — нет: провайдер не вызывается, `dev_code` в проде пуст; реквизиты вписываются вручную в консолях сторов (§18.11).

---

## 19. Аналитика и метрики

> Сверено с кодом 2026-09-30. Решения: D-34 (анонимная аналитика), D-60 (серверные и клиентские события, раздел CRM), D-84 (офлайн-конверсии Метрики), D-86 (посев вне метрик), D-125, D-136/D-138 (деньги), D-160 (платные функции), D-161 (версия сборки), D-165 (AppMetrica). Код: `backend/app/services/analytics.py`, `backend/app/api/analytics.py`, `backend/app/api/admin_analytics.py`, `mobile/src/lib/telemetry.ts`, `mobile/src/lib/appMetrica.ts`, `frontend-landing/src/lib/analytics.ts`. Рабочая шпаргалка с SQL: [docs/architecture/analytics.md](docs/architecture/analytics.md).
> Текущие цифры: [docs/traction.md](docs/traction.md).

### 19.1. Принципы (D-34, D-60)

- **Своя аналитика, в РФ.** Все продуктовые события пишутся в собственную таблицу Postgres `analytics_events` (`backend/app/models/analytics_event.py`). Зарубежных аналитических SDK в приложении нет, кроме одного узкого исключения: Яндекс.AppMetrica для атрибуции рекламных установок (D-165, §19.6). На лендинге стоят Яндекс.Метрика и пиксель VK (§19.7). Источник правды по воронкам — своя таблица.
- **Поток анонимен.** В `analytics_events` нет колонки `user_id` и нет внешних ключей: `item_id` и `deal_id` — голые `BigInteger`, события переживают удаление аккаунта (`models/analytics_event.py`). `session_id` — псевдоним: `sha256(access-токен)[:16]`, он меняется вместе с access-токеном (около 30 минут) и не является идентификатором человека или устройства (`services/analytics.py::session_hash`).
- **Запрет ПД в `props`, двумя эшелонами** (`services/analytics.py::_prop_key_forbidden`):
  - точные ключи: `phone`, `name`, `lat`, `lon`, `avatar_url`, `text`, `email`, `district`, `user_id`;
  - подстроки в имени ключа: `phone`, `email`, `lat`, `lon`, `geo`, `district`, `url`, `photo`, `image`, `avatar`, `token`, `device`, `address`, `name`;
  - исключения: `geo_pd` (булев флаг согласия) и `platform` (ловится подстрокой `lat`).
  Серверный `emit()` на запрещённом ключе бросает `ValueError` (ошибка в коде должна падать громко). Клиентские события с таким ключом тихо отбрасываются (`api/analytics.py`).
- **Событие живёт только вместе с действием.** `emit()` добавляет строку в транзакцию вызывающего: откатилась сделка или свайп, события тоже нет (`services/analytics.py::emit`).
- **Город можно, район нельзя.** Район и координаты в событиях запрещены блок-листом.
- **Без внешнего BI.** Отчёты читаются в разделе CRM «Аналитика» (§19.9) и скриптами `backend/scripts/*_dump.py` (§19.10). Счёт людей (DAU, адопция, деньги) идёт по операционным таблицам с `user_id`, а не по анонимному потоку (`api/admin_analytics.py`, шапка модуля).
- **Посев и служебные учётки вне метрик.** Посевные аккаунты (`users.is_seed`, D-86) вычитаются из метрики ликвидности и из отчётов CRM по умолчанию (`services/analytics.py::liquidity_cohort_sql`, `api/admin_analytics.py::_organic_only`, `_not_seed_actor`, `_real_user_conds`). Учётки CRM (телефон с префиксом `admin:`, D-138) явно вычтены в `liquidity_cohort_sql`, `daily_look_promo_cohort_sql` и «Платных функциях» (`services/paid_analytics.py`); в блоке «Люди» их отсекает `_real_user_conds` вместе со всеми модераторами; `/summary` вычитает только посев. В анонимном потоке посев вычитается только у событий с `item_id` или `deal_id` (джойн на владельца вещи или отдающего в сделке); у `sms_*`, `bot_*`, `client:*` и Shop-событий связи с человеком нет.

### 19.2. Таблица `analytics_events` и её хранение

| Что | Значение | Источник |
| --- | --- | --- |
| Колонки | `id`, `created_at`, `event_type` (≤ 60, индекс), `session_id` (≤ 64, nullable), `item_id`, `deal_id` (без FK), `props` (JSONB) | `models/analytics_event.py` |
| Индекс | `ix_analytics_type_created (event_type, created_at)` | там же |
| Миграция появления | `b2c3d4e5f6a7_sprint8_retention_push_analytics` | `backend/alembic/versions/` |
| Псевдоним сессии (авторизованные события) | `session_hash(token) = sha256(token)[:16]` | `services/analytics.py` |
| Псевдоним запуска (pre-auth события) | `launch_hash(launch_id) = sha256(launch_id)[:16]`, без соли; `launch_id` — uuid одного холодного старта | `services/analytics.py` |
| Хранение строк с `session_id` | удаляются через `analytics_session_retention_days = 365` (проход `purge_session_analytics`, ежесуточно 03:00 UTC) | `core/config.py`, `workers/retention.py` |
| Хранение строк без `session_id` | бессрочно (агрегатный сигнал, D-34) | `workers/retention.py::purge_session_analytics` |
| `shop_out_clicks.subid` | тем же проходом и тем же сроком обнуляется (сама строка остаётся для сверки с партнёрской сетью) | `workers/retention.py` |
| Регистр `event_type` | старые строки `item_moderated:NEEDS_REVIEW` лежат в исходном регистре; все агрегации CRM читают через `lower(event_type)` | `api/admin_analytics.py::_lower_type` |

### 19.3. Серверные события

Серверные события пишет только сам бэкенд, серверного allowlist'а нет. Полный перечень — `grep "analytics.emit"` по `backend/app`; ниже — по группам, с ключевыми `props`. Справочник имён Shop-событий — `SERVER_SHOP_EVENTS` в `services/analytics.py`.

| Группа | События | Заметки |
| --- | --- | --- |
| Вход и аккаунт | `sms_sent`, `sms_verified {is_new_user}`, `account_reactivated`, `onboarding_completed {version, existing}` (первый проход онбординга v2) | `api/auth.py` (`sms_sent`), `services/auth_service.py`, `services/onboarding_service.py` |
| Согласия | `consent_granted {version, geo_pd, trans_border, platform}`, `trans_border_consent_granted`, `telegram_consent_granted`, `tryon_consent_granted` | |
| Лента Даром | `feed_loaded {feed_mode: all\|kids}` с `session_id`, только на первой странице; `swipe_right` (только на реальную вставку закладки); `favorite_hint_shown` | `api/items.py` (`feed_loaded`), `services/favorite_service.py` (`swipe_right`, `favorite_hint_shown`). Левого свайпа в потоке нет: он лежит строкой в `swipe_lefts` (живёт 7 суток) и счётчиками `items.left_count` / `left_count_archived` |
| Вещи и модерация | `item_uploaded {category_id, from_wardrobe?, give_source?}` (только создание), `item_resubmitted {attempt}`, `item_moderated:{active\|rejected\|needs_review}` (вердикт воркера, ручной вердикт CRM с `manual: true`, свип зависших PENDING), `item_reported_recheck:{outcome}`, `item_withdrawn`, `item_taken_down`, `item_takedown_restored`, `item_price_changed {price_before, price_after, system}` (D-150) | `services/item_service.py`, `services/moderation_service.py`, `workers/moderation.py`, `services/deal_service.py` (снятие, takedown), `services/wardrobe_service.py`, `api/items.py` |
| Сделки | `deal_requested`, `deal_accepted`, `giver_confirmed` (с `session_id`), `deal_completed {settled_by: receiver\|auto\|admin}` на всех путях закрытия, `deal_declined`, `deal_cancelled {by: giver\|receiver\|request_timeout\|item_withdrawn\|moderator_takedown, reason}`, `deal_disputed`, `deal_condition_ok` / `deal_condition_mismatch` (D-54), `post_dispute_opened` / `post_dispute_resolved` (D-59), `chat_photo_sent` | `services/deal_service.py`, `services/chat_service.py`. `agreed_timeout` больше не пишется: авто-отмена AGREED снята (D-141) |
| SWAP Shop | `shop_feed_loaded {position, filtered, count}` с `session_id`, первая страница; `shop_favorite_add {product_id, store_id}` / `shop_favorite_remove {product_id}` на реальную вставку и удаление; `shop_out {store_id, sku, in_wardrobe, product_id?}` с `session_id = subid` | `services/shop_service.py`. `sku` — признак «выбран размер», не id. `product_id` не пишется, если товар лежал в гардеробе (`in_wardrobe = true`) |
| Гардероб и образы | `wardrobe_item_added {source, group_key, kind}`, `wardrobe_reviewed {decision}`, `wardrobe_bg_failed`, `wardrobe_bg_packshot`, `wardrobe_bg_packshot_fallback`, `vision_detect`, `daily_look_promo_shown`, `daily_look_hidden` | `services/wardrobe_service.py`, `workers/wardrobe.py`, `services/daily_look_service.py`, `api/wardrobe.py`, `api/vision.py` |
| Примерка и касса | `tryon_started` / `tryon_succeeded` / `tryon_failed`, `tryon_spend`, `tryon_no_credits {tg_linked}`, `look_tryon_{started\|succeeded\|partial\|failed}` (итоговые несут `source` ∈ paid \| free \| daily), `look_tryon_no_credits {tg_linked}`, `tryon_purchase_initiated {channel, product_key}`, `tryon_purchase_completed`, `tryon_purchase_refunded` | `api/tryon.py`, `api/wardrobe.py`, `workers/look_tryon.py`, `api/billing.py`, `services/billing_service.py`, `services/tg_bot_service.py` (D-55, D-160) |
| Telegram | `bot_linked {source?, bonus_granted}`, `bot_bonus_granted`, `tg_unlinked {reason}`, `bot_nudge:{sent\|send_error\|daily_cap\|cassa_off\|not_linked\|consent_off\|bot_disabled}`; код входа через бота: `tg_ticket_issued`, `tg_bot_opened`, `tg_code_delivered`, `tg_ticket_expired`, `tg_phone_mismatch`, `tg_contact_spoofed`, `tg_code_expired` | `services/tg_bot_service.py`, `services/tg_code_service.py`, `api/tg.py` |
| Пуши (D-129) | `push_send:{sent\|no_token\|no_consent\|quiet_hours\|duplicate\|rate_limited\|provider_error\|no_transport\|disabled\|recipients_capped\|budget_exceeded} {event_type, platform}`, `push_token:pruned {platform, reason}` | `services/push_service.py`: копятся в памяти и пишутся одной своей транзакцией в конце фанаута |
| Баллы и промо | `promo_redeemed {points}` (D-151), `promo_campaign_redeemed {points, campaign_id}` (D-166) | `services/promo_service.py`, `services/promo_campaign_service.py` |
| Анонсы | `event_seen {event_id}` (D-49) | |

Не эмитится: `charity_handoff` (off-ramp D-51 снят с продукта), `refresh_token_reuse` (повтор refresh-токена виден только ответом 401 `token_reuse`).

### 19.4. Клиентские события `client:*` (D-60)

Клиент шлёт только типы из серверного списка `CLIENT_EVENT_ALLOWLIST`, имена экранов из `CLIENT_SCREENS` и цели нажатий из `CLIENT_TAP_TARGETS` (`services/analytics.py`). Незнакомое значение сервер тихо отбрасывает с warn-логом, где напечатано само отвергнутое значение (`api/analytics.py::_rejected_value`). Список обязан обновляться на бэке до того, как мобилка начнёт слать новое значение: иначе событие теряется молча и неотличимо от «фичу не трогали» (так уже терялись `kids_layer_open`, `wardrobe_add_open`, `push_banner`, `client:ota_reload_failed`, экраны гардероба, `ConsentGate`, `Swaps`). Сверка — две grep-команды в комментарии к `CLIENT_TAP_TARGETS`.

| Событие | `props` | Заметки |
| --- | --- | --- |
| `client:session_end` | `swipes_take`, `swipes_skip`, `feed_mode` (kids \| all), `screens_visited_count`, `duration_sec`, счётчики недоехавших кадров (`mediaErrors.mediaCounters`) | Одно на эпизод (уход в фон). Сохраняется в AsyncStorage (`telemetry:pending_session_end`) до подтверждённой доставки, досылается на следующем старте с `launch_id` своего эпизода (`mobile/src/lib/telemetry.ts`). Единственное событие, кормящее KPI; публичный канал его не принимает никогда |
| `client:screen_view` | `screen` ∈ `CLIENT_SCREENS` (27 роутов: Feed, Give, Favorites, Swaps, Profile, MyItems, EditItem, PublicProfile, DealChat, EventDetail, Onboarding, Wardrobe, Looks, LookComposer, WardrobeGive, WardrobeSort, ConsentGate, BlockedUsers, Feedback, FeedbackCompose, LegalDoc, Splash, Phone, Code, ShopProduct, ShopStore, ShopFilters) | Имя экрана — `route.name` из навигатора, приходит автоматически. Тест `test_screen_allowlist_covers_the_whole_navigation` сверяет список с навигатором |
| `client:tap` | `target` ∈ `CLIENT_TAP_TARGETS` (24 значения: `upload_start`, `filter_open`, `event_banner`, `chat_open`, `tryon_open`, `look_tryon_open`, `profile_open`, `kids_layer_open`, `look_build_from_item`, `wardrobe_add_photo`, `wardrobe_add_open`, `wardrobe_drawer_open`, `daily_look_open`, `daily_compose`, `daily_add`, `daily_own_open`, `daily_pick_model`, `daily_empty_compose`, `daily_retry`, `daily_look_promo_add`, `push_banner`, `wardrobe_item_open`, `wardrobe_sort_open`, `wardrobe_sort_give`) | Только нейтральные функциональные кнопки. Жалобы, блокировки, чужие профили в нажатия не входят (trust-рамка D-60) |
| `client:feed_opened`, `client:deck_exhausted`, `client:tryon_viewed` | — | Лента Даром и шторка примерки |
| `client:kids_mode_toggled` | `on` | Метрика переключений режима Kids (D-58); шлют лента Даром и лента Shop |
| `client:claim_stub` | `event` ∈ shown \| claimed \| dismissed \| replaced \| taken \| already_sent \| insufficient \| name_required \| error \| cancelled; `first`, `shown_ms`, `reason` (только у dismissed) | «Корешок» заявки из ленты (D-133). Числитель конверсии — серверный `deal_requested` |
| `client:daily_seen` | `state` ∈ ready \| deficit \| variety \| rotation_exhausted \| hidden \| weather_exhausted \| no_weather \| unavailable; `count` у ready | Лента «Сегодня». С 2026-08-26 `weather_exhausted` сменил смысл, ряд до и после несравним |
| `client:push_primer_shown {trigger}`, `client:push_permission {granted, trigger}`, `client:push_opened {event_type}`, `client:push_registered {platform}` | | Пуши (D-129). `trigger` серверным enum'ом не проверяется |
| `client:app_open` | — | Холодный старт; до логина едет публичным каналом (§19.5) |
| `client:ota_reload_failed` | — | `components/update/OtaReloadHost.tsx` |
| `client:wardrobe_home` | `state` ∈ empty \| seed \| filled; `items_bucket`, `own_bucket` ∈ "0" \| "1-2" \| "3-5" \| "6-11" \| "12+"; `variant` ∈ a \| b | «Витрина» гардероба (D-137). Бакеты вместо точных чисел — чтобы число вещей вместе с псевдонимом не сужало круг до одного аккаунта |
| `client:wardrobe_sort` | `event` ∈ opened \| give \| ended и поля по событию (`deck_size`, `own_total`, `position`, `seen`, `kept`, `given`, `undos`, `exhausted`, `reason`, `pile`, `duration_sec`) | Сессия разбора шкафа (D-142) |
| `client:wardrobe_add_camera` | `own` (своя камера или системная), `outcome` ∈ shot \| failed \| denied_… \| to_gallery \| canceled \| too_big \| unreadable | Исход съёмки вещи в шкаф (D-130) |
| `client:shop_card_tap {source}`, `client:shop_swipe_left {}`, `client:shop_filter_applied {categories, sizes, price_max, stores}`, `client:shop_view {position, source}` | | SWAP Shop (D-0.36). У `client:shop_swipe_left` сервер вырезает `dwell_ms` при приёме: то же значение лежит в `shop_interactions` рядом с `user_id`, совпадение связало бы псевдоним с человеком |
| `client:paywall` | `event` ∈ shown \| pack_selected \| closed; `wallet` ∈ tryon \| look; `trigger` ∈ open_zero \| after_last \| api_402; `pack` | Касса глазами приложения (D-160, амендмент D-60). Нажатие «Оплатить» пишет сервер (`tryon_purchase_initiated`). Модуль `mobile/src/lib/paywallTelemetry.ts` |
| `client:undo` | — | В allowlist остался, текущий мобильный код его не шлёт (строки только со старых бандлов) |

В allowlist нажатий есть `event_banner`, `chat_open`, `wardrobe_drawer_open`, но строковых литералов с этими значениями в текущем `mobile/src` нет (проверено grep 2026-09-30).

Что клиент не шлёт никогда (`mobile/src/lib/telemetry.ts`, шапка): координаты нажатий, свободный текст, содержимое полей и чата, геопозицию. `item_id` и `deal_id` от клиента сервер не принимает вообще.

### 19.5. Каналы приёма

| Канал | Доступ | Правила | Источник |
| --- | --- | --- | --- |
| `POST /analytics/batch` | JWT | Лимит 200 запросов в час на пользователя, фиксированное окно (`rl:analytics:{user_id}`; было 60, поднято владельцем 2026-09-28; фиксированное окно выбрано, чтобы времена батчей не связывали псевдоним с человеком). Батч 1–50 событий. Тип — регулярка `^client:[a-z0-9_]{1,40}$` (иначе 422 на весь батч). `launch_id` обязателен (8–64). `schema_v` ∈ {1}. Дедуп по `client_event_id`: Valkey `SET NX EX 48h`. `session_id` считает сервер из bearer. Ответ 204 (превышение лимита — 429) | `api/analytics.py::ingest_batch` |
| то же, побочно (D-161) | | Батч обновляет у пользователя `last_platform` (только android \| ios), `last_app_version` (формат `x.y.z`), `last_update_id` (uuid OTA), `last_update_created_at` (от 2026-01-01 до завтра), только при смене значения; `last_app_seen_on` — московская дата, раз в сутки. Версия в `props` событий не кладётся | `api/analytics.py::_app_build` |
| `POST /analytics/public-batch` | без JWT | Только `client:app_open` и `client:screen_view` для `Splash`, `Phone`, `Code`; `props` только `screen` и `platform` (строки ≤ 32, не больше двух ключей); батч ≤ 10. Лимиты: на подсеть (/24 IPv4, /64 IPv6) `public_analytics_ip_per_window = 30` за `public_analytics_ip_window_sec = 60`; на запуск `public_analytics_launch_per_day = 10` принятых событий в сутки; глобально `public_analytics_global_per_day = 200 000` принятых событий за UTC-сутки, дальше тихий дроп батча. `session_id = sha256(launch_id)[:16]`, IP в строку не пишется. Отдельный неймспейс дедупа | `api/analytics.py::ingest_public_batch`, `core/config.py` |
| `POST /analytics/acquisition` | без JWT | Клик «скачать» на лендинге и приземление на `/get` с UTM. Лимит 30 в минуту на IP. Поля `utm_source/medium/campaign/content` (≤ 64), `utm_term` и `click_id` (обрезаются до 128), `click_id_kind` ∈ yclid \| gclid \| vk_clickid (иное отбрасывается вместе со значением), `platform`. Пишет строку в `acquisition_clicks` с `ip_hash = HMAC-SHA256(acquisition_ip_hmac_secret, ip)` | `api/analytics.py::acquisition`, `services/acquisition_service.py` |

**Мост «реклама → регистрация».** При создании нового пользователя (`api/auth.py`) `acquisition_service.match_registration` ищет последний клик с тем же `ip_hash` за 72 часа и записывает его метки в `users.acq_source/acq_medium/acq_campaign/acq_content/acq_term`, только если все пять пусты. Атрибуция приблизительная: матч по IP, CGNAT даёт ложные совпадения; видит только трафик, прошедший через лендинг. Сырые клики живут `acquisition_clicks_retention_days = 7` (допустимо 1–90); перед их чисткой ретеншн складывает целые UTC-сутки в бессрочный агрегат `acquisition_daily` без `ip_hash`, `utm_term` и `click_id` (`services/acquisition_service.py::rollup_daily`, `workers/retention.py`). Дефолтный или короче 32 символов `ACQUISITION_IP_HMAC_SECRET` в проде даёт предупреждение при старте, а не отказ (`core/config.py`).

Мобильная очередь (`mobile/src/lib/telemetry.ts`): сброс раз в 10 секунд, очередь до 60 событий, батч до 50; до логина — отдельная очередь `preQueue` на публичный канал (до 10), которая очищается при появлении токена и не переходит в авторизованный канал. Граница эпизода — уход приложения в фон (`AppState`).

### 19.6. AppMetrica в приложении (D-165)

- Назначение: атрибуция рекламных установок в Директе и VK. Отдельный канал от `analytics_events`, числа живут в кабинете AppMetrica и в нашу базу не попадают.
- Код: единственная точка входа `mobile/src/lib/appMetrica.ts`. Пакет `@appmetrica/react-native-analytics` 4.2.0 (MIT). Нативная часть есть со сборки 0.1.4; на линиях 0.1.0–0.1.3 модуль не загружается (проверка `TurboModuleRegistry.get`, ленивый `require`).
- Включение: нажатие «Получить код» на экране входа (`screens/auth/PhoneScreen.tsx` → `grantAppMetricaConsent`), флаг `swap.appmetrica.consent` в AsyncStorage, дальше на каждом холодном старте (`App.tsx` → `startAppMetricaOnLaunch`). Пользователь со старой сессией включается на старте с `firstActivationAsUpdate = true`, чтобы не записаться рекламе новой установкой (`store/auth.ts` → `onAppMetricaStoredSession`).
- События — закрытый список без параметров: `registration_completed` (`store/auth.ts`, новый аккаунт), `shop_opened` (первый показ ленты Shop, `screens/shop/ShopFeedScreen.tsx`), `shop_out` (`screens/shop/ShopProductScreen.tsx`), `item_uploaded` (`screens/upload/UploadItemScreen.tsx`). Новое событие — правка политики ПД (п. 3.14) вместе с типом `AppMetricaEvent`.
- Выключено флагами: геолокация, отчёты о сбоях, учёт покупок, app-open. `setUserProfileID`, профили, revenue и ecommerce не вызываются. На iOS IDFA не собирается (атрибуция через SKAdNetwork).
- Выключатель без сборки: OTA без `EXPO_PUBLIC_APPMETRICA_API_KEY`. В дев-`.env` ключа нет.
- Юридический статус: трансграничная передача (данные у Яндекса в ЕС и РФ) без отдельного согласия; владелец 2026-09-29 принял риск (D-165, «Открыто за владельцем», п. 1). Уведомление РКН, декларации Play и App Store — за владельцем (там же, пп. 2–4).

### 19.7. Лендинг: Метрика, пиксель VK, офлайн-конверсии (D-84)

- Счётчики подключены сниппетами в `frontend-landing/index.html`; досылка просмотров при SPA-переходах и цели — `frontend-landing/src/lib/analytics.ts`. Вебвизор выключен (на странице форма с именем и телефоном). На реферальной странице `/i/<токен>` в счётчики уходит обезличенный адрес `/i/`.
- Цели (каждая уходит в оба счётчика; заводится в Метрике руками): `download_click` (любое намерение поставить) + путь `download_apk` \| `download_google_play` \| `download_app_store` \| `download_rustore`; `install_view` (раз за визит, дошёл до секции установки); `pickup_request` / `pickup_request_zaberem` и `pickup_form_start` / `pickup_form_start_zaberem` (заявка на выезд и начало её заполнения, по одному событию на вход). Кнопки скачивания вызывают `reachDownloadGoal`, который заодно шлёт клик в `/analytics/acquisition` (`frontend-landing/src/lib/acquisition.ts`).
- В политике обработки ПД оба счётчика не описаны (комментарий в шапке `analytics.ts`).
- **Офлайн-конверсии Метрики (D-84).** Форма заявки на выезд прикладывает ClientID Метрики (`metrikaClientId`, таймаут 1,5 с) → `pickup_requests.ym_client_id`. Крон `run_pickup_conversion_upload` каждые 10 минут (минуты 7, 17, …) выгружает неотправленные заявки CSV-файлом в API офлайн-конверсий на отдельную цель `metrika_conversion_target = "pickup_request_server"` (цена 0 ₽), батч до 500, окно `metrika_conversion_max_age_days = 18`, после успеха штампует `conversion_uploaded_at` (`workers/metrika_conversions.py`). Выключено по умолчанию: `metrika_offline_conversions_enabled = False`, плюс нужны `metrika_counter_id` и `metrika_oauth_token`.

### 19.8. Журналы с `user_id` (не анонимный поток)

Эти таблицы — сырьё ленты и отчётов по людям. Анонимизационный инвариант §19.1 их не касается; у них свои сроки хранения и правило «псевдоним сессии и `user_id` в одной строке не встречаются».

| Таблица | Что лежит | Когда пишется | Хранение | Источник |
| --- | --- | --- | --- | --- |
| `item_interactions` | решение по карточке Даром (`outcome`), `dwell_ms`, `photo_views`, `zoomed`, `info_opened`, позиция, `session_seq`, `explore`, `deck_position`, серверный лог выдачи (`page_seq`, `explore_propensity`, `lane`, `variant` — плечо холдаута, `policy_version`, `client_version`, `cold_start_variant`), снимки `category_key`/`group_key`/`color_family` | только при `feed_signals_enabled` (дефолт `False`; D-127 — всем, без opt-in) | строки 90 дней (`interaction_retention_days`), позиционные и лог-колонки обнуляются через 14 дней (`interaction_position_ttl_days`); оба прохода в кроне `recompute_taste_profiles` 03:20 UTC, в `finally`, при любом значении флага | `models/item_interaction.py`, `services/feed_signal_service.py`, `workers/feed_signals.py` |
| `shop_interactions` | решения по товару Shop: HEART / UNHEART / SKIP / WARDROBE (ухода в магазин тут нет), внимание, позиция, `lane` (ADULT \| KIDS_SHOP) | только при `feed_signals_enabled`, в транзакции самого действия | 90 дней, позиции 14 дней; проходы `purge_shop_interactions`, `null_stale_shop_positions` в ретеншне 03:00 UTC, не за флагом | `models/shop_interaction.py`, `workers/retention.py` |
| `shop_out_clicks` | уход в магазин: `product_id`, `sku_id`, `subid` (хэш сессии, тот же, что в партнёрской ссылке); людей нет | на каждый `POST /shop/products/{id}/out` | строка бессрочно; `subid` обнуляется через 365 дней (`analytics_session_retention_days`) | `models/shop.py::ShopOutClick` |
| `shop_out_intents` | намерение: человек ушёл в магазин; товара в открытом виде нет (`product_token` = HMAC секрета сервера по паре user–товар), время огрублено до суток, `id` случайный, пишется отдельной транзакцией после клика | на каждый уход | 120 дней (`shop_intent_retention_days`), при удалении аккаунта — сразу | `models/shop_out_intent.py` |
| Valkey `feed:shop:out:{uid}` | эфемерный счётчик уходов по (линия, атомик, магазин, семья цвета) без товара — для живого профиля | при `shop_out_counter_enabled = True` (дефолт) | `shop_out_counter_ttl_sec = 1800` с последнего ухода | `core/config.py` |
| `favorites`, `swipe_lefts`, `deals`, `items`, `chat_messages`, `wardrobe_items`, `looks`, `tryon_credits`, `payments` | операционные таблицы продукта | всегда | свои сроки (§20.5) | — |
| `users.last_platform`, `last_app_version`, `last_update_id`, `last_update_created_at`, `last_app_seen_on` | последняя платформа, сборка, OTA, московская дата последнего батча телеметрии (D-161) | из `/analytics/batch` | со строкой пользователя | `api/analytics.py` |
| `users.acq_*` | источник прихода (UTM последнего клика лендинга за 72 ч до регистрации) | один раз, при создании аккаунта | со строкой пользователя | `services/acquisition_service.py` |

Удалённые аккаунты: сырьё вкуса, закладки и журналы решений уносит `purge_deleted_user_signals` после того же grace, что у псевдонимизации телефона (`phone_pseudonymize_days = 30`); CASCADE на мягкое удаление не срабатывает (`workers/retention.py`, `models/item_interaction.py`).

### 19.9. Отчёты CRM (`/admin/analytics/*`)

Все ручки только читают, доступны модератору (`ModeratorUser`), обратного поиска «чей это `session_id`» нет by design. Дневные бакеты — Europe/Moscow; когорта ликвидности — UTC (`api/admin_analytics.py`). Страницы CRM: `/analytics`, `/analytics/events`, `/analytics/looks`, `/analytics/money`, `/analytics/paid` (`frontend-admin/src/router.ts`).

| Ручка | Что отдаёт | Откуда считает |
| --- | --- | --- |
| `GET /summary` | DAU сегодня и вчера, WAU 7 дней, ряд DAU за 14 дней; свайпы за 7 дней (вправо по событию `swipe_right`, влево по строкам `swipe_lefts`); сделки за 7 дней (requested / accepted / completed, distinct `deal_id`); загрузки за 7 дней; ликвидность 72 ч за 14 дней только по созревшим вещам (активированы ≥ 72 ч назад) | DAU/WAU — union операционных таблиц с `user_id`: закладки, левые свайпы, вещи, сообщения чата, заявки получателя, принятие заявки отдающим, вещи шкафа, образы, траты примерок. Чистый просмотр без действий в DAU не виден. Посев вычтен (`include_seed=false`) |
| `GET /audience` | всего живых пользователей, новые сегодня и за 7 дней, ряд за 14 дней; адопция примерки вещи (SPEND − SPEND_REVERT), примерки образа, гардероба, образов; платящие; «Откуда пришли» (метки `acq_*` × регистрации всего и за 14 дней × клики за 14 дней), топ-30 фраз `utm_term`, число неатрибутированных; разбивка по `last_platform`; сборка × OTA × платформа с активными за 7 дней (D-161) | «Пользователь» = не посев, не модератор, не удалён, не демо-номер Apple-ревью (`demo_login_phone`). Колонка кликов реально покрывает `min(14, acquisition_clicks_retention_days)` дней — это число отдаётся полем `clicks_window_days` |
| `GET /timeseries?days&event_type` | счётчики событий по дням (окно 1–90) | `analytics_events`, `lower(event_type)` |
| `GET /funnels?days` | вещи: загружено → прошло модерацию / отклонено / ручная очередь; сделки: хочу забрать → договорились → передано; отвал: отклонено отдающим, отменено, споры; «Вход в приложение»: открыли (`client:app_open`) → экран номера → экран кода (distinct `session_id`, то есть запуски); отдельно `sms_sent`, `sms_verified`, `feed_loaded`, `swipe_right` | `analytics_events`. В ответе пометка: ряд входа и SMS-ряд — два независимых ряда, делить одно на другое нельзя |
| `GET /bot` | нуджи оплаты бота по исходам за 7/14 дней и всё время; воронка кода входа через Telegram (тикет → открыли бота → код доставлен) и её отвал; подключённые к боту | события `bot_nudge:*`, `tg_*` + `admin_user_service.telegram_stats` |
| `GET /paid` | «Платные функции» по кошелькам `tryon` и `look` (D-160): люди за всё время (бесплатные гранты, траты, покупки) по платформам; события за 7/30 дней/всё (примерки, «Оплатить», `client:paywall`); пакеты; нуджи бота за 7/30/всё | `services/paid_analytics.py`: люди — по `tryon_credits` и `payments`, касса — по анонимным событиям; в ответе пометка, что знаменатели разные. Посев и учётки `admin:*` вычтены |
| `GET /liquidity` | метрика №1 как есть: город × UTC-день активации за 14 дней | `liquidity_cohort_sql` (§19.11) |
| `GET /events?page&limit&event_type` | сырой поток, до 100 строк на страницу | `analytics_events` |
| `GET /daily-looks` | образы дня с подписью, показанной человеку (снимок `looks.shown_as`), составом, погодой и баллами вещей (D-134); кадр примерки на своём фото человека не отдаётся | `looks`, `look_items`, `wardrobe_items` |
| `GET /money` | себестоимость пользователя (D-136): курс USD/RUB, ставки SMS, fashn, нейро-прохода, инфраструктуры; суммы по всей базе, медиана, стоимость сделки; таблица людей по убыванию потраченного | `services/money.py`; постоянные расходы — из таблицы `fixed_costs` (D-138), иначе фолбэк на env. Таблицы ввода «Деньги» (`acquisition_spend`, `fixed_costs`) — отдельный роутер `api/admin_money.py` (§15) |

Цвет ликвидности в CRM: ≥ 60 % — зелёный, 40–60 % — жёлтый на плитке сводки и без цвета в таблице когорт, < 40 % — красный (`frontend-admin/src/pages/AnalyticsPage.vue`).

### 19.10. Скрипты выгрузки (`backend/scripts/`)

Запускаются владельцем в терминале ресурса backend в Coolify (прод-база наружу не смотрит). Базу все только читают.

| Скрипт | Что печатает | Параметры |
| --- | --- | --- |
| `traction_dump.py` | снимок трекшна для документации: люди (живые, удалённые, «открывали приложение» по `last_app_seen_on`, новые по месяцам и неделям, платформа, сборка, город, стартовая лента, источник, токены пушей); SWAP Shop (магазины и выпущенные, уходы по неделям и магазинам, люди по `shop_out_intents`, решения по товарам, сердечки, недельные сессии Shop по событиям); Даром (вещи по статусу, сделки, ликвидность 72 ч по месяцу публикации без вещей моложе 72 ч, города ленты); гардероб, примерки, платежи, промокоды. Транзакция `READ ONLY` | `SEED=1` — включить посев. Вычитает учётки `admin:*`, свои номера команды (как `funnel_dump.py`) и посев |
| `funnel_dump.py` | воронка за окно (по умолчанию 60 дней) под разбор гипотез | `DAYS`, `SEED=1`; исключает `EXCLUDE_PHONES` и посев сквозно |
| `daily_looks_dump.py` | разбор образов дня теми же функциями, что их собирали (`outfit_service.item_score`, `weather_score.score`), кривая вещи по температуре; опционально HTML-галерея в приватном бакете | `DAYS` (7), `LOOK`, `GALLERY=1` |
| `money_crosscheck.py` | сырые счётчики сетки «Деньги → Фичи» по календарным месяцам МСК | `MONTHS` (6), `SEED=1` |
| `wardrobe_baseline.py` | базовый замер гардероба (временный файл, шаг 4 wardrobe-core §8) | `DAYS` (14) |
| `check_prod_config.py` | пройдёт ли текущий прод-env новые стартовые гарды (окна ретеншна с `ge=1`, длины секретов; условия повторены руками, без импорта `app`); код возврата 1 = контейнер не поднимется | — |

Готовый SQL в коде: `services/analytics.py::liquidity_cohort_sql` и `daily_look_promo_cohort_sql` (окупаемость анонса образа дня D-125: доля показанных, заведших первую вещь за 24 часа и 7 дней, только закрывшиеся недели, без посева; контрольной группы нет).

### 19.11. Метрики продукта

**Линия Даром — ликвидность 72 часа (метрика №1).** Доля вещей, нашедших нового хозяина за 72 часа от первой активации. Считается по боевым таблицам, не по потоку событий (`services/analytics.py`):

```sql
SELECT u.city,
       date(i.activated_at AT TIME ZONE 'UTC') AS cohort_day,
       count(*) AS items_activated,
       count(*) FILTER (WHERE i.status = 'HANDED_OVER'
                          AND i.terminal_at <= i.activated_at + interval '72 hours') AS handed_over_72h,
       round(count(*) FILTER (WHERE i.status = 'HANDED_OVER'
                                AND i.terminal_at <= i.activated_at + interval '72 hours')::numeric
             / nullif(count(*), 0) * 100, 1) AS liquidity_pct
FROM items i JOIN users u ON u.id = i.owner_id
WHERE i.activated_at IS NOT NULL
  AND i.activated_at >= now() - interval '14 days'
  AND u.is_seed = false               -- D-86: посев вне метрики
  AND u.phone NOT LIKE 'admin:%'      -- D-138: учётки CRM вне метрики
GROUP BY u.city, cohort_day
ORDER BY cohort_day DESC, liquidity_pct DESC NULLS LAST;
```

- `activated_at` ставится при первом переходе вещи в ACTIVE и при повторной активации не сбрасывается; `terminal_at` ставится при переходе в HANDED_OVER, REJECTED или WITHDRAWN (`models/lifecycle.py`). Снятая хозяйкой вещь остаётся в знаменателе (D-81).
- Авто-закрытие сделки через 72 часа после «Я отдала» тоже даёт HANDED_OVER и засчитывается. Подтверждённый фрод в пост-споре статус вещи не переписывает (D-59).
- В этом SQL нет отсечки незрелых когорт: последние три дня окна занижены. `/summary` CRM и `traction_dump.py` считают только вещи, активированные не меньше 72 часов назад.
- Пороги CRM: ≥ 60 % зелёный, 40–60 % жёлтый, < 40 % красный (§19.9). Сегмент — город владельца (`users.city`) × UTC-день активации.

**Линия Shop — доля уходов в магазин от просмотров товара.** Продуктовая метрика Shop по [docs/positioning.md §4–5](docs/positioning.md) и п. 18 раздела «После приложения» роадмапа Shop (`docs/research/shop-transition-2026-09-18/00-roadmap.md`). Цель рекламы Shop — новый пользователь, открывший ленту Shop; продуктовая конверсия — переход в магазин, событие `shop_out` (positioning.md §4). **Витрины под эту долю нет** ни в CRM, ни в `backend/scripts/*`, порога нет. Сырьё: числитель — `shop_out` в `analytics_events` (или строки `shop_out_clicks`), знаменатель — `client:shop_card_tap` или `client:screen_view` с `screen = ShopProduct`. `traction_dump.py` печатает по неделям рядом «ленту открыли» (distinct `session_id` у `shop_feed_loaded`), «карточки» (`client:shop_card_tap`) и «уходы» (`shop_out`), но долю не считает; посев из этих событий не вычесть. Выручки партнёров в базе нет: статистика Admitad не импортируется (`traction_dump.py`, шапка).

**Реклама.** «Приведённый отдающий» (`item_uploaded`) — метрика только линии Даром (positioning.md §4). Регистрации по источнику — CRM «Откуда пришли» (§19.9); установки из рекламы на сборках с AppMetrica — кабинет AppMetrica (§19.6).

**Прочие договорённости с порогами** (считаются руками или на экранах CRM):

| Метрика | Порог | Как считать |
| --- | --- | --- |
| Пост-споры (D-59) | > 30 % удовлетворённых — красный флаг | SQL по `deals` (`post_dispute_outcome`) |
| Несовпадение состояния при передаче (D-54) | тюнинг модерации состояния | `deal_condition_mismatch / (ok + mismatch)` |
| Переключения режима Kids (D-58) | частые переключения — пересмотреть персистентность | `client:kids_mode_toggled` по `launch_id` |
| Анонс образа дня (D-125) | сравнение с контекстными 8 % | `daily_look_promo_cohort_sql` |
| Платные функции (D-55, D-160) | — | CRM «Платные функции» |
| Цены категорий (D-02) | «числа стартовые, тюнятся по телеметрии» | — |
| Лента по городу против района (D-17) | перепроверить ликвидность после первых ~1 000 пользователей | `liquidity_cohort_sql` |

### 19.12. Что не измеряется

- **Доля уходов в магазин от просмотров товара** — нет витрины и порога (§19.11).
- **Путь одного человека в анонимном потоке.** `user_id` в событиях запрещён, `session_id` живёт около 30 минут, `launch_id` — один холодный старт. Склеить показ кассы с покупкой, pre-auth-вход с SMS, анонс образа дня с добавлением вещи по потоку нельзя; такие вопросы решаются только по боевым таблицам (как метрика №1 и `daily_look_promo_cohort_sql`) или остаются соседними рядами без деления.
- **Посев в событиях без `item_id` и `deal_id`** (`client:*`, Shop-события, `sms_*`, `bot_*`, пуши) не вычитается.
- **Просмотр без действий** в DAU не виден: DAU строится по действиям в операционных таблицах. «Открывали приложение» по `last_app_seen_on` — нижняя граница и только у сборок, которые шлют телеметрию.
- **Выручка и заказы у магазинов-партнёров** — в базе нет (Admitad не импортируется).
- **Левый свайп Даром** хранится 7 суток построчно; долгий счёт — только счётчиками на вещи.
- **Сравнение политик ленты.** Switchback не построен; холдаут есть (`feed_holdout_pct`, дефолт 0, плечо `variant` в журналах решений), до его включения A/B нет.
- **Повтор refresh-токена** (`refresh_token_reuse`) — аналитического события нет.
- **Сбор решений по карточкам** (`item_interactions`, `shop_interactions`) выключен по умолчанию (`feed_signals_enabled = False`); на проде значение из кода не видно.
- **Модерация:** 9 пунктов ежедневной сводки из спеки moderation-rework §8 и STOP-метрики D-53 готовых запросов не имеют; сырьё лежит в `items.moderation_meta`.

## 20. Процесс, roadmap, решения, пороги

> Сверено с кодом и документами 2026-09-30. Источники: `CLAUDE.md` (HARD RULE #1–#5), `scripts/preflight.sh`, `scripts/check_prices.py`, `.github/workflows/ci.yml`, `backend/app/workers/worker.py`, `backend/app/workers/run.py`, `backend/app/workers/retention.py`, `backend/app/core/config.py`, [SPRINTS.md](SPRINTS.md), [docs/DECISIONS.md](docs/DECISIONS.md), [роадмап Shop](docs/research/shop-transition-2026-09-18/00-roadmap.md), [docs/TECHDEBT.md](docs/TECHDEBT.md).

### 20.1. Процесс гейтов (`CLAUDE.md`, HARD RULE #1–#5)

- **HARD RULE #1 — гейт `voltagent-biz` до кода.** Новая фича, эпик, экран или эндпоинт, изменение экономики баллов, ПД и юр-модели, нейромодерации, UX-флоу, UI вне дизайн-системы, новая зависимость или SaaS, retention-метрики, маркетинговые тексты, спринт-план, help-статьи — сначала профильный агент (product-manager, business-analyst, legal-advisor, ux-researcher, license-engineer, customer-success-manager, content-marketer, project-manager / scrum-master, technical-writer; таблица в `CLAUDE.md`). Кодить после «approve». Не нужен: багфикс без смены поведения, рефакторинг без смены контракта, патч-версия зависимости, опечатки, форматирование.
  - **Закрытие спринта** — отдельный гейт: `tester` (функциональный sign-off, skill `engineering-skills:senior-qa`) и `security-reviewer` (0 CRITICAL и 0 HIGH, skill `engineering-skills:senior-security`) оба дают approve; без обоих спринт открыт и статус в `SPRINTS.md` не меняется.
  - На практике владелец снимает гейт своим решением, и это записывается в журнал: D-134, D-135, D-136 («без гейтов по его решению»), D-160 («не надо гейтов»), D-150 (решение против двух revise).
- **HARD RULE #2 — `engineering-skills:*` при написании кода.** Нетривиальный код пишется с профильным skill'ом слоя (backend, frontend + `mobile-design`, architect, qa / tdd, code-reviewer + adversarial-reviewer, security, CV / ML, prompt-engineer, devops, data). Маппинг — [docs/engineering-skills/](docs/engineering-skills/README.md).
- **HARD RULE #3 — `impeccable` для любой работы с дизайном.** Экран, компонент, секция лендинга, токены, цвет, типографика, motion, empty/error-состояния — сначала `impeccable:impeccable`, для мобильной специфики плюс `mobile-design`.
- **HARD RULE #4 — `./scripts/preflight.sh` перед любым `eas update` и любой правкой бэкенда.** Исключение — чисто текстовые правки без логики (копия, тексты писем, markdown юр-доков), и об этом говорится явно. Запускает владелец, не агент. Перед OTA — читать [docs/operations/releasing.md](docs/operations/releasing.md), а не вспоминать.
- **HARD RULE #5 — еженедельный прогон `tester` и `security-reviewer` по всему коду**, независимо от спринтов. Линии параллельно по участкам (auth, деньги, данные и ПД, новая поверхность, «что сломается у живых пользователей»), каждую находку перепроверять руками. Результат — `docs/security-review-<дата>.md` (и `docs/qa-review-<дата>.md`) плюс решения в `docs/DECISIONS.md`.

### 20.2. Preflight и сверка цен

`scripts/preflight.sh` ничего не чинит, не коммитит и не публикует; прогоняет все проверки до конца и в конце печатает сводку. Код выхода 1 — если хоть одна проверка провалена; пропущенные проверки (нет зависимостей, не поднят Postgres или Valkey) дают код 0 с жёлтым предупреждением.

| Флаг | Проверки |
| --- | --- |
| без флагов | бэкенд + мобилка + лендинг + админка |
| `--backend` | `ruff check .`; `mypy app`; «alembic: одна голова» (`alembic heads` ровно одна); `pytest -q` на живых Postgres (`swap_test`, создаётся при отсутствии) и Valkey — при недоступном 5432 или 6379 проверка пропускается; `python3 scripts/check_prices.py` |
| `--mobile` | `npm run lint`, `npm run typecheck`, `npm test -- --ci`; «iOS: ни цен, ни кассы в бандле»: grep `'/billing` и `confirmation_url` вне `src/lib/payments/` и `confirmation_url`, `/billing/payments`, `/billing/config` в `src/lib/payments/index.ios.ts` |
| `--landing` | `pnpm build` (`vue-tsc` + `vite build`) |
| `--admin` | `npm run build` (`vue-tsc` + `vite build`) |
| `--ota` | включает `--mobile`, затем экспорт бандла как у `eas update`: окружение из `mobile/.env.production` или значений `releasing.md`, `EXPO_PUBLIC_DEV_TOKEN` снимается, `mobile/.env` на время прячется, `npx expo export --platform all --clear --no-bytecode`. Проверки бандлов: Android — есть `https://api.swapswap.ru`, нет `localhost:8000`, нет `EXPO_PUBLIC_DEV_TOKEN`, касса (`confirmation_url`) есть; iOS — то же, но кассы нет (Apple 3.1.1) |
| `--all` | всё перечисленное |

`scripts/check_prices.py`: источник правды — `billing_products` в `core/config.py` (читается через AST, без импорта настроек). Сверяет пакеты с таблицами §2.2 оферты (`backend/app/legal/oferta.md`) в обе стороны и ищет в `frontend-landing/src` (`.vue`, `.ts`) строки с «₽» и числом, равным цене пакета (хардкод цены — ошибка; комментарии не считаются). CI этот скрипт не запускает.

### 20.3. CI (`.github/workflows/ci.yml`)

Триггеры: push в `main` и любой pull request. Четыре независимые джобы.

| Джоба | Шаги | Окружение |
| --- | --- | --- |
| `backend` | `uv sync --locked` → создание БД `swap_test` → `ruff check .` → `mypy app` → `alembic upgrade head` → `pytest -q` | сервисы `postgres:16-alpine` и `valkey/valkey:8-alpine` |
| `mobile` | `npm ci` → `npm run lint` → `npm run typecheck` → `npm test` (jest только для чистых TS-функций, RN-компоненты не рендерятся) → «iOS bundle purity» (те же grep-правила, что в preflight) | Node 22 |
| `landing` | `pnpm install --frozen-lockfile` → `pnpm build` (`vue-tsc --noEmit && vite build`); ESLint на лендинге не настроен | pnpm 9, Node 22 |
| `admin` | `npm ci` → `npm run build` (`vue-tsc --noEmit && vite build`) | Node 22 |

Чего CI не делает (делает только preflight владельца): сверку цен, экспорт и проверку OTA-бандла.

### 20.4. Фоновые задачи и расписание

**Процесс.** Воркер запускается `python -m app.workers.run`: один процесс, две очереди ARQ (D-142). Основная очередь исполняет задачи и все кроны; медиа-очередь `arq_media_queue = "arq:queue:media"` — вырезку фона и медиа товаров Shop, без кронов (`workers/run.py`). Бюджет задачи по умолчанию `job_timeout = 2 × (1 + MAX_VISION_CALLS_PER_PASS) × neuro_timeout_sec` = 2 × 7 × 30 = 420 с, `max_tries = 2`; снятие фида магазина — 1 800 с, медиа Shop — 300 с (`workers/worker.py`, `workers/shop.py`). Настройки окружения у ресурсов backend и worker в Coolify задаются раздельно; воркер пишет свою конфигурацию пушей и вырезки в лог при старте.

**Задачи по требованию** (ставит API, `workers/enqueue.py`):

| Задача | Очередь | Что делает |
| --- | --- | --- |
| `moderate_item`, `remoderate_item` | основная | нейромодерация вещи (§7) |
| `remove_background` | медиа (зарегистрирована и в основной на переходное окно) | вырезка фона вещи гардероба, пэкшот fashn при включённом `bg_removal_packshot_enabled` (§8) |
| `run_look_tryon`, `run_daily_look_render` | основная | примерка образа и рендер образа дня (§8, §9) |
| `shop_sync_store` | основная | снятие фида одного магазина (ставит крон или CRM) |
| `shop_media`, `shop_store_logo` | медиа | превью кадров товаров, логотип магазина |
| `shop_frames_submit`, `shop_frames_collect` | медиа | порядок кадров товара нейронкой (D-0.46); гейт `shop_frames.is_active`: бюджет из CRM > 0 включает прогон и без `shop_frames_enabled`, 0 останавливает, без бюджета решает `shop_frames_enabled` |

**Кроны** (только основной воркер, время UTC, `workers/worker.py`):

| Крон | Расписание | Что делает |
| --- | --- | --- |
| `worker_heartbeat` | каждую минуту | отпечаток живого воркера для `/health/deep` (и состояние кассы у воркера) |
| `run_deal_timeouts` | каждые 5 минут (:00, :05, …) | T1c — истечение окна ответа на заявку (`deal_request_timeout_hours = 12`); T6 — автозачёт через `deal_giver_confirmed_timeout_hours = 72` после «Я отдала»; пуш `deal:request_expiring` отдающей; лестница напоминаний получателю `deal_reminder_hours = [4, 24, 48, 71]`; напоминания обеим сторонам по AGREED `deal_agreed_reminder_hours = [24, 60]`. Авто-отмены AGREED нет (D-141) |
| `run_event_sweep` | каждые 5 минут | PUBLISHED → ENDED у анонсов после `ends_at` (D-49) |
| `recompute_feed_scores` | каждые 5 минут | слив буфера показов из Valkey и пересчёт `feed_score` ACTIVE-вещей Даром |
| `flush_signal_aggregates` | каждые 5 минут со сдвигом на 1 мин (:01, :06, …) | слив Valkey-буферов dwell / zoom в `items` |
| `reconcile_payments` | каждые 5 минут со сдвигом на 2 мин | добор платежей ЮKassa без доехавшего вебхука, идемпотентно по `purchase:{payment_id}` |
| `sweep_stuck_pending` | :00 и :30 | вещь в PENDING дольше 2 часов (`_STUCK_PENDING_HOURS`, по `meta.pending_since`) → ручная очередь |
| `run_pickup_conversion_upload` | каждые 10 минут (:07, :17, …) | офлайн-конверсии Метрики (D-84), за `metrika_offline_conversions_enabled` |
| `shop_frames_tick` | каждые 10 минут (:03, :13, …) | ставит `collect`, в начале часа и `submit`; пустой, пока прогон неактивен (`shop_frames.is_active`, см. выше) |
| `shop_media_backfill_tick` | каждые 2 минуты | шаг прогона «обработать все фото магазина», пейсинг по глубине медиа-очереди; мастер-флагом ленты не гейтится |
| `shop_sync_all` | ежедневно `shop_sync_hour_utc = 2`, минута 10 | раскладывает `shop_sync_store` по коннекторам; спит при `shop_feed_enabled = False` |
| `run_retention` | ежедневно 03:00 | все проходы ретеншна (§20.5) |
| `heal_feed_counters_cron` | ежедневно 03:15 | пересчёт счётчиков ленты из исходных таблиц + демпфер молодых аккаунтов |
| `recompute_taste_profiles` | ежедневно 03:20 | вкус и подложка живого профиля (только при `feed_signals_enabled`), затем в `finally` ретеншн `item_interactions` (позиции 14 дней, строки 90 дней) при любом значении флага |
| `recompute_coec_baseline` | понедельник 03:40 | недельный baseline favorite-rate по глубине сессии |
| `shop_media_orphans_sweep` | ежедневно 04:30 | уборка осиротевших кадров магазинов в S3; сухой прогон, пока `shop_media_orphan_delete = False` |

Снятый крон: `offer_handoff` (off-ramp D-51, удалён 2026-08-03).

### 20.5. Ретеншн (`workers/retention.py`, D-15, D-32, D-33, D-60, D-80, D-113)

Крон `run_retention` раз в сутки в 03:00 UTC. Каждый проход обёрнут отдельно (`_pass`): падение одного не отменяет остальные, в логе он помечается `FAILED`. Окна основных проходов объявлены с `Field(ge=1)` (security review 2026-08-19, H-3): ноль не означает «выключено», а удалил бы всё; `backend/scripts/check_prod_config.py` проверяет эти переменные в прод-env. Проходы в порядке выполнения:

| Проход | Порог (`config.py`) | Что делает |
| --- | --- | --- |
| `photos` | `photo_purge_days = 7`, батч `photo_purge_batch_size = 200` | удаляет из S3 фото вещей через 7 дней после терминала (HANDED_OVER, REJECTED, WITHDRAWN), `Item.photos = []`; не трогает вещи с открытым нерешённым пост-спором (D-59) |
| `geo` | тот же `photo_purge_days` | обнуляет точную точку передачи (`lat`, `lon`, `geo_pinned`) терминальных вещей |
| `chat_photos` | `chat_photo_purge_days = 30` | снимает фото чата (строка сообщения остаётся с отметкой «изображение недоступно») |
| `chats` | `chat_purge_days = 90`, абсолютный потолок `chat_hard_max_days = 365` | удаляет переписку терминальных сделок; legal hold — открытый пост-спор или неразобранная жалоба по сделке; для брошенной живой сделки якорь — последняя активность; старше 365 дней по `created_at` — без оглядки на hold |
| `chat_photo_orphans` | `chat_photo_orphan_days = 40` | объекты фото чата без строки (упавшая запись) |
| `phones` | `phone_pseudonymize_days = 30`, `phone_hash_ttl_days = 365` | через 30 дней после удаления аккаунта телефон → `pseudo:{HMAC-SHA256(phone_hash_salt, phone)}`, обнуляются имя, аватар, город, район, координаты; через 365 дней → `purged:{id}`. Учётки CRM (`admin:*`) не трогаются |
| `swipe_lefts` | `swipe_left_retention_days = 7` | физически удаляет старые левые свайпы, сворачивая их в `items.left_count_archived` |
| `shop_out_intents` | `shop_intent_retention_days = 120` | сырые намерения ухода в магазин |
| `shop_interaction_positions` | `interaction_position_ttl_days = 14` | обнуляет позиционные колонки `shop_interactions` |
| `shop_interactions` | `interaction_retention_days = 90` | удаляет строки журнала решений Shop |
| `acq_daily_rollup` → `acq_clicks` | `acquisition_clicks_retention_days = 7` | сначала сворачивает целые сутки в `acquisition_daily`, потом удаляет сырые клики |
| `analytics` | `analytics_session_retention_days = 365` | удаляет строки `analytics_events` с `session_id`, обнуляет `shop_out_clicks.subid` |
| `tryon_src_orphans` | `tryon_src_orphan_hours = 24` | сырые фото тела `tryon-src/` без ссылок |
| `tryon_model_orphans` | `tryon_orphan_grace_hours = 24` | фото фигуры без ссылок |
| `feedback` | `feedback_retention_days = 180` | обращения «Написать нам» в статусе DONE, через 180 дней после решения |
| `admin_audit` | `admin_audit_retention_days = 1095` | журнал привилегированных действий CRM (D-113) |
| `wardrobes` | grace `phone_pseudonymize_days = 30` | гардеробы удалённых аккаунтов (пока аккаунт можно восстановить, шкаф не трогается) |
| `pickup_requests` | `pickup_request_retention_days = 90`, `pickup_request_max_age_days = 180` | заявки на вывоз через 90 дней после терминального статуса, любые — старше 180 дней |
| `referral_claims` | `referral_claim_ttl_days = 30` | заявки приглашений с вышедшим окном |
| `deleted_user_signals` | grace 30 дней | сырьё и агрегаты вкуса, закладки удалённых аккаунтов |
| `tryon_composite_orphans` | `tryon_orphan_grace_hours = 24` | кадры примерки без ссылок; стоит последним, потому что листает весь префикс `tryon/` |

Отдельно: `item_interactions` чистится в кроне `recompute_taste_profiles` (03:20 UTC): позиции через 14 дней, строки через 90, при любом значении `feed_signals_enabled`. Журнал баллов `points_transactions` не чистится (append-only); строки `analytics_events` без `session_id` живут бессрочно.

### 20.6. Roadmap (`SPRINTS.md`)

После Sprint 11 работа идёт эпиками, их журнал — `docs/DECISIONS.md`; в `SPRINTS.md` остались эпики-спринты 12–13 и формальные закрытия. Решения эпика Shop ведутся как D-0.x в роадмапе эпика.

| # | Спринт | Статус по `SPRINTS.md` (сверено 2026-09-29) |
| --- | --- | --- |
| 1 | Foundation: репозитории, auth, ядро баллов, CI | 🟢 закрыт, tester ✅ security ✅ |
| 2 | Вещи + заглушка модерации + S3 + каркас ленты | 🟢 закрыт, оба sign-off |
| 3 | Swipe → Interest → HOLD | 🟢 закрыт, оба sign-off (Interest снесён пивотом D-18) |
| 4 | Избранное + Request/Accept → Deal (пивот) | 🟢 закрыт 2026-06-27, оба sign-off |
| 5 | Двухфазное подтверждение + спор + рейтинги + чат | 🟢 закрыт 2026-06-27, оба sign-off |
| 6 | Таймауты сделки + отмены + каскад | 🟢 закрыт 2026-06-27, оба sign-off |
| 7 | Реальная нейромодерация + юр-документы | 🟢 закрыт, оба sign-off |
| 8 | Аналитика + посев + EAS/OTA + ретеншн (+ пуши, по факту построены позже, D-129) | 🟢 закрыт, оба sign-off — MVP feature-complete |
| 9 | Delight-слой + публичный профиль (D-45, D-47) | ✅ сделано 2026-07-07, без формального гейта |
| 10 | Офлайн-анонсы (D-49) + Admin CRM (D-50) | ✅ сделано 2026-07-08, без формального гейта; CRM выросла до 29 страниц |
| 11 | Алгоритм ленты свайпов | 🟢 закрыт 2026-07-13, оба sign-off |
| 12 | Гардероб (D-66) | 🟡 открыт: ядро построено; журнал носки не построен (D-108); после заморозки построены «Витрина» и разбор шкафа (D-137, D-142), образ дня (D-116, D-125, D-134) |
| 13 | Shop-first через Admitad (D-149, D-0.x) | 🟡 открыт: выкачен 2026-09-28 (бэк в `main` с 24.09, мобилка с `SHOP_FEED_RELEASE = true`, лендинг Shop-first); гейты 24.09 — security approve, QA BLOCK с тремя мелкими условиями; закрывающего гейта tester + security-reviewer не было |

Эпики после Sprint 11 (по `docs/DECISIONS.md`): касса примерок D-55 / D-75 / D-76; вывоз и посадочная `/zaberem` D-78 / D-82 / D-84; посев D-86; passkey и учётки CRM D-87 / D-139; редактирование вещи D-114; погода и образ дня D-116 … D-125; пуши D-129 / D-131; рефералка D-132; корешок D-133; деньги в CRM D-136 / D-138; «Избранное» D-147; нативные сборки D-148 (0.1.2), 0.1.3, 0.1.4 (AppMetrica D-165); Shop D-149 и D-0.1 … D-0.49; цена отдающего D-150; промокоды D-151 / D-166; волны ленты D-152 … D-159, D-162 … D-164; платные функции и версия сборки D-160 / D-161; удаление GdeSlon D-167.

Открытое по Shop (из `SPRINTS.md` и п. 18 роадмапа): витрина `shop_out` в CRM, уборка сирот в S3 (сейчас сухой прогон), аудит ленты по прод-данным, волна B плана ленты, закрытие спринта.

### 20.7. Реестр ключевых решений (`docs/DECISIONS.md`, D-01 … D-167; Shop — D-0.1 … D-0.49)

> Выборка: ID → суть одной строкой, по тексту журнала на 2026-09-30. Полный журнал — `docs/DECISIONS.md`, решения эпика Shop — таблица §0 роадмапа (`docs/research/shop-transition-2026-09-18/00-roadmap.md`). Записей нет у D-61; D-77 (капча Яндекса) и D-78 (заявка на вывоз) живут в коде без записи в журнале, D-79 зарезервирован под служебный аккаунт вывоза (примечание в журнале у D-80). Есть D-10a и D-28a.

| ID | Суть |
| --- | --- |
| D-01 | Стартовый бонус `SIGNUP_BONUS`, один раз на номер за жизнь. Действующее значение **20** (амендмент 2; было 9, потом 30); источник правды `signup_bonus_points`, env `SIGNUP_BONUS_POINTS`; число дублируется на лендинге, в онбординге и в ToS §6.1 |
| D-02 | Только одежда и гардероб. Цена = `round(base_price_points × condition_factor)`, минимум 1, шкала ×3; NEW 1.6 / LIKE_NEW 1.35 / GOOD 1.15 / FAIR 0.8; «числа стартовые, тюнятся по телеметрии» |
| D-03 | Гео обязательно, раздача по району; амендировано D-17: без геолокации — выбор города, лента Даром фактически строится по городу |
| D-04 | Рейт-лимит заявки «Хочу забрать» (после D-18 не свайпа): 20 в час на пользователя, 10 за 5 минут, 100 в час с IP (`swipe_rate_*`, `core/ratelimit.py::enforce_request`) |
| D-05 | Нейромодерация за интерфейсом `ModerationProvider`; зарубежные LLM разрешены, legal-риск на владельце |
| D-06 | Фото — Timeweb Cloud Storage (S3, РФ); minio только в dev |
| D-07 | Журнал баллов со знаком: SIGNUP_BONUS / RELEASE / CREDIT > 0, HOLD < 0; DEBIT вне успешного пути (впервые используется в D-59); `idempotency_key` |
| D-10 / D-10a | Пуши «в самом конце»; праймер разрешения оставлен. Закрыто D-129 |
| D-11 | SMS-шлюз SigmaSMS (РФ), SMS запасным каналом; в журнале primary — flash call, в коде `sigma_primary_channel = "otpcall"` (робот диктует код); SLA: код 10 мин, 3 запроса на номер в сутки, 5 попыток → блок 30 мин, повтор через 60 с |
| D-13 | Рейтинг надёжности: завершённые / дошедшие до AGREED × 5, в пределах 1..5, меньше 3 сделок — 4.0; показ «X.X (N сделок)» |
| D-14 | Баллы — не деньги: непередаваемые, невыводимые, непокупаемые; обязательные юр-документы |
| D-15 | Сроки хранения: телефон 30 дней до псевдонима, хэш 12 месяцев; чат 90 дней; фото 7 дней; журнал баллов 36 месяцев (воркера нет, D-62) |
| D-16 | Valkey или Redis 7, никогда Redis 8+ (SSPL). Часть про облачный EAS Build в журнале не амендирована, но фактически сборки локальные (`eas build --local`); self-host OTA снят в D-148 («не планируется»), OTA — EAS Update (`CLAUDE.md`) |
| D-17 | Гео-fallback — выбор города из списка (сервер валидирует); перепроверить «город против района» после ~1 000 пользователей |
| D-18 | Свайп вправо = `Favorite` без холда; сделку начинает получатель («Хочу забрать» → `Deal(REQUESTED)`, вещь → PENDING_ACCEPTANCE); HOLD при принятии. Модель `Interest` снесена |
| D-19 | Двухфазное подтверждение: «Я отдала» → «Я забрала»; списание и начисление развязаны |
| D-20 | Таймауты сделки; авто-отмена AGREED через 72 ч снята D-141, остаётся автозачёт через 72 ч после «Я отдала» |
| D-21 | Кнопка «проблема» → DISPUTED → ручное решение модератора; таймеры и HOLD заморожены |
| D-22 | Штрафы рейтинга за отмену; отмена отдающей после принятия — 0.0 (амендмент D-81), получателя — 0.05, подтверждённый фрод — 1.0 и бан (`fraud_ban_days = 30`) |
| D-23 | Удаление вещи с живой сделкой по статусу: REQUESTED — авто-отказ, AGREED / GIVER_CONFIRMED — каскад с RELEASE, DISPUTED — 423 |
| D-24 | Роль модератора — флаг `User.is_moderator` в БД, не в JWT |
| D-25 | Чат сделки: не участнику 404, запись в AGREED / GIVER_CONFIRMED / DISPUTED, 422 в терминальных, сообщение сохраняется до рассылки |
| D-26 | Контракты таймаут-воркеров: перепроверка под `FOR UPDATE`, отдельные ключи RELEASE, дедуп напоминаний в Valkey |
| D-27 | Маршрутизация по уверенности модели: ниже `moderation_confidence_threshold = 0.80` → NEEDS_REVIEW (ручная очередь) |
| D-28 / D-28a | Явное согласие на обработку ПД по целям с хэшем документа; согласие — пост-логин гейт |
| D-29 | Первый боевой провайдер модерации — Gemini Flash-Lite; дефолт в коде `neuro_provider = "stub"`; сейчас в коде `stub` \| `gemini` \| `anthropic` |
| D-31 | «Пропущенные»: `GET /swipes/missed` — последние 10 левых свайпов за 72 ч, возврат без проверки баланса |
| D-32 | Воркеры ретеншна (ст. 21 152-ФЗ), ежесуточно, идемпотентно |
| D-33 | Удаление аккаунта: `DELETE /users/me` → `deleted_at`, немедленная минимизация профиля, 409 при живой сделке |
| D-34 | Анонимная first-party аналитика (§19); allowlist РФ-провайдеров модерации для трансграничного гейта |
| D-37 / D-46 | Примерка fashn.ai включена на альфе под принятым риском владельца; отдельного согласия на примерку нет — работает под входным трансграничным согласием |
| D-38 | Баллы — тормоз уже на заявке: 422 `insufficient_points` |
| D-43 / D-111 | Точка передачи на Яндекс MapKit; наружу круг 400 м со смещённым центром (HMAC); с D-111 смещение ключуется на владельце — триангуляция по нескольким вещам закрыта |
| D-44 | Атомарные категории в 10 группах; нейромодель судит группу; уверенный промах группы → `CATEGORY_MISMATCH` с подсказкой |
| D-45 | Публичный профиль участника с opt-out `public_hidden` |
| D-47 | Сигнатурные моменты «Тебя выбрали» и «Вещь дома +N»; `deal:completed` несёт `role` и `credit` |
| D-49 | Анонсы офлайн-свопов — только от админа, таргет по городу, серверная отметка «видела» |
| D-50 / D-87 / D-139 | CRM `frontend-admin`: вход по общему паролю → passkey вторым фактором (D-87) → именные учётки операторов по инвайту с обязательным passkey, супер-админ по паролю из env (D-139) |
| D-51 | Off-ramp благотворительности — снят с продукта 2026-08-03 вместе с кодом |
| D-52 | Размер вещи: заявляется и фильтруется, цену не двигает |
| D-53 | Нейромодерация «сопоставлять, а не угадывать»: направленный вердикт, ось «нет вещи заявленной группы» |
| D-54 | Получатель при «Я забрала» подтверждает состояние; «не соответствует» — штраф отдающей 0.15, расчёт баллов не меняется |
| D-55 / D-75 / D-76 | Касса примерок: пакеты через ЮKassa, оферта, два кошелька (`TRYON`, `LOOK`), журнал `tryon_credits`; баллы за деньги не продаются; на iOS кассы нет; `BILLING_ENABLED` выключен по умолчанию. Цены — `billing_products` (§20.8) |
| D-56 / D-71 | Бельё, носки и купальники к передаче запрещены |
| D-57 | Детское не примеряется; бесплатные примерки не суточные — сейчас это разовый грант `tryon_welcome_credits = 3` и `tryon_bot_bonus_credits = 2` |
| D-58 | SWAP Kids в линии Даром — режим ленты; детское исключено из общей ленты по умолчанию |
| D-59 | Пост-спор для сделок, закрытых воркером, окно 72 ч; «подтверждён обман» → DEBIT обманщику с полом на нуле + RELEASE получателю |
| D-60 / D-160 / D-161 | Энричмент аналитики, клиентский канал, раздел CRM «Аналитика»; касса в клиентских событиях (`client:paywall`) и «Платные функции»; версия сборки и OTA у пользователя |
| D-62 | Юр-документы доведены до боевых, реквизиты оператора (ИП); публикация при заведённом `support@swapswap.ru` |
| D-63 | Блокировка и жалоба на пользователя (требование Google Play к UGC) |
| D-64 | Foreign Edge: GeoDNS + KZ-релей для пользователей под VPN, живой с 2026-07-17 |
| D-65 / D-88 | Telegram-бот: по журналу фаза 1 — уведомления, фаза 2 — платежи; в коде бот сейчас — касса, нуджи оплаты, код входа (D-73), служебные уведомления оператора (D-88) (`CLAUDE.md`, стек) |
| D-66 / D-142 | Гардероб: вещи, образы, вырезка фона self-host; потолков размера шкафа нет, вместо них суточные квоты по источникам (D-142) |
| D-67 | Автоопределение категории и названия вещи по фото, `POST /vision/detect`, провайдер Claude за kill-switch |
| D-70 | Хард-бар качества фото: `item_not_visible` или `presentation_quality ≤ 0.35` → отказ на каждой попытке |
| D-73 | Запасная доставка кода входа через Telegram-бот со сверкой контакта; за `telegram_code_fallback_enabled` |
| D-74 | `GET /health/deep` для UptimeRobot, логи в Loki |
| D-80 | Фото в чате сделки; хранение фото чата 30 дней против 90 у текста |
| D-81 | Рейтинг не наказывает за естественную отмену (квота честных отмен `free_cancels_quota = 2` за 30 дней); снятая вещь остаётся в метрике ликвидности |
| D-83 / D-84 | Слой SWAP Kids — описан в `docs/architecture/kids-layer-spec.md`; серверные офлайн-конверсии Метрики — в `workers/metrika_conversions.py` (записей в журнале нет, только указатель) |
| D-86 | Посевные аккаунты (`is_seed`) из CRM; посев вне метрик |
| D-97 | Гард овер-коммита на заявке: баланс − Σ живых REQUESTED ≥ цена; отзыв заявки получателем |
| D-103 / D-104 / D-105 | Снятие опубликованной вещи модератором; мужские вещи и порванные вещи не принимаются |
| D-108 | Замер гардероба: журнал носки отложен по данным |
| D-112 | Откат миграций не поддерживается; восстановление — из бэкапа |
| D-113 | Журнал привилегированных действий модератора, хранение 3 года |
| D-114 | Редактирование живой вещи из «Моих вещей» с перемодерацией (дешёвый текст-скрин, если фото и категория не тронуты) |
| D-116 / D-125 / D-134 | Погода OpenWeather по городу; образ дня; полноэкранный анонс образа дня пустому шкафу (решение владельца против гейтов); разбор образов дня в CRM по снимку подписи |
| D-127 | Профиль вкуса строится всем по договорному основанию, без opt-in; единственный выключатель — `feed_signals_enabled` |
| D-128 | Ответ на обращение «Написать нам»: один раунд |
| D-129 / D-131 | Пуши: FCM + APNs напрямую, RuStore исключён; согласие на пуши слито с трансграничным (риск принят владельцем) |
| D-132 | Рефералка: привязка по HMAC номера без SMS с лендинга |
| D-133 | «Корешок»: заявка «Хочу забрать» прямо из ленты после свайпа вправо |
| D-135 | Гардероб: платный пэкшот fashn перед вырезкой фона с фолбэком на локальную маску |
| D-136 / D-138 | Себестоимость пользователя и раздел «Деньги» в CRM вместо Excel |
| D-137 | Главный экран гардероба «Витрина», разбор шкафа свайпом как мост в ленту Даром |
| D-141 | Авто-отмена AGREED через 72 ч снята; сделку до «Я отдала» закрывает только «Отменить» |
| D-146 / D-147 | Прежняя карточка и таб-бар возвращены, новые под флагами; «Избранное» с лотком «Свопы» и полкой «Мимо» |
| D-148 | Нативная сборка 0.1.2: свежий встроенный JS, ожидание OTA на старте |
| D-149 | Эпик Shop-first через Admitad: три ленты, кнопки «Отдать» на магазинных лентах нет |
| D-150 | Отдающий может только снизить цену своей вещи числом (от 1 до шкалы), пока вещь ACTIVE без заявок |
| D-151 / D-166 | Промокоды на баллы: одноразовые из CRM (супер-админ); коды для листовок — один код многим, каждому один раз |
| D-152 … D-159 | Волны плана ленты: ночной вкус долями, живой профиль, внимание в награде, серверный лог выдачи и холдаут, колода Даром учится на курсоре, фото товаров в Anthropic (D-155), скидка магазина вне скора и фильтров (D-157) |
| D-162 / D-163 / D-164 | Shop: фильтр размера прячет только точный промах; без бонуса свежести, от одного магазина до 5 карточек из 10; умная разведка за флагом, выключена |
| D-165 | Яндекс.AppMetrica для атрибуции установок, закрытый список событий без параметров (§19.6) |
| D-167 | GdeSlon и Zarina удалены из кода; партнёрская сеть одна — Admitad |
| D-0.1 | Магазины через Admitad, путь А: товар → уход на сайт магазина по диплинку; заказа и оплаты внутри нет |
| D-0.3 / D-0.26 | Три ленты: SWAP Shop · SWAP Kids · SWAP Даром |
| D-0.9 | Свайп влево по товару прячет его на 7 дней (`shop_skip_days`) |
| D-0.19 / D-0.35 / D-0.43 | В магазинных лентах только женское и детское; бельё не показывается; только одежда и её аксессуары |
| D-0.31 | Пометка рекламы только на экране товара, под кнопкой «В магазин» |
| D-0.47 | Товар магазина можно положить в гардероб до покупки |
| D-0.48 | Магазин выходит в ленту галкой в CRM, снять её нельзя |
| D-0.49 | Фазы B и C алгоритма ленты Shop: чтение SQL-ом по странице, без снапшота колоды в Valkey |

### 20.8. Ключевые числовые пороги (`backend/app/core/config.py`)

Значения — дефолты в коде. Почти все переопределяются переменной окружения с тем же именем в верхнем регистре; прод-значения в репозитории не видны. Сроки хранения — §20.5, лимиты аналитики — §19.5.

| Область | Параметр | Дефолт | Решение |
| --- | --- | --- | --- |
| Баллы | `signup_bonus_points` | 20 | D-01 |
| Баллы | `referral_reward_points` / `referral_daily_cap` / `referral_claim_ttl_days` | 0 / 5 / 30 дней; пустой `referral_phone_hmac_key` выключает приём заявок | D-132 |
| Промокоды | `promo_enabled` | False | D-151 |
| Промокоды | `promo_code_max_points` / `promo_code_ttl_days` / `promo_min_account_age_hours` | 20 / 30 дней / 1 ч | D-151 |
| Промокоды | `promo_user_lifetime_max_points` / `promo_daily_emission_max_points` | 100 / 100 за московские сутки | D-151 |
| Промокоды | `promo_attempts_user_per_hour` / `_per_day` / `promo_attempts_subnet_per_hour` | 5 / 20 / 20 | D-151 |
| Промокоды | `promo_fail_block_threshold` / `promo_fail_block_hours` | 10 неудач → блок на 24 ч | D-151 |
| Промокоды | `promo_campaign_min_account_age_hours` / `promo_campaign_daily_emission_max_points` | 0 ч / 500 | D-166 |
| Сделки | `deal_request_timeout_hours` | 12 | D-20, D-174 |
| Сделки | `deal_giver_confirmed_timeout_hours` | 72 | D-20 |
| Сделки | `post_dispute_window_hours` | 72 (в коде назван открытым параметром) | D-59 |
| Сделки | `deal_reminder_hours` / `deal_agreed_reminder_hours` | [4, 24, 48, 71] / [24, 60] | D-26, D-141 |
| Рейтинг | `giver_cancel_penalty` / `receiver_cancel_penalty` / `condition_mismatch_penalty` / `fraud_rating_penalty` | 0.0 / 0.05 / 0.15 / 1.0 | D-22, D-81, D-54 |
| Рейтинг | `fraud_ban_days` | 30 | D-22 |
| Рейтинг | `free_cancels_quota` / `free_cancels_window_days` | 2 / 30 дней («подобрано, не выведено») | D-81 |
| Заявки | `swipe_rate_user_per_window` / `swipe_burst_user_per_window` / `swipe_rate_ip_per_window` | 20 в час / 10 за 5 мин / 100 в час с IP | D-04 |
| Вещи | `items_max_uploads_per_day` | 30 | — (cost-guard модерации, PR-4) |
| Вещи | `item_max_resubmits` | 3 | B-53 |
| Фото | `max_photos` / `max_photo_bytes` / `image_max_dimension` | 5 / 8 МБ / 1200 px | — |
| Фото чата | `chat_photos_enabled` / `chat_photo_max_dimension` / `chat_photo_user_per_hour` / `chat_photo_deal_per_day` | False / 1600 px / 20 / 40 | D-80 |
| Модерация | `neuro_provider` / `neuro_timeout_sec` | "stub" / 30 с; до 6 vision-вызовов за проход (`MAX_VISION_CALLS_PER_PASS`) | D-05, D-29 |
| Модерация | `moderation_confidence_threshold` | 0.80 | D-27 |
| Модерация | `moderation_count_confidence_threshold` / `moderation_no_match_confidence_threshold` / `moderation_mismatch_suggest_threshold` | 0.70 / 0.70 / 0.75 | D-53 |
| Модерация | `moderation_menswear_threshold` / `moderation_damaged_threshold` | 0.85 / 0.85 | D-104, D-105 |
| Модерация | `moderation_min_presentation_quality` | 0.35 | D-70 |
| Жалобы | `report_remoderate_threshold` / `report_max_per_user_per_day` / `report_user_max_per_day` | 3 разных жалобщика / 20 / 10 | — |
| Лента Даром | `feed_ranking_enabled` / `feed_live_page_size` | True / 10 | Sprint 11, D-154 |
| Лента Даром | `feed_explore_epsilon` | 0.15 | — |
| Лента Даром | авто-скрытие: `feed_rej_min_impressions` / `feed_autohide_wlb` / `feed_autohide_min_unique` / `feed_autohide_min_reports` | 20 / 0.60 / 8 / 1 | — |
| Лента Даром | `feed_w_season` | 100 | D-69 |
| Лента | `feed_signals_enabled` / `feed_holdout_pct` | False / 0 | D-127, D-153 |
| Лента | `feed_read_rate_per_min` / `_per_day`; `swipe_signal_rate_per_min` / `_per_day` | 120 / 5 000; 90 / 3 000 | — |
| «Пропущенные» | `swipe_missed_max` / `swipe_missed_window_hours` | 10 / 72 ч | D-31 |
| Shop | `shop_feed_enabled` / `shop_sync_hour_utc` | False / 2 (UTC) | D-149 |
| Shop | `shop_skip_days` | 7 | D-0.9 |
| Shop | `shop_live_page_size` / `shop_store_page_share` / `shop_w_fresh` | 10 / 0.5 / 0.0 | D-163 |
| Shop | `shop_explore_epsilon` / `shop_smart_explore` | 0.15 / False | D-164 |
| Shop | `shop_feed_rate_per_min` / `_per_day`; `shop_action_rate_per_min` / `_per_day` | 120 / 5 000; 60 / 1 500 | — |
| Shop | `shop_frames_enabled` / `shop_frames_daily_cap` | False / 2 000 | D-0.46 |
| Касса | `billing_enabled` | False | D-55 |
| Касса | `billing_products` | примерка вещи: 1 — 49 ₽, 10 — 249 ₽, 30 — 599 ₽, 50 — 890 ₽; примерка образа: 1 — 99 ₽, 5 — 399 ₽, 15 — 990 ₽ (сверка с офертой — `check_prices.py`) | D-55 |
| Касса | `tryon_welcome_credits` / `tryon_bot_bonus_credits` | 3 / 2 (разово) | D-55, D-57 |
| Касса | `tryon_daily_cap` / `look_tryon_daily_cap` | 30 / 20 в сутки | D-55 |
| Гардероб | `wardrobe_enabled` | False | D-66 |
| Гардероб | `wardrobe_own_uploads_max_per_day` / `wardrobe_feed_adds_max_per_day` / `wardrobe_shop_adds_max_per_day` | 30 / 20 / 20 | D-142 |
| Гардероб | `wardrobe_max_looks` / `wardrobe_max_accessories_per_look` / `wardrobe_max_custom_categories` | 20 сохранённых образов (образы дня не считаются) / 6 / 8 | D-66, D-94 |
| Гардероб | `wardrobe_tryon_free_looks` / `daily_look_renders_max_per_day` / `tryon_model_photo_max_per_day` | 1 (разово) / 3 в сутки / 10 в сутки | D-66, D-123, D-142 |
| Гардероб | `vision_detect_max_per_day` | 60 | D-67 |
| Вход | `sms_code_length` / `sms_code_ttl_sec` / `sms_max_requests_per_day` / `sms_max_verify_attempts` / `sms_lockout_sec` / `sms_resend_cooldown_sec` | 4 / 600 с / 3 / 5 / 1 800 с / 60 с | D-11 |
| Вход | `sms_provider` / `sigma_primary_channel` / `sigma_fallback_timeout_sec` | "dev" / "otpcall" / 50 с | D-11 |
| Вход | `access_token_ttl_min` / `refresh_token_ttl_days` | 30 мин / 30 дней | — |
| Вход | `telegram_code_fallback_enabled` | False | D-73 |
| Пуши | `push_provider` | "noop" | D-129 |
| Пуши | `push_quiet_start_hour` / `push_quiet_end_hour` | 22 / 9 по часовому поясу города получателя; в таблице `_CITY_TZ` (`services/push_service.py`) только Москва, Санкт-Петербург и Казань, все остальные города считаются по Europe/Moscow; пуш в окне отбрасывается, а не откладывается | D-129 |
| Пуши | `push_chat_min_interval_sec` / `push_dedup_ttl_sec` / `push_max_recipients` / `push_max_tokens_per_user` | 60 с / 86 400 с / 1 000 / 10 | D-129 |
| Вывоз | `pickup_ip_per_day` / `pickup_dedup_hours` / `pickup_global_per_day` | 3 / 24 ч / 200 | D-78 |
| Обратная связь | `feedback_max_per_day` | 10 | D-72 |

### 20.9. Открытые параметры, техдолг, расхождения

- **Техдолг** — [docs/TECHDEBT.md](docs/TECHDEBT.md) (сверен 2026-09-29): блокирующих деплой пунктов нет; «взять в ближайшую неделю» — T-1 … T-4; «когда дойдут руки» — T-5 … T-20; отдельные пункты T-promo-1, T-promo-2, T-slog-1, T-env-1, T-shop-sizes-1; раздел «Принято осознанно».
- **Открыто по Shop** — §4 «Открытые вопросы» и §7 «Что осталось» роадмапа эпика; витрина метрики Shop (§19.11); условия партнёрских программ для D-155 — за владельцем.
- **Открыто за владельцем по D-165:** уведомления РКН, декларации Play Console и App Store, выключение вероятностной атрибуции iOS в AppMetrica, экран «Лицензии» (T-16).
- **Параметры, которые код сам называет открытыми или допущениями:** `post_dispute_window_hours` (тюнить по доле удовлетворённых пост-споров), `free_cancels_quota` (подобрано, не выведено), пороги публичного канала аналитики `public_analytics_*` (поправить по факту 429 после выката), подъём `acquisition_clicks_retention_days` выше 7 (решение владельца, законно только после публикации Цели 12), цены категорий D-02.
- **Расхождения документов с кодом, найденные при сборке раздела:**
  - D-11 в журнале называет primary-каналом flash call; в коде по умолчанию `sigma_primary_channel = "otpcall"`.
  - D-16 про облачный EAS Build не амендирован, фактический путь — локальные сборки; self-host OTA снят только строкой в D-148, OTA идёт через EAS Update.
  - Комментарий в `scripts/preflight.sh` называет недоступные Postgres или Valkey провалом, а код помечает pytest пропущенным и завершает прогон с кодом 0.
