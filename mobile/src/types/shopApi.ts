/**
 * SWAP Shop (D-0.36): TS-зеркало `backend/app/schemas/shop.py` + ручек избранного и позиции
 * ленты из `schemas/favorite.py` / `schemas/user.py`. Бэк — источник правды контракта, здесь
 * только копия. Инварианты те же, что в схемах:
 * - только финальная цена, `old_price` наружу не выходит (D-0.25);
 * - у товаров нет ни `price_points`, ни `state`: баллы и сделки их не касаются;
 * - деньги — целые рубли.
 *
 * Карточка товара, её фото, магазин и статус живут в `types/shop.ts` (единственное место типа
 * `ShopProductCard`); здесь они реэкспортированы, чтобы типы API ниже наследовали от того же.
 */

import type { ShopProductCard, ShopStoreBrief } from './shop';
import type { LookSlot } from './wardrobe';

export type { ShopPicture, ShopProductCard, ShopProductStatus, ShopStoreBrief } from './shop';

export type ShopPosition = 'main' | 'kids';

export interface ShopSku {
  id: number;
  size_label: string;
  /** Наша шкала (D-52); null = метка не распознана, показываем `size_label` как есть. */
  size: string | null;
  /** Остаток по фиду; null = сеть не отдаёт, считаем «в наличии». */
  stock: number | null;
  price: number | null;
}

export interface ShopProductAttrs {
  materials: string[];
  season: string | null;
  color: string | null;
  /** Все цвета склеенной карточки (D-0.38): у Ostin вариант цвета это отдельный оффер, и одна
   *  футболка в семи цветах — одна карточка. Один цвет или пусто — строки «Цвета» на экране нет. */
  colors: string[];
}

export interface ShopStoreDetailBrief extends ShopStoreBrief {
  legal_name: string | null;
  inn: string | null;
  site_url: string | null;
  conditions_text: string | null;
}

export interface ShopProductDetail extends Omit<ShopProductCard, 'store'> {
  skus: ShopSku[];
  vendor: string | null;
  attrs: ShopProductAttrs;
  /** Описание товара из фида. Есть только у магазинов, которые его отдают (Love Republic);
   *  у остальных null, и блока на экране нет. */
  description: string | null;
  /** Готовая строка «Реклама · <рекламодатель>» от магазина; иначе собираем сами (D-0.31). */
  ad_mark_text: string | null;
  erid: string | null;
  store: ShopStoreDetailBrief;
  /** Хост сайта магазина («finn-flare.ru») — подпись под кнопкой, куда уйдёт человек. */
  destination_host: string | null;
  /** Волна 2 (3.3): «✓ Твой размер M есть» — мерка известна и SKU в наличии; иначе null. */
  my_size: { label: string } | null;
  /** Волна 2: товар в её сохранённом (сердце на экране — с сервера, не из параметра). */
  saved: boolean;
}

export interface ShopStoreRead {
  id: number;
  name: string;
  legal_name: string | null;
  inn: string | null;
  site_url: string | null;
  /** Широкий логотип из сети (240×80 pt, поля срезаны, D-0.45) для шапки экрана магазина; null,
   *  пока не сделан → буква имени. Единственный логотип магазина в приложении. */
  logo_wide_url: string | null;
  conditions_text: string | null;
  ad_mark_text: string | null;
  cities: string[];
  products_count: number;
  items: ShopProductCard[];
  next_cursor: string | null;
}

export interface ShopFilterCategory {
  key: string;
  name: string;
  count: number;
  /** D-44: тип-группа атомика (BOTTOMS, FOOTWEAR…) — по ней шторка складывает строки групп.
   *  Русское имя группы берётся из `GET /categories`, второй копии словаря тут нет.
   *  null = группы нет (легаси-строка каталога) или отвечает бэк до этой правки. */
  group_key: string | null;
}

export interface ShopFilterSize {
  key: string;
  label: string;
  count: number;
}

export interface ShopFilterStore {
  id: number;
  name: string;
  count: number;
}

/** Семья цвета (`shop_color_map.FAMILIES`) и сколько товаров под неё в скоупе без оси цвета. */
export interface ShopFilterColor {
  key: string;
  count: number;
}

/** Значение оси деталей (`axis`: print / fit / silhouette / length; у принта ещё `PRINT` =
 *  «с принтом, любым») и сколько товаров в скоупе без этой оси. */
export interface ShopFilterDetail {
  axis: ShopDetailAxis;
  key: string;
  count: number;
}

/** «Сколько станет, если снять этот чип» (кадр «таких пока нет», 04-architecture.md §5). */
export interface ShopFilterWithout {
  chip: ShopRelaxChip | 'categories' | 'sizes' | 'stores' | 'q';
  count: number;
}

