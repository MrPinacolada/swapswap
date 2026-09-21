/**
 * Карточка товара SWAP Shop в колоде (D-0.20, спек §2.2, обход §7 кадр 24): чистые хелперы для
 * `CardChrome`/`SwipeCard`, которые превращают `ShopProductCard` в то же, что карточка знает о вещи.
 * Товар от вещи отличают пилюля (цена графитом / баллы розой) и чип (магазин / хозяйка); у товара
 * ещё чип размеров в наличии и чёрточки галереи по числу фото.
 */

import { rubLabel } from './format';
import type { ShopPicture, ShopProductCard } from '../types/shop';

/** Квадратный логотип магазина в чипе (радиус 6, буква имени без логотипа). */
export const STORE_CHIP_LOGO = 20;
export const STORE_CHIP_LOGO_RADIUS = 6;

/** Разделитель размеров на чипе: «S · M · L». Средняя точка, не длинное тире (спек §0). */
export const SIZES_SEPARATOR = ' · ';

/** Адрес кадра для показа: наше превью, а пока воркер до него не дошёл — оригинал CDN магазина
 *  (`src`). Пустой список → пустая карточка без фото, как у вещи без `photos`. */
export function productPhotoUris(pictures: readonly ShopPicture[]): string[] {
  return pictures.map((p) => p.preview_url ?? p.src);
}

/** Blurhash'и по индексу кадра, для плейсхолдера и цвета стекла. */
export function productBlurhashes(pictures: readonly ShopPicture[]): (string | null)[] {
  return pictures.map((p) => p.blurhash ?? null);
}

/** Чип размеров в наличии: `has_sizes` и непустой список → «S · M · L», иначе чипа нет (у
 *  Zarina размеров в фиде нет вовсе, спек §1.3). Пустые ярлыки выпадают. */
export function sizesChipLabel(product: Pick<ShopProductCard, 'has_sizes' | 'sizes_in_stock'>): string | null {
  if (!product.has_sizes) return null;
  const sizes = product.sizes_in_stock.map((s) => s.trim()).filter((s) => s.length > 0);
  return sizes.length > 0 ? sizes.join(SIZES_SEPARATOR) : null;
}

/** Буква на месте логотипа магазина: первая буква имени заглавной; без имени «?». */
export function storeInitial(name: string | null | undefined): string {
  const trimmed = (name ?? '').trim();
  return trimmed ? trimmed.slice(0, 1).toUpperCase() : '?';
}

/** Текст пилюли цены: только финальная цена (D-0.25). */
export function priceLabel(product: Pick<ShopProductCard, 'price'>): string {
  return rubLabel(product.price);
}

/** Сколько чёрточек галереи: по кадрам, которые можно пролистать. Один кадр → чёрточек нет
 *  (`PhotoDashes` сам не рисует одну). */
export function productPhotoCount(product: Pick<ShopProductCard, 'pictures'>): number {
  return product.pictures.length;
}
