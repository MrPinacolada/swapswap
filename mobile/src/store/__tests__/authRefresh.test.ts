/**
 * Одиночный полёт рефреша: холодный старт и параллельные 401 обязаны делить ОДИН запрос
 * `/auth/refresh`.
 *
 * Это регрессия на живой инцидент (owner-баг 2026-08-24, «начало часто выкидывать из апки на
 * логин»). Оживление сессии при старте ходило за токеном своим вызовом, мимо одиночного полёта.
 * Сплэш отпускает человека в приложение через полторы секунды, не дождавшись ответа: экраны
 * стучатся в API без токена, ловят 401 и поднимают ВТОРОЙ рефреш с тем же refresh-токеном. Сервер
 * читает повтор как кражу и отзывает всю семью — живая тридцатидневная сессия превращается в экран
 * ввода телефона. В логах прода это 13 разлогинов на 100 успешных рефрешей.
 *
 * Тест держит именно инвариант «ровно один запрос», а не внутренности: любая будущая правка
 * `auth.ts`, снова заводящая свой вызов `refreshTokens`, уронит его.
 */
const secure = new Map<string, string>();
let refreshCalls = 0;
let releaseRefresh: (() => void) | null = null;
let capturedHandler: (() => Promise<string | null>) | null = null;

// B-79: стор подписывается на возврат приложения из фона (refresh-first), а нативного модуля в
// node-окружении нет. Подмена молчит — сам фокус проверяется в authFocusRefresh.test.ts.
jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

jest.mock('expo-secure-store', () => ({
  __esModule: true,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'when-unlocked',
  getItemAsync: (k: string) => Promise.resolve(secure.get(k) ?? null),
  setItemAsync: (k: string, v: string) => {
    secure.set(k, v);
    return Promise.resolve();
  },
  deleteItemAsync: (k: string) => {
    secure.delete(k);
    return Promise.resolve();
  },
}));

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: () => Promise.resolve(null),
    setItem: () => Promise.resolve(),
    removeItem: () => Promise.resolve(),
  },
}));

// Рефреш «висит», пока тест сам его не отпустит — так воспроизводится медленная сеть, на которой
// сплэш успевает сдаться и впустить человека в приложение раньше ответа сервера.
jest.mock('../../api/auth', () => ({
  __esModule: true,
  refreshTokens: () => {
    refreshCalls += 1;
    return new Promise((resolve) => {
      releaseRefresh = () => resolve({ access_token: 'ACCESS-1', refresh_token: 'RT-1' });
    });
  },
}));

jest.mock('../../api/users', () => ({ __esModule: true, getMe: () => Promise.reject(new Error('нет сети')) }));
jest.mock('../../api/legal', () => ({ __esModule: true, getLegalDocuments: () => Promise.reject(new Error('нет сети')) }));

jest.mock('../../api/client', () => ({
  __esModule: true,
  ApiClientError: class extends Error {
    code: string;
    status: number;
    constructor(code: string, message: string, status: number) {
      super(message);
      this.code = code;
      this.status = status;
    }
  },
  setAccessToken: () => undefined,
  setAccountDeletedHandler: () => undefined,
  setAuthExpiredHandler: () => undefined,
  setRefreshHandler: (fn: () => Promise<string | null>) => {
    capturedHandler = fn;
  },
}));

const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

describe('одиночный полёт рефреша', () => {
  // Ненастоящие таймеры: сплэш ставит setTimeout на полторы секунды, и с живым таймером jest
  // держит процесс открытым после последнего ассерта.
  beforeAll(() => jest.useFakeTimers());
  afterAll(() => jest.useRealTimers());

  it('холодный старт и параллельные 401 делают ОДИН запрос /auth/refresh', async () => {
    secure.set('swap.refresh_token', 'RT-0');
    (globalThis as unknown as { __DEV__: boolean }).__DEV__ = false;

    // Импорт запускает оживление сессии — как настоящий холодный старт.
    const { useAuth } = await import('../auth');
    await flush();
    expect(refreshCalls).toBe(1); // оживление ушло в сеть и ждёт ответа

    // Сплэш сдался и впустил человека: экраны идут в API без токена и ловят 401. Каждый из них
    // поднимает рефреш — и все обязаны получить ТОТ ЖЕ летящий запрос.
    expect(capturedHandler).not.toBeNull();
    const waiters = [capturedHandler!(), capturedHandler!(), capturedHandler!()];
    await flush();
    expect(refreshCalls).toBe(1);

    releaseRefresh!();
    const results = await Promise.all(waiters);
    expect(results).toEqual(['ACCESS-1', 'ACCESS-1', 'ACCESS-1']);
    expect(refreshCalls).toBe(1); // и после разрешения — по-прежнему один

    await flush();
    expect(useAuth.getState().refreshToken).toBe('RT-1'); // ротированный токен сохранён
    expect(secure.get('swap.refresh_token')).toBe('RT-1');
    jest.runOnlyPendingTimers();
  });

  it('D-188: перезапуск ждёт начатый обмен, пока он не запишет новый токен', async () => {
    const { holdRefreshForReload } = await import('../auth');
    const callsBefore = refreshCalls;
    const started = capturedHandler!();
    await flush();
    expect(refreshCalls).toBe(callsBefore + 1);

    let resumed: (() => void) | null = null;
    void holdRefreshForReload(3_000).then((release) => {
      resumed = release;
    });
    await flush();
    expect(resumed).toBeNull(); // ответа нет: перезапускать рано

    releaseRefresh!();
    await started;
    await flush();
    expect(secure.get('swap.refresh_token')).toBe('RT-1'); // сначала запись
    expect(resumed).not.toBeNull(); // потом перезапуск
    resumed!();
  });

  it('D-188: на паузе новый обмен не уходит в сеть, а снятие паузы его отпускает', async () => {
    const { holdRefreshForReload } = await import('../auth');
    const callsBefore = refreshCalls;
    const release = await holdRefreshForReload(3_000);

    const blocked = capturedHandler!();
    await flush();
    expect(refreshCalls).toBe(callsBefore); // в сеть не пошёл: токен не потратится зря

    release(); // перезапуск не состоялся
    await flush();
    expect(refreshCalls).toBe(callsBefore + 1);
    releaseRefresh!();
    await blocked;
  });

  it('D-188: зависший обмен не держит перезапуск дольше потолка', async () => {
    const { holdRefreshForReload } = await import('../auth');
    const stuck = capturedHandler!();
    await flush();

    let resumed: (() => void) | null = null;
    void holdRefreshForReload(3_000).then((release) => {
      resumed = release;
    });
    await flush();
    expect(resumed).toBeNull();
    jest.advanceTimersByTime(3_000);
    await flush();
    expect(resumed).not.toBeNull();
    resumed!();
    releaseRefresh!();
    await stuck;
  });
});
