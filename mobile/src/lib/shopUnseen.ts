/**
 * Счётчик на сердце в баре (D-0.21): сколько сохранённых товаров человек ещё не видел во вкладке
 * «Избранное». Чистый редьюсер без RN, стор над ним — `store/shop.ts`.
 *
 * Источник правды — сервер (`unseen_count` в ответе favorite/unfavorite, `GET /favorites/unseen`),
 * клиент лишь держит последнее известное число и гасит его входом на вкладку. Правило простое и
 * потому заперто тестом: растёт только от ответа сервера на сохранение, гаснет от `seen`, а
 * `sync` с сервера всегда побеждает локальную догадку.
 */
export type UnseenAction =
  /** Ответ `POST /shop/products/{id}/favorite` (или DELETE): сервер сказал, сколько непросмотрено. */
  | { type: 'server'; count: number }
  /** Вход на вкладку «Избранное»: счётчик гаснет (сервер получает `POST /favorites/seen`). */
  | { type: 'seen' }
  /** Сохранили оптимистично, ответа ещё нет: +1, чтобы бейдж не отставал от жеста. */
  | { type: 'optimistic_add' };

export function unseenReduce(count: number, action: UnseenAction): number {
  switch (action.type) {
    case 'server':
      return Math.max(Math.round(action.count), 0);
    case 'seen':
      return 0;
    case 'optimistic_add':
      return count + 1;
    default:
      return count;
  }
}

/** Что рисовать на сердце: пусто до 1, число до 99, дальше «99+». */
export function unseenBadgeLabel(count: number): string | null {
  if (count <= 0) return null;
  return count > 99 ? '99+' : String(count);
}
