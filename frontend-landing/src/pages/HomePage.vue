<script setup lang="ts">
import { ref } from 'vue'
import SplashScreen from '../components/SplashScreen.vue'
import HomeHero from '../components/home/HomeHero.vue'
import HomeTapes from '../components/home/HomeTapes.vue'
import HomeManifesto from '../components/home/HomeManifesto.vue'
import HomeHow from '../components/home/HomeHow.vue'
import HomeFeeds from '../components/home/HomeFeeds.vue'
import HomeCities from '../components/home/HomeCities.vue'
import HomeFaq from '../components/home/HomeFaq.vue'
import HomeCta from '../components/home/HomeCta.vue'
import LegalModal from '../components/LegalModal.vue'
import { useLegalModal } from '../lib/useLegalModal'

/**
 * Главная с 2026-09-26 — концепт владельца из Claude Design (Golden Circle: зачем → как → что).
 * Прежняя главная целиком переехала на /darom (DaromPage), на неё ведёт подвал.
 *
 * Сплэш остался прежний: первый заход на сайт открывается тем же бренд-моментом, а заодно
 * даёт картинке героя (её прелоад стартует из index.html параллельно с бандлом) доехать до того,
 * как створки разойдутся. Гэг героя стартует после сплэша, чтобы не уйти под ним в пустоту.
 */
const { activeSlug } = useLegalModal()

const showSplash = ref(!splashPlayed)

function onSplashDone() {
  splashPlayed = true
  showSplash.value = false
}
</script>

<script lang="ts">
// Module scope: сплэш — бренд-момент первой загрузки, а не переход между страницами. Не играет,
// если человек вошёл на подстраницу и вернулся на главную (см. DaromPage — там то же правило).
let splashPlayed = window.location.pathname !== '/'
</script>

<template>
  <SplashScreen v-if="showSplash" @done="onSplashDone" />
  <HomeHero :ready="!showSplash" />
  <HomeTapes />
  <!-- Owner 2026-09-26: «Три ленты» сразу под первым экраном (что это), манифест — после «Как». -->
  <HomeFeeds />
  <HomeHow />
  <HomeManifesto />
  <HomeCities />
  <HomeFaq />
  <HomeCta />

  <LegalModal v-model:slug="activeSlug" />
</template>
