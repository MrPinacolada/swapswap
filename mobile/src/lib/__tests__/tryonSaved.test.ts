/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики моков читают
   переменные из замыкания. */
/**
 * Волна 3, шаг 5: клиент фоновой примерки одной вещи. Исходы запуска — видом, а не исключением
 * (экран ленты и карта знака рисуют по ним состояние), и коды сверены с бэком
 * (`services/tryon_saved.py`, `billing_service.NoCredits`).
 */
class FakeApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly details: Record<string, unknown> | null = null,
  ) {
    super(message);
  }
}

const startTryonSaved = jest.fn();
const getTryonSaved = jest.fn();
const track = jest.fn();
const show = jest.fn();
const nudgeBot = jest.fn(() => Promise.resolve());
const startPurchase = jest.fn(() => Promise.resolve());
const fetchBillingConfig = jest.fn();
let wsHandler: ((msg: Record<string, unknown>) => void) | null = null;

jest.mock('react-native', () => ({
  AppState: { currentState: 'active', addEventListener: jest.fn(() => ({ remove: jest.fn() })) },
}));
jest.mock('../../api/client', () => ({ ApiClientError: FakeApiError }));
jest.mock('../../api/style', () => ({
  startTryonSaved: (...a: unknown[]) => startTryonSaved(...a),
  getTryonSaved: (...a: unknown[]) => getTryonSaved(...a),
}));
jest.mock('../telemetry', () => ({ track: (...a: unknown[]) => track(...a) }));
jest.mock('../../store/toast', () => ({ useToast: { getState: () => ({ show }) } }));
jest.mock('../../ws/socket', () => ({
  onWsMessage: (h: (msg: Record<string, unknown>) => void) => {
    wsHandler = h;
    return () => {
      wsHandler = null;
    };
  },
}));
jest.mock('../payments', () => ({
  paymentsAvailable: true,
  nudgeBot: (...a: unknown[]) => nudgeBot(...(a as [])),
  startPurchase: (...a: unknown[]) => startPurchase(...(a as [])),
  fetchBillingConfig: (...a: unknown[]) => fetchBillingConfig(...a),
}));

import { isDone, newReqId, showNoCredits, startSaved, watchSaved } from '../tryonSaved';
import type { TryonSaved } from '../../types/style';

function run(over: Partial<TryonSaved> = {}): TryonSaved {
  return {
    look_id: 7,
    state: 'queued',
    funding: 'budget',
    counter: null,
    poll_after_ms: 4000,
    result_url: null,
    seen: false,
    product_id: 42,
    wardrobe_item_id: null,
    word: 'пальто',
    store: null,
    ...over,
  } as TryonSaved;
}

beforeEach(() => {
  jest.clearAllMocks();
  wsHandler = null;
});

describe('состояния и ключ', () => {
  it('идёт — только queued и rendering', () => {
    expect(isDone('queued')).toBe(false);
    expect(isDone('rendering')).toBe(false);
    expect(isDone('ready')).toBe(true);
    expect(isDone('failed')).toBe(true);
  });

  it('ключ запуска — uuid v4, который примет pydantic UUID', () => {
    const ids = new Set(Array.from({ length: 50 }, () => newReqId()));
    expect(ids.size).toBe(50);
    for (const id of ids) {
      expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    }
  });
});

describe('startSaved', () => {
  it('запуск отдаёт run и пишет tryon_bg_start с источником оплаты', async () => {
    startTryonSaved.mockResolvedValueOnce(run());
    const out = await startSaved({ product_id: 42 }, 'feed', 'req-1');
    expect(out).toEqual({ kind: 'started', run: run() });
    expect(startTryonSaved).toHaveBeenCalledWith({
      req_id: 'req-1',
      target: { product_id: 42 },
      surface: 'feed',
    });
    expect(track).toHaveBeenCalledWith('client:tryon_bg_start', { surface: 'feed', funding: 'budget' });
  });

  it('повтор без нового списания (funding пуст) событие не дублирует', async () => {
    startTryonSaved.mockResolvedValueOnce(run({ funding: null }));
    await startSaved({ product_id: 42 }, 'feed');
    expect(track).not.toHaveBeenCalled();
  });

  it('429 tryon_in_progress — «занято» с id идущей примерки', async () => {
    startTryonSaved.mockRejectedValueOnce(
      new FakeApiError('tryon_in_progress', 'Уже примеряю', 429, { look_id: 31 }),
    );
    expect(await startSaved({ product_id: 1 }, 'stars')).toEqual({ kind: 'busy', lookId: 31 });
    startTryonSaved.mockRejectedValueOnce(new FakeApiError('tryon_in_progress', 'x', 429, null));
    expect(await startSaved({ product_id: 1 }, 'stars')).toEqual({ kind: 'busy', lookId: null });
  });

  it('402 tryon_no_credits — «кончились»', async () => {
    startTryonSaved.mockRejectedValueOnce(new FakeApiError('tryon_no_credits', 'Примерки закончились.', 402));
    expect(await startSaved({ product_id: 1 }, 'feed')).toEqual({ kind: 'no_credits' });
  });

  it('прочие ошибки — текстом сервера и кодом, сеть — общим текстом', async () => {
    startTryonSaved.mockRejectedValueOnce(new FakeApiError('model_required', 'Нужна фигура', 409));
    expect(await startSaved({ product_id: 1 }, 'feed')).toEqual({
      kind: 'error',
      message: 'Нужна фигура',
      code: 'model_required',
    });
    startTryonSaved.mockRejectedValueOnce(new TypeError('Network request failed'));
    expect(await startSaved({ product_id: 1 }, 'feed')).toEqual({
      kind: 'error',
      message: 'Не получилось примерить.',
      code: null,
    });
  });
});

