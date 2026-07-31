<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { fetchLegalDocument, type LegalDocument } from '../lib/api'
import { isTopModal, popModal, pushModal } from '../lib/modalStack'
import { parseMarkdown, type MarkdownBlock } from '../lib/markdown'
import LegalArticle from './LegalArticle.vue'

// `slug` drives everything: a non-null slug means "open and show this doc".
// Parent owns the open/closed state; the modal asks to close via `update:slug`.
const props = defineProps<{ slug: string | null }>()
const emit = defineEmits<{ 'update:slug': [value: string | null] }>()

const loading = ref(false)
const error = ref<string | null>(null)
const doc = ref<LegalDocument | null>(null)
const blocks = ref<MarkdownBlock[]>([])

const panel = ref<HTMLElement | null>(null)
const titleId = 'legal-modal-title'

let controller: AbortController | null = null
let lastFocused: HTMLElement | null = null

const isOpen = computed(() => props.slug !== null)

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
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') return
    error.value = e instanceof Error ? e.message : 'Что-то пошло не так. Попробуйте позже.'
  } finally {
    loading.value = false
  }
}

function close() {
  emit('update:slug', null)
}

function retry() {
  if (props.slug) load(props.slug)
}

const MODAL_ID = 'legal'

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    // Закрывается только ВЕРХНЯЯ модалка: иначе один Esc схлопывал и читалку, и открытую под
    // ней форму заявки вместе со всем, что человек успел набрать (гейты 2026-07-31).
    if (!isTopModal(MODAL_ID)) return
    e.stopPropagation()
    close()
    return
  }
  if (e.key !== 'Tab' || !panel.value) return
  // Simple, reliable focus trap: keep Tab cycling within the panel.
  const focusables = panel.value.querySelectorAll<HTMLElement>(
    'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )
  if (focusables.length === 0) {
    e.preventDefault()
    panel.value.focus()
    return
  }
  const first = focusables[0]
  const last = focusables[focusables.length - 1]
  const active = document.activeElement as HTMLElement | null
  if (e.shiftKey && (active === first || active === panel.value)) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && active === last) {
    e.preventDefault()
    first.focus()
  }
}

watch(
  () => props.slug,
  (slug, prev) => {
    if (slug) {
      if (slug !== prev) {
        lastFocused = document.activeElement as HTMLElement | null
        pushModal(MODAL_ID)
        window.addEventListener('keydown', onKeydown, true)
        load(slug)
        nextTick(() => panel.value?.focus())
      }
    } else if (prev) {
      window.removeEventListener('keydown', onKeydown, true)
      popModal(MODAL_ID)
      controller?.abort()
      // Restore focus to whatever opened the modal (the footer link / consent link).
      lastFocused?.focus()
      lastFocused = null
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown, true)
  popModal(MODAL_ID)
  controller?.abort()
})
</script>

<template>
  <!-- Teleport: читалку открывают в том числе ИЗ формы заявки, которая сама телепортирована
       в конец body. Без этого она рисуется внутри #app, то есть под формой. -->
  <Teleport to="body">
    <Transition name="legal">
    <div
      v-if="isOpen"
      class="lm__backdrop"
      @click.self="close"
    >
      <div
        ref="panel"
        class="lm"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="titleId"
        tabindex="-1"
      >
        <header class="lm__head">
          <div class="lm__heading">
            <h2 :id="titleId" class="lm__title">
              {{ doc?.title ?? 'Документ' }}
            </h2>
            <span v-if="doc?.version" class="lm__version">Версия {{ doc.version }}</span>
          </div>
          <button type="button" class="lm__close" aria-label="Закрыть" @click="close">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false">
              <path
                d="M6 6l12 12M18 6L6 18"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                stroke-linecap="round"
              />
            </svg>
          </button>
        </header>

        <div class="lm__body">
          <p v-if="loading" class="lm__state" role="status">Загружаем документ…</p>

          <div v-else-if="error" class="lm__state lm__state--error" role="alert">
            <p>{{ error }}</p>
            <button type="button" class="btn btn--ghost lm__retry" @click="retry">
              Попробовать снова
            </button>
          </div>

          <LegalArticle v-else :blocks="blocks" />
        </div>
      </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.lm__backdrop {
  position: fixed;
  inset: 0;
  /* Выше формы заявки: читалка всегда открывается ПОВЕРХ того, из чего её позвали. */
  z-index: var(--z-modal-top);
  display: grid;
  place-items: end center;
  padding: clamp(0px, 4vh, 48px) var(--gutter) 0;
  background: color-mix(in srgb, var(--ink) 46%, transparent);
  backdrop-filter: blur(4px);
}
@media (min-width: 641px) {
  .lm__backdrop { place-items: center; padding-block: 5vh; }
}

.lm {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 680px;
  max-height: min(92vh, 920px);
  background: var(--surface);
  border-radius: var(--r-lg) var(--r-lg) 0 0;
  box-shadow: var(--shadow-float);
  overflow: hidden;
}
@media (min-width: 641px) {
  .lm { border-radius: var(--r-lg); }
}
.lm:focus { outline: none; }
.lm:focus-visible { outline: none; }

.lm__head {
  display: flex;
  align-items: flex-start;
  gap: 1rem;
  padding: clamp(1.1rem, 3vw, 1.5rem) clamp(1.1rem, 3vw, 1.8rem);
  border-bottom: 1px solid var(--line);
}
.lm__heading { display: flex; flex-direction: column; gap: 0.3rem; min-width: 0; }
.lm__title {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-2);
  line-height: 1.15;
  letter-spacing: -0.015em;
  color: var(--ink);
}
.lm__version {
  align-self: flex-start;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  background: var(--surface-sunk);
  padding: 0.22em 0.7em;
  border-radius: var(--r-pill);
}

.lm__close {
  flex: none;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  margin: -0.3rem -0.4rem -0.3rem 0;
  border: 0;
  border-radius: var(--r-pill);
  background: var(--surface-sunk);
  color: var(--ink);
  transition: background var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
}
.lm__close:hover { background: color-mix(in srgb, var(--primary-deep) 14%, var(--surface-sunk)); transform: rotate(90deg); }

.lm__body {
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  padding: clamp(1.2rem, 3vw, 1.8rem) clamp(1.1rem, 3vw, 1.8rem) clamp(1.6rem, 4vw, 2.2rem);
}

.lm__state {
  color: var(--muted);
  font-size: var(--step-0);
  padding-block: 1.5rem;
}
.lm__state--error { color: var(--ink); display: flex; flex-direction: column; align-items: flex-start; gap: 1rem; }
.lm__retry { min-height: 44px; }
/* Document typography lives in LegalArticle.vue — shared with the /legal/:slug pages. */

/* Motion: panel slides up on mobile, scales in on desktop; backdrop crossfades. */
.legal-enter-active,
.legal-leave-active { transition: opacity var(--dur-2) var(--ease-out); }
.legal-enter-active .lm,
.legal-leave-active .lm { transition: transform var(--dur-2) var(--ease-out), opacity var(--dur-2) var(--ease-out); }
.legal-enter-from,
.legal-leave-to { opacity: 0; }
.legal-enter-from .lm,
.legal-leave-to .lm { opacity: 0; transform: translateY(16px); }

@media (prefers-reduced-motion: reduce) {
  .legal-enter-active,
  .legal-leave-active,
  .legal-enter-active .lm,
  .legal-leave-active .lm { transition: opacity var(--dur-1) linear; }
  .legal-enter-from .lm,
  .legal-leave-to .lm { transform: none; }
  .lm__close:hover { transform: none; }
}
</style>
