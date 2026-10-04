/**
 * Поиск в лентах магазинов (02.10.2026, холст «Поиск в ленте SWAP» и
 * `docs/research/shop-search-2026-10-02/`): логика без RN. Подписи осей (коды бэка →
 * русские слова), чипы полосы уточнений, разбор ответа `/shop/search/parse` в состояние
 * фильтров, кадры «дальше без принта» и «таких пока нет», признаки, зафиксированные запросом
 * (`fixed`), недавние запросы. Заперто `lib/__tests__/shopSearch.test.ts`.
 *
 * Слова, которых здесь нет: «сосед», «рядом», «в твоём районе», «матч»; длинного тире нет.
 */
import { RELAX_CHIPS } from './shopApi';
import { formatRub, pricePresetLabel } from './shopScreen';
import type { ShopFilterState } from './shopScreen';
import type { CategoryGroup } from '../types/category';
import type {
  ShopDetailAxis,
  ShopFilters,
  ShopFilterWithout,
  ShopRelaxChip,
  ShopSearchParsed,
} from '../types/shopApi';

// ── Словари подписей ──────────────────────────────────────────────────────────────────────────

export interface ColorFamily {
  key: string;
  label: string;
  /** Образец кружка: нейтральный, не бренд (холст, экран 05). */
  hex: string;
  /** Белый и бежевый сливаются с бумагой: кольцо плотнее. */
  pale?: boolean;
  /** Четыре клина вместо одного цвета. */
  multi?: boolean;
}

/** Семьи цвета `shop_color_map.FAMILIES` в порядке сетки мини-шторки. */
export const COLOR_FAMILIES: readonly ColorFamily[] = [
  { key: 'BLACK', label: 'Чёрный', hex: '#111111' },
  { key: 'WHITE', label: 'Белый', hex: '#ffffff', pale: true },
  { key: 'GREY', label: 'Серый', hex: '#9a9a9a' },
  { key: 'BEIGE', label: 'Бежевый', hex: '#e3cfb5', pale: true },
  { key: 'BROWN', label: 'Коричневый', hex: '#7a4b2a' },
  { key: 'RED', label: 'Красный', hex: '#c8102e' },
  { key: 'PINK', label: 'Розовый', hex: '#e6a2b8' },
  { key: 'ORANGE', label: 'Оранжевый', hex: '#ee7a2a' },
  { key: 'YELLOW', label: 'Жёлтый', hex: '#f2c230' },
  { key: 'GREEN', label: 'Зелёный', hex: '#3a8f4e' },
  { key: 'BLUE', label: 'Синий', hex: '#2d4fa1' },
  { key: 'LIGHT_BLUE', label: 'Голубой', hex: '#8fc1e6' },
  { key: 'PURPLE', label: 'Фиолетовый', hex: '#7a4ea3' },
  { key: 'DENIM', label: 'Деним', hex: '#3b5f8f' },
  { key: 'METALLIC', label: 'Металлик', hex: '#b8b8c0', pale: true },
  { key: 'MULTI', label: 'Мульти', hex: '#c8102e', multi: true },
];

export function colorFamily(key: string): ColorFamily {
  return COLOR_FAMILIES.find((c) => c.key === key) ?? { key, label: key, hex: '#9a9a9a' };
}

/** Коды осей Sonnet / текстовых осей бэка → слова на чипах. Незнакомый код показываем как есть:
 *  бэк может узнать новое значение раньше OTA. */
export const AXIS_LABEL: Record<ShopDetailAxis, string> = {
  print: 'Принт',
  fit: 'Посадка',
  silhouette: 'Крой',
  length: 'Длина',
};

/** «Любой принт» (`PRINT`) — объединение свидетельств бэка, не вид. */
export const PRINT_ANY = 'PRINT';

/** Потолок длины запроса — `shop_search.MAX_QUERY_CHARS` бэка: длиннее сервер отвечает 422. */
export const MAX_QUERY_CHARS = 120;

