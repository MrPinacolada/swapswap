/**
 * Сборка query колоды и терпимый разбор ответов SWAP Shop (`lib/shopApi`). Мобилка ездит OTA
 * отдельно от бэка: поле, которого сервер не прислал, обязано дать честный дефолт, а не
 * `undefined is not an object` посреди свайпа.
 */
import {
  buildShopFeedQuery,
  buildShopFiltersQuery,
  DEFAULT_PRICE_PRESETS,
  parseFeedPage,
  parseFilters,
  parseProductCard,
  parseProductDetail,
  parseStoreRead,
  parseUnseenCount,
  parseWardrobeToggle,
  SEARCH_HEADER,
  searchHeaders,
  SHOP_FEED_PAGE_SIZE,
} from '../shopApi';

const rawCard = {
  id: 7,
  title: 'Пальто шерстяное оверсайз',
  price: 2490,
  pictures: ['https://cdn/a.jpg', 'https://cdn/b.jpg'],
  pictures_meta: [
    {
      url: 'https://cdn/a.jpg',
      band_url: 'https://s3/a-band.png',
      blurhash: 'LKO2',
      w: 800,
      h: 1000,
      band_h: 240,
      crop: [0.21, 0.036, 0.79, 0.964],
      wardrobe: true,
    },
    { url: 'https://cdn/b.jpg', band_url: null, blurhash: null, w: null, h: null, band_h: null, crop: null, wardrobe: false },
  ],
  band_blur_url: 'https://s3/a-band.png',
  store: { id: 3, name: 'Магазин А' },
  has_sizes: true,
  sizes_in_stock: ['S', 'M'],
  photo_count: 2,
  status: 'ACTIVE',
  group_key: 'OUTERWEAR',
  in_wardrobe: false,
  tryon_available: false,
};

