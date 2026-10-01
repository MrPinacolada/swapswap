/**
 * Частота шторки «подключи Telegram-бота» в профиле.
 *
 * Регрессия здесь тихая в обе стороны и обе плохи: слишком часто — человек получает шторку
 * поверх экрана, куда пришёл за балансом (ровно то, на что пожаловались 2026-09-02); слишком
 * редко или никогда — он просто не узнаёт про бота и не понимает, почему не приходят
 * уведомления. Поэтому под замком и то, и другое: и что показов НЕ каждый раз, и что первый
 * показ на месте.
 */
const store = new Map<string, string>();

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(store.get(k) ?? null),
    setItem: (k: string, v: string) => {
      store.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      store.delete(k);
      return Promise.resolve();
    },
  },
}));

import {
  TG_SHEET_EVERY,
  countProfileVisitAndDecide,
  resetProfileVisits,
  shouldShowTgSheet,
} from '../tgNudge';

const KEY = 'swap.tg.profileVisits';

describe('на каком по счёту заходе показывать шторку', () => {
  it('первый заход показывает: иначе про бота узнают в лучшем случае через неделю', () => {
    expect(shouldShowTgSheet(1)).toBe(true);
  });

  it('следующие девять молчат', () => {
    for (let v = 2; v <= 10; v++) expect(shouldShowTgSheet(v)).toBe(false);
  });

  it('дальше ровно каждый десятый', () => {
    expect(shouldShowTgSheet(11)).toBe(true);
    expect(shouldShowTgSheet(21)).toBe(true);
    expect(shouldShowTgSheet(101)).toBe(true);
    expect(shouldShowTgSheet(12)).toBe(false);
    expect(shouldShowTgSheet(20)).toBe(false);
  });

  it('битое значение молчит, а не показывает каждый раз', () => {
    // Молчание безопаснее: испорченное хранилище не должно возвращать прежнее поведение.
    expect(shouldShowTgSheet(0)).toBe(false);
    expect(shouldShowTgSheet(-5)).toBe(false);
    expect(shouldShowTgSheet(Number.NaN)).toBe(false);
  });

  it('шаг ровно 10 — число из требования владельца, а не из головы', () => {
    expect(TG_SHEET_EVERY).toBe(10);
  });
});

describe('счётчик заходов', () => {
  beforeEach(() => store.clear());

  it('за 30 заходов показывает ровно трижды', async () => {
    const shown: number[] = [];
    for (let i = 1; i <= 30; i++) {
      if (await countProfileVisitAndDecide()) shown.push(i);
    }
    expect(shown).toEqual([1, 11, 21]);
    expect(store.get(KEY)).toBe('30');
  });

  it('переживает перезапуск приложения: счёт продолжается, а не начинается заново', async () => {
    store.set(KEY, '10');
    await expect(countProfileVisitAndDecide()).resolves.toBe(true); // 11-й
    await expect(countProfileVisitAndDecide()).resolves.toBe(false); // 12-й
  });

  it('сброс возвращает отсчёт к началу: отвязал бота — первая шторка снова к месту', async () => {
    store.set(KEY, '47');
    await resetProfileVisits();
    expect(store.has(KEY)).toBe(false);
    await expect(countProfileVisitAndDecide()).resolves.toBe(true);
  });

  it('мусор в хранилище не ломает отсчёт', async () => {
    store.set(KEY, 'не число');
    await expect(countProfileVisitAndDecide()).resolves.toBe(true); // считается первым
    expect(store.get(KEY)).toBe('1');
  });
});

describe('где вообще зовём в бота (owner 2026-10-01)', () => {
  const load = (os: 'ios' | 'android'): boolean => {
    let value = false;
    jest.isolateModules(() => {
      jest.doMock('react-native', () => ({ Platform: { OS: os } }));
      value = (require('../tgNudge') as typeof import('../tgNudge')).TG_NUDGES;
    });
    jest.dontMock('react-native');
    return value;
  };

  it('iOS: зовём, кассы в приложении нет и бот единственный канал пополнения', () => {
    expect(load('ios')).toBe(true);
  });

  it('Android: молчим, касса в самом приложении', () => {
    expect(load('android')).toBe(false);
  });
});
