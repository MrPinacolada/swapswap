/** Mirrors backend schemas/deal.py + the deal:requested WS payload (D-18..D-23). */
export type DealStatus =
  | 'REQUESTED'
  | 'AGREED'
  | 'GIVER_CONFIRMED'
  | 'DISPUTED'
  | 'COMPLETED'
  | 'CANCELLED';

export interface Deal {
  id: number;
  item_id: number;
  giver_id: number;
  receiver_id: number;
  status: DealStatus;
  accepted_at: string | null;
}

/** Trust-profile of the requester, carried on the deal:requested WS event (D-13). */
export interface TrustProfile {
  id: number;
  name: string | null;
  avatar_url: string | null;
  rating: number;
}

/** An incoming «Хочу забрать» the giver must accept-gate (accept-card queue). */
export interface DealRequest {
  deal_id: number;
  item_id: number;
  item_title: string;
  requester: TrustProfile;
  key: number; // local list key / de-dup
}
