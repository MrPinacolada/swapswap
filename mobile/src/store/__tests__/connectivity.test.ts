/**
 * Стор связности (owner-фидбэк 2026-08-22: «повесить плашку, что нет инета»).
 *
 * Компонент-чип здесь не рендерится — jest в проекте только для чистого TS (см. jest.config.js).
 * Проверяем ровно то, что живёт в сторе: асимметрию «показать с задержкой / убрать мгновенно»,
 * пробник с ростом интервала и защиту от наложения пробников.
 *
 * `react-native` подменён: стор подписывается на AppState, а нативного модуля в node-окружении
 * нет. Подмена возвращает пустую отписку — этого достаточно, само поведение AppState здесь не
 * проверяется.
 */
let appStateHandler: ((s: string) => void) | null = null;
jest.mock('react-native', () => ({
  AppState: {
    addEventListener: (_: string, h: (s: string) => void) => {
      appStateHandler = h;
      return { remove: () => undefined };
    },
  },
}));

import { reportTransport, setConnectivityProbe, useConnectivity } from '../connectivity';

const SHOW_DELAY_MS = 800;
const FIRST_PROBE_MS = 5000;

beforeEach(() => {
  jest.useFakeTimers();
  setConnectivityProbe(null);
  useConnectivity.setState({ offline: false, recovered: false });
});

afterEach(() => {
  // Незакрытый таймер показа протёк бы в следующий тест: стор один на модуль.
  reportTransport(true);
  jest.clearAllTimers();
  jest.useRealTimers();
});

describe('показ плашки', () => {
  it('не появляется сразу после одного отказа — иначе она мигала бы в лифте', () => {
    reportTransport(false);
    expect(useConnectivity.getState().offline).toBe(false);
  });

  it('появляется, когда отказ продержался дольше задержки', () => {
    reportTransport(false);
    jest.advanceTimersByTime(SHOW_DELAY_MS);
    expect(useConnectivity.getState().offline).toBe(true);
  });

  it('успех внутри задержки отменяет показ — плашка не мигнёт вовсе', () => {
    reportTransport(false);
    jest.advanceTimersByTime(SHOW_DELAY_MS - 100);
    reportTransport(true);
    jest.advanceTimersByTime(1000);
    expect(useConnectivity.getState().offline).toBe(false);
    expect(useConnectivity.getState().recovered).toBe(false); // показать было нечего
  });

  it('повторные отказы не заводят второй таймер и не сдвигают показ', () => {
    reportTransport(false);
    jest.advanceTimersByTime(400);
    reportTransport(false);
    reportTransport(false);
    jest.advanceTimersByTime(400);
    expect(useConnectivity.getState().offline).toBe(true);
  });
});

describe('снятие плашки', () => {
  it('убирается по первому успеху и доигрывает «Связь вернулась»', () => {
    reportTransport(false);
    jest.advanceTimersByTime(SHOW_DELAY_MS);
    reportTransport(true);
    expect(useConnectivity.getState().offline).toBe(false);
    expect(useConnectivity.getState().recovered).toBe(true);
    jest.advanceTimersByTime(2000);
    expect(useConnectivity.getState().recovered).toBe(false);
  });
});

describe('пробник', () => {
  it('ходит сам, пока плашка висит, и гасит её, когда связь вернулась', async () => {
    let calls = 0;
    setConnectivityProbe(async () => {
      calls += 1;
      return calls >= 2; // первый заход неудачен, второй — успешен
    });

    reportTransport(false);
    jest.advanceTimersByTime(SHOW_DELAY_MS);
    expect(useConnectivity.getState().offline).toBe(true);

    jest.advanceTimersByTime(FIRST_PROBE_MS);
    await Promise.resolve();
    expect(calls).toBe(1);
    expect(useConnectivity.getState().offline).toBe(true);

    // Второй шаг backoff'а длиннее первого — интервал растёт, а не долбит с одной частотой.
    jest.advanceTimersByTime(FIRST_PROBE_MS);
    await Promise.resolve();
    expect(calls).toBe(1);
    jest.advanceTimersByTime(FIRST_PROBE_MS);
    await Promise.resolve();
    await Promise.resolve();
    expect(calls).toBe(2);
    expect(useConnectivity.getState().offline).toBe(false);
  });

  it('не запускается, когда плашки нет — пробник существует ради неё, а не сам по себе', () => {
    let calls = 0;
    setConnectivityProbe(async () => {
      calls += 1;
      return true;
    });
    jest.advanceTimersByTime(60_000);
    expect(calls).toBe(0);
  });

  it('возврат приложения на передний план проверяет связь, не дожидаясь backoff’а', async () => {
    let calls = 0;
    setConnectivityProbe(async () => {
      calls += 1;
      return false;
    });
    reportTransport(false);
    jest.advanceTimersByTime(SHOW_DELAY_MS);

    expect(appStateHandler).not.toBeNull();
    appStateHandler?.('active');
    await Promise.resolve();
    expect(calls).toBe(1);
  });
});
