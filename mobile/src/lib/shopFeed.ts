/**
 * SWAP Shop, фаза «навигация и имена» (спек `docs/research/shop-transition-2026-09-18/08-ui-final.md`
 * §2.1): три позиции ленты вместо булевого «Kids», имена лент одним модулем, бар без диска на
 * магазинных лентах.
 *
 * Что включает флаг:
 * - стор `store/feedMode` получает третью позицию `main` (SWAP Shop) и дефолт `main` (D-0.3, D-0.26);
 *   `kids` остаётся производным: `kids === (feedPosition === 'kids')`;
 * - шторка выбора ленты `components/feed/KidsLayerSheet` растёт до трёх строк:
 *   SWAP Shop · SWAP Kids · SWAP Даром, активная с галкой;
 * - заголовок ленты рисует `components/feed/LayerWordmark` для всех трёх позиций (D-0.27), а
 *   «Shop» в избранном (`FavoritesTray.layerAcc`) становится тем же ярлыком на 14;
 * - классический бар `navigation/TabNavigatorClassic` (D-0.18, вариант Б): на Shop и Kids четыре
 *   слота без выемки и диска «Отдать»; при входе в Даром слоты разъезжаются на пятислотные места,
 *   выемка проявляется, диск растёт 0,6→1 (320 мс, `easeOut`, reduce-motion мгновенно). Триггер
 *   только позиция ленты, не фокус таба: диска нет на любой вкладке, пока позиция магазинная.
 *   D-92 «вход в отдачу в один тап с любого места» при этом снимается по D-0.2.
 *
 * Выключенный флаг = приложение как сегодня: позиции только `free`/`kids`, шторка на две строки,
 * заголовок «Лента» / `KidsWordmark`, бар не меняется ни на пиксель. Заперто тестами:
 * `store/__tests__/feedPosition.test.ts`, `components/feed/__tests__/layerWordmark.test.ts`,
 * `navigation/__tests__/shopFeedBar.test.ts`.
 *
 * Константа, а не `EXPO_PUBLIC_*`: одна правка, обязана ехать по OTA (тот же приём, что
 * `feedCard.ts`, `tabBar.ts`). Бэкенда позиций ещё нет: стор живёт локально, место под
 * `GET/PUT /users/me/feed-position` (спек §1.5) отмечено TODO в `store/feedMode.ts`.
 */
/**
 * Релизное значение флага: ровно оно уедет по OTA. Держится литералом (а не вычисляется), потому
 * что на него заперты регрессионные тесты «без флага ничего не меняется» — они читают эту строку
 * из исходника. Поднимать его можно, когда готовы юр-тексты: раздел ToS «Партнёрские предложения
 * магазинов» и цель ПД «Переход в магазин-партнёр» (security L-6 от 21.09).
 *
 * Поднят 2026-09-28 по команде владельца (выкат Shop). Тесты-замки «флаг выключен» переведены на
 * «флаг поднят»; структурные замки «всё новое — за `SHOP_FEED`» остались как были: откат — это
 * снова `false` в этой строке и те же тесты обратно.
 */
const SHOP_FEED_RELEASE = true;

/**
 * Дев-переключатель для эмулятора (21.09): `EXPO_PUBLIC_SHOP_FEED=1` в `mobile/.env`.
 *
 * Зачем не правкой константы: на выключенный флаг заперто 19 проверок в восьми файлах — они
 * гарантируют, что при выключенном флаге приложение ведёт себя ровно как сегодня. Переворот
 * константы гасит эту гарантию целиком, а посмотреть ленту нужно уже сейчас.
 *
 * `__DEV__` обязателен: `EXPO_PUBLIC_*` впекаются в бандл на сборке, и без этого гарда
 * переменная, случайно оставшаяся в окружении, включила бы магазины в проде.
 */
const SHOP_FEED_DEV =
  // `typeof`, а не голый `__DEV__`: этот модуль читают десятки jest-тестов, а там такого
  // глобала нет вовсе (RN-рантайма в них тоже нет). В jest ветка честно выключена.
  typeof __DEV__ !== 'undefined' && __DEV__ && process.env.EXPO_PUBLIC_SHOP_FEED === '1';

export const SHOP_FEED = SHOP_FEED_RELEASE || SHOP_FEED_DEV;

/**
 * REL (план ленты 25.09): ответ ручки Shop «ленты нет» — бэк с выключенным `SHOP_FEED_ENABLED`
 * отвечает на весь `/shop/*` 404 `not_found` (`api/shop.require_shop_enabled`). Клиент с
 * поднятым `SHOP_FEED_RELEASE` на таком бэке обязан жить как приложение без Shop, а не показывать
 * «Не получилось загрузить» с «Повторить», которое никогда не сработает. Транспорт (status 0),
 * 5xx и прочее сюда НЕ относятся: это сбой, а не выключенная лента.
 */
