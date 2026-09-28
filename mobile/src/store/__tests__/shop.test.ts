/**
 * Стор SWAP Shop: счётчик на сердце и запись «ушла к магазину». Флаг `SHOP_FEED` выключен, и
 * это тоже проверяется: сетевые действия молчат, а чистая часть (редьюсер, запись возврата)
 * работает как есть.
 *
 * `react-native` подменён: `api/client` тянет стор связности с подпиской на AppState.
 */
jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
  Platform: { OS: 'ios', select: (s: { ios?: unknown; default?: unknown }) => s.ios ?? s.default },
}));

const getFavoritesUnseen = jest.fn(() => Promise.resolve(5));
const markFavoritesSeen = jest.fn(() => Promise.resolve());
jest.mock('../../api/shop', () => ({
  getFavoritesUnseen: () => getFavoritesUnseen(),
  markFavoritesSeen: () => markFavoritesSeen(),
}));

// eslint-disable-next-line import/first
import { SHOP_FEED } from '../../lib/shopFeed';
// eslint-disable-next-line import/first
import { useShop } from '../shop';

beforeEach(() => {
  useShop.setState({ unseenCount: 0, pendingReturn: null, outSeq: 0 });
  getFavoritesUnseen.mockClear();
  markFavoritesSeen.mockClear();
});

describe('счётчик на сердце (D-0.21)', () => {
  it('растёт на favorite и гаснет на seen', () => {
    useShop.getState().dispatchUnseen({ type: 'optimistic_add' });
    useShop.getState().dispatchUnseen({ type: 'server', count: 2 });
    expect(useShop.getState().unseenCount).toBe(2);
    useShop.getState().dispatchUnseen({ type: 'seen' });
    expect(useShop.getState().unseenCount).toBe(0);
  });

  it('с флагом (с 28.09) markSeen гасит локально и шлёт seen, refreshUnseen берёт число с сервера', async () => {
    if (!SHOP_FEED) return; // путь отката проверяет соседний тест
    useShop.setState({ unseenCount: 3 });
    useShop.getState().markSeen();
    expect(useShop.getState().unseenCount).toBe(0);
    expect(markFavoritesSeen).toHaveBeenCalledTimes(1);
    await useShop.getState().refreshUnseen();
    expect(getFavoritesUnseen).toHaveBeenCalledTimes(1);
  });

  // Путь отката: вернут `SHOP_FEED_RELEASE = false` — тест снова активен.
  (SHOP_FEED ? it.skip : it)('без флага markSeen и refreshUnseen в сеть не ходят', async () => {
    useShop.setState({ unseenCount: 3 });
    useShop.getState().markSeen();
    await useShop.getState().refreshUnseen();
    expect(markFavoritesSeen).not.toHaveBeenCalled();
    expect(getFavoritesUnseen).not.toHaveBeenCalled();
    // И счётчик не трогают: без Shop бейджу неоткуда взяться, но и врать «сбросили» незачем.
    expect(useShop.getState().unseenCount).toBe(3);
  });
});

describe('возврат с сайта магазина (кадр 9)', () => {
  it('noteOut запоминает товар и двигает outSeq; takeReturn отдаёт запись один раз', () => {
    useShop.getState().noteOut({ id: 7, title: 'Пальто', photo: 'https://cdn/a.jpg' });
    expect(useShop.getState().outSeq).toBe(1);
    expect(useShop.getState().takeReturn()).toEqual({ productId: 7, title: 'Пальто', photo: 'https://cdn/a.jpg' });
    expect(useShop.getState().takeReturn()).toBeNull();
  });

  it('второй уход перекрывает первый, а не копит очередь', () => {
    useShop.getState().noteOut({ id: 7, title: 'Пальто', photo: null });
    useShop.getState().noteOut({ id: 8, title: 'Свитер', photo: null });
    expect(useShop.getState().outSeq).toBe(2);
    expect(useShop.getState().takeReturn()?.productId).toBe(8);
  });
});
