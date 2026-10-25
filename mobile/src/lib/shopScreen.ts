/**
 * Логика экранов SWAP Shop без RN: тексты (спек 08-ui-final §2.5, кадры 7–16 обхода), выбор
 * пустого состояния ленты, строка пометки рекламы (D-0.31), модель фильтров (15) и её сводки.
 * Всё заперто тестами в `lib/__tests__/shopScreen.test.ts`.
 *
 * Слова, которых здесь нет и быть не может (§0): «сосед», «рядом», «в твоём районе», «матч»;
 * длинного тире нет. «Try on» не переводится.
 */
import type { ShopProductDetail } from '../types/shopApi';

// ── Тексты ────────────────────────────────────────────────────────────────────────────────────

export const SHOP_COPY = {
  /** Пусто по фильтру. */
  filtersAll: 'Все категории',
  filtersAnyPrice: 'любая',
  /** Отказ первой загрузки. */
  loadFailedBody: 'Проверь связь и попробуй ещё раз.',
  retry: 'Повторить',
  openFailed: 'Не получилось открыть. Попробуй ещё раз.',
  productGone: 'Товар недоступен',
  productGoneBody: 'Возможно, магазин снял его с продажи.',
} as const;

// ── Деньги ────────────────────────────────────────────────────────────────────────────────────

/** «2 490 ₽»: разряды и знак рубля через неразрывные пробелы, чтобы цена не рвалась по строкам.
 * Только финальная цена (D-0.25), целые рубли. */
export function formatRub(n: number): string {
  const whole = Math.max(Math.round(n), 0);
  const groups = whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
  return `${groups}\u00a0₽`;
}

/** «до 2 000 ₽» / «любая». */
export function pricePresetLabel(max: number | null): string {
  return max == null ? SHOP_COPY.filtersAnyPrice : `до ${formatRub(max)}`;
}

/**
 * Подгруппы размеров в шторке фильтров (владелец 28.09: «размеры обуви и одежды в одной куче»).
 * Шкала зашита в префиксе ключа (`ItemSize` на бэке, D-52): `APPAREL_` — одежда, `SHOE_` и
 * `KIDS_S_` — обувь, `KIDS_H_` — рост. Незнакомая шкала (новая на бэке раньше OTA) уходит в
 * «Другие», а не пропадает. Порядок групп — порядок сервера: он уже сортирует по шкалам.
 */
export const SIZE_GROUPS: readonly (readonly [prefix: string, label: string])[] = [
  ['APPAREL_', 'Одежда'],
  ['SHOE_', 'Обувь'],
  ['KIDS_H_', 'Рост'],
  ['KIDS_S_', 'Обувь'],
];

export function sizeGroups<T extends { key: string }>(
  sizes: readonly T[],
): { label: string; sizes: T[] }[] {
  const groups = new Map<string, T[]>();
  for (const s of sizes) {
    const label = SIZE_GROUPS.find(([prefix]) => s.key.startsWith(prefix))?.[1] ?? 'Другие';
    const group = groups.get(label);
    if (group) group.push(s);
    else groups.set(label, [s]);
  }
  return [...groups].map(([label, list]) => ({ label, sizes: list }));
}

// ── Пометка рекламы (D-0.31) ──────────────────────────────────────────────────────────────────

/**
 * Одна строка под кнопкой «В магазин». Готовый текст магазина (`ad_mark_text`) главнее сборки
 * из юрлица: он может нести форму, которую сеть попросила буквально. К нему дописывается erid,
 * если он есть и в тексте ещё не упомянут. Без готового текста строка собирается из
 * `legal_name` (или имени магазина) и erid. Если нет ничего, кроме имени магазина, строка всё
 * равно есть: «Реклама · <магазин>», пометка обязана стоять.
 */
