/**
 * Карточка товара SWAP Shop в колоде (D-0.20, спек §2.2, обход §7 кадр 24): чистые хелперы, которые
 * превращают `ShopProductCard` в то же, что `CardChrome`/`SwipeCard` знают о вещи. Товар от вещи
 * отличают пилюля (цена графитом / баллы розой) и чип (магазин / хозяйка); у товара ещё чип размеров
 * в наличии и чёрточки галереи по числу фото.
 *
 * ЕДИНСТВЕННОЕ место таких хелперов: колода, сетка магазина и экран товара берут кадры, blurhash'и
 * и ключ ресайкла отсюда, чтобы один товар был одним битмапом во всех трёх местах.
 */

import { rubLabel } from './format';
import { photoRecyclingKey } from './photoPager';
import type { ShopPicture, ShopProductCard } from '../types/shop';

/** Квадратный логотип магазина в чипе (радиус 6, буква имени без логотипа). */
export const STORE_CHIP_LOGO = 20;
export const STORE_CHIP_LOGO_RADIUS = 6;

/** Разделитель размеров на чипе: «S · M · L». Средняя точка, не длинное тире (спек §0). */
export const SIZES_SEPARATOR = ' · ';

/** Сколько первых кадров карточки бэк готовит при снятии фида (зеркало
 *  `workers/shop.FEED_PREFETCH_FRAMES`, владелец 21.09). Карточке, где кадров не больше этого,
 *  досылать сигнал «готовь остальные» незачем: готовить нечего. */
export const SHOP_PREFETCH_FRAMES = 3;

type Frames = Pick<ShopProductCard, 'pictures' | 'pictures_meta'>;

/** Адреса кадров для показа: наше превью, а пока воркер до него не дошёл — оригинал CDN магазина
 *  (бэк выбирает сам, `pictures[i] === pictures_meta[i].url`). Пустой список → пустая карточка без
 *  фото, как у вещи без `photos`. */
export function productPhotoUris(product: Pick<ShopProductCard, 'pictures'>): string[] {
  return product.pictures;
}

/** Мета кадра по индексу (серверная полоса, размеры превью) для `GlassBand`; `null`, если бэк меты
 *  не прислал. Та же ссылка при том же индексе: мемо плана стекла в `CardChrome` зависит от неё. */
export function productPicture(product: Frames, index: number): ShopPicture | null {
  return product.pictures_meta[index] ?? null;
}

/** Blurhash'и по индексу кадра (индексы `pictures`), для плейсхолдера и цвета стекла; `null` там,
 *  где воркер ещё не обработал фото или меты нет. */
export function productBlurhashes(product: Frames): (string | null)[] {
  return product.pictures.map((_, i) => product.pictures_meta[i]?.blurhash ?? null);
}

/** Ключ ресайкла expo-image для товара: тот же, что у карточки (`photoRecyclingKey(id, 'shop')`),
 *  в своём пространстве имён, чтобы не пересечься с вещью того же номера. Без номера кадра (B-82). */
export function productRecyclingKey(productId: number): string {
  return photoRecyclingKey(productId, 'shop');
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

/** Сколько чёрточек галереи: `photo_count` бэка (там это `len(pictures)`); если поля нет или оно
 *  нулевое — по кадрам. Один кадр → чёрточек нет (`PhotoDashes` сам не рисует одну). */
export function productPhotoCount(product: Pick<ShopProductCard, 'pictures' | 'photo_count'>): number {
  return product.photo_count > 0 ? product.photo_count : product.pictures.length;
}