const DETAIL_LABEL: Record<ShopDetailAxis, Record<string, string>> = {
  print: {
    PRINT: 'С принтом',
    FLORAL: 'Цветочный',
    STRIPES: 'Полоска',
    CHECK: 'Клетка',
    POLKA_DOT: 'Горох',
    ANIMAL: 'Анималистичный',
    GRAPHIC: 'Графика',
    ABSTRACT: 'Абстракция',
    SOLID: 'Однотонное',
  },
  fit: { SLIM: 'Облегающая', REGULAR: 'Классическая', LOOSE: 'Свободная', OVERSIZE: 'Оверсайз' },
  silhouette: {
    SKINNY: 'Скинни',
    STRAIGHT: 'Прямые',
    WIDE: 'Широкие',
    FLARE: 'Клёш',
    MOM: 'Мом',
    A_LINE: 'Трапеция',
    PENCIL: 'Карандаш',
    PUFFY: 'Пышный',
  },
  length: { CROPPED: 'Укороченное', SHORT: 'Короткое', MIDI: 'Миди', LONG: 'Длинное', MAXI: 'Макси' },
};

export const DETAIL_AXES: readonly ShopDetailAxis[] = ['print', 'fit', 'silhouette', 'length'];

export function detailLabel(axis: ShopDetailAxis, key: string): string {
  return DETAIL_LABEL[axis][key] ?? key;
}

/** Порядок ослабления стадий — тот же, что `_RELAX_ORDER` бэка. Одна копия на клиенте
 *  (`lib/shopApi.RELAX_CHIPS`, ею разбирается `boundary.dropped`): тест сверяет её с бэком. */
export const RELAX_ORDER: readonly ShopRelaxChip[] = RELAX_CHIPS;

/** «без принта», «без цвета», «без потолка цены»: что сняла стадия (экран 07). */
export function dropLabel(chip: ShopRelaxChip): string {
  switch (chip) {
    case 'print':
      return 'без принта';
    case 'fit':
      return 'без посадки';
    case 'silhouette':
      return 'без кроя';
    case 'length':
      return 'без длины';
    case 'colors':
      return 'без цвета';
    case 'price':
      return 'без потолка цены';
  }
}

export function plural(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  if (abs >= 11 && abs <= 14) return many;
  if (last === 1) return one;
  if (last >= 2 && last <= 4) return few;
  return many;
}

export function productsWord(n: number): string {
  return `${n} ${plural(n, 'товар', 'товара', 'товаров')}`;
}

// ── Тексты ────────────────────────────────────────────────────────────────────────────────────

