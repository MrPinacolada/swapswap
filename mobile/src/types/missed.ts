import type { ItemCondition } from './item';

/** Mirrors backend MissedItemRead (GET /swipes/missed). The last 10 left-swipes within 72h
 * that are still ACTIVE, newest first. `swiped_left_at` is UTC ISO — the client computes the
 * remaining slice of the 72h window from it (no server-side TTL field, D-03/D-08). */
export interface MissedItem {
  id: number;
  title: string;
  photos: string[];
  price_points: number;
  condition: ItemCondition | null;
  distance_bucket: 'own' | 'neighbor';
  category_name: string;
  swiped_left_at: string;
}
