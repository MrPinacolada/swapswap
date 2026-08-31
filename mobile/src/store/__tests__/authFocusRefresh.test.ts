/**
 * Refresh-first на возврате приложения из фона (B-79).
 *
 * Access живёт тридцать минут, а телефон убирают в карман на часы: к моменту, когда человек
 * открывает приложение снова, токен в памяти почти всегда мёртв. Экраны на фокусе перезапрашивают
 * данные пакетом — и до этой правки пакет уходил протухшим токеном (в прод-логах 2026-08-29: 45
 * ответов 401 за сутки восемью всплесками, 6 отбитых WS-рукопожатий, и трижды за двадцать
 * открытий — два рефреша подряд, то есть выстрел в детектор кражи).
 *
 * Тест держит два инварианта: возврат из фона с мёртвым токеном обновляет его РОВНО одним походом
 * в сеть, а живой токен не будит рефреш вообще.
 */
const secure = new Map<string, string>();
let refreshCalls = 0;
let appStateListener: ((s: string) => void) | null = null;

const b64url = (s: string): string =>
  Buffer.from(s, 'utf8')
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
const token = (tag: string, secondsFromNow: number): string =>
  `h.${b64url(JSON.stringify({ sub: '1', tag, exp: Math.floor(Date.now() / 1000) + secondsFromNow }))}.s`;

const EXPIRED = token('expired', -10);
const FRESH = token('fresh', 1800);

jest.mock('react-native', () => ({
  AppState: {
    addEventListener: (_e: string, cb: (s: string) => void) => {
      appStateListener = cb;
      return { remove: () => undefined };
    },
  },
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

jest.mock('../../api/auth', () => ({
  __esModule: true,
  refreshTokens: () => {
    refreshCalls += 1;
    return Promise.resolve({ access_token: FRESH, refresh_token: 'RT-1' });
  },
}));

jest.mock('../../api/users', () => ({ __esModule: true, getMe: () => Promise.reject(new Error('нет сети')) }));
jest.mock('../../api/legal', () => ({
  __esModule: true,
  getLegalDocuments: () => Promise.reject(new Error('нет сети')),
}));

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
  setRefreshHandler: () => undefined,
}));

const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

describe('возврат из фона', () => {
  beforeAll(() => jest.useFakeTimers());
  afterAll(() => jest.useRealTimers());

  it('мёртвый access чинится ОДНИМ рефрешем, живой не трогается', async () => {
    (globalThis as unknown as { __DEV__: boolean }).__DEV__ = false;
    const { useAuth, ensureFreshAccess } = await import('../auth');
    await flush();
    expect(appStateListener).not.toBeNull(); // слушатель фокуса зарегистрирован при загрузке модуля

    // Живая сессия, чей access протух, пока телефон лежал в кармане.
    useAuth.setState({ signedIn: true, accessToken: EXPIRED, refreshToken: 'RT-0', hydrated: true });

    // Фокус приходит один раз, но приложение успевает дёрнуть оживление и с другой стороны
    // (сокет, опережающий рефреш в `api()`) — все обязаны разделить ОДИН поход в сеть.
    appStateListener!('active');
    const alsoFromSocket = ensureFreshAccess();
    await flush();
    await alsoFromSocket;

    expect(refreshCalls).toBe(1);
    expect(useAuth.getState().accessToken).toBe(FRESH);
    expect(secure.get('swap.refresh_token')).toBe('RT-1'); // ротированный сохранён

    // Второй возврат из фона на живом токене — сети не касаемся.
    appStateListener!('active');
    await flush();
    expect(refreshCalls).toBe(1);

    // Уход в фон рефреш не будит.
    useAuth.setState({ accessToken: EXPIRED });
    appStateListener!('background');
    await flush();
    expect(refreshCalls).toBe(1);

    // Разлогиненный — тоже: чинить нечего, а лишний поход в сеть тут был бы ещё и подозрительным.
    useAuth.setState({ signedIn: false, accessToken: null });
    appStateListener!('active');
    await flush();
    expect(refreshCalls).toBe(1);

    jest.runOnlyPendingTimers();
  });
});
