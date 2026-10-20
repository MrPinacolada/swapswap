/**
 * Где в ленте Shop встаёт вставка («Собрали образ», просьба о пушах). Вынесено из модуля «Дуэли»
 * (снята 15.10, волна 2): правило расстановки общее для всех вставок.
 */

/** Сколько товаров минимум между двумя вставками ленты. */
export const INSERT_GAP = 5;

/** Место вставки: за той карточкой, что уже выглядывает (`swipedAt + 3`), и не ближе `INSERT_GAP`
 *  к прошлой вставке. */
export function insertIndex(swipedAt: number, lastInsertIndex: number | null): number {
  const after = swipedAt + 3;
  return lastInsertIndex == null ? after : Math.max(after, lastInsertIndex + INSERT_GAP);
}
