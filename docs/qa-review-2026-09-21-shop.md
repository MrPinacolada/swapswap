# QA review 2026-09-21: ветка `shop-feed` (SWAP Shop, D-0.36)

Функциональный sign-off tester'а. Объём: `git diff main...shop-feed` (141 файл, +20 411 / −225 на
момент старта). Спек: `docs/research/shop-transition-2026-09-18/08-ui-final.md`; данные
`19-feed-mapping.md` §5. Всё за `SHOP_FEED_ENABLED` (бэк) и `SHOP_FEED` (мобилка, константа
`mobile/src/lib/shopFeed.ts:28`, сейчас `false`).

**Важно про состояние ветки.** Прогон начат на `6e6e5ef`. Во время прогона родительская линия
закоммитила `d1af84a` («правки по security-ревью 21.09: H-1, M-1…M-4, функциональный блокер»),
и в этот же коммит попали мои QA-файлы `backend/tests/test_shop_qa_*.py` (инструкция была их не
коммитить; сделано не мной). Ниже каждый результат помечен, на каком HEAD он получен. Два теста
из моих QA-файлов красные **по замыслу**: они документируют открытые дефекты №2 и №3, и пока
дефекты не починены (или тесты не помечены `xfail`), CI ветки будет красным.

**Skill `engineering-skills:senior-qa` загружен и применён.** Что дал сверх ручного прогона:
(1) рамка «тестовая пирамида»: unit-слой воркера гонялся против фейкового пакета коннекторов,
интеграционного теста «реальный коннектор → воркер → API» не было, ровно там и лежал блокер №1;
skill'овый паттерн «мокай внешнюю зависимость, но держи контрактный тест на реальную реализацию»
превращён в `test_shop_qa_stitch.py`; (2) contract-test подход (MSW-грамматика «ответ сервера
поле-в-поле») перенесён на стык Pydantic ↔ TS: `mobile/src/types/__tests__/qaShopContract.test.ts`
парсит `schemas/shop.py` и сверяет 15 классов с `types/shop.ts` в обе стороны; (3) coverage gap
analysis вручную (LCOV к pytest неприменим): список непокрытых сценариев в §8; (4) fixture
factories: сид `_seed_shop`/`_user` из `test_shop_api.py` переиспользован, а не продублирован.

Правило tester'а про Playwright-матрицу viewport'ов относится к веб-фронту KOYCH.ME; здесь
веб-фронт только админка (собрана и типизирована, §D), мобилку в симуляторе смотрит владелец сам
(память проекта), скриншоты не делались.

## 1. Итог по линиям

