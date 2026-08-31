<script setup lang="ts">
import { onMounted, ref } from 'vue'

/**
 * /open — мостик «из бота обратно в приложение» (owner 2026-07-30).
 *
 * Зачем страница, а не прямая ссылка: Telegram пускает в inline-кнопки только http(s), кастомную
 * схему `swap://` он отбивает. Поэтому кнопка бота ведёт сюда, а уже отсюда открывается приложение.
 *
 * Открыть пытаемся сразу, но подстраховываемся кнопкой: если приложение не установлено (или
 * браузер съел авто-переход), человек не должен упереться в пустой экран — ниже ссылка на способы
 * установки (#download: Google Play / App Store / прямой APK, смотря что живо).
 */
const failed = ref(false)

onMounted(() => {
  window.location.href = 'swap://'
  // Приложение установлено → мы уже свернулись и таймер не отработает. Не свернулись — значит
  // перехода не случилось, показываем ручной путь.
  window.setTimeout(() => {
    failed.value = true
  }, 1200)
})
</script>

<template>
  <main class="open">
    <h1 class="open__title">Открываем SWAPSWAP…</h1>
    <a class="btn btn--primary" href="swap://">Открыть приложение</a>
    <p v-if="failed" class="open__fallback">
      Ничего не произошло? Возможно, приложение не установлено —
      <router-link to="/#download">скачать приложение</router-link>.
    </p>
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
.open__fallback a { color: var(--primary-deep); }
</style>