export function adMarkLine(
  d: Pick<ShopProductDetail, 'ad_mark_text' | 'erid'> & {
    store: Pick<ShopProductDetail['store'], 'name' | 'legal_name'>;
  },
): string {
  const erid = d.erid?.trim() || null;
  const ready = d.ad_mark_text?.trim() || null;
  if (ready) {
    return erid && !/erid/i.test(ready) ? `${ready} · erid ${erid}` : ready;
  }
  const who = d.store.legal_name?.trim() || d.store.name.trim() || null;
  const parts = ['Реклама', who, erid ? `erid ${erid}` : null].filter((p): p is string => !!p);
  return parts.join(' · ');
}

// ── Пустые состояния ленты ────────────────────────────────────────────────────────────────────

export type ShopFeedState =
  | 'loading'
  | 'failed'
  /** Кадр 10: первая страница пуста без фильтров — магазинов ещё нет. */
  | 'no_feed'
  /** Кадр 16: первая страница пуста, фильтры стоят. */
  | 'filtered_empty'
  /** Кадр 11: карточки были и кончились. */
  | 'deck_end'
  | 'deck';

// ── Фильтры (15) ──────────────────────────────────────────────────────────────────────────────

export interface ShopFilterState {
  categories: string[];
  sizes: string[];
  priceMax: number | null;
  stores: number[];
  /** Поиск (02.10): семьи цвета, оси деталей и остаток слов запроса (`q`, уже без того, что
   *  разбор разложил по осям). Коды осей — словарь бэка (`shop_attr_lexicon`), подписи в
   *  `lib/shopSearch`. */
  colors: string[];
  print: string[];
  fit: string[];
  silhouette: string[];
  length: string[];
  q: string;
}

export const SHOP_FILTERS_EMPTY: ShopFilterState = {
  categories: [],
  sizes: [],
  priceMax: null,
  stores: [],
  colors: [],
  print: [],
  fit: [],
  silhouette: [],
  length: [],
  q: '',
};

export function shopFiltersActive(f: ShopFilterState): boolean {
  return (
    f.categories.length > 0 ||
    f.sizes.length > 0 ||
    f.priceMax != null ||
    f.stores.length > 0 ||
    f.colors.length > 0 ||
    f.print.length > 0 ||
    f.fit.length > 0 ||
    f.silhouette.length > 0 ||
    f.length.length > 0 ||
    f.q.trim().length > 0
  );
}

export function shopFiltersEqual(a: ShopFilterState, b: ShopFilterState): boolean {
  const same = (x: readonly (string | number)[], y: readonly (string | number)[]): boolean =>
    x.length === y.length && x.every((v, i) => v === y[i]);
  return (
    same(a.categories, b.categories) &&
    same(a.sizes, b.sizes) &&
    a.priceMax === b.priceMax &&
    same(a.stores, b.stores) &&
    same(a.colors, b.colors) &&
    same(a.print, b.print) &&
    same(a.fit, b.fit) &&
    same(a.silhouette, b.silhouette) &&
    same(a.length, b.length) &&
    a.q.trim() === b.q.trim()
  );
}

/** Телеметрия `client:shop_filter_applied`: числа и булевы, не тексты (allowlist бэка).
 * `price_max: 0` = «любая» (в props `null` не ездит). */
export function filterAppliedProps(f: ShopFilterState): {
  categories: number;
  sizes: number;
  price_max: number;
  stores: number;
  colors: number;
  details: number;
  q: number;
} {
  return {
    categories: f.categories.length,
    sizes: f.sizes.length,
    price_max: f.priceMax ?? 0,
    stores: f.stores.length,
    colors: f.colors.length,
    details: f.print.length + f.fit.length + f.silhouette.length + f.length.length,
    // Число слов остатка, не текст: слова запроса на бэке копятся только агрегатом (legal 02.10).
    q: f.q.trim() ? f.q.trim().split(/\s+/).length : 0,
  };
}

/** Первая буква имени магазина для логотипа-буквы (кадр 12/14); пустое имя → «·». */
export function storeInitial(name: string | null | undefined): string {
  const ch = (name ?? '').trim().charAt(0);
  return ch ? ch.toUpperCase() : '·';
}
