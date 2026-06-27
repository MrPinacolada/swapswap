import type { MissedItem } from '../types/missed';
import { api } from './client';

/** Right-swipe «в избранное» → Favorite (204, zero-cost, no hold, D-18). */
export function swipeRight(itemId: number): Promise<void> {
  return api<void>('/swipes/right', {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
  });
}

/** Left-swipe «мимо» → permanent skip (204). */
export function swipeLeft(itemId: number): Promise<void> {
  return api<void>('/swipes/left', {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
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
