/* eslint-disable @typescript-eslint/no-require-imports -- `require` здесь и есть предмет теста:
   загрузчик обязан тянуть нативный пакет лениво, и проверить это можно только так же лениво,
   перезагружая модуль между случаями с разными моками. */
/**
 * D-165: AppMetrica. Главное, что здесь стережётся, — линии OTA без нативной части (0.1.3 и
 * старше): пакет при импорте зовёт `getEnforcing` и уронил бы их на старте. Плюс правила политики
 * ПД п. 3.14: активация только после согласия, выключенные гео/крэши/покупки, закрытый список
 * событий.
 */

type Mod = typeof import('../appMetrica');

const KEY = 'swap.appmetrica.consent';

function load(opts: { native: boolean; key?: string; stored?: string | null }) {
  jest.resetModules();
  // В приложении `__DEV__` задаёт React Native; в этом jest-окружении его нет (как и в
  // authRefresh.test.ts), а без него `activate` падал бы в свой catch и тест врал бы про SDK.
  (globalThis as unknown as { __DEV__: boolean }).__DEV__ = false;
  process.env.EXPO_PUBLIC_APPMETRICA_API_KEY = opts.key ?? 'test-key';
  const storage = new Map<string, string>();
  if (opts.stored) storage.set(KEY, opts.stored);
  jest.doMock('@react-native-async-storage/async-storage', () => ({
    __esModule: true,
    default: {
      getItem: jest.fn(async (k: string) => storage.get(k) ?? null),
      setItem: jest.fn(async (k: string, v: string) => {
        storage.set(k, v);
      }),
    },
  }));
  jest.doMock('react-native', () => ({
    TurboModuleRegistry: { get: () => (opts.native ? {} : null) },
  }));
  const sdk = { activate: jest.fn(), reportEvent: jest.fn() };
  const pkgRequired = jest.fn(() => ({ __esModule: true, default: sdk }));
  jest.doMock('@appmetrica/react-native-analytics', pkgRequired);
  const mod = require('../appMetrica') as Mod;
  return { mod, sdk, pkgRequired, storage };
}

describe('appMetrica', () => {
  afterEach(() => {
    delete process.env.EXPO_PUBLIC_APPMETRICA_API_KEY;
    jest.dontMock('@appmetrica/react-native-analytics');
    jest.dontMock('react-native');
    jest.dontMock('@react-native-async-storage/async-storage');
    jest.resetModules();
  });

  it('сборка без нативной части: ничего не грузит и не бросает ни в одной точке', async () => {
    const { mod, pkgRequired, storage } = load({ native: false, stored: '1' });
    expect(mod.APPMETRICA_ENABLED).toBe(false);
    await mod.startAppMetricaOnLaunch();
    mod.grantAppMetricaConsent();
    mod.onAppMetricaStoredSession();
    mod.reportAppMetricaEvent('shop_out');
    // Пакет даже не требуется: его импорт на такой сборке и есть падение.
    expect(pkgRequired).not.toHaveBeenCalled();
    expect(storage.get(KEY)).toBe('1'); // флаг не трогали
  });

  it('без ключа: выключено, хоть нативная часть и есть', async () => {
    const { mod, pkgRequired } = load({ native: true, key: '' });
    expect(mod.APPMETRICA_ENABLED).toBe(false);
    mod.grantAppMetricaConsent();
    expect(pkgRequired).not.toHaveBeenCalled();
  });

  it('до согласия не активируется, события до активации теряются', async () => {
    const { mod, sdk } = load({ native: true });
    await mod.startAppMetricaOnLaunch(); // флага нет
    mod.reportAppMetricaEvent('shop_opened');
    expect(sdk.activate).not.toHaveBeenCalled();
    expect(sdk.reportEvent).not.toHaveBeenCalled();
  });

  it('«Получить код»: активирует один раз, как новую установку, с выключенными гео/крэшами/покупками', () => {
    const { mod, sdk, storage } = load({ native: true });
    mod.grantAppMetricaConsent();
    mod.grantAppMetricaConsent();
    expect(sdk.activate).toHaveBeenCalledTimes(1);
    const cfg = sdk.activate.mock.calls[0][0];
    expect(cfg).toMatchObject({
      apiKey: 'test-key',
      firstActivationAsUpdate: false,
      locationTracking: false,
      crashReporting: false,
      nativeCrashReporting: false,
      revenueAutoTrackingEnabled: false,
    });
    expect(cfg).not.toHaveProperty('userProfileID');
    expect(storage.get(KEY)).toBe('1');
  });

  it('холодный старт с флагом согласия: активирует сразу', async () => {
    const { mod, sdk } = load({ native: true, stored: '1' });
    await mod.startAppMetricaOnLaunch();
    expect(sdk.activate).toHaveBeenCalledTimes(1);
  });

  it('сохранённая сессия без флага: старый пользователь, первая активация = обновление', () => {
    const { mod, sdk, storage } = load({ native: true });
    mod.onAppMetricaStoredSession();
    expect(sdk.activate.mock.calls[0][0]).toMatchObject({ firstActivationAsUpdate: true });
    expect(storage.get(KEY)).toBe('1');
  });

  it('события после активации уходят без параметров', () => {
    const { mod, sdk } = load({ native: true });
    mod.grantAppMetricaConsent();
    mod.reportAppMetricaEvent('registration_completed');
    expect(sdk.reportEvent).toHaveBeenCalledWith('registration_completed');
    expect(sdk.reportEvent.mock.calls[0]).toHaveLength(1);
  });

  it('падение SDK не выходит наружу', () => {
    const { mod, sdk } = load({ native: true });
    sdk.activate.mockImplementation(() => {
      throw new Error('bad key');
    });
    expect(() => mod.grantAppMetricaConsent()).not.toThrow();
    // Активация не удалась → событиям некуда идти, и это тоже без исключений.
    expect(() => mod.reportAppMetricaEvent('shop_out')).not.toThrow();
    expect(sdk.reportEvent).not.toHaveBeenCalled();
  });
});
