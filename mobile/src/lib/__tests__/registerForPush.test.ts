/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока
   читают состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ.
   Правило здесь неприменимо по устройству jest, а не по нашей неаккуратности. */
/**
 * Регистрация токена. До этого релиза здесь стояла заглушка `deviceToken = null`, из-за которой
 * таблица токенов в проде была пуста, а весь серверный фанаут работал вхолостую. Тест держит две
 * вещи, которые нельзя проверить глазами: КОГДА мы шлём токен и ЧТО именно уходит в бэк.
 */
type Perm = { granted: boolean; canAskAgain: boolean };

let permission: Perm = { granted: true, canAskAgain: true };
let deviceToken: unknown = { type: 'android', data: 'FCM-TOKEN-1' };
let getTokenThrows = false;
const registered: { token: string; platform: string; version?: string }[] = [];
const unregistered: string[] = [];
const storage = new Map<string, string>();
const channelCalls: string[] = [];
const consentFlushes: string[] = [];
const tracked: { type: string; props?: Record<string, unknown> }[] = [];
let osName = 'android';

jest.mock('react-native', () => ({
  get Platform() {
    return { OS: osName };
  },
}));

jest.mock('expo-notifications', () => ({
  __esModule: true,
  getPermissionsAsync: () => Promise.resolve(permission),
  requestPermissionsAsync: () => Promise.resolve(permission),
  getDevicePushTokenAsync: () => {
    if (getTokenThrows) return Promise.reject(new Error('no firebase'));
    return Promise.resolve(deviceToken);
  },
  addPushTokenListener: () => ({ remove: () => undefined }),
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
  registerPushToken: (token: string, platform: string, version?: string) => {
    registered.push({ token, platform, version });
    return Promise.resolve();
  },
  unregisterPushToken: (token: string) => {
    unregistered.push(token);
    return Promise.resolve();
  },
}));

jest.mock('../pushConsent', () => ({
  __esModule: true,
  flushPendingPushConsent: () => {
    consentFlushes.push('flush');
    return Promise.resolve();
  },
}));

jest.mock('../pushChannels', () => ({
  __esModule: true,
  ensurePushChannels: () => {
    channelCalls.push('ensure');
    return Promise.resolve();
  },
}));

jest.mock('../telemetry', () => ({
  __esModule: true,
  track: (type: string, props?: Record<string, unknown>) => {
    tracked.push({ type, props });
  },
}));

import {
  getPushPermission,
  pushPlatform,
  registerForPush,
  requestPushPermission,
  shouldRegister,
  unregisterForPush,
} from '../registerForPush';

beforeEach(() => {
  permission = { granted: true, canAskAgain: true };
  deviceToken = { type: 'android', data: 'FCM-TOKEN-1' };
  getTokenThrows = false;
  osName = 'android';
  registered.length = 0;
  unregistered.length = 0;
  channelCalls.length = 0;
  consentFlushes.length = 0;
  tracked.length = 0;
  storage.clear();
});

describe('pushPlatform', () => {
  it('Android регистрируется как fcm, iOS как ios', () => {
    expect(pushPlatform('android')).toBe('fcm');
    expect(pushPlatform('ios')).toBe('ios');
  });

  it('«rustore» больше не существует (D-129 п.1)', () => {
    expect(pushPlatform('android')).not.toBe('rustore');
  });

  it('на платформе, куда мы не шлём, платформы нет', () => {
    expect(pushPlatform('web')).toBeNull();
  });
});

describe('shouldRegister', () => {
  it('шлём только при живой сессии, поддерживаемой платформе и выданном разрешении', () => {
    expect(shouldRegister({ permission: 'granted', platform: 'fcm', signedIn: true })).toBe(true);
    expect(shouldRegister({ permission: 'undetermined', platform: 'fcm', signedIn: true })).toBe(false);
    expect(shouldRegister({ permission: 'denied', platform: 'fcm', signedIn: true })).toBe(false);
    expect(shouldRegister({ permission: 'granted', platform: null, signedIn: true })).toBe(false);
    expect(shouldRegister({ permission: 'granted', platform: 'fcm', signedIn: false })).toBe(false);
  });
});

describe('разрешение', () => {
  it('различает «ещё не спрашивали» и «ОС больше не спросит»', () => {
    // На Android 13+ два отказа выключают диалог навсегда; на iOS он показывается один раз за
    // установку. Спутав эти два состояния, праймер обещает спросить там, где спросить уже нельзя.
    return (async () => {
      permission = { granted: false, canAskAgain: true };
      expect(await getPushPermission()).toBe('undetermined');
      permission = { granted: false, canAskAgain: false };
      expect(await getPushPermission()).toBe('denied');
      permission = { granted: true, canAskAgain: false };
      expect(await getPushPermission()).toBe('granted');
    })();
  });

  it('запрос разрешения возвращает исход, а не void', async () => {
    permission = { granted: true, canAskAgain: false };
    expect(await requestPushPermission()).toBe('granted');
  });
});

