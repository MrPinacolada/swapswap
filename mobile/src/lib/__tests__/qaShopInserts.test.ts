/**
 * QA 05.10: вставки колоды Shop (просьба, дуэль, образ) на краях — сессии, повторные запросы,
 * застрявший слот. Тесты с `.failing` фиксируют найденные дефекты: когда починят, `.failing`
 * упадёт — тогда его снять.
 */
/* eslint-disable import/first -- jest.mock поднимается выше импортов */
const mockGetShopLookCard = jest.fn();
const mockGetShopDuel = jest.fn();
const mockUnfavorite = jest.fn();

jest.mock('../../api/shop', () => ({
  getShopLookCard: (...a: unknown[]) => mockGetShopLookCard(...a),
  getShopDuel: (...a: unknown[]) => mockGetShopDuel(...a),
  unfavoriteProduct: (...a: unknown[]) => mockUnfavorite(...a),
}));
jest.mock('../telemetry', () => ({ track: jest.fn() }));
jest.mock('../wardrobe', () => ({ WARDROBE_ENABLED: true }));
jest.mock('../../store/shop', () => ({
  useShop: { getState: () => ({ dispatchUnseen: jest.fn() }) },
}));
jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => null),
  setItemAsync: jest.fn(async () => undefined),
}));
jest.mock('../pushNative', () => ({ pushNativeAvailable: true }));
jest.mock('../registerForPush', () => ({ getPushPermission: jest.fn(async () => 'undetermined') }));

import { useShopDuel } from '../../store/shopDuel';
import { LOOK_AFTER_CARDS, useShopLook } from '../../store/shopLook';
import { useShopPushAsk } from '../../store/shopPushAsk';
import type { ShopProductCard } from '../../types/shop';

const flush = () => new Promise((r) => setImmediate(r));
const product = (id: number) => ({ id, price: 3000, title: `p${id}` }) as unknown as ShopProductCard;
const ctx = (at = 10) => ({
  swipedAt: () => at,
  lastInsert: () => null,
  placed: jest.fn(),
  canPlace: () => true,
});

beforeEach(() => {
  jest.clearAllMocks();
  useShopLook.setState({ swipes: 0, lastSwipeAt: 0, shownThisSession: false, loading: false, now: false, slot: null });
  useShopDuel.setState({ shown: 0, skipsInRow: 0, fresh: [], loading: false, session: 0, slot: null });
  useShopPushAsk.setState({
    record: { step: 0, pauseUntil: 0, cycle: 0 },
    permission: 'undetermined',
    supported: true,
    hearts: 0,
    lastHeartAt: 0,
    askedThisSession: false,
    pending: null,
  });
});

describe('карточка образа: запрос к серверу', () => {
  // Сервер ответил «собрать нечего» (null) — до конца сессии ходить за карточкой незачем.
  // Сейчас `shownThisSession` ставится только при успехе, и с 8-го свайпа запрос уходит на
  // КАЖДЫЙ свайп: подборщик на 60 вариантов + погода + рейт-лимит `look_card` → 429.
  it('null от сервера не повторяется на каждом следующем свайпе', async () => {
    mockGetShopLookCard.mockResolvedValue(null);
    for (let i = 0; i < LOOK_AFTER_CARDS + 5; i += 1) {
      useShopLook.getState().noteSwipe(ctx());
      await flush();
    }
    expect(mockGetShopLookCard).toHaveBeenCalledTimes(1);
  });

  it('до 8-го свайпа запроса нет, на 8-м — один', async () => {
    mockGetShopLookCard.mockResolvedValue(null);
    for (let i = 0; i < LOOK_AFTER_CARDS - 1; i += 1) useShopLook.getState().noteSwipe(ctx());
    expect(mockGetShopLookCard).not.toHaveBeenCalled();
    useShopLook.getState().noteSwipe(ctx());
    await flush();
    expect(mockGetShopLookCard).toHaveBeenCalledTimes(1);
  });
});

describe('дуэль: слот переживает сессию', () => {
  // Слот, который так и не показали (колода перечиталась / кончилась раньше его индекса),
  // остаётся в сторе: новая сессия (hearts === 1) его не снимает, и дуэлей больше не будет до
  // перезапуска приложения.
  it('новая сессия снимает непоказанный слот прошлой', async () => {
    mockGetShopDuel.mockResolvedValue({ left: product(1), right: product(2) });
    for (let h = 1; h <= 5; h += 1) useShopDuel.getState().noteHeart(product(100 + h), h, false, ctx());
    await flush();
    expect(useShopDuel.getState().slot).not.toBeNull();
    // Новая сессия: 5 сердечек снова.
    for (let h = 1; h <= 5; h += 1) useShopDuel.getState().noteHeart(product(200 + h), h, false, ctx(40));
    await flush();
    expect(useShopDuel.getState().slot?.index).toBe(43);
  });

  it('проигравшая уходит из сохранённых только при уходе с итога', () => {
    useShopDuel.setState({
      slot: {
        duel: { left: product(1), right: product(2) },
        index: 3,
        key: 'd',
        phase: 'pair',
        chosen: null,
        leave: null,
      },
    });
    mockUnfavorite.mockResolvedValue(0);
    useShopDuel.getState().pick('left', 'photo');
    useShopDuel.getState().undo();
    useShopDuel.getState().pick('right', 'photo');
    expect(mockUnfavorite).not.toHaveBeenCalled();
    expect(useShopDuel.getState().gone('skip')).toBe('result');
    expect(mockUnfavorite).toHaveBeenCalledWith(1);
  });

  it('свайп по паре — только пропуск, без удаления', () => {
    useShopDuel.setState({
      slot: { duel: { left: product(1), right: product(2) }, index: 3, key: 'd', phase: 'pair', chosen: null, leave: null },
    });
    expect(useShopDuel.getState().gone('take')).toBe('pair');
    expect(mockUnfavorite).not.toHaveBeenCalled();
    expect(useShopDuel.getState().skipsInRow).toBe(1);
  });
});

describe('просьба об уведомлениях: застрявшая вставка', () => {
  // Просьба легла на индекс за концом колоды (поиск на 4 карточки, «Остаться», перечитка) и не
  // показалась: `pending` висит, `consider` отвечает false во всех следующих сессиях.
  it('непоказанная просьба прошлой сессии не блокирует новую', () => {
    const t0 = 1_000_000;
    const ask = useShopPushAsk.getState();
    for (let h = 1; h <= 3; h += 1) {
      const n = ask.noteHeart(t0 + h);
      ask.consider(product(h), n, 99, t0 + h);
    }
    expect(useShopPushAsk.getState().pending).not.toBeNull();
    // Через час — новая сессия, третье сердечко.
    const t1 = t0 + 60 * 60 * 1000;
    let asked = false;
    for (let h = 1; h <= 3; h += 1) {
      const n = useShopPushAsk.getState().noteHeart(t1 + h);
      asked = useShopPushAsk.getState().consider(product(10 + h), n, 5, t1 + h) || asked;
    }
    expect(asked).toBe(true);
  });

  it('shiftIndex сдвигает только вставки за ушедшей карточкой', () => {
    useShopPushAsk.setState({
      pending: { kind: 'ask', product: product(1), step: 0, cycle: 0, index: 5 },
    });
    useShopPushAsk.getState().shiftIndex(7);
    expect(useShopPushAsk.getState().pending?.index).toBe(5);
    useShopPushAsk.getState().shiftIndex(2);
    expect(useShopPushAsk.getState().pending?.index).toBe(4);
  });
});
