<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { detectPlatform } from '../lib/device'
import { APP_STORE_URL, APP_STORE_READY, GOOGLE_PLAY_READY, playUrl } from '../lib/stores'
import { reachDownloadGoal } from '../lib/analytics'
import { sendAcquisition } from '../lib/acquisition'

/**
 * /get — посадочная QR-кода «с компа на телефон»: человек видит сайт на десктопе, сканирует
 * QR, попадает сюда УЖЕ С ТЕЛЕФОНА — и здесь по userAgent решается, куда его вести:
 *   iOS     → App Store (авто-редирект + ручная кнопка на случай, если браузер съел переход);
 *   Android → Google Play, тем же приёмом (с 2026-08-31, когда стор доехал до прода);
 *   телефон без живого стора своей ОС → #download на главной. ⚠️ #download — это CtaSection
 *             (финальный экран с кнопками), НЕ секция установки (у той id="install"): ux-гейт
 *             2026-08-12 специально фиксирует, потому что интуиция ведёт в обратную сторону;
 *   десктоп → человек открыл /get не с телефона; объясняем и ведём к способам установки.
 *
 * Симметрия iOS/Android появилась не сразу: всю альфу у Android не было стора, и ветка просто
 * роняла телефон на #download. Это пережило публикацию в Play и читалось как «QR не работает»
 * (репорт владельца с Android, 2026-08-31) — телефон приезжал на лендинг вместо магазина.
 */
const router = useRouter()
const state = ref<'detecting' | 'ios' | 'android' | 'desktop'>('detecting')

// Play-ссылка с меткой источника установки (P1, code-fixes.md §1.2). Одно значение на обе точки
// ухода - авто-редирект и ручную кнопку: разъехаться им нельзя, это один и тот же переход.
// Мост `swap.utm` наполнен в main.ts до монтирования, считаем один раз на setup.
const playHref = playUrl('get')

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
  if (p === 'android' && GOOGLE_PLAY_READY) {
    state.value = 'android'
    reachDownloadGoal('download_google_play')
    window.setTimeout(() => window.location.replace(playHref), 400)
    return
  }
  if (p !== 'desktop') {
    // Телефон, у которого стор своей ОС ещё не прописан (на лендинге там честное «Скоро в …»).
    // Остаёмся в SPA: цели скачивания срабатывают на самих кнопках, приземление голом не считаем.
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
    <template v-else-if="state === 'android'">
      <h1 class="get__title">Открываем Google&nbsp;Play…</h1>
      <a class="btn btn--primary" :href="playHref" rel="noopener">Открыть Google Play</a>
      <!-- Телефон без Google-сервисов упрётся в пустой Play и вернётся сюда по «назад» —
           тогда эта строка единственное, что уводит его на рабочий путь. -->
      <router-link class="get__alt" to="/#download">Нет Google Play? Скачать APK напрямую</router-link>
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
.get__alt {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep); /* на бумаге 5.73:1 */
  text-underline-offset: 3px;
}
</style>
