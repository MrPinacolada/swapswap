/**
 * Логика экранов SWAP Shop без RN: тексты (спек 08-ui-final §2.5, кадры 7–16 обхода), выбор
 * пустого состояния ленты, строка пометки рекламы (D-0.31), модель фильтров (15) и её сводки.
 * Всё заперто тестами в `lib/__tests__/shopScreen.test.ts`.
 *
 * Слова, которых здесь нет и быть не может (§0): «сосед», «рядом», «в твоём районе», «матч»;
 * длинного тире нет. «Try on» не переводится.
 */
import { cityIn } from './cityCase';
import { otherPositions, SWITCHER_WORD } from './feedSwitcher';
import { LAYER_LABEL } from './layerWordmark';
import type { FeedPosition } from './shopFeed';
import type { ShopFilters, ShopProductAttrs, ShopProductDetail } from '../types/shopApi';

// ── Разовая указка на переключатель лент (D-169) ──────────────────────────────────────────────

const SWITCHER_DESC: Record<FeedPosition, string> = {
  main: 'одежда из магазинов',
  kids: 'детское из магазинов',
  free: 'вещи, которые люди отдают бесплатно',
};

/**
 * Текст указки. Старая («Здесь три ленты…») не говорила, куда нажать; ux-гейт 30.09 требовал
 * глагол. `names` — имена видны в шапке, указка смотрит на первое неактивное; `fallback` —
 * запасная шапка (узкий экран, крупный шрифт), указка смотрит на имя с кареткой.
 */
export function switcherHint(active: FeedPosition, mode: 'names' | 'fallback'): string {
  const [a, b] = otherPositions(active);
  if (mode === 'fallback') {
    return `Нажми на ${LAYER_LABEL[active]}: там ещё ${LAYER_LABEL[a]} и ${LAYER_LABEL[b]}`;
  }
  return (
    `Нажми на ${SWITCHER_WORD[a]} или ${SWITCHER_WORD[b]}, чтобы сменить ленту. ` +
    `${SWITCHER_WORD[a]}: ${SWITCHER_DESC[a]}. ${SWITCHER_WORD[b]}: ${SWITCHER_DESC[b]}`
  );
}

// ── Тексты ────────────────────────────────────────────────────────────────────────────────────

export const SHOP_COPY = {
  /** Кадр 10: пусто до первого фида. */
  noFeedTitle: 'Магазины подключаются',
  noFeedBody: 'Первые товары появятся через несколько дней. Пока можно посмотреть, что люди отдают даром.',
  noFeedBodyKids:
    'Первые детские товары появятся через несколько дней. Пока можно посмотреть, что люди отдают даром.',
  openFree: 'Открыть SWAP Даром',
  /** Кадр 11: конец колоды. Вторая строка собирается `deckEndBody()` — в ней город. */
  deckEndTitle: 'Ты пересмотрела всё',
  deckEndSaved: 'Заглянуть в сохранённые',
  /** Кадр 16: пусто по фильтру. */
  filteredEmptyTitle: 'По этим фильтрам пусто',
  resetFilters: 'Сбросить фильтры',
  /** Отказ первой загрузки, как у ленты Даром. */
  loadFailedTitle: 'Не получилось загрузить ленту',
  loadFailedBody: 'Проверь связь и попробуй ещё раз.',
  retry: 'Повторить',
  // Разовая указка на переключатель лент (кадр 8) теперь собирается `switcherHint()` ниже: текст
  // зависит от ленты и от вида шапки (D-169).
  /** Тултип диска при первом входе в Даром. */
  freeDiscHint: 'Здесь можно бесплатно отдать вещь',
  /** Кадр 12: экран товара. Размеры — выбор, не ссылки (владелец 22.09: стрелка в чипе
   *  непонятна): тап отмечает размер, «В магазин · S» открывает его страницу у магазина. */
  sizesLabel: 'Размеры в наличии у магазина',
  sizesOnSite: 'Размеры на сайте магазина',
  storeSub: 'Интернет-магазин · доставка по РФ',
  attrsLabel: 'Состав и сезон',
  /** Описание из фида: есть не у всех магазинов, блок условный. */
  descriptionLabel: 'Описание',
  /** Цвета склеенной карточки (D-0.38); один цвет строки не даёт. */
  colorsLabel: 'Цвета',
  toStore: 'В магазин',
  /** Экран товара: строка входа в примерку (05.10), над «В гардероб». Та же фраза, что на кнопке
   *  в шторке примерки. */
  tryOnTitle: 'Примерить на себе',
  tryOnSub: 'Покажем эту вещь на твоём фото',
  openFailed: 'Не получилось открыть. Попробуй ещё раз.',
  productGone: 'Товар недоступен',
  productGoneBody: 'Возможно, магазин снял его с продажи.',
  /** Кадр 14: экран магазина. Строка «Доставка по России · Оплата на сайте магазина» УБРАНА
   *  (QA-10): она была захардкожена на всех магазинах сразу, а условия доставки у каждого свои
   *  и приезжают в `conditions_text`. Обещать доставку за магазин мы не вправе. */
  storeTitle: 'Магазин',
  storeConditions: 'Продавец и условия покупки на сайте магазина',
  storeGone: 'Магазин недоступен',
  storeGoneBody: 'Возможно, он отключён или ещё не подключён.',
  /** Кадр 15: фильтры. */
  filtersTitle: 'Фильтры',
  filtersReset: 'Сбросить',
  filtersWhat: 'Что ищем',
  /** Сброс категорий. Был чипом «Всё» в облаке из тридцати; в списке строк одно слово «Всё»
   *  читалось бы как ещё одна категория, поэтому строка называет, что именно сбрасывает. */
  filtersAll: 'Все категории',
  /** Поиск по категориям не нашёл ничего. Подсказку под заголовком даёт `searchEmptyHint` —
   *  слова-примеры живут рядом с матчингом (M-01), иначе копия и поиск разъезжаются. */
  filtersSearchEmpty: 'Ничего не нашлось',
  filtersSize: 'Размер',
  filtersPrice: 'Цена',
  filtersAnyPrice: 'любая',
  filtersStores: 'Магазины',
  filtersOnly: 'Только',
  filtersMySize: 'Есть мой размер',
  eridCopied: 'erid скопирован',
} as const;

