import type { Item } from '../types/item';

/** D-150: минимум — 1 балл (владелец 2026-09-24: «ноль нельзя»); зеркало `pricing.MIN_PRICE_POINTS`. */
export const MIN_PRICE = 1;

/** Потолок снижения — цена по шкале D-02 (`system_price_points`); у вещей до D-150 и при старом
 *  бэке — текущая цена. */
export function priceCeiling(item: Item): number {
  return item.system_price_points ?? item.price_points ?? MIN_PRICE;
}

/** Целое в [1, потолок] или null (пусто, мусор, вне границ). */
export function parsePrice(raw: string, ceiling: number): number | null {
  if (!/^\d{1,6}$/.test(raw.trim())) return null;
  const n = Number(raw.trim());
  return n >= MIN_PRICE && n <= ceiling ? n : null;
}
