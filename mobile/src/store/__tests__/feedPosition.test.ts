/**
 * Позиция ленты (D-0.26) и производный `kids`. Замок на две вещи разом: (1) с выключенным
 * `SHOP_FEED` стор ведёт себя ровно как прежний булевый `kids` — две позиции, `main` недоступен,
 * прежние потребители (`telemetry`, `UploadItemScreen`, `MyItemsScreen`) читают `kids` как
 * раньше; (2) с флагом дефолт `main`, а `kids === (feedPosition === 'kids')` держится в любой
 * ветке. Флаг — константа, поэтому «с флагом» проверяется через чистые хелперы с явным
 * параметром, а «без флага» — через живой стор.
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

// Импорт ПОСЛЕ мока: feedMode.ts читает AsyncStorage прямо на загрузке модуля.
// eslint-disable-next-line import/first
import {
  barLayout,
  barSlotCount,
  defaultFeedPosition,
  FEED_POSITIONS,
  feedHeader,
  feedPositionFromStorage,
  normalizeFeedPosition,
  SHOP_FEED,
} from '../../lib/shopFeed';
// eslint-disable-next-line import/first
import { useFeedMode } from '../feedMode';

const KEY = 'swap.feedMode.kids';
const POSITION_KEY = 'swap.feedMode.position';
const flush = () => new Promise((r) => setImmediate(r));

beforeEach(() => {
  disk.clear();
  useFeedMode.setState({ feedPosition: 'free', kids: false });
});

// С 28.09 `SHOP_FEED_RELEASE` поднят (выкат Shop). Проверки «прод без Shop» ниже сторожат ОТКАТ:
// вернут `false` в lib/shopFeed — и они снова обязаны пройти как есть. При поднятом флаге они
// пропускаются: проверять поведение без Shop на бандле с Shop нечего.
const describeOff = SHOP_FEED ? describe.skip : describe;

describe('флаг', () => {
  it('поднят 28.09 (выкат Shop)', () => {
    expect(SHOP_FEED).toBe(true);
  });
});

describe('живой стор с флагом (с 28.09)', () => {
  it('дефолт — Shop, kids выключен', () => {
    expect(defaultFeedPosition()).toBe('main');
    expect(normalizeFeedPosition('nope')).toBe('main');
  });

  it('main — полноценная третья позиция, не сворачивается в free', async () => {
    useFeedMode.getState().setFeedPosition('main');
    expect(useFeedMode.getState()).toMatchObject({ feedPosition: 'main', kids: false });
    await flush();
    expect(disk.get(POSITION_KEY)).toBe('main');
    expect(disk.get(KEY)).toBe('0');
  });

  it('setKids(false) уводит из Kids в Даром, а с Shop и Даром ничего не делает', () => {
    useFeedMode.getState().setKids(true);
    useFeedMode.getState().setKids(false);
    expect(useFeedMode.getState().feedPosition).toBe('free');
    useFeedMode.getState().setFeedPosition('main');
    useFeedMode.getState().setKids(false);
    expect(useFeedMode.getState().feedPosition).toBe('main');
  });
});

describeOff('стор без флага (путь отката)', () => {
  it('стартует с общей ленты, kids выключен', () => {
    expect(defaultFeedPosition()).toBe('free');
    expect(useFeedMode.getState().kids).toBe(false);
  });

  it('setKids(true) → kids и позиция kids, оба ключа на диске', async () => {
    useFeedMode.getState().setKids(true);
    expect(useFeedMode.getState().kids).toBe(true);
    expect(useFeedMode.getState().feedPosition).toBe('kids');
    await flush();
    expect(disk.get(KEY)).toBe('1');
    expect(disk.get(POSITION_KEY)).toBe('kids');
  });

  it('setKids(false) возвращает в общую ленту', async () => {
    useFeedMode.getState().setKids(true);
    useFeedMode.getState().setKids(false);
    expect(useFeedMode.getState().kids).toBe(false);
    expect(useFeedMode.getState().feedPosition).toBe('free');
    await flush();
    expect(disk.get(KEY)).toBe('0');
    expect(disk.get(POSITION_KEY)).toBe('free');
  });

  it('kids всегда производное от позиции', () => {
    for (const p of FEED_POSITIONS) {
      useFeedMode.getState().setFeedPosition(p);
      const s = useFeedMode.getState();
      expect(s.kids).toBe(s.feedPosition === 'kids');
    }
  });

  it('main недоступен: сворачивается в free, а не остаётся третьей позицией', () => {
    useFeedMode.getState().setFeedPosition('main');
    expect(useFeedMode.getState().feedPosition).toBe('free');
    expect(useFeedMode.getState().kids).toBe(false);
  });
});

describe('гидрация с диска', () => {
  it('установка со старым ключом kids=1 просыпается в Kids (позиции на диске ещё нет)', () => {
    expect(feedPositionFromStorage(null, '1', false)).toBe('kids');
    expect(feedPositionFromStorage(null, '0', false)).toBe('free');
    expect(feedPositionFromStorage(null, null, false)).toBe('free');
  });

  it('позиция на диске главнее старого ключа', () => {
    expect(feedPositionFromStorage('free', '1', false)).toBe('free');
    expect(feedPositionFromStorage('kids', '0', false)).toBe('kids');
  });

  it('откат OTA: main на диске без флага читается как free', () => {
    // Флаг включили, человек ушёл в Shop, флаг выключили — на диске `main`, а ленты Shop нет.
    expect(feedPositionFromStorage('main', '0', false)).toBe('free');
    expect(feedPositionFromStorage('main', '0', true)).toBe('main');
  });

  it('живой стор догоняет старый ключ на старте', async () => {
    disk.set(KEY, '1');
    let fresh: typeof useFeedMode | undefined;
    jest.isolateModules(() => {
      // Свежий экземпляр модуля: гидрация идёт на его загрузке, поэтому `import` наверху не годится.
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      fresh = (require('../feedMode') as typeof import('../feedMode')).useFeedMode;
    });
    await flush();
    expect(fresh?.getState().feedPosition).toBe('kids');
    expect(fresh?.getState().kids).toBe(true);
  });

  it('переключение до ответа диска не перекрывается гидрацией', async () => {
    disk.set(POSITION_KEY, 'free');
    let fresh: typeof useFeedMode | undefined;
    jest.isolateModules(() => {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      fresh = (require('../feedMode') as typeof import('../feedMode')).useFeedMode;
    });
    fresh?.getState().setFeedPosition('kids');
    await flush();
    expect(fresh?.getState().feedPosition).toBe('kids');
  });
});

describe('с флагом (чистые хелперы с явным shopFeed=true)', () => {
  it('дефолт — Shop', () => {
    expect(defaultFeedPosition(true)).toBe('main');
    expect(normalizeFeedPosition(undefined, true)).toBe('main');
    expect(normalizeFeedPosition('чушь', true)).toBe('main');
  });

  it('все три позиции проходят как есть', () => {
    for (const p of FEED_POSITIONS) expect(normalizeFeedPosition(p, true)).toBe(p);
  });

  it('порядок позиций = порядок строк шторки: Shop, Kids, Даром', () => {
    expect(FEED_POSITIONS).toEqual(['main', 'kids', 'free']);
  });
});

describe('шапка ленты', () => {
  it('без флага ровно то, что сегодня: «Лента», а в Kids вордмарк вместо заголовка', () => {
    expect(feedHeader('free', false)).toEqual({ title: 'Лента', accessory: 'none' });
    expect(feedHeader('kids', false)).toEqual({ title: undefined, accessory: 'kids' });
    // `main` без флага не бывает, но и на нём шапка не может выдать «Shop».
    expect(feedHeader('main', false)).toEqual({ title: 'Лента', accessory: 'none' });
  });

  it('с флагом имя ленты само заголовок у всех трёх', () => {
    for (const p of FEED_POSITIONS) {
      expect(feedHeader(p, true)).toEqual({ title: undefined, accessory: 'layer' });
    }
  });
});

describe('бар', () => {
  it('без флага — пять слотов и диск при любой позиции', () => {
    for (const p of FEED_POSITIONS) {
      const layout = barLayout(p, false);
      expect(layout).toEqual({ giveSlot: true, disc: true });
      expect(barSlotCount(5, layout)).toBe(5);
    }
  });

  it('с флагом на Shop и Kids четыре слота и нет диска, в Даром пять и диск', () => {
    expect(barLayout('main', true)).toEqual({ giveSlot: false, disc: false });
    expect(barLayout('kids', true)).toEqual({ giveSlot: false, disc: false });
    expect(barLayout('free', true)).toEqual({ giveSlot: true, disc: true });
    expect(barSlotCount(5, barLayout('main', true))).toBe(4);
    expect(barSlotCount(5, barLayout('free', true))).toBe(5);
  });
});
