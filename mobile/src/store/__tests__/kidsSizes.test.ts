/**
 * M7: «Холодный старт сохраняет рост» (приёмка плана ленты 25.09). Стор пишет выбор на диск,
 * новый процесс (сброс модулей) читает его обратно; шторка и экран засевают слайдеры из стора.
 */
const disk = new Map<string, string>();

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(disk.get(k) ?? null),
    setItem: (k: string, v: string) => {
      disk.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      disk.delete(k);
      return Promise.resolve();
    },
  },
}));

import { readFileSync } from 'node:fs'; // eslint-disable-line import/first
import { join } from 'node:path'; // eslint-disable-line import/first

type Store = typeof import('../kidsSizes');

/** «Запуск приложения»: свежий модуль стора, диск тот же. */
async function coldStart(): Promise<Store> {
  jest.resetModules();
  const mod = await import('../kidsSizes');
  await new Promise((r) => setImmediate(r)); // гидрация с диска
  return mod;
}

beforeEach(() => disk.clear());

it('рост, выбранный в прошлой сессии, встаёт на холодном старте', async () => {
  const first = await coldStart();
  first.useKidsSizes.getState().remember(['KH_104', 'KH_110']);

  const second = await coldStart();
  expect(second.useKidsSizes.getState()).toMatchObject({
    sizes: ['KH_104', 'KH_110'],
    hydrated: true,
  });
});

it('«любой» после выбора стирает прежний рост', async () => {
  const s = await coldStart();
  s.useKidsSizes.getState().remember(['KH_98']);
  s.useKidsSizes.getState().remember([]);
  expect((await coldStart()).useKidsSizes.getState().sizes).toEqual([]);
});

it('выбор до ответа диска не перетирается поздней гидрацией', async () => {
  disk.set('swap.feed.kidsSizes', JSON.stringify(['KH_92']));
  jest.resetModules();
  const mod = await import('../kidsSizes');
  mod.useKidsSizes.getState().remember(['KH_116']);
  await new Promise((r) => setImmediate(r));
  expect(mod.useKidsSizes.getState().sizes).toEqual(['KH_116']);
});

describe('проводка между режимами', () => {
  const src = (rel: string): string => readFileSync(join(__dirname, '..', '..', rel), 'utf8');
  const FEED = src('screens/feed/FeedScreen.tsx');
  const SHEET = src('components/feed/FeedFilterSheet.tsx');

  it('вход в детскую ленту — с прошлым ростом, применение в детском — запоминается', () => {
    expect(FEED).toMatch(/setFilterSizes\(next === 'kids' \? useKidsSizes\.getState\(\)\.sizes : \[\]\)/);
    expect(FEED).toMatch(/if \(kidsNext\) useKidsSizes\.getState\(\)\.remember\(sizes\)/);
    expect(FEED).toMatch(/useFeedMode\.getState\(\)\.kids \? useKidsSizes\.getState\(\)\.sizes : \[\]/);
  });

  it('поздняя гидрация ЛЮБОГО из двух (рост или позиция kids) засевает рост один раз за вход', () => {
    // Раньше засев висел на подписке «рост прочитан»: если позиция `kids` приезжала позже
    // (гидрация feedMode, /users/me), рост на холодном старте терялся.
    expect(FEED).toMatch(/if \(kidsSeeded\.current \|\| !useKidsSizes\.getState\(\)\.hydrated\) return;/);
    expect(FEED).toMatch(/const offSizes = useKidsSizes\.subscribe\(seed\);\s*const offMode = useFeedMode\.subscribe\(seed\);/);
  });

  it('шторка засевает слайдеры памятью, когда в ней включают детское', () => {
    expect(SHEET).toMatch(/setKidsRanges\(next \? rangesFromSizes\(sizeScales, kidsSizesMemory \?\? \[\]\) : \{\}\)/);
  });
});
