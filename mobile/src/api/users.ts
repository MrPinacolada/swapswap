import type { FeedItem } from '../types/item';
import type { ConsentIn } from '../types/legal';
import type { ServerFeedPosition, UserHint } from '../types/shopApi';
import type { PublicProfile, User } from '../types/user';
import { api, apiForm } from './client';

export function getMe(): Promise<User> {
  return api<User>('/users/me');
}

/** #41: another participant's public profile. Rejects (not_found) if the profile is hidden
 * (opt-out) or the id doesn't exist — same 404 for both (anti-enumeration). */
export function getPublicProfile(userId: number): Promise<PublicProfile> {
  return api<PublicProfile>(`/users/${userId}/public`);
}

/** B-86: размер страницы профиля. Экран сравнивает с ним длину пришедшей страницы («короче —
 * значит последняя»), поэтому число обязано быть ОДНО: разъехавшись, оно даст либо лишний запрос
 * на каждый профиль, либо молча обрезанный грид. Бэк зажимает limit в 1…50. */
export const PROFILE_ITEMS_PAGE_SIZE = 20;

/** #41: that user's ACTIVE items for their public profile (offset-paginated catalogue).
 * B-86: `page` реально используется — экран догружает следующие страницы по скроллу. */
export function getPublicProfileItems(userId: number, page = 1): Promise<FeedItem[]> {
  return api<FeedItem[]>(`/users/${userId}/items?page=${page}&limit=${PROFILE_ITEMS_PAGE_SIZE}`);
}

/** B-04: partial profile update. Only the keys sent change server-side (model_fields_set); an
 * empty string clears the field. Used for «о себе» (bio), name, the #41 profile opt-out and the
 * D-0.49 shop-personalisation opt-out. */
export interface ProfilePatch {
  name?: string | null;
  bio?: string | null;
  public_hidden?: boolean;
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

/** Баннер «сердечко ≠ заявка» показан (gates 2026-08-12). Идемпотентен; шлётся в момент
 * показа fire-and-forget — обучение не должно зависеть от сети. */
export function markFavoriteHintSeen(): Promise<void> {
  return api<void>('/users/me/favorite-hint-seen', { method: 'POST' });
}

/** D-125: полноэкранный анонс образа дня показан. Шлётся в момент ПОЯВЛЕНИЯ экрана, а не его
 * закрытия и не по факту чтения профиля: профиль читается на каждом старте, и единственный за
 * жизнь показ сгорал бы, ни разу не показавшись. Идемпотентна (204 и на повтор). */
export function markDailyLookPromoSeen(): Promise<void> {
  return api<void>('/users/me/daily-look-promo-seen', { method: 'POST' });
}

// ── D-0.36 / 08-ui-final §1.5–1.6: серверная позиция ленты и разовые подсказки ───────────────

/** Серверная позиция ленты `main | kids | free` (D-0.3 / D-0.26). Пока Shop на бэке выключен,
 * принимается только `free` (422 `shop_disabled`); шлём fire-and-forget из `store/feedModeSync`,
 * локальное значение — источник правды до ответа. */
export function putFeedPosition(position: ServerFeedPosition): Promise<void> {
  return api<unknown>('/users/me/feed-position', {
    method: 'PUT',
    body: JSON.stringify({ position }),
  }).then(() => undefined);
}

/** Разовая подсказка показана: `shop_switcher` (тултип переключателя лент при первом открытии
 * Shop) или `free_disc` (тултип диска при первом входе в Даром). Как `markFavoriteHintSeen`: в
 * момент показа, идемпотентно, обучение не зависит от сети. */
export function markHintSeen(hint: UserHint): Promise<void> {
  return api<void>(`/users/me/hints/${hint}/seen`, { method: 'POST' });
}

/** Онбординг v2 пройден (D-0.29): сервер пишет `onboarding_version = 2` и возвращает профиль с
 * `onboarding_required = false`. Идемпотентен (повтор ничего не меняет). Шлётся из
 * `store/onboardingSync` — при сетевой ошибке человека НЕ запираем: локальная отметка уже
 * стоит, запрос повторится на следующем чтении профиля. */
export function completeOnboarding(): Promise<User> {
  return api<User>('/users/me/onboarding/complete', { method: 'POST' });
}

// ── Play-P0 (D-63): блокировка + жалоба на пользователя ─────────────────────────────────────

export interface BlockedUser {
  id: number;
  name: string | null;
  avatar_url: string | null;
}

export type UserReportReason =
  | 'HARASSMENT'
  | 'SCAM_NO_SHOW'
  | 'INAPPROPRIATE_PROFILE'
  | 'SPAM'
  | 'FAKE_ACCOUNT'
  /** D-80: жалоба на КОНКРЕТНОЕ сообщение чата — предлагается только из чата, на профиле её
   *  в списке нет (там жалуются на человека, а не на кадр). */
  | 'INAPPROPRIATE_CONTENT'
  | 'OTHER';

/** Идемпотентно (204 и на повтор). После блока: его вещи уходят из ленты (в обе стороны),
 * профили друг друга — 404, новые заявки между парой — 404. Живые сделки и их чат НЕ рвутся. */
export function blockUser(userId: number): Promise<void> {
  return api<void>(`/users/${userId}/block`, { method: 'POST' });
}

export function unblockUser(userId: number): Promise<void> {
  return api<void>(`/users/${userId}/block`, { method: 'DELETE' });
}

export function getBlockedUsers(): Promise<BlockedUser[]> {
  return api<BlockedUser[]>('/users/me/blocked');
}

/** Жалоба уходит в человеческую CRM-очередь (без автосанкций). note обязателен при OTHER.
 *
 * D-80: `sourceMessageId` привязывает жалобу к сообщению чата. Это не косметика — пока такая
 * жалоба не разобрана, фото этого сообщения перестаёт отдаваться обоим участникам (у модератора
 * оно остаётся видимым). Без якоря модератор ищет нужный кадр глазами в длинном транскрипте. */
export function reportUser(
  userId: number,
  reason: UserReportReason,
  note?: string,
  sourceMessageId?: number,
): Promise<void> {
  return api<void>(`/users/${userId}/report`, {
    method: 'POST',
    body: JSON.stringify({
      reason,
      note: note ?? null,
      source_message_id: sourceMessageId ?? null,
    }),
  });
}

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
