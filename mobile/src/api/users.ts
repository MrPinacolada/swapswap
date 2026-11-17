import type { ConsentIn } from '../types/legal';
import type { User } from '../types/user';
import { api } from './client';

export function getMe(): Promise<User> {
  return api<User>('/users/me');
}

/** B-04: partial profile update. Only the keys sent change server-side (model_fields_set); an
 * empty string clears the field. В 2.0 правится только имя. */
export interface ProfilePatch {
  name?: string | null;
}
export function updateProfile(patch: ProfilePatch): Promise<User> {
  return api<User>('/users/me', { method: 'PATCH', body: JSON.stringify(patch) });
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

/** Soft-delete the account (204). After this every authed call returns 403 account_deleted, which the client maps to a forced sign-out. */
export function deleteAccount(): Promise<void> {
  return api<void>('/users/me', { method: 'DELETE' });
}

// ── Согласия ────────────────────────────────────────────────────────────────────────────────

/** Цель 4 point-of-use consent — выдаётся ПОСЛЕ отказа (403/422 trans_border_consent_required),
 * когда карточка согласия поднялась прямо на месте. Не трогает остальные цели, в отличие от
 * `submitConsent`: тот перезаписывает все разом, а текущего `geo_pd` клиент не знает и молча
 * отозвал бы его. Возвращает обновлённого User. */
export function grantTransBorderConsent(platform?: string | null): Promise<User> {
  return api<User>('/users/me/trans-border-consent', {
    method: 'POST',
    body: JSON.stringify({ platform: platform ?? null }),
  });
}

/** Волна 7 (1.2): согласия по целям для «Данных и приватности». `tryon_photo` — «есть её фото». */
export interface Consents {
  trans_border: boolean;
  geo: boolean;
  telegram: boolean;
  mood_face: boolean;
  tryon_photo: boolean;
}
export type ConsentPurpose = 'trans_border' | 'geo' | 'telegram' | 'mood_face';

export function getConsents(): Promise<Consents> {
  return api<Consents>('/users/me/consents');
}

export function grantConsent(purpose: ConsentPurpose, platform: string): Promise<Consents> {
  return api<Consents>(`/users/me/consents/${purpose}`, {
    method: 'PUT',
    body: JSON.stringify({ platform }),
  });
}

/** Отзыв (ст. 9 ч. 2 152-ФЗ): последствия сервер делает сразу — матрица в `services/consents.py`. */
export function revokeConsent(purpose: ConsentPurpose, platform: string): Promise<Consents> {
  return api<Consents>(`/users/me/consents/${purpose}?platform=${encodeURIComponent(platform)}`, {
    method: 'DELETE',
  });
}

/** Волна 7 (1.4): выключатель «Образ на мне каждое утро». */
export function setPrefs(body: { daily_on_me_enabled: boolean }): Promise<User> {
  return api<User>('/users/me/prefs', { method: 'PATCH', body: JSON.stringify(body) });
}

/** «Примерять образы на моём фото» явно, с экрана, где назван fashn.ai (США) (security 17.11, H-1). */
export function grantTryonConsent(platform: string): Promise<Consents> {
  return api<Consents>('/users/me/tryon-consent', { method: 'POST', body: JSON.stringify({ platform }) });
}