export const SEARCH_COPY = {
  /** Один плейсхолдер, без ротации (impeccable). Короткий: поле в строке шапки делит место с
   *  «Отмена», и «Что ищешь? Например, джинсы с принтом» на 390 pt обрезалось на «дж…». */
  placeholder: 'Например, джинсы с принтом',
  cancel: 'Отмена',
  recents: 'Недавнее',
  orPick: 'Или выбери',
  understood: 'Так тебя поняли',
  /** Отрицание («не чёрное», «без принта») из запроса: исключать по нему лента пока не умеет,
   *  и говорить об этом надо прямо, а не чипом среди понятого (гейты 04.10). */
  notApplied: (what: string) => `Исключать пока не умеем: ${what}. Покажем и такие.`,
  searchFor: (q: string) => `Искать «${q}»`,
  nothingParsed: 'Поищем по словам в названиях и описаниях',
  a11ySearch: 'Поиск и уточнения',
  a11ySearchActive: 'Поиск и уточнения, запрос активен',
  a11yField: 'Что ищешь',
  // Чипы уточнений в панели поиска: заголовок блока и ключи осей.
  refineTitle: 'Сейчас ищем',
  keyCategory: 'Категория',
  keySize: 'Размер',
  keyColor: 'Цвет',
  keyPrice: 'Цена',
  keyMore: 'Ещё',
  reset: 'Сбросить',
  found: (n: number, total: number | null, what: string | null) =>
    total != null && what
      ? `Нашлось ${n} из ${total} ${what}`
      : `Нашлось ${productsWord(n)}`,
  storesAll: (n: number) => `Все ${n}`,
  sectionStores: 'Магазины',
  sectionDetails: 'Детали',
  counting: 'Считаем…',
  noOptions: 'Тут пока нечего выбрать',
  // Конец колоды по запросу без «Остаться»: стадии кончились.
  filteredEndTitle: 'Это всё по запросу',
  filteredEndBody: 'Новые товары приходят каждый день. Сними одно из уточнений в поиске, чтобы увидеть больше.',
  // Разделитель стадии (вариант Б, экран 07).
  dividerDone: (n: number, what: string) => `Это всё ${what}: ${n} из ${n}`,
  dividerStay: 'Остаться только с точным запросом',
  dividerMore: 'Дальше',
  // «Таких пока нет» (экран 08).
  emptyTitle: 'Таких пока нет',
  // Товары под запросом есть, но человек их уже пролистал или сохранил (гейты 04.10): «таких
  // нет ни у одного магазина» в этом случае неправда.
  seenTitle: 'Ты уже всё посмотрела',
  seenBody: (n: number) =>
    `По этому запросу ${productsWord(n)}, и ты их уже пролистала или сохранила. Сними одно из уточнений, чтобы увидеть больше.`,
  /** Режим без поиска (сервер его не умеет): заголовок на месте поля. */
  filtersTitle: 'Фильтры',
  resetAll: 'Сбросить всё',
  showWithout: (what: string) => `Показать ${what}`,
  withoutIt: (n: number) => `без него ${n}`,
  // Конец колоды после «Остаться только с точным запросом».
  stayEndTitle: 'Это всё по точному запросу',
  stayEndBody: (n: number) =>
    `${productsWord(n)}. Сними одно из уточнений в поиске, чтобы увидеть больше.`,
  // Кнопка панели: применить черновик уточнений.
  show: (n: number | null) => (n == null ? 'Показать' : `Показать ${productsWord(n)}`),
  dimTitle: {
    category: 'Категория',
    size: 'Размер',
    color: 'Цвет',
    price: 'Цена',
    more: 'Ещё',
  } as const,
  /** Чип остатка слов: в кавычках, как сказал человек. */
  quote: (q: string) => `«${q}»`,
} as const;

/** Фильтры → параметры `/shop/feed` и скоуп `/shop/filters?scoped` (один набор на обе ручки). */
export function filtersScope(f: ShopFilterState): {
  categories: string[];
  sizes: string[];
  price_max: number | null;
  stores: number[];
  colors: string[];
  print: string[];
  fit: string[];
  silhouette: string[];
  length: string[];
  q: string | null;
} {
  return {
    categories: f.categories,
    sizes: f.sizes,
    price_max: f.priceMax,
    stores: f.stores,
    colors: f.colors,
    print: f.print,
    fit: f.fit,
    silhouette: f.silhouette,
    length: f.length,
    q: f.q.trim() || null,
  };
}

// ── Разбор ответа парсера → фильтры ────────────────────────────────────────────────────────────

/** Разобранный запрос поверх текущих фильтров: ось, которую запрос назвал, ЗАМЕНЯЕТ выбранное
 *  («джинсы» после «платье» это джинсы, а не оба), ось, о которой он молчит, остаётся (размер и
 *  цена из мини-шторок переживают новый запрос). Остаток слов заменяет прежний: `q` это один
 *  запрос, не накопление. */
