/**
 * P3 (code-fixes.md §3.3, гейт business-analyst FR-A3): очередь телеметрии ДО логина.
 *
 * Зачем под тестом. Ошибка здесь не видна ни на одном экране и не ловится ни тайпчеком, ни
 * ревью диффа: она проявляется строкой в `analytics_events`, где анонимный pre-auth эпизод
 * оказался приписан конкретному аккаунту (серверный `session_id = sha256(token)`). На общем
 * телефоне или после logout это приписка чужого поведения — то, ради чего в `flush()` стоит гард.
 * Поэтому под замком обе стороны границы: что pre-auth событие НЕ попадает в авторизованную
 * очередь ни при каком исходе, а накопленный хвост в момент появления токена либо уезжает
 * публичным каналом (вход по коду: без экрана кода сервер не свяжет вход с человеком), либо
 * выбрасывается (восстановление сессии: `app_open` меряет вход, а не каждый старт).
 *
 * Отдельно — события, случившиеся, пока сессия восстанавливается: они ждут её исхода, а не
 * теряются (tester №2, 12.10), и выход из аккаунта рвёт всё, что принадлежит прежнему человеку
 * (security L-2, 12.10).
 *
 * Второй замок — `launch_id` персистированного `client:session_end` (§3.4): он досылается на
 * СЛЕДУЮЩЕМ холодном старте, и штамп текущим `launchId` молча смешивал два эпизода.
 *
 * Третий — заходы аналитики v2 (`docs/research/analytics-v2-2026-10-12`, §3): `episode_id` у
 * события — того захода, в котором оно случилось, а не того, в котором ушёл батч.
 */
const store = new Map<string, string>();
let token: string | null = null;
/** Остальное состояние входа, которое читает телеметрия (`authedEventFate`). */
let hydrated = true;
let signedIn = false;
interface AuthSnap {
  accessToken: string | null;
  hydrated: boolean;
  signedIn: boolean;
}
const authListeners: ((state: AuthSnap, prev: AuthSnap) => void)[] = [];
function authSnap(): AuthSnap {
  return { accessToken: token, hydrated, signedIn };
}
/** Смена состояния входа с оповещением подписчиков — как `setState` у zustand. */
function setAuth(next: Partial<AuthSnap>): void {
  const prev = authSnap();
  if (next.accessToken !== undefined) token = next.accessToken;
  if (next.hydrated !== undefined) hydrated = next.hydrated;
  if (next.signedIn !== undefined) signedIn = next.signedIn;
  const state = authSnap();
  authListeners.forEach((l) => l(state, prev));
}
/** `token` — с каким JWT батч реально ушёл (снимок в момент вызова `api`). */
const authed: { path: string; body: Record<string, unknown>; token: string | null }[] = [];
const published: { path: string; body: Record<string, unknown> }[] = [];
/** Ответ публичной ручки. По умолчанию мгновенный; тест может придержать его, чтобы проверить,
 * что авторизованный батч ждёт публичный в полёте. */
let publicReply: Promise<void> | null = null;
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
    authed.push({ path, body: JSON.parse(init.body) as Record<string, unknown>, token });
    return Promise.resolve(undefined);
  },
  postNoAuth: (path: string, body: Record<string, unknown>) => {
    published.push({ path, body });
    return publicReply ?? Promise.resolve(undefined);
  },
}));

