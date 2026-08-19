import type { CounterpartyProfile, Deal, IncomingRequest } from '../types/deal';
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
export function receiverConfirm(dealId: number, conditionOk?: boolean): Promise<Deal> {
  // D-54: необязательный ответ «состояние соответствует фото?» — «нет» бьёт по рейтингу
  // отдающего; сеттлмент одинаковый в обоих случаях (никакого денежного рычага).
  return api<Deal>(`/deals/${dealId}/receiver-confirm`, {
    method: 'POST',
    body: conditionOk == null ? undefined : JSON.stringify({ condition_ok: conditionOk }),
  });
}

/** «Есть проблема» (T7) → DISPUTED. Either participant; freezes timers; routes to moderation. */
export function disputeDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/dispute`, { method: 'POST' });
}

/** D-59 «Вещь не получена?» — спор ПОСЛЕ авто-закрытия T6 (только settled_by=AUTO, окно 72ч).
 * Деньги/статус не меняются — очередь модератору. Причина обязательна (10..1000 символов). */
export function postDispute(dealId: number, reason: string): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/post-dispute`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

/** «Отменить сделку» (T4a/T4b) → CANCELLED + RELEASE, item back in the feed. 422 if the giver
 * tries to cancel after «Я отдала» (giver_cannot_cancel). */
export function cancelDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/cancel`, { method: 'POST' });
}

/** Receiver «Отменить заявку» (T1d, D-97): REQUESTED→CANCELLED без последствий — холда не было,
 * рейтинг/квота отмен не тронуты, вещь назад в ленту. 409 deal_not_requested если уже приняли. */
export function withdrawDeal(dealId: number): Promise<Deal> {
  return api<Deal>(`/deals/${dealId}/withdraw`, { method: 'POST' });
}

/** My deals as giver or receiver. `active` (default) → live deals; `all` → full history. */
export function getMyDeals(filter: 'active' | 'all' = 'active'): Promise<Deal[]> {
  return api<Deal[]>(`/deals?status_filter=${filter}`);
}

/** A: pending «Хочу забрать» on MY items — fetched on (re)connect so the accept-card surfaces
 * requests that arrived while offline (the deal:requested WS event is live-only; push is D-10). */
export function getIncomingRequests(): Promise<IncomingRequest[]> {
  return api<IncomingRequest[]>('/deals/incoming');
}

/** D-40: the OTHER participant's public profile for a deal I'm in (name, avatar, rating, N сделок).
 * 404 if I'm not a participant or the status doesn't expose it (REQUESTED/CANCELLED). */
export function getDealPartner(dealId: number): Promise<CounterpartyProfile> {
  return api<CounterpartyProfile>(`/deals/${dealId}/partner`);
}

/** D-110: «я прочитал этот чат» — сдвигает мой водяной знак до последнего сообщения.
 * Идемпотентна: повторный вызов не откатывает знак назад, поэтому её безопасно звать на каждое
 * входящее сообщение, пока экран чата в фокусе. */
export function markChatRead(dealId: number): Promise<void> {
  return api<void>(`/deals/${dealId}/chat/read`, { method: 'POST' });
}