export function parsedToFilters(parsed: ShopSearchParsed, base: ShopFilterState): ShopFilterState {
  // Отрицание снимает уже выбранное (гейты 04.10): «без принта» при выбранном «С принтом»
  // обязано убрать чип, иначе запрос противоречит сам себе. «Любой принт» (`PRINT`) снимает
  // всю ось: виды принта без него не имеют смысла. Исключать по отрицанию лента не умеет.
  const without = (axis: string, kept: readonly string[]): string[] => {
    const neg = parsed.negated[axis] ?? [];
    if (neg.length === 0) return [...kept];
    if (axis === 'print' && neg.includes(PRINT_ANY)) return [];
    return kept.filter((v) => !neg.includes(v));
  };
  const pick = (axis: string, named: readonly string[], kept: readonly string[]): string[] =>
    named.length > 0 ? [...named] : without(axis, kept);
  return {
    ...base,
    categories: pick('categories', parsed.category_keys, base.categories),
    colors: pick('colors', parsed.colors, base.colors),
    print: pick('print', parsed.print, base.print),
    fit: pick('fit', parsed.fit, base.fit),
    silhouette: pick('silhouette', parsed.silhouette, base.silhouette),
    length: pick('length', parsed.length, base.length),
    sizes: pick('sizes', parsed.sizes, base.sizes),
    priceMax: parsed.price_max ?? base.priceMax,
    q: parsed.rest.join(' '),
  };
}

/** Что запрос просил исключить («не чёрное», «без принта»), словами через запятую; пусто —
 *  отрицаний не было. Панель говорит про них отдельной строкой, а не чипом среди понятого. */
export function negatedWords(parsed: ShopSearchParsed | null, catalog: ShopFilters | null): string {
  if (!parsed) return '';
  const out: string[] = [];
  for (const [axis, values] of Object.entries(parsed.negated)) {
    for (const v of values) out.push(negatedLabel(axis, v, catalog));
  }
  return out.join(', ');
}

export type ParsedRow =
  | { kind: 'search'; label: string; count: number }
  | { kind: 'category'; key: string; label: string; count: number | null }
  | { kind: 'color'; key: string; label: string }
  | { kind: 'detail'; axis: ShopDetailAxis; key: string; label: string }
  | { kind: 'price'; label: string }
  | { kind: 'size'; key: string; label: string };

/** Строки панели «Так тебя поняли» (экран 03): по одной на каждую понятую ось. */
export function parsedRows(
  q: string,
  parsed: ShopSearchParsed | null,
  catalog: ShopFilters | null,
): ParsedRow[] {
  const text = q.trim();
  if (!text) return [];
  if (!parsed) return [{ kind: 'search', label: SEARCH_COPY.searchFor(text), count: 0 }];
  const rows: ParsedRow[] = [
    { kind: 'search', label: SEARCH_COPY.searchFor(text), count: parsed.result_count },
  ];
  for (const key of parsed.category_keys) {
    const cat = catalog?.categories.find((c) => c.key === key);
    rows.push({ kind: 'category', key, label: cat?.name ?? key, count: cat?.count ?? null });
  }
  for (const key of parsed.colors) rows.push({ kind: 'color', key, label: colorFamily(key).label });
  for (const axis of DETAIL_AXES) {
    for (const key of parsed[axis]) {
      rows.push({ kind: 'detail', axis, key, label: detailLabel(axis, key) });
    }
  }
  if (parsed.price_max != null) rows.push({ kind: 'price', label: pricePresetLabel(parsed.price_max) });
  for (const key of parsed.sizes) {
    rows.push({ kind: 'size', key, label: catalog?.sizes.find((s) => s.key === key)?.label ?? key });
  }
  return rows;
}

function negatedLabel(axis: string, value: string, catalog: ShopFilters | null): string {
  if (axis === 'colors') return colorFamily(value).label.toLowerCase();
  if (axis === 'categories') {
    return (catalog?.categories.find((c) => c.key === value)?.name ?? value).toLowerCase();
  }
  if ((DETAIL_AXES as readonly string[]).includes(axis)) {
    return detailLabel(axis as ShopDetailAxis, value).toLowerCase();
  }
  return value.toLowerCase();
}

// ── Чипы уточнений (экран 04; с 03.10 стоят в панели поиска, не полосой над колодой) ──────────

export type DimensionKind = 'category' | 'size' | 'color' | 'price' | 'more';

export type StripChip =
  /** Остаток слов запроса: снимается крестиком, тап открывает поле с этим текстом. */
  | { kind: 'query'; label: string }
  /** Ось: пустая показывает ключ и шеврон, с выбором — значение и крестик; тап открывает
   *  мини-шторку оси. `swatch` — семья одного выбранного цвета, точкой на чипе. */
  | { kind: 'axis'; dim: DimensionKind; label: string; active: boolean; swatch?: string };

