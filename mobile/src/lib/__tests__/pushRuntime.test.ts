/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока
   читают состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ.
   Правило здесь неприменимо по устройству jest, а не по нашей неаккуратности. */
/**
 * Приём пуша: молчим ли в форграунде, склеиваем ли по сделке, куда уводит тап.
 *
 * Правило «в форграунде молчим» проверяется здесь, а не глазами, ровно потому, что глазами его
 * проверить труднее всего: дубль виден только если поймать момент, когда WS-тост и системный
 * баннер приходят в одну секунду.
 */
type Behavior = { shouldShowBanner: boolean; shouldShowList: boolean; shouldPlaySound: boolean };

let appState = 'background';
let navReady = true;
let signedIn = true;
const navigated: { route: string; params?: unknown }[] = [];
const scheduled: { identifier?: string; title?: string | null; channelId?: string }[] = [];
const dismissed: string[] = [];
const tracked: { type: string; props?: Record<string, unknown> }[] = [];
let autoRegistrationDisabled = false;
let lastResponse: unknown = null;

let handler: { handleNotification: (n: unknown) => Promise<Behavior> } | null = null;
let onResponse: ((r: unknown) => void) | null = null;

jest.mock('react-native', () => ({
  get AppState() {
    return { currentState: appState };
  },
}));

jest.mock('expo-notifications', () => ({
  __esModule: true,
  setNotificationHandler: (h: never) => {
    handler = h;
  },
  addNotificationResponseReceivedListener: (l: never) => {
    onResponse = l;
    return { remove: () => undefined };
  },
  getLastNotificationResponse: () => lastResponse,
  clearLastNotificationResponse: () => {
    lastResponse = null;
  },
  setAutoServerRegistrationEnabledAsync: (enabled: boolean) => {
    autoRegistrationDisabled = enabled === false;
    return Promise.resolve();
  },
  scheduleNotificationAsync: (req: {
    identifier?: string;
    content: { title?: string | null };
    trigger?: { channelId?: string };
  }) => {
    scheduled.push({
      identifier: req.identifier,
      title: req.content.title,
      channelId: req.trigger?.channelId,
    });
    return Promise.resolve('id');
  },
  dismissNotificationAsync: (id: string) => {
    dismissed.push(id);
    return Promise.resolve();
  },
}));

jest.mock('../../navigation/ref', () => ({
  __esModule: true,
  navigationRef: {
    isReady: () => navReady,
    getRootState: () => ({ routes: [{ name: 'Tabs' }] }),
    navigate: (route: string, params?: unknown) => {
      navigated.push({ route, params });
    },
  },
}));

jest.mock('../../store/auth', () => ({
  __esModule: true,
  useAuth: {
    getState: () => ({ signedIn }),
    subscribe: () => () => undefined,
  },
}));


jest.mock('../registerForPush', () => ({
  __esModule: true,
  installPushTokenListener: () => () => undefined,
  registerForPush: () => Promise.resolve('registered'),
}));

jest.mock('../telemetry', () => ({
  __esModule: true,
  track: (type: string, props?: Record<string, unknown>) => {
    tracked.push({ type, props });
  },
}));

import { pushCopyFor } from '../pushCopy';
import { collapseKeyFor, decidePresentation, installPushRuntime } from '../pushRuntime';

installPushRuntime();

const notification = (data: unknown, title: string | null = null, body: string | null = null) => ({
  request: { identifier: 'n1', content: { title, body, data } },
});

beforeEach(() => {
  appState = 'background';
  navReady = true;
  signedIn = true;
  navigated.length = 0;
  scheduled.length = 0;
  dismissed.length = 0;
  tracked.length = 0;
});

describe('decidePresentation', () => {
  it('в форграунде молчим ВСЕГДА, включая сообщения', () => {
    // У событий уже есть in-app сигнал: тост, сокет, экран. Пуш поверх них — второй сигнал об
    // одном и том же в одну секунду.
    expect(decidePresentation({ appState: 'active', hasCopy: true, known: true })).toBe('suppress');
    expect(decidePresentation({ appState: 'active', hasCopy: false, known: true })).toBe('suppress');
  });

  it('в фоне показываем то, что прислал сервер, если текст уже есть', () => {
    expect(decidePresentation({ appState: 'background', hasCopy: true, known: true })).toBe('show');
  });

  it('в фоне дорисовываем текст сами, если пришёл только конверт', () => {
    expect(decidePresentation({ appState: 'background', hasCopy: false, known: true })).toBe('render_locally');
  });

  it('чужое уведомление без текста не глотаем', () => {
    expect(decidePresentation({ appState: 'inactive', hasCopy: false, known: false })).toBe('show');
  });
});

