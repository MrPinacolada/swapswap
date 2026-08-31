/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока читают
   состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Согласие на трансграничную доставку с ПОВТОРОМ (D-129 §5.4).
 *
 * Что было сломано: праймер спрашивал согласие один раз и глотал ошибку сети, после чего писал
 * ТЕРМИНАЛЬНЫЙ исход `granted` — праймер не возвращается никогда. Итог: разрешение ОС выдано,
 * токен на сервере живой, в системных настройках всё зелёное, а `push_transborder_consent`
 * навсегда `false` — каждый пуш умирает на серверном гарде `push_send:no_consent`, и починить
 * это человеку негде: экрана «Уведомления» в релизе 1 нет.
 */
let grantFails = false;
const grants: string[] = [];
const storage = new Map<string, string>();

jest.mock('../../api/push', () => ({
  __esModule: true,
  grantPushConsent: (platform: string) => {
    if (grantFails) return Promise.reject(new Error('network'));
    grants.push(platform);
    return Promise.resolve();
  },
}));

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

import { flushPendingPushConsent, hasPendingPushConsent, submitPushConsent } from '../pushConsent';

beforeEach(() => {
  grantFails = false;
  grants.length = 0;
  storage.clear();
});

describe('submitPushConsent', () => {
  it('успех — отправлено, очередь пуста', async () => {
    expect(await submitPushConsent('ios')).toBe(true);
    expect(grants).toEqual(['ios']);
    expect(await hasPendingPushConsent()).toBe(false);
  });

  it('сбой сети — согласие НЕ теряется, а встаёт в очередь', async () => {
    grantFails = true;
    expect(await submitPushConsent('android')).toBe(false);
    expect(grants).toEqual([]);
    expect(await hasPendingPushConsent()).toBe(true);
  });

  it('не бросает наружу: человек не должен разбираться с нашей сетью', async () => {
    grantFails = true;
    await expect(submitPushConsent('android')).resolves.toBe(false);
  });
});

describe('flushPendingPushConsent', () => {
  it('досылает согласие при следующей регистрации токена', async () => {
    grantFails = true;
    await submitPushConsent('android');
    grantFails = false;
    await flushPendingPushConsent();
    expect(grants).toEqual(['android']);
    expect(await hasPendingPushConsent()).toBe(false);
  });

  it('очередь пуста — сети не касаемся вовсе', async () => {
    await flushPendingPushConsent();
    expect(grants).toEqual([]);
  });

  it('досыл не удался — пометка остаётся до следующего старта', async () => {
    grantFails = true;
    await submitPushConsent('ios');
    await flushPendingPushConsent();
    expect(await hasPendingPushConsent()).toBe(true);
  });

  it('платформа сохраняется в очереди — строка аудита не теряет её', async () => {
    grantFails = true;
    await submitPushConsent('ios');
    grantFails = false;
    await flushPendingPushConsent();
    expect(grants).toEqual(['ios']);
  });
});
