<script setup lang="ts">
import { ref } from 'vue'
import { MARQUEE_WORDS } from '../data/marquee'
import SplashScreen from '../components/SplashScreen.vue'
import HeroSection from '../components/HeroSection.vue'
import MarqueeStrip from '../components/MarqueeStrip.vue'
import StepsSection from '../components/StepsSection.vue'
import PointsSection from '../components/PointsSection.vue'
// Примерка отдельной секцией больше не стоит: она слита с гардеробом (owner 2026-07-31) —
// это одна мысль, «твои вещи в телефоне, и любую можно примерить». Резали же исходный
// SafetySection потому, что он мешал ТРИ разные: примерку, гардероб и офлайн-забор.
import WardrobeSection from '../components/WardrobeSection.vue'
import PickupSection from '../components/PickupSection.vue'
import InstallSection from '../components/InstallSection.vue'
import FaqSection from '../components/FaqSection.vue'
import CtaSection from '../components/CtaSection.vue'
import LegalModal from '../components/LegalModal.vue'
import { useLegalModal } from '../lib/useLegalModal'
import { useReveal } from '../lib/useReveal'

const { activeSlug } = useLegalModal()

// Owner 2026-07-19: тот же набор, что в hero-ленте (раньше тут жили районы — разъехалось).
const marquee = MARQUEE_WORDS

const showSplash = ref(!splashPlayed)

useReveal()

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
// С 2026-09-26 это прежняя главная, переехавшая на /darom целиком (owner: «в том виде, в котором
// он сейчас есть»). Сплэш играет при прямом заходе на /darom; при переходе с новой главной чанк
// страницы грузится ДО смены адреса, pathname ещё '/', и повтора нет.
let splashPlayed = window.location.pathname !== '/darom'
</script>

<template>
  <SplashScreen v-if="showSplash" @done="onSplashDone" />
  <HeroSection />
  <StepsSection />
  <PointsSection />
  <!-- Выездной сбор идёт сразу за блоком баллов (owner 2026-07-31), а не после установки, как
       ставили гейты. Гейты боялись, что услуга уведёт человека с бесплатной установки APK на
       дорогой выезд; здесь эта защита снята сознательно. Взамен работает соседство по смыслу:
       блок баллов только что объяснил правило («баллы приходят, когда отдаёшь»), и сразу за ним
       стоит исключение из него — «за эти вещи баллов не будет, их выкладывает аккаунт SWAP».
       Исключение читается вплотную к правилу, а не через две секции после него. -->
  <PickupSection />
  <WardrobeSection />
  <InstallSection />
  <FaqSection />
  <CtaSection />
  <MarqueeStrip :items="marquee" reverse />


  <LegalModal v-model:slug="activeSlug" />
</template>

<!-- Фикс-док «Скачать» у нижнего края убран (owner 2026-08-27): вместе с хиро-кнопкой на
     первом экране он давал две одинаковые CTA одновременно. Глубже по странице скачивание
     держат InstallSection (#download) и CtaSection. -->
