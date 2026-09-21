/**
 * Сборка query колоды и терпимый разбор ответов SWAP Shop (`lib/shopApi`). Мобилка ездит OTA
 * отдельно от бэка: поле, которого сервер не прислал, обязано дать честный дефолт, а не
 * `undefined is not an object` посреди свайпа.
 */
import {
  buildShopFeedQuery,
  DEFAULT_PRICE_PRESETS,
  parseFeedPage,
  parseFilters,
  parseProductCard,
  parseProductDetail,
  parseStoreRead,
  parseUnseenCount,
  SHOP_FEED_PAGE_SIZE,
} from '../shopApi';

const rawCard = {
  id: 7,
  title: 'Пальто шерстяное оверсайз',
  price: 2490,
  pictures: ['https://cdn/a.jpg', 'https://cdn/b.jpg'],
  pictures_meta: [
    { url: 'https://cdn/a.jpg', band_url: 'https://s3/a-band.png', blurhash: 'LKO2', w: 800, h: 1000 },
    { url: 'https://cdn/b.jpg', band_url: null, blurhash: null, w: null, h: null },
  ],
  band_blur_url: 'https://s3/a-band.png',
  store: { id: 3, name: 'Магазин А', logo_url: null },
  has_sizes: true,
  sizes_in_stock: ['S', 'M'],
  photo_count: 2,
  status: 'active',
};

describe('buildShopFeedQuery', () => {
  it('минимум: позиция и лимит по умолчанию', () => {
    expect(buildShopFeedQuery({ position: 'main' })).toBe(`position=main&limit=${SHOP_FEED_PAGE_SIZE}`);
  });

  it('повторяемые параметры списками, пустое не шлём', () => {
    const q = buildShopFeedQuery({
      position: 'kids',
      cursor: 'abc',
      categories: ['DRESSES', 'JEANS'],
      sizes: ['APPAREL_44'],
      price_max: 5000,
      stores: [1, 2],
      discount: true,
    });
    const p = new URLSearchParams(q);
    expect(p.get('position')).toBe('kids');
    expect(p.get('cursor')).toBe('abc');
    expect(p.getAll('categories')).toEqual(['DRESSES', 'JEANS']);
    expect(p.getAll('sizes')).toEqual(['APPAREL_44']);
    expect(p.get('price_max')).toBe('5000');
    expect(p.getAll('stores')).toEqual(['1', '2']);
    expect(p.get('discount')).toBe('true');
  });

  it('пустой курсор, null-цена и выключенная скидка в строку не попадают', () => {
    const q = buildShopFeedQuery({ position: 'main', cursor: '', price_max: null, discount: false });
    expect(q).not.toMatch(/cursor|price_max|discount/);
  });
});

describe('parseProductCard', () => {
  it('переносит карточку как есть', () => {
    const c = parseProductCard(rawCard);
    expect(c).toEqual(rawCard);
  });

  it('без pictures_meta — по пустому мета на кадр, индексы совпадают с pictures', () => {
    const c = parseProductCard({ ...rawCard, pictures_meta: undefined, band_blur_url: undefined });
    expect(c.pictures_meta).toHaveLength(2);
    expect(c.pictures_meta[1]).toEqual({ url: 'https://cdn/b.jpg', band_url: null, blurhash: null, w: null, h: null });
    expect(c.band_blur_url).toBeNull();
  });

  it('band_blur_url без поля берётся из первого мета', () => {
    const c = parseProductCard({ ...rawCard, band_blur_url: undefined });
    expect(c.band_blur_url).toBe('https://s3/a-band.png');
  });

  it('photo_count без поля = число кадров; незнакомый статус читается как active', () => {
    const c = parseProductCard({ ...rawCard, photo_count: undefined, status: 'WAT' });
    expect(c.photo_count).toBe(2);
    expect(c.status).toBe('active');
  });

  it('мусор вместо списков не роняет: пустые массивы и пустой магазин', () => {
    const c = parseProductCard({ id: '9', title: 5, pictures: 'x', sizes_in_stock: null, store: null });
    expect(c.id).toBe(0);
    expect(c.title).toBe('');
    expect(c.pictures).toEqual([]);
    expect(c.sizes_in_stock).toEqual([]);
    expect(c.store).toEqual({ id: 0, name: '', logo_url: null });
    expect(c.has_sizes).toBe(false);
  });
});

describe('parseFeedPage / parseProductDetail / parseStoreRead / parseFilters', () => {
  it('страница: items + next_cursor, null = конец', () => {
    expect(parseFeedPage({ items: [rawCard], next_cursor: null })).toEqual({
      items: [rawCard],
      next_cursor: null,
    });
    expect(parseFeedPage({})).toEqual({ items: [], next_cursor: null });
  });

  it('карточка товара: SKU, атрибуты, пометка, магазин с юрлицом', () => {
    const d = parseProductDetail({
      ...rawCard,
      skus: [{ id: 1, size_label: '44', size: 'APPAREL_44', stock: 2, price: null }, { nope: true }],
      vendor: 'Vendor',
      attrs: { materials: ['Шерсть 70 %', 'полиэстер 30 %'], season: 'осень', color: null },
      ad_mark_text: 'Реклама · ООО «А»',
      erid: 'ERID-1',
      store: { id: 3, name: 'Магазин А', legal_name: 'ООО «А»', inn: '7700000001' },
      destination_host: 'a-shop.ru',
    });
    expect(d.skus).toEqual([{ id: 1, size_label: '44', size: 'APPAREL_44', stock: 2, price: null }]);
    expect(d.attrs).toEqual({ materials: ['Шерсть 70 %', 'полиэстер 30 %'], season: 'осень', color: null });
    expect(d.store.legal_name).toBe('ООО «А»');
    expect(d.store.site_url).toBeNull();
    expect(d.destination_host).toBe('a-shop.ru');
  });

  it('магазин: счётчик товаров без поля = длина сетки', () => {
    const s = parseStoreRead({ id: 3, name: 'Магазин А', items: [rawCard, { ...rawCard, id: 8 }] });
    expect(s.products_count).toBe(2);
    expect(s.cities).toEqual([]);
    expect(s.next_cursor).toBeNull();
  });

  it('фильтры: пресеты цены по умолчанию, когда сервер их не прислал', () => {
    const f = parseFilters({
      categories: [{ key: 'DRESSES', name: 'Платья', count: 12 }, { name: 'без ключа' }],
      sizes: [{ key: 'APPAREL_44', label: '44', count: 3 }],
      stores: [{ id: 3, name: 'Магазин А', count: 15 }],
      only: { discount: true },
    });
    expect(f.categories).toEqual([{ key: 'DRESSES', name: 'Платья', count: 12 }]);
    expect(f.price_presets).toEqual([...DEFAULT_PRICE_PRESETS]);
    expect(f.only).toEqual({ discount: true, my_size: false });
  });
});

describe('parseUnseenCount', () => {
  it('читает обе формы ответа и не уходит ниже нуля', () => {
    expect(parseUnseenCount({ unseen_count: 3 })).toBe(3);
    expect(parseUnseenCount({ count: 2 })).toBe(2);
    expect(parseUnseenCount({ count: -1 })).toBe(0);
    expect(parseUnseenCount(null)).toBe(0);
  });
});
