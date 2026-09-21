import { itemEntries, parseFavoriteEntries } from '../lib/favoriteEntries';
import { SHOP_FEED } from '../lib/shopFeed';
import type { FavoriteEntry, FavoriteItem } from '../types/favorite';
import { api } from './client';

/** My favorites with the derived badge `state`. */
export function getFavorites(): Promise<FavoriteItem[]> {
  return api<FavoriteItem[]>('/favorites');
}

/**
 * Экран «Избранное» (17, D-0.36): вещи и товары ОДНИМ списком по времени сохранения.
 *
 * С флагом `SHOP_FEED` это `GET /favorites/all`; без флага товаров не существует, и читается
 * прежний `GET /favorites` — тот же запрос, что раньше, завёрнутый в те же строки, чтобы у
 * экрана был один тип элемента, а не две ветки разметки. При выключенном `SHOP_FEED_ENABLED`
 * бэк и на `/favorites/all` отвечает только вещами, но дёргать новую ручку из старого бандла
 * незачем: OTA и деплой едут раздельно.
 */
export function getFavoriteEntries(): Promise<FavoriteEntry[]> {
  if (!SHOP_FEED) return getFavorites().then(itemEntries);
  return api<unknown>('/favorites/all').then(parseFavoriteEntries);
}

/** Remove a favorite (idempotent, 204). */
export function removeFavorite(itemId: number): Promise<void> {
  return api<void>(`/favorites/${itemId}`, { method: 'DELETE' });
}
