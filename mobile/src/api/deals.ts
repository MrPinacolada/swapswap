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

/** Giver «Я отдала» (T2) → AGREED → GIVER_CONFIRMED. No points move yet. */
export function giverConfirm(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/giver-confirm`, { method: 'POST' });
}

/** Receiver «Я забрала» (T3) → GIVER_CONFIRMED → COMPLETED (422 if before the giver confirms). */
export function receiverConfirm(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/receiver-confirm`, { method: 'POST' });
}

/** «Есть проблема» (T7) → DISPUTED. Either participant; freezes timers; routes to moderation. */
export function disputeDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/dispute`, { method: 'POST' });
}

/** «Отменить сделку» (T4a/T4b) → CANCELLED + RELEASE, item back in the feed. 422 if the giver
 * tries to cancel after «Я отдала» (giver_cannot_cancel). */
export function cancelDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/cancel`, { method: 'POST' });
}

/** My deals as giver or receiver. `active` (default) → live deals; `all` → full history. */
export function getMyDeals(filter: 'active' | 'all' = 'active'): Promise<Deal[]> {
  return api<Deal[]>(`/deals?status_filter=${filter}`);
}
