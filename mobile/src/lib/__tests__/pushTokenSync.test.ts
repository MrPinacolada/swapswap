/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока читают
   состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Выключили уведомления в системе → токен снят → СОГЛАСИЕ НЕ ОТОЗВАНО (D-129, владелец 31.08).
 *
 * Главный инвариант файла — второй, и он про то, чего быть НЕ ДОЛЖНО. До объединения галок этот
 * модуль назывался `pushConsentSync.ts` и по выключенным уведомлениям дёргал
 * `DELETE /users/me/push-consent`. Тогда это было верно: согласие на доставку было отдельное, без
 * своего тумблера в приложении, и системная настройка работала его единственным выключателем.
 *
 * Владелец свёл все трансграничные согласия в одно, и на нём теперь держатся ещё нейромодерация
 * фото и примерка. Прежний автоотзыв после этого стал бы тихой поломкой худшего сорта: человек
 * выключает уведомления — и теряет возможность публиковать вещи, без единого сообщения и без
 * какой-либо видимой связи между этими двумя вещами. Ошибка такого рода не всплывает в логах и не
 * ловится глазами при ревью — поэтому она заперта тестом здесь.
 */
let permission = 'granted';
let signedIn = true;
let pending: unknown = null;
let native = true;
const unregisters: number[] = [];
const apiCalls: string[] = [];

jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

// Модуль `api/push` больше НЕ содержит ни `grantPushConsent`, ни `revokePushConsent`. Мок отдаёт
// прокси, который запоминает ЛЮБОЕ обращение: если кто-нибудь вернёт сюда вызов согласия, тест
// увидит его по имени, а не упадёт с невнятным «is not a function».
jest.mock('../../api/push', () => ({
  __esModule: true,
  registerPushToken: (...args: unknown[]) => {
    apiCalls.push(`registerPushToken(${args.length})`);
    return Promise.resolve();
  },
  unregisterPushToken: () => {
    apiCalls.push('unregisterPushToken');
    return Promise.resolve();
  },
}));

jest.mock('../../store/auth', () => ({
  __esModule: true,
  useAuth: { getState: () => ({ signedIn }) },
}));

jest.mock('../../store/push', () => ({
  __esModule: true,
  usePushPrimer: { getState: () => ({ pending }) },
}));

jest.mock('../pushNative', () => ({
  __esModule: true,
  get pushNativeAvailable() {
    return native;
  },
}));

jest.mock('../registerForPush', () => ({
  __esModule: true,
  getPushPermission: () => Promise.resolve(permission),
  unregisterForPush: () => {
    unregisters.push(Date.now());
    return Promise.resolve();
  },
}));

import * as pushApi from '../../api/push';
import { shouldDropPushToken, syncPushTokenWithOs } from '../pushTokenSync';

beforeEach(() => {
  permission = 'granted';
  signedIn = true;
  pending = null;
  native = true;
  unregisters.length = 0;
  apiCalls.length = 0;
});

describe('shouldDropPushToken', () => {
  const base = { supported: true, signedIn: true, permission: 'denied' as const };

  it('уведомления в системе выключены — токен снимаем', () => {
    expect(shouldDropPushToken(base)).toBe(true);
    // `undetermined` тоже: доставки нет и в этом случае, а токен на сервере есть.
    expect(shouldDropPushToken({ ...base, permission: 'undetermined' })).toBe(true);
  });

  it('всё работает — не трогаем', () => {
    expect(shouldDropPushToken({ ...base, permission: 'granted' })).toBe(false);
  });

  it('сборка без нативной части — НЕ снимаем', () => {
    // Там разрешение читается как `undetermined` ВСЕГДА (`getPushPermission` при отсутствии
    // модуля). Без этой проверки один запуск Expo Go снял бы токен настоящей сборки.
    expect(shouldDropPushToken({ ...base, supported: false })).toBe(false);
  });

  it('без сессии — DELETE получил бы 401 и токен пережил бы выход', () => {
    expect(shouldDropPushToken({ ...base, signedIn: false })).toBe(false);
  });
});

describe('syncPushTokenWithOs', () => {
  it('ВЫКЛЮЧИЛИ УВЕДОМЛЕНИЯ → ТОКЕН СНЯТ, СОГЛАСИЕ НЕ ОТОЗВАНО', async () => {
    permission = 'denied';
    expect(await syncPushTokenWithOs()).toBe('dropped');
    expect(unregisters).toHaveLength(1);

    // Вот ради чего этот тест существует. Согласие ОДНО на все трансграничные цели: тем же флагом
    // гейтятся нейромодерация фото вещи и примерка. Автоотзыв отсюда означал бы, что человек,
    // выключивший уведомления, молча теряет публикацию вещей.
    expect(apiCalls).toEqual([]);
    expect(pushApi).not.toHaveProperty('revokePushConsent');
    expect(pushApi).not.toHaveProperty('grantPushConsent');
  });

  it('уведомления работают — ни одного запроса', async () => {
    expect(await syncPushTokenWithOs()).toBe('kept');
    expect(unregisters).toEqual([]);
  });

  it('открыта шторка праймера — не снимаем токен на полпути', async () => {
    // Человек прямо сейчас включает уведомления: системный диалог может быть ещё не отвечен, а
    // регистрация случится через секунду. Гоняться с ней нечего.
    permission = 'undetermined';
    pending = { trigger: 'banner', role: 'taker', source: 'user' };
    expect(await syncPushTokenWithOs()).toBe('skip');
    expect(unregisters).toEqual([]);
  });

  it('сборка без нативной части не снимает ничего', async () => {
    native = false;
    permission = 'undetermined';
    expect(await syncPushTokenWithOs()).toBe('skip');
    expect(unregisters).toEqual([]);
  });

  it('без сессии — не ходим в сеть вовсе', async () => {
    permission = 'denied';
    signedIn = false;
    expect(await syncPushTokenWithOs()).toBe('skip');
    expect(unregisters).toEqual([]);
  });

  it('два одновременных вызова дают ОДИН DELETE', async () => {
    // Слушателей два: старт и каждый фореграунд. Без защёлки один и тот же DELETE ушёл бы дважды.
    permission = 'denied';
    const [a, b] = await Promise.all([syncPushTokenWithOs(), syncPushTokenWithOs()]);
    expect([a, b].filter((r) => r === 'dropped')).toHaveLength(1);
    expect(unregisters).toHaveLength(1);
  });
});
