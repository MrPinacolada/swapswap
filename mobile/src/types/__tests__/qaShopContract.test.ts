/**
 * QA sign-off ветки shop-feed, линия «Мобилка», п.4: TS-зеркало контракта Shop против Pydantic
 * на бэке. Схемы бэка — источник правды (CLAUDE.md, «No shared package»), зеркало правится
 * руками, и разъезд имени/регистра молча ломает разбор. Тест читает `.py` рядом в монорепо и
 * сверяет:
 *   - все поля Pydantic-классов Shop есть в TS-интерфейсах с тем же именем;
 *   - значения PG-enum `ShopProductStatus` совпадают с TS-союзом (верхний регистр);
 *   - `FeedPosition` / `Hint` литералы бэка = TS-литералы;
 *   - новые поля `UserRead` есть в `types/user.ts`;
 *   - `/favorites/unseen` → `{count}` и favorite → `{unseen_count}` оба читаются парсером;
 *   - терпимый парсер держит РЕАЛЬНУЮ форму ответа бэка (полный объект по схеме).
 *
 * `GET /favorites/all` (`FavoriteEntryRead` / `FavoriteProductRead`) в первой редакции этого
 * файла стоял `it.todo`: зеркала не было, экран 17 не был собран. С правкой дефекта QA-4 он
 * собран, зеркало в `types/favorite.ts`, и сверка тут же — рядом с остальным контрактом Shop.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { parseFavoriteEntries } from '../../lib/favoriteEntries';
import {
  parseProductCard,
  parseProductDetail,
  parseStoreRead,
  parseUnseenCount,
  SEARCH_HEADER,
} from '../../lib/shopApi';

const MOBILE_SRC = join(__dirname, '..', '..');
const BACKEND = join(__dirname, '..', '..', '..', '..', 'backend', 'app');

const readTs = (rel: string): string => readFileSync(join(MOBILE_SRC, rel), 'utf8');
const readPy = (rel: string): string => readFileSync(join(BACKEND, rel), 'utf8');

/** Поля Pydantic-класса: строки вида `    name: type` внутри тела класса (без методов). */
function pyFields(src: string, cls: string): string[] {
  const re = new RegExp(`^class ${cls}\\(([^)]*)\\):\\n([\\s\\S]*?)(?=^class |^[A-Za-z_]+ = |$(?![\\s\\S]))`, 'm');
  const m = re.exec(src);
  expect(m).not.toBeNull();
  const body = m?.[2] ?? '';
  return [...body.matchAll(/^ {4}([a-z_][a-z0-9_]*): /gm)].map((x) => x[1] as string);
}

/** Родитель Pydantic-класса (для наследуемых полей). */
function pyParent(src: string, cls: string): string | null {
  const m = new RegExp(`^class ${cls}\\(([A-Za-z_]+)\\):`, 'm').exec(src);
  const p = m?.[1] ?? null;
  return p && p !== 'BaseModel' ? p : null;
}

function pyAllFields(src: string, cls: string): string[] {
  const parent = pyParent(src, cls);
  return [...(parent ? pyAllFields(src, parent) : []), ...pyFields(src, cls)];
}

/** Поля TS-интерфейса (и `extends`-родителя в том же тексте): `  name?: type;`. */
function tsFields(src: string, name: string): string[] {
  const re = new RegExp(`export interface ${name}\\b\\s*(?:extends ([^{]+))?\\{([\\s\\S]*?)^\\}`, 'm');
  const m = re.exec(src);
  expect(m).not.toBeNull();
  const own = [...(m?.[2] ?? '').matchAll(/^ {2}([a-z_][a-z0-9_]*)\??: /gm)].map((x) => x[1] as string);
  const ext = (m?.[1] ?? '').trim();
  // `Omit<ShopProductCard, 'store'>` → родитель ShopProductCard (поле store переопределено ниже).
  const parent = /(?:Omit<)?([A-Z][A-Za-z]+)/.exec(ext)?.[1];
  return parent ? [...tsFields(src, parent), ...own] : own;
}

const backendPresent = existsSync(join(BACKEND, 'schemas', 'shop.py'));
const describeIfBackend = backendPresent ? describe : describe.skip;

