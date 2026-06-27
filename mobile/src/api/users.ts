import type { User } from '../types/user';
import { api } from './client';

export function getMe(): Promise<User> {
  return api<User>('/users/me');
}

/** Geo-denied fallback: set the district manually (server-validated). */
export function updateDistrict(district: string): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify({ district }) });
}

/** Soft-delete the account (204). 409 active_deal_exists if a live deal blocks it; after this
 * every authed call returns 403 account_deleted, which the client maps to a forced sign-out. */
export function deleteAccount(): Promise<void> {
  return api<void>('/users/me', { method: 'DELETE' });
}
