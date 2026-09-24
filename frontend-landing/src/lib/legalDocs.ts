// Single registry of the backend-served legal documents (D-14). The footer links,
// the /legal/:slug pages, and the in-flow consent modal all agree on this list.
// Slugs mirror backend/app/services/legal_service.py — backend is the contract.
export type LegalSlug =
  | 'privacy'
  | 'tos'
  | 'community-rules'
  | 'pd-consent'
  | 'oferta'
  | 'recsys'

export const LEGAL_DOC_LIST: ReadonlyArray<{
  slug: LegalSlug
  label: string
  /** Показывать в общем списке (футер). Оферта — нет: owner 2026-07-30, она должна стоять
   * там, где происходит покупка (/pay, /pricing), а не среди документов «обо всём». */
  inFooter: boolean
}> = [
  { slug: 'privacy', label: 'Политика конфиденциальности', inFooter: true },
  { slug: 'tos', label: 'Пользовательское соглашение', inFooter: true },
  { slug: 'community-rules', label: 'Правила сообщества', inFooter: true },
  { slug: 'pd-consent', label: 'Согласие на обработку персональных данных', inFooter: true },
  // D-0.49 (юрист §5 п.5 в 21-feed-personalisation): ст. 10.2-2 149-ФЗ требует публично
  // доступных правил применения рекомендательных технологий — ссылка стоит рядом с политикой.
  { slug: 'recsys', label: 'Правила рекомендаций', inFooter: true },
  // D-55: публичная оферта платной услуги — ссылки на неё стоят в кассе, не в футере.
  { slug: 'oferta', label: 'Оферта «Виртуальная примерка»', inFooter: false },
]

/** Документы для футера — без оферты (она у кассы). */
export const FOOTER_DOC_LIST = LEGAL_DOC_LIST.filter((d) => d.inFooter)

export function isLegalSlug(value: string): value is LegalSlug {
  return LEGAL_DOC_LIST.some((d) => d.slug === value)
}

/** Human label for a slug — the pre-fetch page title. Null for unknown slugs. */
export function legalLabel(slug: string): string | null {
  return LEGAL_DOC_LIST.find((d) => d.slug === slug)?.label ?? null
}