| Линия | Вердикт | Коротко |
| --- | --- | --- |
| A. Регрессия без флага | **PASS** | `/shop/*` → 404, `/favorites` старой формы, `/users/me` только добавляет поля, `PUT feed-position` кроме `free` → 422; мобилка: все новые ветки за `SHOP_FEED`, старый онбординг по локальному `seen`, виньетка, диск, Kids-шторка на две строки; jest 85/85, tsc 0, full pytest зелёный (см. §2) |
| B. Инварианты §0 | **PASS** (бэк), **PASS с LOW** (мобилка) | бельё/носки/термобельё/купальники не импортируются (фикстуры обеих сетей), только женское, `old_price` ни в одной схеме, subid = sha256 от bearer, первые 16 hex, свайп вправо без баллов, «В магазин» без шторки, зелёного вне «Отдать» нет; запрещённые слова и тире в новых строках отсутствуют (легаси на `main` есть, INFO-13) |
| C. Жизненный цикл снятия | **PASS на фейке / FAIL на реальном коннекторе @6e6e5ef → PASS @d1af84a**, плюс 1 MEDIUM | все сценарии из задания покрыты `test_shop_sync.py` (24 функции, 26 кейсов с параметризацией на 6e6e5ef; +3 на d1af84a) и проходят; на реальном пакете первое снятие падало на `dict(p.attrs)` (дефект №1, починен в d1af84a); открыт дефект №2 (узел = атомик) |
| D. API | **PASS с 1 MEDIUM** | `test_shop_api.py` 15 + `test_admin_shop.py` 14 + `test_favorites.py` 18 зелёные (@d1af84a); `group_key` на экране товара `null` (дефект №3) |
| E. Стыки между линиями | **FAIL @6e6e5ef → PASS @d1af84a**, 1 MEDIUM открыт | `attrs` (№1) починен; enum сети/размещения ок (`test_upsert_store_accepts_real_connector_literals`); `pictures` dict → `pictures_meta` ок; TS ↔ Pydantic без расхождений; `feed_position` дефолт `free`, после v2 `main` ок; узел-как-атомик (№2) открыт |
| F. Смоки на живом дев-бэке | **PASS** | 14/14 пунктов, 5xx 0, трейсбеков 0; состояние дев-юзера 28 и магазинов возвращено; воркер без кредов пишет `NetworkNotConfigured: gdeslon: нет api_token` в `last_sync_stats.error` (если строка магазина есть), не падает |
| G. Мобилка | **PASS** (jest/tsc), **REVISE для включения флага** | экран «Избранное» (17) не собран (дефект №4), текст конца колоды без «N вещей в <городе>» (№5) |
| Security-reviewer | **revise** (файл `docs/security-review-2026-09-21-shop.md`) | 0 CRITICAL, 1 HIGH, 4 MEDIUM, 7 LOW; H-1, M-1…M-4 и блокер `attrs` закоммичены в d1af84a, повторного approve в файле нет |

## 2. Доказательства (команды и хвосты)

### Бэк, точечные прогоны (`swap_test`, последовательно)

```text
$ cd backend && PYTHONPATH=$PWD DATABASE_URL=…/swap_test .venv/bin/pytest tests/test_shop_connectors.py tests/test_shop_models.py -q
34 passed in 2.20s                                                   # @6e6e5ef
$ … pytest tests/test_shop_sync.py tests/test_shop_api.py tests/test_admin_shop.py tests/test_favorites.py -q
78 passed, 2 warnings in 12.23s                                      # @6e6e5ef

$ … pytest tests/test_shop_qa_stitch.py -q -x                        # @6e6e5ef, реальный пакет
  File ".../shop_sync_service.py", line 417, in _assign_fields
    product.attrs = dict(p.attrs)
TypeError: 'ProductAttrs' object is not iterable
FAILED test_real_connector_sync_writes_products[admitad_finn_flare-…]
FAILED test_real_connector_sync_writes_products[gdeslon_zarina-…]
FAILED test_real_connector_second_sync_is_unchanged
FAILED test_real_connector_feed_and_product_api_shape
4 failed, 1 passed

$ … pytest tests/test_shop_qa_stitch.py tests/test_shop_qa_api.py tests/test_shop_sync.py \
    tests/test_shop_api.py tests/test_admin_shop.py tests/test_shop_connectors.py \
    tests/test_shop_models.py tests/test_favorites.py tests/test_retention.py -q   # @d1af84a
FAILED tests/test_shop_qa_stitch.py::test_titleless_product_in_multi_atomic_node_must_stay_unmapped
FAILED tests/test_shop_qa_api.py::test_product_detail_carries_group_key_like_the_feed_card
2 failed, 178 passed, 2 warnings in 23.51s
```

Диагностический прогон с обходом `attrs` в тесте (`test_diag_downstream_of_attrs`) ещё на
6e6e5ef показал, что дальше по цепочке стыков нет: Admitad-фикстура даёт 64 оффера → 29 карточек
→ 24 ACTIVE (исключены 4 «носки», 1 «Термобелье»), GdeSlon 38 → 25 → 20 ACTIVE (исключены
2 «бюстгальтер», 3 «трусы»); фильтры: категории/размеры/магазины заполнены, `only.discount`
true. То же подтвердил зелёный `test_shop_qa_stitch.py` на d1af84a.

