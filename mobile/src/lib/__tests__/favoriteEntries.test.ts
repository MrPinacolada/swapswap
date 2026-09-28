/**
 * Единое избранное «вещи + товары» (D-0.36, экран 17). Закрывает пробел §8 QA-отчёта
 * 2026-09-21: «`/favorites/all` на мобилке: потребителя нет, контракт сверен только по
 * бэк-схеме». Теперь потребитель есть, и разбор ответа заперт здесь.
 *
 * Что проверяется: порядок сервера не переставляется, мусор выпадает строкой (а не роняет
 * список и не рисует пустую карточку), цена на момент сохранения и `price_drop` читаются
 * терпимо, конверт старого `/favorites` даёт ровно те же строки из одних вещей.
 */
import {
  entryItems,
  itemEntries,
  parseFavoriteEntries,
  parseFavoriteProduct,
  priceDropLabel,
} from '../favoriteEntries';
import { favoriteImportCandidates, favoriteImportRows, favoriteImportTaken } from '../wardrobe';
import type { FavoriteItem } from '../../types/favorite';

const card = {
  id: 11,
  title: 'Пальто',
  price: 7999,
  pictures: ['https://cdn/a.jpg'],
  pictures_meta: [
    { url: 'https://cdn/a.jpg', band_url: 'https://s3/a-band.png', blurhash: 'LEHV6nWB', w: 600, h: 800, band_h: 144 },
  ],
  band_blur_url: 'https://s3/a-band.png',
  store: { id: 3, name: 'магазин' },
  has_sizes: true,
  sizes_in_stock: ['44', '46'],
  photo_count: 1,
  status: 'ACTIVE',
  group_key: 'OUTERWEAR',
};

const product = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  ...card,
  saved_price: 8999,
  current_price: 7999,
  price_drop: 1000,
  sold_out: false,
  seen: true,
  ...over,
});

const item = (id: number): FavoriteItem =>
  ({
    item_id: id,
    title: `вещь ${id}`,
    photos: [],
    price_points: 9,
    condition: null,
    category_name: 'Верх',
    distance_bucket: 'own',
    state: 'available',
    has_precise_location: false,
    approx_lat: null,
    approx_lon: null,
    approx_radius_m: null,
    tryon_photo_ok: null,
    group_key: null,
    owner_id: null,
    owner_name: null,
    owner_avatar_url: null,
    owner_is_seed: false,
  }) as FavoriteItem;

describe('parseFavoriteProduct', () => {
  it('полная форма бэка читается поле-в-поле', () => {
    const p = parseFavoriteProduct(product());
    expect(p.id).toBe(11);
    expect(p.saved_price).toBe(8999);
    expect(p.current_price).toBe(7999);
    expect(p.price_drop).toBe(1000);
    expect(p.sold_out).toBe(false);
    expect(p.seen).toBe(true);
    // Карточка разбирается тем же парсером, что в ленте: полоса и blurhash на месте.
    expect(p.pictures_meta[0]?.band_url).toBe('https://s3/a-band.png');
    expect(p.status).toBe('ACTIVE');
  });

  it('цена не подорожала: неположительный price_drop = чипа нет (D-0.25)', () => {
    expect(parseFavoriteProduct(product({ price_drop: 0 })).price_drop).toBeNull();
    expect(parseFavoriteProduct(product({ price_drop: -300 })).price_drop).toBeNull();
    expect(parseFavoriteProduct(product({ price_drop: null })).price_drop).toBeNull();
  });

  it('старый бэк без цен на момент сохранения: обе цены = цена карточки, «просмотрен»', () => {
    const bare = { ...card };
    const p = parseFavoriteProduct(bare);
    expect(p.saved_price).toBe(7999);
    expect(p.current_price).toBe(7999);
    expect(p.price_drop).toBeNull();
    expect(p.sold_out).toBe(false);
    // `seen` без поля — true: «не просмотрен» зажёг бы счётчик на сердце без повода.
    expect(p.seen).toBe(true);
  });

  it('распроданный приходит статусом и флагом', () => {
    const p = parseFavoriteProduct(product({ sold_out: true, status: 'SOLD_OUT' }));
    expect(p.sold_out).toBe(true);
    expect(p.status).toBe('SOLD_OUT');
  });
});

