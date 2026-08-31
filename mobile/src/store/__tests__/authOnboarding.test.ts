/**
 * Кто имеет право стереть отметку «онбординг показан» (B-92, внешний QA M-03).
 *
 * Регрессия здесь молчит вдвойне: приложение работает, тесты соседних сторов зелёные, а человек
 * просто каждый раз после входа заново листает четыре экрана про баллы и слои. Внешняя
 * лаборатория поймала это как «онбординг повторяется после выхода и повторного входа», но на
 * самом деле повторялся он у КАЖДОГО, кто разлогинился и вернулся, а не только у тестировщика.
 *
 * Инвариант, который держит этот файл, ровно один: флаг сбрасывает регистрация нового номера и
 * НИЧЕГО больше. Выход из сессии — не «пришёл новый человек» (см. комментарий в signOut), и
 * попытка снова подстраховаться сбросом на выходе уронит первый тест.
 */
const secure = new Map<string, string>();
const async_ = new Map<string, string>();

// Стор подписывается на возврат приложения из фона; нативного модуля в node-окружении нет.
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
    getItem: (k: string) => Promise.resolve(async_.get(k) ?? null),
    setItem: (k: string, v: string) => {
      async_.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      async_.delete(k);
      return Promise.resolve();
    },
  },
}));

jest.mock('../../api/auth', () => ({
  __esModule: true,
  refreshTokens: () => Promise.reject(new Error('нет сети')),
}));
jest.mock('../../api/users', () => ({
  __esModule: true,
  getMe: () => Promise.reject(new Error('нет сети')),
}));
jest.mock('../../api/legal', () => ({
  __esModule: true,
  getLegalDocuments: () => Promise.reject(new Error('нет сети')),
}));

jest.mock('../../api/client', () => ({
  __esModule: true,
  ApiClientError: class extends Error {},
  setAccessToken: () => undefined,
  setAccountDeletedHandler: () => undefined,
  setAuthExpiredHandler: () => undefined,
  setRefreshHandler: () => undefined,
}));

const KEY = 'swap.onboarding.seen';
const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

const token = (isNew: boolean) => ({
  access_token: 'ACCESS',
  refresh_token: 'RT',
  token_type: 'bearer' as const,
  is_new_user: isNew,
  consent_required: false,
});

describe('кто стирает отметку «онбординг показан»', () => {
  beforeAll(() => {
    (globalThis as unknown as { __DEV__: boolean }).__DEV__ = false;
  });

  beforeEach(() => {
    secure.clear();
    async_.clear();
  });

  it('выход из сессии отметку НЕ трогает — вернувшийся тем же номером не листает её заново', async () => {
    const { useAuth } = await import('../auth');
    const { useOnboarding } = await import('../onboarding');
    await flush();

    useOnboarding.getState().markSeen();
    await flush();
    expect(async_.get(KEY)).toBe('1');

    useAuth.getState().signOut();
    await flush();

    expect(async_.get(KEY)).toBe('1'); // пережила выход — это и есть починка M-03
  });

  it('регистрация нового номера отметку стирает — первый запуск у нового человека настоящий', async () => {
    const { useAuth } = await import('../auth');
    const { useOnboarding } = await import('../onboarding');
    await flush();

    useOnboarding.getState().markSeen();
    await flush();

    useAuth.getState().setSession(token(true));
    await flush();

    expect(async_.has(KEY)).toBe(false);
    expect(useOnboarding.getState().seen).toBe(false);
  });

  it('вход существующим номером отметку не трогает', async () => {
    const { useAuth } = await import('../auth');
    const { useOnboarding } = await import('../onboarding');
    await flush();

    useOnboarding.getState().markSeen();
    await flush();

    useAuth.getState().setSession(token(false));
    await flush();

    expect(async_.get(KEY)).toBe('1');
  });
});
