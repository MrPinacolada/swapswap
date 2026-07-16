import { ref } from 'vue'
import type { LegalSlug } from './legalDocs'

// Module-level singleton: one open slug shared across the home page, so the
// install/CTA consent lines open the single <LegalModal> mounted in HomePage.
// The footer now links to the standalone /legal/:slug pages instead (direct
// URLs required for Google Play); the modal stays for in-flow consent reading.
export type { LegalSlug }

const activeSlug = ref<LegalSlug | null>(null)

export function useLegalModal() {
  return {
    activeSlug,
    open: (slug: LegalSlug) => {
      activeSlug.value = slug
    },
    close: () => {
      activeSlug.value = null
    },
  }
}
