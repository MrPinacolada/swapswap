/** Mirrors backend schemas/user.py: UserRead. */
export interface User {
  id: number;
  phone: string;
  name: string | null;
  /** B-04: presigned URL (short-lived) or null when no photo is set. */
  avatar_url: string | null;
  /** B-04: free-text «о себе» (≤120), public to deal participants. */
  bio: string | null;
  rating: number;
  /** B-04: COMPLETED-deal count shown beside the rating (<3 → «Новый участник»). */
  deals_done: number;
  city: string | null;
  district: string | null;
  /** B-08 post-login consent gate: true → no consent on file or a stale version. */
  consent_required: boolean;
  consent_version: string | null;
  /** B-13/D-37 (Цель 5): true once the user granted the try-on body-photo trans-border consent
   * (point-of-use). The try-on flow shows the consent step first when this is false. */
  tryon_consent: boolean;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал (трансграничная передача). false → перед
   * подключением бота показываем consent-чекпойнт. */
  telegram_consent: boolean;
  /** #41: the user's own opt-out state for the public profile — the settings toggle reflects it. */
  public_hidden: boolean;
}

/** #41: another participant's public profile (GET /users/{id}/public) — mirrors backend
 * PublicProfileRead. Strict whitelist: NO phone/bio/city/geo/consent. A deleted account surfaces
 * name/avatar = null with is_deleted true; rating/deal_count survive (past reputation). */
export interface PublicProfile {
  id: number;
  name: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
  /** D-86: сервисный профиль платформы (вещи с выездного расхламления). */
  is_seed: boolean;
  is_deleted: boolean;
  items_count: number;
}