export type ShopDetailAxis = 'print' | 'fit' | 'silhouette' | 'length';
/** Чипы, которые сервер снимает стадиями (вариант Б): порядок `_RELAX_ORDER` бэка. */
export type ShopRelaxChip = ShopDetailAxis | 'colors' | 'price';

export interface ShopFilters {
  categories: ShopFilterCategory[];
  sizes: ShopFilterSize[];
  /** Пресеты «до N ₽»; «любая» = без ограничения. */
  price_presets: number[];
  stores: ShopFilterStore[];
  /** Есть ли смысл показывать тумблер: false — ни одного товара под ним. */
  only: { my_size: boolean };
  /** Сервер умеет поиск и новые оси. Бэк с поиском шлёт `true` всегда; `false` это бэк до
   *  поиска (поля нет): приложение прячет поле поиска, цвет и детали и работает чипами. */
  search: boolean;
  /** Поиск (02.10): только с `scoped=true` — «нашлось N», «без одного чипа», фасеты цвета и
   *  деталей по текущему выбору. Без скоупа `total` null и списки пусты. */
  total: number | null;
  colors: ShopFilterColor[];
  details: ShopFilterDetail[];
  without: ShopFilterWithout[];
}

/** Граница стадии поиска (вариант Б): точный скоуп кончился, следующая страница по `next_cursor`
 *  идёт без чипов `dropped`; `next_count` — сколько там товаров. */
export interface ShopFeedBoundary {
  dropped: ShopRelaxChip[];
  next_count: number;
}

export interface ShopFeedPage {
  items: ShopProductCard[];
  /** Непрозрачная строка; null = колода кончилась. */
  next_cursor: string | null;
  /** Поиск (02.10): сколько нашлось по точному скоупу (только первая страница с фильтром). */
  total: number | null;
  /** Стадия ослабления этой страницы (0 — точный скоуп). */
  stage: number;
  boundary: ShopFeedBoundary | null;
  /** Волна 2, «Похожие» (13ж): «Похожие на это платье»; null — слова для атомика нет. */
  title: string | null;
}

/** `GET /shop/search/parse?q=…`: как бэк понял запрос. `rest` — слова, которые разбор не
 *  разложил по осям (едут в ленту параметром `q`); `negated` — оси, снятые словом «без». */
export interface ShopSearchParsed {
  category_keys: string[];
  colors: string[];
  print: string[];
  fit: string[];
  silhouette: string[];
  length: string[];
  price_max: number | null;
  sizes: string[];
  rest: string[];
  negated: Record<string, string[]>;
  result_count: number;
}

export interface ShopOutResponse {
  url: string;
}

export interface ShopFavoriteResponse {
  /** Сколько сохранённых ещё не просмотрено во вкладке — счётчик на сердце (D-0.21). */
  unseen_count: number;
}

/**
 * D-0.47: ответ `POST`/`DELETE /shop/products/{id}/wardrobe` — СОСТОЯНИЕ, а не событие. Обе ручки
 * идемпотентны, повтор обязан вернуть ту же картинку, что первый вызов.
 *
 * `wardrobe_item_id` нужен, чтобы открыть вещь в шкафу сразу; карточки вещи здесь нет намеренно —
 * её форма живёт в контракте гардероба, и вторая копия разъехалась бы с первой.
 */
export interface ShopWardrobeResponse {
  in_wardrobe: boolean;
  wardrobe_item_id: number | null;
}

/**
 * Откуда человек пришёл на экран товара, когда нажал «В гардероб» (владелец 22.09: «откуда
 * нажали — лента / избранное / экран товара»). Едет телом `POST /shop/products/{id}/wardrobe`
 * (`ShopWardrobeIn.entry` на бэке, закрытый набор) и дальше в событие `wardrobe_item_added`.
 * Само добавление живёт только на экране товара, поэтому «откуда нажали» = откуда экран открыт.
 */
export type ShopWardrobeEntry = 'feed' | 'favorites' | 'store' | 'wardrobe';

/** Смахнутый товар на полке «Мимо» (05.10; бэк: `schemas/shop.ShopMissedRead`, `GET /shop/missed`). */
export interface ShopMissed {
  product: ShopProductCard;
  /** UTC ISO последнего свайпа влево: окно возврата считается от него, как у вещей. */
  swiped_left_at: string;
}
/** Откуда человек ушёл в магазин (05.10; бэк: `schemas/shop.SHOP_OUT_ENTRIES`): экран товара,
 * открытый одним из четырёх путей, либо кнопка под результатом примерки (`tryon`). Уезжает в
 * событие ухода, чтобы уход из примерки считался отдельно. */
