/** Mirrors backend schemas/legal.py. Public docs surfaced before login (152-ФЗ gate). */
export type LegalSlug = 'privacy' | 'tos' | 'community-rules' | 'pd-consent';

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
 * Consent payload sent inside POST /auth/verify (mirrors the backend `consent` object).
 * `version` must equal the current legal version or the server returns
 * `consent_version_mismatch`. `phone_pd`, `age18`, `tos` are required-to-register; the server
 * rejects with `consent_required` / `age_required` / `tos_required` if any is false.
 * `geo_pd` / `trans_border` may be false (limited functionality, not a hard block).
 */
export interface ConsentIn {
  version: string;
  phone_pd: boolean;
  geo_pd: boolean;
  trans_border: boolean;
  age18: boolean;
  tos: boolean;
  platform?: 'android' | 'ios' | 'web';
}
