# SWAP Shop — архитектура

> **Написано по коду 2026-09-29.** Решения и история — docs/research/shop-transition-2026-09-18/.

Лента одежды магазинов-партнёров внутри SWAP. С 2026-09-28 это главная подача продукта
([positioning.md](../positioning.md)). Здесь описано то, что есть в коде. Прод-значения флагов и
числа каталога из кода не видны; датированные записи о проде собраны в §9. Смежное:
[feed-algorithm.md](feed-algorithm.md) (лента Даром), [wardrobe-core.md](wardrobe-core.md) (шкаф),
[analytics.md](analytics.md).

## TL;DR

1. **Путь А** (D-0.1): лента → экран товара → «В магазин» → сайт магазина во внешнем браузере.
   Заказа, корзины, оплаты и баллов внутри нет.
2. **Одна сеть, Admitad**, 9 коннекторов, по одному на пару «сеть × магазин» (D-0.32). GdeSlon и
   Zarina удалены (D-167).
3. **Раз в сутки** магазин снимается целиком: YML → нормализация коннектором → upsert в `shop_*` по
   `content_hash`. С вещами Даром товары связывает только атомик `categories.key` (D-0.36).
4. Узел фида без атомика уходит в **очередь CRM**. В ленту магазин попадает только после
   **необратимой** галки «Выпустить в ленту» (D-0.48).
5. **Лента** — скор в SQL по странице, квота на магазин, ε-разведка. «Мой размер» прячет только
   точный промах (D-162).
6. **Ссылка** берётся из фида как есть, `subid` (хэш сессии) дописывается в момент клика; `user_id`
   в партнёрскую цепочку не уходит (D-60).
7. Всё пользовательское закрыто `SHOP_FEED_ENABLED` (дефолт `false`); CRM и ручное снятие — нет.

---

## 1. Путь пользователя

| Шаг | Что происходит | Ручка |
| --- | --- | --- |
| Лента | позиция `main` = SWAP Shop, `kids` = SWAP Kids | `GET /shop/feed` |
| Свайп вправо | закладка, +1 на сердце в баре (D-0.21), без холда и баллов | `POST /shop/products/{id}/favorite` |
| Свайп влево | скрыть на 7 дней (D-0.9) | `POST …/skip` |
| Тап | экран товара: галерея (D-0.46), только финальная цена (D-0.25), размеры, цвета, состав или описание, строка «Реклама · … · erid» | `GET /shop/products/{id}` |
| «В магазин» | ссылка с subid → системный браузер, без шторки (D-0.22); товар автоматически сохраняется | `POST …/out` |
| Строка магазина | экран магазина: логотип, юрлицо · ИНН, условия, сетка (D-0.23) | `GET /shop/stores/{id}` |
| «В гардероб» | снимок кадра в шкаф до покупки (D-0.47) | `POST/DELETE …/wardrobe` |
| Долистал фото | доготовить остальные кадры | `POST …/photos` (202) |
| Фильтры | категории, размер, цена (2/5/10 тыс.), магазины | `GET /shop/filters` |
| Избранное | товары вместе с вещами; «РАСПРОДАНО», «Дешевле на N ₽» (`saved_price − price`) | `GET /favorites/all`, `/favorites/unseen`, `/favorites/seen` |

Мобилка: [FeedScreen](../../mobile/src/screens/feed/FeedScreen.tsx) лениво подключает
[ShopFeedScreen](../../mobile/src/screens/shop/ShopFeedScreen.tsx) (колода
[ShopSwipeDeck](../../mobile/src/components/shop/ShopSwipeDeck.tsx), шторка
[ShopFilterSheet](../../mobile/src/components/shop/ShopFilterSheet.tsx)),
[ShopProductScreen](../../mobile/src/screens/shop/ShopProductScreen.tsx),
[ShopStoreScreen](../../mobile/src/screens/shop/ShopStoreScreen.tsx); сеть —
[api/shop.ts](../../mobile/src/api/shop.ts), терпимый разбор ответов — [lib/shopApi.ts](../../mobile/src/lib/shopApi.ts)
(OTA и деплой бэка едут независимо), тексты — [lib/shopScreen.ts](../../mobile/src/lib/shopScreen.ts).
Избранное — [FavoritesTray](../../mobile/src/screens/favorites/FavoritesTray.tsx) и
[favoriteEntries.ts](../../mobile/src/lib/favoriteEntries.ts).

Рядом, но не Shop:

- на магазинных лентах в баре нет диска «Отдать» (D-0.2, D-0.18; `barLayout` в [lib/shopFeed.ts](../../mobile/src/lib/shopFeed.ts));
- онбординг v2 и серверная позиция ленты (`PUT /users/me/feed-position`) живут только при
  `SHOP_FEED_ENABLED` ([onboarding_service.py](../../backend/app/services/onboarding_service.py));