const SIZE_LABELS_MAX = 3;

export function stripChips(
  f: ShopFilterState,
  catalog: ShopFilters | null,
  /** `false` — сервер поиска не умеет (`ShopFilters.search`): без чипа цвета и чипа запроса,
   *  «Ещё» это только магазины. */
  search = true,
): StripChip[] {
  const chips: StripChip[] = [];
  const text = f.q.trim();
  if (text && search) chips.push({ kind: 'query', label: SEARCH_COPY.quote(text) });

  const catName = (key: string): string => catalog?.categories.find((c) => c.key === key)?.name ?? key;
  chips.push({
    kind: 'axis',
    dim: 'category',
    active: f.categories.length > 0,
    label:
      f.categories.length === 0
        ? SEARCH_COPY.keyCategory
        : f.categories.length === 1
          ? catName(f.categories[0]!)
          : `${SEARCH_COPY.keyCategory} · ${f.categories.length}`,
  });

  const sizeLabel = (key: string): string => catalog?.sizes.find((s) => s.key === key)?.label ?? key;
  chips.push({
    kind: 'axis',
    dim: 'size',
    active: f.sizes.length > 0,
    label:
      f.sizes.length === 0
        ? SEARCH_COPY.keySize
        : f.sizes.length <= SIZE_LABELS_MAX
          ? f.sizes.map(sizeLabel).join(', ')
          : `${SEARCH_COPY.keySize} · ${f.sizes.length}`,
  });

  if (search) chips.push({
    kind: 'axis',
    dim: 'color',
    active: f.colors.length > 0,
    label:
      f.colors.length === 0
        ? SEARCH_COPY.keyColor
        : f.colors.length === 1
          ? colorFamily(f.colors[0]!).label
          : `${f.colors.length} ${plural(f.colors.length, 'цвет', 'цвета', 'цветов')}`,
    ...(f.colors.length === 1 ? { swatch: f.colors[0]! } : {}),
  });

  chips.push({
    kind: 'axis',
    dim: 'price',
    active: f.priceMax != null,
    label: f.priceMax == null ? SEARCH_COPY.keyPrice : `до ${formatRub(f.priceMax)}`,
  });

  const details = search ? DETAIL_AXES.flatMap((axis) => f[axis].map((k) => detailLabel(axis, k))) : [];
  const moreCount = details.length + f.stores.length;
  chips.push({
    kind: 'axis',
    dim: 'more',
    active: moreCount > 0,
    label:
      !search
        ? // Без поиска «Ещё» это только магазины, и чип так и зовётся (tester 04.10, раунд 2).
          f.stores.length === 0
          ? SEARCH_COPY.sectionStores
          : f.stores.length === 1
            ? (catalog?.stores.find((st) => st.id === f.stores[0])?.name ?? `${SEARCH_COPY.sectionStores} · 1`)
            : `${SEARCH_COPY.sectionStores} · ${f.stores.length}`
        : moreCount === 0
          ? SEARCH_COPY.keyMore
        : moreCount === 1 && details.length === 1
          ? details[0]!
          : `${SEARCH_COPY.keyMore} · ${moreCount}`,
  });
  return chips;
}

/** Снять ось целиком (крестик на чипе). */
export function clearDimension(f: ShopFilterState, dim: DimensionKind | 'query'): ShopFilterState {
  switch (dim) {
    case 'query':
      return { ...f, q: '' };
    case 'category':
      return { ...f, categories: [] };
    case 'size':
      return { ...f, sizes: [] };
    case 'color':
      return { ...f, colors: [] };
    case 'price':
      return { ...f, priceMax: null };
    case 'more':
      return { ...f, print: [], fit: [], silhouette: [], length: [], stores: [] };
  }
}

