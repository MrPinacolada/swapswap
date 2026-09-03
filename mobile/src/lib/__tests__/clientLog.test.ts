/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики моков читают
   состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Подпись строки лога версией сборки.
 *
 * Зачем под тестом. Ошибка здесь не видна ни на одном экране: она проявляется через недели, в
 * момент разбора прод-краша, когда в логе вместо версии стоит `v=?` и «баг в текущем бандле»
 * нельзя отличить от «человек на старой сборке» (линии 0.1.0 и 0.1.1 живут одновременно).
 * Второе требование теста — не бросать: читаем мы это из обработчика краша, и исключение
 * отсюда убило бы ровно тот отчёт, ради которого всё затевалось.
 */
let runtime: string | null = '0.1.1';
let updateId: string | null = 'a1b2c3d4-1111-2222-3333-444455556666';
let updatesThrow = false;
const posts: { path: string; init?: { body?: string } }[] = [];

jest.mock('expo-updates', () => ({
  __esModule: true,
  get runtimeVersion() {
    if (updatesThrow) throw new Error('expo-updates native module is not available');
    return runtime;
  },
  get updateId() {
    if (updatesThrow) throw new Error('expo-updates native module is not available');
    return updateId;
  },
}));

jest.mock('../../api/client', () => ({
  __esModule: true,
  api: (path: string, init?: { body?: string }) => {
    posts.push({ path, init });
    return Promise.resolve(undefined);
  },
}));

import { readAppVersion, reportClient } from '../clientLog';

beforeEach(() => {
  runtime = '0.1.1';
  updateId = 'a1b2c3d4-1111-2222-3333-444455556666';
  updatesThrow = false;
  posts.length = 0;
});

describe('readAppVersion', () => {
  it('сборка + бандл поверх неё', () => {
    // runtime отвечает «какая нативная сборка», updateId — «какой OTA-бандл на ней».
    expect(readAppVersion()).toBe('0.1.1+a1b2c3d4');
  });

  it('встроенный бандл (OTA не применялась) — просто версия сборки', () => {
    updateId = null;
    expect(readAppVersion()).toBe('0.1.1');
  });

  it('дев-клиент/Expo Go — честное «dev», а не пустота', () => {
    runtime = null;
    expect(readAppVersion()).toBe('dev');
  });

  it('нативный модуль недоступен — «dev», но не исключение', () => {
    updatesThrow = true;
    expect(readAppVersion()).toBe('dev');
  });

  it('не длиннее поля бэка (max_length=40) — иначе 422 на весь батч крашей', () => {
    runtime = 'x'.repeat(60);
    expect(readAppVersion()).toHaveLength(40);
  });
});

describe('reportClient', () => {
  it('версия уезжает в теле запроса', () => {
    jest.useFakeTimers();
    try {
      reportClient('error', 'FATAL TypeError: boom');
      jest.advanceTimersByTime(2000);
    } finally {
      jest.useRealTimers();
    }
    expect(posts).toHaveLength(1);
    const [post] = posts;
    expect(post?.path).toBe('/client-logs');
    const body = JSON.parse(post?.init?.body ?? '{}') as {
      app_version?: string;
      events?: unknown[];
    };
    expect(body.app_version).toBe('0.1.1+a1b2c3d4');
    expect(body.events).toHaveLength(1);
  });
});
