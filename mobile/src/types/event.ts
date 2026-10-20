/**
 * Event announcements (D-49) — mirrors the backend Pydantic schemas (schemas/event.py).
 * Backend is the source of truth; keep these in sync in the same PR when the contract changes.
 * Timestamps are ISO-8601 strings (UTC on the wire; formatted to local on display).
 */

export interface EventCard {
  id: number;
  title: string;
  cover_image_url: string | null;
  city: string;
  starts_at: string;
  ends_at: string;
  /** Server-side, per-user (EventSeen). The overlay fires only while false; the banner ignores it. */
  seen: boolean;
  /** Публичная площадка — строка анонса на «Сегодня» (холст `TodayEvent`). Необязательное: OTA раньше бэка. */
  address?: string | null;
}

export type EventStatus = 'DRAFT' | 'PUBLISHED' | 'ENDED' | 'CANCELLED';

export interface EventDetail {
  id: number;
  title: string;
  description: string | null;
  city: string;
  address: string;
  lat: number;
  lon: number;
  starts_at: string;
  ends_at: string;
  cover_image_url: string | null;
  status: EventStatus;
}
