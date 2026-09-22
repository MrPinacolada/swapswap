/**
 * D-0.47: TS-зеркало контракта «товар магазина в гардеробе» против Pydantic на бэке.
 *
 * Схемы бэка — источник правды (CLAUDE.md, «No shared package»), зеркало правится руками, и
 * разъезд имени или регистра ломает разбор МОЛЧА: `shopProduct` вместо `shop_product` не упадёт
 * нигде, просто цена в шторке исчезнет, а «Отдать даром» вернётся у вещи, которую отдать нельзя.
 * Приём тот же, что в `qaShopContract.test.ts`: читаем `.py` рядом в монорепо.
 *
 * Второй половиной — терпимость: новые поля НЕОБЯЗАТЕЛЬНЫ в зеркале, потому что OTA доезжает до
 * людей раньше деплоя бэка, и ни одна чистая функция шкафа не вправе на них рассчитывать.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  isFromShop,
  originPill,
  shopCount,
  wardrobeGiveMode,
  wardrobeOwnedTotal,
  wardrobeSubtitle,
} from '../../lib/wardrobeHome';
import type { WardrobeItem, WardrobeSourceType } from '../wardrobe';

const MOBILE_SRC = join(__dirname, '..', '..');
const BACKEND = join(__dirname, '..', '..', '..', '..', 'backend', 'app');

const readTs = (rel: string): string => readFileSync(join(MOBILE_SRC, rel), 'utf8');
const readPy = (rel: string): string => readFileSync(join(BACKEND, rel), 'utf8');

/** Поля Pydantic-класса: строки вида `    name: type` внутри тела класса. */
function pyFields(src: string, cls: string): string[] {
  const re = new RegExp(
    `^class ${cls}\\(([^)]*)\\):\\n([\\s\\S]*?)(?=^class |^[A-Za-z_]+ = |$(?![\\s\\S]))`,
    'm',
  );
  const m = re.exec(src);
  expect(m).not.toBeNull();
  return [...(m?.[2] ?? '').matchAll(/^ {4}([a-z_][a-z0-9_]*): /gm)].map((x) => x[1] as string);
}

/** Поля TS-интерфейса: `  name?: type;`. */
function tsFields(src: string, iface: string): string[] {
  const m = new RegExp(`export interface ${iface}[^{]*\\{([\\s\\S]*?)\\n\\}`, 'm').exec(src);
  expect(m).not.toBeNull();
  return [...(m?.[1] ?? '').matchAll(/^ {2}([a-z_][A-Za-z0-9_]*)\??: /gm)].map((x) => x[1] as string);
}

const backendPresent = existsSync(join(BACKEND, 'schemas', 'wardrobe.py'));
const describeIfBackend = backendPresent ? describe : describe.skip;