### Бэк, полный прогон (один, в самом конце, @d1af84a)

```text
$ cd backend && PYTHONPATH=$PWD DATABASE_URL=…/swap_test .venv/bin/pytest -q -p no:cacheprovider   # 13:38–13:43, других pytest на swap_test не было
FAILED tests/test_shop_qa_api.py::test_product_detail_carries_group_key_like_the_feed_card
FAILED tests/test_shop_qa_stitch.py::test_titleless_product_in_multi_atomic_node_must_stay_unmapped
2 failed, 2047 passed, 159 warnings in 273.29s (0:04:33)
```

Оба красных это мои QA-тесты на открытые дефекты №2 и №3; все существующие тесты ветки (включая
новые в d1af84a по security-правкам) зелёные.

Первый полный прогон на 6e6e5ef дал 13 failed / 2 errors / 2024 passed, из них 5 это мои QA-тесты
(дефекты №1…№3), а 8 failed + 2 errors (`test_referrals.py`, `test_wardrobe_api.py`,
`test_wardrobe_bg_removal.py`, `test_wardrobe_daily.py`) оказались ложными: в то же окно шёл
точечный прогон security-reviewer'а на той же `swap_test` (его отчёт: «112 passed», файл записан
в 13:14, мой полный прогон 13:09–13:14; ровно случай из памяти проекта про TRUNCATE-изоляцию);
прогон этих четырёх файлов в одиночку: `160 passed in 31.32s`.

### Линтеры / типы / миграции

```text
$ .venv/bin/ruff check app tests            → All checks passed!        (@d1af84a)
$ .venv/bin/mypy app                        → Success: no issues found in 225 source files
$ ruff format --check                       → 55 файлов «would reformat», все до ветки (CI гоняет только ruff check)
$ createdb swap_qa_mig && alembic upgrade head && alembic downgrade b3c8d1e57a24 && alembic upgrade head
  … Running upgrade e5b2d7c81f39 -> b7d2e4f19c53 … current: b7d2e4f19c53 (head)      # up/down/up чисто
$ alembic check   → дрейф только по старым partial-индексам (deals, payments, users…), по shop_* и users-колонкам расхождений нет
```

Индексы спека §1.2 на месте: `ix_shop_products_store_status`, `ix_shop_products_category_key`,
`ix_shop_favorites_user_created`, `ix_shop_swipes_left_user_until`. Воркер и API импортируются:
`WorkerSettings.functions` содержит `shop_sync_store`, `shop_media`; cron `shop_sync_all`.

### Мобилка (@d1af84a)

```text
$ cd mobile && npx tsc --noEmit            → TypeScript compilation completed, exit 0
$ npx jest src                             → Test Suites: 85 passed, 85 total
                                             Tests: 1 todo, 1225 passed, 1226 total
```

(один мой source-lock тест на `productOut → openURL` пришлось поправить под гард M-2 из d1af84a,
правка в рабочем дереве, не закоммичена.)

### Админка

```text
$ cd frontend-admin && npm run build       → vue-tsc --noEmit && vite build … ✓ built in 1.19s, 0 error/warning
```

### Живые смоки (дев-бэк :8000, база `swap`, юзер 28, флаг on → off)

