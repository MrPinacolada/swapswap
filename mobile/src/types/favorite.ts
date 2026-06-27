import type { ItemCondition } from './item';

/** Mirrors backend schemas/favorite.py. `state` drives the card badge + button (D-18). */
export type FavoriteState = 'available' | 'pending' | 'reserved' | 'gone' | 'mine';

export interface FavoriteItem {
  item_id: number;
  title: string;
  photos: string[];
  price_points: number;
  condition: ItemCondition | null;
  category_name: string;
  distance_bucket: 'own' | 'neighbor';
  state: FavoriteState;
}
