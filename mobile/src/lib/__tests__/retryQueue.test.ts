/**
 * L9 (план ленты 25.09): очередь ретраев решений по карточке. Под замком приёмка плана —
 * «свайп в офлайне доезжает после восстановления сети» — и то, чего очередь делать не должна:
 * повторять честный отказ, долбить сервер залпом, терять 429 молча.
 */
import { DEFAULT_BACKOFF_MS, DEFAULT_MAX_AGE_MS, RetryQueue, retryKindOf } from '../retryQueue';

/** Форма `ApiClientError` без api-клиента: очередь читает только `status`. */
const apiError = (status: number): Error & { status: number } =>
  Object.assign(new Error(`status ${status}`), { status });

/** «Сервер»: пока сеть лежит, каждый вызов падает транспортом (status 0). */
function fakeServer() {
  let online = false;
  const received: string[] = [];
  return {
    received,
    setOnline: (v: boolean) => {
      online = v;
    },
    send: (what: string) => () =>
      online ? (received.push(what), Promise.resolve()) : Promise.reject(apiError(0)),
  };
}

beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

describe('retryKindOf', () => {
  it.each([0, 408, 429, 500, 502, 503])('status %i — повторяем', (status) => {
    expect(retryKindOf(apiError(status))).toBe('retry');
  });
  it.each([400, 401, 403, 404, 409, 422])('status %i — честный отказ, не повторяем', (status) => {
    expect(retryKindOf(apiError(status))).toBe('drop');
  });
  it('не-API ошибка (баг разбора) не повторяется', () => {
    expect(retryKindOf(new TypeError('x'))).toBe('drop');
    expect(retryKindOf(null)).toBe('drop');
  });
});