`GET /users/me` → все 7 новых полей; `GET /shop/feed?position=main|kids` → 7 / 1 карточек, ключи
без `old_price`, серия магазинов `[1,1,2,2,2,1,1]`, `limit=2` проходит по курсору без дублей до
`null`; `GET /shop/filters` → категории/размеры/пресеты/магазины/`only`; `GET /shop/products/1` →
skus/attrs/`ad_mark_text`/erid/`store.conditions_text`/`destination_host`, 999999 → стандартный 404;
favorite ×2 → `{unseen_count:1}` идемпотентно, `/favorites/unseen` растёт, `/favorites/all` несёт
`kind:"product"` с `saved_price/current_price/price_drop/sold_out/seen`, `/favorites/seen` → 204 →
`{count:0}`; лента без сохранённых; `DELETE` идемпотентен; `GET /favorites` старый (39 записей,
только `item_id`, без `kind`); skip → 204 и `until = +7d`; `POST …/out` → `…?subid=b2f774eeabdb65dc`
(16 hex, не «28», телефона нет), `sku_id` чужой → 404, GdeSlon как есть; `/shop/stores/1` → шапка +
сетка + курсор; feed-position main/kids/free → 200, `shop` → 422; hints 204/204/422 → `/users/me`
true/true; complete → `onboarding_required:false`, версия 0→2, повтор идемпотентен; админка:
список 4 строк без товаров, PATCH cities/placement/enabled с каскадом hidden 4 → ACTIVE 4, 404/409/422,
`POST …/sync` → 202 (job удалён из Valkey), без токена 401, не-модератор 403. Флаг off: `/shop/*`
404, `/favorites/unseen` `{count:0}`, `/favorites/all` только вещи, `PUT main` → 422 `shop_disabled`.
Лог: 5xx 0, Traceback 0.

## 3. Найденные дефекты

