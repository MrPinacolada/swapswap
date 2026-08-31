/**
 * Контракт флага онбординга. Регрессия здесь молчит: приложение работает, просто человек,
 * впервые его открывший, не видит ни объяснения баллов, ни слоёв — и узнать об этом можно
 * только вручную с чистого устройства (owner поймал на симуляторе 2026-08-06).
 *
 * Флаг живёт на УСТАНОВКУ, ключа на пользователя нет, поэтому `reset()` — единственный способ
 * вернуть онбординг следующему человеку на том же устройстве. Его дёргает auth-стор ровно в
 * одном месте: на регистрации нового номера. Что выход из сессии флаг НЕ трогает (B-92) —
 * заперто отдельно, в authOnboarding.test.ts.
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

// Импорт обязан идти ПОСЛЕ мока: onboarding.ts читает AsyncStorage прямо на загрузке модуля,
// и с поднятым наверх импортом фабрика мока обратилась бы к ещё не инициализированному `store`.
// eslint-disable-next-line import/first
import { useOnboarding } from '../onboarding';

const KEY = 'swap.onboarding.seen';
const flush = () => new Promise((r) => setImmediate(r));

beforeEach(() => {
  store.clear();
  useOnboarding.setState({ seen: false, hydrated: true });
});

describe('флаг «онбординг показан»', () => {
  it('markSeen помечает и в памяти, и на диске', async () => {
    useOnboarding.getState().markSeen();
    expect(useOnboarding.getState().seen).toBe(true);
    await flush();
    expect(store.get(KEY)).toBe('1');
  });

  it('reset снимает отметку и стирает ключ — следующий вход покажет онбординг', async () => {
    useOnboarding.getState().markSeen();
    await flush();
    useOnboarding.getState().reset();
    expect(useOnboarding.getState().seen).toBe(false);
    await flush();
    expect(store.has(KEY)).toBe(false);
  });

  it('reset НЕ сбрасывает hydrated — иначе навигатор моргнёт сплэшем', () => {
    useOnboarding.getState().reset();
    expect(useOnboarding.getState().hydrated).toBe(true);
  });
});
