import type { ConsentIn } from '../types/legal';
import type { User } from '../types/user';
import { api, apiForm } from './client';

export function getMe(): Promise<User> {
  return api<User>('/users/me');
}

/** B-04: partial profile update. Only the keys sent change server-side (model_fields_set); an
 * empty string clears the field. Used for «о себе» (bio) and name. */
export interface ProfilePatch {
  name?: string | null;
  bio?: string | null;
}
export function updateProfile(patch: ProfilePatch): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify(patch) });
}

export interface AvatarFile {
  uri: string;
  name: string;
  type: string;
}
/** B-04: upload the profile photo (multipart). Backend strips EXIF/GPS, resizes, stores in РФ;
 * returns the user with a presigned avatar_url. */
export function uploadAvatar(file: AvatarFile): Promise<User> {
  const form = new FormData();
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
  form.append('file', { uri: file.uri, name: file.name, type: file.type } as unknown as Blob);
  return apiForm<User>('/users/me/avatar', form);
}
/** B-04: remove the profile photo → back to the initials fallback. */
export function removeAvatar(): Promise<User> {
  return api<User>('/users/me/avatar', { method: 'DELETE' });
}

/** B-08: submit 152-ФЗ consent AFTER login. On 200 the returned User has consent_required=false,
 * which clears the ConsentGate. 422 on age_required / tos_required / consent_version_mismatch. */
export function submitConsent(body: ConsentIn): Promise<User> {
  return api<User>('/users/me/consent', { method: 'POST', body: JSON.stringify(body) });
}

/** Geo-denied fallback: set the district manually (server-validated). */
export function updateDistrict(district: string): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify({ district }) });
}

/** B-46: send the granted GPS point; the backend resolves the feed city (no external geocoder)
 * and returns the User with `district` set to that city (or unchanged/null if the point is outside
 * our launch geography → caller falls back to the manual picker). Requires geo_consent (422 else). */
export function updateLocation(lat: number, lon: number): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify({ lat, lon }) });
}

/** Soft-delete the account (204). 409 active_deal_exists if a live deal blocks it; after this
 * every authed call returns 403 account_deleted, which the client maps to a forced sign-out. */
export function deleteAccount(): Promise<void> {
  return api<void>('/users/me', { method: 'DELETE' });
}
