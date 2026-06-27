// API base for the SWAP backend. Read from Vite env so prod/staging can point
// at the real host; dev defaults to the local backend. The landing only ever
// calls public, unauthenticated legal endpoints (no PD, no auth header).
export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/+$/, '') ??
  'http://localhost:8000'

export interface LegalDocument {
  slug: string
  title: string
  version: string
  body: string
}

/** GET {API_BASE}/legal/documents/{slug} → full document (body is Markdown). */
export async function fetchLegalDocument(
  slug: string,
  signal?: AbortSignal,
): Promise<LegalDocument> {
  const res = await fetch(`${API_BASE}/legal/documents/${encodeURIComponent(slug)}`, {
    headers: { Accept: 'application/json' },
    signal,
  })
  if (!res.ok) {
    throw new Error(`Не удалось загрузить документ (${res.status})`)
  }
  return (await res.json()) as LegalDocument
}
