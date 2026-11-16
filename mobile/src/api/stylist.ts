import type { PhotoFile } from '../types/photo';
import type {
  StylistMehReason,
  StylistMessage,
  StylistPhoto,
  StylistReactionResult,
  StylistReportReason,
  StylistSendIn,
  StylistSendResult,
  StylistThread,
} from '../types/stylist';
import { api, apiForm } from './client';

/** Нить (волна 4, `18-wave4-spec.md` шаги 1–5): за флагом 2.0 на бэке, посеву закрыто. */

export interface ThreadQuery {
  /** Страница раньше этого сообщения (прокрутка вверх). */
  before_id?: number;
  /** Догрузка после этого сообщения (фокус, переподключение сокета). */
  after_id?: number;
  limit?: number;
}

export function getStylistThread(q: ThreadQuery = {}): Promise<StylistThread> {
  const parts = Object.entries(q)
    .filter(([, v]) => v != null)
    .map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`);
  return api<StylistThread>(`/stylist/thread${parts.length ? `?${parts.join('&')}` : ''}`);
}

/** 202 — новая пара, 200 — повтор того же `client_msg_id`. 409 `stylist_busy` (ответ ещё идёт),
 *  409 `stylist_conflict` (тот же id, другой вопрос), 403 `stylist_consent`, 422 `stylist_photo_expired`,
 *  429 потолок, 503 Нить недоступна. */
export function sendStylistMessage(body: StylistSendIn): Promise<StylistSendResult> {
  return api<StylistSendResult>('/stylist/messages', { method: 'POST', body: JSON.stringify(body) });
}

export function retryStylistAnswer(answerId: number): Promise<StylistMessage> {
  return api<StylistMessage>(`/stylist/messages/${answerId}/retry`, { method: 'POST' });
}

/** «Очистить переписку»: разговор, память и сказанное Нити в подборе. ♥ на образах остаются. */
export function clearStylistThread(): Promise<void> {
  return api<void>('/stylist/thread', { method: 'DELETE' });
}

export function likeStylistLook(answerId: number, n: number): Promise<StylistReactionResult> {
  return api<StylistReactionResult>(`/stylist/messages/${answerId}/looks/${n}/like`, { method: 'POST' });
}

/** «На мне»: образ ответа рисуется на её фигуре; готовый кадр приходит событием `stylist:answer`. */
export function onMeStylistLook(answerId: number, n: number): Promise<StylistReactionResult> {
  return api<StylistReactionResult>(`/stylist/messages/${answerId}/looks/${n}/on-me`, { method: 'POST' });
}

export function unlikeStylistLook(answerId: number, n: number): Promise<StylistReactionResult> {
  return api<StylistReactionResult>(`/stylist/messages/${answerId}/looks/${n}/like`, { method: 'DELETE' });
}

export function mehStylistLook(
  answerId: number,
  n: number,
  reasons: StylistMehReason[],
): Promise<StylistReactionResult> {
  return api<StylistReactionResult>(`/stylist/messages/${answerId}/looks/${n}/meh`, {
    method: 'POST',
    body: JSON.stringify({ reasons }),
  });
}

export function unmehStylistLook(answerId: number, n: number): Promise<StylistReactionResult> {
  return api<StylistReactionResult>(`/stylist/messages/${answerId}/looks/${n}/meh`, { method: 'DELETE' });
}

/** Жалоба на ответ (шаг 5). Повтор на тот же ответ — та же жалоба; 10 в сутки. */
export function reportStylistAnswer(
  answerId: number,
  reason: StylistReportReason,
  comment: string | null,
): Promise<void> {
  return api<void>(`/stylist/messages/${answerId}/report`, {
    method: 'POST',
    body: JSON.stringify({ reason, comment }),
  });
}

/** Фото к вопросу (шаг 4): сервер снимает EXIF и ужимает; `photo_id` живёт 15 минут. */
export function uploadStylistPhoto(photo: PhotoFile): Promise<StylistPhoto> {
  const form = new FormData();
  // RN FormData принимает {uri,name,type}; TS знает только про Blob.
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  return apiForm<StylistPhoto>('/stylist/photo', form);
}