/** Снять чип стадии или чип из `without` (кадр «таких пока нет»). */
export function withoutChip(f: ShopFilterState, chip: ShopFilterWithout['chip']): ShopFilterState {
  switch (chip) {
    case 'print':
      return { ...f, print: [] };
    case 'fit':
      return { ...f, fit: [] };
    case 'silhouette':
      return { ...f, silhouette: [] };
    case 'length':
      return { ...f, length: [] };
    case 'colors':
      return { ...f, colors: [] };
    case 'price':
      return { ...f, priceMax: null };
    case 'categories':
      return { ...f, categories: [] };
    case 'sizes':
      return { ...f, sizes: [] };
    case 'stores':
      return { ...f, stores: [] };
    case 'q':
      return { ...f, q: '' };
  }
}

/** Что сказать, если снять чип: «принт ✕ · без него 466». */
export function chipName(chip: ShopFilterWithout['chip'], f: ShopFilterState, catalog: ShopFilters | null): string {
  switch (chip) {
    case 'print':
    case 'fit':
    case 'silhouette':
    case 'length':
      return f[chip].map((k) => detailLabel(chip, k)).join(', ').toLowerCase() || AXIS_LABEL[chip].toLowerCase();
    case 'colors':
      return f.colors.map((k) => colorFamily(k).label).join(', ').toLowerCase() || 'цвет';
    case 'price':
      return f.priceMax != null ? `до ${formatRub(f.priceMax)}` : 'цена';
    case 'categories':
      return (
        f.categories
          .map((k) => catalog?.categories.find((c) => c.key === k)?.name ?? k)
          .join(', ')
          .toLowerCase() || 'категория'
      );
    case 'sizes':
      return f.sizes.map((k) => catalog?.sizes.find((s) => s.key === k)?.label ?? k).join(', ') || 'размер';
    case 'stores':
      return f.stores.length === 1
        ? (catalog?.stores.find((s) => s.id === f.stores[0])?.name ?? 'магазин')
        : 'магазины';
    case 'q':
      return SEARCH_COPY.quote(f.q.trim());
  }
}

// ── Кадры конца (экраны 07 и 08) ──────────────────────────────────────────────────────────────

export interface DividerCopy {
  /** «Это всё с уточнением: с принтом» */
  done: string;
  /** «Дальше джинсы без принта» */
  title: string;
  /** «Ещё 466 джинсов, которые подходят под остальное: категория, твой размер и цена.» */
  body: string;
}

/** Подлежащее для кадров: «джинсы» при одной категории, иначе «товары». */
export function subjectWord(f: ShopFilterState, catalog: ShopFilters | null): string {
  if (f.categories.length === 1) {
    const name = catalog?.categories.find((c) => c.key === f.categories[0])?.name;
    if (name) return name.toLowerCase();
  }
  return 'товары';
}

export function dividerCopy(
  dropped: readonly ShopRelaxChip[],
  nextCount: number,
  f: ShopFilterState,
  catalog: ShopFilters | null,
): DividerCopy {
  const what = subjectWord(f, catalog);
  const exact = dropped.map((c) => chipName(c, f, catalog)).join(', ');
  return {
    // Без «N из N» (tester 04.10): на втором и следующих разделителях число зависело от того,
    // пройден ли предыдущий, и врало. Что именно кончилось, говорит название снятого чипа.
    done: `Это всё с уточнением: ${exact}`,
    title: `Дальше ${what} ${dropped.map(dropLabel).join(' и ')}`,
    body: `Ещё ${productsWord(nextCount)}, которые подходят под остальное.`,
  };
}

export interface SearchEndCopy {
  title: string;
  body: string;
  /** Кнопка «Показать без …»: первый чип, у которого есть что показать; null — только сброс. */
  button: { chip: ShopFilterWithout['chip']; label: string; count: number } | null;
  /** Чипы с подписью «без него N» в порядке полосы. */
  rows: { chip: ShopFilterWithout['chip']; label: string; count: number | null }[];
}

const END_CHIP_ORDER: readonly ShopFilterWithout['chip'][] = [
  'price',
  'print',
  'fit',
  'silhouette',
  'length',
  'colors',
  'sizes',
  'stores',
  'q',
  'categories',
];

