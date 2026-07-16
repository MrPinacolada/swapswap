<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import SplashScreen from '../components/SplashScreen.vue'
import HeroSection from '../components/HeroSection.vue'
import MarqueeStrip from '../components/MarqueeStrip.vue'
import StepsSection from '../components/StepsSection.vue'
import PointsSection from '../components/PointsSection.vue'
import SafetySection from '../components/SafetySection.vue'
import InstallSection from '../components/InstallSection.vue'
import FaqSection from '../components/FaqSection.vue'
import CtaSection from '../components/CtaSection.vue'
import LegalModal from '../components/LegalModal.vue'
import { useLegalModal } from '../lib/useLegalModal'

const { activeSlug } = useLegalModal()

const marquee = [
  'Хамовники', 'Петроградка', 'Вахитовский', 'Одежда даром', 'Войковская',
  'Обувь', 'Адмиралтейский', 'Сумки', 'Приморский', 'Вторая жизнь вещей',
  'Ново-Савиновский', 'Только свойское', 'Тверской',
]

const showSplash = ref(!splashPlayed)

let io: IntersectionObserver | null = null

onMounted(() => {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const els = Array.from(document.querySelectorAll<HTMLElement>('.reveal'))
  if (reduce || !('IntersectionObserver' in window)) {
    els.forEach((el) => el.classList.add('is-in'))
    return
  }
  io = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (e.isIntersecting) {
          ;(e.target as HTMLElement).style.transitionDelay =
            `${Math.min(Number((e.target as HTMLElement).dataset.i ?? 0) * 60, 240)}ms`
          e.target.classList.add('is-in')
          io?.unobserve(e.target)
        }
      }
    },
    { rootMargin: '0px 0px -10% 0px', threshold: 0.08 },
  )
  els.forEach((el) => {
    const sibs = Array.from(el.parentElement?.querySelectorAll(':scope > .reveal') ?? [])
    el.dataset.i = String(sibs.indexOf(el))
    io!.observe(el)
  })
})

onBeforeUnmount(() => io?.disconnect())

function onSplashDone() {
  splashPlayed = true
  showSplash.value = false
}
</script>

<script lang="ts">
// Module scope: the splash is a first-load brand moment, not a route transition.
// It must not replay when the user returns home from /legal/* or /delete-account,
// and it must not delay someone who entered on a subpage (e.g. a Play reviewer
// opening /delete-account directly, then tapping «На главную»).
let splashPlayed = window.location.pathname !== '/'
</script>

<template>
  <SplashScreen v-if="showSplash" @done="onSplashDone" />
  <HeroSection />
  <StepsSection />
  <PointsSection />
  <SafetySection />
  <InstallSection />
  <FaqSection />
  <CtaSection />
  <MarqueeStrip :items="marquee" reverse />

  <div class="dock">
    <a href="#download" class="btn btn--primary btn--block">Забрать APK · бесплатно</a>
  </div>

  <LegalModal v-model:slug="activeSlug" />
</template>

<style scoped>
.dock {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: var(--z-sticky);
  padding: 0.7rem var(--gutter) calc(0.7rem + env(safe-area-inset-bottom));
  background: color-mix(in srgb, var(--bg) 90%, transparent);
  backdrop-filter: blur(10px);
  border-top: 1px solid var(--line);
}
.dock .btn { min-height: 52px; }
@media (min-width: 521px) {
  .dock { display: none; }
}
</style>
