// Single registry of the backend-served legal documents (D-14). The footer links,
// the /legal/:slug pages, and the in-flow consent modal all agree on this list.
// Slugs mirror backend/app/services/legal_service.py — backend is the contract.
export type LegalSlug = 'privacy' | 'tos' | 'community-rules' | 'pd-consent' | 'oferta'

export const LEGAL_DOC_LIST: ReadonlyArray<{ slug: LegalSlug; label: string }> = [
  { slug: 'privacy', label: 'Политика конфиденциальности' },
  { slug: 'tos', label: 'Пользовательское соглашение' },
  { slug: 'community-rules', label: 'Правила сообщества' },
  { slug: 'pd-consent', label: 'Согласие на обработку персональных данных' },
  // D-55: публичная оферта платной услуги «Виртуальная примерка» (страница оплаты /pay).
  { slug: 'oferta', label: 'Оферта «Виртуальная примерка»' },
]

export function isLegalSlug(value: string): value is LegalSlug {
  return LEGAL_DOC_LIST.some((d) => d.slug === value)
}

/** Human label for a slug — the pre-fetch page title. Null for unknown slugs. */
export function legalLabel(slug: string): string | null {
  return LEGAL_DOC_LIST.find((d) => d.slug === slug)?.label ?? null
}