| № | Sev | Где | Шаги | Ожидание / факт | Статус |
| --- | --- | --- | --- | --- | --- |
| 1 | **CRITICAL для эпика** (прод с флагом off не затронут) | `backend/app/services/shop_sync_service.py:417` `product.attrs = dict(p.attrs)`; контракт `app/shop/ports.py:70` (`Mapping`) против `app/shop/dto.py:107` (`ProductAttrs`, slots-dataclass) | реальный `registry.CONNECTORS[...]` + фикстура XML → `sync_store` | ожидание: карточки в `shop_products`; факт: `TypeError: 'ProductAttrs' object is not iterable` на каждой карточке, снятие откатывается, `last_sync_stats.error` записать некуда (строки магазина ещё нет), CRM видит «никогда не снимался» | **починен в d1af84a** (`_attrs_dict`), подтверждено `test_shop_qa_stitch.py` (7 зелёных) |
| 2 | **MEDIUM** | `shop_sync_service.py:298-307` (AUTO-строка узла с атомиком первой карточки) и `:313-314` (безымянная карточка наследует её); `app/shop/connectors/gdeslon_zarina.py:35-40` (узел = только подсказка группы: 1924 держит юбки, куртки, джинсы); `admin_shop_service.py` `decide_category_map` MANUAL → атомик на весь узел | `test_titleless_product_in_multi_atomic_node_must_stay_unmapped`: в узле 1924 «Юбка…», «Куртка…», «Изделие модельное» | ожидание (19-feed-mapping §3.4/§3.5): «Изделие модельное» → UNMAPPED, узел в очередь; факт: узел `AUTO → BOTTOMS_SKIRTS`, «Изделие модельное» ACTIVE как юбка; порядок офферов в фиде определяет категорию; решение модератора MANUAL по такому узлу переведёт куртки в юбки. В фикстуре (38 офферов) не проявляется, на полном фиде Zarina (1 446) проявится | открыт |
| 3 | **MEDIUM** (контракт) | `backend/app/services/shop_service.py:598` `_card(storage, prod, store, skus)` без `group_key`; ср. `cards_for` `:459-474` | `GET /shop/feed` → `group_key:"OUTERWEAR"`; `GET /shop/products/{id}` того же товара | `ShopProductDetail(ShopProductCard)` обещает то же поле; факт `null` у всех товаров (и в тесте, и на дев-бэке). Сейчас «Try on» гейтится карточкой колоды (`CardChrome.tsx:122`), поэтому UX не ломается | открыт |
| 4 | **HIGH при включении флага** (сейчас не влияет) | `mobile/src/types/favorite.ts`, `screens/favorites/FavoritesTray.tsx`, `FavoritesScreenClassic.tsx`; бэк-схема `schemas/favorite.py:72-93` | флаг on → свайп вправо в Shop → бейдж «1» на сердце → вкладка «Избранное» | спек §2.3 экран 17: один список вещей и товаров, «Смотреть», штамп «РАСПРОДАНО», чип «Дешевле на N ₽»; факт: `/favorites/all` в мобилке не читается нигде (`grep favorites/all src` пуст), зеркала `FavoriteEntryRead` нет, сохранённый товар не показывается, плашка «осталось в сохранённых» ведёт в пустоту | открыт |
| 5 | **MEDIUM при включении флага** | `mobile/src/lib/shopScreen.ts:22` | конец колоды Shop | спек §2.5 / кадр 11: «Ты пересмотрела всё» + «… что люди отдают даром: N вещей в <городе>»; факт: «Новые товары приходят каждый день. А пока посмотри, что люди отдают даром.», числа и города нет, данных для них экран не запрашивает | открыт |
| 6 | MEDIUM | `backend/app/services/admin_shop_service.py:324-366`, `api/admin_shop.py:74-96`; воркер `workers/shop.py:307-311` | два клика «Снять фид сейчас» подряд | ожидание (задание): 409 при уже идущем снятии; факт: лок `shop:sync:lock:{key}` проверяет только воркер, API отвечает 202 `{queued:true}` всегда, вторая задача молча `{"skipped":"locked"}`, модератор ждёт результата, которого не будет (= security L-3) | открыт |
| 7 | LOW | `admin_shop_service.py:240-271` | `PATCH /admin/shop/stores/{key}` с `cities`/`placement` | `placement` переносит каталог между Shop и Kids, в `admin_audit_log` строки нет (аудит только на `enabled`) (= security L-5) | открыт |
| 8 | LOW | `admin_shop_service.py:538-554` (`decide` MANUAL) | узел с HIDDEN-карточками, исключёнными по слову названия (D-0.35) | они становятся ACTIVE до следующего ночного снятия; для `revive` окно описано в докстринге, для `decide` нет | открыт |
| 9 | LOW | `backend/app/api/users.py:521` (`complete`), `onboarding_service.py:100-106`, `api/users.py:120` | флаг off после того, как при on записали `feed_position=main`; `POST …/onboarding/complete` при off | чтение `feed_position` не нормализуется к `free`; `complete` пишет версию 2 при выключенном Shop (единственный показ v2 можно «сжечь» вне штатного флоу). Зафиксировано `test_feed_position_and_onboarding_complete_when_shop_is_off` (зелёный, документирует поведение) | открыт |
| 10 | LOW | `mobile/src/screens/shop/ShopStoreScreen.tsx:147-148`; `lib/shopScreen.ts:67`; `lib/onboardingV2.ts:116-120` | экран магазина; плашка возврата; последний слайд онбординга без города | §2.3: строка условий **и** обязательная фраза «Продавец и условия покупки на сайте магазина», факт: при заполненном `conditions_text` фраза исчезает, а «Доставка по России · Оплата на сайте магазина» захардкожена на всех; §2.5 «<Вещь> осталась в сохранённых», факт «осталось» (средний род на любой заголовок); §2.4 «Далее» на каждом, факт «Начать» на последнем | открыт |
| 11 | LOW | `mobile/src/components/shop/ShopFilterSheet.tsx:212-220` | тап «Есть мой размер» без выбранных размеров | no-op с подсказкой; «моего» размера в профиле нет, чип лишь зеркалит выбранные | открыт (вопрос к спеку) |
| 12 | LOW | `backend/app/workers/shop.py:229-242` (`_record_error`) | первое снятие магазина падает (нет кредов, сеть, дефект №1) | ошибка только в логе: строки `shop_stores` ещё нет, `last_sync_stats.error` некуда писать, CRM показывает «никогда не снимался» без причины (`test_no_network_credentials_is_recorded_not_raised`) | открыт |