describe('collapseKeyFor — одна сущность = одна карточка', () => {
  it('все шаги одной примерки делят ключ', () => {
    expect(collapseKeyFor({ eventType: 'look:tryon_partial', entityId: 3 })).toBe('look:3');
    expect(collapseKeyFor({ eventType: 'look:tryon_done', entityId: 3 })).toBe('look:3');
  });

  it('разные сущности не склеиваются', () => {
    expect(collapseKeyFor({ eventType: 'look:tryon_done', entityId: 1 })).not.toBe(
      collapseKeyFor({ eventType: 'look:tryon_done', entityId: 2 }),
    );
  });

  it('без сущности — ключ домена', () => {
    expect(collapseKeyFor({ eventType: 'billing:credited', entityId: null })).toBe('billing:0');
  });
});

describe('обработчик показа', () => {
  it('форграунд — ни баннера, ни звука, ни строки в шторке', async () => {
    appState = 'active';
    const b = await handler!.handleNotification(
      notification({ event_type: 'stylist:answered', entity_id: 1 }),
    );
    expect(b).toEqual({
      shouldShowBanner: false,
      shouldShowList: false,
      shouldPlaySound: false,
      shouldSetBadge: false,
    });
    expect(scheduled).toHaveLength(0);
  });

  it('data-only в фоне: рисуем локально в свой канал и гасим пустой оригинал', async () => {
    const b = await handler!.handleNotification(
      notification({ event_type: 'look:tryon_done', entity_id: 42 }),
    );
    expect(b.shouldShowBanner).toBe(false);
    // Текст клиент берёт из СВОЕГО реестра — сверяемся с ним, а не с копипастой строки: тест
    // про «нарисовали локально и в свой канал», а не про формулировку.
    expect(scheduled).toEqual([
      { identifier: 'look:42', title: pushCopyFor('look:tryon_done').title, channelId: pushCopyFor('look:tryon_done').channel },
    ]);
  });

  it('пуш с готовым текстом показывается как есть, второй раз не рисуется', async () => {
    const b = await handler!.handleNotification(
      notification({ event_type: 'look:tryon_done', entity_id: 42 }, 'Образ готов', 'Открой.'),
    );
    expect(b.shouldShowBanner).toBe(true);
    expect(scheduled).toHaveLength(0);
  });
});

describe('тап', () => {
  it('готовая примерка уводит на «Сегодня» и снимает карточку', async () => {
    onResponse!({ notification: notification({ event_type: 'look:tryon_done', entity_id: 42 }) });
    await Promise.resolve();
    await Promise.resolve();
    expect(navigated).toEqual([{ route: 'Tabs', params: { screen: 'Today' } }]);
    expect(dismissed).toEqual(['look:42']);
  });

  it('меряет, какие категории реально открывают', async () => {
    onResponse!({ notification: notification({ event_type: 'mood:ready', entity_id: 8 }) });
    await Promise.resolve();
    expect(tracked).toEqual([
      { type: 'client:push_opened', props: { event_type: 'mood:ready' } },
    ]);
  });

  it('iOS: данных в content.data нет — конверт из полного payload (07.10)', async () => {
    onResponse!({
      notification: {
        request: {
          identifier: 'n1',
          content: { title: 'Новый образ', body: 'x', data: null },
          trigger: { type: 'push', payload: { aps: {}, event_type: 'shop:look', entity_id: 0 } },
        },
      },
    });
    await Promise.resolve();
    await Promise.resolve();
    expect(navigated).toEqual([{ route: 'Tabs', params: { screen: 'Shops' } }]);
  });

  it('до логина не трогает навигацию', async () => {
    signedIn = false;
    onResponse!({ notification: notification({ event_type: 'today:ready', entity_id: 1 }) });
    await Promise.resolve();
    await Promise.resolve();
    expect(navigated).toHaveLength(0);
  });

  it('чужое уведомление навигацию не трогает и телеметрию не пишет', async () => {
    onResponse!({ notification: notification({ hello: 'world' }) });
    await Promise.resolve();
    expect(navigated).toHaveLength(0);
    expect(tracked).toHaveLength(0);
  });
});

describe('условие лицензионного гейта', () => {
  it('авто-регистрация токена на серверах Expo выключена явно', () => {
    expect(autoRegistrationDisabled).toBe(true);
  });
});
