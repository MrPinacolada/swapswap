<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { detectPlatform } from '../lib/device'
import { APP_STORE_URL, APP_STORE_READY } from '../lib/stores'
import { reachDownloadGoal } from '../lib/analytics'
import { sendAcquisition } from '../lib/acquisition'

/**
 * /get — посадочная QR-кода «с компа на телефон»: человек видит сайт на десктопе, сканирует
 * QR, попадает сюда УЖЕ С ТЕЛЕФОНА — и здесь по userAgent решается, куда его вести:
 *   iOS     → App Store (авто-редирект + ручная кнопка на случай, если браузер съел переход);
 *   Android → #download на главной. ⚠️ #download — это CtaSection (финальный экран с кнопками
 *             APK/App Store), НЕ секция установки (у той id="install"): ux-гейт 2026-08-12
 *             специально фиксирует, потому что интуиция ведёт в обратную сторону;
 *   десктоп → человек открыл /get не с телефона; объясняем и ведём к способам установки.
 */
const router = useRouter()
const state = ref<'detecting' | 'ios' | 'desktop'>('detecting')

onMounted(() => {
  const p = detectPlatform()
  // Приземление QR — это и есть «клик» офлайн-канала: шлём с UTM из URL (captureUtm в main.ts
  // уже положил их в sessionStorage) до любых редиректов. keepalive переживает уход в стор.
  sendAcquisition(`get_${p}`)
  if (p === 'ios' && APP_STORE_READY) {
    state.value = 'ios'
    // Авто-редирект и есть «пошёл ставить» — считаем как клик по бейджу App Store, иначе
    // весь iOS-поток со скана уходит в стор аналитически невидимым (страница живёт <1с).
    // Задержка даёт хиту Метрики улететь до выгрузки страницы.
    reachDownloadGoal('download_app_store')
    window.setTimeout(() => window.location.replace(APP_STORE_URL), 400)
    return
  }
  if (p !== 'desktop') {
    // Android — и iOS без прописанного стора (там честный «Скоро в App Store»). Остаёмся
    // в SPA: цели скачивания срабатывают на самих кнопках, приземление голом не считаем.
    void router.replace({ path: '/', hash: '#download' })
    return
  }
  state.value = 'desktop'
})
</script>

<template>
  <main class="get">
    <template v-if="state === 'ios'">
      <h1 class="get__title">Открываем App&nbsp;Store…</h1>
      <a class="btn btn--primary" :href="APP_STORE_URL" rel="noopener">Открыть App Store</a>
    </template>
    <template v-else-if="state === 'desktop'">
      <h1 class="get__title">Эта ссылка — для телефона</h1>
      <p class="get__hint">
        Отсканируй QR камерой телефона — он сам поймёт, Android у тебя или iPhone.
        Или выбери способ установки вручную.
      </p>
      <router-link class="btn btn--primary" to="/#download">Способы установки</router-link>
    </template>
  </main>
</template>

<style scoped>
.get {
  min-height: 70svh;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 1.2rem;
  padding: var(--section-y) var(--gutter);
  text-align: center;
}
.get__title { font-size: var(--step-2); }
.get__hint { font-size: var(--step--1); color: var(--muted); max-width: 36ch; }
</style>
