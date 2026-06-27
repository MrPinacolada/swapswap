import { ref } from 'vue'

// Module-level singleton: one open slug shared across the whole landing, so any
// footer link or the install-consent line opens the single <LegalModal> mounted
// in App.vue. No store library, no router.
export type LegalSlug = 'privacy' | 'tos' | 'community-rules' | 'pd-consent'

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
