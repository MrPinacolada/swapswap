/**
 * События воронок аналитики v2, волна 2 (`docs/research/analytics-v2-2026-10-12`, §4 «Волна 2» и
 * §5): открытие товара с источником, выбор фото для примерки, просмотр результата примерки
 * образа, открытие чата сделки и свайпы всех лент в `client:session_end`. Здесь чистая часть —
 * словари значений, форма props и защёлка «один раз»; шлют экраны. Без RN, заперто
 * `lib/__tests__/funnelEvents.test.ts`.
 *
 * Схемы props у бэка для новых типов закрытые (`CLIENT_CLOSED_SCHEMAS`): лишний ключ или значение
 * вне словаря роняют событие целиком. Поэтому словари здесь те же, что на сервере, и в props нет
 * ни id товара, ни магазина, ни свободного текста: строка несёт человека (D-183).
 */
import type { DealRole } from './deal';
import type { FeedName } from './feedEvents';
import type { FeedPosition } from './shopFeed';

// ── client:product_open {source} ─────────────────────────────────────────────────────────────

/**
 * Откуда открыт экран товара Shop. Заменяет `client:shop_card_tap`: тот слали только колода,
 * сетка магазина и образ, а избранное, гардероб и пуш не слали ничего (§1).
 * - `feed` / `kids` — колода ленты Shop / SWAP Kids;
 * - `search` — колода под поисковым запросом (результаты поиска живут в той же колоде);
 * - `favorites` — сохранённые; `wardrobe` — вещь шкафа, заведённая из товара;
 * - `push` — тап по уведомлению; `look` — экран образа; `store` — сетка магазина;
 * - `deeplink` — источника нет: маршрут пришёл не из нашего перехода (ссылка, восстановление).
 */
export const PRODUCT_OPEN_SOURCES = [
  'feed',
  'kids',
  'favorites',
  'wardrobe',
  'push',
  'look',
  'search',
  'store',
  'deeplink',
  // Волна 3: «Не хватает …» в карте знака, «Вещи в твоём направлении» на результате мудборда.
  'stars',
  'mood',
  // Волна 4: вещь магазина из образа Нити.
  'stylist',
] as const;
export type ProductOpenSource = (typeof PRODUCT_OPEN_SOURCES)[number];
export type ProductOpenProps = { source: ProductOpenSource };

const PRODUCT_OPEN_SOURCE_SET: ReadonlySet<string> = new Set(PRODUCT_OPEN_SOURCES);

/** Props события по параметру роута `source`. Нет параметра или значение чужое — `deeplink`:
 * событие уходит всё равно, а значение вне словаря бэк уронил бы вместе с открытием. */
export function productOpenProps(source: unknown): ProductOpenProps {
  return {
    source:
      typeof source === 'string' && PRODUCT_OPEN_SOURCE_SET.has(source)
        ? (source as ProductOpenSource)
        : 'deeplink',
  };
}

/** Источник открытия из колоды магазинной ленты. Запрос сильнее ленты: поиск есть и в Kids, а
 * вопрос к ряду `search` один — находит ли поиск то, что открывают. */
export function shopDeckOpenSource(s: {
  kids: boolean;
  searched: boolean;
}): 'feed' | 'kids' | 'search' {
  if (s.searched) return 'search';
  return s.kids ? 'kids' : 'feed';
}

/**
 * Защёлка «один раз на ключ». Событие открытия экрана уходит один раз на его маршрут и предмет
 * (`openKey`), а не на каждый монтаж, фокус или повторный прогон эффекта: возврат на экран
 * («назад» с магазина) — не новое открытие, а обновление параметров того же маршрута другим
 * товаром (переход из пуша поверх открытого товара) — новое.
 *
 * Память ограничена: при переполнении вытесняется самый старый ключ — экран, открытый сотню
 * переходов назад, уже давно снят со стека.
 */
export class OnceLatch {
  private readonly seen = new Set<string>();

  constructor(private readonly cap = 100) {}

  /** `true` ровно на первом вызове с этим ключом. */
  take(key: string): boolean {
    if (this.seen.has(key)) return false;
    this.seen.add(key);
    if (this.seen.size > this.cap) {
      const oldest = this.seen.values().next().value;
      if (oldest !== undefined) this.seen.delete(oldest);
    }
    return true;
  }
}

/** Ключ защёлки: маршрут (`route.key`, уникален на весь стек) плюс предмет экрана. */
export function openKey(routeKey: string, subjectId: number): string {
  return `${routeKey}:${subjectId}`;
}

// ── client:tryon_photo_picked {source, subject} ──────────────────────────────────────────────

/** `saved` — фото, выбранное раньше и взятое снова (повтор примерки образа с тем же кадром). */
export type TryOnPhotoSource = 'camera' | 'gallery' | 'saved';
/** Что примеряют: вещь Даром, товар Shop, образ. */
export type TryOnSubject = 'item' | 'product' | 'look';
export type TryOnPhotoPickedProps = { source: TryOnPhotoSource; subject: TryOnSubject };

/** Ступень воронки примерки «выбрала фото» (§5): между «открыла» и «запущена». */
export function tryOnPhotoPickedProps(
  source: TryOnPhotoSource,
  subject: TryOnSubject,
): TryOnPhotoPickedProps {
  return { source, subject };
}

// ── client:look_tryon_result_viewed {partial} ────────────────────────────────────────────────

/** `partial` — образ собрался не целиком: финальный WS-ивент `look:tryon_partial` или названа
 * вещь, которую надеть не вышло. */
export function lookTryOnResultProps(s: {
  type: string;
  failedSlot: string | null;
}): { partial: boolean } {
  return { partial: s.type === 'look:tryon_partial' || s.failedSlot != null };
}

// ── client:chat_open {role} ──────────────────────────────────────────────────────────────────

export type ChatOpenProps = { role: DealRole };

/** Props открытия чата или `null`, пока роль не известна (профиль ещё не загрузился): тогда
 * экран ждёт её, а не шлёт событие без роли, которое бэк уронил бы. */
export function chatOpenProps(role: DealRole | null): ChatOpenProps | null {
  return role == null ? null : { role };
}

// ── client:session_end: свайпы по лентам ─────────────────────────────────────────────────────

/** Свайпы захода по лентам. Целые, с нуля на каждом заходе (`telemetry.beginEpisode`). */
export type FeedSwipes = Record<FeedName, number>;

export function emptyFeedSwipes(): FeedSwipes {
  return { shop: 0, kids: 0, free: 0 };
}

/** Ключи в `client:session_end` рядом с прежними `swipes_take` / `swipes_skip` (те — только
 * Даром, как и были: на них стоят старые ряды отчётов). */
export function feedSwipeProps(s: FeedSwipes): { sw_shop: number; sw_kids: number; sw_free: number } {
  return { sw_shop: s.shop, sw_kids: s.kids, sw_free: s.free };
}

/**
 * Какая лента у колоды Даром (`FeedScreen`). С живым Shop она стоит только на позиции `free`, и
 * «Детское» там — фильтр, а не лента. Без Shop позиция `kids` — режим SWAP Kids, его и считаем
 * Kids, как `client:feed_switch`. `main` при выключенном на сервере Shop показывает Даром — это
 * `free`, а не Shop.
 */
export function freeDeckFeed(position: FeedPosition): FeedName {
  return position === 'kids' ? 'kids' : 'free';
}
