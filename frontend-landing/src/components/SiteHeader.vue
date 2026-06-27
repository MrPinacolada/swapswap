<script setup lang="ts">
import BrandMark from './BrandMark.vue'
</script>

<template>
  <header class="hdr">
    <div class="container hdr__row">
      <a href="#top" class="hdr__brand" aria-label="SWAP, на главную">
        <BrandMark />
      </a>
      <nav class="hdr__nav" aria-label="Основная навигация">
        <a href="#how">Как это работает</a>
        <a href="#points">Баллы</a>
        <a href="#faq">Вопросы</a>
      </nav>
      <a href="#download" class="btn btn--primary hdr__cta">Скачать</a>
    </div>
  </header>
</template>

<style scoped>
.hdr {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: var(--z-header);
  background: color-mix(in srgb, var(--bg) 86%, transparent);
  backdrop-filter: saturate(1.1) blur(8px);
  border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
}
.hdr__row {
  display: flex;
  align-items: center;
  gap: 1.5rem;
  min-height: 68px;
  /* Align header content with the hero band (HeroSection --bandX = 1320),
     not the default 1120 .container — otherwise the logo/CTA sit ~100px
     inset from the big SWAP wordmark above the fold. */
  max-width: 1320px;
}
.hdr__brand { display: inline-flex; margin-right: auto; }
.hdr__nav { display: none; gap: 1.6rem; }
.hdr__nav a { color: var(--ink); text-decoration: none; font-weight: 500; font-size: var(--step--1); }
.hdr__nav a:hover { color: var(--primary-deep); }
.hdr__cta { min-height: 44px; padding-inline: 1.2rem; }
@media (min-width: 760px) {
  .hdr__nav { display: inline-flex; margin-right: 0.5rem; }
}
@media (max-width: 520px) {
  .hdr__cta { display: none; } /* sticky bottom bar covers mobile */
}
</style>
