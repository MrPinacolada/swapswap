/**
 * L9 (план ленты 25.09): очередь ретраев решений по карточке — свайпы Даром и Shop.
 *
 * Раньше свайп, не доехавший до сервера, терялся: тост «Нет связи», и журнал ленты учился на
 * неполных данных, а в Shop 429 на скипе глотался вовсе без следа. Все ручки решений
 * идемпотентны (избранное, скип, повтор с тем же `interaction_id` сервер дедупит), поэтому
 * повтор безопасен и поверх уже применённого решения.
 *
 * Правила:
 * - первая попытка идёт сразу, её исход возвращается вызывающему (тосты, корешок, бейдж);
 *   повторы тихие;
 * - повторяем только то, что может пройти позже: транспорт (`status 0`: нет сети, таймаут),
 *   429 и 5xx; честный отказ (404 «вещи уже нет», 409, 422) повторять бессмысленно;
 * - повторы строго по одному и по порядку, на первом же отказе очередь ждёт backoff: на
 *   мёртвой сети или под лимитом залп из двадцати запросов ничего не даст;
 * - ключ задачи: второе решение по той же карточке заменяет первое, а не встаёт вторым;
 * - очередь ограничена сверху, старое вытесняется новым.
 *
 * Живёт в памяти процесса. Убитое приложение очередь теряет: персист ради редкого случая
 * «свайпнула офлайн и выгрузила из памяти» стоил бы сериализации задач, а сервер и так
 * переживает потерю решения (карточка просто вернётся в ленту).
 *
 * Модуль без RN и без api: подписки на сеть и AppState держит `api/swipeQueue`.
 */

export type RetryKind = 'retry' | 'drop';

/** Что делать с ошибкой вызова. Читает только `status` (форма `ApiClientError`), чтобы не тянуть
 * api-клиент в чистый модуль. Не-API ошибка (баг разбора ответа) не повторяется. */
export function retryKindOf(e: unknown): RetryKind {
  const status = e != null && typeof e === 'object' ? (e as { status?: unknown }).status : undefined;
  if (typeof status !== 'number') return 'drop';
  if (status === 0 || status === 408 || status === 429 || status >= 500) return 'retry';
  return 'drop';
}

export interface RetryQueueOptions {
  /** Паузы между повторами, мс; дальше последней ждём её же. */
  backoffMs?: readonly number[];
  /** Сколько всего попыток, считая первую. */
  maxAttempts?: number;
  /** Потолок очереди: свайпов в офлайне больше этого — старые вытесняются. */
  maxSize?: number;
}

interface Job {
  key: string;
  task: () => Promise<void>;
  attempts: number;
}

export const DEFAULT_BACKOFF_MS: readonly number[] = [2_000, 5_000, 15_000, 30_000, 60_000];

export class RetryQueue {
  private jobs: Job[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private flushing = false;
  private readonly inflight = new Set<Promise<unknown>>();
  private readonly backoffMs: readonly number[];
  private readonly maxAttempts: number;
  private readonly maxSize: number;

  constructor(opts: RetryQueueOptions = {}) {
    this.backoffMs = opts.backoffMs ?? DEFAULT_BACKOFF_MS;
    this.maxAttempts = Math.max(opts.maxAttempts ?? 8, 1);
    this.maxSize = Math.max(opts.maxSize ?? 200, 1);
  }

  /** Сколько решений ждёт повтора. */
  get size(): number {
    return this.jobs.length;
  }

  /**
   * Отправить решение. Промис — исход ПЕРВОЙ попытки: вызывающий показывает по нему тост или
   * корешок. Если отказ повторяемый, решение уже стоит в очереди, когда промис отклонён.
   */
  run(key: string, task: () => Promise<void>): Promise<void> {
    const first = this.track(task());
    return first.catch((e: unknown) => {
      if (retryKindOf(e) === 'retry') this.enqueue({ key, task, attempts: 1 });
      throw e;
    });
  }

  /** Повторить всё сейчас: сеть вернулась, приложение вышло на передний план. */
  flush(): void {
    if (this.timer != null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    if (this.flushing || this.jobs.length === 0) return;
    this.flushing = true;
    const done = this.drain().finally(() => {
      this.flushing = false;
    });
    void this.track(done);
  }

  /**
   * Дождаться решений, которые уже летят (первые попытки и повторы), но не дольше `maxMs`.
   * Догрузка следующей страницы зовёт это перед запросом: сервер, учащийся на курсоре, должен
   * увидеть свайп, сделанный за секунду до догрузки. Отказы не пробрасываются.
   */
  whenIdle(maxMs: number): Promise<void> {
    if (this.inflight.size === 0) return Promise.resolve();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const cap = new Promise<void>((resolve) => {
      timer = setTimeout(resolve, maxMs);
    });
    return Promise.race([Promise.allSettled([...this.inflight]).then(() => undefined), cap]).finally(
      () => clearTimeout(timer),
    );
  }

  private track<T>(p: Promise<T>): Promise<T> {
    this.inflight.add(p);
    const forget = (): void => {
      this.inflight.delete(p);
    };
    p.then(forget, forget);
    return p;
  }

  private enqueue(job: Job): void {
    const same = this.jobs.findIndex((j) => j.key === job.key);
    if (same >= 0) {
      this.jobs[same] = { ...job, attempts: Math.max(job.attempts, this.jobs[same]!.attempts) };
    } else {
      this.jobs.push(job);
      if (this.jobs.length > this.maxSize) this.jobs.splice(0, this.jobs.length - this.maxSize);
    }
    this.schedule();
  }

  private schedule(): void {
    if (this.jobs.length === 0 || this.flushing) return;
    const head = this.jobs[0]!;
    const delay = this.backoffMs[Math.min(head.attempts - 1, this.backoffMs.length - 1)] ?? 0;
    if (this.timer != null) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.timer = null;
      this.flush();
    }, delay);
  }

  private async drain(): Promise<void> {
    while (this.jobs.length > 0) {
      const job = this.jobs[0]!;
      try {
        await job.task();
        this.remove(job);
      } catch (e) {
        job.attempts += 1;
        if (retryKindOf(e) === 'drop' || job.attempts >= this.maxAttempts) {
          this.remove(job);
          continue;
        }
        // Первый же повторяемый отказ останавливает проход: сеть ещё лежит или лимит не отпустил.
        this.flushing = false;
        this.schedule();
        return;
      }
    }
  }

  private remove(job: Job): void {
    const i = this.jobs.indexOf(job);
    if (i >= 0) this.jobs.splice(i, 1);
  }
}
