/**
 * SWAP Shop (D-0.20, спек `docs/research/shop-transition-2026-09-18/08-ui-final.md` §1.5).
 * Зеркало Pydantic-схем `backend/app/schemas/shop.py` (`ShopProductCard`, `ShopPictureRead`,
 * `ShopStoreBrief`) — руками, без shared-пакета: бэк источник правды. ЕДИНСТВЕННОЕ место типа
 * карточки товара: `types/shopApi.ts` реэкспортирует его для остальных типов API (детальный
 * товар, страница ленты, магазин), которые от него наследуют.
 */

/** Одно фото товара — элемент `pictures_meta[]` (`ShopPictureRead` бэка; воркер `shop_media`).
 *
 * `url` — что показывать: наше превью из S3 после воркера, до него оригинал с CDN магазина (бэк
 * выбирает сам; по контракту `pictures[i] === pictures_meta[i].url`). `band_url` — пред-размытая
 * нижняя полоса (D-0.20), `null` пока воркер до картинки не дошёл: тогда полоса по blurhash'у.
 * `w`/`h` — размеры ПРЕВЬЮ в px: по ним `GlassBand` выравнивает серверную полосу с фото
 * (`glassBandGeometry`). `band_h` — высота полосы в px превью от бэка; без него доля
 * `GLASS_SERVER_BAND_FRACTION` (144/600, как `BAND_HEIGHT_PT/CARD_HEIGHT_PT` в `shop_media`). */
export interface ShopPicture {
  url: string;
  band_url: string | null;
  blurhash: string | null;
  w: number | null;
  h: number | null;
  band_h?: number | null;
}

/** Магазин на чипе карточки: имя и квадратный логотип 20 pt (без него — буква имени). */
export interface ShopStoreBrief {
  id: number;
  name: string;
  logo_url: string | null;
}

/** `models/enums.ShopProductStatus` — PG-enum, ВЕРХНИЙ регистр как на бэке. В ленте только
 *  `ACTIVE`; `SOLD_OUT` — штамп «РАСПРОДАНО» в сохранённых (спек §2.3). */
export type ShopProductStatus = 'ACTIVE' | 'UNMAPPED' | 'HIDDEN' | 'SOLD_OUT';

/** Карточка товара в ленте SWAP Shop / Kids, сетке магазина и избранном (одна на все места).
 *  Только финальная цена (D-0.25): `old_price` в контракте карточки нет намеренно, зачёркнутой
 *  цене на экране взяться неоткуда. Баллов, холдов и сделок у товара нет: ни `price_points`, ни
 *  `state`. */
export interface ShopProductCard {
  id: number;
  title: string;
  /** Рубли целиком, финальная цена. */
  price: number;
  /** Адреса кадров по порядку из фида — то, что показывать (`pictures_meta[i].url`). */
  pictures: string[];
  /** Те же кадры с полосой, blurhash'ем и размерами превью (стык воркер ↔ карточка-стекло).
   *  Индексы совпадают с `pictures`: терпимый разбор (`lib/shopApi`) добивает пустыми мета. */
  pictures_meta: ShopPicture[];
  /** Полоса ПЕРВОГО кадра, обратная совместимость (= `pictures_meta[0].band_url`). Карточка её
   *  не читает: серверная полоса без `w`/`h` из меты всё равно не выравнивается с фото. */
  band_blur_url: string | null;
  store: ShopStoreBrief;
  /** Магазин отдаёт размеры (Finn Flare — да, Zarina — нет). Без них чипа размеров нет вовсе;
   *  на экране товара «Размеры на сайте магазина». */
  has_sizes: boolean;
  /** Ярлыки размеров в наличии, в порядке магазина: «S · M · L» на чипе. Пусто при
   *  `has_sizes = false` или если всё распродано. */
  sizes_in_stock: string[];
  /** Число кадров (бэк: `len(pictures)`) — чёрточки галереи по нему. */
  photo_count: number;
  status: ShopProductStatus;
  /** Тип-группа атомика (`D-44`, как `FeedItem.group_key`): по ней карточка гейтит «Try on»
   *  (D-46, `canTryOnGroup`). `null`, пока узел фида не смаплен. */
  group_key: string | null;
}
