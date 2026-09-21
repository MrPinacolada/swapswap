/**
 * Адаптер «товар → пропсы карточки» (D-0.20: одна карточка на все три ленты).
 *
 * `SwipeCard` пока принимает только `FeedItem`; параллельная линия карточки-стекла учит её
 * товарам (цена графитом, чип магазина, чип размеров). До слияния товар едет в карточку как
 * вещь, максимально близко к ней: название, фото = `pictures`, blurhash из `pictures_meta`,
 * без хозяйки, состояния, изъянов и района. Что карточка-стекло должна взять сверх этого,
 * собирает `shopCardProps` — это и есть контракт для слияния (см. `components/shop/ShopSwipeCard`).
 */
import type { FeedItem } from '../types/item';
import type { ShopProductCard } from '../types/shopApi';

/** Ключ ресайкла expo-image для товара: своё пространство имён, чтобы не пересечься с id вещи
 * (`photoRecyclingKey(item.id)` даёт просто число). */
export function productRecyclingKey(productId: number): string {
  return `shop-${productId}`;
}

/** Blurhash по индексу кадра из `pictures_meta`; `null` там, где воркер ещё не обработал фото. */
export function productBlurhashes(p: ShopProductCard): (string | null)[] {
  return p.pictures.map((_, i) => p.pictures_meta[i]?.blurhash ?? null);
}

/**
 * Товар в форме `FeedItem` для `SwipeCard`. Поля, которых у товара нет, честно пустые:
 * - `price_points`: цена в рублях. Пилюля баллов на карточке до слияния перекрывается графитовой
 *   ценой в `ShopSwipeCard`; после слияния поле не читается вовсе;
 * - `group_key: null` → примерки нет (правило `canTryOnGroup`), пока карточка-стекло не возьмёт
 *   «Try on» у товара по своей категории;
 * - `owner_*` пустые → нет чипа хозяйки и второго экрана про неё;
 * - `distance_bucket: 'own'` → нет чипа расстояния (магазин доставляет по РФ, район ни при чём).
 *
 * Id вещи и товара живут в разных таблицах, но `SwipeDeck`/`Img` ключуют по `id` только внутри
 * одной колоды, а колода Shop содержит только товары, поэтому коллизии нет.
 */
export function productToFeedItem(p: ShopProductCard): FeedItem {
  return {
    id: p.id,
    title: p.title,
    photos: p.pictures,
    photo_blurhashes: productBlurhashes(p),
    price_points: p.price,
    condition: null,
    size: null,
    defect_flags: [],
    condition_note: null,
    distance_bucket: 'own',
    category_name: '',
    group_key: null,
    tryon_photo_ok: null,
    owner_id: null,
    owner_name: null,
    owner_avatar_url: null,
    owner_is_seed: false,
    in_wardrobe: null,
  };
}

/** Пропсы товара для карточки-стекла: то, чего в `FeedItem` нет и что карточка рисует поверх
 * фото у товара вместо пилюли баллов и чипа хозяйки. */
export interface ShopCardProps {
  /** Рубли, финальная цена (D-0.25) — пилюля графитом вместо пилюли баллов. */
  price: number;
  /** Чип магазина вместо чипа хозяйки: логотип-буква или картинка + имя; тап ведёт в магазин. */
  storeId: number;
  storeName: string;
  storeLogoUrl: string | null;
  /** Чип размеров в наличии («S · M · L»); `null`, когда размеров у магазина нет (`has_sizes=false`)
   *  или всё распродано — чип тогда не рисуется. */
  sizesLabel: string | null;
  /** Чёрточки галереи по числу фото (§2.2): одно фото → без чёрточек. */
  photoCount: number;
  /** Пред-размытая полоса под инфо-блок для ТЕКУЩЕГО кадра (D-0.20); `null` → карточка рисует
   *  полосу сама. */
  bandUrls: (string | null)[];
}

/** Чип размеров: до четырёх меток через точку, дальше «+N». Пусто → `null`. */
export function sizesChipLabel(sizes: readonly string[], max = 4): string | null {
  const clean = sizes.map((s) => s.trim()).filter(Boolean);
  if (clean.length === 0) return null;
  const head = clean.slice(0, max).join(' · ');
  return clean.length > max ? `${head} +${clean.length - max}` : head;
}

export function shopCardProps(p: ShopProductCard): ShopCardProps {
  return {
    price: p.price,
    storeId: p.store.id,
    storeName: p.store.name,
    storeLogoUrl: p.store.logo_url,
    sizesLabel: p.has_sizes ? sizesChipLabel(p.sizes_in_stock) : null,
    photoCount: Math.max(p.photo_count, p.pictures.length),
    bandUrls: p.pictures.map((_, i) => p.pictures_meta[i]?.band_url ?? (i === 0 ? p.band_blur_url : null)),
  };
}
