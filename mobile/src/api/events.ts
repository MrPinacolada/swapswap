import { api } from './client';
import type { EventCard, EventDetail } from '../types/event';

/** Active announcements for MY city, nearest first, each with the per-user `seen` flag (D-49). */
export function getActiveEvents(): Promise<EventCard[]> {
  return api<EventCard[]>('/events/active');
}

/** Full venue detail (PUBLISHED/ENDED only; hidden ids 404). */
export function getEvent(id: number): Promise<EventDetail> {
  return api<EventDetail>(`/events/${id}`);
}

/** Record that I saw the full-screen announcement — idempotent server-side (ON CONFLICT DO NOTHING).
 * Fire-and-forget from the overlay: the durable seen-truth lives on the backend, not the device. */
export function markEventSeen(id: number): Promise<void> {
  return api<void>(`/events/${id}/seen`, { method: 'POST' });
}
