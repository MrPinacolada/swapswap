/**
 * SWAP Shop (D-0.36): TS-зеркало `backend/app/schemas/shop.py` + ручек избранного и позиции
 * ленты из `schemas/favorite.py` / `schemas/user.py`. Бэк — источник правды контракта, здесь
 * только копия. Инварианты те же, что в схемах:
 * - только финальная цена, `old_price` наружу не выходит (D-0.25);
 * - у товаров нет ни `price_points`, ни `state`: баллы и сделки их не касаются;
 * - деньги — целые рубли.
 *
 * `ShopProductCard` живёт здесь ВРЕМЕННО: параллельная линия карточки-стекла заводит его в
 * `types/shop.ts`; при слиянии оставить один и переимпортировать.
 */

export type ShopPosition = 'main' | 'kids';

/** `ShopProductStatus` бэка: в ленте только `active`; `sold_out` рисует штамп в сохранённых. */
export type ShopProductStatus = 'active' | 'sold_out' | 'unmapped' | 'hidden';

export interface ShopStoreBrief {
  id: number;
  name: string;
  logo_url: string | null;
}

/** Одно фото товара: `url` показать, `band_url` под инфо-полосу, `blurhash` до загрузки. До
 * обработки воркером есть только `url`. */
export interface ShopPictureMeta {
  url: string;
  band_url: string | null;
  blurhash: string | null;
  w: number | null;
  h: number | null;
}

export interface ShopProductCard {
  id: number;
  title: string;
  /** Рубли, финальная цена. */
  price: number;
  pictures: string[];
  pictures_meta: ShopPictureMeta[];
  band_blur_url: string | null;
  store: ShopStoreBrief;
  /** false у магазинов без размеров в фиде → «Размеры на сайте магазина». */
  has_sizes: boolean;
  sizes_in_stock: string[];
  photo_count: number;
  status: ShopProductStatus;
}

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
  /** Готовая строка «Реклама · <рекламодатель>» от магазина; иначе собираем сами (D-0.31). */
  ad_mark_text: string | null;
  erid: string | null;
  store: ShopStoreDetailBrief;
  /** Хост сайта магазина («finn-flare.ru») — подпись под кнопкой, куда уйдёт человек. */
  destination_host: string | null;
}

export interface ShopStoreRead {
  id: number;
  name: string;
  legal_name: string | null;
  inn: string | null;
  site_url: string | null;
  logo_url: string | null;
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

export interface ShopFilters {
  categories: ShopFilterCategory[];
  sizes: ShopFilterSize[];
  /** Пресеты «до N ₽»; «любая» = без ограничения. */
  price_presets: number[];
  stores: ShopFilterStore[];
  /** Есть ли смысл показывать тумблер: false — ни одного товара под ним. */
  only: { discount: boolean; my_size: boolean };
}

export interface ShopFeedPage {
  items: ShopProductCard[];
  /** Непрозрачная строка; null = колода кончилась. */
  next_cursor: string | null;
}

export interface ShopOutResponse {
  url: string;
}

export interface ShopFavoriteResponse {
  /** Сколько сохранённых ещё не просмотрено во вкладке — счётчик на сердце (D-0.21). */
  unseen_count: number;
}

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
  discount?: boolean;
}

/** `FeedPositionRead` / `FeedPositionIn` бэка. */
export type ServerFeedPosition = 'main' | 'kids' | 'free';

/** Разовые подсказки (`POST /users/me/hints/{hint}/seen`). */
export type UserHint = 'shop_switcher' | 'free_disc';
