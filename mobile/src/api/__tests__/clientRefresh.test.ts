/**
 * Рефреш access-токена со стороны клиента: опережающая проверка `exp`, пост-рефреш грация и
 * разбор отказов (B-79, регрессия на разбор прод-логов 2026-08-29).
 *
 * Что случилось в проде. На каждом холодном старте и возврате из фона экраны выстреливали пакетом
 * из 7–9 запросов протухшим токеном: 45 ответов 401 за сутки восемью всплесками. Дальше шёл
 * `/auth/refresh` и всё переигрывалось — но в трёх открытиях из двадцати рефреш случался ДВАЖДЫ с
 * разрывом меньше двух секунд. Причина не в одновременности (её B-08 закрыл одиночным полётом), а
 * в запоздавшем ответе: запрос, улетевший ДО рефреша и получивший свой 401 ПОСЛЕ него, видел
 * `inflight === null` и поднимал второй рефреш. Второе предъявление уже ротированного `jti`
 * бэкенд читает как кражу (`rotate_refresh` → `bump_token_version`) и гасит всю семью токенов:
 * живая тридцатидневная сессия превращается в экран ввода телефона и платную SMS.
 *
 * Тесты держат наблюдаемые инварианты, а не внутренности: сколько раз позвали рефреш и в каком
 * порядке ушли запросы. Любая правка, вернувшая второй рефреш, уронит их.
 *
 * `react-native` подменён (стор связности подписывается на AppState, нативного модуля в node нет).
 */
jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

type Client = typeof import('../client');

const b64url = (s: string): string =>
  Buffer.from(s, 'utf8')
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');

/** Токен формы бэка: `exp` через `secondsFromNow`, `tag` — чтобы отличать токены в ассертах. */
const token = (tag: string, secondsFromNow: number): string =>
  `h.${b64url(JSON.stringify({ sub: '1', tag, exp: Math.floor(Date.now() / 1000) + secondsFromNow }))}.s`;

const LIVE = token('live', 1800); // свежий, опережающий рефреш его не трогает
const STALE = token('stale', 1800); // тоже «живой» по exp — чтобы изолировать механику поколений
const EXPIRED = token('expired', -10);
const FRESH = token('fresh', 1800);

/** Ответ в форме, достаточной для `api()`: он читает только `ok`, `status`, `statusText`, `text()`. */
const reply = (status: number, body = '{}') => ({
  ok: status >= 200 && status < 300,
  status,
  statusText: 'x',
  text: async () => body,
});

const bearer = (init: RequestInit): string | undefined =>
  (init.headers as Record<string, string> | undefined)?.Authorization;

const realFetch = globalThis.fetch;
const setFetch = (impl: (url: string, init: RequestInit) => Promise<unknown>): jest.Mock => {
  const m = jest.fn(impl);
  (globalThis as unknown as { fetch: unknown }).fetch = m;
  return m;
};

/** Свежий модуль на каждый кейс: поколение токена, срок его жизни и пауза опережающего рефреша —
 * состояние модуля, и протекание между тестами сделало бы их порядко-зависимыми. */
async function freshClient(): Promise<Client> {
  jest.resetModules();
  return import('../client');
}

/** Одиночный полёт — тот же контракт, что у `refreshOnce` в сторе (B-08): параллельные вызовы
 * делят ОДИН поход в сеть. Здесь он подделан, чтобы считать именно походы, а не вызовы. */
function singleFlight(run: () => Promise<string | null>): () => Promise<string | null> {
  let p: Promise<string | null> | null = null;
  return () =>
    (p ??= run().finally(() => {
      p = null;
    }));
}

afterEach(() => {
  (globalThis as unknown as { fetch: unknown }).fetch = realFetch;
});

