import type { ChatMessage } from '../types/deal';
import { api } from './client';

/** Newest-first cursor page of a deal's chat (D-25). Participants only (404 otherwise). */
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
