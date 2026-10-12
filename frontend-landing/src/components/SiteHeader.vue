<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import BrandMark from './BrandMark.vue'
import SocialLinks from './SocialLinks.vue'
import { DAROM_PATH, NEW_HOME_RELEASE } from '../lib/homeRelease'

const route = useRoute()

// Посадочная под платный трафик (/zaberem) держит ровно одно целевое действие — заявку на
// выезд. Шапочные «Скачать» и якоря на секции главной здесь конкурируют с ним за клик,
// который мы оплатили, и уводят человека с оплаченного действия на другое. Логотип остаётся:
// куда он попал и кто мы — вопрос доверия, а не навигации.
// /mood (анкета «Твой мудборд») туда же: длинная форма, и «Скачать» в шапке уводил бы из неё.
const focused = computed(() => route.path === '/zaberem' || route.path === '/mood')

// Два лендинга (src/lib/homeRelease.ts). Эта шапка стоит на прежнем «Отдай, что не носишь» и на
// подстраницах; у нового своя. На прежнем якоря ведут на него самого. С подстраниц — на главную:
// до выхода Shop это тот же прежний лендинг, после — новый со своими разделами.
const daromLinks = computed(() => !NEW_HOME_RELEASE || route.path === DAROM_PATH)
const base = computed(() => (daromLinks.value ? DAROM_PATH : '/'))
const links = computed(() =>
  daromLinks.value
    ? [
        { hash: '#how', label: 'Как это работает' },
        { hash: '#points', label: 'Баллы' },
        { hash: '#faq', label: 'Вопросы' },
      ]
    : [
        { hash: '#feeds', label: 'Ленты' },
        { hash: '#how', label: 'Как' },
        { hash: '#why', label: 'Зачем' },
        { hash: '#faq', label: 'Вопросы' },
      ],
)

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
      <nav v-if="!focused" class="hdr__nav" aria-label="Основная навигация">
        <RouterLink v-for="l in links" :key="l.hash" :to="{ path: base, hash: l.hash }">{{ l.label }}</RouterLink>
      </nav>
      <!-- Дубль соцсетей вверху (owner 2026-08-27): в футере их не находили. На мобиле шапка
           и так пустая (нав и CTA скрыты) — чипы дают соцсетям видимость с первого экрана. -->
      <SocialLinks v-if="!focused" variant="icons" class="hdr__soc" />
      <RouterLink
        v-if="!focused"
        :to="{ path: base, hash: '#download' }"
        class="btn btn--primary hdr__cta"
      >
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
  /* На мобиле «Скачать» в шапке прячем: хиро-кнопка видна с первого экрана, и вторая CTA
     рядом дала бы тот же дубль, за который owner 2026-08-27 снёс нижний фикс-док. */
  .hdr__cta { display: none; }
}
</style>