it('пакет параллельных 401 поднимает РОВНО ОДИН поход за рефрешем', async () => {
  const client = await freshClient();
  client.setAccessToken(LIVE);

  let networkRefreshes = 0;
  client.setRefreshHandler(
    singleFlight(async () => {
      networkRefreshes += 1;
      await Promise.resolve();
      client.setAccessToken(FRESH);
      return FRESH;
    }),
  );

  const fetchMock = setFetch(async (_url, init) =>
    bearer(init) === `Bearer ${FRESH}` ? reply(200, '{"ok":true}') : reply(401, '{"error":"unauthorized"}'),
  );

  await Promise.all([client.api('/a'), client.api('/b'), client.api('/c')]);

  expect(networkRefreshes).toBe(1);
  expect(fetchMock).toHaveBeenCalledTimes(6); // три 401 + три переигранных
});

it('401, приехавший ПОСЛЕ завершённого рефреша, переигрывается без второго рефреша', async () => {
  const client = await freshClient();
  client.setAccessToken(STALE);

  let refreshCalls = 0;
  client.setRefreshHandler(async () => {
    refreshCalls += 1;
    return FRESH;
  });

  // Запрос «зависает» в сети: так воспроизводится ответ, который разминулся с рефрешем.
  let answer: ((r: unknown) => void) | null = null;
  const fetchMock = setFetch(async (_url, init) => {
    if (bearer(init) === `Bearer ${FRESH}`) return reply(200, '{"ok":true}');
    return new Promise((resolve) => {
      answer = resolve;
    });
  });

  const call = client.api<{ ok: boolean }>('/late');
  await Promise.resolve();

  // Пока запрос летел, рефреш прошёл своим чередом (это делает `refreshOnce` в сторе).
  client.setAccessToken(FRESH);

  // И только теперь возвращается его 401 — от токена прошлой эпохи.
  answer!(reply(401, '{"error":"unauthorized"}'));

  await expect(call).resolves.toEqual({ ok: true });
  expect(refreshCalls).toBe(0); // ← ядро B-79: второго рефреша нет ПО ПОСТРОЕНИЮ
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(bearer(fetchMock.mock.calls[1]![1] as RequestInit)).toBe(`Bearer ${FRESH}`);
});

it('истёкший по exp токен обновляется ДО первого запроса, а не после 401', async () => {
  const client = await freshClient();
  client.setAccessToken(EXPIRED);

  const order: string[] = [];
  client.setRefreshHandler(async () => {
    order.push('refresh');
    client.setAccessToken(FRESH);
    return FRESH;
  });
  const fetchMock = setFetch(async (_url, init) => {
    order.push(`fetch ${bearer(init)}`);
    return reply(200, '{"ok":true}');
  });

  await client.api('/feed');

  expect(order).toEqual(['refresh', `fetch Bearer ${FRESH}`]);
  expect(fetchMock).toHaveBeenCalledTimes(1); // ни одного 401 на пути — всплеска в логах не будет
});

it('транзиент на опережающем рефреше не блокирует запрос: сессия жива, идём как раньше', async () => {
  const client = await freshClient();
  client.setAccessToken(EXPIRED);

  client.setRefreshHandler(async () => {
    throw new client.ApiClientError('timeout', 'Слишком долго', 0);
  });
  const expired = jest.fn();
  client.setAuthExpiredHandler(expired);
  const fetchMock = setFetch(async () => reply(200, '{"ok":true}'));

  await expect(client.api('/feed')).resolves.toEqual({ ok: true });
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(expired).not.toHaveBeenCalled();
});

it('сеть/5xx на рефреше не разлогинивает — сессия не умерла, просто не достучались (B-07)', async () => {
  const client = await freshClient();
  client.setAccessToken(LIVE);

  client.setRefreshHandler(async () => {
    throw new client.ApiClientError('network_error', 'Нет связи', 0);
  });
  const expired = jest.fn();
  client.setAuthExpiredHandler(expired);
  setFetch(async () => reply(401, '{"error":"unauthorized"}'));

  await expect(client.api('/users/me')).rejects.toMatchObject({ status: 401 });
  expect(expired).not.toHaveBeenCalled();
});

