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
}