describe('buildShopFeedQuery', () => {
  it('минимум: позиция, лимит по умолчанию и параметр стадий', () => {
    // `stages=true` шлёт только эта версия приложения (гейты 04.10, блокер B1): прежние поле
    // `boundary` не читают, и без параметра сервер стадий ослабления не включает.
    expect(buildShopFeedQuery({ position: 'main' })).toBe(
      `position=main&limit=${SHOP_FEED_PAGE_SIZE}&stages=true`,
    );
  });

  it('режим «В твоём направлении» (волна 3) — параметр style только когда включён', () => {
    expect(new URLSearchParams(buildShopFeedQuery({ position: 'main', style: true })).get('style')).toBe(
      'true',
    );
    expect(new URLSearchParams(buildShopFeedQuery({ position: 'main', style: false })).has('style')).toBe(
      false,
    );
  });

  it('«В духе знака» — параметр sign только когда включён', () => {
    expect(new URLSearchParams(buildShopFeedQuery({ position: 'main', sign: true })).get('sign')).toBe('true');
    expect(new URLSearchParams(buildShopFeedQuery({ position: 'main' })).has('sign')).toBe(false);
  });

  it('текст запроса едет заголовком, не в URL (security 04.10, H-1)', () => {
    const scope = { colors: ['BLUE'], print: ['PRINT'], q: 'с карманами' };
    const feed = buildShopFeedQuery({ position: 'main', ...scope });
    const filters = buildShopFiltersQuery('main', scope);
    for (const url of [feed, filters]) {
      expect(new URLSearchParams(url).has('q')).toBe(false);
      expect(decodeURIComponent(url)).not.toContain('карман');
      expect(new URLSearchParams(url).getAll('colors')).toEqual(['BLUE']);
    }
    // Словарь стадий не просит: это параметр ленты.
    expect(new URLSearchParams(filters).has('stages')).toBe(false);
    expect(new URLSearchParams(filters).get('scoped')).toBe('true');
    // Заголовок ASCII (percent-encoded), пустой текст — без заголовка вовсе.
    expect(searchHeaders(' с карманами ')).toEqual({ [SEARCH_HEADER]: encodeURIComponent('с карманами') });
    expect(searchHeaders(' с карманами ')[SEARCH_HEADER]).toMatch(/^[\x20-\x7e]+$/);
    expect(searchHeaders('   ')).toEqual({});
    expect(searchHeaders(null)).toEqual({});
  });

  it('повторяемые параметры списками, пустое не шлём', () => {
    const q = buildShopFeedQuery({
      position: 'kids',
      cursor: 'abc',
      categories: ['DRESSES', 'JEANS'],
      sizes: ['APPAREL_44'],
      price_max: 5000,
      stores: [1, 2],
    });
    const p = new URLSearchParams(q);
    expect(p.get('position')).toBe('kids');
    expect(p.get('cursor')).toBe('abc');
    expect(p.getAll('categories')).toEqual(['DRESSES', 'JEANS']);
    expect(p.getAll('sizes')).toEqual(['APPAREL_44']);
    expect(p.get('price_max')).toBe('5000');
    expect(p.getAll('stores')).toEqual(['1', '2']);
    // Фильтра «со скидкой» нет (владелец 25.09): параметра в запросе не бывает.
    expect(p.has('discount')).toBe(false);
  });

  it('пустой курсор и null-цена в строку не попадают', () => {
    const q = buildShopFeedQuery({ position: 'main', cursor: '', price_max: null });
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
    expect(c.pictures_meta[1]).toEqual({
      url: 'https://cdn/b.jpg',
      band_url: null,
      blurhash: null,
      w: null,
      h: null,
      band_h: null,
      crop: null,
      wardrobe: false,
    });
    expect(c.band_blur_url).toBeNull();
  });

  it('band_blur_url без поля берётся из первого мета', () => {
    const c = parseProductCard({ ...rawCard, band_blur_url: undefined });
    expect(c.band_blur_url).toBe('https://s3/a-band.png');
  });

  it('band_h меты — высота серверной полосы в px превью, без поля null', () => {
    expect(parseProductCard(rawCard).pictures_meta[0]?.band_h).toBe(240);
    const c = parseProductCard({ ...rawCard, pictures_meta: [{ url: 'https://cdn/a.jpg' }, { url: 'https://cdn/b.jpg' }] });
    expect(c.pictures_meta[0]?.band_h).toBeNull();
  });

  it('статус — PG-enum верхним регистром; строчное приводится, незнакомое читается как ACTIVE', () => {
    expect(parseProductCard({ ...rawCard, status: 'SOLD_OUT' }).status).toBe('SOLD_OUT');
    expect(parseProductCard({ ...rawCard, status: 'sold_out' }).status).toBe('SOLD_OUT');
    expect(parseProductCard({ ...rawCard, status: 'WAT' }).status).toBe('ACTIVE');
    expect(parseProductCard({ ...rawCard, status: undefined }).status).toBe('ACTIVE');
  });

  it('photo_count без поля = число кадров', () => {
    const c = parseProductCard({ ...rawCard, photo_count: undefined });
    expect(c.photo_count).toBe(2);
  });

  it('in_wardrobe (D-0.47): читается булевым, без поля и при мусоре — false', () => {
    // Терпимость тут не вежливость, а направление вранья: «не в гардеробе» у добавленного товара
    // предложит добавить второй раз (ручка идемпотентна), а обратное спрячет действие насовсем.
    expect(parseProductCard({ ...rawCard, in_wardrobe: true }).in_wardrobe).toBe(true);
    expect(parseProductCard({ ...rawCard, in_wardrobe: undefined }).in_wardrobe).toBe(false);
    expect(parseProductCard({ ...rawCard, in_wardrobe: 'true' }).in_wardrobe).toBe(false);
    expect(parseProductCard({ ...rawCard, in_wardrobe: 1 }).in_wardrobe).toBe(false);
    // Карточка целиком без поля (бэк старее OTA) разбирается и не роняет ленту.
    expect(parseProductCard({ id: 1 }).in_wardrobe).toBe(false);
  });

  it('tryon_available (05.10): пилюлю «Try on» у товара включает только явное true с сервера', () => {
    // Бэк старее OTA поля не шлёт и товар не примеряет: «нет» здесь правда. Мусор тоже «нет»,
    // иначе пилюля пообещала бы примерку, в которой сервер откажет.
    expect(parseProductCard({ ...rawCard, tryon_available: true }).tryon_available).toBe(true);
    expect(parseProductCard({ ...rawCard, tryon_available: undefined }).tryon_available).toBe(false);
    expect(parseProductCard({ ...rawCard, tryon_available: 'true' }).tryon_available).toBe(false);
    expect(parseProductCard({ id: 1 }).tryon_available).toBe(false);
  });

  it('group_key едет в карточку (гейт «Try on»), без поля null', () => {
    expect(parseProductCard(rawCard).group_key).toBe('OUTERWEAR');
    expect(parseProductCard({ ...rawCard, group_key: undefined }).group_key).toBeNull();
    expect(parseProductCard({ ...rawCard, group_key: null }).group_key).toBeNull();
  });

  it('мусор вместо списков не роняет: пустые массивы и пустой магазин', () => {
    const c = parseProductCard({ id: '9', title: 5, pictures: 'x', sizes_in_stock: null, store: null });
    expect(c.id).toBe(0);
    expect(c.title).toBe('');
    expect(c.pictures).toEqual([]);
    expect(c.sizes_in_stock).toEqual([]);
    expect(c.store).toEqual({ id: 0, name: '' });
    expect(c.has_sizes).toBe(false);
    expect(c.group_key).toBeNull();
  });
});