/**
 * Кадр 11, вторая строка (спек §2.5): «Новые товары приходят каждый день. А пока посмотри, что
 * люди отдают даром в <городе>.»
 *
 * Числа вещей в спеке («N вещей в <городе>») здесь нет и взяться ему неоткуда: `/items/feed`
 * отдаёт страницу карточек без итога, а экран Shop ленту Даром не запрашивает вовсе. Выдуманное
 * число в копии хуже отсутствующего — «12 вещей» против пустой ленты после перехода читается
 * как обман. Город без числа честен и делает строку локальной. Нет города (гео не дали, а
 * профиль пуст) или город вне списка — строка без него, как сегодня.
 */
export function deckEndBody(city: string | null | undefined): string {
  const where = cityIn(city);
  const tail = where ? `, что люди отдают даром в ${where}.` : ', что люди отдают даром.';
  return `Новые товары приходят каждый день. А пока посмотри${tail}`;
}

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

/** «Показать 84 товара» — склонение по числу. */
export function showProductsLabel(n: number | null): string {
  if (n == null) return 'Показать товары';
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  let word = 'товаров';
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'товар';
    else if (last >= 2 && last <= 4) word = 'товара';
  }
  return `Показать ${n} ${word}`;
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

/**
 * Порядок чипов размеров на экране товара: по нашей шкале (`APPAREL_40` < `APPAREL_42` …), чтобы
 * ряд читался слева направо от меньшего, как на сайте магазина. Фид отдаёт SKU в своём порядке,
 * а у Finn Flare он обратный. Если хоть у одного SKU шкалы нет, порядок фида не трогаем: метки
 * без кода сравнивать не по чему. Сортировка стабильная.
 */
export function orderSkus<T extends { size: string | null }>(skus: readonly T[]): T[] {
  if (skus.length < 2 || skus.some((s) => s.size == null)) return [...skus];
  const rank = (code: string): number => {
    const n = Number.parseInt(code.replace(/^.*?(\d+)$/, '$1'), 10);
    return Number.isFinite(n) ? n : Number.MAX_SAFE_INTEGER;
  };
  return skus
    .map((s, i) => ({ s, i, r: rank(s.size as string) }))
    .sort((a, b) => a.r - b.r || a.i - b.i)
    .map((x) => x.s);
}

/** Подпись кнопки ухода: с выбранным размером «В магазин · S», чтобы было видно, куда она
 *  ведёт; без выбора — просто «В магазин» (страница товара). */
export function toStoreLabel(sizeLabel: string | null | undefined): string {
  const size = (sizeLabel ?? '').trim();
  return size ? `${SHOP_COPY.toStore} · ${size}` : SHOP_COPY.toStore;
}

/** «Шерсть 70 %, полиэстер 30 % · осень»; `null`, когда блок не показывать. */
export function attrsLine(attrs: ShopProductAttrs | null | undefined): string | null {
  if (!attrs) return null;
  const materials = attrs.materials.map((m) => m.trim()).filter(Boolean);
  const parts = [materials.length > 0 ? materials.join(', ') : null, attrs.season?.trim() || null];
  const line = parts.filter((p): p is string => !!p).join(' · ');
  return line.length > 0 ? line : null;
}

/** «Черный · Серый · Синий» — цвета склеенной карточки (D-0.38). Один цвет строки не даёт:
 *  это не выбор, а свойство, и оно уже видно на фото. */
export function colorsLine(attrs: ShopProductAttrs | null | undefined): string | null {
  const colors = (attrs?.colors ?? []).map((c) => c.trim()).filter(Boolean);
  return colors.length > 1 ? colors.join(' · ') : null;
}

