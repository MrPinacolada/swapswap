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
  /** Populated by GET /deals (list); null on action responses. Drives the REQUESTED-row
   * «осталось ~Xч» accept-window countdown (D-39). */
  created_at: string | null;
}

/** One chat message (D-25). `sender_id` null = platform system message. Immutable. */
export interface ChatMessage {
  id: number;
  sender_id: number | null;
  text: string;
  created_at: string;
}

/** Trust-profile of the requester, carried on the deal:requested WS event (D-13). `deal_count`
 * = the requester's COMPLETED deals → rendered «★ 4.8 (N сделок)» at the accept-gate. */
export interface TrustProfile {
  id: number;
  name: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
}

/** An incoming «Хочу забрать» on my item — from the deal:requested WS event OR the
 * GET /deals/incoming fetch on (re)connect (A). The giver accept-gates it. `created_at` drives
 * the «осталось ~Xч» accept-window countdown (D-39). */
export interface IncomingRequest {
  deal_id: number;
  item_id: number;
  item_title: string;
  created_at: string;
  requester: TrustProfile;
}

/** Queued accept-card entry — an IncomingRequest plus a local de-dup/list key. */
export type DealRequest = IncomingRequest & { key: number };

/** The OTHER deal participant's public profile (D-40), GET /deals/{id}/partner. Shown in the deal
 * so both sides know who they meet before the handover. Strict whitelist — no bio/phone/geo. When
 * the partner soft-deleted their account, `name`/`avatar_url` are null and `is_deleted` is true. */
export interface CounterpartyProfile {
  id: number;
  name: string | null;
  /** D-48: pre-declined FIRST name (падежи) for warm copy — «Написать {dative}» / «у {genitive}» /
   * «с {instrumental}». null when the backend couldn't decline confidently → fall back to `name`. */
  name_dative: string | null;
  name_genitive: string | null;
  name_instrumental: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
  is_deleted: boolean;
}
