/**
 * Экран «Избранное» с товарами (D-0.36, спек 08-ui-final §2.3 экран 17, дефект QA-4 отчёта
 * 2026-09-21). Закрывает пробел §8 «Мобилка: экран 17» — замки по ИСХОДНИКУ, потому что jest
 * здесь компонентов не рендерит (приём `qaShopFeedOffSource.test.ts`).
 *
 * Что заперто:
 *   - список ОДИН и в порядке сервера: строки товара и вещи собираются из `entries` подряд,
 *     отдельной секции «товары» нет;
 *   - у товара ручка «Смотреть» → экран товара с `saved: true`, у вещи «Хочу забрать» — как было;
 *   - штамп «РАСПРОДАНО» по `sold_out`, и ручки тогда нет, а мусорка остаётся;
 *   - чип «Дешевле на N ₽» без зачёркнутой цены (D-0.25);
 *   - мусорка товара — `DELETE /shop/products/{id}/favorite` через `unfavoriteProduct`;
 *   - полки «Мимо» у товаров нет: она строится из `missed`, то есть из вещей;
 *   - вход на вкладку по-прежнему гасит счётчик (`markSeen`).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const SRC = join(__dirname, '..', '..');
const read = (rel: string): string => {
  const text = readFileSync(join(SRC, rel), 'utf8');
  expect(text.length).toBeGreaterThan(0);
  return text;
};
const stripComments = (src: string): string =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
    .replace(/\s\/\/[^\n]*$/gm, '');

const TRAY = read('favorites/FavoritesTray.tsx');
const CARD = read('../components/favorites/FavoriteFeedCard.tsx');

describe('один список по времени сохранения', () => {
  it('строки собираются из entries подряд: товар и вещь в одном проходе', () => {
    const code = stripComments(TRAY);
    expect(code).toMatch(/const saved: Row\[\] = list\.flatMap<Row>\(\(e\) => \{/);
    expect(code).toMatch(/if \(e\.kind === 'product'\) return e\.product \? \[\{ kind: 'savedProduct', product: e\.product \}\] : \[\];/);
    // Сортировки на клиенте нет: порядок задаёт `/favorites/all`.
    expect(code).not.toMatch(/\.sort\(/);
    // Секция у списка одна — «Сохранённые»; отдельного заголовка под товары не заводим.
    expect(code).not.toMatch(/productsHeader|'Товары'|Сохранённые товары/);
  });

  it('заголовок считает ВЕСЬ список, а не только вещи', () => {
    expect(stripComments(TRAY)).toMatch(/out\.push\(\{ kind: 'savedHeader', count: list\.length \}\)/);
  });

  it('список читается одной ручкой `getFavoriteEntries` (и на pull-to-refresh тоже)', () => {
    const code = stripComments(TRAY);
    expect(code).toMatch(/getFavoriteEntries\(\)\s*\.then\(setEntries\)/);
    expect(code).toMatch(/getFavoriteEntries\(\)\.then\(setEntries\),/);
    expect(code).not.toMatch(/getFavorites\(\)/);
  });

  it('вход на вкладку гасит счётчик на сердце (D-0.21)', () => {
    expect(TRAY).toMatch(/useShop\.getState\(\)\.markSeen\(\);/);
  });

  it('полка «Мимо» общая: вещи и смахнутые товары Shop (05.10)', () => {
    const code = stripComments(TRAY);
    expect(code).toMatch(/case 'missed':\s*return <MissedShelf items=\{missed \?\? \[\]\} onReclaim=\{onReclaim\} \/>;/);
    // Половины грузятся независимо: отказ одной не гасит другую.
    expect(code).toMatch(/getMissed\(\)\.catch\(\(\) => \[\]\)/);
    expect(code).toMatch(/getShopMissed\(\)\.catch\(\(\) => \[\]\)/);
    expect(code).toMatch(/setMissed\(mergeMissed\(items, products\)\)/);
    // Товар возвращается своей ручкой и будит свою колоду.
    expect(code).toMatch(/product \? reclaimShopMissed\(tile\.id\) : reclaimMissed\(tile\.id\)/);
    expect(code).toMatch(/if \(product\) useShop\.getState\(\)\.reloadFeed\(\);/);
  });
});

describe('строка товара', () => {
  it('рисуется той же карточкой-стеклом через kind="product"', () => {
    expect(stripComments(TRAY)).toMatch(
      /<FavoriteFeedCard\s+kind="product"\s+product=\{row\.product\}\s+onPress=\{openProduct\}\s+onRemove=\{onRemoveProduct\}\s*\/>/,
    );
  });

  it('«Смотреть» и тап по карточке ведут на экран товара с saved: true', () => {
    const code = stripComments(TRAY);
    expect(code).toMatch(
      /nav\.navigate\('ShopProduct', \{\s*id: product\.id,\s*saved: true,\s*from: 'favorites',\s*source: 'favorites',\s*\}\)/,
    );
    // Ручка товара = тот же onPress: заявок, баллов и шторок у товара нет (§0).
    expect(stripComments(CARD)).toMatch(
      /const act = \(\): void =>\s*props\.kind === 'product' \? props\.onPress\(props\.product\) : props\.onRequest\(props\.item\);/,
    );
  });

  it('мусорка товара — DELETE /shop/products/{id}/favorite, строка уходит сразу', () => {
    const code = stripComments(TRAY);
    expect(code).toMatch(/unfavoriteProduct\(product\.id\)/);
    expect(code).toMatch(/dispatchUnseen\(\{ type: 'server', count \}\)/);
    expect(read('../api/shop.ts')).toMatch(
      /`\/shop\/products\/\$\{id\}\/favorite`, \{\s*method: 'DELETE',/,
    );
  });

  it('заявок и баллов у товара нет: строка товара не знает про request/points', () => {
    const code = stripComments(TRAY);
    // Ветка РЕНДЕРА, а не `rowKey`: `case 'savedProduct'` встречается в обоих свитчах.
    const at = code.lastIndexOf("case 'savedProduct':");
    const rowBlock = code.slice(at, code.indexOf("case 'missedHeader':", at));
    expect(rowBlock.length).toBeGreaterThan(0);
    expect(rowBlock).toMatch(/<FavoriteFeedCard/);
    expect(rowBlock).not.toMatch(/onRequest|requestItem|usePoints|price_points|SavedRow/);
  });
});

describe('карточка: товар против вещи', () => {
  const code = stripComments(CARD);

  it('пилюля цены графитом у товара, баллы розой у вещи', () => {
    expect(code).toMatch(/pill: \{ kind: 'price', label: priceLabel\(product\) \}/);
    expect(code).toMatch(/pill: \{ kind: 'points', label: pointsLabel\(item\.price_points\) \}/);
    expect(code).toMatch(/subject\.pill\.kind === 'price' && chromeStyles\.pricePill/);
  });

  it('магазин у товара — строка бренда над названием, как на карточке ленты (D-0.45)', () => {
    expect(code).toMatch(/store: product\.store,/);
    // D-0.47: слот фактов у товара занят ровно одной тихой меткой «уже в гардеробе» — теми же
    // словами и в том же чипе, что на карточке ленты (см. `lib/shopWardrobe`).
    expect(code).toMatch(/facts: productFactChips\(product\),/);
    // Тот же стиль строки, что в `CardChrome`; чипа магазина нет ни в каком виде.
    expect(code).toMatch(/<Text style=\{\[chromeStyles\.brand, band\.brand\]\} numberOfLines=\{1\}>\s*\{subject\.store\.name\}/);
    expect(code).toMatch(/subject\.store != null && styles\.titleRowUnderBrand/);
    expect(code).toMatch(/titleRowUnderBrand: \{ marginTop: -6 \}/);
    expect(code).not.toMatch(/StoreChip|storeChipStyle|logo_url/);
  });

  it('штамп «РАСПРОДАНО» по sold_out, ручка тогда гаснет', () => {
    expect(code).toMatch(/stamp: product\.sold_out \? SOLD_OUT_STAMP : null/);
    expect(code).toMatch(/cta: product\.sold_out \? null : 'Смотреть'/);
    expect(read('../lib/favoriteEntries.ts')).toMatch(/SOLD_OUT_STAMP = 'РАСПРОДАНО'/);
  });

  it('грамматика штампов D-147 общая с вещью: Unbounded 26, контур 4 белым, −11°, скрим 50 %', () => {
    expect(code).toMatch(/stampText: \{ fontFamily: font\.display, fontSize: 26/);
    expect(code).toMatch(/borderWidth: 4,\s*borderColor: 'rgba\(255,255,255,0\.92\)'/);
    expect(code).toMatch(/transform: \[\{ rotate: '-11deg' \}\]/);
    expect(code).toMatch(/backgroundColor: 'rgba\(0,0,0,0\.5\)'/);
  });

  it('мусорка одна на оба вида и от штампа не гаснет', () => {
    expect(code).toMatch(/onPress=\{remove\}/);
    expect(code.match(/styles\.trash\b/g) ?? []).toHaveLength(1);
    expect(code).toMatch(/const remove = \(\): void =>/);
  });

  it('чип «Дешевле на N ₽» без зачёркнутой цены (D-0.25)', () => {
    expect(code).toMatch(/priceDrop: priceDropLabel\(product\)/);
    expect(code).toMatch(/subject\.priceDrop != null \? \(/);
    expect(code).not.toMatch(/lineThrough|line-through|old_price|oldPrice/);
    expect(code).toMatch(/dropChip: \{[\s\S]*?backgroundColor: color\.accentTint/);
    expect(code).toMatch(/dropText: \{[\s\S]*?color: color\.accentDeep/);
  });

  it('у вещи всё как было: «Хочу забрать» только на available, изъяны и факты на месте', () => {
    expect(code).toMatch(/cta: item\.state === 'available' \? 'Хочу забрать' : null/);
    expect(code).toMatch(/const defects = defectChips\(item\.defect_flags \?\? \[\]\);/);
    expect(code).toMatch(/facts: \[sizeLabel, conditionText, neighborText\]/);
    // У товара изъянов не бывает: это не б/у.
    expect(code).toMatch(/defects: \[\],/);
  });
});

describe('телеметрия Shop (пробел §8: отправителя событий в коде не искали)', () => {
  // SRC = mobile/src/screens → три уровня вверх до корня монорепо.
  const BACKEND = join(SRC, '..', '..', '..', 'backend', 'app');
  const allowlist = readFileSync(join(BACKEND, 'services', 'analytics.py'), 'utf8');

  it('каждое client:shop_*, которое шлёт мобилка, есть в allowlist бэка', () => {
    const sources = [
      'shop/ShopFeedScreen.tsx',
      'shop/ShopStoreScreen.tsx',
      'shop/ShopProductScreen.tsx',
      'favorites/FavoritesTray.tsx',
    ].map((rel) => read(rel));
    const sent = new Set(
      sources.flatMap((s) => [...s.matchAll(/track\('(client:shop_[a-z_]+)'/g)].map((m) => m[1] as string)),
    );
    expect(sent.size).toBeGreaterThan(0);
    for (const name of sent) expect(allowlist).toContain(`"${name}"`);
  });

  it('allowlist Shop бэка не опередил мобилку молча (все три имени кто-то шлёт)', () => {
    // `client:shop_card_tap` новый бандл не шлёт (аналитика v2, волна 2: его место занял
    // `client:product_open`); в allowlist он остаётся ради старых бандлов, и замок о нём молчит.
    const declared = [...allowlist.matchAll(/"(client:shop_[a-z_]+)"/g)].map((m) => m[1] as string);
    expect(declared).toEqual(
      expect.arrayContaining([
        'client:shop_view',
        'client:shop_swipe_left',
        'client:shop_filter_applied',
      ]),
    );
  });
});
