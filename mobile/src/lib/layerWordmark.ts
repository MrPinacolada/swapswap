/**
 * Имена трёх лент (D-0.27, критика `docs/research/shop-transition-2026-09-18/13-feed-names-critique.md`):
 * слова, подписи и метрики вордмарка, чистые от RN, чтобы их можно было запереть тестом.
 * Сам компонент: `components/feed/LayerWordmark`.
 *
 * Правило системы: «SWAP» всегда `ink` на бумаге, второе слово берёт цвет из материала ленты.
 * У Kids меняется сама бумага (паттерн), поэтому там окрашены все буквы (`KidsWordmark`).
 * Даром: «Даром» в `accentDeep` (роза «беру», баллы). Shop: «Shop» графитовым ярлыком, цвет
 * взят у материалов ленты (цена, «В магазин»); зелёный остаётся диску «Отдать».
 */
import type { FeedPosition } from './shopFeed';

/** Кегли вордмарка, где он живёт: заголовок ленты, строка шторки, приложение к чужому заголовку
 * («Отдать вещь», «Мои вещи»), секции (Swaps / FavoritesClassic, `layerAcc` в FavoritesTray). */
export const LAYER_SIZE = { feed: 21, sheet: 19, accessory: 16, section: 14 } as const;

/** Что читает экранный диктор: одно имя целиком, а не буквы-спаны и не «SWAP, ярлык Shop». */
export const LAYER_LABEL: Record<FeedPosition, string> = {
  main: 'SWAP Shop',
  kids: 'SWAP Kids',
  free: 'SWAP Даром',
};

export function layerWordmarkLabel(position: FeedPosition): string {
  return LAYER_LABEL[position];
}

/** Подписи строк шторки выбора ленты (спек §2.1, макет `08-nav-variants.html`, «Переключатель»). */
export const LAYER_CAPTION: Record<FeedPosition, string> = {
  main: 'Одежда из магазинов, покупка у магазина',
  kids: 'Детское от магазинов',
  free: 'Вещи от людей, бесплатно за баллы',
};

/** Порядок строк в шторке: Shop, Kids, Даром. */
export const LAYER_SHEET_ORDER: readonly FeedPosition[] = ['main', 'kids', 'free'];

/** Кегль вордмарка по умолчанию = `type.screen`: на ленте он САМ заголовок экрана. */
export const LAYER_WORDMARK_SIZE = LAYER_SIZE.feed;

export interface LayerWordmarkMetrics {
  /** Строка «SWAP» и «Даром»: те же пропорции, что у `KidsWordmark` (интерлиньяж 26/21,
   * трекинг −0,6/21), иначе на 16 буквы расползаются. */
  fontSize: number;
  lineHeight: number;
  letterSpacing: number;
  /** Ярлык «Shop»: высота ≈ капители SWAP (0,76 кегля: 16 при 21, 12 при 16, 11 при 14), текст
   * Unbounded ≈0,62 кегля с нулевым трекингом, паддинг 0 7, радиус 5. Сидит на базовой линии
   * SWAP (`alignItems: 'baseline'`), `translateY` подобран в симуляторе: без него коробка
   * ярлыка висит на своей строке ниже капителей. */
  tag: {
    height: number;
    fontSize: number;
    paddingHorizontal: number;
    borderRadius: number;
    marginLeft: number;
    translateY: number;
  };
}

export function layerWordmarkMetrics(size: number = LAYER_WORDMARK_SIZE): LayerWordmarkMetrics {
  const scale = size / LAYER_WORDMARK_SIZE;
  return {
    fontSize: size,
    lineHeight: Math.round(26 * scale),
    letterSpacing: -0.6 * scale,
    tag: {
      // Коробка выше капители SWAP (владелец 22.09: «бадж побольше, по вертикали»): 0,88 кегля
      // вместо прежних 0,76, то есть 18 вместо 16 при 21 pt. Верхняя кромка чуть выходит за
      // капитель, нижняя по-прежнему садится на базовую линию (`translateY` ниже).
      height: Math.round(0.88 * size),
      fontSize: Math.round(0.62 * size),
      // Поля пропорциональны кеглю, а не константа 7 (владелец 22.09: «чип Shop в фильтрах тоже
      // надо как у переключателя ленты»): при 21 pt это прежние 7, но при 14 pt секции константа
      // делала ярлык вдвое шире по отношению к своей высоте, и он читался другим элементом.
      paddingHorizontal: Math.round(0.33 * size),
      borderRadius: 5,
      // Пробел между словами того же порядка, что у литерального пробела в «SWAP Kids».
      marginLeft: Math.round(0.28 * size),
      // Подъём ярлыка над базовой линией: нижняя кромка коробки садится на линию, а не
      // свешивается под неё на высоту выносного элемента строки.
      translateY: -Math.round(0.14 * size),
    },
  };
}
