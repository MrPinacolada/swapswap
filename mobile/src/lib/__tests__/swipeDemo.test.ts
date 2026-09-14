/**
 * Демо жеста в ленте: когда показывать и когда перестать (owner 2026-09-14).
 *
 * Две границы. Сессионная: первое касание колоды гасит демо до перезапуска. Постоянная: лайк И
 * дизлайк — механика понята, и демо не возвращается никогда; это знание установки живёт в кэше
 * приложения, не на бэке. Одного направления мало: человек, который только лайкает, второй
 * половины жеста ещё не видел.
 */
const storage = new Map<string, string>();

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

const KEY = 'swap.feed.swipeDemo';
const flush = () => new Promise<void>((r) => setTimeout(r, 0));

type Demo = typeof import('../swipeDemo');

async function load(stored?: string): Promise<Demo> {
  storage.clear();
  if (stored != null) storage.set(KEY, stored);
  jest.resetModules();
  // Перезагрузка модуля с разными записями в кэше — сам предмет теста: гидрация идёт на загрузке.
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const mod = require('../swipeDemo') as Demo;
  await flush(); // гидрация на загрузке модуля
  return mod;
}

describe('swipeDemo', () => {
  it('свежая установка: демо показывается', async () => {
    const d = await load();
    expect(d.shouldDemo()).toBe(true);
  });

  it('первое касание гасит демо, но НЕ записывает ничего на диск', async () => {
    const d = await load();
    d.noteTouched();
    expect(d.shouldDemo()).toBe(false);
    expect(storage.has(KEY)).toBe(false);
  });

  it('одного направления мало: после лайка демо ещё вернётся в следующей сессии', async () => {
    const d = await load();
    d.noteSwipe('take');
    await flush();
    expect(JSON.parse(storage.get(KEY) ?? '{}')).toEqual({ take: true, skip: false });
    // Новая сессия: касания ещё не было, второй половины жеста человек не видел.
    const next = await load(storage.get(KEY));
    expect(next.shouldDemo()).toBe(true);
  });

  it('лайк И дизлайк — демо больше не показывается никогда, и это переживает перезапуск', async () => {
    const d = await load();
    d.noteSwipe('take');
    d.noteSwipe('skip');
    await flush();
    expect(JSON.parse(storage.get(KEY) ?? '{}')).toEqual({ take: true, skip: true });
    expect(d.shouldDemo()).toBe(false);
    const next = await load(storage.get(KEY));
    expect(next.shouldDemo()).toBe(false);
  });

  it('битая запись в кэше читается как свежая установка, а не как ошибка', async () => {
    const d = await load('{not json');
    expect(d.shouldDemo()).toBe(true);
    const e = await load('"строка"');
    expect(e.shouldDemo()).toBe(true);
  });

  it('повтор того же направления диск не трогает', async () => {
    const d = await load();
    d.noteSwipe('skip');
    await flush();
    const once = storage.get(KEY);
    d.noteSwipe('skip');
    await flush();
    expect(storage.get(KEY)).toBe(once);
  });
});
