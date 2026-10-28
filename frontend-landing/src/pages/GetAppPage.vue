<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { detectPlatform } from '../lib/device'
import { APP_STORE_READY, GOOGLE_PLAY_READY, appStoreUrl, playUrl } from '../lib/stores'
import { reachDownloadGoal } from '../lib/analytics'
import { sendAcquisition } from '../lib/acquisition'
import { SOCIALS } from '../data/socials'

/**
 * /get — единственная точка установки (owner 28.10): сюда ведут и QR «с компа на телефон», и
 * кнопка «Скачать приложение» на главной (`?from=home`). По userAgent решается, куда вести:
 *   iOS     → App Store (авто-редирект + ручная кнопка на случай, если браузер съел переход);
 *             пока версии в App Store нет — экран «скоро» здесь же. На главную отсюда НЕ уводим:
 *             её кнопка ведёт сюда же, и человек ходил бы по кругу;
 *   Android → Google Play, тем же приёмом (с 2026-08-31, когда стор доехал до прода);
 *   десктоп → финальная карточка главной (#download), рядом QR в панели слева (owner 2026-10-02).
 *
 * Симметрия iOS/Android появилась не сразу: всю альфу у Android не было стора, и ветка просто
 * роняла телефон на #download. Это пережило публикацию в Play и читалось как «QR не работает»
 * (репорт владельца с Android, 2026-08-31) — телефон приезжал на лендинг вместо магазина.
 */
const route = useRoute()
const router = useRouter()
const state = ref<'detecting' | 'ios' | 'ios-soon' | 'android'>('detecting')

// Кнопка главной или скан QR: в метках трекера это разные каналы (lib/acquisition.ts).
const fromHome = route.query.from === 'home'

// Play-ссылка с меткой источника установки (P1, code-fixes.md §1.2). Одно значение на обе точки
// ухода - авто-редирект и ручную кнопку: разъехаться им нельзя, это один и тот же переход.
// Мост `swap.utm` наполнен в main.ts до монтирования, считаем один раз на setup.
const playHref = playUrl(fromHome ? 'cta' : 'get')
const appStoreHref = appStoreUrl(fromHome ? 'cta' : 'get')
const telegram = SOCIALS.find((s) => s.id === 'tg')?.url

onMounted(() => {
  const p = detectPlatform()
  // Приземление QR — это и есть «клик» офлайн-канала: шлём с UTM из URL (captureUtm в main.ts
  // уже положил их в sessionStorage) до любых редиректов. keepalive переживает уход в стор.
  // С кнопки главной клик уже уходит ниже, в reachDownloadGoal: второй записью он задвоился бы.
  if (!fromHome) sendAcquisition(`get_${p}`)
  if (p === 'ios' && APP_STORE_READY) {
    state.value = 'ios'
    // Авто-редирект и есть «пошёл ставить» — считаем как клик по бейджу App Store, иначе
    // весь iOS-поток со скана уходит в стор аналитически невидимым (страница живёт <1с).
    // Задержка даёт хиту Метрики улететь до выгрузки страницы.
    reachDownloadGoal('download_app_store')
    window.setTimeout(() => window.location.replace(appStoreHref), 400)
    return
  }
  if (p === 'ios') {
    state.value = 'ios-soon'
    return
  }
  if (p === 'android' && GOOGLE_PLAY_READY) {
    state.value = 'android'
    reachDownloadGoal('download_google_play')
    window.setTimeout(() => window.location.replace(playHref), 400)
    return
  }
  // Десктоп (и Android без прописанного стора): финальная карточка главной, QR рядом. Остаёмся в SPA.
  void router.replace({ path: '/', hash: '#download' })
})
</script>

<template>
  <main class="get">
    <template v-if="state === 'ios'">
      <h1 class="get__title">Открываем App&nbsp;Store…</h1>
      <a class="btn btn--primary" :href="appStoreHref" rel="noopener">Открыть App Store</a>
    </template>
    <!-- Версия для iPhone ещё не в App Store: срока не обещаем (гейт текстов 28.10). Как только
         владелец пропишет VITE_APP_STORE_URL, эта же ссылка начнёт открывать App Store сама. -->
    <template v-else-if="state === 'ios-soon'">
      <h1 class="get__title">SWAP в App&nbsp;Store скоро</h1>
      <p class="get__text">Версия для iPhone на проверке у Apple. Как только она выйдет, эта ссылка откроет App&nbsp;Store.</p>
      <a v-if="telegram" class="btn btn--primary" :href="telegram" target="_blank" rel="noopener noreferrer">Образ дня в Telegram</a>
      <router-link class="get__alt" to="/">На главную</router-link>
    </template>
    <template v-else-if="state === 'android'">
      <h1 class="get__title">Открываем Google&nbsp;Play…</h1>
      <a class="btn btn--primary" :href="playHref" rel="noopener">Открыть Google Play</a>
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
.get__text { max-width: 32ch; color: var(--muted); }
.get__alt {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep); /* на бумаге 5.73:1 */
  text-underline-offset: 3px;
}
</style>
