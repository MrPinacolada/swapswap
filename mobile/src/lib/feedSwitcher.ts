/**
 * «Своп в шапке» (D-169): имена трёх лент в строке заголовка ленты. Здесь чистая часть — порядок
 * имён, ступени кегля, проверка «влезает ли», точка для разовой подсказки. Без RN, чтобы запереть
 * тестом. Компонент: `components/feed/FeedSwitcher`.
 *
 * Как устроено (гейты ux + impeccable 2026-09-30, `docs/research/feed-switcher-2026-09-30`):
 * - активная лента стоит сразу за «SWAP» в своём материале и сама является заголовком;
 * - две другие следом, только вторым словом, тихо (`muted`, 14 pt), между ними точка;
 * - тап по неактивному имени меняет его местами с активным, третье стоит на месте. Это даёт
 *   опору для глаза, которой не было у кольца «Конвейера» (14.09);
 * - не влезло — запасная шапка: прежний заголовок с кареткой и шторкой, без обрезов.
 */
import type { FeedPosition } from './shopFeed';
import { FEED_POSITIONS } from './shopFeed';

/** Порядок имён в строке: `[активное, неактивное, неактивное]`. */
export type SwitcherOrder = readonly [FeedPosition, FeedPosition, FeedPosition];

const OTHERS: Record<FeedPosition, readonly [FeedPosition, FeedPosition]> = {
  main: ['kids', 'free'],
  kids: ['main', 'free'],
  free: ['main', 'kids'],
};

/** Две другие ленты в порядке шторки (Shop, Kids, Даром). */
export function otherPositions(active: FeedPosition): readonly [FeedPosition, FeedPosition] {
  return OTHERS[active];
}

/** Второе слово имени ленты: то, что видно у неактивного имени. */
export const SWITCHER_WORD: Record<FeedPosition, string> = {
  main: 'Shop',
  kids: 'Kids',
  free: 'Даром',
};

/** Порядок по умолчанию: активное первым, остальные в порядке шторки (Shop, Kids, Даром). */
export function initialOrder(active: FeedPosition): SwitcherOrder {
  const [a, b] = otherPositions(active);
  return [active, a, b];
}

/** Своп: выбранное имя встаёт на место активного, активное — на освободившееся, третье стоит. */
export function swapOrder(order: SwitcherOrder, next: FeedPosition): SwitcherOrder {
  const i = order.indexOf(next);
  if (i <= 0) return order;
  return i === 1 ? [next, order[0], order[2]] : [next, order[1], order[0]];
}

/** Порядок под активную позицию. Позиция могла смениться не тапом по имени (шторка, «Открыть
 * SWAP Даром» в конце колоды, синхронизация с сервером), и тогда это тот же своп. */
export function orderFor(prev: SwitcherOrder | null, active: FeedPosition): SwitcherOrder {
  if (prev == null) return initialOrder(active);
  return prev[0] === active ? prev : swapOrder(prev, active);
}

/** Кегли неактивных имён, pt (Unbounded 800, как заголовок). */
export type SwitcherStepSize = 14 | 13;

export interface SwitcherStep {
  size: SwitcherStepSize;
  /** Зазор от активного имени до первого неактивного. */
  gap: number;
  /** Промежуток между неактивными именами, точка стоит в его середине. */
  dotGap: number;
}

/** 14 pt на обычных экранах; 13 pt, когда тесно; дальше запасная шапка. */
export const SWITCHER_STEPS: readonly SwitcherStep[] = [
  { size: 14, gap: 14, dotGap: 10 },
  { size: 13, gap: 10, dotGap: 8 },
];

/** Зазор между «SWAP» и вторым словом: как `tag.marginLeft` в `LayerWordmark` на 21 pt. */
export const SWITCHER_WORD_GAP = 6;
/** Точка между неактивными именами. */
export const SWITCHER_DOT = 3;

/** Замеренные ширины. Меряются на устройстве, поэтому уже включают системный масштаб шрифта. */
export interface SwitcherWidths {
  swap: number;
  /** Второе слово в материале активной ленты: ярлык Shop, буквы Kids, «Даром». */
  active: Record<FeedPosition, number>;
  /** Неактивное имя по кеглю ступени: `inactive[14].free`. */
  inactive: Record<SwitcherStepSize, Record<FeedPosition, number>>;
}

/** Ширина строки при активной `active` на ступени `step`. Порядок неактивных на неё не влияет. */
export function rowWidth(w: SwitcherWidths, active: FeedPosition, step: SwitcherStep): number {
  const [a, b] = otherPositions(active);
  const inactive = w.inactive[step.size];
  return (
    w.swap + SWITCHER_WORD_GAP + w.active[active] + step.gap + inactive[a] + step.dotGap + inactive[b]
  );
}

/**
 * Ступень, на которой строка влезает при ЛЮБОЙ активной ленте, или `null` — запасная шапка.
 * Решение по худшему случаю (обычно активный Даром), а не по текущей ленте: иначе на пограничной
 * ширине шапка меняла бы вид при каждом переключении.
 */
export function pickStep(w: SwitcherWidths, available: number): SwitcherStep | null {
  for (const step of SWITCHER_STEPS) {
    const worst = Math.max(...FEED_POSITIONS.map((p) => rowWidth(w, p, step)));
    if (worst <= available) return step;
  }
  return null;
}

/** Центр первого неактивного имени от левого края строки: сюда смотрит носик подсказки. */
export function firstInactiveCenter(
  w: SwitcherWidths,
  order: SwitcherOrder,
  step: SwitcherStep,
): number {
  return (
    w.swap +
    SWITCHER_WORD_GAP +
    w.active[order[0]] +
    step.gap +
    w.inactive[step.size][order[1]] / 2
  );
}

/** Центр активного имени целиком («SWAP» + второе слово): носик подсказки в запасной шапке. */
export function activeNameCenter(w: SwitcherWidths, active: FeedPosition): number {
  return (w.swap + SWITCHER_WORD_GAP + w.active[active]) / 2;
}
