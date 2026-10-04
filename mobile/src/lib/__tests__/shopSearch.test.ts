/**
 * Поиск в лентах магазинов (02.10): логика без RN. Подписи осей, чипы полосы, разбор ответа
 * парсера в фильтры, кадры «дальше без принта» и «таких пока нет», признаки запроса (`fixed`),
 * недавние запросы.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  chipName,
  clearDimension,
  COLOR_FAMILIES,
  colorFamily,
  detailLabel,
  dividerCopy,
  dropLabel,
  fixedFeatures,
  MAX_QUERY_CHARS,
  negatedWords,
  parsedRows,
  parsedToFilters,
  plural,
  productsWord,
  pushRecent,
  RECENTS_MAX,
  RELAX_ORDER,
  SEARCH_COPY,
  searchEndCopy,
  stripChips,
  withoutChip,
} from '../shopSearch';
import { SHOP_FILTERS_EMPTY } from '../shopScreen';
import type { ShopFilters, ShopSearchParsed } from '../../types/shopApi';

const catalog: ShopFilters = {
  categories: [
    { key: 'JEANS', name: 'Джинсы', count: 939, group_key: 'BOTTOMS' },
    { key: 'DRESSES', name: 'Платья', count: 1200, group_key: 'DRESSES' },
  ],
  sizes: [
    { key: 'APPAREL_S', label: 'S', count: 10 },
    { key: 'APPAREL_M', label: 'M', count: 10 },
    { key: 'APPAREL_L', label: 'L', count: 10 },
    { key: 'APPAREL_XL', label: 'XL', count: 10 },
  ],
  price_presets: [2000, 5000, 10000],
  stores: [
    { id: 1, name: 'befree', count: 500 },
    { id: 2, name: 'Finn Flare', count: 400 },
  ],
  only: { my_size: true },
  search: true,
  total: null,
  colors: [],
  details: [],
  without: [],
};

const parsed: ShopSearchParsed = {
  category_keys: ['JEANS'],
  colors: ['BLUE'],
  print: ['PRINT'],
  fit: [],
  silhouette: [],
  length: [],
  price_max: 3000,
  sizes: [],
  rest: ['с', 'карманами'],
  negated: { colors: ['BLACK'] },
  result_count: 7,
};

describe('словари', () => {
  it('семьи цвета: шестнадцать, с бледными и мульти; незнакомый ключ не роняет', () => {
    expect(COLOR_FAMILIES).toHaveLength(16);
    expect(colorFamily('WHITE').pale).toBe(true);
    expect(colorFamily('MULTI').multi).toBe(true);
    expect(colorFamily('NEON')).toEqual({ key: 'NEON', label: 'NEON', hex: '#9a9a9a' });
  });

  it('подписи осей и незнакомый код как есть (бэк может узнать значение раньше OTA)', () => {
    expect(detailLabel('print', 'PRINT')).toBe('С принтом');
    expect(detailLabel('silhouette', 'WIDE')).toBe('Широкие');
    expect(detailLabel('fit', 'BAGGY')).toBe('BAGGY');
  });

  it('порядок ослабления тот же, что `_RELAX_ORDER` бэка', () => {
    const py = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'services', 'shop_service.py'),
      'utf8',
    );
    const m = /_RELAX_ORDER[^=]*=\s*\(([^)]*)\)/.exec(py);
    expect(m).not.toBeNull();
    const server = [...(m?.[1] ?? '').matchAll(/"(\w+)"/g)].map((x) => x[1]);
    expect([...RELAX_ORDER]).toEqual(server);
    for (const chip of RELAX_ORDER) expect(dropLabel(chip)).toMatch(/^без /);
  });

  it('склонение', () => {
    expect(plural(1, 'товар', 'товара', 'товаров')).toBe('товар');
    expect(plural(3, 'товар', 'товара', 'товаров')).toBe('товара');
    expect(plural(12, 'товар', 'товара', 'товаров')).toBe('товаров');
    expect(productsWord(466)).toBe('466 товаров');
  });
});

describe('разбор → фильтры', () => {
  it('названная ось заменяет выбранное, молчаливая остаётся, остаток слов заменяет прежний', () => {
    const base = { ...SHOP_FILTERS_EMPTY, categories: ['DRESSES'], sizes: ['APPAREL_S'], q: 'старое' };
    const f = parsedToFilters(parsed, base);
    expect(f.categories).toEqual(['JEANS']);
    expect(f.sizes).toEqual(['APPAREL_S']);
    expect(f.colors).toEqual(['BLUE']);
    expect(f.print).toEqual(['PRINT']);
    expect(f.priceMax).toBe(3000);
    expect(f.q).toBe('с карманами');
  });

  it('строки «так тебя поняли»: искать, категория со счётом, цвет, деталь, цена, отрицание', () => {
    const rows = parsedRows('джинсы с принтом', parsed, catalog);
    expect(rows[0]).toEqual({ kind: 'search', label: 'Искать «джинсы с принтом»', count: 7 });
    expect(rows).toContainEqual({ kind: 'category', key: 'JEANS', label: 'Джинсы', count: 939 });
    expect(rows).toContainEqual({ kind: 'color', key: 'BLUE', label: 'Синий' });
    expect(rows).toContainEqual({ kind: 'detail', axis: 'print', key: 'PRINT', label: 'С принтом' });
    expect(rows).toContainEqual({ kind: 'price', label: 'до 3 000 ₽' });
    // Отрицание среди понятого не стоит (гейты 04.10): исключать по нему лента не умеет, и чип
    // «без: чёрный» обещал бы то, чего не будет. О нём панель говорит отдельной строкой.
    expect(rows.some((r) => r.label.includes('чёрн'))).toBe(false);
    expect(negatedWords(parsed, catalog)).toBe('чёрный');
    expect(SEARCH_COPY.notApplied('чёрный')).toBe('Исключать пока не умеем: чёрный. Покажем и такие.');
    expect(negatedWords(null, catalog)).toBe('');
    expect(parsedRows('   ', parsed, catalog)).toEqual([]);
    expect(parsedRows('х', null, null)).toEqual([{ kind: 'search', label: 'Искать «х»', count: 0 }]);
  });
});

describe('отрицание и потолок длины', () => {
  const none: ShopSearchParsed = {
    category_keys: [],
    colors: [],
    print: [],
    fit: [],
    silhouette: [],
    length: [],
    price_max: null,
    sizes: [],
    rest: [],
    negated: {},
    result_count: 0,
  };

  it('«без принта» снимает уже выбранный принт целиком, «не чёрное» только чёрный', () => {
    const base = { ...SHOP_FILTERS_EMPTY, print: ['PRINT', 'FLORAL'], colors: ['BLACK', 'RED'] };
    const f = parsedToFilters({ ...none, negated: { print: ['PRINT'], colors: ['BLACK'] } }, base);
    expect(f.print).toEqual([]);
    expect(f.colors).toEqual(['RED']);
    // Названное в том же запросе главнее отрицания по оси.
    const g = parsedToFilters({ ...none, colors: ['BLUE'], negated: { colors: ['BLACK'] } }, base);
    expect(g.colors).toEqual(['BLUE']);
  });

  it('потолок длины запроса тот же, что у бэка', () => {
    const py = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'services', 'shop_search.py'),
      'utf8',
    );
    expect(Number(/MAX_QUERY_CHARS: Final = (\d+)/.exec(py)?.[1])).toBe(MAX_QUERY_CHARS);
  });
});

describe('полоса уточнений', () => {
  it('пустые фильтры: пять осей ключами, без чипа запроса', () => {
    const chips = stripChips(SHOP_FILTERS_EMPTY, catalog);
    expect(chips.map((c) => (c.kind === 'axis' ? c.dim : 'query'))).toEqual([
      'category',
      'size',
      'color',
      'price',
      'more',
    ]);
    expect(chips.every((c) => c.kind === 'axis' && !c.active)).toBe(true);
    expect(chips.map((c) => c.label)).toEqual(['Категория', 'Размер', 'Цвет', 'Цена', 'Ещё']);
  });

  it('выбранное показывает значение: одна категория именем, размеры списком, цвет с кружком', () => {
    const f = {
      ...SHOP_FILTERS_EMPTY,
      q: 'с карманами',
      categories: ['JEANS'],
      sizes: ['APPAREL_S', 'APPAREL_M'],
      colors: ['BLUE'],
      priceMax: 5000,
      print: ['PRINT'],
    };
    const chips = stripChips(f, catalog);
    expect(chips[0]).toEqual({ kind: 'query', label: '«с карманами»' });
    expect(chips[1]).toMatchObject({ dim: 'category', label: 'Джинсы', active: true });
    expect(chips[2]).toMatchObject({ dim: 'size', label: 'S, M', active: true });
    expect(chips[3]).toMatchObject({ dim: 'color', label: 'Синий', active: true, swatch: 'BLUE' });
    expect(chips[4]).toMatchObject({ dim: 'price', label: 'до 5 000 ₽', active: true });
    expect(chips[5]).toMatchObject({ dim: 'more', label: 'С принтом', active: true });
  });

  it('много выбранного сворачивается в счётчик', () => {
    const f = {
      ...SHOP_FILTERS_EMPTY,
      categories: ['JEANS', 'DRESSES'],
      sizes: ['APPAREL_S', 'APPAREL_M', 'APPAREL_L', 'APPAREL_XL'],
      colors: ['BLUE', 'RED'],
      print: ['PRINT'],
      stores: [1],
    };
    const labels = stripChips(f, catalog).map((c) => c.label);
    expect(labels).toEqual(['Категория · 2', 'Размер · 4', '2 цвета', 'Цена', 'Ещё · 2']);
  });

  it('сервер без поиска: без чипа запроса и цвета, «Ещё» это только магазины', () => {
    const f = { ...SHOP_FILTERS_EMPTY, q: 'x', colors: ['RED'], print: ['PRINT'], stores: [1] };
    const chips = stripChips(f, catalog, false);
    expect(chips.map((c) => (c.kind === 'axis' ? c.dim : 'query'))).toEqual([
      'category',
      'size',
      'price',
      'more',
    ]);
    // Один выбранный магазин называется по имени, несколько — счётчиком (раунд 2).
    expect(chips[3]).toMatchObject({ dim: 'more', active: true, label: 'befree' });
    expect(stripChips({ ...SHOP_FILTERS_EMPTY, stores: [1, 2] }, catalog, false)[3]?.label).toBe('Магазины · 2');
    expect(stripChips(SHOP_FILTERS_EMPTY, catalog, false)[3]?.label).toBe('Магазины');
  });

  it('крестик снимает ось целиком; «Ещё» это детали и магазины вместе', () => {
    const f = {
      ...SHOP_FILTERS_EMPTY,
      q: 'x',
      categories: ['JEANS'],
      print: ['PRINT'],
      fit: ['SLIM'],
      stores: [1],
      colors: ['RED'],
    };
    expect(clearDimension(f, 'query').q).toBe('');
    expect(clearDimension(f, 'category').categories).toEqual([]);
    const more = clearDimension(f, 'more');
    expect(more.print).toEqual([]);
    expect(more.fit).toEqual([]);
    expect(more.stores).toEqual([]);
    expect(more.colors).toEqual(['RED']);
    expect(withoutChip(f, 'colors').colors).toEqual([]);
    expect(withoutChip(f, 'q').q).toBe('');
  });
});

describe('кадры конца', () => {
  it('разделитель стадии: что сняли, сколько дальше, подлежащее из категории', () => {
    const f = { ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], print: ['PRINT'], sizes: ['APPAREL_S'] };
    const c = dividerCopy(['print'], 466, f, catalog);
    // Без «N из N»: на втором и следующих разделителях число врало (tester 04.10).
    expect(c.done).toBe('Это всё с уточнением: с принтом');
    expect(c.title).toBe('Дальше джинсы без принта');
    expect(c.body).toBe('Ещё 466 товаров, которые подходят под остальное.');
    expect(dividerCopy(['colors', 'price'], 1, SHOP_FILTERS_EMPTY, null).title).toBe(
      'Дальше товары без цвета и без потолка цены',
    );
  });

  it('«таких пока нет»: чипы с «без него N», кнопка на первый чип с остатком, категория последней', () => {
    const f = { ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], print: ['PRINT'], priceMax: 2000, q: 'карман' };
    const copy = searchEndCopy(
      f,
      catalog,
      [
        { chip: 'price', count: 0 },
        { chip: 'print', count: 466 },
        { chip: 'q', count: 12 },
        { chip: 'categories', count: 9000 },
      ],
      2,
    );
    expect(copy.title).toBe('Таких пока нет');
    expect(copy.body).toBe('Джинсы (до 2 000 ₽, с принтом, «карман») сейчас не нашлись ни у одного из 2 магазинов.');
    expect(copy.rows.map((r) => r.chip)).toEqual(['price', 'print', 'q', 'categories']);
    expect(copy.button).toEqual({ chip: 'print', label: 'Показать без «с принтом»', count: 466 });
    // Счётчиков ещё нет (ответ в пути) — чипы есть, кнопки нет, только сброс.
    expect(searchEndCopy(f, catalog, [], 1).button).toBeNull();
    // Товары под запросом есть, но уже пролистаны или сохранены (гейты 04.10): «таких нет ни у
    // одного магазина» было бы неправдой.
    const seen = searchEndCopy(f, catalog, [], 2, 3);
    expect(seen.title).toBe('Ты уже всё посмотрела');
    expect(seen.body).toContain('3 товара');
    expect(seen.body).not.toContain('магазин');
    expect(searchEndCopy(f, catalog, [], 2, 0).title).toBe('Таких пока нет');
    // Кнопка ведёт только к новым товарам: чип, без которого нашлось столько же, не годится.
    const without = [
      { chip: 'price' as const, count: 3 },
      { chip: 'print' as const, count: 40 },
    ];
    expect(searchEndCopy(f, catalog, without, 2, 3).button?.chip).toBe('print');
    expect(searchEndCopy(f, catalog, without, 2, 0).button?.chip).toBe('price');
  });

  it('имя чипа: выбранное словами, пустая ось своим именем', () => {
    expect(chipName('print', { ...SHOP_FILTERS_EMPTY, print: ['FLORAL'] }, catalog)).toBe('цветочный');
    expect(chipName('print', SHOP_FILTERS_EMPTY, catalog)).toBe('принт');
    expect(chipName('stores', { ...SHOP_FILTERS_EMPTY, stores: [2] }, catalog)).toBe('Finn Flare');
    expect(chipName('sizes', { ...SHOP_FILTERS_EMPTY, sizes: ['APPAREL_S'] }, catalog)).toBe('S');
  });
});

describe('признаки запроса и недавнее', () => {
  it('имена `fixed` — подмножество `FIXED_FEATURES` бэка (чужое имя сервер молча отбрасывает)', () => {
    const py = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'schemas', 'shop.py'),
      'utf8',
    );
    const block = /FIXED_FEATURES[^=]*=\s*frozenset\(\s*\{([\s\S]*?)\}/.exec(py)?.[1] ?? '';
    const server = [...block.matchAll(/"(\w+)"/g)].map((m) => m[1]);
    expect(server.length).toBeGreaterThan(0);
    const all = fixedFeatures({
      ...SHOP_FILTERS_EMPTY,
      categories: ['JEANS'],
      colors: ['BLUE'],
      print: ['PRINT'],
      fit: ['SLIM'],
      silhouette: ['WIDE'],
      length: ['MIDI'],
      priceMax: 1,
      stores: [1],
    });
    for (const name of all) expect(server).toContain(name);
  });

  it('`fixed`: только оси, которые запрос реально зафиксировал', () => {
    expect(fixedFeatures(SHOP_FILTERS_EMPTY)).toEqual([]);
    expect(
      fixedFeatures({ ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], colors: ['BLUE'], priceMax: 1, stores: [1] }),
    ).toEqual(['atom', 'color1', 'price_band', 'store']);
    expect(fixedFeatures({ ...SHOP_FILTERS_EMPTY, q: 'слова' })).toEqual([]);
  });

  it('недавнее: новое сверху, повтор поднимается, не больше пяти, пустое не пишется', () => {
    let list: string[] = [];
    for (const q of ['a', 'b', 'c', 'd', 'e', 'f']) list = pushRecent(list, q);
    expect(list).toHaveLength(RECENTS_MAX);
    expect(list[0]).toBe('f');
    expect(pushRecent(list, 'B')[0]).toBe('B');
    expect(pushRecent(list, 'B')).toHaveLength(RECENTS_MAX);
    expect(pushRecent(list, '  ')).toEqual(list);
  });
});

describe('замки на находки гейтов 04.10', () => {
  const src = (rel: string): string => readFileSync(join(__dirname, '..', '..', rel), 'utf8');

  it('недавние запросы стираются при удалении аккаунта, а не при выходе', () => {
    // Владелец 04.10: выход недавние не трогает (тот же человек вернётся к своим запросам),
    // удаление аккаунта стирает их вместе со всем остальным.
    const profile = src('screens/profile/ProfileScreen.tsx');
    expect(profile).toMatch(
      /deleteAccount\(\)\s*\.then\(\(\) => \{[\s\S]{0,400}useShopSearchRecents\.getState\(\)\.clear\(\);[\s\S]{0,40}signOut\(\)/,
    );
    expect(src('store/auth.ts')).not.toMatch(/useShopSearchRecents/);
  });

  it('разбор запроса накрывает колоду скелетоном, а не размонтирует её', () => {
    // Дека держит курсор сама: размонтированная под тем же запросом начинала с первой карточки
    // поверх уже пролистанных. Поэтому `submitting` в выбор состояния ленты не входит.
    const screen = src('screens/shop/ShopFeedScreen.tsx');
    expect(screen).toMatch(/loaded: products != null,/);
    expect(screen).not.toMatch(/loaded: products != null && !submitting/);
    expect(screen).toMatch(/\{submitting \? \(\s*<View style=\{styles\.stageCover\}>/);
    // Каждая синхронная ветка отправки гасит флаг: иначе отброшенный по поколению ответ
    // оставлял скелетон навсегда.
    const submit = /const submitSearch = useCallback\(([\s\S]*?)\n  \);/.exec(screen)?.[1] ?? '';
    expect([...submit.matchAll(/setSubmitting\(false\)/g)].length).toBeGreaterThanOrEqual(3);
  });

  it('«Назад» на Android перехватывается только пока лента в фокусе', () => {
    const screen = src('screens/shop/ShopFeedScreen.tsx');
    expect(screen).toMatch(/if \(!searchOpen \|\| !feedFocused\) return;[\s\S]{0,120}hardwareBackPress/);
  });
});

describe('тексты (§0)', () => {
  it('запрещённых слов и длинного тире нет', () => {
    const strings: string[] = [];
    const walk = (v: unknown): void => {
      if (typeof v === 'string') strings.push(v);
      else if (typeof v === 'function') strings.push(String((v as (...a: unknown[]) => unknown)(3, 'джинсы')));
      else if (Array.isArray(v)) v.forEach(walk);
      else if (v && typeof v === 'object') Object.values(v).forEach(walk);
    };
    walk(SEARCH_COPY);
    for (const s of strings) {
      expect(s).not.toMatch(/сосед|\bрядом\b|в твоём районе|\bматч/i);
      expect(s).not.toContain('—');
    }
  });
});
