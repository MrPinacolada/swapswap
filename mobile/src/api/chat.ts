import type { PhotoFile } from '../api/items';
import type { ChatMessage } from '../types/deal';
import { api, apiForm } from './client';

/** Newest-first cursor page of a deal's chat (D-25). Participants only (404 otherwise).
 *  Presigned-ссылки на фото пересчитываются на КАЖДЫЙ ответ — обновить протухшую подпись можно
 *  просто перезапросив страницу, отдельной ручки для этого нет (D-80). */
export function getChat(dealId: number, cursor?: number, limit = 30): Promise<ChatMessage[]> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor != null) q.set('cursor', String(cursor));
  return api<ChatMessage[]>(`/deals/${dealId}/chat?${q.toString()}`);
}

/** Send a message. Writable while the deal is live (422 deal_closed once terminal). */
export function sendChat(dealId: number, text: string): Promise<ChatMessage> {
  return api<ChatMessage>(`/deals/${dealId}/chat`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
}

/**
 * Отправить фото в чат (D-80). Одно фото на сообщение; подпись необязательна.
 *
 * `clientMessageId` генерируется ОДИН раз на кадр и переживает ретраи — по нему сервер
 * распознаёт повтор после потерянного ответа и возвращает то же сообщение (200 вместо 201),
 * а не создаёт второе. Терять его между попытками нельзя, иначе смысл идемпотентности пропадает.
 */
export function sendChatPhoto(
  dealId: number,
  photo: PhotoFile,
  clientMessageId: string,
  caption?: string,
): Promise<ChatMessage> {
  const form = new FormData();
  // RN FormData принимает {uri,name,type}; TS знает только про Blob.
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  form.append('client_message_id', clientMessageId);
  if (caption) form.append('caption', caption);
  return apiForm<ChatMessage>(`/deals/${dealId}/chat/photo`, form);
}
