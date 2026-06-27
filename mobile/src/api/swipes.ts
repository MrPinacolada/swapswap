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