describe('parseFavoriteEntries', () => {
  it('порядок сервера сохраняется, вещи и товары вперемешку', () => {
    const rows = parseFavoriteEntries([
      { kind: 'product', saved_at: '2026-09-21T10:00:00Z', product: product() },
      { kind: 'item', saved_at: '2026-09-20T10:00:00Z', item: item(5) },
      { kind: 'product', saved_at: '2026-09-19T10:00:00Z', product: product({ id: 12 }) },
    ]);
    expect(rows.map((r) => r.kind)).toEqual(['product', 'item', 'product']);
    expect(rows[0]?.product?.id).toBe(11);
    expect(rows[1]?.item?.item_id).toBe(5);
    expect(rows[0]?.saved_at).toBe('2026-09-21T10:00:00Z');
  });

  it('мусор выпадает строкой, остальной список живёт', () => {
    const rows = parseFavoriteEntries([
      { kind: 'item', saved_at: 'x', item: null },
      { kind: 'product', saved_at: 'x', product: null },
      { kind: 'коробка', saved_at: 'x' },
      { kind: 'item', saved_at: 'x', item: { title: 'без id' } },
      null,
      42,
      { kind: 'item', saved_at: 'x', item: item(7) },
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0]?.item?.item_id).toBe(7);
  });

  it('не массив (404-тело, объект ошибки) — пустой список, не бросок', () => {
    expect(parseFavoriteEntries(null)).toEqual([]);
    expect(parseFavoriteEntries({ error: 'not_found' })).toEqual([]);
    expect(parseFavoriteEntries('nope')).toEqual([]);
  });

  it('элемент без saved_at читается: порядок задаёт сервер, а не клиент', () => {
    const rows = parseFavoriteEntries([{ kind: 'item', item: item(1) }]);
    expect(rows[0]?.saved_at).toBe('');
  });
});

describe('конверт старого /favorites и выборка вещей', () => {
  it('itemEntries: те же вещи в том же порядке, товаров нет', () => {
    const rows = itemEntries([item(1), item(2)]);
    expect(rows.map((r) => r.kind)).toEqual(['item', 'item']);
    expect(rows.every((r) => r.product === null)).toBe(true);
    expect(rows.map((r) => r.item?.item_id)).toEqual([1, 2]);
  });

  it('entryItems: только вещи, порядок списка', () => {
    const rows = parseFavoriteEntries([
      { kind: 'product', saved_at: 'a', product: product() },
      { kind: 'item', saved_at: 'b', item: item(5) },
      { kind: 'item', saved_at: 'c', item: item(6) },
    ]);
    expect(entryItems(rows).map((i) => i.item_id)).toEqual([5, 6]);
    expect(entryItems(null)).toEqual([]);
  });
});

describe('чип «Дешевле на N ₽»', () => {
  it('только при снижении цены, неразрывные пробелы формата рублей', () => {
    expect(priceDropLabel({ price_drop: 1000 })).toBe('Дешевле на 1 000 ₽');
    expect(priceDropLabel({ price_drop: null })).toBeNull();
    expect(priceDropLabel({ price_drop: 0 })).toBeNull();
  });
});

/**
 * Владелец 28.09 после выката Shop: сохранённые товары не появлялись в гардеробе там, где
 * «добавить из избранного». Обе точки импорта теперь читают единое избранное через эти строки.
 */
describe('favoriteImportRows: вещи и товары для гардероба', () => {
  const rows = () =>
    favoriteImportRows(
      parseFavoriteEntries([
        { kind: 'product', product: product({ id: 11, in_wardrobe: false }) },
        { kind: 'item', item: { ...item(11), photos: ['https://s3/i.jpg'], in_wardrobe: true } },
        { kind: 'product', product: product({ id: 12, sold_out: true }) },
        { kind: 'product', product: product({ id: 13, status: 'HIDDEN' }) },
        { kind: 'product', product: product({ id: 14, in_wardrobe: true }) },
      ]),
    );

  it('товар и вещь с одинаковым id — разные строки; распроданное и снятое не предлагаем', () => {
    expect(rows().map((r) => r.key)).toEqual(['p:11', 'i:11', 'p:14']);
    expect(rows()[0]).toMatchObject({
      kind: 'product',
      id: 11,
      title: 'Пальто',
      photos: ['https://cdn/a.jpg'],
      state: 'available',
    });
  });

  it('уже лежащее в шкафу отсеивает общий фильтр импорта — и вещи, и товары', () => {
    expect(favoriteImportCandidates(rows()).map((r) => r.key)).toEqual(['p:11']);
    expect(favoriteImportTaken(rows()).map((r) => r.key)).toEqual(['i:11', 'p:14']);
  });
});