export function isShopFeedOffError(e: unknown): boolean {
  if (e == null || typeof e !== 'object') return false;
  const { status, code } = e as { status?: unknown; code?: unknown };
  return status === 404 && (code === undefined || code === 'not_found');
}

/** Позиция ленты (D-0.26): `main` = SWAP Shop, `kids` = SWAP Kids, `free` = SWAP Даром. Порядок
 * в шторке и в этом списке один: Shop, Kids, Даром. */
export type FeedPosition = 'main' | 'kids' | 'free';
export const FEED_POSITIONS: readonly FeedPosition[] = ['main', 'kids', 'free'];

/** Дефолт стора до гидрации и для новой установки: с флагом Shop (D-0.3), без него Даром, как
 * прежний `kids: false`. */
export function defaultFeedPosition(shopFeed: boolean = SHOP_FEED): FeedPosition {
  return shopFeed ? 'main' : 'free';
}

/**
 * Что угодно → допустимая позиция. Без флага `main` недоступен и сворачивается в `free`: так
 * ведёт себя и откат OTA (флаг включили, потом выключили, а на диске осталось `main`), и любая
 * попытка кода поставить магазинную позицию раньше времени. Незнакомое значение → дефолт.
 */
export function normalizeFeedPosition(raw: unknown, shopFeed: boolean = SHOP_FEED): FeedPosition {
  if (raw === 'kids') return 'kids';
  if (raw === 'free') return 'free';
  if (raw === 'main') return shopFeed ? 'main' : 'free';
  return defaultFeedPosition(shopFeed);
}

/** Как позиция пишется на диск и читается обратно. Ключ `kids` остаётся рядом ради старых
 * бандлов (откат OTA читает только его). */
export function feedPositionFromStorage(
  position: string | null,
  legacyKids: string | null,
  shopFeed: boolean = SHOP_FEED,
): FeedPosition {
  if (position != null) return normalizeFeedPosition(position, shopFeed);
  if (legacyKids === '1') return 'kids';
  if (legacyKids === '0') return 'free';
  return defaultFeedPosition(shopFeed);
}

// ── Заголовок ленты ────────────────────────────────────────────────────────────────────────────

export interface FeedHeader {
  /** `title` для `Screen`: «Лента» в общей ленте без флага; `undefined`, когда вордмарк сам
   * заголовок (Kids сегодня, все три позиции с флагом). */
  title: string | undefined;
  /** Что стоит в `titleAccessory`: ничего / `KidsWordmark` (как сегодня) / `LayerWordmark`. */
  accessory: 'none' | 'kids' | 'layer';
}

/** Шапка ленты по позиции. Без флага ровно то, что было: `kids ? undefined : 'Лента'` и
 * `KidsWordmark` в детском слое. С флагом вордмарк ленты сам является заголовком всегда. */
export function feedHeader(position: FeedPosition, shopFeed: boolean = SHOP_FEED): FeedHeader {
  if (shopFeed) return { title: undefined, accessory: 'layer' };
  return position === 'kids'
    ? { title: undefined, accessory: 'kids' }
    : { title: 'Лента', accessory: 'none' };
}

// ── Бар (D-0.18, вариант Б) ────────────────────────────────────────────────────────────────────

export interface BarLayout {
  /** Слот «Отдать» занимает место в строке (пятислотная раскладка). Без него соседи делят
   * ширину на четверых. */
  giveSlot: boolean;
  /** Диск «Отдать» и выемка под ним видны. */
  disc: boolean;
}

/** Раскладка классического бара по позиции ленты и текущему табу. Без флага всегда пять слотов и
 * диск, как сегодня; с флагом магазинные позиции (`main`, `kids`) прячут слот «Отдать» и диск
 * (D-0.2: на магазинных лентах отдавать не предлагаем).
 *
 * ИСКЛЮЧЕНИЕ — таб «Гардероб» (владелец 22.09: «при переходе в гардероб кнопка добавления вещи
 * должна появляться в навбаре»). Там диск это не «Отдать», а второе лицо «в шкаф»: запрет D-0.2
 * про ленту магазинов, а не про личный шкаф, и без диска вещь в гардероб добавить неоткуда.
 * Слот в строке при этом НЕ возвращается: подпись «Отдать» на табе шкафа была бы враньём, а бар
 * прыгал бы ширинами при каждом переключении таба. */
export function barLayout(
  position: FeedPosition,
  shopFeed: boolean = SHOP_FEED,
  opts: { wardrobeTab?: boolean } = {},
): BarLayout {
  const store = shopFeed && position !== 'free';
  return { giveSlot: !store, disc: !store || opts.wardrobeTab === true };
}

/** Сколько слотов стоит в строке бара при базовой ширине (5 с гардеробом, 4 без). */
export function barSlotCount(base: number, layout: BarLayout): number {
  return layout.giveSlot ? base : base - 1;
}