INFO (не дефекты ветки, для протокола):

- INFO-13. Легаси-копия на `main` нарушает правило запрещённых слов: `SwipeDeck.tsx:689` «Ты
  пересмотрела всё рядом», `FeedScreen.tsx:908/916/923` («рядом», «В твоём районе»), длинные тире
  в тостах `FeedScreen.tsx:811/924/931`, `FavoritesScreenClassic.tsx:205/302`. Не из этой ветки.
- INFO-14. `backend/.env.admitad` без `ADMITAD_WEBSITE_ID`; `registry.adapter_for` требует все три → даже
  с подключённым файлом снятие Admitad даст `NetworkNotConfigured`. За владельцем (Coolify).
- INFO-15. `NetworkAdapter.out_url` (`networks/admitad.py:201`, `gdeslon.py:224`) никем не вызывается;
  правило продублировано в `shop_service.build_out_url`. Сейчас совпадают.
- INFO-16. Спек §1.5 и докстринг `workers/enqueue.py:54` пишут `POST /admin/shop/sync`, реальный путь
  `/admin/shop/stores/{key}/sync`; фронт и бэк согласованы.
- INFO-17. `ShopProductScreen.tsx:7`: `Clipboard` из `react-native` (deprecated), нового нативного
  модуля нет, OTA-безопасно.
- INFO-18. Env-выключатель (`SHOP_DISABLED_CONNECTORS`) залипает в `shop_stores.enabled=false`; после
  снятия ключа магазин показан как «выключен в CRM» и требует ручного тумблера (= security L-4).
- INFO-19. Ручная кнопка «Снять фид» активна у CRM-выключенного магазина: 202, воркер только спрячет
  каталог и запишет нули.

## 4. Что закрыто из списка задания (по линиям)

- **A.** `/favorites` не тронут (`_item_read` вынесен, форма та же, 18 тестов `test_favorites.py`);
  `UserRead` только расширен (единственный конструктор `_user_read`); мобильный `profile.ts` на
  старом ответе без новых полей не падает (`qaShopFeedOff.test.ts`, 12 тестов); онбординг старый
  по `seen`; `cardBand()==='vignette'`, `barLayout(p,false)` даёт диск; Kids-шторка две `<Row>`
  (`qaShopFeedOffSource.test.ts`, 47 тестов).
- **B.** Коннекторы на фикстурах: Admitad исключает узел «Термобелье» и слово «носки», ветка
  «Мужчинам» отброшена (7 офферов); GdeSlon исключает «бюстгальтер»/«трусы»; словари
  `EXCLUDED_TITLE_TOKENS`/`EXCLUDED_NODE_TOKENS` содержат боди/корсет/купальник/плавки/бикини.
  `old_price` ни в `schemas/shop.py`, ни в `favorite.py`, ни в `admin_shop.py`, ни в `types.ts`
  админки, ни в ответах дев-бэка (`jq` по всем ключам). subid: `analytics.session_hash(bearer)`.
- **C.** `test_shop_sync.py`: первое снятие, повтор без изменений (только `last_seen_at`),
  пропажа ×2 → SOLD_OUT и возврат, исключённая → не создаётся/уходит в HIDDEN, unmapped → PENDING
  → решённый узел активирует на следующем снятии, неизвестный ключ словаря остаётся UNMAPPED,
  env-disable → HIDDEN без сети, CRM-disable → HIDDEN без сети, падение >50 % → warning +
  `ops_notify`, полоса 24 % (144/600), кромка сверху мягкая, идемпотентность медиа по `src`,
  битое фото остаётся строкой. Плюс на реальных коннекторах: `test_shop_qa_stitch.py`.
