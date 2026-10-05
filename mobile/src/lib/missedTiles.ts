import type { MissedItem } from '../types/missed';
import type { ShopMissed } from '../types/shopApi';

/**
 * Плитка полки «Мимо» в избранном. С 05.10 на полке вещи Даром и товары Shop вместе (владелец:
 * смахнутые товары туда не попадали). Полке всё равно, кто перед ней: ей нужны снимок, название,
 * время свайпа и ключ; кто возвращается и куда, решает экран по `kind`.
 */
export interface MissedTile {
  kind: 'item' | 'product';
  id: number;
  /** Ключ React и кэша картинки: id вещи и id товара живут в разных таблицах и могут совпасть. */
  key: string;
  title: string;
  photo: string | null;
  swiped_left_at: string;
}

export function itemTile(m: MissedItem): MissedTile {
  return {
    kind: 'item',
    id: m.id,
    key: `item-${m.id}`,
    title: m.title,
    photo: m.photos[0] ?? null,
    swiped_left_at: m.swiped_left_at,
  };
}

export function productTile(m: ShopMissed): MissedTile {
  return {
    kind: 'product',
    id: m.product.id,
    key: `product-${m.product.id}`,
    title: m.product.title,
    photo: m.product.pictures[0] ?? null,
    swiped_left_at: m.swiped_left_at,
  };
}

/** Сколько плиток на полке: столько же, сколько сервер отдаёт каждой половине
 * (`swipe_missed_max`). Без общего потолка склейка давала до 20 (tester 05.10). */
export const MISSED_SHELF_MAX = 10;

/** Вещи и товары одной полкой, свежие свайпы первыми; при равном времени порядок как пришёл. */
export function mergeMissed(items: MissedItem[], products: ShopMissed[]): MissedTile[] {
  const at = (t: MissedTile) => {
    const ms = Date.parse(t.swiped_left_at);
    return Number.isNaN(ms) ? 0 : ms;
  };
  return [...items.map(itemTile), ...products.map(productTile)]
    .map((t, i) => ({ t, i }))
    .sort((a, b) => at(b.t) - at(a.t) || a.i - b.i)
    .slice(0, MISSED_SHELF_MAX)
    .map(({ t }) => t);
}
