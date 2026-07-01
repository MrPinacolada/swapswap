/** Mirrors backend schemas/item.py + models/enums.py. */
export type ItemType = 'GIVEAWAY' | 'BARTER' | 'SALE';
export type ItemStatus =
  | 'PENDING'
  | 'NEEDS_REVIEW' // low-confidence moderation → human queue; owner-only, not in the feed
  | 'ACTIVE'
  | 'PENDING_ACCEPTANCE' // D-18: a receiver tapped «Хочу забрать»; item left the feed, awaiting the owner
  | 'RESERVED'
  | 'HANDED_OVER'
  | 'REJECTED';
// B-05: 4-level freshness scale (NEW > LIKE_NEW > GOOD > FAIR), user-declared + neuro-verified.
export type ItemCondition = 'NEW' | 'LIKE_NEW' | 'GOOD' | 'FAIR';

export interface Item {
  id: number;
  owner_id: number;
  type: ItemType;
  condition: ItemCondition | null; // B-05: effective (priced) condition
  category_id: number;
  price_points: number | null;
  photos: string[];
  title: string;
  description: string | null;
  // B-05: neuro defect tags + optional user note (shown to the receiver, descriptive only).
  defect_flags: string[] | null;
  condition_note: string | null;
  status: ItemStatus;
  rejected_reason: string | null;
  district: string | null;
  created_at: string;
}

/** Feed card — NO raw lat/lon (privacy, D-03). */
export interface FeedItem {
  id: number;
  title: string;
  photos: string[];
  price_points: number;
  condition: ItemCondition | null;
  defect_flags: string[]; // B-05: neuro defect tags shown to the receiver before pickup
  condition_note: string | null;
  distance_bucket: 'own' | 'neighbor';
  category_name: string;
}
