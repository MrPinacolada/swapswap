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
