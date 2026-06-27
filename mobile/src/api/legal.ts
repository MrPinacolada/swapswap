import type { LegalDocument, LegalDocumentSummary } from '../types/legal';
import { api } from './client';

/** PUBLIC (no auth) — needed before login to render the consent gate + doc reader. */
export function getLegalDocuments(): Promise<LegalDocumentSummary[]> {
  return api<LegalDocumentSummary[]>('/legal/documents');
}

export function getLegalDocument(slug: string): Promise<LegalDocument> {
  return api<LegalDocument>(`/legal/documents/${slug}`);
}
