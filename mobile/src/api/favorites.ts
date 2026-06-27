import type { FavoriteItem } from '../types/favorite';
import { api } from './client';

/** My favorites with the derived badge `state`. */
export function getFavorites(): Promise<FavoriteItem[]> {
  return api<FavoriteItem[]>('/favorites');
}

/** Remove a favorite (idempotent, 204). */
export function removeFavorite(itemId: number): Promise<void> {
  return api<void>(`/favorites/${itemId}`, { method: 'DELETE' });
}
