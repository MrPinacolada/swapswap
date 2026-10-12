/**
 * События лент аналитики v2, волна 1 (`docs/research/analytics-v2-2026-10-12`, §4 п.8): смена
 * ленты `client:feed_switch {from, to, via}` и конец колоды `client:deck_end {feed}`. Здесь чистая
 * часть — имена лент, форма событий и защёлка «один раз на опустошение»; шлют экраны. Без RN,
 * заперто `lib/__tests__/feedEvents.test.ts`.
 *
 * Зачем отдельные события, когда есть старые. `kids_layer_open` — это открытие ШТОРКИ выбора
 * ленты, а не переключение: открыла и закрыла — тоже он. `kids_mode_toggled` смешивает смену
 * позиции с чипом «Детское» в Даром и не видит переходов Shop ↔ Даром вовсе. `deck_exhausted`
 * был только у Даром. Старые события остаются как есть: на них стоят прежние ряды отчётов.
 */
import type { FeedPosition } from './shopFeed';

/** Имя ленты в событиях: позиция `main` — это SWAP Shop. Одно слово на ленту во всех отчётах. */
export type FeedName = 'shop' | 'kids' | 'free';

const FEED_NAME: Record<FeedPosition, FeedName> = {
  main: 'shop',
  kids: 'kids',
  free: 'free',
};

export function feedName(position: FeedPosition): FeedName {
  return FEED_NAME[position];
}

/**
 * Откуда пришла смена ленты:
 * - `header` — тап по имени ленты в шапке («своп в шапке», `FeedSwitcher`);
 * - `sheet` — выбор в шторке лент (`KidsLayerSheet`);
 * - `chip` — чип «SWAP Kids · детское» в шторке фильтров Даром, когда он меняет позицию (без
 *   живого Shop; с Shop это фильтр Даром, позиция не меняется и события нет);
 * - `cta` — кнопка пустого экрана: «Открыть SWAP Даром» в конце колоды Shop и при пустом каталоге,
 *   «Выйти из SWAP Kids» в пустой детской ленте Даром.
 */
export type FeedSwitchVia = 'header' | 'sheet' | 'chip' | 'cta';

export type FeedSwitchProps = { from: FeedName; to: FeedName; via: FeedSwitchVia };

/** Свойства `client:feed_switch` или `null`, если позиция не сменилась: событие только на
 * реальную смену. `from`/`to` — позиции ДО и ПОСЛЕ сеттера стора: он сворачивает чужие значения
 * (`normalizeFeedPosition`), и сравнивать надо то, что в итоге встало. */
export function feedSwitchProps(
  from: FeedPosition,
  to: FeedPosition,
  via: FeedSwitchVia,
): FeedSwitchProps | null {
  if (from === to) return null;
  return { from: feedName(from), to: feedName(to), via };
}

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
