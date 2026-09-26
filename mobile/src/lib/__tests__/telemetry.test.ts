/**
 * P3 (code-fixes.md §3.3, гейт business-analyst FR-A3): очередь телеметрии ДО логина.
 *
 * Зачем под тестом. Ошибка здесь не видна ни на одном экране и не ловится ни тайпчеком, ни
 * ревью диффа: она проявляется строкой в `analytics_events`, где анонимный pre-auth эпизод
 * оказался приписан конкретному аккаунту (серверный `session_id = sha256(token)`). На общем
 * телефоне или после logout это приписка чужого поведения — то, ради чего в `flush()` стоит гард.
 * Поэтому под замком обе стороны границы: что pre-auth событие НЕ попадает в авторизованную
 * очередь, и что накопленный хвост выбрасывается, а не досылается, как только появился токен.
 *
 * Второй замок — `launch_id` персистированного `client:session_end` (§3.4): он досылается на
 * СЛЕДУЮЩЕМ холодном старте, и штамп текущим `launchId` молча смешивал два эпизода.
 */
const store = new Map<string, string>();
let token: string | null = null;
const authed: { path: string; body: Record<string, unknown> }[] = [];
const published: { path: string; body: Record<string, unknown> }[] = [];
/** Обработчики AppState, повешенные модулем: тест дёргает их сам (I2). */
const appStateHandlers: ((s: string) => void)[] = [];
const resetSeq = jest.fn();

jest.mock('react-native', () => ({
  __esModule: true,
  AppState: {
    addEventListener: (_: string, h: (s: string) => void) => {
      appStateHandlers.push(h);
      return { remove: () => undefined };
    },
  },
  Platform: { OS: 'android' },
}));

/** D-161: что видит модуль в expo-updates. Мутируется тестами версии; дефолт — встроенный бандл. */
const updates: {
  runtimeVersion: string | null;
  updateId: string | null;
  isEmbeddedLaunch: boolean;
  createdAt: Date | null;
} = { runtimeVersion: '0.1.3', updateId: 'embedded-uuid', isEmbeddedLaunch: true, createdAt: null };

jest.mock('expo-updates', () => ({
  __esModule: true,
  get runtimeVersion() {
    return updates.runtimeVersion;
  },
  get updateId() {
    return updates.updateId;
  },
  get isEmbeddedLaunch() {
    return updates.isEmbeddedLaunch;
  },
  get createdAt() {
    return updates.createdAt;
  },
}));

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

jest.mock('../../api/client', () => ({
  __esModule: true,
  api: (path: string, init: { body: string }) => {
    authed.push({ path, body: JSON.parse(init.body) as Record<string, unknown> });
    return Promise.resolve(undefined);
  },
  postNoAuth: (path: string, body: Record<string, unknown>) => {
    published.push({ path, body });
    return Promise.resolve(undefined);
  },
}));

jest.mock('../../store/auth', () => ({
  __esModule: true,
  useAuth: { getState: () => ({ accessToken: token }) },
}));

jest.mock('../../store/feedMode', () => ({
  __esModule: true,
  useFeedMode: { getState: () => ({ kids: false }) },
}));

jest.mock('../feedSignals', () => ({
  __esModule: true,
  resetFeedSessionSeq: () => resetSeq(),
}));

jest.mock('../mediaErrors', () => ({
  __esModule: true,
  mediaCounters: () => ({ media_retry: 0, media_fail: 0 }),
  resetMediaCounters: () => undefined,
}));

type Telemetry = typeof import('../telemetry');

/** Свежий модуль на каждый тест: обе очереди, `launchId` и отметка `client:app_open` — состояние
 * модуля, и протекание между тестами сделало бы их порядко-зависимыми. */
function load(): Promise<Telemetry> {
  jest.resetModules();
  return import('../telemetry');
}

interface Batch {
  events: { type: string; props?: Record<string, unknown> }[];
  launch_id: string;
  platform: string;
}

function batch(body: Record<string, unknown>): Batch {
  return body as unknown as Batch;
}

beforeEach(() => {
  Object.assign(updates, {
    runtimeVersion: '0.1.3',
    updateId: 'embedded-uuid',
    isEmbeddedLaunch: true,
    createdAt: null,
  });
  store.clear();
  token = null;
  authed.length = 0;
  published.length = 0;
  appStateHandlers.length = 0;
  resetSeq.mockClear();
  jest.useFakeTimers();
});

afterEach(() => {
  jest.useRealTimers();
});

