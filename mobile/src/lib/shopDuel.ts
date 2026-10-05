/**
 * Когда в колоде Shop встаёт карточка-дуэль (владелец 04–05.10, холст «Shop: дуэль», правила
 * дуэли). Пару подбирает сервер (`GET /shop/duel`); здесь только счёт сессии.
 *
 * - первая дуэль — после 5-го сердечка сессии, вторая — после 10-го, больше двух не бывает;
 *   нет пары на 5-м — пробуем на следующих сердечках, слот не сгорает;
 * - два пропуска дуэли подряд — в этой сессии дуэлей больше нет; выбор или «Обе нравятся»
 *   счёт пропусков обнуляют;
 * - между вставками в колоде (просьба, дуэль) не меньше 5 карточек товаров.
 */

export const DUEL_HEARTS = [5, 10] as const;
export const DUEL_MAX_SKIPS = 2;
/** Сколько товаров минимум между двумя вставками колоды. */
export const INSERT_GAP = 5;
/** Сколько свежих сердечек сессии уходит на сервер. */
export const DUEL_FRESH_MAX = 10;

export interface DuelSession {
  shown: number;
  skipsInRow: number;
}

export function wantsDuel(s: DuelSession, hearts: number): boolean {
  if (s.skipsInRow >= DUEL_MAX_SKIPS) return false;
  if (s.shown >= DUEL_HEARTS.length) return false;
  const at = DUEL_HEARTS[s.shown];
  return at != null && hearts >= at;
}

/** Место дуэли в колоде: за той карточкой, что уже выглядывает из стопки (`swipedAt + 3`), и не
 * ближе `INSERT_GAP` к прошлой вставке. */
export function duelIndex(swipedAt: number, lastInsertIndex: number | null): number {
  const after = swipedAt + 3;
  return lastInsertIndex == null ? after : Math.max(after, lastInsertIndex + INSERT_GAP);
}