function chipActive(f: ShopFilterState, chip: ShopFilterWithout['chip']): boolean {
  switch (chip) {
    case 'price':
      return f.priceMax != null;
    case 'q':
      return f.q.trim().length > 0;
    case 'colors':
      return f.colors.length > 0;
    default:
      return f[chip].length > 0;
  }
}

/** Кадр «таких пока нет»: подлежащее из выбранного, у каждого чипа «без него N» из
 *  `without`, кнопка на первый чип по порядку ослабления, у которого что-то есть (категория
 *  последней: без неё это уже другой запрос). */
export function searchEndCopy(
  f: ShopFilterState,
  catalog: ShopFilters | null,
  without: readonly ShopFilterWithout[],
  storesTotal: number,
  /** «Нашлось» по точному скоупу с первой страницы ленты (без учёта скрытого и сохранённого
   *  этим человеком). Больше нуля при пустой колоде = товары есть, но она их уже видела. */
  exactTotal: number | null = null,
): SearchEndCopy {
  const count = (chip: ShopFilterWithout['chip']): number | null =>
    without.find((w) => w.chip === chip)?.count ?? null;
  const rows = END_CHIP_ORDER.filter((chip) => chipActive(f, chip)).map((chip) => ({
    chip,
    label: chipName(chip, f, catalog),
    count: count(chip),
  }));
  // Под «уже всё посмотрела» кнопка обязана вести к НОВЫМ товарам (tester 04.10, раунд 2): чип,
  // без которого нашлось столько же, сколько и с ним, привёл бы к тем же пролистанным.
  const floor = exactTotal != null && exactTotal > 0 ? exactTotal : 0;
  const first = rows.find((r) => r.count != null && r.count > floor);
  const what = subjectWord(f, catalog);
  const where = storesTotal > 1 ? ` ни у одного из ${storesTotal} магазинов` : ' в магазинах';
  const detail = rows
    .filter((r) => r.chip !== 'categories')
    .map((r) => r.label)
    .join(', ');
  const seen = exactTotal != null && exactTotal > 0;
  return {
    title: seen ? SEARCH_COPY.seenTitle : SEARCH_COPY.emptyTitle,
    body: seen
      ? SEARCH_COPY.seenBody(exactTotal)
      : `${capitalize(what)}${detail ? ` (${detail})` : ''} сейчас не нашлись${where}.`,
    button: first
      ? { chip: first.chip, label: SEARCH_COPY.showWithout(`без «${first.label}»`), count: first.count! }
      : null,
    rows,
  };
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// ── Признаки, зафиксированные запросом (правило против петли) ─────────────────────────────────

/** Имена признаков профиля бэка (`FIXED_FEATURES`), которые активный запрос зафиксировал:
 *  решение под ним эти признаки не кредитует, их несёт сама строка запроса. */
export function fixedFeatures(f: ShopFilterState): string[] {
  const out: string[] = [];
  if (f.categories.length > 0) out.push('atom');
  if (f.colors.length > 0) out.push('color1');
  if (f.print.length > 0) out.push('print');
  if (f.fit.length > 0) out.push('fit');
  if (f.silhouette.length > 0) out.push('silhouette');
  if (f.length.length > 0) out.push('length');
  if (f.priceMax != null) out.push('price_band');
  if (f.stores.length > 0) out.push('store');
  return out;
}

// ── Недавние запросы ──────────────────────────────────────────────────────────────────────────

export const RECENTS_MAX = 5;

export function pushRecent(list: readonly string[], q: string): string[] {
  const text = q.trim();
  if (!text) return [...list];
  const rest = list.filter((x) => x.toLowerCase() !== text.toLowerCase());
  return [text, ...rest].slice(0, RECENTS_MAX);
}

/** Имя группы по ключу из справочника `GET /categories` (для мини-шторки категорий). */
export function groupName(groups: readonly CategoryGroup[], key: string | null): string | null {
  if (!key) return null;
  return groups.find((g) => g.key === key)?.name ?? null;
}