describe('showNoCredits', () => {
  it('экран доступа открылся — никакого тоста', async () => {
    await showNoCredits(() => Promise.resolve(true));
    expect(show).not.toHaveBeenCalled();
    expect(fetchBillingConfig).not.toHaveBeenCalled();
  });

  it('вести некуда — запасной тост', async () => {
    fetchBillingConfig.mockResolvedValueOnce({ enabled: false, products: [] });
    await showNoCredits(() => Promise.resolve(false));
    expect(show).toHaveBeenCalledWith('Примерки кончились.');
  });

  it('касса есть — тост с покупкой пакета кошелька примерок', async () => {
    fetchBillingConfig.mockResolvedValueOnce({
      enabled: true,
      products: [
        { key: 'look_5', wallet: 'look' },
        { key: 'tryon_3', wallet: 'tryon' },
        { key: 'tryon_10', wallet: 'tryon' },
      ],
    });
    await showNoCredits();
    expect(show).toHaveBeenCalledTimes(1);
    const [, opts] = show.mock.calls[0] as [string, { onPress: () => void }];
    opts.onPress();
    expect(startPurchase).toHaveBeenCalledWith('tryon_10');
  });

  it('касса выключена — просто тост, без покупки', async () => {
    fetchBillingConfig.mockResolvedValueOnce({ enabled: false, products: [] });
    await showNoCredits();
    expect(show).toHaveBeenCalledWith('Примерки кончились.');
    expect(startPurchase).not.toHaveBeenCalled();
  });
});

describe('watchSaved', () => {
  it('готовое не слушает вовсе', () => {
    const onUpdate = jest.fn();
    watchSaved(run({ state: 'ready' }), onUpdate)();
    expect(wsHandler).toBeNull();
    expect(getTryonSaved).not.toHaveBeenCalled();
  });

  it('событие сокета своей примерки — перечитать; чужой — нет; конец — отписка', async () => {
    jest.useFakeTimers();
    const onUpdate = jest.fn();
    const stop = watchSaved(run(), onUpdate);
    expect(wsHandler).not.toBeNull();

    wsHandler?.({ type: 'look:tryon_step', look_id: 99 });
    expect(getTryonSaved).not.toHaveBeenCalled();

    getTryonSaved.mockResolvedValueOnce(run({ state: 'ready', result_url: '/x.jpg' }));
    wsHandler?.({ type: 'look:tryon_done', look_id: 7 });
    expect(getTryonSaved).toHaveBeenCalledWith(7);
    await Promise.resolve();
    await Promise.resolve();
    expect(onUpdate).toHaveBeenCalledWith(run({ state: 'ready', result_url: '/x.jpg' }));
    expect(wsHandler).toBeNull();
    stop();
    jest.useRealTimers();
  });
});

describe('watchSaved — запись пропала', () => {
  it('404 — «не вышло» и отписка, а не вечное «Примеряю» (гейт tester 21.10, L-11)', async () => {
    const onUpdate = jest.fn();
    watchSaved(run(), onUpdate);
    getTryonSaved.mockRejectedValueOnce(new FakeApiError('not_found', 'Не найдено.', 404));
    wsHandler?.({ type: 'look:tryon_failed', look_id: 7 });
    await Promise.resolve();
    await Promise.resolve();
    expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ look_id: 7, state: 'failed' }));
    expect(wsHandler).toBeNull();
  });
});