- **D.** Лента по позиции/ветке, квота ≤ 3 подряд (на 16 карточках, `test_feed_store_quota_and_cursor`),
  курсор без потерь/дублей, `bad_cursor` 422, фильтры, скрытые/сохранённые вне ленты, favorite
  идемпотентен (одно событие), unseen растёт/гаснет, `out` пишет `shop_out_clicks` с subid и
  выдаёт url с subid, `/favorites/all` по времени с `price_drop`, онбординг
  `required/existing/needs_city/facts` (вещи без REJECTED, баланс из журнала, сделки), complete
  идемпотентен (одно событие), hints 204/422, feed-position 422 при выключенном Shop; admin:
  список без строк товара, PATCH-каскады, sync 202/503, category-map manual/ignored/обратимость,
  403 не-модератору.
- **E.** См. дефекты №1 и №2; enum сети/размещения, `aclose`, `offers_total` из `SyncReport`,
  `StoreInfo.tariffs` (dataclass → лог), `pictures` словари → `pictures_meta` (`band_h` пишет
  воркер и читает схема), регистр статусов `ACTIVE|UNMAPPED|HIDDEN|SOLD_OUT` = TS-союз,
  `group_key`, `band_h`, `pictures_meta[].{url,band_url,blurhash,w,h,band_h}` совпадают
  (`qaShopContract.test.ts`, 25 тестов).
- **F.** См. §2 «Живые смоки». Дев-юзер 28 восстановлен побайтно; остались только 3 строки
  `admin_audit_log` (append-only) и analytics-события.
- **G.** См. §2 «Мобилка» и дефекты №4, №5, №10, №11.

## 5. Security-reviewer

Файл `docs/security-review-2026-09-21-shop.md` дождался. Вердикт: **security revise**, 0 CRITICAL,
1 HIGH (H-1: `shop_favorites`/`shop_swipes_left` вне `purge_deleted_user_signals`), 4 MEDIUM
(M-1 SSRF-обход в медиа-воркере, M-2 схема `out_url` на трёх слоях, M-3 anti-DoS на
`out/favorite/skip`, M-4 `shop_out_clicks` без 12-месячного потолка), 7 LOW. Коммит `d1af84a`
содержит правки под H-1, M-1…M-4 и блокер `attrs` (в дереве это видно: `retention.py`,
`shop_media.py::url_allowed_resolved`, `shop_sync_service.py::_is_web_url/_attrs_dict`,
`ratelimit.py::enforce_shop_action`, гард в `ShopProductScreen.tsx`); `test_retention.py` и
`test_shop_sync.py` с новыми тестами зелёные. **Повторного «security approve» в файле нет**, поэтому
по правилу проекта security-сторона считается открытой.

## 6. Вердикт

**BLOCK.** Спринт не закрывается.

Блокеры (в порядке важности):

1. **Security revise без повторного approve.** Правки H-1, M-1…M-4 в `d1af84a` нужно провести
   через `security-reviewer` повторно; L-1…L-7 в TECHDEBT/чеклист флипа (L-6: юр-тексты §1.7
   в диффе отсутствуют).
2. **Дефект №2** (узел = атомик в воркере против «узел = подсказка группы» у Zarina):
   безымянные карточки получают категорию соседа, MANUAL-решение по узлу переклеивает весь узел.
   Красный тест `test_titleless_product_in_multi_atomic_node_must_stay_unmapped` теперь в ветке.
3. **Дефект №3** (`group_key: null` на экране товара): нарушение контракта
   `ShopProductDetail(ShopProductCard)`, красный тест `test_product_detail_carries_group_key_like_the_feed_card`
   в ветке. Одна строка (`h.groups`/`Category.group_key` в `product()`).
4. **Дефект №4** (экран 17 «Избранное» не собран) и **№5** (обязательный текст §2.5): блокеры
   **включения** `SHOP_FEED`, не merge с выключенным флагом; но эпик по спеку без них не завершён.