- 404 `not_found` от `/shop/*` переводит клиент в режим «без Shop» до выхода на передний план
  ([store/shopAvailability.ts](../../mobile/src/store/shopAvailability.ts));
- корзины нет: «Корзина» в избранном — вымышленное превью за `SHOP_PREVIEW = false`.

---

## 2. Карта слоёв

```text
Admitad API ─► shop/networks/admitad.py   OAuth2, карточка программы, потоковый YML → RawOffer
            ─► shop/connectors/admitad_*  StoreConnector: ветка, исключения, категория, размеры, кадры
            ─► shop/sync.py               build_products → NormalizedProduct (без БД)
            ─► services/shop_sync_service apply_products → shop_* (транзакция на магазин)
workers/shop.py  крон снятия, превью, логотип, порядок кадров, прогон фото, уборка сирот
api/shop.py → services/shop_service.py              → mobile
api/admin_shop.py → services/admin_shop_service.py  → frontend-admin «Магазины»
```

Контракт коннекторов и воркера — [shop/ports.py](../../backend/app/shop/ports.py), DTO —
[shop/dto.py](../../backend/app/shop/dto.py). Таблицы — [models/shop.py](../../backend/app/models/shop.py) и соседи:

| Таблица | Что хранит |
| --- | --- |
| `shop_stores` | магазин = коннектор: данные сети (юрлицо, ИНН, логотип) и CRM (`enabled`, `ready_for_feed`, `placement`, `cities`, `ai_processing_disabled`), `last_sync_stats`, `media_backfill` |
| `shop_products` | карточка = модель × цвет: цена в рублях, `pictures`, `frame_analysis`, `attrs`, `sizes_in_stock`, `out_url`, `erid`, `status`, `missing_streak`, `content_hash` |
| `shop_skus` | размер: метка фида, наш `ItemSize` или NULL, остаток, ссылка на размер |
| `shop_category_map` | узел фида → атомик, статус AUTO / PENDING / MANUAL / IGNORED |
| `shop_favorites`, `shop_swipes_left` | сохранённое (`saved_price`) и скрытое до `until` |
| `shop_out_clicks` | журнал уходов: только `subid` |
| `shop_out_intents` | «ушла в магазин» с `user_id`, но без товара в открытом виде |
| `shop_interactions` | журнал решений HEART / UNHEART / SKIP / WARDROBE |
| `shop_product_features` | признаки для ленты: из фида и от Sonnet |
| `shop_frame_batches` | партии нейросети для кадров |
| `user_store_taste` | ночной вкус по магазину; вкус по атомику и живой профиль общие с Даром |

Строки `shop_products` не удаляются никогда: на них ссылаются сохранённое, шкаф и журналы.

---

## 3. Магазины

Реестр — [shop/registry.py](../../backend/app/shop/registry.py), общая нормализация —
[connectors/base.py](../../backend/app/shop/connectors/base.py). Сеть у всех — Admitad.

| Ключ | Магазин | Программа | Размеры | Размещение | Особенности |
| --- | --- | --- | --- | --- | --- |
| `admitad_finn_flare` | Finn Flare | 115422 | да, с остатком | main | эталон: карточка = `group_id` × `param[Цвет]`, оффер = размер, узел = лист дерева |
| `admitad_ostin` | O'STIN | 78693 | нет | both | узел = `param[Товарная группа]` (D-0.39); склейка цветов (D-0.38) с ключом M11 и `legacy_keys` |
| `admitad_love_republic` | LOVE REPUBLIC | 14725 | нет | main | всё `women`; превью заменяется оригиналом; описание; «Корсеты \| Топы» в `allowed_node_names` (D-0.41); неизвестный узел → атомик по слову |
| `admitad_sportmaster` | Спортмастер | 14647 | да, из строки («44-46», «42.5»), остаток неизвестен | both | дерева нет, ветка по `param[Пол]` + `param[Возраст]`; **незнакомый узел не импортируется** (снаряжение), а не идёт в очередь |
| `admitad_thecultt` | The Cultt | 144624 | только обувь | main | ресейл, вещь = оффер; только «Сумки» и «Обувь»; английский лексикон |
| `admitad_sela` | SELA | 6476 | нет | both | `param` нет, заголовок из `<name>`; ключ узла — подпуть с разрешением по префиксам; Девушки → `women`; описание без сноски |
| `admitad_ekonika` | ЭКОНИКА | 8725 | да, списком, наличие по офферу | main | обувь и сумки; заголовок из `<name>` без «женские» и бренда; битые превью → оригинал; состав из «Материал верха» |
| `admitad_gate31` | Gate31 | 22489 | да; джинсы `W27L30` → наш размер | main | `title_first`; английские параметры получают русские синонимы; карточка = страница товара; корсет и боди — топы |
| `admitad_befree` | befree | 28532 | нет (в фиде один размер на цвет) | main | `title_first`; пол по `param[Пол]`; кадры 400 → 1024 px |

