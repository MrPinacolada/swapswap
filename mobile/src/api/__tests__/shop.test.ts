/**
 * Ручки SWAP Shop (`api/shop`): какие пути и методы уходят в сеть и как читается ответ. Сеть
 * подменена `fetch`-моком, как в `client.test.ts`; `react-native` — заглушкой (стор связности
 * подписывается на AppState).
 */
jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
  Platform: { OS: 'ios', select: (s: { ios?: unknown; default?: unknown }) => s.ios ?? s.default },
}));

// eslint-disable-next-line import/first
import {
  addProductToWardrobe,
  favoriteProduct,
  getFavoritesUnseen,
  getShopFeed,
  getShopFilters,
  getShopProduct,
  getShopStore,
  markFavoritesSeen,
  productOut,
  skipProduct,
  unfavoriteProduct,
} from '../shop';

type Call = { url: string; init: RequestInit };
const calls: Call[] = [];

const reply = (status: number, body: unknown) => ({
  ok: status >= 200 && status < 300,
  status,
  statusText: 'x',
  headers: { get: () => (body === undefined ? null : 'application/json') },
  text: async () => (body === undefined ? '' : JSON.stringify(body)),
});

function mockFetch(status: number, body?: unknown): void {
  (globalThis as unknown as { fetch: unknown }).fetch = jest.fn((url: string, init: RequestInit) => {
    calls.push({ url, init });
    return Promise.resolve(reply(status, body));
  });
}

const path = (c: Call): string => c.url.replace(/^https?:\/\/[^/]+/, '');

beforeEach(() => {
  calls.length = 0;
});

describe('колода и карточка', () => {
  it('getShopFeed: GET /shop/feed с позицией и фильтрами, ответ разбирается терпимо', async () => {
    mockFetch(200, { items: [{ id: 1, title: 'Пальто', price: 2490, pictures: [], store: { id: 3, name: 'А' } }] });
    const page = await getShopFeed({ position: 'kids', categories: ['DRESSES'], price_max: 5000, discount: true });
    const p = new URL(calls[0]!.url);
    expect(p.pathname).toBe('/shop/feed');
    expect(p.searchParams.get('position')).toBe('kids');
    expect(p.searchParams.getAll('categories')).toEqual(['DRESSES']);
    expect(p.searchParams.get('price_max')).toBe('5000');
    expect(p.searchParams.get('discount')).toBe('true');
    expect(page.items[0]).toMatchObject({ id: 1, pictures_meta: [], sizes_in_stock: [], photo_count: 0 });
    expect(page.next_cursor).toBeNull();
  });

  it('getShopProduct / getShopStore / getShopFilters: пути', async () => {
    mockFetch(200, { id: 7, title: 'x', price: 1, pictures: [], store: { id: 3, name: 'А' }, skus: [] });
    await getShopProduct(7);
    mockFetch(200, { id: 3, name: 'А', items: [] });
    await getShopStore(3, 'c2');
    await getShopStore(3);
    mockFetch(200, {});
    await getShopFilters('main');
    expect(calls.map(path)).toEqual([
      '/shop/products/7',
      '/shop/stores/3?cursor=c2',
      '/shop/stores/3',
      '/shop/filters?position=main',
    ]);
  });
});

describe('сохранить / скрыть / уйти', () => {
  it('favorite: POST и DELETE на один путь, в ответе счётчик непросмотренного', async () => {
    mockFetch(200, { unseen_count: 4 });
    expect(await favoriteProduct(7)).toBe(4);
    mockFetch(200, { unseen_count: 3 });
    expect(await unfavoriteProduct(7)).toBe(3);
    expect(calls.map((c) => `${c.init.method} ${path(c)}`)).toEqual([
      'POST /shop/products/7/favorite',
      'DELETE /shop/products/7/favorite',
    ]);
  });

  it('skip: POST 204 без тела', async () => {
    mockFetch(204);
    await expect(skipProduct(7)).resolves.toBeUndefined();
    expect(`${calls[0]!.init.method} ${path(calls[0]!)}`).toBe('POST /shop/products/7/skip');
  });

  it('S-LOG: сердце, снятие сердца и скип несут довесок сигналов в теле; без него тела нет', async () => {
    const signals = {
      interaction_id: 'abcdefgh-1',
      dwell_ms: 1800,
      photo_views: 2,
      zoomed: false,
      position: 4,
      session_seq: 9,
      explore: true,
    };
    mockFetch(200, { unseen_count: 1 });
    await favoriteProduct(7, signals);
    await unfavoriteProduct(7, signals);
    mockFetch(204);
    await skipProduct(7, signals);
    for (const c of calls) expect(JSON.parse(String(c.init.body))).toEqual(signals);

    calls.length = 0;
    await skipProduct(7);
    expect(calls[0]!.init.body).toBeUndefined(); // старый клиент и старый бэк — как было
  });

  it('M14: скип под фильтром несёт filtered рядом с сигналами; без флага ключа нет', async () => {
    mockFetch(204);
    await skipProduct(7, { interaction_id: 'abcdefgh-3', position: 2 }, true);
    expect(JSON.parse(String(calls[0]!.init.body))).toEqual({
      interaction_id: 'abcdefgh-3',
      position: 2,
      filtered: true,
    });
    calls.length = 0;
    await skipProduct(7, undefined, false);
    expect(JSON.parse(String(calls[0]!.init.body))).toEqual({ filtered: false });
    calls.length = 0;
    await skipProduct(7, { position: 1 });
    expect(JSON.parse(String(calls[0]!.init.body))).toEqual({ position: 1 });
  });

  it('S-LOG: «в гардероб» складывает entry и сигналы в одно тело', async () => {
    mockFetch(200, { in_wardrobe: true, wardrobe_item_id: 5 });
    await addProductToWardrobe(7, 'feed', { interaction_id: 'abcdefgh-2', position: 1 });
    expect(JSON.parse(String(calls[0]!.init.body))).toEqual({
      entry: 'feed',
      interaction_id: 'abcdefgh-2',
      position: 1,
    });
    calls.length = 0;
    await addProductToWardrobe(7);
    expect(calls[0]!.init.body).toBeUndefined();
  });

  it('колода отдаёт пометки ε-пинов отдельно от карточки', async () => {
    mockFetch(200, { items: [{ id: 1, explore: true, pictures: [], store: { id: 1, name: 'А' } }] });
    const page = await getShopFeed({ position: 'main' });
    expect(page.explore.get(1)).toBe(true);
    expect('explore' in page.items[0]!).toBe(false); // зеркало схемы карточки не тронуто
  });

  it('out: POST с sku_id (или null) → партнёрская ссылка', async () => {
    mockFetch(200, { url: 'https://ad.example/g/?subid=abc' });
    const { url } = await productOut(7, 12);
    expect(url).toBe('https://ad.example/g/?subid=abc');
    expect(JSON.parse(String(calls[0]!.init.body))).toEqual({ sku_id: 12 });
    await productOut(7);
    expect(JSON.parse(String(calls[1]!.init.body))).toEqual({ sku_id: null });
  });
});

describe('счётчик на сердце', () => {
  it('GET /favorites/unseen → число; POST /favorites/seen → 204', async () => {
    mockFetch(200, { count: 2 });
    expect(await getFavoritesUnseen()).toBe(2);
    mockFetch(204);
    await expect(markFavoritesSeen()).resolves.toBeUndefined();
    expect(calls.map((c) => `${c.init.method ?? 'GET'} ${path(c)}`)).toEqual([
      'GET /favorites/unseen',
      'POST /favorites/seen',
    ]);
  });
});
