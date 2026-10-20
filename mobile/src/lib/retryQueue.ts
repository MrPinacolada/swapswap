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
 * - запросы по одной карточке идут строго по очереди: следующий ждёт, пока долетит предыдущий;
 * - ключ задачи: второе решение по той же карточке заменяет первое, а не встаёт вторым, — и
 *   снимает его, даже если само прошло с первой попытки (иначе старое «сердце» из очереди
 *   доехало бы ПОСЛЕ нового «мимо» и перевернуло решение); ручные решения вне колоды (снятие
 *   сердца в избранном, сердце на экране товара) снимают его через `drop(key)`;
 * - транспортный отказ (`status 0`, сеть лежит) попытку не тратит: офлайн в метро дольше
 *   нескольких минут не должен выбрасывать свайп. Потолок у такого решения — возраст (`maxAgeMs`,
 *   сутки, внутри 48-часового окна серверного дедупа `interaction_id`); 429 и 5xx тратят попытки;
 * - очередь ограничена сверху, старое вытесняется новым, расходное (пакеты просмотров ленты 2.0)
 *   — раньше решений; выход из аккаунта её очищает (`clear`):
 *   решения одного человека не должны уехать с токеном следующего.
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
  /** Сколько всего попыток, считая первую. Транспортные отказы сюда не идут. */
  maxAttempts?: number;
  /** Сколько решение живёт в очереди, мс. Старше — выбрасывается при следующем заходе. */
  maxAgeMs?: number;
  /** Часы (подменяются в тестах вместе с таймерами). */
  now?: () => number;
  /** Потолок очереди: свайпов в офлайне больше этого — старые вытесняются. */
  maxSize?: number;
}

interface Job {
  key: string;
  task: () => Promise<void>;
  /** Потраченные попытки (без транспортных отказов) — против `maxAttempts`. */
  attempts: number;
  /** Отказы подряд любого рода — по ним растёт backoff. */
  failures: number;
  createdAt: number;
  /** Расходная задача (пакет просмотров ленты 2.0): при переполнении вытесняется первой. */
  expendable: boolean;
}

export interface RunOptions {
  /** Вытеснять первой при переполнении: телеметрия дешевле решения по карточке (спека волны 2,
   *  5.2: «при переполнении первыми отбрасываются `views`»). */
  expendable?: boolean;
}

/** `status 0` у `ApiClientError`: запрос не дошёл (нет сети, таймаут транспорта). */
function isTransport(e: unknown): boolean {
  return e != null && typeof e === 'object' && (e as { status?: unknown }).status === 0;
}

export const DEFAULT_BACKOFF_MS: readonly number[] = [2_000, 5_000, 15_000, 30_000, 60_000];
export const DEFAULT_MAX_AGE_MS = 24 * 60 * 60_000;

