/**
 * Карточка товара SWAP Shop в колоде (D-0.20, спек §2.2, обход §7 кадр 24): чистые хелперы, которые
 * превращают `ShopProductCard` в то, что знают `CardChrome`/`SwipeCard`: пилюля цены графитом и
 * строка бренда; чипов у товара нет (размеры — на экране товара, владелец 22.09), чёрточки галереи по числу фото.
 *
 * ЕДИНСТВЕННОЕ место таких хелперов: колода, сетка магазина и экран товара берут кадры, blurhash'и
 * и ключ ресайкла отсюда, чтобы один товар был одним битмапом во всех трёх местах.
 */

import { rubLabel } from './format';
import type { ShopPicture, ShopProductCard } from '../types/shop';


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

/** Кадр для Шкафа: помеченный `wardrobe` (лучший пэкшот, D-0.46), иначе первый. Плитки «Из
 *  магазинов» и строка «не хватает» показывают вещь так же, как она ляжет в Шкаф. */
export function wardrobePictureIndex(product: Frames): number {
  const i = product.pictures_meta.findIndex((m) => m?.wardrobe === true);
  return i >= 0 && i < product.pictures.length ? i : 0;
}

/** Blurhash'и по индексу кадра (индексы `pictures`), для плейсхолдера и цвета стекла; `null` там,
 *  где воркер ещё не обработал фото или меты нет. */
export function productBlurhashes(product: Frames): (string | null)[] {
  return product.pictures.map((_, i) => product.pictures_meta[i]?.blurhash ?? null);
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
