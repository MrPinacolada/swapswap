import type { LegalDocument, LegalDocumentSummary } from '../types/legal';
import { api } from './client';

/** PUBLIC (no auth) — needed before login to render the consent gate + doc reader. */
export function getLegalDocuments(): Promise<LegalDocumentSummary[]> {
  return api<LegalDocumentSummary[]>('/legal/documents');
}

export function getLegalDocument(slug: string): Promise<LegalDocument> {
  return api<LegalDocument>(`/legal/documents/${slug}`);
}

/** SWAP 2.0, волна 1 (§1.3): версия согласий отдельным полем. Публичная, без токена. */
export function getConsentVersion(): Promise<{ version: string }> {
  return api<{ version: string }>('/legal/consent-version');
}