it('мёртвая сессия разлогинивает ровно один раз', async () => {
  const client = await freshClient();
  client.setAccessToken(LIVE);

  client.setRefreshHandler(async () => null); // дефинитивный отказ бэка на самом /auth/refresh
  const expired = jest.fn();
  client.setAuthExpiredHandler(expired);
  setFetch(async () => reply(401, '{"error":"unauthorized"}'));

  await expect(client.api('/users/me')).rejects.toMatchObject({ status: 401 });
  expect(expired).toHaveBeenCalledTimes(1);
});

it('отказ на опережающем рефреше не поднимает второй — отозванный токен предъявлен один раз', async () => {
  const client = await freshClient();
  client.setAccessToken(EXPIRED); // протух → опережающий рефреш пойдёт ДО запроса

  let refreshCalls = 0;
  client.setRefreshHandler(async () => {
    refreshCalls += 1;
    return null; // бэк отказал на самом /auth/refresh: refresh-токен отозван и стёрт
  });
  const expired = jest.fn();
  client.setAuthExpiredHandler(expired);
  const fetchMock = setFetch(async () => reply(401, '{"error":"unauthorized"}'));

  await expect(client.api('/users/me')).rejects.toMatchObject({ status: 401 });
  // ← ядро правки: `null` от рефреша — отказ, а не успех. Раньше он приезжал в ветку успеха,
  // запрос уходил протухшим токеном, ловил 401 и поднимал ВТОРОЙ рефреш тем же отозванным
  // токеном — то есть сам кормил детектор кражи, чью статистику чинил B-79.
  expect(refreshCalls).toBe(1);
  expect(expired).toHaveBeenCalledTimes(1); // и честный разлогин мёртвой сессии на месте, ровно один
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it('транзиент на опережающем рефреше отказом НЕ считается: 401 идёт штатным путём, без разлогина', async () => {
  const client = await freshClient();
  client.setAccessToken(EXPIRED);

  let refreshCalls = 0;
  client.setRefreshHandler(async () => {
    refreshCalls += 1;
    throw new client.ApiClientError('network_error', 'Нет связи', 0);
  });
  const expired = jest.fn();
  client.setAuthExpiredHandler(expired);
  setFetch(async () => reply(401, '{"error":"unauthorized"}'));

  await expect(client.api('/users/me')).rejects.toMatchObject({ status: 401 });
  expect(refreshCalls).toBe(2); // сессия жива: опережающий не доехал, штатный по 401 имеет право
  expect(expired).not.toHaveBeenCalled(); // и сеть/5xx по-прежнему не разлогинивают (B-07)
});

it('новый вход снимает отметку отказа — следующая сессия снова умеет рефрешиться', async () => {
  const client = await freshClient();
  client.setAccessToken(EXPIRED);

  let refreshCalls = 0;
  let sessionAlive = false;
  client.setRefreshHandler(async () => {
    refreshCalls += 1;
    if (!sessionAlive) return null;
    client.setAccessToken(FRESH);
    return FRESH;
  });
  client.setAuthExpiredHandler(() => client.setAccessToken(null)); // как signOut в сторе
  setFetch(async (_url, init) =>
    bearer(init) === `Bearer ${FRESH}` ? reply(200, '{"ok":true}') : reply(401, '{"error":"unauthorized"}'),
  );

  await expect(client.api('/users/me')).rejects.toMatchObject({ status: 401 });
  expect(refreshCalls).toBe(1);

  // Человек вошёл заново. Отметка обязана сняться живым токеном, иначе она стала бы вечным
  // выключателем рефреша на всю установку.
  sessionAlive = true;
  client.setAccessToken(STALE);

  await expect(client.api('/users/me')).resolves.toEqual({ ok: true });
  expect(refreshCalls).toBe(2);
});