jest.mock('../../store/auth', () => ({
  __esModule: true,
  useAuth: {
    getState: () => authSnap(),
    subscribe: (l: (state: AuthSnap, prev: AuthSnap) => void) => {
      authListeners.push(l);
      return () => undefined;
    },
  },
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

interface BatchEvent {
  type: string;
  client_event_id: string;
  at?: string;
  props?: Record<string, unknown>;
  episode_id?: string;
}

interface Batch {
  events: BatchEvent[];
  launch_id: string;
  schema_version?: number;
  platform: string;
}

function batch(body: Record<string, unknown>): Batch {
  return body as unknown as Batch;
}

/** Все события, ушедшие авторизованным каналом, в порядке отправки. */
function sentEvents(): BatchEvent[] {
  return authed.flatMap((c) => batch(c.body).events);
}

/** Батч, в котором уехал `client:session_end`. */
function sessionEndBatch(): Batch {
  const hit = authed.find((c) => batch(c.body).events.some((e) => e.type === 'client:session_end'));
  return batch(hit!.body);
}

const starts = (): BatchEvent[] => sentEvents().filter((e) => e.type === 'client:episode_start');
const tapOf = (target: string): BatchEvent | undefined =>
  sentEvents().find((e) => e.type === 'client:tap' && e.props?.target === target);

beforeEach(() => {
  Object.assign(updates, {
    runtimeVersion: '0.1.3',
    updateId: 'embedded-uuid',
    isEmbeddedLaunch: true,
    createdAt: null,
  });
  store.clear();
  token = null;
  hydrated = true;
  signedIn = false;
  authListeners.length = 0;
  authed.length = 0;
  published.length = 0;
  publicReply = null;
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

  it('токен появился не входом по коду (восстановление) — хвост выброшен, а не досланен под JWT', async () => {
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

    // Рядом уезжает `client:episode_start` сегодняшнего захода — своим батчем, под своим launch_id.
    const ends = authed.filter((c) =>
      batch(c.body).events.some((e) => e.type === 'client:session_end'),
    );
    expect(ends).toHaveLength(1);
    const b = sessionEndBatch();
    expect(b.launch_id).toBe('launch-of-yesterday');
    expect(b.events).toHaveLength(1);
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

    const b = sessionEndBatch();
    expect(b.events).toHaveLength(1);
    expect(b.launch_id).toEqual(expect.any(String)); // настоящий восстановить нечем
    // Захода у записи старого бандла нет: едет старой формой, а не v2 с дырой (422 → вечный pending).
    expect(b).not.toHaveProperty('schema_version');
  });

  it('запись v2 доезжает со своим заходом и версией формы', async () => {
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({
        launch_id: 'launch-of-yesterday',
        event: {
          type: 'client:session_end',
          client_event_id: 'e3',
          episode_id: 'episode-of-yesterday',
          props: { swipes_take: 2 },
        },
      }),
    );
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();

    const b = sessionEndBatch();
    expect(b.schema_version).toBe(2);
    expect(b.events[0]!.episode_id).toBe('episode-of-yesterday');
  });
});

describe('аналитика v2: заходы', () => {
  const fire = (state: string): void => appStateHandlers.forEach((h) => h(state));

  it('батч v2: schema_version, у события заход и время; человека клиент не шлёт', async () => {
    token = 'jwt';
    const t = await load();
    t.track('client:tap', { target: 'feed_card' });
    jest.advanceTimersByTime(10_000);

    const b = batch(authed[0]!.body);
    expect(b.schema_version).toBe(2);
    expect(b.events[0]!.episode_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(b.events[0]!.at).toEqual(expect.any(String));
    expect(b).not.toHaveProperty('actor_id');
    expect(b.events[0]).not.toHaveProperty('actor_id');
  });

  it('холодный старт: client:episode_start {cold: true} первым в своём заходе', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    t.track('client:tap', { target: 'a' });
    await jest.runAllTimersAsync();

    const events = sentEvents();
    expect(events.map((e) => e.type)).toEqual(['client:episode_start', 'client:tap']);
    expect(events[0]!.props).toEqual({ cold: true });
    expect(events[0]!.episode_id).toBe(events[1]!.episode_id);
  });

  it('новый заход — только на возвращении из фона; шторка iOS (inactive) заход не рвёт', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    t.track('client:tap', { target: 'a' });
    fire('inactive'); // шторка уведомлений
    fire('active');
    t.track('client:tap', { target: 'b' });
    fire('inactive'); // по дороге в фон iOS тоже проходит через inactive
    fire('background');
    fire('inactive');
    fire('active');
    t.track('client:tap', { target: 'c' });
    await jest.runAllTimersAsync();

    expect(tapOf('b')!.episode_id).toBe(tapOf('a')!.episode_id);
    expect(tapOf('c')!.episode_id).not.toBe(tapOf('a')!.episode_id);
    expect(starts().map((s) => s.props)).toEqual([{ cold: true }, { cold: false }]);
    expect(starts().map((s) => s.episode_id)).toEqual([
      tapOf('a')!.episode_id,
      tapOf('c')!.episode_id,
    ]);
  });

  it('событие несёт заход, в котором случилось, даже если уезжает батчем следующего', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    t.track('client:tap', { target: 'a' });
    fire('background'); // итог захода собран, пишется в AsyncStorage
    fire('active'); // новый заход начался, пока шла запись
    t.track('client:tap', { target: 'b' });
    await jest.runAllTimersAsync();

    const end = sessionEndBatch();
    // Один батч, два захода: a и итог — первого, b — второго.
    expect(end.events.map((e) => e.props?.target ?? e.type)).toEqual([
      'client:episode_start',
      'a',
      'client:episode_start',
      'b',
      'client:session_end',
    ]);
    const first = tapOf('a')!.episode_id;
    expect(end.events.find((e) => e.type === 'client:session_end')!.episode_id).toBe(first);
    expect(tapOf('b')!.episode_id).not.toBe(first);
    expect(tapOf('b')!.episode_id).toBe(starts()[1]!.episode_id);
  });

  it('client:session_end персистится со своим заходом', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    t.track('client:tap', { target: 'a' });
    fire('background');
    // Запись в AsyncStorage — до отправки; снимаем её, пока сеть «летит».
    const raw = store.get('telemetry:pending_session_end');
    await jest.runAllTimersAsync();

    const pending = JSON.parse(raw!) as { event: BatchEvent };
    expect(pending.event.type).toBe('client:session_end');
    expect(pending.event.episode_id).toBe(tapOf('a')!.episode_id);
  });

  it('холодный старт до восстановления сессии: старт захода ждёт токена, а не теряется', async () => {
    hydrated = false; // сессия из хранилища ещё восстанавливается
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    expect(authed).toHaveLength(0);
    expect(published).toHaveLength(0); // и в публичный канал он не едет

    setAuth({ accessToken: 'jwt', signedIn: true, hydrated: true });
    t.track('client:tap', { target: 'a' });
    await jest.runAllTimersAsync();

    expect(sentEvents().map((e) => e.type)).toEqual(['client:episode_start', 'client:tap']);
    expect(starts()[0]!.props).toEqual({ cold: true });
    expect(starts()[0]!.episode_id).toBe(tapOf('a')!.episode_id);
  });

  it('сессии нет: старт захода выброшен, вход по коду его не воскрешает', async () => {
    const t = await load(); // hydrated, не вошла
    t.installTelemetry();
    setAuth({ accessToken: 'jwt', signedIn: true }); // вход по коду в этом же заходе
    t.track('client:tap', { target: 'a' });
    await jest.runAllTimersAsync();

    expect(sentEvents().map((e) => e.type)).toEqual(['client:tap']);
  });

  it('выход из аккаунта посреди захода: следующий вошедший не делит заход с прежним', async () => {
    token = 'jwt-a';
    signedIn = true;
    const t = await load();
    t.installTelemetry();
    t.track('client:tap', { target: 'a' });
    await jest.runAllTimersAsync();

    setAuth({ accessToken: null, signedIn: false }); // выход
    setAuth({ accessToken: 'jwt-b', signedIn: true }); // другой номер по коду
    t.track('client:tap', { target: 'b' });
    await jest.runAllTimersAsync();

    expect(tapOf('b')!.episode_id).not.toBe(tapOf('a')!.episode_id);
    expect(starts()).toHaveLength(1); // только холодный старт первого
  });

  it('публичный pre-auth канал не меняется: ни захода, ни версии формы', async () => {
    const t = await load();
    t.installTelemetry();
    t.trackAppOpen();
    jest.advanceTimersByTime(10_000);

    expect(published).toHaveLength(1);
    expect(published[0]!.body).not.toHaveProperty('schema_version');
    const ev = batch(published[0]!.body).events[0]!;
    expect(ev).not.toHaveProperty('episode_id');
    expect(ev).not.toHaveProperty('at');
  });
});

