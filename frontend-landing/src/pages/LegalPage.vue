<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { fetchLegalDocument, type LegalDocument } from '../lib/api'
import { parseMarkdown, type MarkdownBlock } from '../lib/markdown'
import { legalLabel } from '../lib/legalDocs'
import LegalArticle from '../components/LegalArticle.vue'

// Standalone legal-document page (/legal/:slug) — the direct-URL twin of
// LegalModal for Google Play review, messengers, and email links. Same backend
// endpoint, same markdown pipeline, same LegalArticle typography.
const props = defineProps<{ slug: string }>()

const loading = ref(true)
const error = ref<string | null>(null)
const doc = ref<LegalDocument | null>(null)
const blocks = ref<MarkdownBlock[]>([])

let controller: AbortController | null = null

async function load(slug: string) {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = null
  doc.value = null
  blocks.value = []
  try {
    const data = await fetchLegalDocument(slug, controller.signal)
    doc.value = data
    blocks.value = parseMarkdown(data.body)
    document.title = `${data.title} — SWAPSWAP`
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    error.value = e instanceof Error ? e.message : 'Что-то пошло не так. Попробуйте позже.'
  } finally {
    loading.value = false
  }
}

// Immediate: fetch on first mount; re-fetch when the footer navigates between docs
// (the route reuses this component instance, only the param changes).
watch(() => props.slug, (slug) => load(slug), { immediate: true })

function retry() {
  load(props.slug)
}

onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="page">
    <div class="container page__inner">
      <RouterLink to="/" class="page__back">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
          <path
            d="M14 6l-6 6 6 6"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </svg>
        На главную
      </RouterLink>

      <header class="page__head">
        <h1 class="page__title">{{ doc?.title ?? legalLabel(slug) ?? 'Документ' }}</h1>
        <span v-if="doc?.version" class="page__version">Версия {{ doc.version }}</span>
      </header>

      <p v-if="loading" class="page__state" role="status">Загружаем документ…</p>

      <div v-else-if="error" class="page__state page__state--error" role="alert">
        <p>{{ error }}</p>
        <button type="button" class="btn btn--ghost page__retry" @click="retry">
          Попробовать снова
        </button>
      </div>

      <LegalArticle v-else :blocks="blocks" class="page__doc" />
    </div>
  </section>
</template>

<style scoped>
/* Quiet long-form page: fixed-header clearance on top, one reading column. */
.page {
  padding-top: calc(68px + clamp(1.6rem, 5vw, 3.2rem));
  padding-bottom: clamp(3.5rem, 8vw, 6rem);
}
.page__inner { max-width: 760px; }

.page__back {
  display: inline-flex;
  align-items: center;
  gap: 0.35em;
  min-height: 44px; /* comfortable touch target */
  font-weight: 500;
  font-size: var(--step--1);
  color: var(--primary-deep);
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.page__back:hover { text-decoration-color: var(--primary-deep); }
.page__back svg { flex: none; }

.page__head {
  margin-top: clamp(0.8rem, 2vw, 1.4rem);
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.7rem;
}
.page__title {
  /* Golos bold, not Unbounded: display face is reserved for wordmark/mega words. */
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-3);
  letter-spacing: -0.015em;
  line-height: 1.1;
  color: var(--ink);
}
.page__version {
  /* Same version-pill affordance as the modal and the install badge. */
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  background: var(--surface-sunk);
  padding: 0.22em 0.7em;
  border-radius: var(--r-pill);
}

.page__state {
  margin-top: clamp(1.4rem, 3vw, 2rem);
  color: var(--muted);
  font-size: var(--step-0);
}
.page__state--error {
  color: var(--ink);
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1rem;
}
.page__retry { min-height: 44px; }

.page__doc { margin-top: clamp(1.6rem, 4vw, 2.4rem); }
</style>
