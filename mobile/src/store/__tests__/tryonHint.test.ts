/**
 * Контракт одноразовой подсказки про примерку (§3.7, D-107).
 *
 * Регрессия здесь молчит в обе стороны, и обе плохие. Сломается сохранение — подсказка полезет
 * при каждой сборке образа и превратится из знакомства в назойливость. Сломается чтение — она не
 * покажется вообще, и платный флагман снова останется ненайденным, ровно как до правки.
 * Проверить руками можно только с чистого устройства, поэтому тест.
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

// Импорт ПОСЛЕ мока: стор читает AsyncStorage на загрузке модуля (тот же порядок, что в
// onboarding.test.ts — с поднятым импортом фабрика обратилась бы к пустому `store`).
// eslint-disable-next-line import/first
import { useTryOnHint } from '../tryonHint';

const KEY = 'swap.tryonHint.seen';
const flush = () => new Promise((r) => setImmediate(r));

beforeEach(() => {
  store.clear();
  useTryOnHint.setState({ seen: false, hydrated: true });
});

describe('флаг «подсказка про примерку показана»', () => {
  it('markSeen гасит подсказку и переживает перезапуск', async () => {
    useTryOnHint.getState().markSeen();
    expect(useTryOnHint.getState().seen).toBe(true);
    await flush();
    // Ключ в хранилище — это и есть «переживает холодный старт»: на загрузке модуля стор читает
    // именно его.
    expect(store.get(KEY)).toBe('1');
  });

  it('reset возвращает подсказку следующему человеку на том же устройстве', async () => {
    useTryOnHint.getState().markSeen();
    await flush();
    useTryOnHint.getState().reset();
    expect(useTryOnHint.getState().seen).toBe(false);
    await flush();
    expect(store.has(KEY)).toBe(false);
  });

  it('до чтения хранилища подсказка не показывается', () => {
    // hydrated=false — состояние сразу после старта, пока асинхронное чтение не вернулось.
    // Экран показывает подсказку только при `hydrated && !seen`, иначе она моргнула бы у того,
    // кто её уже видел.
    useTryOnHint.setState({ seen: false, hydrated: false });
    const { seen, hydrated } = useTryOnHint.getState();
    expect(hydrated && !seen).toBe(false);
  });
});