describe('восстановление сессии: события ждут исхода, а не теряются (tester №2, 12.10)', () => {
  const fire = (state: string): void => appStateHandlers.forEach((h) => h(state));
  const ota = (): BatchEvent | undefined =>
    sentEvents().find((e) => e.type === 'client:ota_update');

  it('событие до подъёма токена уезжает с ним — со своим заходом и своим временем', async () => {
    hydrated = false; // холодный старт: сессия из хранилища ещё поднимается
    const t = await load();
    t.installTelemetry();
    const happenedAt = new Date().toISOString();
    t.track('client:ota_update', { stage: 'applied', cold: true, ms: 900 });
    await jest.advanceTimersByTimeAsync(3_000); // /auth/refresh на плохой сети
    expect(authed).toHaveLength(0);
    expect(published).toHaveLength(0); // в публичный канал оно не едет: его нет в allowlist

    setAuth({ accessToken: 'jwt', signedIn: true, hydrated: true });
    await jest.runAllTimersAsync();

    expect(sentEvents().map((e) => e.type)).toEqual(['client:episode_start', 'client:ota_update']);
    expect(ota()!.at).toBe(happenedAt);
    expect(ota()!.episode_id).toBe(starts()[0]!.episode_id);
    expect(authed[0]!.token).toBe('jwt');
  });

  it('сессия поднята без сети (вошла, токена нет): ждём рефреша, а не выбрасываем', async () => {
    signedIn = true; // сплэш отпустил по таймауту, токен приедет с первым рефрешем
    const t = await load();
    t.track('client:ota_update', { stage: 'shown', cold: true, ms: 10 });
    await jest.advanceTimersByTimeAsync(10_000);
    expect(authed).toHaveLength(0);

    t.installTelemetry();
    setAuth({ accessToken: 'jwt' });
    await jest.runAllTimersAsync();
    expect(ota()?.props).toEqual({ stage: 'shown', cold: true, ms: 10 });
  });

  it('восстановление кончилось без сессии — ждущее выброшено, вход по коду его не воскрешает', async () => {
    hydrated = false;
    const t = await load();
    t.installTelemetry();
    t.track('client:ota_update', { stage: 'applied', cold: true, ms: 1 });
    setAuth({ hydrated: true, signedIn: false }); // refresh отвергнут
    setAuth({ accessToken: 'jwt-b', signedIn: true }); // кто-то вошёл по коду
    t.track('client:tap', { target: 'b' });
    await jest.runAllTimersAsync();

    expect(sentEvents().map((e) => e.type)).toEqual(['client:tap']);
  });

  it('заход кончился до подъёма токена: итог ждёт в памяти и не персистится', async () => {
    hydrated = false;
    const t = await load();
    t.installTelemetry();
    t.countSwipe('take', 'free');
    fire('background');
    await jest.advanceTimersByTimeAsync(0);
    // Персист отдал бы его на следующем старте под токен того, кто войдёт тогда.
    expect(store.has('telemetry:pending_session_end')).toBe(false);

    setAuth({ accessToken: 'jwt', signedIn: true, hydrated: true });
    await jest.runAllTimersAsync();
    const end = sentEvents().find((e) => e.type === 'client:session_end');
    expect(end?.props).toMatchObject({ swipes_take: 1 });
    expect(end!.episode_id).toBe(starts()[0]!.episode_id);
  });

  it('отложенный итог прошлого запуска уезжает, как только сессия поднялась', async () => {
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({
        launch_id: 'launch-of-yesterday',
        event: { type: 'client:session_end', client_event_id: 'e-yesterday', episode_id: 'ep-yesterday' },
      }),
    );
    hydrated = false;
    const t = await load();
    t.installTelemetry();
    await jest.advanceTimersByTimeAsync(0);
    expect(authed).toHaveLength(0);

    // Не ждём следующего выхода на экран: досылка — на подъёме токена.
    setAuth({ accessToken: 'jwt' });
    await jest.advanceTimersByTimeAsync(0);
    expect(sessionEndBatch().launch_id).toBe('launch-of-yesterday');
    expect(store.has('telemetry:pending_session_end')).toBe(false);
  });

  it('сессии нет на старте — отложенный итог прошлого запуска стёрт, вошедшему он не уедет', async () => {
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({
        launch_id: 'launch-of-a',
        event: { type: 'client:session_end', client_event_id: 'e-of-a', episode_id: 'ep-of-a' },
      }),
    );
    hydrated = false;
    const t = await load();
    t.installTelemetry();
    setAuth({ hydrated: true, signedIn: false }); // сессия A мертва
    await jest.advanceTimersByTimeAsync(0);
    expect(store.has('telemetry:pending_session_end')).toBe(false);

    setAuth({ accessToken: 'jwt-b', signedIn: true }); // B по коду
    await jest.runAllTimersAsync();
    expect(sentEvents().some((e) => e.type === 'client:session_end')).toBe(false);
  });
});

