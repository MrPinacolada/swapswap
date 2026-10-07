<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { detectPlatform } from '../lib/device'
import { reachDownloadGoal } from '../lib/analytics'
import { APP_STORE_READY, GOOGLE_PLAY_READY, appStoreUrl, playUrl } from '../lib/stores'
import { appDeeplink, openTrackerOverrides, parseOpenTarget } from '../lib/openTarget'

/**
 * /open — мостик «из Telegram в приложение» (owner 2026-07-30; автопост 2026-10-07, §6.1
 * docs/research/tg-autopost-2026-10-07).
 *
 * Зачем страница, а не прямая ссылка: Telegram пускает в кнопки только http(s), кастомную схему
 * `swap://` он отбивает. Поэтому кнопка бота или поста в канале ведёт сюда, а отсюда открывается
 * приложение:
 *   ?look=<public_id> → `swap://look/<public_id>` (образ дня из канала);
 *   ?to=darom         → `swap://darom` (пост о сделке Даром);
 *   иначе             → голое `swap://`, как было (кнопки бота).
 *
 * Открыть пытаемся сразу. Не ушли за 1,2 с (приложения нет или встроенный браузер Telegram на iOS
 * не пустил без нажатия) — показываем кнопки сторов прямо здесь. Ссылки сторов идут через трекеры
 * AppMetrica с диплинком и метками канала: после установки на Android AppMetrica отдаёт диплинк
 * приложению (§6.2 п. 3), и человек видит тот же образ.
 */
const route = useRoute()
const target = parseOpenTarget(route.query.look, route.query.to)
const appHref = appDeeplink(target)
const overrides = openTrackerOverrides(target)
const playHref = playUrl('open', overrides)
const appStoreHref = appStoreUrl('open', overrides)

const title =
  target?.kind === 'look' ? 'Открываем образ…' : target?.kind === 'darom' ? 'Открываем SWAP Даром…' : 'Открываем SWAPSWAP…'
const hint =
  target?.kind === 'look'
    ? 'Поставь его, и после входа покажем образ из поста.'
    : target?.kind === 'darom'
      ? 'Поставь его, чтобы отдавать и забирать вещи даром.'
      : 'Оно бесплатное, ставится из магазина приложений.'

// На iPhone первым App Store, на остальных Google Play: своя кнопка ближе к пальцу.
const iosFirst = detectPlatform() === 'ios'

const failed = ref(false)
let timer = 0

// Приложение открылось → вкладка ушла в фон. Таймер гасим, чтобы по возвращении человек не
// увидел «Не открылось?» поверх того, что как раз открылось.
function onHidden(): void {
  if (document.visibilityState === 'hidden') window.clearTimeout(timer)
}

onMounted(() => {
  document.addEventListener('visibilitychange', onHidden)
  window.location.href = appHref
  timer = window.setTimeout(() => {
    failed.value = true
  }, 1200)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', onHidden)
  window.clearTimeout(timer)
})
</script>

<template>
  <main class="open">
    <h1 class="open__title">{{ title }}</h1>
    <a class="btn" :class="failed ? 'btn--ghost' : 'btn--primary'" :href="appHref">Открыть в приложении</a>

    <template v-if="failed">
      <p class="open__fallback">Не открылось? Скорее всего, приложения ещё нет. {{ hint }}</p>

      <div v-if="GOOGLE_PLAY_READY || APP_STORE_READY" class="open__stores" :class="{ 'is-ios': iosFirst }">
        <a
          v-if="GOOGLE_PLAY_READY"
          class="btn btn--primary open__store open__store--play"
          :href="playHref"
          rel="noopener"
          @click="reachDownloadGoal('download_google_play', $event)"
        >Скачать в Google Play</a>
        <a
          v-if="APP_STORE_READY"
          class="btn btn--primary open__store open__store--ios"
          :href="appStoreHref"
          rel="noopener"
          @click="reachDownloadGoal('download_app_store', $event)"
        >Скачать в App Store</a>
      </div>

      <!-- Android без Google-сервисов и стор, который ещё не прописан: там APK и честное «Скоро». -->
      <router-link class="open__alt" to="/#download">Другие способы установки</router-link>
    </template>
  </main>
</template>

<style scoped>
.open {
  min-height: 70svh;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 1.2rem;
  padding: var(--section-y) var(--gutter);
  text-align: center;
}
.open__title { font-size: var(--step-2); }
.open__fallback { font-size: var(--step--1); color: var(--muted); max-width: 34ch; }
.open__stores {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
  width: 100%;
  max-width: 420px;
}
.open__store { flex: 1 1 180px; }
.open__stores.is-ios .open__store--ios { order: -1; }
.open__alt {
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  text-underline-offset: 3px;
}
</style>