/** Описание товара из фида: пустое и пробельное считаем отсутствующим. */
export function descriptionText(text: string | null | undefined): string | null {
  const trimmed = (text ?? '').trim();
  return trimmed.length > 0 ? trimmed : null;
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

export function pickShopFeedState(s: {
  /** Первая страница приехала (`items != null`). */
  loaded: boolean;
  /** Первая загрузка упала, показывать нечего. */
  failed: boolean;
  /** Сколько карточек всего пришло за эту колоду. */
  count: number;
  filtered: boolean;
  /** Колода долистана до конца (курсор за последней карточкой) и догружать нечего. */
  exhausted: boolean;
  /** Сколько товаров вообще есть в позиции по `/shop/filters` (без учёта скрытых и сохранённых
   *  этим человеком); `null` = не знаем. Пустая первая страница при живом каталоге это не «магазины
   *  подключаются», а «ты пересмотрела всё»: всё скрыто или сохранено. */
  catalogCount?: number | null;
}): ShopFeedState {
  if (!s.loaded) return s.failed ? 'failed' : 'loading';
  if (s.count === 0) {
    if (s.filtered) return 'filtered_empty';
    return s.catalogCount != null && s.catalogCount > 0 ? 'deck_end' : 'no_feed';
  }
  return s.exhausted ? 'deck_end' : 'deck';
}

/** Сколько товаров в позиции по каталогу фильтров; `null`, пока каталог не приехал. */
export function catalogProductCount(catalog: ShopFilters | null): number | null {
  if (!catalog) return null;
  return catalog.categories.reduce((n, c) => n + c.count, 0);
}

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

/** Полоска активного фильтра над колодой: «Джинсы · до 5 000 ₽ · S, M». */
export function shopFilterSummary(f: ShopFilterState, catalog: ShopFilters | null): string {
  const name = (key: string): string => catalog?.categories.find((c) => c.key === key)?.name ?? key;
  const sizeLabel = (key: string): string =>
    catalog?.sizes.find((s) => s.key === key)?.label ?? key;
  const storeName = (id: number): string | null =>
    catalog?.stores.find((s) => s.id === id)?.name ?? null;
  const parts: (string | null)[] = [
    f.categories.length > 0
      ? f.categories.length === 1
        ? name(f.categories[0]!)
        : `категории · ${f.categories.length}`
      : null,
    f.priceMax != null ? pricePresetLabel(f.priceMax) : null,
    f.sizes.length > 0 ? f.sizes.map(sizeLabel).join(', ') : null,
    f.stores.length > 0
      ? f.stores.length === 1
        ? (storeName(f.stores[0]!) ?? 'магазин')
        : `магазины · ${f.stores.length}`
      : null,
  ];
  return parts.filter((p): p is string => !!p).join(' · ');
}

/**
 * Кадр 16, причина словами: «Джинсы до 2 000 ₽ в размере S сейчас нет ни в одном из 5
 * магазинов.» Собирается из того, что реально выбрано; без категории подлежащее «Таких товаров».
 */
export function filteredEmptyBody(f: ShopFilterState, catalog: ShopFilters | null): string {
  const cat =
    f.categories.length === 1
      ? (catalog?.categories.find((c) => c.key === f.categories[0])?.name ?? null)
      : null;
  const subject = cat ?? 'Таких товаров';
  const price = f.priceMax != null ? ` до ${formatRub(f.priceMax)}` : '';
  const sizes =
    f.sizes.length > 0
      ? ` в размере ${f.sizes.map((k) => catalog?.sizes.find((s) => s.key === k)?.label ?? k).join(', ')}`
      : '';
  const storesTotal = catalog?.stores.length ?? 0;
  const where =
    f.stores.length === 1
      ? ` у ${catalog?.stores.find((s) => s.id === f.stores[0])?.name ?? 'этого магазина'}`
      : storesTotal > 1
        ? ` ни в одном из ${storesTotal} магазинов`
        : ' в магазинах';
  return `${subject}${price}${sizes} сейчас нет${where}.`;
}

/**
 * Число под кнопкой «Показать N товаров». Ручки счёта у бэка нет; `/shop/filters` отдаёт счётчики
 * по каждой оси отдельно, и честно сложить их можно только когда выбрана ОДНА ось (категории,
 * размеры или магазины) без цены. Иначе `null` — кнопка без числа, а не выдуманное.
 */
export function estimateFilteredCount(f: ShopFilterState, catalog: ShopFilters | null): number | null {
  if (!catalog) return null;
  if (f.priceMax != null) return null;
  const axes = [f.categories.length > 0, f.sizes.length > 0, f.stores.length > 0].filter(Boolean).length;
  if (axes > 1) return null;
  const total = catalog.categories.reduce((n, c) => n + c.count, 0);
  if (axes === 0) return total > 0 ? total : null;
  if (f.categories.length > 0) {
    return catalog.categories.filter((c) => f.categories.includes(c.key)).reduce((n, c) => n + c.count, 0);
  }
  if (f.stores.length > 0) {
    return catalog.stores.filter((s) => f.stores.includes(s.id)).reduce((n, s) => n + s.count, 0);
  }
  // Размеры: один товар может быть в нескольких, сумма завышает — не показываем.
  return null;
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
