/**
 * L9: проводка общей очереди свайпов. Повод повторить сразу — не backoff, а событие: стор связи
 * сказал «связь вернулась» или приложение вышло на передний план. Проверяем именно проводку:
 * решение, упавшее офлайн, уходит на переходе `offline → online`, без ожидания таймера.
 */
const appStateHandlers: ((s: string) => void)[] = [];

jest.mock('react-native', () => ({
  AppState: {
    addEventListener: (_: string, h: (s: string) => void) => {
      appStateHandlers.push(h);
      return { remove: () => undefined };
    },
  },
}));

/* eslint-disable import/first -- `jest.mock` поднимается выше импортов (приём соседних тестов). */
import { useConnectivity } from '../../store/connectivity';
import { swipeQueue } from '../swipeQueue';
/* eslint-enable import/first */

const offlineError = Object.assign(new Error('network'), { status: 0 });

beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

it('офлайн-свайп уходит, как только связь вернулась', async () => {
  let online = false;
  const delivered: number[] = [];
  const task = () => (online ? (delivered.push(42), Promise.resolve()) : Promise.reject(offlineError));

  useConnectivity.setState({ offline: true });
  await swipeQueue.run('free:42', task).catch(() => undefined);
  expect(swipeQueue.size).toBe(1);

  online = true;
  useConnectivity.setState({ offline: false, recovered: true });
  await jest.advanceTimersByTimeAsync(0); // backoff (2 с) ещё не наступил — сработал повод
  expect(delivered).toEqual([42]);
  expect(swipeQueue.size).toBe(0);
});

it('выход на передний план тоже досылает очередь', async () => {
  let online = false;
  const delivered: number[] = [];
  const task = () => (online ? (delivered.push(7), Promise.resolve()) : Promise.reject(offlineError));
  await swipeQueue.run('shop:7', task).catch(() => undefined);

  online = true;
  appStateHandlers.forEach((h) => h('active'));
  await jest.advanceTimersByTimeAsync(0);
  expect(delivered).toEqual([7]);
});

describe('проводка вокруг очереди', () => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { readFileSync } = require('node:fs') as typeof import('node:fs');
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { join } = require('node:path') as typeof import('node:path');
  const src = (rel: string): string => readFileSync(join(__dirname, '..', '..', rel), 'utf8');

  it('выход из аккаунта очищает очередь', () => {
    expect(src('store/auth.ts')).toMatch(/signOut: \(\) => \{[\s\S]*?swipeQueue\.clear\(\);[\s\S]*?signedIn: false/);
  });

  it('ручное решение на экране товара снимает ждущий повтор той же карточки', () => {
    expect(src('screens/shop2/ShopProduct2Screen.tsx')).toMatch(
      /swipeQueue\.drop\(`shop:\$\{product\.id\}`\);\s*\(next \? favoriteProduct/,
    );
  });

  it('снятие скрытия в ленте идёт тем же ключом карточки, что и скип', () => {
    expect(src('screens/shop2/ShopFeed2Screen.tsx')).toMatch(
      /swipeQueue\.run\(`shop:\$\{p\.id\}`, \(\) => reclaimShopMissed\(p\.id\)\)/,
    );
  });
});
