import { create } from 'zustand';

import type { DealRequest, TrustProfile } from '../types/deal';

interface IncomingRequest {
  deal_id: number;
  item_id: number;
  item_title: string;
  requester: TrustProfile;
}

/** Giver-side queue of incoming «Хочу забрать» requests (from the deal:requested WS event).
 * The accept-card surfaces the head; accept/decline removes it. */
interface DealsState {
  pending: DealRequest[];
  onRequested: (r: IncomingRequest) => void;
  dismiss: (dealId: number) => void;
}

let seq = 0;

export const useDeals = create<DealsState>((set) => ({
  pending: [],
  onRequested: (r) =>
    set((s) => {
      if (s.pending.some((p) => p.deal_id === r.deal_id)) return s; // de-dup
      seq += 1;
      return { pending: [...s.pending, { ...r, key: seq }] };
    }),
  dismiss: (dealId) => set((s) => ({ pending: s.pending.filter((p) => p.deal_id !== dealId) })),
}));