5. **CI ветки красный** из-за п.2 и п.3 (мои QA-тесты закоммичены в d1af84a): либо чинить, либо
   `xfail(strict=True)` со ссылкой на дефект.
6. Дефект №6 (202 при идущем снятии) вместе с security L-3.

Что не блокирует, но должно быть в TECHDEBT: №7…№12, INFO 14…19.

После правок для повторного tester-прогона достаточно: `pytest tests/test_shop_qa_stitch.py
tests/test_shop_qa_api.py tests/test_shop_sync.py tests/test_shop_api.py tests/test_admin_shop.py
tests/test_favorites.py tests/test_retention.py` + `npx jest src` + `npx tsc --noEmit` + полный
pytest один раз (никакого второго pytest параллельно на `swap_test`).

## 7. Что не проверено и почему

- Симулятор/устройство с включённым флагом (стекло, бар 320 мс, пейджер онбординга, тултипы,
  плашка возврата): jest не рендерит компоненты, владелец смотрит сам (память проекта).
- Реальные сети Admitad/GdeSlon: кредов в тестовом окружении нет по условию; всё на фикстурах
  `tests/fixtures/shop/*.xml` через MockTransport.
- Медиа-воркер `shop_media` вживую (реальный CDN, S3/minio): только unit (`test_media_*`), в дев-сиде
  `pictures_meta` без `band_url`.
- Квота «≤ 3 подряд» на длинной ленте с 3+ магазинами и многими страницами: тест на 16 карточек
  двух магазинов, живой сид 2 магазина / 7 товаров.
- Очередь `category-map` вживую: в дев-базе 0 узлов (снятия не было).
- `/favorites/all` на мобилке: потребителя нет (дефект №4), контракт сверен только по бэк-схеме.
- Гейты `impeccable critique` и ux-скептик по живым экранам (08-ui-final §4 п.4), лендинг (фаза 6),
  юр-тексты §1.7: вне объёма tester'а.
- eslint мобилки по диффу (в задании только jest + tsc); `ruff format` дрейф 55 файлов существовал
  до ветки, CI его не гоняет.
- `POST …/sync` при недоступном Valkey (503) вживую: брокер не ронял.

## 8. Непокрытые сценарии (coverage gap, для TECHDEBT)

Бэк: повторный sync при удерживаемом локе; аудит `placement`; осиротевшая строка `shop_stores`
без коннектора в реестре (список/PATCH/sync → 404); `decide` при env-выключенном магазине;
`revive` карточки без `external_category_id`; `limit` clamp и `page=0` в очереди узлов;
идемпотентность повторного `decide` тем же атомиком; узел с несколькими группами (дефект №2);
`GET /users/me` с `created_at` ровно на границе 24 ч; `feed` с `sizes`-фильтром по SKU без
`size` (только `size_label`). Мобилка: экран 17; парсер `/favorites/all`; `client:shop_*`-события
(allowlist есть, отправителя в коде не искал); vitest в админке отсутствует полностью.

## 9. Файлы, созданные/изменённые tester'ом

- `backend/tests/test_shop_qa_stitch.py` (реальные коннекторы → воркер → API; нет кредов; узел =
  атомик; диагностика) и `backend/tests/test_shop_qa_api.py` (`group_key` на экране товара и в
  сетке магазина; поведение при откате флага). Оба **уже в d1af84a** (закоммичены не мной).
- `mobile/src/store/__tests__/qaShopFeedOff.test.ts`,
  `mobile/src/components/shop/__tests__/qaShopFeedOffSource.test.ts`,
  `mobile/src/types/__tests__/qaShopContract.test.ts`: в рабочем дереве, не закоммичены.
- `docs/qa-review-2026-09-21-shop.md` (этот файл).
- Продуктовый код не менялся; scratch-базы `swap_qa_mig`, `swap_qa_tmp` удалены; дев-бэк остановлен.