export type ShopOutEntry =
  | ShopWardrobeEntry
  | 'tryon'
  // Волна 2 (5.1 п. 8): входы мостика в партнёрку 2.0 — лента, лента с опорой (13к), «Из
  // магазинов», «где взять» в образе, строка «не хватает» Шкафа, слот «Сегодня».
  | 'feed2'
  | 'feed2_query'
  | 'wardrobe_shop'
  | 'look_card'
  | 'wardrobe_missing'
  | 'today_slot'
  // Волна 3: результат мудборда, лента «В твоём направлении», «Не хватает …» в карте знака.
  | 'mood'
  | 'style_feed'
  // «В духе знака» — лента с карты знака.
  | 'sign_feed'
  | 'stars'
  // Волна 3, шаг 6: экран товара из пуша «Подешевело то, что подойдёт».
  | 'push_taste'
  // Волна 4: вещь магазина из образа Нити и строка «где взять» в ответе.
  | 'stylist';

/** Вещь карточки образа (05.10): своя из шкафа, сохранённая или товар Shop по вкусу. */
export interface ShopLookMember {
  slot: LookSlot;
  kind: 'own' | 'saved' | 'shop';
  wardrobe_item_id: number | null;
  product: ShopProductCard | null;
  photo_url: string | null;
  title: string;
  /** `photo_url` — пэкшот (вещь на белом, §12.1 tg-autopost): коллаж вписывает его целиком на
   *  белое, а не обрезает. Нет поля — обычное фото. */
  packshot?: boolean;
}

/** Карточка образа в колоде Shop (05.10, холст кадры 12–13). */
export interface ShopLookCard {
  members: ShopLookMember[];
  title: string;
  kicker: string;
  temp: number | null;
  signature: string;
}

/** Температуры трёх городов поста образа дня (D-175, спек tg-autopost §6.3). Целые градусы;
 *  `null` — погоды по городу не было. */
export interface PostLookTemps {
  msk: number | null;
  kzn: number | null;
  spb: number | null;
}

/** Вещь образа из канала: товар магазина или `null`, если его сняли с продажи (тогда вещь
 *  показывается без перехода и в шкаф не уходит). */
export interface PostLookMember {
  slot: LookSlot;
  product: ShopProductCard | null;
  /** Пэкшот вещи из поста (§12.1 tg-autopost) — для коллажа; `null` — пэкшота нет. */
  packshot_url: string | null;
}

/** Образ из поста в Telegram-канале (`GET /post-looks/{public_id}`, `GET /post-looks/latest`). */
export interface PostLook {
  public_id: string;
  title: string;
  /** День образа по Москве, `YYYY-MM-DD`. */
  for_date: string;
  temps: PostLookTemps;
  members: PostLookMember[];
  /** §14.4 tg-autopost: собранная сцена образа (пэкшоты на одном холсте, без шапки
   *  шаблона). Есть — экран показывает её одним кадром вместо коллажа; `null` — коллаж. */
  scene_url: string | null;
  /** Размер этого холста в пикселях — пропорция кадра на экране. `null` вместе со `scene_url`
   *  или от старого бэка: тогда 2:3, как у шаблона `look-scene`. */
  scene: { w: number; h: number } | null;
}

/** Откуда открыт образ из канала: ссылка, отложенный диплинк AppMetrica, запасной показ
 *  последнего поста новой пользовательнице (§6.2, п. 1–4). Уезжает в `client:post_look_open`. */
export type PostLookSource = 'link' | 'deferred' | 'latest';

export interface FavoritesUnseen {
  count: number;
}

/** Параметры колоды `GET /shop/feed` — то, что выбирает шторка фильтров (15). */
export interface ShopFeedQuery {
  position: ShopPosition;
  cursor?: string | null;
  limit?: number;
  categories?: string[];
  sizes?: string[];
  price_max?: number | null;
  stores?: number[];
  /** Поиск (02.10): семьи цвета, оси деталей и остаток слов запроса. */
  colors?: string[];
  print?: string[];
  fit?: string[];
  silhouette?: string[];
  length?: string[];
  q?: string | null;
  /** Волна 2, лента с опорой (13к): группы дополнения («Сумка к пальто»). */
  groups?: string[];
  /** Волна 2, «Похожие» (13ж): атомик этого товара, сам он в выдачу не идёт. */
  similar_to?: number | null;
  /** Волна 3, «В твоём направлении»: вес мудборда усилен, «не хочу» — фильтром. */
  style?: boolean;
  /** «В духе знака» (кнопка на карте знака): профиль знака вверх, «не подходит» — фильтром. */
  sign?: boolean;
}

/** Строка «почему» на карточке вертикальной ленты (волна 2, 6.2). */
export interface ShopCardReason {
  look_id: number;
  title: string;
  sub: string;
  /** Мини-кадры вещей образа (до трёх, холст 13а); `own` — своя вещь, с каймой. */
  thumbs: { url: string; own: boolean }[];
}

/** `FeedPositionRead` / `FeedPositionIn` бэка. */
export type ServerFeedPosition = 'main' | 'kids' | 'free';

/** Разовые подсказки (`POST /users/me/hints/{hint}/seen`). */
export type UserHint = 'shop_switcher' | 'free_disc';
