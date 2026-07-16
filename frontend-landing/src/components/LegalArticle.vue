<script setup lang="ts">
import type { MarkdownBlock } from '../lib/markdown'

// Shared long-form renderer for backend legal documents: one reading measure and
// one heading hierarchy for both surfaces (LegalModal in-flow, /legal/:slug page).
// Blocks come from lib/markdown.ts — pure text interpolation, no raw HTML (XSS-safe).
defineProps<{ blocks: MarkdownBlock[] }>()
</script>

<template>
  <article class="doc">
    <template v-for="(block, i) in blocks" :key="i">
      <h3 v-if="block.kind === 'heading' && block.level === 2" class="doc__h2">
        <template v-for="(s, j) in block.spans" :key="j">
          <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
        </template>
      </h3>
      <h4 v-else-if="block.kind === 'heading' && block.level === 3" class="doc__h3">
        <template v-for="(s, j) in block.spans" :key="j">
          <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
        </template>
      </h4>
      <h5 v-else-if="block.kind === 'heading'" class="doc__h4">
        <template v-for="(s, j) in block.spans" :key="j">
          <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
        </template>
      </h5>
      <ul v-else-if="block.kind === 'list'" class="doc__list">
        <li v-for="(item, k) in block.items" :key="k">
          <template v-for="(s, j) in item" :key="j">
            <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
          </template>
        </li>
      </ul>
      <p v-else class="doc__p">
        <template v-for="(s, j) in block.spans" :key="j">
          <strong v-if="s.bold">{{ s.text }}</strong><template v-else>{{ s.text }}</template>
        </template>
      </p>
    </template>
  </article>
</template>

<style scoped>
/* Long-form reading column: capped measure, clear hierarchy (moved from LegalModal). */
.doc { max-width: 68ch; color: var(--ink); }
.doc > * + * { margin-top: 0.9rem; }
.doc__h2 {
  font-family: var(--font-body);
  font-weight: 700;
  font-size: var(--step-1);
  line-height: 1.2;
  color: var(--ink);
  margin-top: 1.8rem;
}
.doc__h3 { font-weight: 700; font-size: var(--step-0); color: var(--ink); margin-top: 1.4rem; }
.doc__h4 { font-weight: 600; font-size: var(--step-0); color: var(--muted); margin-top: 1.2rem; }
.doc > .doc__h2:first-child,
.doc > .doc__h3:first-child,
.doc > .doc__h4:first-child { margin-top: 0; }
.doc__p { font-size: var(--step-0); line-height: 1.65; color: var(--ink); }
.doc__p strong, .doc__list strong, .doc__h2 strong { font-weight: 700; }
.doc__list { margin-top: 0.7rem; padding-left: 1.3rem; display: grid; gap: 0.5rem; }
.doc__list li { font-size: var(--step-0); line-height: 1.6; }
.doc__list li::marker { color: var(--primary-soft); }
</style>
