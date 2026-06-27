<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { fetchLegalDocument, type LegalDocument } from '../lib/api'
import { parseMarkdown, type MarkdownBlock } from '../lib/markdown'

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

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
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
        document.body.style.overflow = 'hidden'
        window.addEventListener('keydown', onKeydown, true)
        load(slug)
        nextTick(() => panel.value?.focus())
      }
    } else if (prev) {
      window.removeEventListener('keydown', onKeydown, true)
      document.body.style.overflow = ''
      controller?.abort()
      // Restore focus to whatever opened the modal (the footer link / consent link).
      lastFocused?.focus()
      lastFocused = null
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown, true)
  document.body.style.overflow = ''
  controller?.abort()
})
</script>

<template>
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

          <article v-else class="lm__doc">
            <template v-for="(block, i) in blocks" :key="i">
              <h3 v-if="block.kind === 'heading' && block.level === 2" class="lm__h2">
                <template v-for="(s, j) in block.spans" :key="j">
                  <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
                </template>
              </h3>
              <h4 v-else-if="block.kind === 'heading' && block.level === 3" class="lm__h3">
                <template v-for="(s, j) in block.spans" :key="j">
                  <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
                </template>
              </h4>
              <h5 v-else-if="block.kind === 'heading'" class="lm__h4">
                <template v-for="(s, j) in block.spans" :key="j">
                  <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
                </template>
              </h5>
              <ul v-else-if="block.kind === 'list'" class="lm__list">
                <li v-for="(item, k) in block.items" :key="k">
                  <template v-for="(s, j) in item" :key="j">
                    <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
                  </template>
                </li>
              </ul>
              <p v-else class="lm__p">
                <template v-for="(s, j) in block.spans" :key="j">
                  <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
                </template>
              </p>
            </template>
          </article>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.lm__backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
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

/* Long-form reading column: capped measure, clear hierarchy. */
.lm__doc { max-width: 68ch; color: var(--ink); }
.lm__doc > * + * { margin-top: 0.9rem; }
.lm__h2 {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-1);
  line-height: 1.2;
  color: var(--ink);
  margin-top: 1.8rem;
}
.lm__h3 { font-weight: 700; font-size: var(--step-0); color: var(--ink); margin-top: 1.4rem; }
.lm__h4 { font-weight: 600; font-size: var(--step-0); color: var(--muted); margin-top: 1.2rem; }
.lm__doc > .lm__h2:first-child,
.lm__doc > .lm__h3:first-child,
.lm__doc > .lm__h4:first-child { margin-top: 0; }
.lm__p { font-size: var(--step-0); line-height: 1.65; color: var(--ink); }
.lm__p strong, .lm__list strong, .lm__h2 strong { font-weight: 700; }
.lm__list { margin-top: 0.7rem; padding-left: 1.3rem; display: grid; gap: 0.5rem; }
.lm__list li { font-size: var(--step-0); line-height: 1.6; }
.lm__list li::marker { color: var(--primary-soft); }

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
