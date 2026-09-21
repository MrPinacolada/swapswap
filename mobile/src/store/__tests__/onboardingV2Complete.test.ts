/**
 * Завершение онбординга v2 (D-0.29): локальная отметка ставится сразу и по аккаунту, POST уходит
 * через порт, сетевая ошибка человека не запирает (отметка остаётся и повторяется), повтор
 * завершения и повтор POST идемпотентны — один запрос в полёте, второй не плодится. Подтверждение
 * сервера снимает отметку: дальше показ решает только он (сброс версии в базе покажет проход
 * снова, а не упрётся в локальный флаг).
 */
const disk = new Map<string, string>();

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(disk.get(k) ?? null),
    setItem: (k: string, v: string) => {
      disk.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      disk.delete(k);
      return Promise.resolve();
    },
  },
}));

// eslint-disable-next-line import/first
import { installOnboardingCompleter, useOnboarding } from '../onboarding';

const SEEN = 'swap.onboarding.seen';
const DONE = 'swap.onboarding.v2.doneFor';
const CONFIRMED = 'swap.onboarding.v2.confirmed';
const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

beforeEach(() => {
  disk.clear();
  useOnboarding.setState({ seen: false, hydrated: true, v2DoneUserId: null, v2Confirmed: false });
  installOnboardingCompleter(null);
});

describe('completeV2', () => {
  it('локально: seen и отметка «прошёл» за этим аккаунтом, всё на диске', async () => {
    useOnboarding.getState().completeV2(7);
    const s = useOnboarding.getState();
    expect(s.seen).toBe(true);
    expect(s.v2DoneUserId).toBe(7);
    await flush();
    expect(disk.get(SEEN)).toBe('1');
    expect(disk.get(DONE)).toBe('7');
  });

  it('без порта (флаг выключен, тесты) — только диск, отметка ждёт подтверждения', async () => {
    useOnboarding.getState().completeV2(7);
    await flush();
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);
    expect(useOnboarding.getState().v2Confirmed).toBe(false);
  });

  it('POST дошёл — отметка снята, установка помечена подтверждённой', async () => {
    const post = jest.fn(() => Promise.resolve());
    installOnboardingCompleter(post);
    useOnboarding.getState().completeV2(7);
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    expect(useOnboarding.getState().v2Confirmed).toBe(true);
    expect(disk.has(DONE)).toBe(false);
    expect(disk.get(CONFIRMED)).toBe('1');
  });

  it('сетевая ошибка не запирает: отметка остаётся, повтор уходит позже', async () => {
    const post = jest
      .fn<Promise<void>, []>()
      .mockRejectedValueOnce(new Error('нет сети'))
      .mockResolvedValueOnce(undefined);
    installOnboardingCompleter(post);
    useOnboarding.getState().completeV2(7);
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    // Гейт навигатора уже закрыт (v2DoneUserId), человек в приложении.
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);
    expect(disk.get(DONE)).toBe('7');
    // Следующее чтение профиля повторяет запрос.
    useOnboarding.getState().retryPendingV2();
    await flush();
    expect(post).toHaveBeenCalledTimes(2);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
  });

  it('идемпотентно: второе завершение и повтор во время полёта не плодят запросов', async () => {
    let resolve: () => void = () => undefined;
    const post = jest.fn(() => new Promise<void>((r) => (resolve = r)));
    installOnboardingCompleter(post);
    useOnboarding.getState().completeV2(7);
    useOnboarding.getState().completeV2(7);
    useOnboarding.getState().retryPendingV2();
    expect(post).toHaveBeenCalledTimes(1);
    resolve();
    await flush();
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    useOnboarding.getState().retryPendingV2(); // ждать нечего
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('без id (профиль не ответил): один выстрел, ожидания нет — повторять не за кого', async () => {
    const post = jest.fn(() => Promise.reject(new Error('нет сети')));
    installOnboardingCompleter(post);
    useOnboarding.getState().completeV2(null);
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    expect(useOnboarding.getState().seen).toBe(true);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
  });

  it('confirmV2 снимает отметку только у своего аккаунта', () => {
    useOnboarding.setState({ v2DoneUserId: 7 });
    useOnboarding.getState().confirmV2(3);
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);
    expect(useOnboarding.getState().v2Confirmed).toBe(false);
    useOnboarding.getState().confirmV2(7);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    expect(useOnboarding.getState().v2Confirmed).toBe(true);
  });

  it('reset (регистрация нового номера) стирает seen, но не отметку v2: она по id', () => {
    useOnboarding.getState().completeV2(7);
    useOnboarding.getState().reset();
    expect(useOnboarding.getState().seen).toBe(false);
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);
  });
});
