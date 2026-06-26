import type { User } from '../types/user';
import { api } from './client';

export function getMe(): Promise<User> {
  return api<User>('/users/me');
}

/** Geo-denied fallback: set the district manually (server-validated). */
export function updateDistrict(district: string): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify({ district }) });
}
