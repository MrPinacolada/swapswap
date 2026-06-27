/** Mirrors backend schemas/deal.py + the deal:* WS payloads (D-18..D-25). */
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
  giver_confirmed_at: string | null;
  receiver_confirmed_at: string | null;
  disputed_at: string | null;
  /** Populated by GET /deals (list); null on action responses. */
  item_title: string | null;
  item_photo_url: string | null;
}

/** One chat message (D-25). `sender_id` null = platform system message. Immutable. */
export interface ChatMessage {
  id: number;
  sender_id: number | null;
  text: string;
  created_at: string;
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
