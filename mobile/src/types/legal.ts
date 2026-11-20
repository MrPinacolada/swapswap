/** Mirrors backend schemas/legal.py. Public docs surfaced before login (152-ФЗ gate).
 * `recsys` (D-0.49, юрист §5 п.5): «Правила применения рекомендательных технологий»,
 * ст. 10.2-2 149-ФЗ. Информирует, а не принимается: в обязательные галки консента не входит. */
export type LegalSlug = 'privacy' | 'tos' | 'community-rules' | 'pd-consent' | 'oferta' | 'recsys';

/** Item in the GET /legal/documents list (no body). */
export interface LegalDocumentSummary {
  slug: string;
  title: string;
  version: string;
}

/** Full doc from GET /legal/documents/{slug} — `body` is Markdown. */
export interface LegalDocument {
  slug: string;
  title: string;
  version: string;
  body: string;
}

/**
 * Consent payload POSTed to /users/me/consent AFTER login (B-08; mirrors backend schemas/user.py
 * ConsentIn). `version` must equal the current legal version or the server returns
 * `consent_version_mismatch`. `age18` + `tos` are required-to-proceed (422 `age_required` /
 * `tos_required` if false); `phone_pd` is audit-only now (phone runs on contract basis, not
 * consent); `geo_pd` / `trans_border` may be false (limited functionality, not a hard block).
 */
export interface ConsentIn {
  version: string;
  phone_pd: boolean;
  geo_pd: boolean;
  trans_border: boolean;
  age18: boolean;
  tos: boolean;
  platform?: 'android' | 'ios' | 'web';
  /** D-197: галка ПД экрана «Мы обновили приложение» включает и эти цели. */
  tryon?: boolean;
  mood_face?: boolean;
}
