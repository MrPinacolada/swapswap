/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а перехват console.warn
   обязан встать ДО загрузки `pushNative`: предупреждение пишется на загрузке модуля. */
/**
 * Сборка БЕЗ нативной части `expo-notifications`.
 *
 * Проверяется не «пуши не работают» — это очевидно, — а то, что приложение вообще ЗАПУСКАЕТСЯ.
 * 2026-08-31 добавление пакета убило дев-клиент владельца на симуляторе: `expo-notifications`
 * дёргает нативный `ExpoPushTokenManager` в момент импорта, и в сборке, сделанной до релиза пушей,
 * это `Uncaught Error` на старте, а не отсутствие уведомлений. Тест держит границу: ни одна
 * функция пуш-слоя не имеет права бросить наружу, все возвращают безопасный исход.
 *
 * Мок бросает ровно то же, что бросает живое устройство.
 */
const warnings: string[] = [];
const realWarn = console.warn;
console.warn = (...args: unknown[]) => {
  warnings.push(args.map(String).join(' '));
};

const registered: string[] = [];
const unregistered: string[] = [];
const storage = new Map<string, string>();

jest.mock('expo-notifications', () => {
  throw new Error("Cannot find native module 'ExpoPushTokenManager'");
});

jest.mock('react-native', () => ({
  Platform: { OS: 'android' },
  AppState: { currentState: 'background' },
}));

jest.mock('expo-updates', () => ({ __esModule: true, runtimeVersion: '0.1.1' }));

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(storage.get(k) ?? null),
    setItem: (k: string, v: string) => {
      storage.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      storage.delete(k);
      return Promise.resolve();
    },
  },
}));

jest.mock('../../api/push', () => ({
  __esModule: true,
  registerPushToken: (token: string) => {
    registered.push(token);
    return Promise.resolve();
  },
  unregisterPushToken: (token: string) => {
    unregistered.push(token);
    return Promise.resolve();
  },
}));

jest.mock('../pushConsent', () => ({
  __esModule: true,
  flushPendingPushConsent: () => Promise.resolve(),
}));

jest.mock('../telemetry', () => ({ __esModule: true, track: () => undefined }));

jest.mock('../../navigation/ref', () => ({
  __esModule: true,
  navigationRef: { isReady: () => true, navigate: () => undefined },
}));

jest.mock('../../store/auth', () => ({
  __esModule: true,
  useAuth: { getState: () => ({ signedIn: true }), subscribe: () => () => undefined },
}));

jest.mock('../../store/deals', () => ({
  __esModule: true,
  useDeals: { getState: () => ({ setFavTab: () => undefined }) },
}));

jest.mock('../wardrobe', () => ({ __esModule: true, WARDROBE_ENABLED: true }));

import { __resetPushChannelsForTests, ensurePushChannels } from '../pushChannels';
import { pushNative, pushNativeAvailable } from '../pushNative';
import { installPushRuntime } from '../pushRuntime';
import {
  getPushPermission,
  installPushTokenListener,
  registerForPush,
  requestPushPermission,
  unregisterForPush,
} from '../registerForPush';

afterAll(() => {
  console.warn = realWarn;
});

beforeEach(() => {
  registered.length = 0;
  unregistered.length = 0;
  storage.clear();
  __resetPushChannelsForTests();
});

describe('pushNative без нативной части', () => {
  it('модуль не найден — это null, а не исключение на импорте', () => {
    expect(pushNative).toBeNull();
    expect(pushNativeAvailable).toBe(false);
  });

  it('о деградации сказано в логе ровно один раз', () => {
    // Тихая деградация без единой строки в логе превращается в «почему не приходят уведомления»
    // без единой зацепки; warning на каждый вызов утонул бы в собственном спаме.
    expect(warnings).toHaveLength(1);
    expect(warnings[0]).toMatch(/expo-notifications/);
  });
});

describe('registerForPush без нативной части', () => {
  it('разрешение читается как «ещё не спрашивали», а не падает', async () => {
    await expect(getPushPermission()).resolves.toBe('undetermined');
  });

  it('запрос разрешения возвращает исход, а не бросает', async () => {
    await expect(requestPushPermission()).resolves.toBe('undetermined');
  });

  it('регистрация возвращает unsupported и в бэк не ходит', async () => {
    await expect(registerForPush()).resolves.toBe('unsupported');
    await expect(registerForPush({ force: true })).resolves.toBe('unsupported');
    expect(registered).toHaveLength(0);
  });

  it('НЕ снимает с сервера живой токен настоящей сборки', async () => {
    // Ловушка порядка проверок: без раннего выхода отсутствие модуля выглядело бы как
    // `permission !== 'granted'`, и запуск дев-клиента отвязал бы токен, по которому человеку
    // приходят уведомления с нормальной сборки на этом же телефоне.
    storage.set('push:last_token', 'FCM-TOKEN-ЖИВОЙ');
    await expect(registerForPush()).resolves.toBe('unsupported');
    expect(unregistered).toHaveLength(0);
  });

  it('подписка на ротацию токена отдаёт рабочую отписку-пустышку', () => {
    const off = installPushTokenListener();
    expect(typeof off).toBe('function');
    expect(() => off()).not.toThrow();
  });

  it('отвязка токена не бросает', async () => {
    await expect(unregisterForPush()).resolves.toBeUndefined();
  });
});

describe('каналы без нативной части', () => {
  it('ensurePushChannels тихо завершается, ничего не создавая', async () => {
    await expect(ensurePushChannels()).resolves.toBeUndefined();
    await expect(ensurePushChannels()).resolves.toBeUndefined();
  });
});

describe('приём пушей без нативной части', () => {
  it('installPushRuntime не роняет старт приложения', () => {
    // Это и есть цена вопроса: здесь монтируется App.tsx. Исключение отсюда — белый экран.
    expect(() => installPushRuntime()).not.toThrow();
    expect(() => installPushRuntime()).not.toThrow(); // идемпотентно
  });
});

describe('никакого спама в логе', () => {
  it('после всех вызовов предупреждение по-прежнему одно', () => {
    expect(warnings).toHaveLength(1);
  });
});
