<script setup lang="ts">
import { useRoute } from 'vue-router'
import BrandMark from './BrandMark.vue'
import SocialLinks from './SocialLinks.vue'

const route = useRoute()

// Шапка подстраниц; у главной своя. Якоря ведут в карточки ленты на главной (28.10).
const links = [
  { to: { path: '/', hash: '#c2' }, label: 'Магазины' },
  { to: { path: '/', hash: '#c3' }, label: 'Примерка' },
  { to: { path: '/', hash: '#c5' }, label: 'ИИ-стилист' },
  { to: { path: '/pricing' }, label: 'Цены' },
]

// Section anchors live on the home page only; router-links with a hash work from
// any route (scrollBehavior handles the offset + smooth scroll on arrival).
function onBrandClick(e: MouseEvent) {
  if (route.path !== '/') return // normal navigation home
  // Already home: same-route navigation is a no-op, so glide to top ourselves.
  e.preventDefault()
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' })
}
</script>

<template>
  <header class="hdr">
    <div class="container hdr__row">
      <RouterLink to="/" class="hdr__brand" aria-label="SWAPSWAP, на главную" @click="onBrandClick">
        <BrandMark />
      </RouterLink>
      <nav class="hdr__nav" aria-label="Основная навигация">
        <RouterLink v-for="l in links" :key="l.label" :to="l.to">{{ l.label }}</RouterLink>
      </nav>
      <!-- Дубль соцсетей вверху (owner 2026-08-27): в футере их не находили. На мобиле шапка
           и так пустая (нав и CTA скрыты) — чипы дают соцсетям видимость с первого экрана. -->
      <SocialLinks variant="icons" class="hdr__soc" />
      <!-- Одна установка на весь сайт: /get сам смотрит на устройство (owner 28.10). -->
      <RouterLink :to="{ path: '/get', query: { from: 'home' } }" class="btn btn--primary hdr__cta">
        Скачать
      </RouterLink>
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
  /* На узком экране «Скачать» в шапке не помещается рядом с вордмарком и соцсетями; на
     подстраницах (документы, цены, оплата) установка не главное действие. */
  .hdr__cta { display: none; }
}
</style>