«Размещение» — только **начальное** значение `placement`: после создания строки его и города
правит CRM, а снятие не трогает. Поэтому SWAP Kids сегодня собирается из трёх магазинов с `both`.
Детские карточки магазина с `main` (например, ветка `детям` у Finn Flare) не видны ни в одной ленте.

GdeSlon и `gdeslon_zarina` удалены (D-167); значение `ShopNetwork.GDESLON` осталось в PG-enum.

**Новый магазин:** коннектор + строка в `CONNECTORS` одним коммитом (иначе воркер падает на
`ImportError`), фикстура в `backend/tests/fixtures/shop/`, тест в `test_shop_connectors.py`, разбор
фида `2N-feed-*.md` в папке исследования. Приезжает невыпущенным (§5).

---

## 4. Снятие фида

### 4.1 Откуда и когда

[networks/admitad.py](../../backend/app/shop/networks/admitad.py): OAuth2 `client_credentials` →
`GET /advcampaigns/{id}/website/{ADMITAD_WEBSITE_ID}/` → юрлицо, сайт, логотип и
`products_xml_link` → YML потоком. API товаров нет (scope не выдан), генератор диплинков не
вызывается. [networks/base.py](../../backend/app/shop/networks/base.py): 3 ретрая на 5xx и сбой
соединения, потолок 256 МБ, ошибки без query. Цена парсится строго в целые рубли; оффер без
id, url или цены пропускается. `erid` берётся из query `url`, `ulp` становится `destination_url`.

[workers/shop.py](../../backend/app/workers/shop.py), крон в [worker.py](../../backend/app/workers/worker.py):

- `shop_sync_all` в `SHOP_SYNC_HOUR_UTC`:10 (дефолт 02:10 UTC) **спит при выключенном
  `SHOP_FEED_ENABLED`**. Ставит `shop_sync_store` на каждый коннектор, включая выключенные: их
  каталог надо погасить.
- `shop_sync_store` идёт под Valkey-локом `shop:sync:lock:{key}` (TTL лока 3600 с, таймаут самой
  задачи 1800 с, `workers/shop.py`). Её же ставит
  CRM «Снять фид сейчас» без мастер-флага (409 при env-выключателе или идущем снятии).
- Порядок: магазин выключен → каталог в HIDDEN без сети. Иначе сеть и `build_products` вне
  транзакции, затем одна транзакция (`upsert_store`, `apply_products`, `last_sync_stats`). После
  коммита — медиа, перепроверка кадров, логотип, тревога `SHOP_CATALOG_DROP` при падении активных
  больше чем вдвое, `shop_frames_submit` при `SHOP_FRAMES_ENABLED`. Ошибка не выбрасывается, а
  ложится в `last_sync_stats.error` без секретов.

### 4.2 Нормализация: `StoreConnector`

[connectors/base.py](../../backend/app/shop/connectors/base.py), [shop/sync.py](../../backend/app/shop/sync.py).
Порядок фиксирован:

1. **Ветка** по корню дерева: `женщинам` → `women`, `детям` → `kids`, прочее отбрасывается до
   группировки (D-0.19). Коннекторы без такого дерева берут ветку из параметров.
2. **Группировка**: `grouping_key` → `regroup` (склейка цветов) → `product_key`.
3. **Исключения D-0.35**: токены узлов (бельё, боди, корсеты, купальники…) и точные слова названия
   (бюстгальтер, носки, термобельё…). Исключения из правила: `allowed_node_names`,
   `allowed_title_tokens`; свои добавки — `extra_excluded_*`.
4. **Категория**: `category_map` даёт узлу атомик, группу или `None` («не импортируем»); узла нет →
   `unmapped`. Атомик уточняется первым словом названия внутри группы узла (лексикон модерации +
   `SHOP_TITLE_LEXICON` + `extra_lexicon`). С **`title_first`** порядок другой: `None` узла → слово
   по всему лексикону → атомик узла → очередь. Детская ветка — перевод взрослого атомика в `KIDS_*`
   (D-0.40). Итоговые `ACC_JEWELRY`, `ACC_GLASSES`, `UNDER_TIGHTS` не импортируются (D-0.43).
5. **Размеры** (D-0.36): таблица своя у коннектора, шкала — из `size_scale` атомика (D-52).
   Нераспознанная метка остаётся `size_label` без `size`: видна, но не фильтруется.
