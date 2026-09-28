/**
 * Серверная позиция ленты (спек §1.5) в сторе `feedMode`: порт записи и перенос ответа
 * `/users/me`. Правило источника правды: локальное значение до ответа и после него, сервер
 * перекрывает только диск и только пока ленту не трогали в этой сессии.
 */
const disk = new Map<string, string>();
let hydrate: () => void = () => undefined;

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    // Гидрация диска отдаётся под контроль теста: `hydrate()` доставляет ответ, когда нужно.
    getItem: (k: string) =>
      new Promise<string | null>((resolve) => {
        const prev = hydrate;
        hydrate = () => {
          prev();
          resolve(disk.get(k) ?? null);
        };
      }),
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

// eslint-disable-next-line import/first
import { SHOP_FEED } from '../../lib/shopFeed';
// eslint-disable-next-line import/first
import {
  applyServerFeedPosition,
  installFeedPositionWriter,
  resetFeedPositionTouchedForTests,
  useFeedMode,
} from '../feedMode';

const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  resetFeedPositionTouchedForTests();
  useFeedMode.setState({ feedPosition: 'free', kids: false });
  disk.clear();
  installFeedPositionWriter(null);
});

describe('запись на сервер через порт', () => {
  it('реальная смена ленты уходит в порт; повтор той же позиции — нет', () => {
    const write = jest.fn();
    installFeedPositionWriter(write);
    useFeedMode.getState().setFeedPosition('kids');
    useFeedMode.getState().setFeedPosition('kids');
    expect(write).toHaveBeenCalledTimes(1);
    expect(write).toHaveBeenCalledWith('kids');
  });

  it('setKids(false) на не-Kids позиции порт не дёргает (шторка шлёт его с каждым применением)', () => {
    const write = jest.fn();
    installFeedPositionWriter(write);
    useFeedMode.getState().setKids(false);
    expect(write).not.toHaveBeenCalled();
  });

  it('без порта смена ленты живёт только на диске', () => {
    useFeedMode.getState().setFeedPosition('kids');
    expect(disk.get('swap.feedMode.position')).toBe('kids');
  });
});

describe('ответ сервера', () => {
  it('перекрывает диск, пока ленту не трогали, и сам пишется на диск', () => {
    applyServerFeedPosition('kids');
    expect(useFeedMode.getState()).toMatchObject({ feedPosition: 'kids', kids: true });
    expect(disk.get('swap.feedMode.position')).toBe('kids');
    expect(disk.get('swap.feedMode.kids')).toBe('1');
  });

  it('не перекрывает выбор человека в этой сессии', () => {
    useFeedMode.getState().setFeedPosition('kids');
    applyServerFeedPosition('free');
    expect(useFeedMode.getState().feedPosition).toBe('kids');
  });

  it('чужое значение сворачивается нормализацией; main с флагом (с 28.09) проходит как есть', () => {
    applyServerFeedPosition('main');
    expect(useFeedMode.getState().feedPosition).toBe(SHOP_FEED ? 'main' : 'free');
    applyServerFeedPosition('kids');
    applyServerFeedPosition('WAT');
    // незнакомое → дефолт: Shop с флагом, Даром без него
    expect(useFeedMode.getState().feedPosition).toBe(SHOP_FEED ? 'main' : 'free');
    applyServerFeedPosition(null); // «поля нет» — ничего не меняем
    expect(useFeedMode.getState().feedPosition).toBe(SHOP_FEED ? 'main' : 'free');
  });

  it('поздняя гидрация диска не откатывает ответ сервера', async () => {
    disk.set('swap.feedMode.position', 'free');
    applyServerFeedPosition('kids');
    hydrate(); // диск отвечает после сервера
    await flush();
    expect(useFeedMode.getState().feedPosition).toBe('kids');
  });
});