describe('вход по коду: экраны входа доезжают до сервера (tester №3, 12.10)', () => {
  it('код быстрее 10 с — хвост уезжает публичным каналом в момент входа', async () => {
    const t = await load(); // вход выяснен, сессии нет
    t.installTelemetry();
    t.trackAppOpen();
    t.trackScreen('Phone');
    t.trackScreen('Code');
    await jest.advanceTimersByTimeAsync(4_000); // флаш pre-auth ещё не наступил
    expect(published).toHaveLength(0);

    setAuth({ accessToken: 'jwt', signedIn: true });
    expect(published).toHaveLength(1); // сразу, а не на таймере
    const pre = batch(published[0]!.body);
    expect(published[0]!.path).toBe('/analytics/public-batch');
    expect(pre.events.map((e) => e.props?.screen ?? e.type)).toEqual([
      'client:app_open',
      'Phone',
      'Code',
    ]);

    t.track('client:tap', { target: 'feed_card' });
    await jest.runAllTimersAsync();
    // В авторизованный канал из экранов входа не уехало ничего: связывает только сервер.
    expect(sentEvents().map((e) => e.type)).toEqual(['client:tap']);
    // Связывание сервер делает по запуску: оба батча — одного.
    expect(batch(authed[0]!.body).launch_id).toBe(pre.launch_id);
    expect(published).toHaveLength(1); // таймер pre-auth не дослал ничего второй раз
  });

  it('первый авторизованный батч ждёт публичный в полёте: экран кода ложится раньше', async () => {
    let answer: () => void = () => undefined;
    publicReply = new Promise<void>((resolve) => {
      answer = resolve;
    });
    const t = await load();
    t.installTelemetry();
    t.trackScreen('Code');
    setAuth({ accessToken: 'jwt', signedIn: true });
    t.track('client:tap', { target: 'feed_card' });
    await jest.advanceTimersByTimeAsync(10_000);
    expect(published).toHaveLength(1);
    expect(authed).toHaveLength(0); // публичный ещё не ответил

    answer();
    await jest.advanceTimersByTimeAsync(0);
    expect(authed).toHaveLength(1);
  });

  it('восстановление сессии хвост не досылает: app_open меряет вход, а не каждый старт', async () => {
    hydrated = false;
    const t = await load();
    t.installTelemetry();
    t.trackAppOpen();
    t.trackScreen('Splash');
    setAuth({ accessToken: 'jwt' }); // refresh ответил
    setAuth({ signedIn: true, hydrated: true });
    await jest.runAllTimersAsync();
    expect(published).toHaveLength(0);
  });
});

