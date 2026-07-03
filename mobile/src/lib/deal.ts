import { color } from '../theme';
import type { Deal, DealStatus } from '../types/deal';

export type DealRole = 'giver' | 'receiver';

/** Which side of the deal the current user is on (null if neither — shouldn't happen). */
export function dealRole(deal: Deal, userId: number | null): DealRole | null {
  if (userId == null) return null;
  if (deal.giver_id === userId) return 'giver';
  if (deal.receiver_id === userId) return 'receiver';
  return null;
}

/** True when the deal is waiting on THIS user's action (the «Твой ход» signal):
 * giver in AGREED («Я отдала»), receiver in GIVER_CONFIRMED («Я забрала»). */
export function isMyTurn(deal: Deal, userId: number | null): boolean {
  const role = dealRole(deal, userId);
  if (role === 'giver') return deal.status === 'AGREED';
  if (role === 'receiver') return deal.status === 'GIVER_CONFIRMED';
  return false;
}

/** Chat is writable while the deal is live; terminal deals are read-only history (D-25). */
export function isChatWritable(status: DealStatus): boolean {
  return status === 'AGREED' || status === 'GIVER_CONFIRMED' || status === 'DISPUTED';
}

/** Can THIS user cancel now (T4a/T4b)? Any side in AGREED; receiver-only in GIVER_CONFIRMED
 * (the giver can't cancel after «Я отдала» — sequencing). */
export function canCancel(deal: Deal, role: DealRole): boolean {
  if (deal.status === 'AGREED') return true;
  if (deal.status === 'GIVER_CONFIRMED') return role === 'receiver';
  return false;
}

/** Neutral cancel-shim copy (D-14: «показатель надёжности», never «штраф»). The receiver in
 * GIVER_CONFIRMED gets a hint to open a dispute instead if the item never arrived. */
export function cancelCopy(deal: Deal, role: DealRole): { title: string; body: string } {
  if (deal.status === 'GIVER_CONFIRMED' && role === 'receiver') {
    return {
      title: 'Отменить получение?',
      body: 'Вещь вернётся в ленту. Это повлияет на твой показатель надёжности. Если есть проблема — открой спор, а не отменяй.',
    };
  }
  return {
    title: 'Отменить сделку?',
    body: 'Вещь вернётся в ленту. Это повлияет на твой показатель надёжности.',
  };
}

// Accept window for a «Хочу забрать» request — mirrors backend `deal_request_timeout_hours` (D-39).
// Past it, the expiry worker cancels the request and returns the item to the feed (T1c).
export const DEAL_REQUEST_TIMEOUT_HOURS = 6;

/** Short urgency label for the accept window, off the deal's `created_at`:
 * «осталось ~4 ч» · «меньше часа» · «время истекло». Drives the badge-less, push-less reminder
 * the ux-gate asked for (D-39) — visible in the DealRow «Хотят забрать» row and the accept-card. */
export function requestCountdownLabel(createdAt: string): string {
  const ms = new Date(createdAt).getTime() + DEAL_REQUEST_TIMEOUT_HOURS * 3_600_000 - Date.now();
  if (ms <= 0) return 'время истекло';
  if (ms < 3_600_000) return 'меньше часа';
  return `осталось ~${Math.ceil(ms / 3_600_000)} ч`;
}

const AUTO_SETTLE_HOURS = 72; // T6 window (D-20)

/** Hours until the giver-favour auto-settle (T6), or null if not applicable / already past. */
export function autoSettleHoursLeft(giverConfirmedAt: string | null): number | null {
  if (!giverConfirmedAt) return null;
  const deadline = new Date(giverConfirmedAt).getTime() + AUTO_SETTLE_HOURS * 3_600_000;
  const ms = deadline - Date.now();
  return ms <= 0 ? 0 : Math.ceil(ms / 3_600_000);
}

/** Short neutral status label for a deal card (receiver/giver-agnostic). */
export function dealStatusLabel(status: DealStatus): string {
  switch (status) {
    case 'AGREED':
      return 'Договорились';
    case 'GIVER_CONFIRMED':
      return 'Ждём получателя';
    case 'DISPUTED':
      return 'На рассмотрении';
    case 'COMPLETED':
      return 'Передано';
    case 'CANCELLED':
      return 'Отменена';
    default:
      return 'Запрос';
  }
}

/** B-37: colour convention for a deal-status chip (shared by DealRow's terminal rows + the DealChat
 * header, so the two never drift). COMPLETED/GIVER_CONFIRMED = give-green «отдано» (the only green
 * semantic in the system, DESIGN.md); CANCELLED = muted neutral; DISPUTED = neutral-ink. */
export function statusChip(status: DealStatus): { bg: string; fg: string } {
  switch (status) {
    case 'GIVER_CONFIRMED':
    case 'COMPLETED':
      return { bg: color.giveTint, fg: color.giveDeep };
    case 'DISPUTED':
      return { bg: color.surfaceSunk, fg: color.ink };
    case 'CANCELLED':
      return { bg: color.surfaceSunk, fg: color.muted };
    default:
      return { bg: color.accentTint, fg: color.accentDeep };
  }
}

/** B-37: terminal deals (COMPLETED / CANCELLED) sink below the active ones in «Сделки». */
export function isTerminalDeal(status: DealStatus): boolean {
  return status === 'COMPLETED' || status === 'CANCELLED';
}