describeIfBackend('schemas/wardrobe.py ↔ types/wardrobe.ts', () => {
  const PY = readPy('schemas/wardrobe.py');
  const TS = readTs('types/wardrobe.ts');

  it('WardrobeShopProductRead → WardrobeShopProduct: поле в поле', () => {
    const back = pyFields(PY, 'WardrobeShopProductRead');
    const front = tsFields(TS, 'WardrobeShopProduct');
    expect(back).toEqual(['id', 'title', 'price', 'store_name', 'available']);
    for (const f of back) expect(front).toContain(f);
    for (const f of front) expect(back).toContain(f);
  });

  it('провенанс товара есть в зеркале вещи', () => {
    const back = pyFields(PY, 'WardrobeItemRead');
    const front = tsFields(TS, 'WardrobeItem');
    for (const f of ['source_type', 'shop_product_id', 'shop_product']) {
      expect(back).toContain(f);
      expect(front).toContain(f);
    }
  });

  it('shop_total есть и в энвелопе страницы, и в зеркале', () => {
    expect(pyFields(PY, 'WardrobeItemsPage')).toContain('shop_total');
    expect(tsFields(TS, 'WardrobePage')).toContain('shop_total');
  });

  it('WardrobeSourceType: значения PG-enum бэка = TS-союз, верхний регистр', () => {
    const enums = readPy('models/enums.py');
    const body =
      /class WardrobeSourceType\(enum\.StrEnum\):([\s\S]*?)\n\n\nclass /.exec(enums)?.[1] ?? '';
    const values = [...body.matchAll(/^ {4}([A-Z_]+) = "([A-Z_]+)"/gm)].map((m) => m[2] as string);
    expect(values).toEqual(['OWN', 'FEED_ITEM', 'SHOP_PRODUCT']);
    const union = /export type WardrobeSourceType =([^;]+);/.exec(TS)?.[1] ?? '';
    const tsValues = [...union.matchAll(/'([A-Z_]+)'/g)].map((m) => m[1] as string);
    expect(tsValues).toEqual(values);
  });

  it('отказ бэка на отдачу товара назван тем же кодом, по которому чинит клиент', () => {
    // Клиентский гард (`wardrobeGiveMode` → 'shop') снимает действие заранее; этот код — страховка
    // в `UploadItemScreen`, и переименование его на бэке обязано ронять тест, а не тихо вернуть
    // человеку общий диалог «Не получилось загрузить».
    expect(readPy('services/wardrobe_service.py')).toContain('"wardrobe_item_from_shop"');
    expect(readTs('screens/upload/UploadItemScreen.tsx')).toContain("'wardrobe_item_from_shop'");
  });
});

describe('зеркало терпимо к отсутствию новых полей (OTA впереди бэка)', () => {
  /** Вещь ровно в той форме, в какой её отдаёт бэк ДО D-0.47: ни одного нового поля. */
  const legacy: WardrobeItem = {
    id: 1,
    source_type: 'OWN',
    item_id: null,
    title: 'Джемпер',
    group_key: 'TOPS',
    custom_category_id: null,
    warmth: null,
    bg_status: 'DONE',
    display_mode: 'AUTO',
    has_cutout: true,
    photo: 'https://example/p.png',
    given_away: false,
  };

  it('старая строка компилируется и проходит через все чистые функции шкафа', () => {
    expect(legacy.shop_product_id).toBeUndefined();
    expect(legacy.shop_product).toBeUndefined();
    expect(isFromShop(legacy)).toBe(false);
    expect(originPill(legacy)).toBeNull();
    expect(wardrobeGiveMode(legacy)).toBe('give');
    expect(shopCount([legacy])).toBe(0);
  });

  it('страница без shop_total ведёт себя ровно как до фичи', () => {
    // `agg?.shop_total ?? shopCount(...)` на старом бэке даёт 0 — и подпись, и телеметрия остаются
    // прежними до единого символа.
    const shop = shopCount([legacy]);
    expect(wardrobeOwnedTotal(1, shop)).toBe(1);
    expect(wardrobeSubtitle(1, shop)).toBe('1 вещь');
  });

  it('товар магазина в зеркале описывается целиком', () => {
    const fromShop: WardrobeItem = {
      ...legacy,
      id: 2,
      source_type: 'SHOP_PRODUCT' satisfies WardrobeSourceType,
      shop_product_id: 77,
      shop_product: { id: 77, title: 'Пальто', price: 7999, store_name: "O'STIN", available: true },
    };
    expect(isFromShop(fromShop)).toBe(true);
    expect(originPill(fromShop)).toEqual({ label: 'Из магазина' });
    expect(wardrobeGiveMode(fromShop)).toBe('shop');
  });

  it('карточка товара уехала из каталога — вещь живёт дальше, без цены', () => {
    const orphan: WardrobeItem = {
      ...legacy,
      id: 3,
      source_type: 'SHOP_PRODUCT',
      shop_product_id: null,
      shop_product: null,
    };
    expect(wardrobeGiveMode(orphan)).toBe('shop');
    expect(originPill(orphan)).toEqual({ label: 'Из магазина' });
  });
});
