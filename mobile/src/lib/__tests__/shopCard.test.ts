/**
 * Карточка товара SWAP Shop (D-0.20, `lib/shopCard`, `types/shop`): хелперы, из которых
 * `CardChrome` собирает пилюлю цены, чип магазина, чип размеров и кадры; и что TS-тип
 * `ShopProductCard` зеркалит контракт спека §1.5 (ts-jest тайпчекает этот файл: пропавшее или
 * переименованное поле не скомпилируется).
 */

import { rubLabel } from '../format';
import {
  priceLabel,
  productBlurhashes,
  productPhotoCount,
  productPhotoUris,
  SIZES_SEPARATOR,
  sizesChipLabel,
  STORE_CHIP_LOGO,
  STORE_CHIP_LOGO_RADIUS,
  storeInitial,
} from '../shopCard';
import type { ShopPicture, ShopProductCard } from '../../types/shop';

const NBSP = ' ';
const NNBSP = ' ';

const picture = (n: number, over: Partial<ShopPicture> = {}): ShopPicture => ({
  src: `https://cdn.store/p${n}.jpg`,
  preview_url: `https://s3/shop/1/7/p${n}.jpg`,
  band_url: `https://s3/shop/1/7/p${n}-band.png`,
  blurhash: `LEHV6nWB2yk8pyo0adR*.7kCMdnj`,
  w: 1200,
  h: 1600,
  ...over,
});

/** Товар по контракту спека §1.5 — компилируется, значит поля на месте. */
const PRODUCT: ShopProductCard = {
  id: 7,
  title: 'Трикотажное платье миди из шерсти',
  price: 7999,
  pictures: [picture(0), picture(1), picture(2)],
  store: { id: 1, name: 'Second Friends', logo_url: null },
  has_sizes: true,
  sizes_in_stock: ['XS', 'S', 'M', 'L'],
  photo_count: 3,
  status: 'ACTIVE',
  group_key: 'DRESSES',
};

describe('тип ShopProductCard зеркалит контракт спека §1.5', () => {
  it('поля карточки — ровно те, что в спеке (плюс group_key для Try on)', () => {
    // `Record<keyof …, true>` — компилятор упадёт, если в типе появится поле не из списка или
    // пропадёт одно из перечисленных.
    const keys: Record<keyof ShopProductCard, true> = {
      id: true,
      title: true,
      price: true,
      pictures: true,
      store: true,
      has_sizes: true,
      sizes_in_stock: true,
      photo_count: true,
      status: true,
      group_key: true,
    };
    expect(Object.keys(keys).sort()).toEqual(Object.keys(PRODUCT).sort());
    const pic: Record<keyof ShopPicture, true> = {
      src: true,
      preview_url: true,
      band_url: true,
      blurhash: true,
      w: true,
      h: true,
      band_h: true,
    };
    expect(Object.keys(pic)).toContain('band_url');
  });

  it('зачёркнутой цены в контракте карточки нет (D-0.25)', () => {
    expect('old_price' in PRODUCT).toBe(false);
  });
});

describe('кадры товара', () => {
  it('адрес кадра — наше превью, а пока его нет — оригинал CDN магазина', () => {
    const pics = [picture(0), picture(1, { preview_url: null, band_url: null })];
    expect(productPhotoUris(pics)).toEqual(['https://s3/shop/1/7/p0.jpg', 'https://cdn.store/p1.jpg']);
  });

  it('blurhash по индексу кадра, пустой — null', () => {
    expect(productBlurhashes([picture(0), picture(1, { blurhash: null })])).toEqual([
      'LEHV6nWB2yk8pyo0adR*.7kCMdnj',
      null,
    ]);
  });

  it('чёрточек столько, сколько кадров можно пролистать; один кадр — чёрточек нет', () => {
    expect(productPhotoCount(PRODUCT)).toBe(3);
    expect(productPhotoCount({ pictures: [picture(0)] })).toBe(1);
    expect(productPhotoCount({ pictures: [] })).toBe(0);
  });
});

describe('чип размеров', () => {
  it('«S · M · L» через среднюю точку, без длинного тире', () => {
    expect(sizesChipLabel(PRODUCT)).toBe('XS · S · M · L');
    expect(SIZES_SEPARATOR).toBe(' · ');
    expect(sizesChipLabel(PRODUCT)).not.toMatch(/—/);
  });

  it('нет has_sizes (Zarina) или пустой список — чипа нет', () => {
    expect(sizesChipLabel({ has_sizes: false, sizes_in_stock: ['S'] })).toBeNull();
    expect(sizesChipLabel({ has_sizes: true, sizes_in_stock: [] })).toBeNull();
    expect(sizesChipLabel({ has_sizes: true, sizes_in_stock: ['', '  '] })).toBeNull();
  });

  it('ярлыки подрезаются, пустые выпадают', () => {
    expect(sizesChipLabel({ has_sizes: true, sizes_in_stock: [' 44 ', '', '46'] })).toBe('44 · 46');
  });
});

describe('чип магазина', () => {
  it('буква на месте логотипа — первая буква имени заглавной', () => {
    expect(storeInitial('Second Friends')).toBe('S');
    expect(storeInitial('зарина')).toBe('З');
    expect(storeInitial('  ')).toBe('?');
    expect(storeInitial(null)).toBe('?');
  });

  it('логотип — квадрат 20 со скруглением 6 (не круг аватара хозяйки)', () => {
    expect(STORE_CHIP_LOGO).toBe(20);
    expect(STORE_CHIP_LOGO_RADIUS).toBe(6);
  });
});

describe('пилюля цены', () => {
  it('только финальная цена, разряды узким неразрывным, перед ₽ неразрывный', () => {
    expect(priceLabel(PRODUCT)).toBe(`7${NNBSP}999${NBSP}₽`);
    expect(rubLabel(249)).toBe(`249${NBSP}₽`);
    expect(rubLabel(12990)).toBe(`12${NNBSP}990${NBSP}₽`);
    expect(rubLabel(1234567)).toBe(`1${NNBSP}234${NNBSP}567${NBSP}₽`);
    expect(rubLabel(0)).toBe(`0${NBSP}₽`);
  });

  it('копейки округляются, знак — минус, а не дефис', () => {
    expect(rubLabel(1999.6)).toBe(`2${NNBSP}000${NBSP}₽`);
    expect(rubLabel(-500)).toBe(`−500${NBSP}₽`);
  });
});
