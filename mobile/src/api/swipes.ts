import type { InterestRead } from '../types/interest';
import { api } from './client';

/** Right-swipe «беру» → holds points. 422 insufficient_points / 409 already_interested. */
export function swipeRight(itemId: number): Promise<InterestRead> {
  return api<InterestRead>('/swipes/right', {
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

/** Withdraw an ACTIVE interest → releases the hold. */
export function cancelInterest(interestId: number): Promise<InterestRead> {
  return api<InterestRead>(`/interests/${interestId}/cancel`, { method: 'POST' });
}
