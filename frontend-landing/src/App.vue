<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import SplashScreen from './components/SplashScreen.vue'
import SiteHeader from './components/SiteHeader.vue'
import HeroSection from './components/HeroSection.vue'
import MarqueeStrip from './components/MarqueeStrip.vue'
import StepsSection from './components/StepsSection.vue'
import PointsSection from './components/PointsSection.vue'
import SafetySection from './components/SafetySection.vue'
import InstallSection from './components/InstallSection.vue'
import FaqSection from './components/FaqSection.vue'
import CtaSection from './components/CtaSection.vue'
import SiteFooter from './components/SiteFooter.vue'
import LegalModal from './components/LegalModal.vue'
import { useLegalModal } from './lib/useLegalModal'

const { activeSlug } = useLegalModal()

const marquee = [
  'Хамовники', 'Петроградка', 'Вахитовский', 'Одежда даром', 'Войковская',
  'Обувь', 'Адмиралтейский', 'Сумки', 'Приморский', 'Вторая жизнь вещей',
  'Ново-Савиновский', 'Только свойское', 'Тверской',
]

const showSplash = ref(true)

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
</script>

<template>
  <SplashScreen v-if="showSplash" @done="showSplash = false" />
  <a href="#top" class="skip-link">К содержимому</a>
  <SiteHeader />
  <main>
    <HeroSection />
    <StepsSection />
    <PointsSection />
    <SafetySection />
    <InstallSection />
    <FaqSection />
    <CtaSection />
    <MarqueeStrip :items="marquee" reverse />
  </main>
  <SiteFooter />

  <div class="dock">
    <a href="#download" class="btn btn--primary btn--block">Забрать APK · бесплатно</a>
  </div>

  <LegalModal v-model:slug="activeSlug" />
</template>

<style scoped>
.skip-link {
  position: absolute;
  left: -9999px;
  top: 0;
  background: var(--primary-deep);
  color: #fff;
  padding: 0.6rem 1rem;
  border-radius: 0 0 var(--r-sm) 0;
  z-index: var(--z-toast);
}
.skip-link:focus { left: 0; }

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
