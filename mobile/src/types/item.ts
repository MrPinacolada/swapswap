/** Mirrors backend schemas/item.py + models/enums.py. */
export type ItemType = 'GIVEAWAY' | 'BARTER' | 'SALE';
export type ItemStatus =
  | 'PENDING'
  | 'NEEDS_REVIEW' // low-confidence moderation → human queue; owner-only, not in the feed
  | 'ACTIVE'
  | 'RESERVED'
  | 'HANDED_OVER'
  | 'REJECTED';
export type ItemCondition = 'NEW' | 'GOOD' | 'FAIR';

export interface Item {
  id: number;
  owner_id: number;
  type: ItemType;
  category_id: number;
  condition: ItemCondition | null;
  price_points: number | null;
  photos: string[];
  title: string;
  description: string | null;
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
  distance_bucket: 'own' | 'neighbor';
  category_name: string;
}