6. **Цена** — минимум по доступным SKU. `old_price` хранится, но ни в скор, ни в фильтры, ни на
   экран не идёт (D-0.25, D-157).
7. **Кадры**: не больше 8; `attrs.head_frames` отмечает кадры цвета-представителя.
8. **Описание** — только через `description_of` (D-0.42): Love Republic, SELA, ЭКОНИКА, Gate31, befree.
9. **`content_hash`** — sha256 значимых полей с SKU. `legacy_keys` (M11) — прежние ключи карточки.

### 4.3 Запись: `apply_products`

[services/shop_sync_service.py](../../backend/app/services/shop_sync_service.py), батчи по 500.

- **Смена ключа (M11):** старая строка получает новый ключ, дубли сливаются в старшую вместе с
  сердцами, скипами, шкафом, журналом и разметкой кадров.
- **Категория по приоритету:** узел IGNORED → HIDDEN; MANUAL → атомик модератора, кроме карточек с
  атомиком из слова (`category_from_title`); атомик дал узел → строка карты AUTO; атомик только из
  слова → карточка ACTIVE, а узел остаётся PENDING; атомика нет → UNMAPPED + PENDING. Ключ вне сида
  `categories` → UNMAPPED.
- Ссылка не `http(s)` → исключение `bad_out_url_scheme`.
- **Хэш совпал** → меняются только `last_seen_at`, `missing_streak`, статус, категория. **Не
  совпал** → поля, upsert SKU (лишние удаляются), пересчёт `sizes_in_stock`.
- **M10:** снятый с продажи SKU пишется с `stock = 0`; карточка без доступного SKU — SOLD_OUT.
- Тем же проходом `shop_features.refresh_store_feed` пишет признаки фида: семья цвета по слову
  ([shop_color_map.py](../../backend/app/services/shop_color_map.py)), пол детской вещи, ценовая полоса.

| Ситуация | Итог |
| --- | --- |
| есть, узел смаплен, в продаже / распродана | ACTIVE / SOLD_OUT |
| узел без решения | UNMAPPED, узел PENDING |
| исключена | новая не создаётся; существующая → HIDDEN с `exclusion_reason`, CRM её не оживит |
| **нет в снятии** | `missing_streak += 1`; из ленты уходит сразу (`SHOP_FEED_HIDE_AFTER_MISSES = 1`); второй пропуск подряд → SOLD_OUT, в сохранённом «РАСПРОДАНО»; вернулась → ACTIVE |
| пустое снятие при живом каталоге | пропуски не ставятся: это сбой выгрузки |
| магазин выключен | весь каталог HIDDEN; включение из CRM возвращает его одним UPDATE |

### 4.4 Медиа

- **Превью** — [shop_media.py](../../backend/app/services/shop_media.py), медиа-очередь (D-142).
  Снятие готовит первые 3 кадра в порядке показа, остальные — по `POST …/photos`. Ключ
  `shop/{store}/{product}/{sha(src)}.{ext}`, публичный, идемпотентно по `src`; SSRF-гард, `image/*`,
  до 8 МБ. После трёх неудач кадр «мёртвый», снятие его больше не гоняет.
- **Полоса под стеклом** с 28.09 не делается (`SHOP_MEDIA_BANDS = false`).
- **ETag:** в запись кадра кладётся ETag или Last-Modified. Если фид обновил карточку без смены
  адресов, HEAD проверяет метку, и изменившийся кадр перекачивается (раз в сутки на карточку).
- **Сироты** — [shop_media_orphans.py](../../backend/app/services/shop_media_orphans.py), 04:30 UTC:
  ключи `shop/<store_id>/` без ссылки и старше 24 ч. По умолчанию только считает; удаляет при
  `SHOP_MEDIA_ORPHAN_DELETE=true`.
- **Логотип** — [shop_logo.py](../../backend/app/services/shop_logo.py) (D-0.45), только шапка магазина.
- **«Обработать все фото»** — [shop_media_backfill.py](../../backend/app/services/shop_media_backfill.py)
  (D-0.48): из CRM, крон каждые 2 мин кладёт партию 100, пока медиа-очередь короче 300. Прогресс
  считается по `pictures`; мастер-флагом не гейтится.

---

## 5. Категории, CRM и выпуск в ленту