describe('registerForPush', () => {
  it('без разрешения токен НЕ запрашивается и в бэк ничего не уходит', async () => {
    permission = { granted: false, canAskAgain: true };
    expect(await registerForPush()).toBe('no_permission');
    expect(registered).toHaveLength(0);
  });

  it('разрешение ОТОЗВАЛИ в настройках — токен снимается с сервера, а не остаётся зомби', async () => {
    // Строка на сервере адресуется по user_id и живёт независимо от системного разрешения. Пока
    // она там, бэк продолжает слать в Google/Apple: FCM отвечает 200 (токен валиден, приложение
    // стоит), Android уведомление молча выбрасывает, в метрике — «отправлено». Ни UNREGISTERED,
    // ни 410 не придут, значит и серверная чистка не сработает. Плюс это продолжающаяся
    // трансграничная передача для человека, который уведомления выключил.
    await registerForPush(); // выдали разрешение, токен уехал и запомнился
    expect(registered).toHaveLength(1);
    permission = { granted: false, canAskAgain: false };
    expect(await registerForPush()).toBe('no_permission');
    expect(unregistered).toEqual(['FCM-TOKEN-1']);
  });

  it('недоставленное согласие досылается при регистрации токена', async () => {
    // Единственная поверхность, где согласие можно переспросить: экрана «Уведомления» в релизе 1
    // нет, а праймер после терминального исхода не возвращается никогда.
    await registerForPush();
    expect(consentFlushes).toEqual(['flush']);
  });

  it('каналы создаются ДО запроса токена', async () => {
    await registerForPush();
    // Пуш с несуществующим каналом уходит в безымянный fallback, и вся категоризация в системных
    // настройках разваливается — а первый пуш может прилететь раньше второго запуска приложения.
    expect(channelCalls).toEqual(['ensure']);
  });

  it('отправляет токен, платформу и версию сборки', async () => {
    expect(await registerForPush()).toBe('registered');
    expect(registered).toEqual([{ token: 'FCM-TOKEN-1', platform: 'fcm', version: '0.1.1' }]);
    expect(tracked).toEqual([{ type: 'client:push_registered', props: { platform: 'fcm' } }]);
  });

  it('не шлёт один и тот же токен повторно, но шлёт по force', async () => {
    await registerForPush();
    expect(await registerForPush()).toBe('unchanged');
    expect(registered).toHaveLength(1);
    // force нужен на входе: на общем телефоне строка с этим токеном могла принадлежать другому.
    expect(await registerForPush({ force: true })).toBe('registered');
    expect(registered).toHaveLength(2);
  });

  it('новый токен после ротации отправляется', async () => {
    await registerForPush();
    deviceToken = { type: 'android', data: 'FCM-TOKEN-2' };
    expect(await registerForPush()).toBe('registered');
    expect(registered.map((r) => r.token)).toEqual(['FCM-TOKEN-1', 'FCM-TOKEN-2']);
  });

  it('нестроковый токен в бэк не уезжает', async () => {
    // Иначе в базу легло бы «[object Object]» и молча сломало бы доставку этому человеку.
    deviceToken = { type: 'web', data: { endpoint: 'https://x' } };
    expect(await registerForPush()).toBe('no_token');
    expect(registered).toHaveLength(0);
  });

  it('пустой токен считается отсутствующим', async () => {
    deviceToken = { type: 'android', data: '   ' };
    expect(await registerForPush()).toBe('no_token');
  });

  it('исключение внутри не всплывает наружу', async () => {
    getTokenThrows = true;
    await expect(registerForPush()).resolves.toBe('error');
  });

  it('на платформе без доставки просто ничего не делает', async () => {
    osName = 'web';
    expect(await registerForPush()).toBe('unsupported');
    expect(registered).toHaveLength(0);
  });
});

describe('unregisterForPush', () => {
  it('отвязывает ровно тот токен, который регистрировали', async () => {
    await registerForPush();
    await unregisterForPush();
    expect(unregistered).toEqual(['FCM-TOKEN-1']);
  });

  it('после отвязки следующая регистрация отправляет токен заново', async () => {
    await registerForPush();
    await unregisterForPush();
    expect(await registerForPush()).toBe('registered');
    expect(registered).toHaveLength(2);
  });

  it('без сохранённого токена не дёргает бэк', async () => {
    await unregisterForPush();
    expect(unregistered).toHaveLength(0);
  });
});
