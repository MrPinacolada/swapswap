/**
 * События лент аналитики v2, волна 1 (`docs/research/analytics-v2-2026-10-12`, §4 п.8): конец
 * колоды `client:deck_end {feed}` и имена лент. Чистая часть — защёлка «один раз на опустошение»;
 * шлют экраны. Без RN, заперто `lib/__tests__/feedEvents.test.ts`.
 */
/** Имя ленты в событиях: `shop` — лента магазинов, `kids` — детская. */
export type FeedName = 'shop' | 'kids';

/**
 * Защёлка `client:deck_end`: ровно один раз на опустошение колоды.
 *
 * - `atEnd` — человек видит экран конца ленты, и конец подтверждён сервером. Пустая дека в
 *   ожидании страницы и упавшая догрузка — не конец (UX-гейт волны C, `lib/deckTail`): смешать их
 *   в одном ряду значит считать «каталог кончился» там, где просто медленная сеть;
 * - `hasCard` — в колоде снова есть карточка: защёлка взводится для следующего опустошения.
 *
 * Конец, сменившийся скелетоном и снова концом (фоновый переопрос, «Повторить»), — то же
 * опустошение: заново защёлку взводит только карточка.
 */
export function deckEndEdge(
  sent: boolean,
  s: { hasCard: boolean; atEnd: boolean },
): { send: boolean; sent: boolean } {
  if (s.hasCard) return { send: false, sent: false };
  if (!s.atEnd || sent) return { send: false, sent };
  return { send: true, sent: true };
}