describe('RetryQueue', () => {
  it('свайп в офлайне доезжает, когда сеть вернулась (flush по восстановлению)', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await expect(q.run('free:1', server.send('right:1'))).rejects.toMatchObject({ status: 0 });
    await expect(q.run('free:2', server.send('left:2'))).rejects.toMatchObject({ status: 0 });
    expect(q.size).toBe(2);

    server.setOnline(true);
    q.flush(); // повод «связь вернулась» из `api/swipeQueue`
    await jest.runOnlyPendingTimersAsync();
    expect(server.received).toEqual(['right:1', 'left:2']); // по порядку свайпов
    expect(q.size).toBe(0);
  });

  it('и без повода: backoff-таймер повторяет сам', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('free:1', server.send('right:1')).catch(() => undefined);
    server.setOnline(true);
    await jest.advanceTimersByTimeAsync(DEFAULT_BACKOFF_MS[0]!);
    expect(server.received).toEqual(['right:1']);
  });

  it('на мёртвой сети повтор идёт по одному и останавливается на первом отказе', async () => {
    const calls: string[] = [];
    const failing = (id: string) => () => {
      calls.push(id);
      return Promise.reject(apiError(0));
    };
    const q = new RetryQueue();
    for (const id of ['a', 'b', 'c']) await q.run(id, failing(id)).catch(() => undefined);
    calls.length = 0;
    q.flush();
    await jest.advanceTimersByTimeAsync(0);
    expect(calls).toEqual(['a']); // не залп a, b, c
    // Следующий заход — только через backoff, и снова с головы очереди.
    await jest.advanceTimersByTimeAsync(DEFAULT_BACKOFF_MS[1]!);
    expect(calls).toEqual(['a', 'a']);
    expect(q.size).toBe(3);
  });

  it('429 не глотается: первая попытка отклонена (вызывающий покажет тост), решение в очереди', async () => {
    let limited = true;
    const sent: number[] = [];
    const q = new RetryQueue();
    const task = () => (limited ? Promise.reject(apiError(429)) : (sent.push(1), Promise.resolve()));
    await expect(q.run('shop:9', task)).rejects.toMatchObject({ status: 429 });
    expect(q.size).toBe(1);
    limited = false;
    await jest.advanceTimersByTimeAsync(DEFAULT_BACKOFF_MS[0]!);
    expect(sent).toEqual([1]);
  });

  it('честный отказ (404: вещи уже нет) не повторяется', async () => {
    const task = jest.fn(() => Promise.reject(apiError(404)));
    const q = new RetryQueue();
    await q.run('free:5', task).catch(() => undefined);
    expect(q.size).toBe(0);
    await jest.advanceTimersByTimeAsync(120_000);
    expect(task).toHaveBeenCalledTimes(1);
  });

  it('второе решение по той же карточке заменяет первое, а не встаёт вторым', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('free:1', server.send('right:1')).catch(() => undefined);
    await q.run('free:1', server.send('left:1')).catch(() => undefined);
    expect(q.size).toBe(1);
    server.setOnline(true);
    q.flush();
    await jest.runOnlyPendingTimersAsync();
    expect(server.received).toEqual(['left:1']);
  });

  it('после maxAttempts решение выбрасывается, очередь не растёт вечно', async () => {
    const task = jest.fn(() => Promise.reject(apiError(503)));
    const q = new RetryQueue({ backoffMs: [10], maxAttempts: 3 });
    await q.run('k', task).catch(() => undefined);
    await jest.advanceTimersByTimeAsync(1_000);
    expect(task).toHaveBeenCalledTimes(3);
    expect(q.size).toBe(0);
  });

  it('потолок размера вытесняет самое старое', async () => {
    const q = new RetryQueue({ maxSize: 2 });
    for (const k of ['a', 'b', 'c']) await q.run(k, () => Promise.reject(apiError(0))).catch(() => undefined);
    expect(q.size).toBe(2);
  });

  it('по одной карточке запросы идут по очереди: снятие не обгоняет летящий крестик', async () => {
    // Security 20.10 (N-3): быстрый повторный тап по крестику — снятие долетало раньше крестика,
    // получало 404, а крестик доезжал следом и прятал вещь на 7 дней.
    const order: string[] = [];
    let release!: () => void;
    const q = new RetryQueue();
    const skip = q.run(
      'shop:1',
      () =>
        new Promise<void>((resolve) => {
          order.push('skip:start');
          release = () => {
            order.push('skip:done');
            resolve();
          };
        }),
    );
    const reclaim = q.run('shop:1', async () => {
      order.push('reclaim');
    });
    const other = q.run('shop:2', async () => {
      order.push('other');
    });
    await other;
    expect(order).toEqual(['skip:start', 'other']); // другая карточка не ждёт
    release();
    await skip;
    await reclaim;
    expect(order).toEqual(['skip:start', 'other', 'skip:done', 'reclaim']);
  });

  it('упавший позже крестик не вытесняет стоящее за ним снятие', async () => {
    // Security 20.10 (N-3), плохая сеть: крестик падает уже после того, как его сменило снятие.
    const sent: string[] = [];
    let online = false;
    let failSkip!: () => void;
    const q = new RetryQueue();
    const skip = q.run(
      'shop:1',
      () =>
        new Promise<void>((_resolve, reject) => {
          failSkip = () => reject(apiError(0));
        }),
    );
    const reclaim = q.run('shop:1', () =>
      online ? (sent.push('reclaim'), Promise.resolve()) : Promise.reject(apiError(0)),
    );
    failSkip();
    await expect(skip).rejects.toMatchObject({ status: 0 });
    await expect(reclaim).rejects.toMatchObject({ status: 0 });
    expect(q.size).toBe(1);
    online = true;
    q.flush();
    await jest.runAllTimersAsync();
    expect(sent).toEqual(['reclaim']);
  });

  it('при переполнении первыми уходят расходные задачи (пакеты просмотров), а не решения', async () => {
    // Спека волны 2, 5.2: офлайн копит всё, но решение по карточке дороже телеметрии.
    const server = fakeServer();
    const q = new RetryQueue({ maxSize: 2 });
    await q.run('views:1', server.send('views:1'), { expendable: true }).catch(() => undefined);
    await q.run('shop:1', server.send('skip:1')).catch(() => undefined);
    await q.run('shop:2', server.send('skip:2')).catch(() => undefined);
    expect(q.size).toBe(2);
    server.setOnline(true);
    q.flush();
    await jest.runAllTimersAsync();
    expect(server.received).toEqual(['skip:1', 'skip:2']);
  });

  it('новое решение по карточке снимает ждущее старое, даже если само прошло с первой попытки', async () => {
    // Офлайн «сердце», потом связь вернулась и «мимо» по той же карточке ушло сразу. Старое сердце
    // из очереди не должно доехать ПОСЛЕ и перевернуть решение.
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('shop:1', server.send('heart:1')).catch(() => undefined);
    expect(q.size).toBe(1);
    server.setOnline(true);
    await q.run('shop:1', server.send('skip:1'));
    q.flush();
    await jest.runOnlyPendingTimersAsync();
    expect(server.received).toEqual(['skip:1']);
    expect(q.size).toBe(0);
  });

  it('drop(key): ручное решение вне колоды снимает ждущий повтор', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('free:3', server.send('right:3')).catch(() => undefined);
    q.drop('free:3');
    server.setOnline(true);
    await jest.advanceTimersByTimeAsync(120_000);
    expect(server.received).toEqual([]);
  });

  it('долгий офлайн (полчаса в метро) не выбрасывает свайп: транспортный отказ попытку не тратит', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('free:8', server.send('right:8')).catch(() => undefined);
    await jest.advanceTimersByTimeAsync(30 * 60_000); // десятки повторов по backoff, все мимо
    expect(q.size).toBe(1);
    server.setOnline(true);
    q.flush();
    await jest.runOnlyPendingTimersAsync();
    expect(server.received).toEqual(['right:8']);
  });

  it('на мёртвой сети backoff растёт до потолка, а не долбит каждые 2 с', async () => {
    let calls = 0;
    const q = new RetryQueue();
    await q.run('k', () => (calls++, Promise.reject(apiError(0)))).catch(() => undefined);
    await jest.advanceTimersByTimeAsync(10 * 60_000);
    // 2+5+15+30 с, дальше раз в минуту: за 10 минут не больше ~14 вызовов, а не 300.
    expect(calls).toBeLessThanOrEqual(15);
  });

  it('решение старше суток выбрасывается, а не уходит задним числом', async () => {
    let t = 0;
    const server = fakeServer();
    const q = new RetryQueue({ now: () => t });
    await q.run('free:9', server.send('right:9')).catch(() => undefined);
    t = DEFAULT_MAX_AGE_MS + 1;
    server.setOnline(true);
    q.flush();
    await jest.runOnlyPendingTimersAsync();
    expect(server.received).toEqual([]);
    expect(q.size).toBe(0);
  });

  it('clear (выход из аккаунта): ничего не уходит с токеном следующего человека', async () => {
    const server = fakeServer();
    const q = new RetryQueue();
    await q.run('free:1', server.send('right:1')).catch(() => undefined);
    q.clear();
    server.setOnline(true);
    await jest.advanceTimersByTimeAsync(120_000);
    expect(server.received).toEqual([]);
    expect(q.size).toBe(0);
  });

  it('whenIdle ждёт летящий свайп, но не дольше потолка', async () => {
    const q = new RetryQueue();
    let release!: () => void;
    void q.run('slow', () => new Promise<void>((r) => (release = r)));
    let done = false;
    void q.whenIdle(400).then(() => {
      done = true;
    });
    await jest.advanceTimersByTimeAsync(399);
    expect(done).toBe(false);
    await jest.advanceTimersByTimeAsync(1);
    expect(done).toBe(true);
    release();

    // Быстрый свайп — whenIdle отпускает сразу по его ответу.
    let fastDone = false;
    void q.run('fast', () => Promise.resolve());
    void q.whenIdle(400).then(() => {
      fastDone = true;
    });
    await jest.advanceTimersByTimeAsync(0);
    expect(fastDone).toBe(true);
  });
});
