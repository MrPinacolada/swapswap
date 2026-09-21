/**
 * SWAP Shop (D-0.20, спек `docs/research/shop-transition-2026-09-18/08-ui-final.md` §1.5).
 * Зеркало Pydantic-схем `/shop/feed` и `/shop/products/{id}` — руками, без shared-пакета: бэк
 * источник правды, здесь только то, что нужно карточке ленты и избранному.
 */

/** Одно фото товара (`shop_products.pictures[]`, обработано воркером `shop_media`).
 *
 * `url` — что показывать: наше превью из S3 после воркера `shop_media`, до него оригинал с CDN
 * магазина (бэк выбирает сам, `pictures_meta` в API). `band_url` — пред-размытая нижняя полоса
 * (D-0.20), `null` пока воркер до картинки не дошёл: тогда полоса по blurhash'у. `w`/`h` — размеры
 * ПРЕВЬЮ в px: по ним `GlassBand` выравнивает серверную полосу с фото (`glassBandGeometry`).
 * `band_h` — высота полосы в px превью от бэка; без него доля `GLASS_SERVER_BAND_FRACTION`
 * (144/600, как `BAND_HEIGHT_PT/CARD_HEIGHT_PT` в `shop_media`). */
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

/** `models/enums.ShopProductStatus`. В ленте только `ACTIVE`; `SOLD_OUT` — штамп «РАСПРОДАНО»
 *  в сохранённых (спек §2.3). */
export type ShopProductStatus = 'ACTIVE' | 'UNMAPPED' | 'HIDDEN' | 'SOLD_OUT';

/** Карточка товара в ленте SWAP Shop / Kids. Только финальная цена (D-0.25): `old_price` в
 *  контракте карточки нет намеренно, зачёркнутой цене на экране взяться неоткуда. */
export interface ShopProductCard {
  id: number;
  title: string;
  /** Рубли целиком, финальная цена. */
  price: number;
  pictures: ShopPicture[];
  store: ShopStoreBrief;
  /** Магазин отдаёт размеры (Finn Flare — да, Zarina — нет). Без них чипа размеров нет вовсе. */
  has_sizes: boolean;
  /** Ярлыки размеров в наличии, в порядке магазина: «S · M · L» на чипе. */
  sizes_in_stock: string[];
  photo_count: number;
  status: ShopProductStatus;
  /** Тип-группа атомика (`D-44`, как `FeedItem.group_key`): по ней карточка гейтит «Try on»
   *  (D-46, `canTryOnGroup`). Не в списке полей спека §1.5, добавлено для карточки. */
  group_key: string | null;
}