export class RetryQueue {
  private jobs: Job[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private flushing = false;
  private readonly inflight = new Set<Promise<unknown>>();
  /** Поколение решения по ключу: растёт с каждым новым решением и с `drop`. */
  private readonly gen = new Map<string, number>();
  /** Хвост запросов по ключу: следующий запрос по карточке ждёт, пока долетит предыдущий. */
  private readonly tails = new Map<string, Promise<void>>();
  private readonly backoffMs: readonly number[];
  private readonly maxAttempts: number;
  private readonly maxSize: number;
  private readonly maxAgeMs: number;
  private readonly now: () => number;

  constructor(opts: RetryQueueOptions = {}) {
    this.backoffMs = opts.backoffMs ?? DEFAULT_BACKOFF_MS;
    this.maxAttempts = Math.max(opts.maxAttempts ?? 8, 1);
    this.maxSize = Math.max(opts.maxSize ?? 200, 1);
    this.maxAgeMs = opts.maxAgeMs ?? DEFAULT_MAX_AGE_MS;
    this.now = opts.now ?? Date.now;
  }

  /** Сколько решений ждёт повтора. */
  get size(): number {
    return this.jobs.length;
  }

  /**
   * Отправить решение. Промис — исход ПЕРВОЙ попытки: вызывающий показывает по нему тост или
   * корешок. Если отказ повторяемый, решение уже стоит в очереди, когда промис отклонён.
   */
  run(key: string, task: () => Promise<void>, opts: RunOptions = {}): Promise<void> {
    // Новое решение по карточке отменяет ждущее старое, как бы ни кончилась его первая попытка.
    this.drop(key);
    const g = this.bump(key);
    const createdAt = this.now();
    const expendable = opts.expendable === true;
    const first = this.track(this.chain(key, task));
    return first.catch((e: unknown) => {
      // Решение, которое уже сменило более новое (или ручное `drop`), в очередь не встаёт: иначе
      // упавший позже крестик вытеснил бы стоящее за ним снятие (security 20.10, N-3).
      if (retryKindOf(e) === 'retry' && this.gen.get(key) === g) {
        this.enqueue({ key, task, attempts: isTransport(e) ? 0 : 1, failures: 1, createdAt, expendable });
      }
      throw e;
    });
  }

  /** Снять ждущее решение по ключу: человек решил по этой карточке иначе в другом месте. Уже
   * летящий запрос не отменяется — только следующие повторы. */
  drop(key: string): void {
    this.bump(key);
    const i = this.jobs.findIndex((j) => j.key === key);
    if (i >= 0) this.jobs.splice(i, 1);
    if (this.jobs.length === 0 && this.timer != null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
  }

  /** Выход из аккаунта: ни одно ждущее решение не должно уйти с токеном следующего человека. */
  clear(): void {
    this.jobs = [];
    // Летящие решения прежнего человека после отказа в очередь не вернутся: их поколения нет.
    this.gen.clear();
    if (this.timer != null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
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
      const prev = this.jobs[same]!;
      this.jobs[same] = {
        ...job,
        attempts: Math.max(job.attempts, prev.attempts),
        failures: Math.max(job.failures, prev.failures),
      };
    } else {
      this.jobs.push(job);
      // Переполнение: сначала самые старые расходные задачи, потом самые старые решения.
      while (this.jobs.length > this.maxSize) {
        const i = this.jobs.findIndex((j) => j.expendable);
        this.jobs.splice(i >= 0 ? i : 0, 1);
      }
    }
    this.schedule();
  }

  private schedule(): void {
    if (this.jobs.length === 0 || this.flushing) return;
    const head = this.jobs[0]!;
    const step = Math.min(Math.max(head.failures - 1, 0), this.backoffMs.length - 1);
    const delay = this.backoffMs[step] ?? 0;
    if (this.timer != null) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.timer = null;
      this.flush();
    }, delay);
  }

  private async drain(): Promise<void> {
    while (this.jobs.length > 0) {
      const job = this.jobs[0]!;
      if (this.now() - job.createdAt > this.maxAgeMs) {
        this.remove(job);
        continue;
      }
      try {
        await this.chain(job.key, job.task);
        this.remove(job);
      } catch (e) {
        // Пока летело, по карточке решили иначе — задачи уже нет, проход идёт дальше.
        if (!this.jobs.includes(job)) continue;
        if (!isTransport(e)) job.attempts += 1;
        job.failures += 1;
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

  private bump(key: string): number {
    const g = (this.gen.get(key) ?? 0) + 1;
    this.gen.set(key, g);
    return g;
  }

  /** По одному ключу запросы идут строго друг за другом: снятие крестика не обгоняет летящий
   *  крестик (иначе сервер ответил бы 404 «снимать нечего», а крестик доехал бы следом и скрыл
   *  вещь — security 20.10, N-3). Разные карточки друг друга не ждут. */
  private chain(key: string, task: () => Promise<void>): Promise<void> {
    const prev = this.tails.get(key);
    const p = prev ? prev.then(task) : task();
    const tail = p.then(
      () => undefined,
      () => undefined,
    );
    this.tails.set(key, tail);
    void tail.then(() => {
      if (this.tails.get(key) === tail) this.tails.delete(key);
    });
    return p;
  }

  private remove(job: Job): void {
    const i = this.jobs.indexOf(job);
    if (i >= 0) this.jobs.splice(i, 1);
  }
}
