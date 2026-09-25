import type { MissedItem } from '../types/missed';
import { api } from './client';

/** Волна 1 сигналов ленты (feed-signals.md §4.1 + §12.1): опциональный довесок к свайпу.
 * Зеркало серверной схемы — все поля optional/null, старый контракт не тронут. Поля шлются
 * всегда; при выключенном серверном флаге сбора они молча игнорируются. */
export interface SwipeSignals {
  /** uuid свайпа — серверный дедуп ретраев (8..64 символа). */
  interaction_id?: string | null;
  /** Время видимости карточки топовой, мс (0..120000, паузы — §4.2). */
  dwell_ms?: number | null;
  /** Счётчик пролистанных фото карточки (0..20). */
  photo_views?: number | null;
  /** Был ли пинч-зум фото. */
  zoomed?: boolean | null;
  /** Волна C: открывала ли второй экран карточки (описание) до решения. В Даром это слайд
   * CardInfoPage, в Shop экран товара. Засчитывается после порога видимости (`INFO_OPENED_MIN_MS`),
   * случайный тап не в счёт. Старые клиенты поле не шлют, сервер читает отсутствие как null. */
  info_opened?: boolean | null;
  /** §12.1: индекс карточки ВНУТРИ своей страницы GET /feed (карта на момент фетча). */
  position?: number | null;
  /** §12.1: сквозной номер карточки в сессии (границы — эпизод D-60). */
  session_seq?: number | null;
}

/** Right-swipe «в избранное» → Favorite (204, zero-cost, no hold, D-18). */
export function swipeRight(itemId: number, signals?: SwipeSignals): Promise<void> {
  return api<void>('/swipes/right', {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId, ...signals }),
  });
}

/** Left-swipe «мимо» → permanent skip (204). */
export function swipeLeft(itemId: number, signals?: SwipeSignals): Promise<void> {
  return api<void>('/swipes/left', {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId, ...signals }),
  });
}

/** Last 10 left-swipes within 72h, still ACTIVE, newest first (the «Пропущенные» segment). */
export function getMissed(): Promise<MissedItem[]> {
  return api<MissedItem[]>('/swipes/missed');
}

/** Un-skip a missed item → it returns to the feed (204, zero-cost). 404 missed_swipe_not_found
 * (already reclaimed/expired) · 409 item_not_available (item left the feed). */
export function reclaimMissed(itemId: number): Promise<void> {
  return api<void>(`/swipes/missed/${itemId}/reclaim`, { method: 'POST' });
}