describe('выход из аккаунта: прежний человек не уезжает под токеном следующего (security L-2)', () => {
  const fire = (state: string): void => appStateHandlers.forEach((h) => h(state));

  it('новый запуск, очередь и отложенный итог прежнего — выброшены', async () => {
    token = 'jwt-a';
    signedIn = true;
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    const launchOfA = batch(authed[0]!.body).launch_id;

    t.track('client:tap', { target: 'a' }); // в очереди, флаш ещё не наступил
    store.set(
      'telemetry:pending_session_end',
      JSON.stringify({ launch_id: launchOfA, event: { type: 'client:session_end', client_event_id: 'end-of-a' } }),
    );
    setAuth({ accessToken: null, signedIn: false }); // выход
    await jest.advanceTimersByTimeAsync(0);
    expect(store.has('telemetry:pending_session_end')).toBe(false);

    setAuth({ accessToken: 'jwt-b', signedIn: true }); // другой номер по коду
    t.track('client:tap', { target: 'b' });
    fire('background');
    fire('active'); // и досылка отложенного на возврате тоже пуста
    await jest.runAllTimersAsync();

    expect(tapOf('a')).toBeUndefined();
    const underB = authed.filter((c) => c.token === 'jwt-b');
    expect(underB.length).toBeGreaterThan(0);
    for (const c of underB) {
      expect(batch(c.body).launch_id).not.toBe(launchOfA);
      expect(batch(c.body).events.map((e) => e.client_event_id)).not.toContain('end-of-a');
    }
    expect(tapOf('b')).toBeDefined();
  });

  it('итог захода, который писался в момент выхода, не остаётся отложенным', async () => {
    token = 'jwt-a';
    signedIn = true;
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    authed.length = 0;

    fire('background'); // итог собран, запись в хранилище в полёте
    setAuth({ accessToken: null, signedIn: false }); // выход раньше, чем запись завершилась
    await jest.runAllTimersAsync();

    expect(store.has('telemetry:pending_session_end')).toBe(false);
    expect(authed).toHaveLength(0); // и без токена его никто не отправил
  });
});

