<script setup lang="ts">
import { useLegalModal, type LegalSlug } from '../lib/useLegalModal'

const { open } = useLegalModal()

const legalDocs: { slug: LegalSlug; label: string }[] = [
  { slug: 'privacy', label: 'Политика конфиденциальности' },
  { slug: 'tos', label: 'Пользовательское соглашение' },
  { slug: 'community-rules', label: 'Правила сообщества' },
  { slug: 'pd-consent', label: 'Согласие на обработку персональных данных' },
]
</script>

<template>
  <footer class="ft">
    <div class="container ft__top">
      <nav class="ft__nav" aria-label="Правовые документы">
        <button
          v-for="d in legalDocs"
          :key="d.slug"
          type="button"
          class="ft__link"
          @click="open(d.slug)"
        >
          {{ d.label }}
        </button>
      </nav>
      <p class="ft__geo">Москва · Питер · Казань · дальше едем</p>
    </div>
    <div class="ft__markwrap" aria-hidden="true">
      <span class="ft__mark">swapswap</span>
    </div>
    <div class="container ft__legal">
      <span>© 2026 SWAP · 18+</span>
      <span>Данные хранятся в России, 152-ФЗ</span>
    </div>
  </footer>
</template>

<style scoped>
.ft { background: var(--surface-sunk); border-top: 1px solid var(--line); padding-top: clamp(2.4rem, 5vw, 3.4rem); overflow: clip; }
.ft__top { display: flex; flex-wrap: wrap; gap: 1.2rem 2rem; justify-content: space-between; align-items: baseline; }
.ft__nav { display: flex; flex-wrap: wrap; gap: 0.5rem 1.6rem; }
.ft__link {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  color: var(--ink);
  font: inherit;
  font-weight: 500;
  font-size: var(--step--1);
  text-align: left;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--ink) 22%, transparent);
  text-underline-offset: 3px;
  transition: color var(--dur-1) var(--ease-out), text-decoration-color var(--dur-1) var(--ease-out);
}
.ft__link:hover { color: var(--primary-deep); text-decoration-color: var(--primary-deep); }
.ft__geo { color: var(--muted); font-size: var(--step--1); }
.ft__markwrap { margin-top: clamp(1rem, 3vw, 2rem); line-height: 0.74; }
.ft__mark {
  display: block;
  font-family: var(--font-display);
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: -0.04em;
  font-size: clamp(3.4rem, 1rem + 16vw, 13rem);
  color: var(--ink);
  white-space: nowrap;
  padding-inline: var(--gutter);
}
.ft__legal {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1.6rem;
  justify-content: space-between;
  padding-block: clamp(1rem, 2vw, 1.4rem);
  color: var(--muted);
  font-size: var(--step--1);
  border-top: 1px solid var(--line);
}
</style>
