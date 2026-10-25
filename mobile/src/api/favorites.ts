import { parseFavoriteEntries } from '../lib/favoriteEntries';
import type { FavoriteEntry } from '../types/favorite';
import { api } from './client';

/** Сохранённые товары (D-0.36): `GET /favorites/all`, новые первыми. */
export function getFavoriteEntries(): Promise<FavoriteEntry[]> {
  return api<unknown>('/favorites/all').then(parseFavoriteEntries);
}