Узел в карте — `external_category_id` = `connector.node_id` (по умолчанию `categoryId` фида;
O'STIN — `КОРЕНЬ|Товарная группа`, Спортмастер — `ветка|узел`).

| Статус | Кто ставит | Смысл |
| --- | --- | --- |
| AUTO | снятие | атомик из словаря коннектора, идёт за словарём |
| PENDING | снятие | решения нет, карточки UNMAPPED, узел в очереди |
| MANUAL | модератор | сильнее словаря, но не трогает карточки с атомиком из слова |
| IGNORED | модератор | узел не показываем, карточки HIDDEN |

CRM: [ShopStoresPage.vue](../../frontend-admin/src/pages/ShopStoresPage.vue),
[ShopCategoryMapPage.vue](../../frontend-admin/src/pages/ShopCategoryMapPage.vue); API
[api/admin_shop.py](../../backend/app/api/admin_shop.py), логика
[admin_shop_service.py](../../backend/app/services/admin_shop_service.py). Доступ — `ModeratorUser`,
мастер-флагом не гейтится; каждое действие пишется в журнал аудита.

| Ручка | Что делает |
| --- | --- |
| `GET /admin/shop/stores` | список по реестру, включая ни разу не снимавшиеся: статус, снятие, счётчики, кадры, очередь |
| `PATCH /admin/shop/stores/{key}` | `enabled` (сразу гасит или оживляет каталог), `cities` (D-0.28), `placement`, `ready_for_feed: true` |
| `POST …/{key}/sync` | ручное снятие, 202 |
| `POST …/{key}/media-backfill` | `start` / `stop` / `resume` |
| `GET /admin/shop/category-map` | очередь (по умолчанию PENDING): путь, число товаров, до 5 примеров, селект атомика |
| `PUT /admin/shop/category-map/{id}` | атомик → MANUAL, `null` → IGNORED; к карточкам узла применяется сразу |
| `GET` / `PUT /admin/shop/frames` | бюджет нейросети, $ в сутки; PUT только `SuperAdminUser`, до $1000 |

**Три выключателя видимости** (D-0.48, `shop_service._store_live_where`), складываются через «И»:
env `SHOP_DISABLED_CONNECTORS` (аварийный, из CRM не включить) → `enabled` (обратимый) →
`ready_for_feed` (**односторонний**: 409 `shop_store_ready_is_one_way` и триггер
`shop_store_ready_one_way` в базе). Новый магазин после первого снятия не виден, пока галку не
поставили; перед выпуском CRM предупреждает о необработанных кадрах. Невыпущенного магазина нет ни
в ленте, ни в фильтрах, ни на экране магазина, по прямому id — 404. Миграция
[d1f4a7c92b60](../../backend/alembic/versions/d1f4a7c92b60_shop_store_ready_for_feed.py) выпустила
Finn Flare, O'STIN и Love Republic там, где их строки уже были.

---

## 6. Порядок кадров нейросетью (D-0.46)

[services/shop_frames.py](../../backend/app/services/shop_frames.py). Магазин часто ставит первым
кадр в рост, а карточка кропит по верху. Нейросеть кадры **только переставляет**: кропить ленту
запрещено.

- **Одна партия Message Batches, три вида запроса**, ответ заперт forced tool: `p{id}` — порядок
  кадров и пригодность для примерки и пэкшота; `b{id}` — рамка вещи на кадре для шкафа (кроп только
  там, D-0.47); `a{id}` — атрибуты для ленты (D-155, флаг `SHOP_ATTRS_ENABLED`, выключен). Модель
  `SHOP_FRAMES_MODEL` (дефолт `claude-sonnet-5`), ключ `NEURO_API_KEY`, кадры 512 px. Уходят
  название, ключ категории, кадры, в перестановке ещё имя магазина; о людях ничего.
- **Применение при чтении** (`ordered_pictures`): `pictures` всегда в порядке магазина, перестановка
  действует, пока набор `src` тот же и уверенность ≥ `SHOP_FRAMES_MIN_CONFIDENCE` (0,6). Чужой цвет
  склейки первым не встаёт. Перестановка — от двух кадров, рамка — и одиночным. Одна партия в
  полёте, до 3 попыток на набор кадров.
- **Кандидаты:** ACTIVE, магазин включён, без env-выключателя и `ai_processing_disabled`. Галка
  выпуска не нужна: кадры готовят заранее. Allowlist — `SHOP_FRAMES_STORES`; снос по претензии —
  `python -m app.scripts.shop_features purge-store <key>`.
- **Бюджет** (`is_active`): бюджет из CRM (`money_settings.frames_budget_cents`) сильнее env.
  Больше нуля — работает и без `SHOP_FRAMES_ENABLED`; ноль — стоп; не задан — по env с потолком
  `SHOP_FRAMES_DAILY_CAP` позиций. Расход считается по партиям за московские сутки. Оценки в
  журнале роадмапа 23.09: $0,0075–0,012 за позицию, весь каталог на тот день ≈ $74.
- **Расписание:** `shop_frames_tick` каждые 10 минут ставит `collect`, раз в час — `submit`;
  `submit` ставится и после снятия, и после каждой собранной партии.

---

## 7. Лента Shop

`GET /shop/feed?position=main|kids&cursor&limit&categories&sizes&price_max&stores`,
`shop_service.feed` ([shop_service.py](../../backend/app/services/shop_service.py)). Страница режется
до `SHOP_LIVE_PAGE_SIZE` (10); лимит — 120 запросов в минуту, 5000 в сутки.

**Кто виден:** ACTIVE, `available`, `missing_streak` меньше порога; магазин выпущен, включён, не
выключен env; `main` — размещение MAIN|BOTH и ветка `women`, `kids` — KIDS|BOTH и `kids` (ветка из
`attrs.branch`, иначе по размещению); минус сохранённое и скрытое.

**Скор** считается в SQL по всему видимому каталогу, снапшота колоды нет (D-0.49):

| | Живой профиль (D-153) | Формула волны A |
| --- | --- | --- |
| Когда | `SHOP_PROFILE_V2=on` и `FEED_SIGNALS_ENABLED` и не холдаут | иначе, в том числе на дефолтах кода и при сбое профиля |
| Персональная часть | `40·tanh(x/40)` из [feed_profile.py](../../backend/app/services/feed_profile.py): атомик с группой и Thompson, магазин, ценовая полоса, цвет, принт, стиль, силуэт, пол и размер детской вещи | 28 × вкус по атомику со срезами по сезону + 4 × вкус по магазину (H5) |
| Квота | мягкая: −2 за повтор магазина, не больше половины страницы (D-163) | ярусы по 3 карточки на магазин |

К обоим добавляется профиль фазы C ([shop_profile.py](../../backend/app/services/shop_profile.py)):
размер 10, цена 6, цвет гардероба 3, комплементарность 4, город 5 — ранжирует, не прячет. Свежести
нет (D-163), скидки нет (D-157). Линия профиля по позиции: `main` → ADULT, `kids` → KIDS_SHOP
(K-LEAK).

**Страница:** не больше 3 карточек подряд от магазина; ε-разведка 0,15 (категории, которых нет на
странице, около позиций 5, 12, 19), умная разведка выключена (D-164). Пагинация — множество
отданного в Valkey (H1, 30 мин), без Valkey keyset-фолбэк. Лог выдачи — на каждой странице,
`shop_feed_loaded` и монитор пузыря — на первой.

**«Мой размер» (D-162, `_size_filter`):** `sizes_in_stock IS NULL` проходит; `[]` не проходит; по
каждой шкале с выбранным размером товар с размерами этой шкалы обязан иметь выбранный, а товару без
этой шкалы она безразлична. На мобилке чип появляется только после выбора размера: своего размера в
профиле нет. Товары Love Republic, SELA, O'STIN и befree проходят при любом размере.

**Сигналы:** журнал `shop_interactions` пишется только при `FEED_SIGNALS_ENABLED`
([shop_signal_service.py](../../backend/app/services/shop_signal_service.py)). Ночной пересчёт
([workers/feed_signals.py](../../backend/app/workers/feed_signals.py)): сердце +1, скип −0,5, гардероб +2,
уход +4 из `shop_out_intents`; во взрослом профиле действия Shop весят ×0,5. Уход в журнал решений
не пишется: профиль видит его эфемерным счётчиком Valkey без товара.

---

## 8. Переход в магазин и маркировка

**Ссылка.** `out_url` — `url` оффера из фида Admitad, уже партнёрская:
`https://<трекер>/g/<код>/?erid=…&ulp=<страница товара>`. Трекинговый домен у каждой программы свой,
мы его не переписываем. У SKU своя ссылка, если оффер = размер (Finn Flare, Gate31), иначе общая.
`destination_url` = `ulp`, `erid` = параметр той же ссылки. Готовой строки пометки Admitad не отдаёт.

**`POST /shop/products/{id}/out` {`sku_id?`}** ([api/shop.py](../../backend/app/api/shop.py)):

1. Товар ACTIVE или SOLD_OUT, магазин живой, иначе 404.
2. `build_out_url`: плейсхолдер `{subid}`, если есть (реальные коннекторы его не ставят), иначе
   `subid=` в query заменяется или дописывается. Не `http(s)` → 404.
3. `ShopOutClick(product_id, sku_id, subid)` + событие `shop_out` (без `product_id`, если товар в
   шкафу). Коммит.
4. **Отдельной транзакцией** — `ShopOutIntent`: `user_id`, HMAC-токен товара, дата без времени,
   случайный id. Ни одна строка не склеивает `subid` с человеком (D-60; замок
   `test_shop_intents_d60.py`).
5. Ответ `{url}`.

`subid` = `analytics.session_hash(bearer)`, sha256[:16] от access-токена: меняется примерно раз в 30
минут, никогда не `user_id`. В `shop_out_clicks` его обнуляют через 12 месяцев, строка остаётся для
сверки с кабинетом.

**Клиент** (`goOut` в [ShopProductScreen](../../mobile/src/screens/shop/ShopProductScreen.tsx)):
проверка `http(s)` → `Linking.openURL` во внешний браузер → автосохранение товара, возврат к ленте,
AppMetrica `shop_out` (D-165). Ошибка → тост. Фолбэка на прямой URL (D-0.10) нет.

**Маркировка** (D-0.31): на экране товара одна строка «Реклама · <юрлицо или магазин> · erid <…>»
(`adMarkLine`), долгое нажатие копирует erid; в ленте пометки нет. На экране магазина — юрлицо ·
ИНН и «Продавец и условия покупки на сайте магазина».

---

## 9. Флаги и дефолты

Дефолты — [core/config.py](../../backend/app/core/config.py). Env бэка и воркера в Coolify
раздельный: то, что читает воркер (снятие, кадры, медиа, `ADMITAD_*`), нужно в обоих ресурсах.

| Флаг | Дефолт | Что за ним |
| --- | --- | --- |
| `SHOP_FEED_ENABLED` | `false` | мастер: `/shop/*` → 404, ночное снятие спит, онбординг v2 и товары в избранном выключены |
| `SHOP_DISABLED_CONNECTORS` | `""` | аварийный выключатель коннекторов |
| `SHOP_SYNC_HOUR_UTC` | `2` | час снятия |
| `SHOP_FEED_HIDE_AFTER_MISSES` | `1` | пропусков до ухода из ленты |
| `ADMITAD_CLIENT_ID` / `_SECRET` / `_WEBSITE_ID` | пусто / `0` | креды; без них `NetworkNotConfigured` |
| `SHOP_FRAMES_ENABLED` | `false` | кадры без бюджета в CRM |
| `SHOP_FRAMES_MODEL` / `_STORES` | `claude-sonnet-5` / `""` | модель, allowlist |
| `SHOP_FRAMES_MAX_PER_BATCH` / `_DAILY_CAP` | `100` / `2000` | партия, потолок в сутки без бюджета |
| `SHOP_FRAMES_MIN_CONFIDENCE` / `_MAX_ATTEMPTS` / `_IMAGE_WIDTH` / `_CROP_PAD` | `0.6` / `3` / `512` / `0.08` | порог, попытки, ширина, отступ кропа для шкафа |
| `SHOP_ATTRS_ENABLED` / `_DISABLED_STORES` | `false` / `""` | атрибуты от Sonnet |
| `SHOP_COLOR_FEED_FALLBACK` | `true` | цвет из слова фида, пока Sonnet не разметил |
| `SHOP_MEDIA_BANDS` / `SHOP_MEDIA_ORPHAN_DELETE` | `false` / `false` | полоса под стеклом; удаление сирот |
| `SHOP_MEDIA_BACKFILL_QUEUE_TARGET` / `_BATCH` | `300` / `100` | пейсинг прогона фото |
| `FEED_SIGNALS_ENABLED` | `false` | общий с Даром мастер сбора: журнал и живой профиль |
| `SHOP_PROFILE_V2` | `on` | живой профиль (`off` / `shadow` / `on`) |
| `SHOP_ATTENTION` / `SHOP_ATTR_FEATURES` / `FEED_KIDS_PROFILE` | `true` | внимание, атрибуты, детские признаки в профиле |
| `FEED_HOLDOUT_PCT` | `0` | холдаут |
| `SHOP_SOFT_QUOTA` / `SHOP_SMART_EXPLORE` | `true` / `false` | мягкая квота; умная разведка |
| `SHOP_EXPLORE_EPSILON` / `SHOP_LIVE_PAGE_SIZE` | `0.15` / `10` | разведка; страница |
| `SHOP_W_TASTE` / `_STORE` / `_FRESH` / `SHOP_LIVE_W_FRESH` | `28` / `4` / `0` / `0` | веса волны A и свежести |
| `SHOP_W_SIZE` / `_PRICE` / `_COLOR` / `_COMPLEMENT` / `_CITY` | `10` / `6` / `3` / `4` / `5` | профиль фазы C |
| `SHOP_STORE_RUN_MAX` / `_PAGE_SHARE` / `_REPEAT_PENALTY` | `3` / `0.5` / `2` | квоты на магазин |
| `SHOP_SKIP_DAYS` | `7` | срок скрытия |
| `SHOP_OUT_COUNTER_ENABLED` / `SHOP_INTENT_RETENTION_DAYS` | `true` / `120` | счётчик ухода; хранение намерений |
| `SHOP_ACTION_RATE_*` / `SHOP_FEED_RATE_*` | `60/мин, 1500/сут` / `120/мин, 5000/сут` | анти-DoS |

Не env, а данные CRM: `shop_stores.enabled` / `ready_for_feed` / `placement` / `cities` /
`ai_processing_disabled`, `money_settings.frames_budget_cents`.

Мобилка, константы по OTA: `SHOP_FEED_RELEASE = true` в [lib/shopFeed.ts](../../mobile/src/lib/shopFeed.ts)
(по комментарию, поднят 2026-09-28 по команде владельца), дев-переключатель `EXPO_PUBLIC_SHOP_FEED=1`
только в `__DEV__`; `SHOP_PREVIEW = false`, `FAVORITES_TRAY = true`
([lib/favoritesLayout.ts](../../mobile/src/lib/favoritesLayout.ts)); `SHOP_PREFETCH_FRAMES = 3`.

**О проде — только датированные записи в документах, не код:**

- 23.09, [роадмап §7 п. 6](../research/shop-transition-2026-09-18/00-roadmap.md): со слов владельца,
  `FEED_SIGNALS_ENABLED` и `FEED_DECK_ENABLED` на проде `true`.
- 24.09, роадмап §7: бэк Shop влит в `main` (`5ca6202`), `SHOP_FEED_ENABLED` держать `false` до
  OTA. Записи о включении нет.
- 29.09, D-167: Zarina на проде не включалась.

---

## 10. Решения и тесты

**Решения:** [00-roadmap.md](../research/shop-transition-2026-09-18/00-roadmap.md) — §0 (D-0.1…D-0.49),
§6 (журнал до 23.09), §7 (остатки); [DECISIONS.md](../DECISIONS.md) — D-153…D-159 (план ленты
25.09, фото в Anthropic D-155, скидка D-157), D-162, D-163, D-164, D-165, D-167. Спеки:
[08-ui-final.md](../research/shop-transition-2026-09-18/08-ui-final.md),
[19-feed-mapping.md](../research/shop-transition-2026-09-18/19-feed-mapping.md),
[21-feed-personalisation.md](../research/shop-transition-2026-09-18/21-feed-personalisation.md),
[feed-algorithm-plan-2026-09-25.md](../feed-algorithm-plan-2026-09-25.md) (M10, M11, SZ-NULL, H1,
H5, K-LEAK, S-LOG); разборы фидов `10`, `20`, `22`–`26` в той же папке; концепты —
[shop-2026-09-18/](../research/shop-2026-09-18/README.md). Ревью: `docs/qa-review-2026-09-21-shop.md`,
`docs/security-review-2026-09-21-shop.md`, `docs/qa-review-2026-09-24-shop-feed.md`,
`docs/security-review-2026-09-24-shop-feed-{A,B}.md`.

**Тесты бэка** (`backend/tests/`, фикстуры фидов с вымышленными брендами — `fixtures/shop/`):

- коннекторы и сеть: `test_shop_connectors.py`; цепочка коннектор → воркер → API: `test_shop_qa_stitch.py`;
- снятие: `test_shop_sync.py`, `test_shop_stock_and_keys.py` (M10, SZ-NULL, M11), `test_shop_models.py`;
- API и лента: `test_shop_api.py`, `test_shop_qa_api.py`, `test_shop_feed_pagination.py`,
  `test_shop_live_profile.py`, `test_shop_profile.py`;
- сигналы и D-60: `test_shop_interactions.py`, `test_shop_intents_d60.py`;
- кадры и медиа: `test_shop_frames.py`, `test_shop_attrs.py`, `test_shop_media_backfill.py`,
  `test_shop_media_orphans.py`, `test_shop_logo.py`;
- гардероб и CRM: `test_shop_wardrobe.py`, `test_admin_shop.py`; выгрузка для симуляции:
  `test_shop_catalog_export.py`.

**Тесты мобилки:** `mobile/src/**/__tests__/*shop*` — контракт (`shopApi`, `qaShopContract`), замки
флага (`shopFeedLock`, `qaShopFeedOff`, `shopAvailability`), бар (`shopFeedBar`), избранное
(`favoritesShopEntries`), экран и сигналы (`shopScreen`, `shopSignals`, `shopWardrobe`).

---

## 11. Где комментарии в коде отстали от кода

- Докстринг `shop_frames.py` говорит «Claude Haiku» и 384 px; дефолт — Sonnet 5 и 512 px.
- `shop/ports.py`, `models/shop.py`, `core/config.py` ещё упоминают GdeSlon и Zarina.
- `out_url` в `models/shop.py` описан «с плейсхолдером subid»; коннекторы его не ставят.
- Комментарий к `ADMITAD_WEBSITE_ID` говорит про диплинк; диплинк не используется.
- `registry.enabled_connectors` входит в `ShopPackage`, но крон его не зовёт: выключенные гаснут
  внутри `sync_store`.
