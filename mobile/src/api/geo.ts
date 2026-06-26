import { api } from './client';

/** Cities a user may pick (geo-denied fallback, D-17). Server-authoritative. */
export function getCities(): Promise<string[]> {
  return api<string[]>('/geo/cities');
}
