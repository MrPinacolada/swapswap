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
const favTabs: string[] = [];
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

jest.mock('../../store/deals', () => ({
  __esModule: true,
  useDeals: {
    getState: () => ({
      setFavTab: (tab: string) => {
        favTabs.push(tab);
      },
    }),
  },
}));

jest.mock('../wardrobe', () => ({ __esModule: true, WARDROBE_ENABLED: true }));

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
  favTabs.length = 0;
});

describe('decidePresentation', () => {
  it('в форграунде молчим ВСЕГДА, включая сообщения', () => {
    // У каждого события релиза 1 уже есть in-app сигнал: тост, счётчик, церемония. Пуш поверх них
    // — второй сигнал об одном и том же в одну секунду.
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

describe('collapseKeyFor — одна сделка = одна карточка', () => {
  it('все события одной сделки делят ключ', () => {
    expect(collapseKeyFor({ eventType: 'deal:requested', entityId: 42 })).toBe('deal:42');
    expect(collapseKeyFor({ eventType: 'deal:message', entityId: 42 })).toBe('deal:42');
    expect(collapseKeyFor({ eventType: 'deal:completed', entityId: 42 })).toBe('deal:42');
  });

  it('разные сделки не склеиваются', () => {
    expect(collapseKeyFor({ eventType: 'deal:message', entityId: 1 })).not.toBe(
      collapseKeyFor({ eventType: 'deal:message', entityId: 2 }),
    );
  });

  it('остальное склеивается по своей сущности', () => {
    expect(collapseKeyFor({ eventType: 'item:moderated:active', entityId: 7 })).toBe('item:7');
    expect(collapseKeyFor({ eventType: 'look:tryon_done', entityId: 3 })).toBe('look:3');
    expect(collapseKeyFor({ eventType: 'billing:credited', entityId: null })).toBe('billing:0');
  });
});

describe('обработчик показа', () => {
  it('форграунд — ни баннера, ни звука, ни строки в шторке', async () => {
    appState = 'active';
    const b = await handler!.handleNotification(
      notification({ event_type: 'deal:message', entity_id: 1 }),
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
      notification({ event_type: 'deal:accepted', entity_id: 42 }),
    );
    expect(b.shouldShowBanner).toBe(false);
    // Текст клиент берёт из СВОЕГО реестра — сверяемся с ним, а не с копипастой строки: тест
    // про «нарисовали локально и в свой канал», а не про формулировку.
    expect(scheduled).toEqual([
      { identifier: 'deal:42', title: pushCopyFor('deal:accepted').title, channelId: 'deal' },
    ]);
  });

  it('пуш с готовым текстом показывается как есть, второй раз не рисуется', async () => {
    const b = await handler!.handleNotification(
      notification({ event_type: 'deal:accepted', entity_id: 42 }, 'Тебя выбрали', 'Открой чат.'),
    );
    expect(b.shouldShowBanner).toBe(true);
    expect(scheduled).toHaveLength(0);
  });
});

describe('тап', () => {
  it('событие сделки уводит в сегмент «Сделки» и снимает карточку', async () => {
    onResponse!({ notification: notification({ event_type: 'deal:message', entity_id: 42 }) });
    await Promise.resolve();
    await Promise.resolve();
    expect(favTabs).toEqual(['deals']);
    expect(navigated).toEqual([{ route: 'Tabs', params: { screen: 'Favorites' } }]);
    expect(dismissed).toEqual(['deal:42']);
  });

  it('меряет, какие категории реально открывают', async () => {
    onResponse!({ notification: notification({ event_type: 'item:moderated:rejected', entity_id: 8 }) });
    await Promise.resolve();
    expect(tracked).toEqual([
      { type: 'client:push_opened', props: { event_type: 'item:moderated:rejected' } },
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
    expect(navigated).toEqual([{ route: 'ShopLook', params: undefined }]);
  });

  it('до логина не трогает навигацию', async () => {
    signedIn = false;
    onResponse!({ notification: notification({ event_type: 'deal:accepted', entity_id: 1 }) });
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