describe('parseFeedPage / parseProductDetail / parseStoreRead / parseFilters', () => {
  it('страница: items + next_cursor, null = конец; поля поиска от старого бэка по умолчанию', () => {
    expect(parseFeedPage({ items: [rawCard], next_cursor: null })).toEqual({
      items: [rawCard],
      next_cursor: null,
      total: null,
      stage: 0,
      boundary: null,
      title: null,
    });
    expect(parseFeedPage({})).toEqual({ items: [], next_cursor: null, total: null, stage: 0, boundary: null, title: null });
    // «Похожие» (13ж): заголовок сервера как есть, пустой — null.
    expect(parseFeedPage({ items: [], title: 'Похожие на это платье' }).title).toBe('Похожие на это платье');
    expect(parseFeedPage({ items: [], title: '' }).title).toBeNull();
  });

  it('страница поиска (02.10): «нашлось», стадия и граница; чужой чип в границе отбрасывается', () => {
    const p = parseFeedPage({
      items: [],
      next_cursor: 'c',
      total: 12,
      stage: 1,
      boundary: { dropped: ['print', 'nope'], next_count: 466 },
    });
    expect(p.total).toBe(12);
    expect(p.stage).toBe(1);
    expect(p.boundary).toEqual({ dropped: ['print'], next_count: 466 });
    // Граница из одних незнакомых чипов — не граница.
    expect(parseFeedPage({ boundary: { dropped: ['nope'], next_count: 3 } }).boundary).toBeNull();
  });

  it('карточка товара: SKU, атрибуты, пометка, магазин с юрлицом', () => {
    const d = parseProductDetail({
      ...rawCard,
      skus: [{ id: 1, size_label: '44', size: 'APPAREL_44', stock: 2, price: null }, { nope: true }],
      vendor: 'Vendor',
      attrs: {
        materials: ['Шерсть 70 %', 'полиэстер 30 %'],
        season: 'осень',
        color: null,
        colors: ['Черный', 'Серый'],
      },
      description: 'Кружево гипюр\nДлина миди',
      ad_mark_text: 'Реклама · ООО «А»',
      erid: 'ERID-1',
      store: { id: 3, name: 'Магазин А', legal_name: 'ООО «А»', inn: '7700000001' },
      destination_host: 'a-shop.ru',
    });
    expect(d.skus).toEqual([{ id: 1, size_label: '44', size: 'APPAREL_44', stock: 2, price: null }]);
    expect(d.attrs).toEqual({
      materials: ['Шерсть 70 %', 'полиэстер 30 %'],
      season: 'осень',
      color: null,
      colors: ['Черный', 'Серый'],
    });
    // Описание отдают не все магазины: нет поля — null, блока на экране нет (D-0.38).
    expect(d.description).toBe('Кружево гипюр\nДлина миди');
    expect(parseProductDetail({ ...rawCard, skus: [] }).description).toBeNull();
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
      categories: [
        { key: 'DRESSES', name: 'Платья', count: 12, group_key: 'DRESSES' },
        { name: 'без ключа' },
      ],
      sizes: [{ key: 'APPAREL_44', label: '44', count: 3 }],
      stores: [{ id: 3, name: 'Магазин А', count: 15 }],
      only: { discount: true }, // старый бэк ещё шлёт — клиент игнорирует
    });
    expect(f.categories).toEqual([
      { key: 'DRESSES', name: 'Платья', count: 12, group_key: 'DRESSES' },
    ]);
    expect(f.price_presets).toEqual([...DEFAULT_PRICE_PRESETS]);
    expect(f.only).toEqual({ my_size: false });
  });

  it('фильтры: ответ бэка без `group_key` читается как «группы нет», а не падает', () => {
    // OTA доезжает раньше деплоя бэка — тогда строки групп просто не соберутся, и блок
    // «Что ищем» выродится в плоский список атомиков. Терять категории при этом нельзя.
    const f = parseFilters({ categories: [{ key: 'DRESSES', name: 'Платья', count: 12 }] });
    expect(f.categories).toEqual([
      { key: 'DRESSES', name: 'Платья', count: 12, group_key: null },
    ]);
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

describe('parseWardrobeToggle (D-0.47)', () => {
  it('переносит состояние и id вещи', () => {
    expect(parseWardrobeToggle({ in_wardrobe: true, wardrobe_item_id: 42 })).toEqual({
      in_wardrobe: true,
      wardrobe_item_id: 42,
    });
    expect(parseWardrobeToggle({ in_wardrobe: false, wardrobe_item_id: null })).toEqual({
      in_wardrobe: false,
      wardrobe_item_id: null,
    });
  });

  it('пустое тело и мусор читаются как «не в гардеробе», а не падают', () => {
    expect(parseWardrobeToggle({})).toEqual({ in_wardrobe: false, wardrobe_item_id: null });
    expect(parseWardrobeToggle(null)).toEqual({ in_wardrobe: false, wardrobe_item_id: null });
    expect(parseWardrobeToggle({ in_wardrobe: 'yes', wardrobe_item_id: 'x' })).toEqual({
      in_wardrobe: false,
      wardrobe_item_id: null,
    });
  });
});
