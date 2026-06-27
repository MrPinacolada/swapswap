import type { Deal } from '../types/deal';
import { api } from './client';

/** «Хочу забрать» → create a REQUESTED deal; the giver accept-gates it.
 * 409 already_requested / item_not_available · 422 self_request · 429 rate-limited. */
export function requestItem(itemId: number): Promise<Deal> {
  return api<Deal>(`/items/${itemId}/request`, { method: 'POST' });
}

/** Giver «Принять» → HOLD + RESERVED + AGREED (422 receiver_insufficient if the taker can't afford). */
export function acceptDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/accept`, { method: 'POST' });
}

/** Giver «Отклонить» → item back in the feed, no penalty. */
export function declineDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/decline`, { method: 'POST' });
}
