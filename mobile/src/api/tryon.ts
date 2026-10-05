import type { TryOnResult } from '../types/tryon';
import type { User } from '../types/user';
import { api, apiForm } from './client';

export interface BodyPhotoFile {
  uri: string;
  name: string;
  type: string;
}

/** B-13/D-37: virtual try-on (multipart). The backend strips EXIF, stores the body photo RF-first
 * (ст.18 ч.5), calls the foreign provider, DELETES the body shot right after, and returns a
 * presigned result. 403 tryon_consent_required if Цель 5 isn't granted; 429 tryon_quota_exceeded. */
export function runTryOn(itemId: number, file: BodyPhotoFile): Promise<TryOnResult> {
  const form = new FormData();
  form.append('item_id', String(itemId));
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
  form.append('file', { uri: file.uri, name: file.name, type: file.type } as unknown as Blob);
  return apiForm<TryOnResult>('/tryon', form);
}

/** Примерка товара магазина из ленты Shop (05.10): та же ручка и тот же ответ, вместо `item_id`
 * уезжает `product_id`. Кадр товара выбирает сервер (оценка нейронки по кадрам). На бэке старее
 * этой сборки поле неизвестно, и он ответит 422: такой бэк и пилюлю на карточке не включает
 * (`tryon_available`), так что сюда человек с ним не дойдёт. */
export function runProductTryOn(productId: number, file: BodyPhotoFile): Promise<TryOnResult> {
  const form = new FormData();
  form.append('product_id', String(productId));
  form.append('file', { uri: file.uri, name: file.name, type: file.type } as unknown as Blob);
  return apiForm<TryOnResult>('/tryon', form);
}

/** Цель 5 point-of-use consent (B-13/D-37) — granted the first time the user taps «Примерить».
 * Returns the updated User (tryon_consent=true) so the profile store clears the consent step. */
export function grantTryOnConsent(platform?: string | null): Promise<User> {
  return api<User>('/users/me/tryon-consent', {
    method: 'POST',
    body: JSON.stringify({ platform: platform ?? null }),
  });
}