describeIfBackend('schemas/shop.py ↔ types/shop.ts + types/shopApi.ts', () => {
  const PY = readPy('schemas/shop.py');
  const TS = readTs('types/shop.ts') + '\n' + readTs('types/shopApi.ts');

  it.each([
    ['ShopStoreBrief', 'ShopStoreBrief'],
    ['ShopPictureRead', 'ShopPicture'],
    ['ShopProductCard', 'ShopProductCard'],
    ['ShopSkuRead', 'ShopSku'],
    ['ShopProductAttrs', 'ShopProductAttrs'],
    ['ShopStoreDetailBrief', 'ShopStoreDetailBrief'],
    ['ShopProductDetail', 'ShopProductDetail'],
    ['ShopStoreRead', 'ShopStoreRead'],
    ['ShopFilterCategory', 'ShopFilterCategory'],
    ['ShopFilterSize', 'ShopFilterSize'],
    ['ShopFilterStore', 'ShopFilterStore'],
    ['ShopFilters', 'ShopFilters'],
    ['ShopFeedPage', 'ShopFeedPage'],
    ['ShopOutResponse', 'ShopOutResponse'],
    ['ShopFavoriteResponse', 'ShopFavoriteResponse'],
    ['ShopWardrobeResponse', 'ShopWardrobeResponse'],
  ])('%s → %s: каждое поле бэка есть в зеркале, лишних в зеркале нет', (py, ts) => {
    const back = pyAllFields(PY, py);
    const front = tsFields(TS, ts);
    expect(back.length).toBeGreaterThan(0);
    for (const f of back) expect(front).toContain(f);
    for (const f of front) expect(back).toContain(f);
  });

  it('ShopFilterOnly → ShopFilters.only: my_size («со скидкой» убран 25.09)', () => {
    expect(pyFields(PY, 'ShopFilterOnly')).toEqual(['my_size']);
    expect(TS).toMatch(/only: \{ my_size: boolean \}/);
  });

  it('ShopProductStatus: значения PG-enum бэка = TS-союз, верхний регистр', () => {
    const enums = readPy('models/enums.py');
    const body = /class ShopProductStatus\(enum\.StrEnum\):([\s\S]*?)\n\n\nclass /.exec(enums)?.[1] ?? '';
    const values = [...body.matchAll(/^ {4}([A-Z_]+) = "([A-Z_]+)"/gm)].map((m) => m[2] as string);
    expect(values).toEqual(['ACTIVE', 'UNMAPPED', 'HIDDEN', 'SOLD_OUT']);
    const union = /export type ShopProductStatus = ([^;]+);/.exec(readTs('types/shop.ts'))?.[1] ?? '';
    const tsValues = [...union.matchAll(/'([A-Z_]+)'/g)].map((m) => m[1] as string);
    expect(tsValues).toEqual(values);
    // Парсер принимает ровно эти значения (и на всякий случай приводит регистр).
    for (const v of values) {
      expect(parseProductCard({ status: v }).status).toBe(v);
      expect(parseProductCard({ status: v.toLowerCase() }).status).toBe(v);
    }
  });

  it('позиция ленты бэка (Literal main|kids) = ShopPosition; feed-position = ServerFeedPosition', () => {
    const shopApi = readPy('api/shop.py');
    expect(shopApi).toMatch(/^Position = Literal\["main", "kids"\]$/m);
    expect(readTs('types/shopApi.ts')).toMatch(/export type ShopPosition = 'main' \| 'kids';/);
    const user = readPy('schemas/user.py');
    expect(user).toMatch(/^FeedPosition = Literal\["main", "kids", "free"\]$/m);
    expect(pyFields(user, 'FeedPositionIn')).toEqual(['position']);
    expect(readTs('types/shopApi.ts')).toMatch(/export type ServerFeedPosition = 'main' \| 'kids' \| 'free';/);
    expect(readTs('api/users.ts')).toMatch(/body: JSON\.stringify\(\{ position \}\)/);
  });

  it('разовые подсказки: Hint бэка = UserHint', () => {
    const svc = readPy('services/onboarding_service.py');
    expect(svc).toMatch(/^Hint = Literal\["shop_switcher", "free_disc"\]$/m);
    expect(readTs('types/shopApi.ts')).toMatch(/export type UserHint = 'shop_switcher' \| 'free_disc';/);
    expect(readTs('api/users.ts')).toMatch(/`\/users\/me\/hints\/\$\{hint\}\/seen`/);
    expect(readPy('api/users.py')).toMatch(/"\/users\/me\/hints\/\{hint\}\/seen"/);
  });

  it('query-параметры /shop/feed: мобилка шлёт только те имена, что принимает роут', () => {
    const route = /async def feed\(([\s\S]*?)\) -> ShopFeedPage:/.exec(readPy('api/shop.py'))?.[1] ?? '';
    // Имя в query — alias, если он задан (`print_` на бэке принимает `print`: слово зарезервировано).
    const accepted = [...route.matchAll(/^\s+([a-z_]+): Annotated\[(.*)$/gm)].map(
      (m) => /alias="([a-z_]+)"/.exec(m[2] ?? '')?.[1] ?? m[1],
    );
    for (const p of ['position', 'cursor', 'limit', 'categories', 'sizes', 'price_max', 'stores', 'stages']) {
      expect(accepted).toContain(p);
    }
    // Текст запроса едет заголовком, не параметром URL (security 04.10, H-1): имя заголовка одно
    // на обе стороны, и `q` в строке запроса нет ни у бэка, ни у клиента.
    expect(accepted).not.toContain('q');
    const header = /^SEARCH_HEADER = "([A-Za-z-]+)"/m.exec(readPy('api/shop.py'))?.[1];
    expect(header).toBe(SEARCH_HEADER);
    expect(route).toMatch(/search_query: SearchHeader/);
    const build = readTs('lib/shopApi.ts');
    const sent = [...build.matchAll(/p\.(?:set|append)\('([a-z_]+)'/g)].map((m) => m[1]);
    // `scoped` — параметр только `/shop/filters` (поиск 02.10), в ленту не шлётся.
    for (const p of sent.filter((x) => x !== 'scoped')) expect(accepted).toContain(p);
    const filtersRoute = /async def filters\(([\s\S]*?)\) -> ShopFilters:/.exec(readPy('api/shop.py'))?.[1] ?? '';
    expect(filtersRoute).toMatch(/^\s+scoped: Annotated/m);
  });
});

describeIfBackend('schemas/favorite.py и schemas/user.py', () => {
  it('FavoritesUnseenRead.count и ShopFavoriteResponse.unseen_count — обе формы читает парсер', () => {
    expect(pyFields(readPy('schemas/favorite.py'), 'FavoritesUnseenRead')).toEqual(['count']);
    expect(pyFields(readPy('schemas/shop.py'), 'ShopFavoriteResponse')).toEqual(['unseen_count']);
    expect(parseUnseenCount({ count: 3 })).toBe(3);
    expect(parseUnseenCount({ unseen_count: 5 })).toBe(5);
    expect(readTs('api/shop.ts')).toMatch(/api<unknown>\('\/favorites\/unseen'\)\.then\(parseUnseenCount\)/);
    expect(readTs('api/shop.ts')).toMatch(/'\/favorites\/seen', \{ method: 'POST' \}/);
  });

  it('новые поля UserRead есть в types/user.ts', () => {
    const back = pyFields(readPy('schemas/user.py'), 'UserRead');
    const front = tsFields(readTs('types/user.ts'), 'User');
    for (const f of [
      'onboarding_required',
      'onboarding_existing',
      'onboarding_needs_city',
      'onboarding_facts',
      'hint_shop_switcher_seen',
      'hint_free_disc_seen',
      'feed_position',
    ]) {
      expect(back).toContain(f);
      expect(front).toContain(f);
    }
    expect(pyFields(readPy('schemas/user.py'), 'OnboardingFacts')).toEqual(['items', 'points', 'deals']);
    expect(tsFields(readTs('types/user.ts'), 'OnboardingFacts')).toEqual(['items', 'points', 'deals']);
  });

  // Зеркало появилось вместе с экраном 17 (дефект QA-4): `FavoriteEntryRead` /
  // `FavoriteProductRead` → `types/favorite.ts`.
  it('FavoriteEntryRead → FavoriteEntry: kind / saved_at / item / product', () => {
    const PY = readPy('schemas/favorite.py');
    const TS = readTs('types/favorite.ts') + '\n' + readTs('types/shop.ts');
    const back = pyAllFields(PY, 'FavoriteEntryRead');
    const front = tsFields(TS, 'FavoriteEntry');
    expect(back).toEqual(['kind', 'saved_at', 'item', 'product']);
    for (const f of back) expect(front).toContain(f);
    for (const f of front) expect(back).toContain(f);
    // `kind` — тот же литеральный союз, что `Literal["item", "product"]` бэка.
    expect(PY).toMatch(/kind: Literal\["item", "product"\]/);
    expect(readTs('types/favorite.ts')).toMatch(/kind: 'item' \| 'product';/);
  });

  it('FavoriteProductRead → FavoriteProduct: та же карточка плюс цена на момент сохранения', () => {
    const PY = readPy('schemas/favorite.py');
    const TS = readTs('types/favorite.ts') + '\n' + readTs('types/shop.ts');
    // Родитель живёт в ДРУГОМ файле (`schemas/shop.py`), поэтому наследование сверяем вручную:
    // `pyAllFields` рекурсию туда не уводит.
    expect(pyParent(PY, 'FavoriteProductRead')).toBe('ShopProductCard');
    expect(readTs('types/favorite.ts')).toMatch(
      /export interface FavoriteProduct extends ShopProductCard \{/,
    );
    const own = pyFields(PY, 'FavoriteProductRead');
    // Волна 2 (Шкаф «Из магазинов»): атомик для чипов групп и сколько образов с вещью.
    expect(own).toEqual(['saved_price', 'current_price', 'price_drop', 'sold_out', 'seen', 'category_key', 'looks_count']);
    const inherited = pyFields(readPy('schemas/shop.py'), 'ShopProductCard');
    const front = tsFields(TS, 'FavoriteProduct');
    for (const f of [...inherited, ...own]) expect(front).toContain(f);
    for (const f of front) expect([...inherited, ...own]).toContain(f);
  });

  it('терпимый разбор /favorites/all держит полную форму ответа бэка', () => {
    const card = {
      id: 11,
      title: 'Пальто',
      price: 7999,
      pictures: ['https://cdn/a.jpg'],
      pictures_meta: [
        { url: 'https://cdn/a.jpg', band_url: null, blurhash: null, w: null, h: null, band_h: null, crop: null, wardrobe: false },
      ],
      band_blur_url: null,
      store: { id: 3, name: 'магазин' },
      has_sizes: false,
      sizes_in_stock: [],
      photo_count: 1,
      status: 'SOLD_OUT',
      group_key: null,
      // D-0.47: метка «уже в гардеробе» приезжает и в сохранённых — карточка там та же.
      in_wardrobe: true,
      // 05.10: распроданное не примеряется, флаг приезжает false.
      tryon_available: false,
    };
    const rows = parseFavoriteEntries([
      {
        kind: 'product',
        saved_at: '2026-09-21T10:00:00Z',
        item: null,
        product: {
          ...card,
          saved_price: 8999,
          current_price: 7999,
          price_drop: 1000,
          sold_out: true,
          seen: false,
          category_key: 'OUTERWEAR_COAT',
          looks_count: 2,
        },
      },
    ]);
    expect(rows[0]?.product).toEqual({
      ...card,
      saved_price: 8999,
      current_price: 7999,
      price_drop: 1000,
      sold_out: true,
      seen: false,
      category_key: 'OUTERWEAR_COAT',
      looks_count: 2,
    });
  });
});

describe('терпимый парсер держит полный ответ по схеме бэка', () => {
  const card = {
    id: 11,
    title: 'Пальто',
    price: 7999,
    pictures: ['https://cdn/a.jpg', 'https://cdn/b.jpg'],
    pictures_meta: [
      { url: 'https://cdn/a.jpg', band_url: 'https://s3/a-band.png', blurhash: 'LEHV6nWB', w: 600, h: 800, band_h: 144, crop: null, wardrobe: false },
      { url: 'https://cdn/b.jpg', band_url: null, blurhash: null, w: null, h: null, band_h: null, crop: null, wardrobe: false },
    ],
    band_blur_url: 'https://s3/a-band.png',
    store: { id: 3, name: 'магазин' },
    has_sizes: true,
    sizes_in_stock: ['44', '46'],
    photo_count: 2,
    status: 'ACTIVE',
    group_key: 'OUTERWEAR',
    in_wardrobe: true,
    tryon_available: true,
  };

  it('ShopProductCard как есть', () => {
    expect(parseProductCard(card)).toEqual(card);
  });

  it('ShopProductDetail: skus/attrs/ad_mark_text/erid/destination_host/store с юрлицом', () => {
    const detail = {
      ...card,
      skus: [{ id: 1, size_label: '44', size: 'APPAREL_44', stock: 2, price: null }],
      vendor: null,
      attrs: { materials: ['шерсть 70 %'], season: 'осень', color: 'чёрный', colors: ['чёрный'] },
      description: null,
      ad_mark_text: 'Реклама · ООО Магазин',
      erid: '2VtzqxABC',
      store: { id: 3, name: 'магазин', legal_name: 'ООО Магазин', inn: '7700000000', site_url: 'https://shop.example', conditions_text: null },
      destination_host: 'shop.example',
      // Волна 2: «✓ Твой размер M есть» и сердце с сервера.
      my_size: { label: 'M' },
      saved: true,
    };
    expect(parseProductDetail(detail)).toEqual(detail);
  });

  it('ShopStoreRead: сетка + next_cursor', () => {
    const store = {
      id: 3,
      name: 'магазин',
      legal_name: null,
      inn: null,
      site_url: null,
      logo_wide_url: 'https://s3/shop/stores/3/logo-wide-abc.png',
      conditions_text: null,
      ad_mark_text: null,
      cities: ['Казань'],
      products_count: 1,
      items: [card],
      next_cursor: 'abc',
    };
    expect(parseStoreRead(store)).toEqual(store);
  });
});
