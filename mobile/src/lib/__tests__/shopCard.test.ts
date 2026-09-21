/**
 * Карточка товара SWAP Shop (D-0.20, `lib/shopCard`, `types/shop`): хелперы, из которых
 * `CardChrome` собирает пилюлю цены, чип магазина, чип размеров и кадры (и которыми же сетка
 * магазина и экран товара берут кадры и ключ ресайкла); и что TS-тип `ShopProductCard` зеркалит
 * контракт `backend/app/schemas/shop.py` (ts-jest тайпчекает этот файл: пропавшее или
 * переименованное поле не скомпилируется).
 */

import { rubLabel } from '../format';
import { photoRecyclingKey } from '../photoPager';
import {
  priceLabel,
  productBlurhashes,
  productPhotoCount,
  productPhotoUris,
  productPicture,
  productRecyclingKey,
  SIZES_SEPARATOR,
  sizesChipLabel,
  STORE_CHIP_LOGO,
  STORE_CHIP_LOGO_RADIUS,
  storeInitial,
} from '../shopCard';
import type { ShopPicture, ShopProductCard } from '../../types/shop';

/** Неразрывный и узкий неразрывный пробелы — escape-ами, чтобы редактор их не «починил». */
const NBSP = ' ';
const NNBSP = ' ';

const picture = (n: number, over: Partial<ShopPicture> = {}): ShopPicture => ({
  url: `https://s3/shop/1/7/p${n}.jpg`,
  band_url: `https://s3/shop/1/7/p${n}-band.png`,
  blurhash: `LEHV6nWB2yk8pyo0adR*.7kCMdnj`,
  w: 1200,
  h: 1600,
  band_h: 384,
  ...over,
});

const META = [picture(0), picture(1), picture(2)];

/** Товар по контракту `ShopProductCard` бэка — компилируется, значит поля на месте. */
const PRODUCT: ShopProductCard = {
  id: 7,
  title: 'Трикотажное платье миди из шерсти',
  price: 7999,
  pictures: META.map((p) => p.url),
  pictures_meta: META,
  band_blur_url: META[0]!.band_url,
  store: { id: 1, name: 'Second Friends', logo_url: null },
  has_sizes: true,
  sizes_in_stock: ['XS', 'S', 'M', 'L'],
  photo_count: 3,
  status: 'ACTIVE',
  group_key: 'DRESSES',
};

describe('тип ShopProductCard зеркалит schemas/shop.py', () => {
  it('поля карточки — ровно те, что у бэка', () => {
    // `Record<keyof …, true>` — компилятор упадёт, если в типе появится поле не из списка или
    // пропадёт одно из перечисленных.
    const keys: Record<keyof ShopProductCard, true> = {
      id: true,
      title: true,
      price: true,
      pictures: true,
      pictures_meta: true,
      band_blur_url: true,
      store: true,
      has_sizes: true,
      sizes_in_stock: true,
      photo_count: true,
      status: true,
      group_key: true,
    };
    expect(Object.keys(keys).sort()).toEqual(Object.keys(PRODUCT).sort());
    const pic: Record<keyof ShopPicture, true> = {
      url: true,
      band_url: true,
      blurhash: true,
      w: true,
      h: true,
      band_h: true,
    };
    expect(Object.keys(pic)).toContain('band_url');
  });

  it('pictures — адреса, pictures_meta — мета тех же кадров по индексу', () => {
    expect(PRODUCT.pictures).toEqual(PRODUCT.pictures_meta.map((p) => p.url));
  });

  it('зачёркнутой цены в контракте карточки нет (D-0.25)', () => {
    expect('old_price' in PRODUCT).toBe(false);
  });

  it('статус — PG-enum бэка, верхним регистром', () => {
    const statuses: ShopProductCard['status'][] = ['ACTIVE', 'UNMAPPED', 'HIDDEN', 'SOLD_OUT'];
    expect(statuses).toHaveLength(4);
  });
});

describe('кадры товара', () => {
  it('адреса кадров — `pictures` как отдал бэк (превью из S3 или оригинал CDN до воркера)', () => {
    expect(productPhotoUris(PRODUCT)).toBe(PRODUCT.pictures);
    expect(productPhotoUris({ pictures: ['https://cdn.store/p1.jpg'] })).toEqual(['https://cdn.store/p1.jpg']);
  });

  it('blurhash по индексу кадра из меты; пустой или без меты — null', () => {
    expect(productBlurhashes({ ...PRODUCT, pictures_meta: [picture(0), picture(1, { blurhash: null })] })).toEqual([
      'LEHV6nWB2yk8pyo0adR*.7kCMdnj',
      null,
      null,
    ]);
    expect(productBlurhashes({ ...PRODUCT, pictures_meta: [] })).toEqual([null, null, null]);
  });

  it('мета кадра для стекла — та же ссылка при том же индексе (мемо плана стекла), нет — null', () => {
    expect(productPicture(PRODUCT, 1)).toBe(META[1]);
    expect(productPicture(PRODUCT, 7)).toBeNull();
    expect(productPicture({ ...PRODUCT, pictures_meta: [] }, 0)).toBeNull();
  });

  it('чёрточек — photo_count бэка; без него по кадрам; один кадр — чёрточек нет', () => {
    expect(productPhotoCount(PRODUCT)).toBe(3);
    expect(productPhotoCount({ pictures: PRODUCT.pictures, photo_count: 0 })).toBe(3);
    expect(productPhotoCount({ pictures: [PRODUCT.pictures[0]!], photo_count: 1 })).toBe(1);
    expect(productPhotoCount({ pictures: [], photo_count: 0 })).toBe(0);
  });

  it('ключ ресайкла — тот же, что у карточки, в своём пространстве имён (не пересекается с вещью)', () => {
    expect(productRecyclingKey(42)).toBe(photoRecyclingKey(42, 'shop'));
    expect(productRecyclingKey(42)).not.toBe(photoRecyclingKey(42));
  });
});

describe('чип размеров', () => {
  it('«S · M · L» через среднюю точку, без длинного тире', () => {
    expect(sizesChipLabel(PRODUCT)).toBe('XS · S · M · L');
    expect(SIZES_SEPARATOR).toBe(' · ');
    expect(sizesChipLabel(PRODUCT)).not.toMatch(/—/);
  });

  it('нет has_sizes (Zarina) или пустой список (всё распродано) — чипа нет', () => {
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