describe('pre-auth очередь', () => {
  it('уезжает в публичный канал, а не в авторизованный', async () => {
    const t = await load();
    t.trackAppOpen();
    t.trackScreen('Phone');
    jest.advanceTimersByTime(10_000);

    expect(authed).toHaveLength(0);
    expect(published).toHaveLength(1);
    const b = batch(published[0]!.body);
    expect(published[0]!.path).toBe('/analytics/public-batch');
    expect(b.events.map((e) => e.type)).toEqual(['client:app_open', 'client:screen_view']);
    expect(b.platform).toBe('android');
    expect(b.launch_id).toEqual(expect.any(String));
  });

  it('появился токен — хвост выброшен, а не досланен под чужим JWT', async () => {
    const t = await load();
    t.trackAppOpen();
    t.trackScreen('Phone');
    token = 'jwt-of-whoever-logged-in';
    jest.advanceTimersByTime(10_000);

    expect(published).toHaveLength(0);
    expect(authed).toHaveLength(0);

    // И повторный флаш ничего не воскрешает: очередь пуста, перекладывать нечего.
    t.track('client:tap', { target: 'feed_card' });
    jest.advanceTimersByTime(10_000);
    expect(batch(authed[0]!.body).events.map((e) => e.type)).toEqual(['client:tap']);
  });

  it('client:session_end до логина не копится нигде: публичная ручка = подделка KPI', async () => {
    const t = await load();
    t.track('client:session_end', { swipes_take: 3 });
    jest.advanceTimersByTime(10_000);
    expect(published).toHaveLength(0);
    expect(authed).toHaveLength(0);
  });

  it('всё, чего нет в pre-auth allowlist, выбрасывается молча', async () => {
    const t = await load();
    t.trackScreen('Feed'); // экран не из {Splash, Phone, Code}
    t.track('client:tap', { target: 'feed_card' });
    jest.advanceTimersByTime(10_000);
    expect(published).toHaveLength(0);

    // Ключевое: событие не пролежало в авторизованной очереди до логина.
    token = 'jwt';
    jest.advanceTimersByTime(10_000);
    expect(authed).toHaveLength(0);
  });

  it('батч не длиннее 10 событий — публичная ручка на 11-м отвечает 422', async () => {
    const t = await load();
    for (let i = 0; i < 15; i++) t.trackScreen('Code');
    jest.advanceTimersByTime(10_000);
    expect(published).toHaveLength(1);
    expect(batch(published[0]!.body).events).toHaveLength(10);
  });

  it('после логина обычные события идут прежним путём', async () => {
    token = 'jwt';
    const t = await load();
    t.trackScreen('Feed');
    jest.advanceTimersByTime(10_000);
    expect(published).toHaveLength(0);
    expect(authed[0]!.path).toBe('/analytics/batch');
  });
});

describe('досылка client:session_end', () => {
  it('уезжает под launch_id своего эпизода, а не сегодняшнего', async () => {
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({
        launch_id: 'launch-of-yesterday',
        event: { type: 'client:session_end', client_event_id: 'e1', props: { swipes_take: 7 } },
      }),
    );
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();

    expect(authed).toHaveLength(1);
    const b = batch(authed[0]!.body);
    expect(b.launch_id).toBe('launch-of-yesterday');
    expect(b.events[0]!.type).toBe('client:session_end');
    expect(store.has('telemetry:pending_session_end')).toBe(false);
  });

  it('запись старого формата (без launch_id) всё равно доезжает', async () => {
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({ type: 'client:session_end', client_event_id: 'e2' }),
    );
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();

    expect(authed).toHaveLength(1);
    const b = batch(authed[0]!.body);
    expect(b.events[0]!.type).toBe('client:session_end');
    expect(b.launch_id).toEqual(expect.any(String)); // настоящий восстановить нечем
  });
});

describe('I2: граница эпизода на iOS', () => {
  const fire = (state: string): void => appStateHandlers.forEach((h) => h(state));

  it('inactive → active (шторка iOS) не сбрасывает session_seq и не шлёт итог эпизода', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    authed.length = 0;
    t.countSwipe('take');
    fire('inactive');
    fire('active');
    await jest.runAllTimersAsync();
    expect(resetSeq).not.toHaveBeenCalled();
    expect(authed.flatMap((c) => batch(c.body).events.map((e) => e.type))).not.toContain(
      'client:session_end',
    );
  });

  it('настоящий фон — итог эпизода со свайпами, возврат — новый session_seq', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    authed.length = 0;
    t.countSwipe('take');
    fire('inactive'); // до фона свайпы эпизода не обнулились
    fire('active');
    t.countSwipe('skip');
    fire('inactive');
    fire('background');
    await jest.runAllTimersAsync();
    const end = authed
      .flatMap((c) => batch(c.body).events)
      .find((e) => e.type === 'client:session_end');
    expect(end?.props).toMatchObject({ swipes_take: 1, swipes_skip: 1 });
    fire('active');
    expect(resetSeq).toHaveBeenCalledTimes(1);
  });
});

describe('D-161: сборка и OTA в батче', () => {
  it('встроенный бандл — версия сборки без id OTA', async () => {
    token = 'jwt';
    const t = await load();
    t.trackScreen('Feed');
    jest.advanceTimersByTime(10_000);
    expect(authed[0]!.body).toMatchObject({
      app_version: '0.1.3',
      update_id: null,
      update_created_at: null,
    });
  });

  it('OTA — id и дата публикации бандла', async () => {
    Object.assign(updates, {
      updateId: '0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d',
      isEmbeddedLaunch: false,
      createdAt: new Date('2026-09-24T11:05:00Z'),
    });
    token = 'jwt';
    const t = await load();
    t.trackScreen('Feed');
    jest.advanceTimersByTime(10_000);
    expect(authed[0]!.body).toMatchObject({
      app_version: '0.1.3',
      update_id: '0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d',
      update_created_at: '2026-09-24T11:05:00.000Z',
    });
  });

  it('дев-клиент (runtimeVersion пуст) — полей нет, батч уходит как раньше', async () => {
    updates.runtimeVersion = null;
    token = 'jwt';
    const t = await load();
    t.trackScreen('Feed');
    jest.advanceTimersByTime(10_000);
    expect(authed).toHaveLength(1);
    expect(authed[0]!.body).not.toHaveProperty('app_version');
  });

  it('в публичный pre-auth канал версия не едет: писать её некому', async () => {
    const t = await load();
    t.trackAppOpen();
    jest.advanceTimersByTime(10_000);
    expect(published[0]!.body).not.toHaveProperty('app_version');
  });
});