describe('trackWithId: повтор события из следующего запуска', () => {
  it('свой id едет как есть — сервер погасит дубль; кривой заменяется новым', async () => {
    token = 'jwt';
    const t = await load();
    const kept = t.trackWithId('client:ota_update', { stage: 'shown', cold: true, ms: 5 }, 'shown-0001');
    const fresh = t.trackWithId('client:ota_update', { stage: 'shown', cold: true, ms: 5 }, 'x y');
    jest.advanceTimersByTime(10_000);

    const ids = sentEvents().map((e) => e.client_event_id);
    expect(kept).toBe('shown-0001');
    expect(fresh).not.toBe('x y');
    expect(ids).toEqual([kept, fresh]);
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
    t.countSwipe('take', 'free');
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
    t.countSwipe('take', 'free');
    fire('inactive'); // до фона свайпы эпизода не обнулились
    fire('active');
    t.countSwipe('skip', 'free');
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

describe('аналитика v2, волна 2: свайпы всех лент в client:session_end', () => {
  const fire = (state: string): void => appStateHandlers.forEach((h) => h(state));
  const ends = (): BatchEvent[] => sentEvents().filter((e) => e.type === 'client:session_end');

  it('sw_shop / sw_kids / sw_free целыми рядом с прежними полями; прежние — только Даром', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    t.countSwipe('take', 'free');
    t.countSwipe('skip', 'free');
    t.countSwipe('skip', 'kids'); // Даром в режиме Kids (без живого Shop)
    t.countShopSwipe('shop');
    t.countShopSwipe('shop');
    t.countShopSwipe('kids');
    fire('background');
    await jest.runAllTimersAsync();

    const props = ends()[0]!.props!;
    expect(props).toMatchObject({
      swipes_take: 1,
      swipes_skip: 2,
      sw_shop: 2,
      sw_kids: 2,
      sw_free: 2,
      feed_mode: 'all',
    });
    for (const k of ['sw_shop', 'sw_kids', 'sw_free']) expect(Number.isInteger(props[k])).toBe(true);
    // Серверный потолок формы props строки с человеком — 12 ключей (ACTOR_PROPS_MAX_KEYS), имена
    // только из строчных латинских букв и подчёркиваний.
    expect(Object.keys(props).length).toBeLessThanOrEqual(12);
    for (const k of Object.keys(props)) expect(k).toMatch(/^[a-z_]{1,40}$/);
  });

  it('заход без свайпов шлёт нули, а не пропускает ключи', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    fire('background');
    await jest.runAllTimersAsync();
    expect(ends()[0]!.props).toMatchObject({ sw_shop: 0, sw_kids: 0, sw_free: 0 });
  });

  it('счётчики лент — на заход: новый заход начинает с нуля', async () => {
    token = 'jwt';
    const t = await load();
    t.installTelemetry();
    await jest.runAllTimersAsync();
    t.countShopSwipe('shop');
    fire('background');
    await jest.runAllTimersAsync();
    fire('active');
    t.countShopSwipe('kids');
    fire('background');
    await jest.runAllTimersAsync();

    const [first, second] = ends();
    expect(first!.props).toMatchObject({ sw_shop: 1, sw_kids: 0, sw_free: 0 });
    expect(second!.props).toMatchObject({ sw_shop: 0, sw_kids: 1, sw_free: 0 });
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
